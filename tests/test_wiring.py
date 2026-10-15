"""Regression tests for code paths that used to fail silently: rate-limit wiring, admin triggers, owners."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Chat, Message, Update, User

from daddy_bot.core.config import Settings
from daddy_bot.core.rate_limit import RateLimitMiddleware, SlidingWindowRateLimiter
from daddy_bot.db.repositories import bibine_repo, princesse_repo
from daddy_bot.db.repositories.bibine_repo import BibineSubscriber
from daddy_bot.db.repositories.princesse_repo import PoolMember
from daddy_bot.modules import bibine, princesse_morning


def test_is_owner_is_strict_when_owner_ids_empty():
    assert Settings(TELEGRAM_BOT_TOKEN="x", OWNER_IDS="").is_owner(1) is False
    assert Settings(TELEGRAM_BOT_TOKEN="x", OWNER_IDS="1, 2").is_owner(2) is True
    assert Settings(TELEGRAM_BOT_TOKEN="x", OWNER_IDS="1, 2").is_owner(3) is False


async def test_rate_limit_middleware_blocks_messages_through_the_dispatcher():
    handled: list[int] = []
    router = Router()

    @router.message()
    async def handler(message: Message) -> None:
        handled.append(message.message_id)

    dp = Dispatcher()
    dp.include_router(router)
    RateLimitMiddleware(SlidingWindowRateLimiter(max_events=2, window_seconds=60), "doucement").attach(dp)

    bot = Bot("123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11")
    try:
        with patch.object(Message, "answer", new=AsyncMock()) as answer:
            for i in range(4):
                message = Message(
                    message_id=i,
                    date=datetime.now(UTC),
                    chat=Chat(id=1, type="private"),
                    from_user=User(id=5, is_bot=False, first_name="a"),
                    text="hi",
                )
                await dp.feed_update(bot, Update(update_id=i, message=message))
    finally:
        await bot.session.close()

    assert handled == [0, 1]
    assert answer.await_count == 2


async def test_admin_manual_ping_posts_to_channel(temp_db, monkeypatch):
    monkeypatch.setattr(bibine, "get_settings", lambda: NS(bibine_channel_id=-100))
    bot = NS(send_message=AsyncMock(return_value=NS(message_id=7)))

    with pytest.raises(RuntimeError):  # nobody subscribed yet
        await bibine.send_bibine_ping(bot)

    await bibine_repo.add_subscriber(BibineSubscriber(user_id=42, first_name="Alice", username="alice"))
    await bibine.send_bibine_ping(bot)

    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == -100
    assert "tg://user?id=42" in kwargs["text"]


async def test_admin_test_ritual_plays_voice_without_logging_history(temp_db, monkeypatch, tmp_path):
    voice = tmp_path / "hello.ogg"
    voice.write_bytes(b"OggS")
    monkeypatch.setattr(
        princesse_morning, "get_settings", lambda: NS(princesse_morning_chat_id_tuple=lambda: (-1001,))
    )
    monkeypatch.setattr(princesse_morning, "_voice_candidates", lambda: [voice])
    monkeypatch.setattr(princesse_morning, "_hold_record_voice_action", AsyncMock())
    bot = NS(send_message=AsyncMock(), send_voice=AsyncMock())

    with pytest.raises(RuntimeError):  # empty pool
        await princesse_morning.send_princesse_morning(bot, target_chat_id=5)

    await princesse_repo.upsert_member(-1001, PoolMember(user_id=9, first_name="Zoe", username=None))
    await princesse_morning.send_princesse_morning(bot, target_chat_id=5)

    assert bot.send_message.await_args.kwargs["chat_id"] == 5
    assert bot.send_voice.await_count == 1
    assert await princesse_repo.list_history() == []
