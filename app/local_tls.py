"""ローカル開発環境での TLS 傍受対策。Cloud Run 上では何もしない。

背景:
    開発機に Norton アンチウイルスの SSL/TLS スキャンが入っており、
    Google API への通信が Norton のルート証明書で再署名される。これにより
    以下の2系統がそれぞれ別の理由で失敗する。

    1. gRPC（Firestore）
       BoringSSL が独自の証明書ストアを持つため、Norton のルート CA を知らない。
       → GRPC_DEFAULT_SSL_ROOTS_FILE_PATH で Norton CA 入りバンドルを指定して解決。

    2. HTTPS（OAuth トークン取得、requests 経由）
       Python 3.13 以降 ssl.VERIFY_X509_STRICT が既定になり、Norton の証明書は
       basicConstraints が critical でないため厳格検証に落ちる。
       → truststore で OS（Windows）の証明書ストアを使わせて解決。
         Windows 側の検証はこの厳格ルールを適用しないため通る。

    証明書の検証自体は無効化していない（gcloud の disable_ssl_validation とは異なる）。
    端末に既にインストール済みの CA を正しく信頼させているだけ。

使い方:
    from app import local_tls
    local_tls.apply()   # 他の Google ライブラリを import する前に呼ぶ
"""

from __future__ import annotations

import os
from pathlib import Path

# scripts/make_ca_bundle.ps1 が生成する。certs/ は .gitignore 済み（環境依存のため）。
CA_BUNDLE = Path(__file__).resolve().parent.parent / "certs" / "ca-bundle-with-norton.pem"


def apply() -> bool:
    """ローカル環境向けの TLS 設定を適用する。

    Returns:
        設定を適用した場合 True、不要（Cloud Run 等）だった場合 False。
    """
    if not CA_BUNDLE.exists():
        # バンドルが無い＝クリーンな環境（Cloud Run 等）。何もしない。
        return False

    os.environ.setdefault("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", str(CA_BUNDLE))

    try:
        import truststore
    except ImportError:
        return False

    truststore.inject_into_ssl()
    return True


__all__ = ["apply", "CA_BUNDLE"]
