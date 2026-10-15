"""Shared helpers for building HTML Telegram user mentions."""

from __future__ import annotations

import html


def mention_html(user_id: int, label: str) -> str:
    """Render an HTML mention link compatible with Telegram parse_mode='HTML'."""
    return f'<a href="tg://user?id={user_id}">{html.escape(label)}</a>'
