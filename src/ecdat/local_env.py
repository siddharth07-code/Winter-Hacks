from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values


def root_environment() -> dict[str, str | None]:
    path = Path(__file__).resolve().parents[2] / ".env"
    return {**dotenv_values(path, interpolate=False), **os.environ}
