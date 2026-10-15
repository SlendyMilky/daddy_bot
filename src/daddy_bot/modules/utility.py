import asyncio
import base64
import html
import ipaddress
import json
import logging
import socket
from urllib.parse import urlsplit

import httpx
import trafilatura
from aiogram import Bot, Router
from aiogram.enums import MessageEntityType
from aiogram.filters import Command
from aiogram.types import LinkPreviewOptions, Message, ReplyParameters

from daddy_bot.core.config import get_settings
from daddy_bot.services.claude import SMART, complete

logger = logging.getLogger(__name__)

router = Router(name="utility")

_UNLOCK_SUFFIX = "\n\n<i>Unlock par @daddy_v2_bot</i>"


@router.message(Command("unlock"))
async def on_unlock(message: Message) -> None:
    replied = message.reply_to_message
    if not replied:
        await message.reply(
            "Merci de faire la commande en répondant au message à débloquer.",
            parse_mode="HTML",
        )
        return

    reply_params = ReplyParameters(message_id=replied.message_id)

    if replied.photo:
        photo = max(replied.photo, key=lambda p: p.width * p.height)
        caption = html.escape(replied.caption or "") + _UNLOCK_SUFFIX
        await message.answer_photo(
            photo=photo.file_id,
            caption=caption,
            parse_mode="HTML",
            reply_parameters=reply_params,
        )
    elif replied.video:
        caption = html.escape(replied.caption or "") + _UNLOCK_SUFFIX
        await message.answer_video(
            video=replied.video.file_id,
            caption=caption,
            parse_mode="HTML",
            reply_parameters=reply_params,
        )
    elif replied.document:
        caption = html.escape(replied.caption or "") + _UNLOCK_SUFFIX
        await message.answer_document(
            document=replied.document.file_id,
            caption=caption,
            parse_mode="HTML",
            reply_parameters=reply_params,
        )
    elif replied.text:
        await message.answer(
            html.escape(replied.text) + _UNLOCK_SUFFIX,
            parse_mode="HTML",
            reply_parameters=reply_params,
        )
    else:
        await message.reply(
            "Merci de faire la commande en utilisant la fonction répondre sur le message à débloquer.",
            parse_mode="HTML",
        )


_TG_MAX_LEN = 4096
_S2T_HEADER = "<b>Transcription de l'audio :</b>\n\n"
_MIME_TO_EXT: dict[str, str] = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
    "audio/flac": "flac",
    "audio/x-flac": "flac",
}


# Claude API caps one base64 image at 10 MB, i.e. 7.5 MB of raw bytes.
_I2T_MAX_BYTES = 7 * 1024 * 1024
_I2T_PROMPT = (
    "Décrit le plus précisément possible l'image. "
    "Si il y a du texte autre que du français traduit le en français. "
    "S'il semble y avoir des interrogations, essaye d'y répondre. "
    "Après ce message aucune interaction ne sera possible avec toi, "
    "ta réponse ne doit donc pas être ouverte."
)


def _detect_image_mime(raw: bytes) -> str | None:
    """Return the MIME type from magic bytes, or None if unsupported."""
    if raw[:2] == b"\xff\xd8":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def _detect_ext(raw: bytes, fallback: str) -> str:
    """Detect audio format from magic bytes, falling back to MIME-derived ext."""
    if raw[4:8] == b"ftyp":
        return "m4a"
    if raw[:3] == b"ID3" or raw[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3"
    if raw[:4] == b"OggS":
        return "ogg"
    if raw[:4] == b"RIFF":
        return "wav"
    if raw[:4] == b"fLaC":
        return "flac"
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    return fallback


_RESUME_AUDIO_SYSTEM = (
    "Tu dois résumer en français le message que tu reçois, ce message est une transcription audio."
)
_RESUME_URL_SYSTEM = "Tu dois résumer de façon très brève en français le contenu que tu reçois."
_WHISPER_COST_PER_SEC = 0.0001  # $0.006/min = $0.0001/sec
_PAGE_MAX_BYTES = 2 * 1024 * 1024
_MAX_REDIRECTS = 5


def _extract_url(msg: Message) -> str | None:
    """Extract the first URL from message entities (text or caption)."""
    text = msg.text or msg.caption or ""
    entities = msg.entities or msg.caption_entities or []
    for entity in entities:
        if entity.type == MessageEntityType.URL:
            return text[entity.offset : entity.offset + entity.length]
        if entity.type == MessageEntityType.TEXT_LINK and entity.url:
            return entity.url
    return None


async def _assert_public_url(url: str) -> None:
    """Refuse anything that is not http(s) towards a globally routable address.

    ponytail: resolved once per hop, so a DNS rebind between this check and the connect is not
    covered; pin the resolved IP in the transport if the bot ever fetches on behalf of untrusted
    non-members.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("URL non supportée.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not infos or not all(ipaddress.ip_address(info[4][0]).is_global for info in infos):
        raise ValueError("Adresse non publique refusée.")


async def _fetch_page(url: str) -> str:
    """GET a public page, following redirects by hand so every hop is checked, capped at 2 MB."""
    async with httpx.AsyncClient(
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
    ) as client:
        for _ in range(_MAX_REDIRECTS):
            await _assert_public_url(url)
            async with client.stream("GET", url) as resp:
                if resp.is_redirect:
                    url = str(resp.url.join(resp.headers.get("location", "")))
                    continue
                resp.raise_for_status()
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) >= _PAGE_MAX_BYTES:
                        break  # trafilatura copes with truncated HTML; the summary only uses the head
                return bytes(body[:_PAGE_MAX_BYTES]).decode(resp.encoding or "utf-8", errors="replace")
    raise ValueError("Trop de redirections.")


async def _transcribe_audio(file_id: str, mime_type: str, bot: Bot, api_key: str) -> str:
    """Download audio from Telegram and transcribe with Whisper. Returns transcript text."""
    tg_file = await bot.get_file(file_id)
    assert tg_file.file_path is not None
    buf = await bot.download_file(tg_file.file_path)
    assert buf is not None
    buf.seek(0)
    raw = buf.read()
    if not raw:
        raise ValueError("Downloaded audio file is empty")

    base_mime = mime_type.split(";")[0].strip().lower()
    mime_ext = _MIME_TO_EXT.get(base_mime) or base_mime.split("/")[-1] or "ogg"
    ext = _detect_ext(raw, mime_ext)
    logger.info("transcribe: ext=%s mime=%s size=%d magic=%s", ext, mime_type, len(raw), raw[:8].hex())

    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data={"model": "whisper-1"},
            files={"file": (f"audio.{ext}", raw)},
        )
        if response.is_error:
            logger.error("Whisper response body: %s", response.text)
        response.raise_for_status()
    return response.json()["text"].strip()


def _split_transcription(text: str) -> list[str]:
    """Split transcription text into Telegram-safe HTML chunks."""
    text = html.escape(text)
    first = f"{_S2T_HEADER}<i>{text}</i>"
    if len(first) <= _TG_MAX_LEN:
        return [first]

    parts: list[str] = []
    remaining = text
    part_num = 1
    while remaining:
        prefix = _S2T_HEADER if part_num == 1 else f"<b>Partie {part_num} :</b>\n\n"
        available = _TG_MAX_LEN - len(prefix) - len("<i></i>")
        if len(remaining) <= available:
            parts.append(f"{prefix}<i>{remaining}</i>")
            break
        cut = remaining.rfind(" ", 0, available)
        if cut == -1:
            cut = available
        parts.append(f"{prefix}<i>{remaining[:cut]}</i>")
        remaining = remaining[cut:].lstrip()
        part_num += 1
    return parts


def _audio_of(message: Message | None) -> tuple[str, str, int] | None:
    """(file_id, mime_type, duration) of the voice/audio/audio-document carried by `message`."""
    if message is None:
        return None
    if message.voice:
        return message.voice.file_id, message.voice.mime_type or "audio/ogg", message.voice.duration or 0
    if message.audio:
        return message.audio.file_id, message.audio.mime_type or "audio/mpeg", message.audio.duration or 0
    if message.document and (message.document.mime_type or "").startswith("audio/"):
        return message.document.file_id, message.document.mime_type or "audio/mpeg", 0
    return None


@router.message(Command("s2t"))
async def on_s2t(message: Message) -> None:
    settings = get_settings()
    if not settings.openai_api_key:
        await message.reply("OPENAI_API_KEY non configurée.", parse_mode="HTML")
        return

    replied = message.reply_to_message
    audio = _audio_of(replied)
    if not replied or not audio:
        await message.reply(
            "Merci de faire la commande en utilisant la fonction répondre sur l'audio à transcrire.",
            parse_mode="HTML",
        )
        return
    file_id, mime_type, _ = audio

    status_msg = await replied.reply(
        "<i>Transcription en cours...</i>",
        parse_mode="HTML",
        disable_notification=True,
    )

    try:
        bot = message.bot
        assert bot is not None
        text = await _transcribe_audio(file_id, mime_type, bot, settings.openai_api_key)
    except Exception as exc:
        logger.exception("s2t transcription failed: %s", exc)
        await status_msg.edit_text("Une erreur est survenue lors de la transcription.", parse_mode="HTML")
        return

    parts = _split_transcription(text)
    await status_msg.edit_text(parts[0], parse_mode="HTML")
    for part in parts[1:]:
        await message.answer(part, parse_mode="HTML", disable_notification=True)


@router.message(Command("i2t"))
async def on_i2t(message: Message) -> None:
    settings = get_settings()
    if not settings.anthropic_api_key:
        await message.reply("ANTHROPIC_API_KEY non configurée.", parse_mode="HTML")
        return

    # Resolve file_id: image on the replied-to message first, then on the command message itself
    file_id: str | None = None
    for source in (message.reply_to_message, message):
        if source is None or file_id:
            continue
        if source.photo:
            file_id = max(source.photo, key=lambda p: p.width * p.height).file_id
        elif source.document and (source.document.mime_type or "").startswith("image/"):
            file_id = source.document.file_id
    if not file_id:
        await message.reply(
            "Merci de faire la commande en utilisant la fonction répondre sur l'image à décrire.",
            parse_mode="HTML",
        )
        return

    status_msg = await message.reply(
        "<i>Analyse en cours...</i>",
        parse_mode="HTML",
        disable_notification=True,
    )

    try:
        bot = message.bot
        assert bot is not None
        tg_file = await bot.get_file(file_id)
        if tg_file.file_size and tg_file.file_size > _I2T_MAX_BYTES:
            await status_msg.edit_text("Désolé le fichier est trop grand.", parse_mode="HTML")
            return
        assert tg_file.file_path is not None
        buf = await bot.download_file(tg_file.file_path)
        assert buf is not None
        buf.seek(0)
        raw = buf.read()

        mime = _detect_image_mime(raw)
        if not mime:
            await status_msg.edit_text("Désolé, format non pris en charge.", parse_mode="HTML")
            return

        reply = await complete(
            SMART,
            [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": mime,
                        "data": base64.standard_b64encode(raw).decode(),
                    },
                },
                {"type": "text", "text": _I2T_PROMPT},
            ],
        )
        footer = f"\n\n🫰 - ${reply.cost:.4f} | 🤖 - {reply.model} | 💬 - {reply.tokens} tokens"
        await status_msg.edit_text(html.escape(reply.text) + footer, parse_mode="HTML")

    except Exception as exc:
        logger.exception("i2t analysis failed: %s", exc)
        await status_msg.edit_text("Une erreur est survenue lors de l'analyse.", parse_mode="HTML")


@router.message(Command("resume"))
async def on_resume(message: Message) -> None:
    settings = get_settings()
    if not settings.anthropic_api_key:
        await message.reply("ANTHROPIC_API_KEY non configurée.", parse_mode="HTML")
        return

    bot = message.bot
    assert bot is not None
    replied = message.reply_to_message

    # ── Mode audio ────────────────────────────────────────────────────────────
    audio = _audio_of(replied)
    if replied and audio:
        if not settings.openai_api_key:
            await message.reply("OPENAI_API_KEY non configurée (transcription).", parse_mode="HTML")
            return
        file_id, mime_type, duration = audio
        username = replied.from_user.username if replied.from_user else None
        status_msg = await replied.reply(
            "<i>Résumé en cours...</i>", parse_mode="HTML", disable_notification=True
        )
        try:
            transcription = await _transcribe_audio(file_id, mime_type, bot, settings.openai_api_key)
            reply = await complete(
                SMART,
                transcription,
                system=f"{_RESUME_AUDIO_SYSTEM}\nMessage provenant de : {username or 'inconnu'}",
            )
            whisper_cost = duration * _WHISPER_COST_PER_SEC
            footer = f"\n\n🎙️ - ${whisper_cost:.3f} | 🤖 - {reply.model} | 💬 - {reply.tokens} tokens"
            await status_msg.edit_text(html.escape(reply.text) + footer, parse_mode="HTML")
        except Exception as exc:
            logger.exception("resume audio failed: %s", exc)
            await status_msg.edit_text("Erreur lors du résumé...", parse_mode="HTML")
        return

    # ── Mode URL ──────────────────────────────────────────────────────────────
    url = _extract_url(message)
    if not url and replied:
        url = _extract_url(replied)

    if not url:
        await message.reply(
            "Merci de faire la commande en utilisant la fonction répondre sur l'URL ou l'audio à résumer.",
            parse_mode="HTML",
        )
        return

    status_msg = await message.reply(
        "<i>Résumé en cours du lien...</i>", parse_mode="HTML", disable_notification=True
    )
    try:
        page_html = await _fetch_page(url)

        result_json_str = await asyncio.to_thread(
            trafilatura.extract,
            page_html,
            output_format="json",
            with_metadata=True,
            include_comments=False,
            include_tables=False,
        )
        meta: dict = json.loads(result_json_str) if result_json_str else {}
        plain_text = meta.get("text") or meta.get("raw_text") or page_html[:8000]
        title = meta.get("title") or ""
        site_name = meta.get("sitename") or ""
        image_url = meta.get("image") or ""

        content = f"Titre : {title}\n\n{plain_text[:8000]}" if title else plain_text[:8000]
        reply = await complete(SMART, content, system=_RESUME_URL_SYSTEM)

        footer_parts = []
        if image_url:
            footer_parts.append(f'📸 - <a href="{html.escape(image_url)}">Photo</a>')
        footer_parts += [f"🤖 - {reply.model}", f"💬 - {reply.tokens} tokens"]
        if site_name:
            footer_parts.append(f'🌐 - <a href="{html.escape(url)}">{html.escape(site_name)}</a>')

        await status_msg.edit_text(
            html.escape(reply.text) + "\n\n" + " | ".join(footer_parts),
            parse_mode="HTML",
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except Exception as exc:
        logger.exception("resume URL failed: %s", exc)
        await status_msg.edit_text("Erreur lors du résumé du lien...", parse_mode="HTML")
