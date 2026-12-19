"""Synthetic Python benchmark corpus for Qyphra detection evaluation."""

import hashlib
import hashlib as hl
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import dsa, ec, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt


def supported_hashes(data: bytes) -> None:
    hashlib.md5(data)  # line 15: MD5
    hashlib.sha1(data)  # line 16: SHA-1
    hashlib.sha256(data)  # line 17: SHA-256
    hashlib.sha512(data)  # line 18: SHA-512
    hl.md5(data)  # line 19: MD5 (aliased import)
    hashlib.new("sha-1", data)  # line 20: SHA-1 (alias string)


def supported_symmetric_and_kdf(key: bytes, iv: bytes, salt: bytes, data: bytes) -> None:
    Cipher(algorithms.AES(key), modes.GCM(iv))  # line 24: AES
    Cipher(algorithms.TripleDES(key), modes.CBC(iv))  # line 25: 3DES
    PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100_000)  # KDF+hash
    Scrypt(salt=salt, length=32, n=2**14, r=8, p=1)  # line 27: scrypt


def supported_asymmetric(private_data: bytes) -> None:
    rsa.generate_private_key(public_exponent=65537, key_size=2048)  # line 31: RSA
    ec.generate_private_key(ec.SECP256R1())  # line 32: EC
    dsa.generate_private_key(key_size=2048)  # line 33: DSA
    key = ec.generate_private_key(ec.SECP384R1())  # line 34: EC
    key.sign(private_data, ec.ECDSA(hashes.SHA256()))  # line 35: ECDSA, SHA-256
    key.exchange(ec.ECDH(), key.public_key())  # line 36: ECDH


def benign_lookalikes() -> str:
    # hashlib.md5(b"commented out")
    # rsa.generate_private_key(65537, 1024)
    label = "AES-256-GCM and SHA-1 are mentioned in docs only"
    md5_checksum_name = "legacy"
    return f"{label}:{md5_checksum_name}"


def ambiguous_and_unsupported(data: bytes) -> None:
    algo = os.environ.get("HASH_ALG", "sha256")
    hashlib.new(algo, data)  # ambiguous dynamic algorithm
    hashlib.blake2b(data)  # unsupported by current rules
