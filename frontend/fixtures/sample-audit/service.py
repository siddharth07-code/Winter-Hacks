"""Synthetic repository input for Qyphra's read-only sample audit."""

import ssl

from cryptography.hazmat.primitives.asymmetric import rsa


def client_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1
    return context


def generate_signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=1537)
