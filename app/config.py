"""環境設定の一元管理。

Cloud Run 上ではランタイムの環境変数、ローカルでは .env から読む。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    project_id: str
    location: str
    gemini_model: str
    firestore_database: str
    use_vertexai: bool

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
            location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
            # NOTE(Phase 2): ハッカソン要件は Gemini 3.5 以上。
            # 正確なモデルIDは Vertex AI の最新ドキュメントで確認して確定すること。
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-pro"),
            firestore_database=os.getenv("FIRESTORE_DATABASE", "(default)"),
            use_vertexai=os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "TRUE").upper() == "TRUE",
        )


settings = Settings.from_env()

__all__ = ["Settings", "settings"]
