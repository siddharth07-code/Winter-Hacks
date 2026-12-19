"""Synthetic TLS configuration benchmark cases."""

import ssl


def configure_tls() -> list[ssl.SSLContext]:
    ctx_legacy = ssl.create_default_context()
    ctx_legacy.minimum_version = ssl.TLSVersion.TLSv1_1  # line 8: TLS
    ctx_legacy.maximum_version = ssl.TLSVersion.TLSv1_2  # line 9: TLS

    ctx_modern = ssl.create_default_context()
    ctx_modern.minimum_version = ssl.TLSVersion.TLSv1_3  # line 12: TLS

    # ctx_modern.minimum_version = ssl.TLSVersion.TLSv1
    doc_note = "TLSv1.0 must be disabled"
    assert doc_note
    return [ctx_legacy, ctx_modern]
