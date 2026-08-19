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
    genai_location: str
    gemini_model: str
    embedding_model: str
    firestore_database: str
    use_vertexai: bool

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
            location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
            # Gemini API は global エンドポイント経由で呼ぶ（モデルの提供状況が安定するため）
            genai_location=os.getenv("GOOGLE_GENAI_LOCATION", "global"),
            # ハッカソン要件は Gemini 3.5 以上。
            # 2026-08-19 に実機で models.list() を照会したところ gemini-3.5-pro は存在せず、
            # 3.5 以上は flash 系のみだった（3.5-flash / 3.6-flash / 3.7-flash）。
            # 大規模コンテキストのマルチモーダル処理が主用途であり、コストも低いため
            # 最新の 3.7-flash を採用する。
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.7-flash"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-2"),
            firestore_database=os.getenv("FIRESTORE_DATABASE", "(default)"),
            use_vertexai=os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "TRUE").upper() == "TRUE",
        )


settings = Settings.from_env()

__all__ = ["Settings", "settings"]
