"""Encrypted credential storage for the one authorized Telegram account."""

import json
import os
from pathlib import Path
import tempfile

from cryptography.fernet import Fernet, InvalidToken


class CredentialStoreError(RuntimeError):
    pass


def private_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".webetu-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class CredentialStore:
    def __init__(self, path: Path, key_path: Path, owner_id: int):
        self.path, self.key_path, self.owner_id = path, key_path, owner_id

    def ensure_key(self) -> bytes:
        try:
            if not self.key_path.exists():
                if self.path.exists():
                    raise CredentialStoreError("Credential encryption key is missing; restore it before logging in")
                self.key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                key = Fernet.generate_key()
                try:
                    descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    pass
                else:
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(key)
                        stream.flush()
                        os.fsync(stream.fileno())
            key = self.key_path.read_bytes().strip()
            Fernet(key)
            os.chmod(self.key_path, 0o600)
            return key
        except (OSError, ValueError) as exc:
            raise CredentialStoreError("Cannot access the local credential encryption key") from exc

    def save(self, username: str, password: str) -> None:
        payload = json.dumps({"owner_id": self.owner_id, "username": username,
                              "password": password}, ensure_ascii=False).encode()
        try:
            private_write(self.path, Fernet(self.ensure_key()).encrypt(payload))
        except OSError as exc:
            raise CredentialStoreError("Cannot save encrypted WebEtu credentials") from exc

    def load(self) -> tuple[str, str] | None:
        if not self.path.exists():
            return None
        try:
            payload = json.loads(Fernet(self.ensure_key()).decrypt(self.path.read_bytes()))
            if payload.get("owner_id") != self.owner_id:
                raise CredentialStoreError("Stored login belongs to a different Telegram user; use /login")
            username, password = payload["username"], payload["password"]
            if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
                raise ValueError
            return username, password
        except (OSError, ValueError, KeyError, TypeError, InvalidToken) as exc:
            raise CredentialStoreError("Cannot decrypt stored credentials; restore the key or use /login") from exc
