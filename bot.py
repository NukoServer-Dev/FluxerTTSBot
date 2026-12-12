from __future__ import annotations

import asyncio
import logging
import os

import fluxer
from dotenv import load_dotenv

from cogs.tts import TTSReadCog
from config import Settings
from tts.db import Database


async def main() -> None:
    load_dotenv()
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    settings = Settings.from_env()
    db = Database(settings.database_url)

    bot = fluxer.Bot(command_prefix=settings.prefix, intents=fluxer.Intents.default())

    @bot.event
    async def on_ready():
        user = bot.user.username if bot.user else "(unknown)"
        print(f"Logged in as {user}")
        print(f"Prefix: {settings.prefix}")
        if bot._gateway:
            await bot._gateway.update_presence(
                status="online",
                activity_name=f"{settings.prefix}help",
                activity_type=0,  # Playing
            )

    await bot.add_cog(TTSReadCog(bot, db, settings))

    try:
        await bot.start(settings.token)
    finally:
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
