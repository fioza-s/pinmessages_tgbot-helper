"""Разбор ссылок Telegram на каналы и их посты."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

_TME_HOSTS = {"t.me", "www.t.me", "telegram.me", "www.telegram.me", "telegram.dog", "www.telegram.dog"}
_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,31}$")


@dataclass(frozen=True)
class ChatLink:
    """Ссылка на канал (или другой чат) Telegram и, возможно, на конкретный пост в нём."""

    username: str | None = None  # публичный: t.me/<username>[/<message_id>] или @username
    chat_id: int | None = None   # приватный: t.me/c/<internal>[/<message_id>] или -100...
    message_id: int | None = None


def parse_chat_link(text: str | None) -> ChatLink | None:
    """Разбирает @username, числовой id канала (-100...) или ссылку t.me/...

    Возвращает None, если это не похоже на ссылку на канал или его пост.
    """
    if not text:
        return None
    text = text.strip()
    if text.startswith("@") and _USERNAME_RE.match(text[1:]):
        return ChatLink(username=text[1:])
    if text.startswith("-100") and text[4:].isdigit():
        return ChatLink(chat_id=int(text))

    candidate = text if "://" in text else f"https://{text}"
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "").lower() not in _TME_HOSTS:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return None

    if parts[0].lower() == "c":
        # t.me/c/<internal_id>[/<message_id>] — приватный канал или супергруппа
        if len(parts) < 2 or not parts[1].isdigit():
            return None
        chat_id = int(f"-100{parts[1]}")
        if len(parts) == 2:
            return ChatLink(chat_id=chat_id)
        if len(parts) != 3 or not parts[2].isdigit() or int(parts[2]) <= 0:
            return None
        return ChatLink(chat_id=chat_id, message_id=int(parts[2]))

    # t.me/<username>[/<message_id>] — публичный канал или другой публичный чат
    username = parts[0]
    if not _USERNAME_RE.match(username):
        return None
    if len(parts) == 1:
        return ChatLink(username=username)
    if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) <= 0:
        return None
    return ChatLink(username=username, message_id=int(parts[1]))
