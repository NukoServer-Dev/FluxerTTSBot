from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import Field, SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession


class GuildSettings(SQLModel, table=True):
    __tablename__ = "guild_settings"

    guild_id: str = Field(primary_key=True, index=True)
    read_channel_id: Optional[str] = Field(default=None, index=True)
    voice_channel_id: Optional[str] = Field(default=None)
    enabled: bool = Field(default=True)


class DictEntry(SQLModel, table=True):
    __tablename__ = "dict_entries"

    id: Optional[int] = Field(default=None, primary_key=True)
    guild_id: str = Field(index=True)
    surface: str = Field(index=True)
    reading: str
    # simple global-ish per guild; no user-specific for now


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        self.engine: AsyncEngine = create_async_engine(url, echo=False, pool_pre_ping=True)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def close(self) -> None:
        await self.engine.dispose()
