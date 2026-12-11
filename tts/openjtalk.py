from __future__ import annotations

import asyncio
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tts.db import DictEntry


def normalize_text(text: str, max_chars: int) -> str:
    # Remove URLs / mentions-like noise / code fences lightly
    text = re.sub(r"https?://\S+", " URL ", text)
    text = re.sub(r"<@!?[0-9]+>", " ", text)
    text = re.sub(r"<#([0-9]+)>", " ", text)
    text = re.sub(r"<a?:\w+:[0-9]+>", " ", text)
    text = re.sub(r"```.*?```", " コード省略 ", text, flags=re.S)
    text = re.sub(r"`[^`]+`", " コード ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + "、以下略"
    return text


async def apply_dictionary(session: AsyncSession, guild_id: str, text: str) -> str:
    result = await session.exec(
        select(DictEntry).where(DictEntry.guild_id == guild_id)
    )
    entries = result.all()
    # Longer entries first to avoid partial overlaps
    for entry in sorted(entries, key=lambda e: len(e.surface), reverse=True):
        if entry.surface:
            text = text.replace(entry.surface, entry.reading)
    return text


@dataclass(slots=True)
class OpenJTalkConfig:
    bin: str
    dic: str
    voice: str
    output_dir: str


class OpenJTalkEngine:
    def __init__(self, config: OpenJTalkConfig) -> None:
        self.config = config
        Path(self.config.output_dir).mkdir(parents=True, exist_ok=True)

    async def synthesize(self, text: str) -> Optional[str]:
        text = text.strip()
        if not text:
            return None

        out_path = str(Path(self.config.output_dir) / f"tts-{uuid.uuid4().hex}.wav")
        # open_jtalk reads text from stdin
        cmd = [
            self.config.bin,
            "-x", self.config.dic,
            "-m", self.config.voice,
            "-ow", out_path,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(input=text.encode("utf-8")), timeout=30)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("open_jtalk timed out")

        if proc.returncode != 0:
            err = (stderr or b"").decode("utf-8", errors="ignore").strip()
            out = (stdout or b"").decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"open_jtalk failed ({proc.returncode}): {err or out}")

        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            raise RuntimeError("open_jtalk produced no output file")
        return out_path
