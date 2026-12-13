"""Кастом эмодзи, кнопки и общие тексты."""
import logging
import re

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .db import db

# ключ -> обычный эмодзи (показывается, пока не задан кастомный)
EMOJI = {
    "logo": "🌧", "catalog": "🛍", "orders": "📦", "help": "💬", "star": "⭐",
    "ok": "✅", "no": "❌", "wait": "⏳", "admin": "🛠", "stats": "📊",
    "file": "📎", "back": "⬅", "edit": "✏", "add": "➕", "send": "📨",
}

STATUS = {
    "review": ("wait", "на оценке"),
    "awaiting_payment": ("star", "ждёт оплаты"),
    "paid": ("edit", "оплачен, в работе"),
    "done": ("ok", "готов"),
    "rejected": ("no", "отклонён"),
    "refunded": ("back", "возврат"),
}


def custom_id(key: str) -> str | None:
    return db.data["emoji"].get(key) if db.data["custom_emoji"] else None


def e(key: str) -> str:
    """Эмодзи для HTML-текста."""
    emoji_id = custom_id(key)
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{EMOJI[key]}</tg-emoji>'
    return EMOJI[key]


def btn(text: str, data: str, key: str | None = None) -> InlineKeyboardButton:
    emoji_id = custom_id(key) if key else None
    if emoji_id:
        return InlineKeyboardButton(text=text, callback_data=data, icon_custom_emoji_id=emoji_id)
    label = f"{EMOJI[key]} {text}" if key else text
    return InlineKeyboardButton(text=label, callback_data=data)


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[r if isinstance(r, list) else [r] for r in rows])


def strip_custom(method):
    """Копия запроса без кастом эмодзи или None, если их в нём не было."""
    update = {}
    for field in ("text", "caption"):
        value = getattr(method, field, None)
        if isinstance(value, str) and "<tg-emoji" in value:
            update[field] = re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", value)
    markup = getattr(method, "reply_markup", None)
    if isinstance(markup, InlineKeyboardMarkup):
        rows = markup.inline_keyboard
        if any(b.icon_custom_emoji_id for row in rows for b in row):
            update["reply_markup"] = InlineKeyboardMarkup(inline_keyboard=[
                [b.model_copy(update={"icon_custom_emoji_id": None}) for b in row] for row in rows])
    return method.model_copy(update=update) if update else None


async def emoji_fallback(make_request, bot, method):
    """Если Telegram не принял кастом эмодзи, повторяем с обычными, чтобы бот не молчал."""
    try:
        return await make_request(bot, method)
    except TelegramBadRequest as error:
        plain = strip_custom(method)
        if plain is None or "not modified" in str(error):
            raise
        logging.warning("Кастом эмодзи не прошли (%s). Нужен Premium у владельца бота.", error)
        return await make_request(bot, plain)
