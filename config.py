from __future__ import annotations

import os
from dataclasses import dataclass


def _get(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


@dataclass(slots=True)
class Settings:
    token: str
    prefix: str
    database_url: str
    openjtalk_bin: str
    openjtalk_dic: str
    openjtalk_voice: str
    tts_output_dir: str
    tts_max_chars: int

    @classmethod
    def from_env(cls) -> "Settings":
        token = _get("DISCORD_TOKEN") or _get("FLUXER_TOKEN") or _get("TOKEN")
        if not token:
            raise RuntimeError("DISCORD_TOKEN (or FLUXER_TOKEN) is required")

        database_url = _get(
            "DATABASE_URL",
            "postgresql+asyncpg://postgres:postgres@db:5432/fluxer_tts",
        )
        return cls(
            token=token,
            prefix=_get("BOT_PREFIX", "t!") or "t!",
            database_url=database_url,
            openjtalk_bin=_get("OPENJTALK_BIN", "/usr/bin/open_jtalk") or "/usr/bin/open_jtalk",
            openjtalk_dic=_get("OPENJTALK_DIC", "/var/lib/mecab/dic/open-jtalk/naist-jdic")
            or "/var/lib/mecab/dic/open-jtalk/naist-jdic",
            openjtalk_voice=_get(
                "OPENJTALK_VOICE",
                "/usr/share/hts-voice/mei/mei_normal.htsvoice",
            )
            or "/usr/share/hts-voice/mei/mei_normal.htsvoice",
            tts_output_dir=_get("TTS_OUTPUT_DIR", "/tmp/fluxer-tts") or "/tmp/fluxer-tts",
            tts_max_chars=int(_get("TTS_MAX_CHARS", "200") or "200"),
        )
