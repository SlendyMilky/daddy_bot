import html
import logging
import re

import httpx
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from daddy_bot.utils.patterns import INSTAGRAM_RE, TIKTOK_RE, TWITTER_RE

logger = logging.getLogger(__name__)

router = Router(name="social")

_TIKTOK_VM_RE = re.compile(r"https?://vm\.tiktok\.com/\w+", re.IGNORECASE)
_TIKTOK_FULL_RE = re.compile(r"https?://(?:www\.)?tiktok\.com/@\w+/video/\d+[\w\-?=&;_]*", re.IGNORECASE)

# Third-party embed fixers: Telegram shows a playable preview for the rewritten link.
# Swap the domain here if one of them dies.
_EMBED_DOMAINS = {"twitter": "vxtwitter.com", "tiktok": "tnktok.com", "instagram": "kkinstagram.com"}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _delete_button(message_id: int, user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Supprimer message original",
                    callback_data=f"del:{message_id}:{user_id}",
                )
            ]
        ]
    )


async def _relay(message: Message, fixed_url: str) -> None:
    user = message.from_user
    if user is None:
        return
    name = user.username or user.first_name
    await message.answer(
        f"{html.escape(fixed_url)}\n\n<i>Envoyé par : {html.escape(name)}</i>",
        parse_mode="HTML",
        reply_markup=_delete_button(message.message_id, user.id),
    )


@router.callback_query(F.data.startswith("del:"))
async def on_delete_callback(callback: CallbackQuery, bot: Bot) -> None:
    _, _, rest = (callback.data or "").partition(":")
    message_id, _, author_id = rest.partition(":")
    if not (message_id.isdigit() and author_id.isdigit()) or not callback.message:
        await callback.answer()
        return

    if callback.from_user.id != int(author_id):
        await callback.answer("⚠️ Bouton utilisable que par l'auteur du message original.")
        return

    try:
        await bot.delete_message(chat_id=callback.message.chat.id, message_id=int(message_id))
        await callback.answer("Message supprimé.")
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        logger.warning("Could not delete message %s: %s", message_id, exc)
        await callback.answer(
            "❌ Erreur ❌\n\nJe n'ai pas les droits ou je ne peux pas supprimer le message.",
            show_alert=True,
        )


# ---------------------------------------------------------------------------
# Twitter / X
# ---------------------------------------------------------------------------


@router.message(F.text.func(lambda value: bool(value and TWITTER_RE.search(value))))
async def on_twitter(message: Message) -> None:
    match = TWITTER_RE.search(message.text or "")
    if not match:
        return
    fixed = re.sub(r"(?:twitter|x)\.com", _EMBED_DOMAINS["twitter"], match.group(0), flags=re.IGNORECASE)
    await _relay(message, fixed)


# ---------------------------------------------------------------------------
# TikTok
# ---------------------------------------------------------------------------


async def _resolve_tiktok_url(short_url: str) -> str:
    """Follow one redirect from a vm.tiktok.com short URL and return the full URL."""
    async with httpx.AsyncClient(follow_redirects=False, timeout=10) as client:
        try:
            response = await client.get(short_url)
            location = response.headers.get("location", "")
            full_match = _TIKTOK_FULL_RE.search(location)
            if full_match:
                return full_match.group(0)
        except httpx.HTTPError as exc:
            logger.warning("Failed to resolve TikTok short URL %s: %s", short_url, exc)
    return short_url


@router.message(F.text.func(lambda value: bool(value and TIKTOK_RE.search(value))))
async def on_tiktok(message: Message) -> None:
    match = TIKTOK_RE.search(message.text or "")
    if not match:
        return

    original_url = match.group(0)
    if _TIKTOK_VM_RE.search(original_url):
        full_url = await _resolve_tiktok_url(original_url)
    else:
        canonical = _TIKTOK_FULL_RE.search(original_url)
        full_url = canonical.group(0) if canonical else original_url

    await _relay(message, re.sub(r"tiktok\.com", _EMBED_DOMAINS["tiktok"], full_url, flags=re.IGNORECASE))


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------


@router.message(F.text.func(lambda value: bool(value and INSTAGRAM_RE.search(value))))
async def on_instagram(message: Message) -> None:
    match = INSTAGRAM_RE.search(message.text or "")
    if not match:
        return
    url = match.group(0).split("?", 1)[0]  # drop igsh= and other tracking params
    fixed = re.sub(r"(?:www\.)?instagram\.com", _EMBED_DOMAINS["instagram"], url, flags=re.IGNORECASE)
    await _relay(message, fixed)
