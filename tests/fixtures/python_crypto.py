import hashlib

from Crypto.Cipher import AES, DES
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.hashes import SHA256

legacy_digest = hashlib.md5(b"legacy").hexdigest()
compatibility_digest = hashlib.sha1(b"compatibility").hexdigest()
modern_digest = SHA256()
legacy_cipher = DES.new(b"12345678", DES.MODE_ECB)
modern_cipher = AES.new(b"0" * 32, AES.MODE_GCM)
private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

# Text alone must not be detected: hashlib.md5(b"comment")
