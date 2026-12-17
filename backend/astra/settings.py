import hashlib
import secrets
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from astra.database import ROOT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ASTRA_")
    mode: Literal["OFFLINE"] = "OFFLINE"
    data_root: Path = ROOT / "runtime"

    @property
    def path(self) -> Path:
        return self.data_root / "offline" / "astra.sqlite3"

    @property
    def credential(self) -> Path:
        return self.path.with_name("owner.scrypt")

    def provision(self, password: str) -> None:
        if not 12 <= len(password) <= 128:
            raise ValueError("本地口令须为 12–128 个字符")
        self.credential.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        salt = secrets.token_bytes(16)
        with self.credential.open("xb") as file:
            self.credential.chmod(0o600)
            file.write(salt + derive(password, salt))


def derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
