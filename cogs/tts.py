from __future__ import annotations

import asyncio
import contextlib
import os
import re
from dataclasses import dataclass, field
from typing import Optional

import fluxer
from fluxer import Cog
from sqlmodel import select

from config import Settings
from tts.db import Database, DictEntry, GuildSettings
from tts.openjtalk import OpenJTalkConfig, OpenJTalkEngine, apply_dictionary, normalize_text


@dataclass
class GuildRuntime:
    voice_client: Optional[fluxer.VoiceClient] = None
    queue: "asyncio.Queue[str]" = field(default_factory=asyncio.Queue)
    player_task: Optional[asyncio.Task[None]] = None
    text_channel_id: Optional[str] = None
    voice_channel_id: Optional[str] = None


class TTSReadCog(Cog):
    def __init__(self, bot: fluxer.Bot, db: Database, settings: Settings) -> None:
        super().__init__(bot)
        self.db = db
        self.settings = settings
        self.engine = OpenJTalkEngine(
            OpenJTalkConfig(
                bin=settings.openjtalk_bin,
                dic=settings.openjtalk_dic,
                voice=settings.openjtalk_voice,
                output_dir=settings.tts_output_dir,
            )
        )
        self.runtime: dict[str, GuildRuntime] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _rt(self, guild_id: str) -> GuildRuntime:
        if guild_id not in self.runtime:
            self.runtime[guild_id] = GuildRuntime()
        return self.runtime[guild_id]

    def _lock(self, guild_id: str) -> asyncio.Lock:
        if guild_id not in self._locks:
            self._locks[guild_id] = asyncio.Lock()
        return self._locks[guild_id]

    async def cog_load(self) -> None:
        await self.db.init()

    async def cog_unload(self) -> None:
        for gid, rt in list(self.runtime.items()):
            await self._stop_runtime(gid)

    async def _stop_runtime(self, guild_id: str) -> None:
        rt = self.runtime.get(guild_id)
        if not rt:
            return
        if rt.player_task:
            rt.player_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await rt.player_task
            rt.player_task = None
        if rt.voice_client:
            with contextlib.suppress(Exception):
                await rt.voice_client.disconnect()
            rt.voice_client = None
        # drain queue
        while not rt.queue.empty():
            try:
                path = rt.queue.get_nowait()
            except Exception:
                break
            else:
                self._cleanup_file(path)
                rt.queue.task_done()

    def _cleanup_file(self, path: str) -> None:
        with contextlib.suppress(Exception):
            if path and os.path.exists(path):
                os.remove(path)

    async def _ensure_player(self, guild_id: str) -> None:
        rt = self._rt(guild_id)
        if rt.player_task and not rt.player_task.done():
            return
        rt.player_task = asyncio.create_task(self._player_loop(guild_id))

    async def _player_loop(self, guild_id: str) -> None:
        rt = self._rt(guild_id)
        while True:
            path = await rt.queue.get()
            try:
                vc = rt.voice_client
                if not vc or not vc.is_connected:
                    continue
                # Wait until any current playback finishes
                while vc.is_playing:
                    await asyncio.sleep(0.2)
                await vc.play_file(path)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[TTS] playback error: {e}")
            finally:
                self._cleanup_file(path)
                with contextlib.suppress(Exception):
                    rt.queue.task_done()

    async def _get_guild_settings(self, session, guild_id: str) -> GuildSettings:
        row = await session.get(GuildSettings, guild_id)
        if row is None:
            row = GuildSettings(guild_id=guild_id, enabled=True)
            session.add(row)
            await session.commit()
            await session.refresh(row)
        return row

    async def _resolve_voice_channel(self, message: fluxer.Message, arg: str | None) -> Optional[fluxer.Channel]:
        # 1) explicit arg as channel id
        if arg:
            m = re.search(r"(\d+)", arg)
            if m:
                ch = await self.bot.fetch_channel(m.group(1))
                if ch.guild_id != message.guild_id:
                    return None
                if ch.is_voice_channel:
                    return ch
            return None

        # 2) if command issued in a voice channel
        ch = getattr(message, "channel", None)
        if ch and ch.is_voice_channel:
            return ch

        # 3) author's current voice state in guild
        guild = message.guild
        if guild is None:
            return None
        # try to find user's voice state
        for vs in self.bot.get_guild_voice_states(guild.id):
            if vs.user_id == message.author.id and vs.channel_id is not None:
                channel = await self.bot.fetch_channel(str(vs.channel_id))
                if channel.is_voice_channel:
                    return channel
        return None

    @Cog.command(name="join")
    async def join(self, ctx: fluxer.Message, channel_id: str | None = None) -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("このコマンドはサーバー内で使ってください。")
            return

        voice_channel = await self._resolve_voice_channel(ctx, channel_id)
        if voice_channel is None:
            await ctx.reply("参加するVCが見つかりません。`t!join <VCのID>` を指定するか、VC内で実行してください。")
            return

        guild_id = str(guild.id)
        async with self._lock(guild_id):
            rt = self._rt(guild_id)
            # disconnect existing
            if rt.voice_client and rt.voice_client.is_connected:
                with contextlib.suppress(Exception):
                    await rt.voice_client.disconnect()
            vc = await voice_channel.connect(self.bot)
            rt.voice_client = vc
            rt.voice_channel_id = str(voice_channel.id)
            rt.text_channel_id = str(ctx.channel_id)
            await self._ensure_player(guild_id)

            async with self.db.session() as session:
                settings = await self._get_guild_settings(session, guild_id)
                settings.read_channel_id = str(ctx.channel_id)
                settings.voice_channel_id = str(voice_channel.id)
                settings.enabled = True
                session.add(settings)
                await session.commit()

        await ctx.reply(f"VC **{voice_channel.name or voice_channel.id}** に参加しました。読み上げ対象: <#{ctx.channel_id}>")

    @Cog.command(name="leave")
    async def leave(self, ctx: fluxer.Message) -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("このコマンドはサーバー内で使ってください。")
            return
        guild_id = str(guild.id)
        async with self._lock(guild_id):
            rt = self._rt(guild_id)
            if not rt.voice_client:
                await ctx.reply("VCに参加していません。")
                return
            await self._stop_runtime(guild_id)
            async with self.db.session() as session:
                row = await session.get(GuildSettings, guild_id)
                if row:
                    row.voice_channel_id = None
                    session.add(row)
                    await session.commit()
        await ctx.reply("VCから退出しました。")

    @Cog.command(name="skip")
    async def skip(self, ctx: fluxer.Message) -> None:
        guild = ctx.guild
        if guild is None:
            return
        rt = self._rt(str(guild.id))
        if rt.voice_client and rt.voice_client.is_playing:
            await rt.voice_client.stop()
            await ctx.reply("読み上げをスキップしました。")
        else:
            await ctx.reply("今は読み上げ中ではありません。")

    @Cog.command(name="say")
    async def say(self, ctx: fluxer.Message, *, text: str = "") -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("このコマンドはサーバー内で使ってください。")
            return
        if not text.strip():
            await ctx.reply("読み上げる内容を指定してください。")
            return
        await self._enqueue_text(str(guild.id), text, feedback=ctx)

    @Cog.command(name="dict_add")
    async def dict_add(self, ctx: fluxer.Message, surface: str = "", reading: str = "") -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("サーバー内で使ってください。")
            return
        if not surface or not reading:
            await ctx.reply("使い方: `t!dict_add 単語 読み`")
            return
        guild_id = str(guild.id)
        async with self.db.session() as session:
            result = await session.exec(
                select(DictEntry).where(DictEntry.guild_id == guild_id, DictEntry.surface == surface)
            )
            row = result.first()
            if row:
                row.reading = reading
                session.add(row)
            else:
                session.add(DictEntry(guild_id=guild_id, surface=surface, reading=reading))
            await session.commit()
        await ctx.reply(f"辞書登録: `{surface}` -> `{reading}`")

    @Cog.command(name="dict_del")
    async def dict_del(self, ctx: fluxer.Message, surface: str = "") -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("サーバー内で使ってください。")
            return
        if not surface:
            await ctx.reply("使い方: `t!dict_del 単語`")
            return
        guild_id = str(guild.id)
        async with self.db.session() as session:
            result = await session.exec(
                select(DictEntry).where(DictEntry.guild_id == guild_id, DictEntry.surface == surface)
            )
            row = result.first()
            if not row:
                await ctx.reply("その単語は登録されていません。")
                return
            await session.delete(row)
            await session.commit()
        await ctx.reply(f"辞書削除: `{surface}`")

    @Cog.command(name="dict_list")
    async def dict_list(self, ctx: fluxer.Message) -> None:
        guild = ctx.guild
        if guild is None:
            await ctx.reply("サーバー内で使ってください。")
            return
        guild_id = str(guild.id)
        async with self.db.session() as session:
            result = await session.exec(select(DictEntry).where(DictEntry.guild_id == guild_id))
            rows = result.all()
        if not rows:
            await ctx.reply("辞書登録はありません。")
            return
        lines = [f"- `{r.surface}` -> `{r.reading}`" for r in rows[:50]]
        more = "" if len(rows) <= 50 else f"\n...ほか {len(rows)-50} 件"
        await ctx.reply("辞書一覧:\n" + "\n".join(lines) + more)

    @Cog.command(name="help")
    async def help_command(self, ctx: fluxer.Message) -> None:
        PREFIX = os.environ.get('BOT_PREFIX')
        await ctx.reply(
            f"""# 読み上げBot使い方

### 読み上げ系
`{PREFIX}join` VCに参加させます。
`{PREFIX}leave` VCから退出させます。
`{PREFIX}skip` 読み上げをスキップします。
`{PREFIX}say [テキスト]` 好きなテキストを読み上げさせます。

### 辞書系
`{PREFIX}dict_add [単語] [読み]` 辞書に追加します。
`{PREFIX}dict_del [単語]` 辞書から単語を削除します。
`{PREFIX}dict_list` 辞書一覧を確認します。

### その他
`{PREFIX}help` ヘルプを表示します。
"""
        )

    @Cog.listener()
    async def on_message(self, message: fluxer.Message) -> None:
        # ignore bots / DMs
        if message.author.bot:
            return
        guild = message.guild
        if guild is None:
            return

        guild_id = str(guild.id)
        rt = self._rt(guild_id)

        # command messages are handled by Bot; avoid reading them
        prefix = self.settings.prefix
        content = (message.content or "").strip()
        if not content:
            return
        if content.startswith(prefix):
            return

        # only read bound channel
        if rt.text_channel_id is None or str(message.channel_id) != rt.text_channel_id:
            # try load from DB lazily
            async with self.db.session() as session:
                row = await session.get(GuildSettings, guild_id)
            if not row or not row.enabled or not row.read_channel_id:
                return
            if str(message.channel_id) != row.read_channel_id:
                return
            rt.text_channel_id = row.read_channel_id
            rt.voice_channel_id = row.voice_channel_id

        if not rt.voice_client or not rt.voice_client.is_connected:
            return

        await self._enqueue_text(guild_id, content, feedback=None)

    def _is_bot_state(self, state: fluxer.VoiceState, bot_user_id: int) -> bool:
        if state.user_id == bot_user_id:
            return True
        member = state.member
        if member is not None and getattr(member.user, "bot", False):
            return True
        return False

    def _has_non_bot_users(self, guild_id: int, channel_id: int, bot_user_id: int) -> bool:
        for vs in self.bot.get_guild_voice_states(guild_id):
            if vs.channel_id != channel_id:
                continue
            if not self._is_bot_state(vs, bot_user_id):
                return True
        return False

    @Cog.listener()
    async def on_voice_state_update(self, state: fluxer.VoiceState) -> None:
        """Leave automatically when no non-bot users remain in the connected VC."""
        if state.guild_id is None:
            return

        guild_id = str(state.guild_id)
        rt = self.runtime.get(guild_id)
        if not rt or not rt.voice_client or not rt.voice_client.is_connected:
            return

        bot_user = self.bot.user
        # Ignore our own state updates (including join) to avoid leaving immediately after connecting.
        if bot_user is None or state.user_id == bot_user.id:
            return

        vc_channel_id = rt.voice_client.channel_id
        if self._has_non_bot_users(state.guild_id, vc_channel_id, bot_user.id):
            return

        # Small grace period to avoid flapping during quick reconnects/moves.
        await asyncio.sleep(3)

        async with self._lock(guild_id):
            rt2 = self.runtime.get(guild_id)
            if not rt2 or not rt2.voice_client or not rt2.voice_client.is_connected:
                return
            current_channel_id = rt2.voice_client.channel_id
            if self._has_non_bot_users(state.guild_id, current_channel_id, bot_user.id):
                return

            print(f"[TTS] Auto-leaving guild {guild_id}: no non-bot users left in VC {current_channel_id}")
            await self._stop_runtime(guild_id)
            async with self.db.session() as session:
                row = await session.get(GuildSettings, guild_id)
                if row:
                    row.voice_channel_id = None
                    session.add(row)
                    await session.commit()

    async def _enqueue_text(self, guild_id: str, text: str, feedback: fluxer.Message | None) -> None:
        rt = self._rt(guild_id)
        if not rt.voice_client or not rt.voice_client.is_connected:
            if feedback:
                await feedback.reply("先に `t!join` でVCに参加させてください。")
            return

        async with self.db.session() as session:
            text = normalize_text(text, self.settings.tts_max_chars)
            text = await apply_dictionary(session, guild_id, text)
            text = normalize_text(text, self.settings.tts_max_chars)

        if not text:
            if feedback:
                await feedback.reply("読み上げるテキストが空になりました。")
            return

        try:
            path = await self.engine.synthesize(text)
        except Exception as e:
            if feedback:
                await feedback.reply(f"TTS生成に失敗しました: {e}")
            else:
                print(f"[TTS] synth error: {e}")
            return

        if path:
            await rt.queue.put(path)
            await self._ensure_player(guild_id)
            if feedback and feedback.content.startswith(self.settings.prefix):
                # no noisy ack for say; skip
                pass
