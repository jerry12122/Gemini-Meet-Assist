from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None  # Lazy dependency; error later if used


DEFAULT_MODEL = "gemini-3.8-flash"


@dataclass
class AppConfig:
    gemini_api_key: Optional[str] = None
    model: str = DEFAULT_MODEL
    telegram_bot_token: Optional[str] = None
    # 服務前方可信任的反向代理層數；0 表示直接對外，不採信 X-Forwarded-For
    trusted_proxy_count: int = 0


def load_config(base_dir: Path | str) -> AppConfig:
    base = Path(base_dir)
    cfg_path = base / "config.yaml"

    file_key: Optional[str] = None
    model: Optional[str] = None
    telegram_token: Optional[str] = None
    trusted_proxy_count = 0

    if cfg_path.exists():
        if yaml is None:
            raise RuntimeError(
                "PyYAML is required to read config.yaml. Install with `pip install pyyaml`."
            )
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict):
            file_key = data.get("gemini_api_key")
            model = data.get("model")
            telegram_token = data.get("telegram_bot_token")
            trusted_proxy_count = int(data.get("trusted_proxy_count") or 0)

    # Environment override
    env_key = os.getenv("GEMINI_API_KEY")
    api_key = (env_key or file_key or "").strip() or None
    
    env_telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    telegram_bot_token = (env_telegram_token or telegram_token or "").strip() or None

    return AppConfig(
        gemini_api_key=api_key,
        model=model or DEFAULT_MODEL,
        telegram_bot_token=telegram_bot_token,
        trusted_proxy_count=trusted_proxy_count,
    )
