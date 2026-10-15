import asyncio
import contextlib
import logging
import time

from aiogram import Router
from aiogram.enums import ChatAction
from aiogram.filters import CommandStart
from aiogram.types import Message

from daddy_bot.services.claude import FAST, stream_text

logger = logging.getLogger(__name__)

router = Router(name="start")

_FALLBACK = "Bienvenue chez Daddy. Pose ta question, Papa gere la suite."
_PROMPT = (
    "Ecris une TRES COURTE description de bienvenue expliquant que tu es Daddy, "
    "le bot telegram de @Slendy_Milky dans sa nouvelle forme. Ton de Papa."
)


async def _typing_loop(message: Message) -> None:
    while True:
        await message.chat.do(ChatAction.TYPING)
        await asyncio.sleep(4)


@router.message(CommandStart())
async def on_start(message: Message) -> None:
    typing_task = asyncio.create_task(_typing_loop(message))
    full_text = ""
    last_sent = "Daddy ecrit..."
    last_edit_at = 0.0
    sent = await message.reply("Daddy ecrit...", disable_notification=True, parse_mode=None)

    try:
        async for delta in stream_text(FAST, _PROMPT):
            full_text += delta
            preview = (full_text.strip() or _FALLBACK)[:4000]
            now = time.monotonic()

            if preview != last_sent and (now - last_edit_at) >= 0.8:
                try:
                    await sent.edit_text(preview, parse_mode=None)
                    last_sent = preview
                    last_edit_at = now
                except Exception:
                    break
    except Exception:
        logger.exception("start streaming failed")
    finally:
        typing_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await typing_task

    final_text = (full_text.strip() or _FALLBACK)[:4000]
    if final_text != last_sent:
        try:
            await sent.edit_text(final_text, parse_mode=None)
        except Exception:
            await message.reply(final_text, disable_notification=True, parse_mode=None)
