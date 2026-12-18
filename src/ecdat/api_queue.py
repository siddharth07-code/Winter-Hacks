from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Literal

import anyio
import boto3
from botocore.config import Config
from pydantic import UUID4, BaseModel, ConfigDict, Field, ValidationError

from .api_models import ApiSettings, LoopCapacityLimiter


class QueueError(Exception):
    """An SQS operation failed without exposing provider diagnostics."""


class PoisonMessageError(QueueError):
    """A queue message failed schema or integrity validation."""


class ScanJobMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    scan_id: UUID4
    user_id: str = Field(min_length=1, max_length=128)
    archive_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def parse_body(cls, body: str) -> ScanJobMessage:
        try:
            return cls.model_validate_json(body)
        except ValidationError as exc:
            raise PoisonMessageError("Invalid scan job message schema") from exc


@dataclass(frozen=True, slots=True)
class ReceivedMessage:
    message_id: str
    receipt_handle: str
    body: str
    receive_count: int = 1
    sent_timestamp_ms: int | None = None


def backoff_seconds(
    receive_count: int,
    *,
    base: int = 15,
    maximum: int = 900,
    jitter_fraction: float = 0.2,
) -> int:
    """Compute bounded exponential backoff in seconds for SQS visibility retries."""
    exponent = max(0, receive_count - 1)
    raw = min(maximum, base * (2**exponent))
    if jitter_fraction > 0 and raw > 1:
        low = max(1.0, raw * (1.0 - jitter_fraction))
        raw = int(round(random.uniform(low, float(raw))))
    return max(1, min(43200, int(raw)))


class SqsScanQueue:
    def __init__(self, settings: ApiSettings, *, client=None) -> None:
        if not settings.sqs_queue_url:
            raise ValueError("SQS processing requires a configured primary queue URL")
        self.settings = settings
        self.queue_url = settings.sqs_queue_url
        self.dlq_url = settings.sqs_dlq_url
        self.client = (
            client
            if client is not None
            else boto3.client(
                "sqs",
                region_name=settings.sqs_region,
                config=Config(
                    connect_timeout=settings.sqs_connect_timeout,
                    read_timeout=max(settings.sqs_read_timeout, settings.sqs_wait_seconds + 5),
                    retries={"mode": "standard", "total_max_attempts": settings.sqs_attempts},
                ),
            )
        )
        self._capacity = LoopCapacityLimiter(settings.workers + 4)

    async def enqueue(self, message: ScanJobMessage) -> str:
        return await anyio.to_thread.run_sync(
            self.enqueue_sync, message, limiter=self._capacity.current()
        )

    def enqueue_sync(self, message: ScanJobMessage) -> str:
        try:
            response = self.client.send_message(
                QueueUrl=self.queue_url,
                MessageBody=message.model_dump_json(),
            )
            return str(response["MessageId"])
        except Exception as exc:
            raise QueueError("SQS enqueue failed") from exc

    def receive(
        self,
        *,
        wait_seconds: int | None = None,
        max_messages: int = 1,
        visibility_timeout: int | None = None,
        queue_url: str | None = None,
    ) -> list[ReceivedMessage]:
        target = queue_url or self.queue_url
        if not target:
            raise ValueError("No SQS queue URL configured")
        wait = self.settings.sqs_wait_seconds if wait_seconds is None else wait_seconds
        params: dict[str, object] = {
            "QueueUrl": target,
            "MaxNumberOfMessages": max(1, min(10, max_messages)),
            "WaitTimeSeconds": max(0, min(20, wait)),
            "MessageSystemAttributeNames": ["ApproximateReceiveCount", "SentTimestamp"],
        }
        if visibility_timeout is not None:
            params["VisibilityTimeout"] = max(0, min(43200, int(visibility_timeout)))
        try:
            response = self.client.receive_message(**params)
        except Exception as exc:
            raise QueueError("SQS receive failed") from exc
        messages: list[ReceivedMessage] = []
        for raw in response.get("Messages", []):
            attrs = raw.get("Attributes", {})
            try:
                receive_count = max(1, int(attrs.get("ApproximateReceiveCount", 1)))
            except (TypeError, ValueError):
                receive_count = 1
            sent_raw = attrs.get("SentTimestamp")
            try:
                sent_ms = int(sent_raw) if sent_raw is not None else None
            except (TypeError, ValueError):
                sent_ms = None
            messages.append(
                ReceivedMessage(
                    message_id=str(raw.get("MessageId", "")),
                    receipt_handle=str(raw["ReceiptHandle"]),
                    body=str(raw.get("Body", "")),
                    receive_count=receive_count,
                    sent_timestamp_ms=sent_ms,
                )
            )
        return messages

    def change_visibility(
        self,
        receipt_handle: str,
        visibility_timeout: int,
        *,
        queue_url: str | None = None,
    ) -> None:
        target = queue_url or self.queue_url
        clamped = max(0, min(43200, int(visibility_timeout)))
        try:
            self.client.change_message_visibility(
                QueueUrl=target,
                ReceiptHandle=receipt_handle,
                VisibilityTimeout=clamped,
            )
        except Exception as exc:
            raise QueueError("SQS visibility update failed") from exc

    def delete(self, receipt_handle: str, *, queue_url: str | None = None) -> None:
        target = queue_url or self.queue_url
        try:
            self.client.delete_message(QueueUrl=target, ReceiptHandle=receipt_handle)
        except Exception as exc:
            raise QueueError("SQS delete failed") from exc
