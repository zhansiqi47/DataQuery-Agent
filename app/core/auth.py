import hashlib
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

USERNAME_PATTERN = r"^[a-z0-9_]{3,32}$"
TOKEN_TTL_SECONDS = 3600

def hash_password(password: str) -> str:
    return Argon2id(
        salt=secrets.token_bytes(16),
        length=32,
        iterations=2,
        lanes=1,
        memory_cost=19*1024,
    ).derive_phc_encoded(password.encode("utf-8"))

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode("utf-8"), stored_hash)
    except (InvalidTag, UnicodeError):
        return False
    return True

def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()