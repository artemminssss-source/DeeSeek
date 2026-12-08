import asyncio
import aiohttp
import ast
import html
import ipaddress
import secrets
import socket
import json
import logging
import os
import random
import re
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from aiogram import Bot, Dispatcher, F
from aiogram import BaseMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BusinessConnection,
    BusinessMessagesDeleted,
    BufferedInputFile,
    FSInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

# DeeSeek | Telegram bot with store features
# Python 3.10+ | aiogram 3.28+

BOT_TOKEN = os.getenv("BOT_TOKEN", "8834388935:AAFDPfPhUYV76bBeEqJlTxl9ydmh_unC1Vo").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8640373249"))
OWNER_USERNAME = "sosixuyeblan67"
CHANNEL_USERNAME = "DeeSeek_sex"
CHANNEL_URL = "https://t.me/DeeSeek_sex"
BRAND = "DeeSeek"
DB_PATH = os.getenv("DB_PATH", "deeseek.sqlite3")
# Видео туториала хранится рядом с bot.py; имя можно изменить через переменную VIDEO_TUTOR_FILE.
VIDEO_TUTOR_FILE = os.getenv("VIDEO_TUTOR_FILE", "video_tutorial.mp4").strip()
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "CG-3syW5sxpcw9QD7c6SVMoQHL2").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6Lg-dgmIhO8LFb_dSfjTCtziZPZjkZPVemAYPiqMcJT8w").strip()
GEMINI_MODEL = (os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash").removeprefix("models/")

# Тарифы: free (ограничения) → classic → ghost
TIER_PRICES = {
    # Classic
    "classic_week": 25, "classic_month": 60, "classic_year": 150, "classic_forever": 250,
    # Ghost (месяц 200)
    "ghost_week": 50, "ghost_month": 200, "ghost_year": 400, "ghost_forever": 500,
}
TIER_NAMES = {"free": "Free", "classic": "Classic", "ghost": "Ghost"}
DURATION_NAMES = {"week": "Неделя", "month": "Месяц", "year": "Год", "forever": "Навсегда"}
SUB_SECONDS = {"week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}
# Обратная совместимость
SUB_PRICES = {"week": 25, "month": 60, "year": 150, "forever": 250}
SUB_NAMES = DURATION_NAMES
SUB_ALIASES = {
    "10": "week", "49": "month", "111": "year", "672": "forever",
    "неделя": "week", "месяц": "month", "год": "year", "навсегда": "forever",
}
CASE_NAMES = {"medium": "Медиум", "platinum": "Платинум", "gold": "Золото"}
CASE_PRICES = {"medium": 10, "platinum": 45, "gold": 80}
SPAM_MAX_MESSAGES = 400
# Лимиты по тарифам
TIER_LIMITS = {
    "free": {"mute_per_day": 5, "spam_max": 50, "name": "Free"},
    "classic": {"mute_per_day": 50, "spam_max": 200, "name": "Classic"},
    "ghost": {"mute_per_day": 9999, "spam_max": 400, "name": "Ghost"},
}
# Команды Classic+ (.mute/.unmute доступны всем, лимит по тарифу)
CLASSIC_COMMANDS = {
    ".unmute1", ".warn", ".unwarn", ".blink", ".unblink",
    ".safemod", ".unsafemod", ".trigger", ".clear", ".encryption", ".tl",
    ".note", ".remind", ".whois", ".genpass", ".qr", ".spam", ".love",
    ".clone", ".fakechat", ".temp",
}
# Команды только Ghost
GHOST_COMMANDS = {".duel", ".xox"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("deeseek")

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Добавь BOT_TOKEN в Variables на Wispbyte.")

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher(storage=MemoryStorage())

# ── Поддержка цветных кнопок (Bot API 9.4) ──────────────────────────────
_INLINE_BTN_FIELDS = getattr(InlineKeyboardButton, "model_fields", None) or getattr(InlineKeyboardButton, "__fields__", {})
_INLINE_BTN_HAS_STYLE = "style" in _INLINE_BTN_FIELDS
if not _INLINE_BTN_HAS_STYLE:
    log.warning("Ваша версия aiogram не поддерживает color style в InlineKeyboardButton — кнопки будут обычными. Обновите aiogram (3.28+).")


def _make_btn(text: str, callback_data: str, style: Optional[str] = None) -> InlineKeyboardButton:
    # Telegram supports primary/success/danger button colors on recent Bot API clients.
    # Use primary as the default so buttons created without an explicit style are colored too.
    kwargs = {"text": text, "callback_data": callback_data}
    chosen_style = style or "primary"
    if _INLINE_BTN_HAS_STYLE:
        kwargs["style"] = chosen_style
    return InlineKeyboardButton(**kwargs)


DB = sqlite3.connect(DB_PATH, check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA foreign_keys=ON")
DB.executescript(
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT NOT NULL DEFAULT '',
        balance INTEGER NOT NULL DEFAULT 0,
        sub_until INTEGER NOT NULL DEFAULT 0,
        sub_forever INTEGER NOT NULL DEFAULT 0,
        medium INTEGER NOT NULL DEFAULT 0,
        platinum INTEGER NOT NULL DEFAULT 0,
        gold INTEGER NOT NULL DEFAULT 0,
        trial_claimed INTEGER NOT NULL DEFAULT 0,
        trial_until INTEGER NOT NULL DEFAULT 0,
        trial_notified INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS promos (
        code TEXT PRIMARY KEY,
        reward_json TEXT NOT NULL,
        max_uses INTEGER,
        uses INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS promo_uses (
        code TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        used_at INTEGER NOT NULL,
        PRIMARY KEY (code, user_id)
    );

    CREATE TABLE IF NOT EXISTS referrals (
        invited_user_id INTEGER PRIMARY KEY,
        inviter_id INTEGER NOT NULL,
        created_at INTEGER NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id);

    CREATE TABLE IF NOT EXISTS business_expected_deletions (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, message_id)
    );

    CREATE TABLE IF NOT EXISTS business_owners (
        connection_id TEXT PRIMARY KEY,
        owner_id INTEGER NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS business_mutes (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        until_ts INTEGER,
        reason TEXT NOT NULL DEFAULT '',
        moderator_id INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id)
    );

    CREATE TABLE IF NOT EXISTS handled_commands (
        connection_id TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, message_id)
    );

    CREATE TABLE IF NOT EXISTS business_modes (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        mode TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, mode)
    );

    CREATE TABLE IF NOT EXISTS business_chat_stats (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        first_seen INTEGER NOT NULL,
        message_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (connection_id, chat_id)
    );

    CREATE TABLE IF NOT EXISTS business_chat_messages (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        sender_id INTEGER NOT NULL,
        sender_name TEXT NOT NULL DEFAULT '',
        message_text TEXT NOT NULL DEFAULT '',
        message_ts INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, message_id)
    );

    CREATE TABLE IF NOT EXISTS business_warn_rules (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        threshold INTEGER NOT NULL,
        seen_count INTEGER NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id)
    );

    CREATE TABLE IF NOT EXISTS business_triggers (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        trigger_text TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, trigger_text)
    );

    CREATE TABLE IF NOT EXISTS business_notes (
        connection_id TEXT NOT NULL,
        owner_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, owner_id, title)
    );

    CREATE TABLE IF NOT EXISTS business_fast_replies (
        connection_id TEXT NOT NULL,
        owner_id INTEGER NOT NULL,
        reply_key TEXT NOT NULL,
        body TEXT NOT NULL,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, owner_id, reply_key)
    );

    CREATE TABLE IF NOT EXISTS business_reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        connection_id TEXT NOT NULL,
        remind_at INTEGER NOT NULL,
        body TEXT NOT NULL,
        done INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS business_daily_stats (
        connection_id TEXT NOT NULL,
        stat_date TEXT NOT NULL,
        messages INTEGER NOT NULL DEFAULT 0,
        commands INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (connection_id, stat_date)
    );
    """
)
DB.executescript(
    """
    CREATE TABLE IF NOT EXISTS clans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        tag TEXT NOT NULL UNIQUE,
        leader_id INTEGER NOT NULL,
        treasury INTEGER NOT NULL DEFAULT 0,
        slots INTEGER NOT NULL DEFAULT 10,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clan_members (
        clan_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL UNIQUE,
        rank INTEGER NOT NULL DEFAULT 1,
        joined_at INTEGER NOT NULL,
        PRIMARY KEY (clan_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS clan_invites (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clan_id INTEGER NOT NULL,
        inviter_id INTEGER NOT NULL,
        invitee_id INTEGER NOT NULL,
        kind TEXT NOT NULL DEFAULT 'join',
        status TEXT NOT NULL DEFAULT 'pending',
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clan_chat_members (
        user_id INTEGER PRIMARY KEY,
        joined_at INTEGER NOT NULL,
        last_sent INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS clan_war_teams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        clan_id INTEGER NOT NULL,
        leader_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'forming',
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clan_war_players (
        team_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        score INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (team_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS business_fun_profiles (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        owner_id INTEGER NOT NULL,
        level INTEGER NOT NULL DEFAULT 1,
        xp INTEGER NOT NULL DEFAULT 0,
        coins INTEGER NOT NULL DEFAULT 0,
        inventory TEXT NOT NULL DEFAULT '[]',
        persona TEXT NOT NULL DEFAULT '',
        updated_at INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (connection_id, chat_id, owner_id)
    );
    CREATE TABLE IF NOT EXISTS clan_wars (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_a INTEGER NOT NULL,
        team_b INTEGER,
        challenger_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'searching',
        started_at INTEGER,
        ends_at INTEGER,
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS business_filters (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        word TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, word)
    );
    CREATE TABLE IF NOT EXISTS business_aliases (
        connection_id TEXT NOT NULL,
        owner_id INTEGER NOT NULL,
        alias TEXT NOT NULL,
        target TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, owner_id, alias)
    );
    CREATE TABLE IF NOT EXISTS business_auto_replies (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        silence_hours INTEGER NOT NULL DEFAULT 6,
        enabled INTEGER NOT NULL DEFAULT 0,
        last_peer_ts INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (connection_id, chat_id)
    );
    """
)
DB.commit()

# Бессрочные тикеты поддержки: закрыть обращение может только владелец/администратор.
DB.executescript(
    """
    CREATE TABLE IF NOT EXISTS support_tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open',
        created_at INTEGER NOT NULL,
        accepted_at INTEGER,
        closed_at INTEGER,
        closed_by INTEGER
    );
    CREATE INDEX IF NOT EXISTS idx_support_tickets_user_status ON support_tickets(user_id, status);
    CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets(status, created_at);
    CREATE TABLE IF NOT EXISTS support_ticket_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        sender_id INTEGER NOT NULL,
        sender_role TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        FOREIGN KEY(ticket_id) REFERENCES support_tickets(id)
    );
    CREATE INDEX IF NOT EXISTS idx_support_ticket_messages_ticket ON support_ticket_messages(ticket_id, created_at);
    """
)
DB.commit()

# Статистика реальных пользователей: фиксируем только подтверждённые Telegram update
# от обычных аккаунтов (from_user.is_bot == False) в личном чате с ботом.
DB.executescript(
    """
    CREATE TABLE IF NOT EXISTS user_activity (
        user_id INTEGER PRIMARY KEY,
        first_seen INTEGER NOT NULL,
        last_seen INTEGER NOT NULL,
        verified_at INTEGER NOT NULL,
        username TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'private_update'
    );
    CREATE INDEX IF NOT EXISTS idx_user_activity_last_seen ON user_activity(last_seen);
    CREATE TABLE IF NOT EXISTS user_stats_snapshot (
        id INTEGER PRIMARY KEY CHECK(id=1),
        calculated_at INTEGER NOT NULL,
        real_total INTEGER NOT NULL DEFAULT 0,
        active_24h INTEGER NOT NULL DEFAULT 0,
        active_7d INTEGER NOT NULL DEFAULT 0,
        active_30d INTEGER NOT NULL DEFAULT 0
    );
    """
)
DB.commit()

_user_columns = {row[1] for row in DB.execute("PRAGMA table_info(users)").fetchall()}
for _column, _definition in (
    ("trial_claimed", "INTEGER NOT NULL DEFAULT 0"),
    ("trial_until", "INTEGER NOT NULL DEFAULT 0"),
    ("trial_notified", "INTEGER NOT NULL DEFAULT 0"),
    ("sub_tier", "TEXT NOT NULL DEFAULT 'free'"),
    ("mute_uses_day", "TEXT NOT NULL DEFAULT ''"),  # YYYY-MM-DD:count
):
    if _column not in _user_columns:
        DB.execute(f"ALTER TABLE users ADD COLUMN {_column} {_definition}")
DB.commit()


def ensure_user(user_id: int, username: Optional[str] = None) -> sqlite3.Row:
    DB.execute(
        """INSERT INTO users(user_id, username) VALUES (?, ?)
           ON CONFLICT(user_id) DO UPDATE SET username=excluded.username""",
        (user_id, username or ""),
    )
    DB.commit()
    row = DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row


def get_user(user_id: int) -> sqlite3.Row:
    row = DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row if row is not None else ensure_user(user_id)


class RealUserActivityMiddleware(BaseMiddleware):
    """Считает только обычные Telegram-аккаунты, реально написавшие боту в личку."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        chat = getattr(event, "chat", None)
        if chat is None and isinstance(event, CallbackQuery) and event.message:
            chat = getattr(event.message, "chat", None)

        if (
            user is not None
            and not bool(getattr(user, "is_bot", True))
            and chat is not None
            and str(getattr(chat.type, "value", chat.type)) == "private"
        ):
            now = int(time.time())
            username = (getattr(user, "username", None) or "")[:64]
            uid = int(user.id)
            # Событие приходит от Telegram; боты отсекаются по is_bot.
            ensure_user(uid, username)
            DB.execute(
                """INSERT INTO user_activity(user_id, first_seen, last_seen, verified_at, username)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                       last_seen=excluded.last_seen,
                       verified_at=excluded.verified_at,
                       username=excluded.username""",
                (uid, now, now, now, username),
            )
            DB.commit()

        return await handler(event, data)


# Отслеживаем входящие личные сообщения и нажатия кнопок.
_activity_middleware = RealUserActivityMiddleware()
dp.message.outer_middleware(_activity_middleware)
dp.callback_query.outer_middleware(_activity_middleware)


def refresh_real_user_stats() -> dict:
    """Пересчитывает активность по фактическим личным взаимодействиям с ботом."""
    now = int(time.time())
    real_total = int(DB.execute("SELECT COUNT(*) FROM user_activity").fetchone()[0])
    active_24h = int(DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 86400,)).fetchone()[0])
    active_7d = int(DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 7 * 86400,)).fetchone()[0])
    active_30d = int(DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 30 * 86400,)).fetchone()[0])
    DB.execute(
        """INSERT INTO user_stats_snapshot(id, calculated_at, real_total, active_24h, active_7d, active_30d)
           VALUES (1, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET calculated_at=excluded.calculated_at,
             real_total=excluded.real_total, active_24h=excluded.active_24h,
             active_7d=excluded.active_7d, active_30d=excluded.active_30d""",
        (now, real_total, active_24h, active_7d, active_30d),
    )
    DB.commit()
    return {"calculated_at": now, "real_total": real_total, "active_24h": active_24h,
            "active_7d": active_7d, "active_30d": active_30d}


async def real_user_stats_worker():
    """Обновляет агрегаты каждый час; реальные события пишутся сразу middleware."""
    while True:
        try:
            stats = refresh_real_user_stats()
            log.info("Real-user statistics refreshed: %s", stats)
        except Exception:
            log.exception("Не удалось обновить статистику реальных пользователей")
        await asyncio.sleep(3600)


def money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " ₽"


def get_user_tier(user: sqlite3.Row) -> str:
    """Возвращает текущий тариф: free / classic / ghost."""
    now = int(time.time())
    # Активный trial = Ghost на 1 день
    if int(user["trial_claimed"] or 0) and int(user["trial_until"] or 0) > now:
        return "ghost"
    tier = (user["sub_tier"] if "sub_tier" in user.keys() else None) or "free"
    if tier not in ("free", "classic", "ghost"):
        tier = "free"
    if user["sub_forever"]:
        return tier if tier != "free" else "ghost"
    if int(user["sub_until"] or 0) > now:
        return tier if tier != "free" else "classic"
    return "free"


def sub_status(user: sqlite3.Row) -> str:
    now = int(time.time())
    tier = get_user_tier(user)
    tier_label = TIER_NAMES.get(tier, tier)
    if user["sub_forever"] and tier != "free":
        return f"💎 {tier_label} · ♾️ Навсегда"
    if int(user["trial_claimed"] or 0) and int(user["trial_until"] or 0) > now:
        return f"🧪 Ghost (пробный) · до " + datetime.fromtimestamp(user["trial_until"]).strftime("%d.%m.%Y %H:%M")
    if int(user["sub_until"] or 0) > now and tier != "free":
        return f"💎 {tier_label} · до " + datetime.fromtimestamp(user["sub_until"]).strftime("%d.%m.%Y %H:%M")
    return f"🆓 Free · ограничения"


def can_use_command(user: sqlite3.Row, cmd_base: str) -> tuple[bool, str]:
    """Бот полностью бесплатный — все команды открыты."""
    return True, ""


def get_spam_limit(user: sqlite3.Row) -> int:
    return SPAM_MAX_MESSAGES


def check_and_inc_mute(user_id: int) -> tuple[bool, str]:
    """Лимитов мута нет — бот бесплатный без ограничений."""
    return True, ""


def add_subscription(user_id: int, duration: str, tier: str = "classic") -> None:
    ensure_user(user_id)
    user = get_user(user_id)
    if tier not in ("classic", "ghost"):
        tier = "classic"
    if duration == "forever":
        DB.execute(
            "UPDATE users SET sub_forever=1, sub_until=0, sub_tier=? WHERE user_id=?",
            (tier, user_id),
        )
    else:
        start = max(int(time.time()), int(user["sub_until"] or 0))
        DB.execute(
            "UPDATE users SET sub_forever=0, sub_until=?, sub_tier=? WHERE user_id=?",
            (start + SUB_SECONDS[duration], tier, user_id),
        )
    DB.commit()


def add_cash(user_id: int, amount: int) -> None:
    ensure_user(user_id)
    DB.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
    DB.commit()


def register_referral(inviter_id: int, invited_user_id: int) -> bool:
    if inviter_id <= 0 or invited_user_id <= 0 or inviter_id == invited_user_id:
        return False
    inviter = DB.execute("SELECT user_id FROM users WHERE user_id=?", (inviter_id,)).fetchone()
    if not inviter:
        return False
    cur = DB.execute(
        "INSERT OR IGNORE INTO referrals(invited_user_id, inviter_id, created_at) VALUES (?, ?, ?)",
        (invited_user_id, inviter_id, int(time.time())),
    )
    if cur.rowcount != 1:
        DB.commit()
        return False
    DB.execute("UPDATE users SET balance=balance+10 WHERE user_id=?", (inviter_id,))
    DB.commit()
    return True


def add_case(user_id: int, case_type: str, amount: int = 1) -> None:
    if case_type not in CASE_NAMES:
        raise ValueError("Unknown case type")
    ensure_user(user_id)
    DB.execute(f"UPDATE users SET {case_type}={case_type}+? WHERE user_id=?", (amount, user_id))
    DB.commit()


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """Каждая кнопка — (text, callback_data) или (text, callback_data, style).
    style ∈ {"primary", "success", "danger"}. Если стиль не указан — обычная кнопка."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in rows:
        btn_row: list[InlineKeyboardButton] = []
        for btn in row:
            if len(btn) >= 3:
                btn_row.append(_make_btn(btn[0], btn[1], btn[2]))
            else:
                btn_row.append(_make_btn(btn[0], btn[1]))
        keyboard.append(btn_row)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def main_menu(user_id: Optional[int] = None) -> InlineKeyboardMarkup:
    rows = [
        [("👤 Профиль", "profile", "primary"), ("💎 Подписка", "subscriptions", "success")],
        [("🎟 Промокод", "promo", "primary"), ("🎁 Кейсы", "cases", "success")],
        [("👥 Рефералы", "referrals", "primary")],
        [("🏴 Кланы", "clans", "primary"), ("💬 Клановый чат", "clan_chat", "primary")],
    ]
    if user_id is not None and clan_is_leader(user_id):
        rows.append([("⚔️ Клановые битвы", "wars", "danger")])
    rows.append([("🎬 Видео тутор", "video_tutorial", "success")])
    rows.append([("📚 Команды", "commands", "primary"), ("🆘 Техподдержка", "support", "primary")])
    if user_id is not None and OWNER_ID and user_id == OWNER_ID:
        rows.append([("🛠 Тикеты поддержки", "ticket:admin:list", "success")])
    return kb(rows)


def back_home(destination: str = "home", label: str = "↩️ Назад") -> InlineKeyboardMarkup:
    if destination == "home":
        return kb([[("🏠 Главное меню", "home", "primary")]])
    return kb([[(label, destination, "primary")], [("🏠 Главное меню", "home", "primary")]])


async def edit_screen(message: Message, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        await message.answer(text, reply_markup=markup)
    except TelegramAPIError:
        await message.answer(text, reply_markup=markup)


async def business_send(
    message: Message,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    if not message.business_connection_id:
        return
    await bot.send_message(
        chat_id=message.chat.id,
        text=text,
        business_connection_id=message.business_connection_id,
        reply_markup=reply_markup,
    )


async def try_delete_business_message(message: Message) -> bool:
    if not message.business_connection_id:
        return False
    connection_id = message.business_connection_id
    DB.execute(
        "INSERT OR REPLACE INTO business_expected_deletions(connection_id, chat_id, message_id, created_at) VALUES (?, ?, ?, ?)",
        (connection_id, message.chat.id, message.message_id, int(time.time())),
    )
    DB.commit()
    try:
        await bot.delete_business_messages(
            business_connection_id=connection_id,
            message_ids=[message.message_id],
        )
        return True
    except TelegramAPIError as exc:
        DB.execute(
            "DELETE FROM business_expected_deletions WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, message.chat.id, message.message_id),
        )
        DB.commit()
        log.warning("Не удалось удалить сообщение %s: %s", message.message_id, exc)
        return False


def command_already_handled(connection_id: str, message_id: int) -> bool:
    cur = DB.execute(
        "INSERT OR IGNORE INTO handled_commands(connection_id, message_id, created_at) VALUES (?, ?, ?)",
        (connection_id, message_id, int(time.time())),
    )
    DB.commit()
    return cur.rowcount == 0


def business_owner_id(connection_id: str) -> Optional[int]:
    row = DB.execute(
        "SELECT owner_id, is_enabled FROM business_owners WHERE connection_id=?",
        (connection_id,),
    ).fetchone()
    if not row:
        return None
    # Если запись есть, но is_enabled=0 — включаем обратно (частый сбой после рестарта)
    if int(row["is_enabled"] or 0) != 1:
        DB.execute(
            "UPDATE business_owners SET is_enabled=1 WHERE connection_id=?",
            (connection_id,),
        )
        DB.commit()
        log.info("Re-enabled business connection in DB: %s", connection_id)
    return int(row["owner_id"])


def parse_duration(token: str) -> Optional[int]:
    token = token.strip().lower()
    if token in {"forever", "perm", "permanent", "навсегда", "бессрочно", "0"}:
        return 0
    match = re.fullmatch(r"(\d{1,5})(s|sec|сек|m|min|м|мин|h|hr|ч|час|d|д|дн|w|н|нед)", token)
    if not match:
        return None
    number = int(match.group(1))
    unit = match.group(2)
    multipliers = {
        "s": 1, "sec": 1, "сек": 1,
        "m": 60, "min": 60, "м": 60, "мин": 60,
        "h": 3600, "hr": 3600, "ч": 3600, "час": 3600,
        "d": 86400, "д": 86400, "дн": 86400,
        "w": 604800, "н": 604800, "нед": 604800,
    }
    seconds = number * multipliers[unit]
    return seconds if 1 <= seconds <= 365 * 86400 else None


def parse_mute_args(raw: str) -> tuple[Optional[int], str]:
    parts = raw.strip().split()
    if not parts:
        return 0, ""
    last_duration = parse_duration(parts[-1])
    if last_duration is not None:
        reason = " ".join(parts[:-1]).strip()
        return last_duration, reason
    first_duration = parse_duration(parts[0])
    if first_duration is not None:
        reason = " ".join(parts[1:]).strip()
        return first_duration, reason
    return 0, " ".join(parts).strip()


def channel_gate_keyboard() -> InlineKeyboardMarkup:
    return kb([
        [("📢 Подписаться на канал", "channel:open", "primary")],
        [("✅ Я подписался", "channel:check", "success")],
    ])


def trial_keyboard() -> InlineKeyboardMarkup:
    return kb([[("🎁 Получить пробную подписку", "trial:claim", "success")]])


async def is_channel_member(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(f"@{CHANNEL_USERNAME}", user_id)
        raw_status = member.status
        status = str(getattr(raw_status, "value", raw_status)).lower()
        if status in {"creator", "administrator", "member"}:
            return True
        return status == "restricted" and bool(getattr(member, "is_member", False))
    except TelegramAPIError as exc:
        log.warning("Не удалось проверить подписку на @%s: %s", CHANNEL_USERNAME, exc)
        return False


async def show_channel_gate(message: Message, *, edit: bool = False):
    text = (
        "🔒 <b>ДОСТУП К DeeSeek</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Чтобы продолжить, подпишись на наш канал.\n\n"
        "После подписки нажми «Я подписался» — бот проверит её и откроет получение пробного доступа."
    )
    if edit:
        await edit_screen(message, text, channel_gate_keyboard())
    else:
        await message.answer(text, reply_markup=channel_gate_keyboard())


async def show_main_menu(message: Message, *, edit: bool = False):
    text = f"✨ <b>{BRAND.upper()}</b>\n━━━━━━━━━━━━━━━━━━\nВыбирай раздел:"
    markup = main_menu(message.from_user.id if message.from_user else None)
    if edit:
        await edit_screen(message, text, markup)
    else:
        await message.answer(text, reply_markup=markup)


class SupportReplyState(StatesGroup):
    waiting_for_reply = State()


@dp.message(F.text.casefold() == ".menu")
async def cmd_menu(message: Message, state: FSMContext):
    await state.clear()
    user = get_user(message.from_user.id)
    if not user["trial_claimed"]:
        await show_channel_gate(message)
    else:
        await show_main_menu(message)


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    existing_user = DB.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,)).fetchone() is not None
    payload = ""
    if message.text:
        parts = message.text.split(maxsplit=1)
        if len(parts) > 1:
            payload = parts[1].strip()

    u = ensure_user(user_id, message.from_user.username)

    if not existing_user and payload.startswith("ref_"):
        try:
            inviter_id = int(payload[4:])
        except ValueError:
            inviter_id = 0
        if register_referral(inviter_id, user_id):
            try:
                await bot.send_message(
                    inviter_id,
                    "🎉 <b>Новый реферал!</b>\n"
                    f"Друг запустил DeeSeek по твоей ссылке. На баланс начислено <b>{money(10)}</b>.\n"
                    f"Всего приглашено: <b>{DB.execute('SELECT COUNT(*) FROM referrals WHERE inviter_id=?', (inviter_id,)).fetchone()[0]}</b>.",
                )
            except TelegramAPIError as exc:
                log.info("Не удалось отправить уведомление о реферале %s: %s", inviter_id, exc)

    if not u["trial_claimed"]:
        await show_channel_gate(message)
        return
    await show_main_menu(message)


@dp.callback_query(F.data == "channel:open")
async def channel_open(call: CallbackQuery):
    await call.answer()
    await bot.send_message(call.from_user.id, f"Подпишись на канал: {CHANNEL_URL}", disable_web_page_preview=True)


@dp.callback_query(F.data == "channel:check")
async def channel_check(call: CallbackQuery):
    u = get_user(call.from_user.id)
    if u["trial_claimed"]:
        await show_main_menu(call.message, edit=True)
        await call.answer("Доступ уже активирован.")
        return
    if not await is_channel_member(call.from_user.id):
        await call.answer("Сначала подпишись на канал, затем нажми проверку ещё раз.", show_alert=True)
        return
    await edit_screen(
        call.message,
        "✅ <b>ПОДПИСКА ПРОВЕРЕНА</b>\n━━━━━━━━━━━━━━━━━━\nТеперь можешь получить пробный доступ на 24 часа.",
        trial_keyboard(),
    )
    await call.answer()


@dp.callback_query(F.data == "trial:claim")
async def trial_claim(call: CallbackQuery):
    u = get_user(call.from_user.id)
    if u["trial_claimed"]:
        await show_main_menu(call.message, edit=True)
        await call.answer("Пробный период уже был активирован.", show_alert=True)
        return
    if not await is_channel_member(call.from_user.id):
        await edit_screen(call.message, "❌ Сначала подпишись на канал и нажми проверку.", channel_gate_keyboard())
        await call.answer("Подписка не найдена.", show_alert=True)
        return

    now = int(time.time())
    until = now + 86400
    DB.execute(
        "UPDATE users SET trial_claimed=1, trial_until=?, trial_notified=0, sub_until=?, sub_forever=0, sub_tier='ghost' WHERE user_id=? AND trial_claimed=0",
        (until, until, call.from_user.id),
    )
    DB.commit()
    updated = get_user(call.from_user.id)
    if not updated["trial_claimed"]:
        await show_main_menu(call.message, edit=True)
        await call.answer("Пробный период уже был активирован.", show_alert=True)
        return

    await edit_screen(call.message, "<code>Register VPS......</code>", kb([]))
    await asyncio.sleep(0.9)
    await edit_screen(call.message, "<code>Get_key_1d.....</code>", kb([]))
    await asyncio.sleep(0.9)
    await edit_screen(call.message, "<code>OK</code> ✅", kb([]))
    await asyncio.sleep(0.6)
    await edit_screen(
        call.message,
        "🎉 <b>ПРОБНЫЙ GHOST АКТИВИРОВАН</b>\n━━━━━━━━━━━━━━━━━━\n"
        "Тариф <b>Ghost</b> на <b>24 часа</b>.\n"
        "Все команды и без лимитов мута/спама.\n\nОткрываю главное меню…",
        main_menu(),
    )
    await call.answer("Ghost на 1 день активирован!")


@dp.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>")


@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_menu())


@dp.callback_query(F.data == "home")
async def cb_home(call: CallbackQuery, state: FSMContext):
    await state.clear()
    u = get_user(call.from_user.id)
    if not u["trial_claimed"]:
        await show_channel_gate(call.message, edit=True)
    else:
        await show_main_menu(call.message, edit=True)
    await call.answer()


@dp.callback_query(F.data == "commands")
async def cb_commands(call: CallbackQuery):
    await edit_screen(call.message, command_page_text(1), command_page_keyboard(1))
    await call.answer()


@dp.callback_query(F.data == "video_tutorial")
async def cb_video_tutorial(call: CallbackQuery):
    await call.answer()
    # Относительный путь считается от папки, где находится сам bot.py.
    video_path = (
        VIDEO_TUTOR_FILE
        if os.path.isabs(VIDEO_TUTOR_FILE)
        else os.path.join(os.path.dirname(os.path.abspath(__file__)), VIDEO_TUTOR_FILE)
    )

    if not os.path.isfile(video_path):
        await bot.send_message(
            call.from_user.id,
            "⚠️ Видео туториал пока не найден на хостинге.\n"
            "Загрузи файл <code>video_tutorial.mp4</code> в ту же папку, где лежит <code>bot.py</code>.",
        )
        log.warning("Video tutorial file not found: %s", video_path)
        return

    try:
        await bot.send_video(
            chat_id=call.from_user.id,
            video=FSInputFile(video_path),
            caption="🎬 <b>Видео туториал DeeSeek</b>",
        )
    except (TelegramAPIError, OSError) as exc:
        log.exception("Не удалось отправить видео туториал: %s", exc)
        await bot.send_message(
            call.from_user.id,
            "❌ Не удалось отправить видео. Проверь формат и размер файла на хостинге.",
        )


@dp.callback_query(F.data == "support")
async def cb_support(call: CallbackQuery):
    active = DB.execute(
        "SELECT id, status FROM support_tickets WHERE user_id=? AND status IN ('open','accepted') ORDER BY id DESC LIMIT 1",
        (call.from_user.id,),
    ).fetchone()
    if active:
        status = "🟢 Администратор принял обращение." if active["status"] == "accepted" else "🕓 Ожидает принятия администратором."
        text = (
            "🆘 <b>ТЕХПОДДЕРЖКА</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Твой тикет <b>#{active['id']}</b> уже открыт.\n{status}\n\n"
            "Просто отправляй сюда сообщения — они попадут в этот тикет. "
            "Тикет останется открытым, пока администратор его не завершит."
        )
        markup = kb([[ ("↩️ В меню", "home", "primary") ]])
    else:
        text = (
            "🆘 <b>ТЕХПОДДЕРЖКА DEESEEK</b>\n━━━━━━━━━━━━━━━━━━\n"
            "Создай обращение, опиши проблему и дождись ответа администратора.\n\n"
            "⚠️ Закрыть тикет может только администратор."
        )
        markup = kb([[ ("🎫 Создать тикет", "ticket:create", "success") ], [ ("↩️ Назад", "home", "primary") ]])
    await edit_screen(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data == "ticket:create")
async def cb_ticket_create(call: CallbackQuery):
    existing = DB.execute(
        "SELECT id FROM support_tickets WHERE user_id=? AND status IN ('open','accepted') ORDER BY id DESC LIMIT 1",
        (call.from_user.id,),
    ).fetchone()
    if existing:
        await call.answer(f"У тебя уже открыт тикет #{existing['id']}.", show_alert=True)
        return
    user = call.from_user
    now = int(time.time())
    cur = DB.execute(
        "INSERT INTO support_tickets(user_id, username, status, created_at) VALUES (?, ?, 'open', ?)",
        (user.id, user.username or "", now),
    )
    ticket_id = int(cur.lastrowid)
    DB.commit()
    await edit_screen(
        call.message,
        "✅ <b>ТИКЕТ СОЗДАН</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Номер обращения: <b>#{ticket_id}</b>\n"
        "Напиши следующим сообщением, что случилось. Все дальнейшие сообщения в этом чате будут добавляться в тикет.\n\n"
        "Тикет не имеет срока действия и будет закрыт только администратором.",
        kb([[ ("🏠 Главное меню", "home", "primary") ]]),
    )
    try:
        await bot.send_message(
            OWNER_ID,
            "🆕 <b>НОВЫЙ ТИКЕТ</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Тикет: <b>#{ticket_id}</b>\nПользователь: {html.escape(user.full_name)}\n"
            f"Username: @{html.escape(user.username) if user.username else 'не указан'}\nID: <code>{user.id}</code>\n"
            "Статус: ожидает принятия.",
            reply_markup=kb([[ ("✅ Принять", f"ticket:accept:{ticket_id}", "success"), ("📨 Открыть", f"ticket:admin:open:{ticket_id}", "primary") ], [ ("📋 Все тикеты", "ticket:admin:list", "primary") ]]),
        )
    except TelegramAPIError as exc:
        log.error("Не удалось уведомить администратора о тикете #%s: %s", ticket_id, exc)
        await bot.send_message(user.id, "⚠️ Тикет создан, но уведомить администратора не удалось. Попробуй позже.")
    await call.answer("Тикет создан!")


@dp.callback_query(F.data == "ticket:admin:list")
async def cb_ticket_admin_list(call: CallbackQuery):
    if call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    rows = DB.execute(
        "SELECT id, user_id, username, status, created_at FROM support_tickets WHERE status IN ('open','accepted') ORDER BY created_at ASC LIMIT 30"
    ).fetchall()
    if not rows:
        text = "🛠 <b>ТИКЕТЫ ПОДДЕРЖКИ</b>\n━━━━━━━━━━━━━━━━━━\nОткрытых обращений нет."
        markup = kb([[ ("↩️ В меню", "home", "primary") ]])
    else:
        lines = ["🛠 <b>ТИКЕТЫ ПОДДЕРЖКИ</b>", "━━━━━━━━━━━━━━━━━━"]
        buttons = []
        for row in rows:
            status = "🟢 принят" if row["status"] == "accepted" else "🕓 ожидает"
            label = f"#{row['id']} · {row['username'] or row['user_id']} · {status}"
            lines.append(label)
            buttons.append([(label[:60], f"ticket:admin:open:{row['id']}", "primary")])
        buttons.append([("↩️ В меню", "home", "primary")])
        text, markup = "\n".join(lines), kb(buttons)
    await edit_screen(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data.startswith("ticket:admin:open:"))
async def cb_ticket_admin_open(call: CallbackQuery):
    if call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    ticket_id = int(call.data.rsplit(":", 1)[1])
    ticket = DB.execute("SELECT * FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not ticket:
        await call.answer("Тикет не найден.", show_alert=True)
        return
    msgs = DB.execute("SELECT sender_role, body, created_at FROM support_ticket_messages WHERE ticket_id=? ORDER BY id DESC LIMIT 8", (ticket_id,)).fetchall()
    history = "\n\n".join(
        ("👤 Пользователь" if m["sender_role"] == "user" else "🛠 Администратор") + ":\n" + html.escape(m["body"][:900])
        for m in reversed(msgs)
    ) or "Сообщений пока нет."
    status = {"open": "ожидает принятия", "accepted": "принят администратором", "closed": "закрыт"}.get(ticket["status"], ticket["status"])
    rows = []
    if ticket["status"] == "open":
        rows.append([("✅ Принять тикет", f"ticket:accept:{ticket_id}", "success")])
    if ticket["status"] == "accepted":
        rows.append([("✉️ Ответить", f"ticket:reply:{ticket_id}", "primary")])
    if ticket["status"] != "closed":
        rows.append([("🔒 Завершить тикет", f"ticket:close:{ticket_id}", "danger")])
    rows.extend([[ ("📋 Все тикеты", "ticket:admin:list", "primary") ], [ ("🏠 Меню", "home", "primary") ]])
    await edit_screen(
        call.message,
        "🛠 <b>ТИКЕТ #" + str(ticket_id) + "</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Пользователь: <code>{ticket['user_id']}</code>\nСтатус: <b>{status}</b>\n\n{history}",
        kb(rows),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("ticket:accept:"))
async def cb_ticket_accept(call: CallbackQuery):
    if call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    ticket_id = int(call.data.rsplit(":", 1)[1])
    ticket = DB.execute("SELECT * FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not ticket or ticket["status"] == "closed":
        await call.answer("Тикет уже закрыт или не найден.", show_alert=True)
        return
    DB.execute("UPDATE support_tickets SET status='accepted', accepted_at=COALESCE(accepted_at, ?) WHERE id=?", (int(time.time()), ticket_id))
    DB.commit()
    try:
        await bot.send_message(int(ticket["user_id"]), f"🟢 Администратор принял твой тикет <b>#{ticket_id}</b>. Можешь писать сюда — сообщения попадут в поддержку.")
    except TelegramAPIError:
        pass
    await cb_ticket_admin_open(call)


@dp.callback_query(F.data.startswith("ticket:reply:"))
async def cb_ticket_reply(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    ticket_id = int(call.data.rsplit(":", 1)[1])
    ticket = DB.execute("SELECT status FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not ticket or ticket["status"] != "accepted":
        await call.answer("Сначала прими открытый тикет.", show_alert=True)
        return
    await state.set_state(SupportReplyState.waiting_for_reply)
    await state.update_data(support_ticket_id=ticket_id)
    await call.message.answer(f"✉️ Напиши ответ для тикета <b>#{ticket_id}</b>. Для отмены отправь /cancel.")
    await call.answer("Жду текст ответа.")


@dp.message(SupportReplyState.waiting_for_reply)
async def support_admin_send_reply(message: Message, state: FSMContext):
    if not message.from_user or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    body = (message.text or message.caption or "").strip()
    if body.casefold() == "/cancel":
        await state.clear()
        await message.answer("Ответ отменён. Тикет остался открытым.")
        return
    if not body:
        await message.answer("Отправь текстовое сообщение.")
        return
    data = await state.get_data()
    ticket_id = int(data.get("support_ticket_id", 0))
    ticket = DB.execute("SELECT user_id, status FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not ticket or ticket["status"] != "accepted":
        await state.clear()
        await message.answer("Тикет уже закрыт или не найден.")
        return
    DB.execute("INSERT INTO support_ticket_messages(ticket_id, sender_id, sender_role, body, created_at) VALUES (?, ?, 'admin', ?, ?)", (ticket_id, OWNER_ID, body[:4000], int(time.time())))
    DB.commit()
    try:
        await bot.send_message(int(ticket["user_id"]), f"🛠 <b>Ответ поддержки · тикет #{ticket_id}</b>\n\n{html.escape(body[:4000])}")
        await message.answer(f"✅ Ответ отправлен пользователю по тикету #{ticket_id}.")
    except TelegramAPIError as exc:
        await message.answer(f"⚠️ Не удалось отправить ответ: {html.escape(str(exc)[:300])}")
    await state.clear()


@dp.callback_query(F.data.startswith("ticket:close:"))
async def cb_ticket_close(call: CallbackQuery):
    if call.from_user.id != OWNER_ID:
        await call.answer("Закрыть тикет может только администратор.", show_alert=True)
        return
    ticket_id = int(call.data.rsplit(":", 1)[1])
    ticket = DB.execute("SELECT user_id, status FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
    if not ticket or ticket["status"] == "closed":
        await call.answer("Тикет уже закрыт или не найден.", show_alert=True)
        return
    DB.execute("UPDATE support_tickets SET status='closed', closed_at=?, closed_by=? WHERE id=?", (int(time.time()), OWNER_ID, ticket_id))
    DB.commit()
    try:
        await bot.send_message(int(ticket["user_id"]), f"🔒 Тикет <b>#{ticket_id}</b> завершён администратором. Если появится новый вопрос, создай новое обращение через меню.")
    except TelegramAPIError:
        pass
    await edit_screen(call.message, f"✅ Тикет <b>#{ticket_id}</b> закрыт. Пользователь уведомлён.", kb([[ ("📋 Все тикеты", "ticket:admin:list", "primary") ], [ ("🏠 Меню", "home", "primary") ]]))
    await call.answer("Тикет закрыт.")


@dp.message(F.text, F.chat.type == "private", ~F.text.startswith("/"))
async def support_user_message_router(message: Message):
    if not message.from_user or message.from_user.id == OWNER_ID:
        return
    ticket = DB.execute(
        "SELECT id, status FROM support_tickets WHERE user_id=? AND status IN ('open','accepted') ORDER BY id DESC LIMIT 1",
        (message.from_user.id,),
    ).fetchone()
    if not ticket:
        return
    body = (message.text or message.caption or "").strip()
    if not body:
        return
    ticket_id = int(ticket["id"])
    DB.execute("INSERT INTO support_ticket_messages(ticket_id, sender_id, sender_role, body, created_at) VALUES (?, ?, 'user', ?, ?)", (ticket_id, message.from_user.id, body[:4000], int(time.time())))
    DB.commit()
    if ticket["status"] == "open":
        notice = "🕓 <b>Новое сообщение в ожидающем тикете</b>"
    else:
        notice = "📩 <b>Новое сообщение в тикете</b>"
    try:
        await bot.send_message(
            OWNER_ID,
            f"{notice} <b>#{ticket_id}</b>\nОт: {html.escape(message.from_user.full_name)} (<code>{message.from_user.id}</code>)\n\n{html.escape(body[:3500])}",
            reply_markup=kb([[ ("📨 Открыть тикет", f"ticket:admin:open:{ticket_id}", "primary") ]]),
        )
    except TelegramAPIError as exc:
        log.warning("Не удалось переслать сообщение тикета #%s: %s", ticket_id, exc)
    await message.answer(f"✅ Сообщение добавлено в тикет <b>#{ticket_id}</b>. Ответ администратора придёт сюда.")


@dp.callback_query(F.data == "profile")
async def cb_profile(call: CallbackQuery):
    u = get_user(call.from_user.id)
    username = "@" + html.escape(u["username"]) if u["username"] else "не указан"
    referral_count = DB.execute("SELECT COUNT(*) FROM referrals WHERE inviter_id=?", (call.from_user.id,)).fetchone()[0]
    text = (
        "👤 <b>ПРОФИЛЬ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"▫️ Ник: <b>{username}</b>\n"
        f"▫️ ID: <code>{call.from_user.id}</code>\n"
        f"▫️ Статус: <b>🆓 Бесплатно · без ограничений</b>\n"
        f"▫️ Баланс: <b>{money(u['balance'])}</b>\n"
        f"▫️ Приглашено друзей: <b>{referral_count}</b>"
    )
    await edit_screen(call.message, text, kb([
        [("👥 Пригласить друга · +10 ₽", "referrals", "success")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "referrals")
async def cb_referrals(call: CallbackQuery):
    user_id = call.from_user.id
    count = DB.execute("SELECT COUNT(*) FROM referrals WHERE inviter_id=?", (user_id,)).fetchone()[0]
    me = await bot.get_me()
    if not me.username:
        await call.answer("У бота не задан username, ссылку создать не удалось.", show_alert=True)
        return
    link = f"https://t.me/{me.username}?start=ref_{user_id}"
    text = (
        "👥 <b>РЕФЕРАЛЬНАЯ ПРОГРАММА</b>\n━━━━━━━━━━━━━━━━━━\n"
        "Приглашай друзей по своей персональной ссылке.\n\n"
        f"🔗 Твоя ссылка:\n<a href=\"{link}\">{link}</a>\n\n"
        f"👤 Приглашено друзей: <b>{count}</b>\n"
        f"💰 Заработано по рефералам: <b>{money(count * 10)}</b>\n\n"
        "За каждого нового пользователя, который впервые запускает бота по твоей ссылке, начисляется <b>10 ₽</b>. "
        "Каждый Telegram-аккаунт может принести награду только один раз. Уже зарегистрированные пользователи не засчитываются."
    )
    await edit_screen(call.message, text, kb([
        [("🔗 Открыть свою ссылку", "referrals:link", "primary")],
        [("↩️ В профиль", "profile", "primary")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "referrals:link")
async def cb_referrals_link(call: CallbackQuery):
    me = await bot.get_me()
    if not me.username:
        await call.answer("У бота не задан username.", show_alert=True)
        return
    link = f"https://t.me/{me.username}?start=ref_{call.from_user.id}"
    await call.answer("Ссылка показана в сообщении.")
    await bot.send_message(
        call.from_user.id,
        "🔗 <b>Твоя реферальная ссылка</b>\nНажми на неё, чтобы открыть, или скопируй:\n" +
        f"<a href=\"{link}\">{link}</a>",
        disable_web_page_preview=True,
    )


@dp.callback_query(F.data == "subscriptions")
async def cb_subscriptions(call: CallbackQuery):
    text = (
        "🆓 <b>DEESEEK — ПОЛНОСТЬЮ БЕСПЛАТНО</b>\n━━━━━━━━━━━━━━━━━━\n\n"
        "Платных тарифов больше нет.\n"
        "Все команды открыты без ограничений:\n"
        "• мут, spam, модерация\n"
        "• шифрование, QR, заметки\n"
        "• дуэли, крестики-нолики, .temp\n\n"
        "Просто пользуйся ✨"
    )
    await edit_screen(
        call.message,
        text,
        kb([[("🏠 Главное меню", "home", "primary")]]),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("tier:"))
async def cb_tier_select(call: CallbackQuery):
    tier = (call.data or "").split(":", 1)[1]
    if tier not in ("classic", "ghost"):
        await call.answer("Неизвестный тариф.", show_alert=True)
        return
    title = "Classic" if tier == "classic" else "Ghost"
    prefix = f"{tier}_"
    prices = {k.split("_", 1)[1]: v for k, v in TIER_PRICES.items() if k.startswith(prefix)}
    text = (
        f"💎 <b>{title}</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Выбери срок:\n\n"
        f"🗓 Неделя — {prices.get('week', 0)} ₽\n"
        f"📅 Месяц — {prices.get('month', 0)} ₽\n"
        f"🌟 Год — {prices.get('year', 0)} ₽\n"
        f"♾️ Навсегда — {prices.get('forever', 0)} ₽"
    )
    await edit_screen(
        call.message,
        text,
        kb([
            [(f"🗓 Неделя · {prices.get('week', 0)} ₽", f"subbuy:{tier}:week", "success"),
             (f"📅 Месяц · {prices.get('month', 0)} ₽", f"subbuy:{tier}:month", "success")],
            [(f"🌟 Год · {prices.get('year', 0)} ₽", f"subbuy:{tier}:year", "success"),
             (f"♾️ Навсегда · {prices.get('forever', 0)} ₽", f"subbuy:{tier}:forever", "success")],
            [("↩️ К тарифам", "subscriptions", "primary")],
        ]),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("subbuy:"))
async def cb_buy_tier(call: CallbackQuery):
    parts = (call.data or "").split(":")
    if len(parts) != 3:
        await call.answer("Ошибка данных.", show_alert=True)
        return
    tier, duration = parts[1], parts[2]
    key = f"{tier}_{duration}"
    if key not in TIER_PRICES or duration not in DURATION_NAMES:
        await call.answer("Неизвестный тариф/срок.", show_alert=True)
        return

    price = TIER_PRICES[key]
    u = get_user(call.from_user.id)
    if u["balance"] < price:
        await edit_screen(
            call.message,
            "❌ <b>НЕ ХВАТАЕТ БАЛАНСА</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Тариф: {TIER_NAMES.get(tier, tier)} · {DURATION_NAMES[duration]}\n"
            f"Стоимость: {money(price)}\n"
            f"Баланс: {money(u['balance'])}\n\n"
            "Пополнение — через поддержку.",
            kb([[("🆘 Пополнить баланс", "support", "danger")], [("↩️ К тарифам", "subscriptions", "primary")]]),
        )
        await call.answer()
        return

    cur = DB.execute(
        "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
        (price, call.from_user.id, price),
    )
    DB.commit()
    if cur.rowcount != 1:
        await call.answer("Баланс уже изменился. Открой профиль ещё раз.", show_alert=True)
        return

    add_subscription(call.from_user.id, duration, tier=tier)
    await edit_screen(
        call.message,
        "✅ <b>ТАРИФ АКТИВИРОВАН</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Тариф: <b>{TIER_NAMES.get(tier, tier)}</b>\n"
        f"Срок: <b>{DURATION_NAMES[duration]}</b>\n"
        f"Списано: <b>{money(price)}</b>\n\n"
        "Спасибо за покупку!",
        back_home(),
    )
    await call.answer("Тариф активирован!")


@dp.callback_query(F.data == "cases")
async def cb_cases(call: CallbackQuery):
    u = get_user(call.from_user.id)
    owned = sum(int(u[k]) for k in CASE_NAMES)
    rows = [
        [("📦 Медиум · 10 ₽", "case:medium", "success"), ("💠 Платинум · 45 ₽", "case:platinum", "success")],
        [("🥇 Золото · 80 ₽", "case:gold", "success")],
    ]
    if owned > 0:
        rows.append([("🎒 Инвентарь кейсов", "case_inventory", "primary")])
    rows.append([("↩️ Назад", "home", "primary")])
    await edit_screen(
        call.message,
        "🎁 <b>МАГАЗИН КЕЙСОВ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Баланс: <b>{money(u['balance'])}</b>\n\n"
        "📦 Медиум — 10 ₽\n💠 Платинум — 45 ₽\n🥇 Золото — 80 ₽\n\n"
        + (f"В инвентаре кейсов: <b>{owned}</b>" if owned else "У тебя пока нет кейсов. Кнопка открытия появится после покупки."),
        kb(rows),
    )
    await call.answer()


@dp.callback_query(F.data == "case_inventory")
async def cb_case_inventory(call: CallbackQuery):
    u = get_user(call.from_user.id)
    owned = [(key, name, int(u[key])) for key, name in CASE_NAMES.items() if int(u[key]) > 0]
    if not owned:
        await edit_screen(
            call.message,
            "🎒 <b>ИНВЕНТАРЬ КЕЙСОВ</b>\n━━━━━━━━━━━━━━━━━━\n"
            "У тебя пока нет кейсов. Сначала купи любой кейс в магазине.",
            kb([[("🛍 Магазин кейсов", "cases", "primary")]]),
        )
        await call.answer()
        return
    rows = [[(f"🎁 {name} · {count} шт.", f"open_case:{key}", "success")] for key, name, count in owned]
    rows += [[("↩️ Назад в кейсы", "cases", "primary")]]
    text = "🎒 <b>ИНВЕНТАРЬ КЕЙСОВ</b>\n━━━━━━━━━━━━━━━━━━\n" + "\n".join(
        f"{CASE_NAMES[key]}: <b>{count}</b>" for key, _, count in owned
    ) + "\n\nВыбери кейс для открытия:"
    await edit_screen(call.message, text, kb(rows))
    await call.answer()


def roll_case_reward() -> dict:
    prizes = [
        ({"type": "cash", "amount": 5}, 32),
        ({"type": "cash", "amount": 10}, 25),
        ({"type": "cash", "amount": 20}, 18),
        ({"type": "case", "case": "medium", "amount": 1}, 12),
        ({"type": "cash", "amount": 50}, 7),
        ({"type": "cash", "amount": 100}, 3),
        ({"type": "case", "case": "platinum", "amount": 1}, 2),
        ({"type": "case", "case": "gold", "amount": 1}, 1),
    ]
    return random.choices([p for p, _ in prizes], weights=[w for _, w in prizes], k=1)[0]


@dp.callback_query(F.data.startswith("case:"))
async def cb_case_buy(call: CallbackQuery):
    case_type = call.data.split(":", 1)[1]
    if case_type not in CASE_NAMES:
        await call.answer("Неизвестный кейс.", show_alert=True)
        return
    user_id = call.from_user.id
    price = CASE_PRICES[case_type]
    u = get_user(user_id)

    if int(u[case_type]) > 0:
        await edit_screen(
            call.message,
            f"🎁 <b>КЕЙС «{CASE_NAMES[case_type].upper()}»</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"У тебя уже есть таких кейсов: <b>{u[case_type]}</b>.\n"
            "Открыть один сейчас?",
            kb([
                [("🎁 Открыть кейс", f"open_case:{case_type}", "success")],
                [("🎒 Инвентарь", "case_inventory", "primary")],
                [("↩️ Назад в кейсы", "cases", "primary")],
            ]),
        )
        await call.answer()
        return

    cur = DB.execute(
        "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
        (price, user_id, price),
    )
    DB.commit()
    if cur.rowcount != 1:
        await edit_screen(
            call.message,
            "❌ <b>НЕ ХВАТАЕТ БАЛАНСА</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Кейс: {CASE_NAMES[case_type]}\nСтоимость: {money(price)}\n"
            f"Твой баланс: {money(u['balance'])}\n\nПополнение — через поддержку.",
            kb([[("🆘 Пополнить баланс", "support", "danger")], [("↩️ Назад в кейсы", "cases", "primary")]]),
        )
        await call.answer()
        return

    add_case(user_id, case_type)
    await edit_screen(
        call.message,
        f"✅ <b>КЕЙС «{CASE_NAMES[case_type].upper()}» КУПЛЕН</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Цена: <b>{money(price)}</b>\n\nКейс добавлен в твой инвентарь.",
        kb([[("🎒 Открыть инвентарь", "case_inventory", "primary")], [("↩️ Назад в кейсы", "cases", "primary")]]),
    )
    await call.answer("Кейс куплен!")


@dp.callback_query(F.data.startswith("open_case:"))
async def cb_case_open(call: CallbackQuery):
    case_type = call.data.split(":", 1)[1]
    if case_type not in CASE_NAMES:
        await call.answer("Неизвестный кейс.", show_alert=True)
        return

    user_id = call.from_user.id
    cur = DB.execute(
        f"UPDATE users SET {case_type}={case_type}-1 WHERE user_id=? AND {case_type}>0",
        (user_id,),
    )
    DB.commit()
    if cur.rowcount != 1:
        await edit_screen(
            call.message,
            "❌ Такого кейса в инвентаре нет.",
            kb([[("🛍 Магазин кейсов", "cases", "primary")]]),
        )
        await call.answer()
        return

    reward = roll_case_reward()
    if reward["type"] == "cash":
        add_cash(user_id, reward["amount"])
        prize_text = f"💰 {money(reward['amount'])} зачислено на баланс"
    else:
        add_case(user_id, reward["case"], reward["amount"])
        prize_text = f"🎁 Кейс «{CASE_NAMES[reward['case']]}» × {reward['amount']}"

    await edit_screen(
        call.message,
        f"🎉 <b>КЕЙС «{CASE_NAMES[case_type].upper()}» ОТКРЫТ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Твоя награда:\n<b>{prize_text}</b>",
        kb([[("🎒 Инвентарь кейсов", "case_inventory", "primary")], [("↩️ Назад в кейсы", "cases", "primary")]]),
    )
    await call.answer("Кейс открыт!")


class PromoState(StatesGroup):
    entering = State()


class CreatePromoState(StatesGroup):
    code = State()
    reward_type = State()
    cash_amount = State()
    duration = State()
    case_type = State()
    case_amount = State()
    limit = State()
    editing_rewards = State()


@dp.callback_query(F.data == "promo")
async def cb_promo(call: CallbackQuery, state: FSMContext):
    await state.set_state(PromoState.entering)
    await edit_screen(
        call.message,
        "🎟 <b>ПРОМОКОД</b>\n━━━━━━━━━━━━━━━━━━\n"
        "Каждый промокод можно активировать один раз на аккаунт.",
        kb([[("✍️ Ввести промокод", "promo_enter", "primary")], [("↩️ Назад", "home", "primary")]]),
    )
    await call.answer()


@dp.callback_query(F.data == "promo_enter")
async def cb_promo_enter(call: CallbackQuery, state: FSMContext):
    await state.set_state(PromoState.entering)
    await edit_screen(call.message, "✍️ Отправь промокод сообщением.", back_home())
    await call.answer()


@dp.message(PromoState.entering)
async def redeem_promo(message: Message, state: FSMContext):
    code = (message.text or "").strip().upper()
    if not code:
        await message.answer("Отправь текст промокода.")
        return
    user_id = message.from_user.id
    ensure_user(user_id, message.from_user.username)

    try:
        DB.execute("BEGIN IMMEDIATE")
        promo = DB.execute("SELECT * FROM promos WHERE code=?", (code,)).fetchone()
        if not promo:
            DB.rollback()
            await message.answer("❌ Промокод не найден.", reply_markup=main_menu())
            await state.clear()
            return
        used = DB.execute(
            "SELECT 1 FROM promo_uses WHERE code=? AND user_id=?", (code, user_id)
        ).fetchone()
        if used:
            DB.rollback()
            await message.answer("⚠️ Ты уже активировал этот промокод.", reply_markup=main_menu())
            await state.clear()
            return
        if promo["max_uses"] is not None and promo["uses"] >= promo["max_uses"]:
            DB.rollback()
            await message.answer("❌ Лимит активаций этого промокода закончился.", reply_markup=main_menu())
            await state.clear()
            return

        reward_data = json.loads(promo["reward_json"])
        rewards = reward_data.get("rewards", []) if reward_data.get("type") == "multi" else [reward_data]
        if not rewards:
            raise ValueError("Пустой список наград промокода")
        prize_lines = []
        for reward in rewards:
            if reward["type"] == "cash":
                amount = int(reward["amount"])
                DB.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
                prize_lines.append(f"💰 {money(amount)} на баланс")
            elif reward["type"] == "sub":
                duration = reward["duration"]
                tier = reward.get("tier") or "classic"
                if tier not in ("classic", "ghost"):
                    tier = "classic"
                if duration == "random":
                    seconds = random.randint(1, 30) * 86400
                    user = get_user(user_id)
                    start = max(int(time.time()), int(user["sub_until"] or 0))
                    DB.execute(
                        "UPDATE users SET sub_until=?, sub_forever=0, sub_tier=? WHERE user_id=?",
                        (start + seconds, tier, user_id),
                    )
                    prize_lines.append(f"💎 {TIER_NAMES[tier]} на {seconds // 86400} дн.")
                elif duration == "forever":
                    DB.execute(
                        "UPDATE users SET sub_forever=1, sub_until=0, sub_tier=? WHERE user_id=?",
                        (tier, user_id),
                    )
                    prize_lines.append(f"💎 {TIER_NAMES[tier]} · навсегда")
                elif duration in SUB_SECONDS:
                    add_subscription(user_id, duration, tier=tier)
                    prize_lines.append(f"💎 {TIER_NAMES[tier]} · {SUB_NAMES[duration]}")
                else:
                    raise ValueError("Некорректный срок в награде")
            elif reward["type"] == "case" and reward.get("case") in CASE_NAMES:
                amount = int(reward["amount"])
                DB.execute(
                    f"UPDATE users SET {reward['case']}={reward['case']}+? WHERE user_id=?",
                    (amount, user_id),
                )
                prize_lines.append(f"🎁 {CASE_NAMES[reward['case']]} × {amount}")
            else:
                raise ValueError("Некорректная награда промокода")
        prize = "\n".join(prize_lines)

        DB.execute("INSERT INTO promo_uses(code, user_id, used_at) VALUES (?, ?, ?)", (code, user_id, int(time.time())))
        DB.execute("UPDATE promos SET uses=uses+1 WHERE code=?", (code,))
        DB.commit()
    except Exception as exc:
        DB.rollback()
        log.exception("Promo redeem failed: %s", exc)
        await message.answer("❌ Не удалось активировать код. Попробуй позже.", reply_markup=main_menu())
        await state.clear()
        return

    await message.answer(
        f"✅ <b>ПРОМОКОД АКТИВИРОВАН</b>\n━━━━━━━━━━━━━━━━━━\n{prize}",
        reply_markup=main_menu(),
    )
    await state.clear()


@dp.message(Command("sab"))
async def owner_sab(message: Message):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    args = (message.text or "").split()
    # /sab ID classic week  |  /sab ID ghost month  |  /sab ID week (classic по умолчанию)
    if len(args) not in (3, 4):
        await message.answer(
            "Использование:\n"
            "<code>/sab ID classic week</code>\n"
            "<code>/sab ID ghost month</code>\n"
            "<code>/sab ID week</code> — по умолчанию Classic\n\n"
            "Тарифы: classic, ghost\n"
            "Сроки: week, month, year, forever\n"
            "Алиасы срока: 10 / 49 / 111 / 672"
        )
        return
    try:
        target_id = int(args[1])
    except ValueError:
        await message.answer("ID пользователя должен быть числом.")
        return
    if len(args) == 4:
        tier = args[2].lower()
        duration_raw = args[3].lower()
    else:
        tier = "classic"
        duration_raw = args[2].lower()
    if tier not in ("classic", "ghost"):
        await message.answer("Тариф: classic или ghost.")
        return
    duration = SUB_ALIASES.get(duration_raw, duration_raw)
    if duration not in SUB_NAMES:
        await message.answer("Неизвестный срок. week / month / year / forever")
        return
    ensure_user(target_id)
    add_subscription(target_id, duration, tier=tier)
    label = f"{TIER_NAMES[tier]} · {SUB_NAMES[duration]}"
    await message.answer(f"✅ Выдан тариф <b>{label}</b> пользователю <code>{target_id}</code>.")
    try:
        await bot.send_message(target_id, f"💎 Тебе выдан тариф <b>{label}</b>!")
    except TelegramAPIError:
        pass


@dp.message(Command("givecash"))
async def owner_givecash(message: Message):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    args = (message.text or "").split()
    if len(args) != 3:
        await message.answer("Использование: <code>/givecash ID СУММА</code>")
        return
    try:
        target_id, amount = int(args[1]), int(args[2])
        if target_id <= 0 or not 1 <= amount <= 100000000:
            raise ValueError
    except ValueError:
        await message.answer("Нужны корректный ID и сумма от 1 до 100 000 000.")
        return
    add_cash(target_id, amount)
    await message.answer(f"✅ Начислено {money(amount)} пользователю <code>{target_id}</code>.")
    try:
        await bot.send_message(target_id, f"💰 Тебе начислено {money(amount)}!")
    except TelegramAPIError:
        pass



@dp.message(Command("new"))
async def owner_broadcast(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    # Support: /new text | photo/video with caption /new [...] | reply /new to any message
    if message.reply_to_message:
        src = message.reply_to_message
        payload_text = (src.text or src.caption or "").strip()
    else:
        src = message
        raw = (message.text or message.caption or "").strip()
        parts = raw.split(maxsplit=1)
        payload_text = parts[1].strip() if len(parts) > 1 else ""

    has_photo = bool(getattr(src, "photo", None))
    has_video = bool(getattr(src, "video", None))
    has_animation = bool(getattr(src, "animation", None))
    has_document = bool(getattr(src, "document", None))

    if not payload_text and not (has_photo or has_video or has_animation or has_document):
        await message.answer(
            "Использование:\n"
            "• <code>/new текст рассылки</code>\n"
            "• отправь фото/видео с подписью <code>/new текст</code>\n"
            "• или ответь <code>/new</code> на сообщение с текстом/медиа — оно уйдёт всем пользователям."
        )
        return

    users = DB.execute("SELECT user_id FROM users").fetchall()
    total = len(users)
    if total == 0:
        await message.answer("В базе пока нет пользователей.")
        return

    await message.answer(f"📣 Начинаю рассылку для <b>{total}</b> пользователей…")
    sent_ok = 0
    sent_fail = 0
    for row in users:
        uid = int(row["user_id"])
        try:
            if has_photo:
                file_id = src.photo[-1].file_id
                await bot.send_photo(uid, photo=file_id, caption=payload_text or None)
            elif has_video:
                await bot.send_video(uid, video=src.video.file_id, caption=payload_text or None)
            elif has_animation:
                await bot.send_animation(uid, animation=src.animation.file_id, caption=payload_text or None)
            elif has_document:
                await bot.send_document(uid, document=src.document.file_id, caption=payload_text or None)
            else:
                await bot.send_message(uid, payload_text)
            sent_ok += 1
        except TelegramAPIError:
            sent_fail += 1
        except Exception as exc:
            log.warning("Broadcast to %s failed: %s", uid, exc)
            sent_fail += 1
        await asyncio.sleep(0.05)
    await message.answer(
        f"✅ <b>РАССЫЛКА ЗАВЕРШЕНА</b>\n"
        f"Успешно: <b>{sent_ok}</b>\n"
        f"Не доставлено: <b>{sent_fail}</b>\n"
        f"Всего в базе: <b>{total}</b>"
    )


@dp.message(Command("stat"))
async def owner_stat(message: Message):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    now = int(time.time())
    real_stats = refresh_real_user_stats()
    total_users = real_stats["real_total"]
    with_username = DB.execute("SELECT COUNT(*) FROM user_activity WHERE username!=''").fetchone()[0]
    total_balance = DB.execute("SELECT COALESCE(SUM(balance),0) FROM users").fetchone()[0]
    forever_subs = DB.execute("SELECT COUNT(*) FROM users WHERE sub_forever=1").fetchone()[0]
    active_subs = DB.execute(
        "SELECT COUNT(*) FROM users WHERE sub_forever=1 OR sub_until>? OR trial_until>?",
        (now, now),
    ).fetchone()[0]
    trial_active = DB.execute(
        "SELECT COUNT(*) FROM users WHERE trial_claimed=1 AND trial_until>?",
        (now,),
    ).fetchone()[0]
    trial_claimed = DB.execute("SELECT COUNT(*) FROM users WHERE trial_claimed=1").fetchone()[0]
    referrals_total = DB.execute("SELECT COUNT(*) FROM referrals").fetchone()[0]
    unique_inviters = DB.execute("SELECT COUNT(DISTINCT inviter_id) FROM referrals").fetchone()[0]
    top_inviters = DB.execute(
        "SELECT inviter_id, COUNT(*) AS cnt FROM referrals GROUP BY inviter_id ORDER BY cnt DESC LIMIT 10"
    ).fetchall()
    clans_count = DB.execute("SELECT COUNT(*) FROM clans").fetchone()[0]
    clan_members = DB.execute("SELECT COUNT(*) FROM clan_members").fetchone()[0]
    promos = DB.execute("SELECT COUNT(*) FROM promos").fetchone()[0]
    promo_uses = DB.execute("SELECT COUNT(*) FROM promo_uses").fetchone()[0]
    business_conns = DB.execute("SELECT COUNT(*) FROM business_owners WHERE is_enabled=1").fetchone()[0]
    cases_owned = DB.execute(
        "SELECT COALESCE(SUM(medium),0)+COALESCE(SUM(platinum),0)+COALESCE(SUM(gold),0) FROM users"
    ).fetchone()[0]

    lines = [
        "📊 <b>СТАТИСТИКА DeeSeek</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👥 Реальных пользователей: <b>{total_users}</b>",
        f"   с username: <b>{with_username}</b>",
        f"🟢 Активны за 24 часа: <b>{real_stats['active_24h']}</b>",
        f"📅 Активны за 7 дней: <b>{real_stats['active_7d']}</b>",
        f"🗓 Активны за 30 дней: <b>{real_stats['active_30d']}</b>",
        f"💰 Суммарный баланс: <b>{money(int(total_balance))}</b>",
        f"💎 Активных подписок: <b>{active_subs}</b>",
        f"   навсегда: <b>{forever_subs}</b>",
        f"🧪 Пробных (активных / всего взяли): <b>{trial_active}</b> / <b>{trial_claimed}</b>",
        f"🎁 Кейсов на руках: <b>{cases_owned}</b>",
        "",
        f"👥 Рефералов всего: <b>{referrals_total}</b>",
        f"   уникальных пригласивших: <b>{unique_inviters}</b>",
    ]
    if top_inviters:
        lines.append("   Топ пригласивших:")
        for row in top_inviters:
            lines.append(f"   • <code>{row['inviter_id']}</code> — <b>{row['cnt']}</b>")
    lines.extend([
        "",
        f"🏴 Кланов: <b>{clans_count}</b> · участников: <b>{clan_members}</b>",
        f"🎟 Промокодов: <b>{promos}</b> · активаций: <b>{promo_uses}</b>",
        f"💼 Business-подключений (вкл.): <b>{business_conns}</b>",
        f"🕒 Сейчас: <code>{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}</code>",
    ])

    # Optional detailed user list (capped)
    sample = DB.execute(
        """SELECT a.user_id, a.username, a.last_seen, u.balance, u.sub_forever, u.sub_until, u.trial_until
           FROM user_activity a LEFT JOIN users u ON u.user_id=a.user_id
           ORDER BY a.last_seen DESC LIMIT 30"""
    ).fetchall()
    if sample:
        lines.append("")
        lines.append("📋 <b>Последние реальные пользователи (до 30)</b>")
        for u in sample:
            uname = ("@" + u["username"]) if u["username"] else "—"
            if u["sub_forever"]:
                sub = "♾️"
            elif int(u["sub_until"] or 0) > now:
                sub = "✅"
            elif int(u["trial_until"] or 0) > now:
                sub = "🧪"
            else:
                sub = "Free"
            last_seen = datetime.fromtimestamp(int(u["last_seen"])).strftime("%d.%m %H:%M")
            lines.append(f"• <code>{u['user_id']}</code> {html.escape(uname)} · {last_seen} · {sub}")
    lines.extend([
        "",
        f"🔄 Пересчёт: <code>{datetime.fromtimestamp(real_stats['calculated_at']).strftime('%d.%m.%Y %H:%M:%S')}</code>",
        "ℹ️ Учитываются обычные Telegram-аккаунты, которые взаимодействовали с ботом в личке. Боты и записи без реального взаимодействия не считаются.",
    ])

    text_out = "\n".join(lines)
    # Telegram message limit ~4096
    if len(text_out) > 3900:
        text_out = text_out[:3900] + "\n…"
    await message.answer(text_out)


@dp.message(Command("create_promo"))
async def owner_create_promo(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    await state.clear()
    await state.set_state(CreatePromoState.code)
    await message.answer("Введи промокод, который начинается с #. Например: <code>#WELCOME</code>")


@dp.message(CreatePromoState.code)
async def owner_create_promo_code(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    code = (message.text or "").strip().upper()
    if not re.fullmatch(r"#[A-ZА-ЯЁ0-9_-]{2,40}", code):
        await message.answer("Неверный формат. Пример: <code>#WELCOME</code>")
        return
    if DB.execute("SELECT 1 FROM promos WHERE code=?", (code,)).fetchone():
        await message.answer("Такой промокод уже существует.")
        return
    await state.update_data(code=code, rewards=[])
    await show_reward_type_picker(message, state)


async def show_reward_type_picker(message: Message, state: FSMContext):
    await state.set_state(CreatePromoState.reward_type)
    await edit_screen(message, "Выбери приз, который добавить в промокод:", kb([
        [("💰 Деньги", "promo_create:cash", "success")],
        [("💎 Подписка", "promo_create:sub", "success")],
        [("🎁 Кейсы", "promo_create:case", "success")],
    ]))


async def show_promo_reward_editor(message: Message, state: FSMContext):
    data = await state.get_data()
    rewards = data.get("rewards", [])
    if not rewards:
        summary = "Пока призы не добавлены."
    else:
        lines = []
        for i, reward in enumerate(rewards, 1):
            if reward["type"] == "cash":
                label = f"💰 {money(int(reward['amount']))}"
            elif reward["type"] == "sub":
                tier_l = TIER_NAMES.get(reward.get("tier") or "classic", "Classic")
                dur_l = "случайно 1–30 дней" if reward["duration"] == "random" else SUB_NAMES.get(reward["duration"], reward["duration"])
                label = f"💎 {tier_l} · {dur_l}"
            else:
                label = f"🎁 {CASE_NAMES[reward['case']]} × {reward['amount']}"
            lines.append(f"{i}. {label}")
        summary = "\n".join(lines)
    await state.set_state(CreatePromoState.editing_rewards)
    await message.answer(
        f"🎟 <b>ПРОМОКОД {html.escape(data['code'])}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"<b>Призы:</b>\n{summary}\n\n"
        "Можешь добавить несколько разных призов. Когда закончишь, нажми «Сохранить».",
        reply_markup=kb([
            [("➕ Добавить ещё приз", "promo_add_prize", "primary")],
            [("💾 Сохранить промокод", "promo_save", "success")],
            [("❌ Отмена", "promo_cancel", "danger")],
        ]),
    )


@dp.callback_query(F.data == "promo_cancel", CreatePromoState.editing_rewards)
async def owner_promo_cancel(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    await state.clear()
    await call.message.edit_text("Создание промокода отменено.")
    await call.answer()


@dp.callback_query(F.data == "promo_add_prize", CreatePromoState.editing_rewards)
async def owner_promo_add_prize(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    await show_reward_type_picker(call.message, state)
    await call.answer()


@dp.callback_query(F.data == "promo_save", CreatePromoState.editing_rewards)
async def owner_promo_save_start(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    data = await state.get_data()
    if not data.get("rewards"):
        await call.answer("Сначала добавь хотя бы один приз.", show_alert=True)
        return
    await state.set_state(CreatePromoState.limit)
    await call.message.answer("Укажи лимит активаций: число от 1 до 1 000 000 или 0 для бесконечного лимита.")
    await call.answer()


@dp.callback_query(F.data.startswith("promo_create:"), CreatePromoState.reward_type)
async def owner_create_reward_type(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    kind = call.data.split(":", 1)[1]
    await state.update_data(reward_type=kind)
    if kind == "cash":
        await state.set_state(CreatePromoState.cash_amount)
        await call.message.edit_text("Введи сумму денежного приза в рублях.")
    elif kind == "sub":
        await state.set_state(CreatePromoState.duration)
        await call.message.edit_text(
            "Выбери тариф для промокода:",
            reply_markup=kb([
                [("⭐ Classic", "promo_tier:classic", "primary"), ("👻 Ghost", "promo_tier:ghost", "success")],
            ]),
        )
    elif kind == "case":
        await state.set_state(CreatePromoState.case_type)
        await call.message.edit_text("Выбери приз-кейс:", reply_markup=kb([
            [("Медиум", "promo_case:medium", "success"), ("Платинум", "promo_case:platinum", "success")],
            [("Золото", "promo_case:gold", "success")],
        ]))
    else:
        await call.answer("Неизвестная награда.", show_alert=True)
        return
    await call.answer()


async def append_promo_reward(message: Message, state: FSMContext, reward: dict):
    data = await state.get_data()
    rewards = list(data.get("rewards", []))
    rewards.append(reward)
    await state.update_data(rewards=rewards)
    await show_promo_reward_editor(message, state)


@dp.message(CreatePromoState.cash_amount)
async def owner_promo_cash(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    try:
        amount = int((message.text or "").strip())
        if not 1 <= amount <= 100000000:
            raise ValueError
    except ValueError:
        await message.answer("Введи целое число от 1 до 100 000 000.")
        return
    await append_promo_reward(message, state, {"type": "cash", "amount": amount})


@dp.callback_query(F.data.startswith("promo_tier:"), CreatePromoState.duration)
async def owner_promo_tier(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    tier = call.data.split(":", 1)[1]
    if tier not in ("classic", "ghost"):
        await call.answer("Неизвестный тариф.", show_alert=True)
        return
    await state.update_data(promo_tier=tier)
    await call.message.edit_text(
        f"Тариф: <b>{TIER_NAMES[tier]}</b>\nВыбери срок:",
        reply_markup=kb([
            [("Неделя", "promo_duration:week", "success"), ("Месяц", "promo_duration:month", "success")],
            [("Год", "promo_duration:year", "success"), ("Навсегда", "promo_duration:forever", "success")],
            [("🎲 Случайно 1–30 дней", "promo_duration:random", "primary")],
        ]),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("promo_duration:"), CreatePromoState.duration)
async def owner_promo_duration(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    duration = call.data.split(":", 1)[1]
    if duration not in {"week", "month", "year", "forever", "random"}:
        await call.answer("Неизвестный срок.", show_alert=True)
        return
    data = await state.get_data()
    tier = data.get("promo_tier") or "classic"
    await call.message.edit_text(f"Приз добавлен: {TIER_NAMES.get(tier, tier)} · {duration}")
    await append_promo_reward(call.message, state, {"type": "sub", "duration": duration, "tier": tier})
    await call.answer()


@dp.callback_query(F.data.startswith("promo_case:"), CreatePromoState.case_type)
async def owner_promo_case_type(call: CallbackQuery, state: FSMContext):
    if not OWNER_ID or call.from_user.id != OWNER_ID:
        await call.answer("Нет доступа.", show_alert=True)
        return
    case_type = call.data.split(":", 1)[1]
    if case_type not in CASE_NAMES:
        await call.answer("Неизвестный кейс.", show_alert=True)
        return
    await state.update_data(case_type=case_type)
    await state.set_state(CreatePromoState.case_amount)
    await call.message.edit_text("Сколько кейсов этого типа добавить в приз? От 1 до 1000.")
    await call.answer()


@dp.message(CreatePromoState.case_amount)
async def owner_promo_case_amount(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    try:
        amount = int((message.text or "").strip())
        if not 1 <= amount <= 1000:
            raise ValueError
    except ValueError:
        await message.answer("Введи число от 1 до 1000.")
        return
    data = await state.get_data()
    await append_promo_reward(message, state, {"type": "case", "case": data["case_type"], "amount": amount})


@dp.message(CreatePromoState.limit)
async def owner_promo_limit(message: Message, state: FSMContext):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        await state.clear()
        return
    try:
        limit = int((message.text or "").strip())
        if not 0 <= limit <= 1000000:
            raise ValueError
    except ValueError:
        await message.answer("Введи число от 0 до 1 000 000.")
        return
    data = await state.get_data()
    rewards = data.get("rewards", [])
    if not rewards:
        await state.clear()
        await message.answer("Промокод не сохранён: в нём нет призов.")
        return
    max_uses = None if limit == 0 else limit
    reward_json = {"type": "multi", "rewards": rewards}
    DB.execute(
        "INSERT INTO promos(code, reward_json, max_uses, uses, created_at) VALUES (?, ?, ?, 0, ?)",
        (data["code"], json.dumps(reward_json, ensure_ascii=False), max_uses, int(time.time())),
    )
    DB.commit()
    await message.answer(
        "✅ <b>ПРОМОКОД СОЗДАН</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Код: <code>{html.escape(data['code'])}</code>\n"
        f"Количество призов: <b>{len(rewards)}</b>\n"
        f"Лимит активаций: {'∞' if max_uses is None else max_uses}",
        reply_markup=main_menu(),
    )
    await state.clear()


ANIME_REPLACEMENTS = [
    (r"(?i)\bпривет\b", "ня~ привет"),
    (r"(?i)\bпока\b", "ня~ пока-пока"),
    (r"(?i)\bспасибо\b", "аригато"),
    (r"(?i)\bпожалуйста\b", "до: итасимасите"),
    (r"(?i)\bлюблю\b", "очень-очень люблю"),
    (r"(?i)\bда\b", "хай"),
    (r"(?i)\bнет\b", "и-иэ"),
    (r"(?i)\bхорошо\b", "йош~ хорошо"),
    (r"(?i)\bкруто\b", "сугой"),
    (r"(?i)\bмилый\b", "кавайный"),
    (r"(?i)\bмилая\b", "кавайная"),
]
ANIME_ENDINGS = [" ✨", " (｡•̀ᴗ-)✧", " nya~ ฅ^•ﻌ•^ฅ", " 💗", " ☆⌒(≧▽​° )"]


def get_fun_profile(connection_id: str, chat_id: int, owner_id: int):
    DB.execute(
        "INSERT OR IGNORE INTO business_fun_profiles(connection_id, chat_id, owner_id, updated_at) VALUES (?, ?, ?, ?)",
        (connection_id, chat_id, owner_id, int(time.time())),
    )
    DB.commit()
    return DB.execute(
        "SELECT * FROM business_fun_profiles WHERE connection_id=? AND chat_id=? AND owner_id=?",
        (connection_id, chat_id, owner_id),
    ).fetchone()


def add_fun_xp(connection_id: str, chat_id: int, owner_id: int, amount: int):
    profile = get_fun_profile(connection_id, chat_id, owner_id)
    xp = int(profile["xp"]) + amount
    level = max(1, 1 + xp // 100)
    DB.execute(
        "UPDATE business_fun_profiles SET xp=?, level=?, updated_at=? WHERE connection_id=? AND chat_id=? AND owner_id=?",
        (xp, level, int(time.time()), connection_id, chat_id, owner_id),
    )
    DB.commit()
    return get_fun_profile(connection_id, chat_id, owner_id)


def business_mode_enabled(connection_id: str, chat_id: int, mode: str) -> bool:
    row = DB.execute(
        "SELECT enabled FROM business_modes WHERE connection_id=? AND chat_id=? AND mode=?",
        (connection_id, chat_id, mode),
    ).fetchone()
    return bool(row and row["enabled"])


TRIGGER_PENDING: set[tuple[str, int, int]] = set()
LINK_RE = re.compile(r"(?i)(?:https?://|www\.)\S+|\b[a-z0-9][a-z0-9.-]*\.(?:com|net|org|ru|lv|lt|io|gg|me|co|info|xyz|dev|app|eu|tv)(?:/\S*)?")


def message_contains_link(message: Message, content: str) -> bool:
    if content and LINK_RE.search(content):
        return True
    entities = list(getattr(message, "entities", None) or []) + list(getattr(message, "caption_entities", None) or [])
    return any(getattr(entity, "type", "") in {"url", "text_link"} for entity in entities)


def set_business_mode(connection_id: str, chat_id: int, mode: str, enabled: bool) -> None:
    DB.execute(
        "INSERT INTO business_modes(connection_id, chat_id, mode, enabled, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(connection_id, chat_id, mode) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at",
        (connection_id, chat_id, mode, int(enabled), int(time.time())),
    )
    DB.commit()


def record_business_message(message: Message, content: str) -> None:
    connection_id = message.business_connection_id
    sender = message.from_user or getattr(message, "sender_business_bot", None)
    if not connection_id or not sender:
        return
    now = int(time.time())
    display_name = " ".join(x for x in (getattr(sender, "first_name", ""), getattr(sender, "last_name", "")) if x).strip()
    username = getattr(sender, "username", None)
    if username:
        display_name += f" (@{username})"
    if not display_name:
        display_name = "Business bot"
    cur = DB.execute(
        "INSERT OR IGNORE INTO business_chat_messages(connection_id, chat_id, message_id, sender_id, sender_name, message_text, message_ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (connection_id, message.chat.id, message.message_id, sender.id, display_name[:200], (content or "[сообщение без текста]")[:4000], now),
    )
    DB.execute(
        "INSERT INTO business_chat_stats(connection_id, chat_id, first_seen, message_count) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(connection_id, chat_id) DO UPDATE SET message_count=message_count+excluded.message_count",
        (connection_id, message.chat.id, now, 1 if cur.rowcount else 0),
    )
    bump_daily_stat(connection_id, "messages", 1)
    DB.execute(
        "DELETE FROM business_chat_messages WHERE connection_id=? AND chat_id=? AND message_id NOT IN "
        "(SELECT message_id FROM business_chat_messages WHERE connection_id=? AND chat_id=? ORDER BY message_ts DESC LIMIT 5000)",
        (connection_id, message.chat.id, connection_id, message.chat.id),
    )
    DB.commit()


async def archive_deleted_message(message: Message, reason: str) -> None:
    connection_id = message.business_connection_id
    owner_id = (business_owner_id(connection_id) or OWNER_ID) if connection_id else None
    if not connection_id or not owner_id or not business_mode_enabled(connection_id, message.chat.id, "safemod"):
        return
    sender = message.from_user
    name = " ".join(x for x in (sender.first_name, sender.last_name) if x).strip() if sender else "Неизвестный"
    username = f" (@{sender.username})" if sender and sender.username else ""
    sender_id = sender.id if sender else 0
    body = message.text or message.caption or "[медиа/сообщение без текста]"
    notice = (
        "🛡️ <b>SAFEMOD • УДАЛЁННОЕ СООБЩЕНИЕ</b>\n"
        f"Причина: <b>{html.escape(reason)}</b>\n"
        f"Чат ID: <code>{message.chat.id}</code>\n"
        f"От кого: {html.escape(name + username)}\n"
        f"ID отправителя: <code>{sender_id}</code>\n"
        f"Время: <code>{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}</code>\n\n"
        f"<blockquote>{html.escape(body[:3500])}</blockquote>"
    )
    try:
        await bot.send_message(owner_id, notice)
    except TelegramAPIError as exc:
        log.info("Safemod archive could not be delivered to %s: %s", owner_id, exc)


async def auto_delete_business_message(message: Message, reason: str) -> None:
    removed = await try_delete_business_message(message)
    if removed and message.business_connection_id:
        bump_daily_stat(message.business_connection_id, "deleted", 1)
    await archive_deleted_message(message, reason)


async def add_trigger_words(connection_id: str, chat_id: int, raw: str) -> int:
    words = [w.strip().casefold() for w in re.split(r"[,;\n]", raw) if w.strip()]
    words = words[:1000]
    for word in words:
        DB.execute(
            "INSERT OR IGNORE INTO business_triggers(connection_id, chat_id, trigger_text, created_at) VALUES (?, ?, ?, ?)",
            (connection_id, chat_id, word[:120], int(time.time())),
        )
    DB.commit()
    return len(words)


def transform_anime(text: str) -> str:
    result = html.escape(text)
    for pattern, replacement in ANIME_REPLACEMENTS:
        result = re.sub(pattern, replacement, result)
    if result and result[-1] not in ".!?…~✨💗☆":
        result += random.choice(ANIME_ENDINGS)
    elif result:
        result += random.choice([" ✨", " 💗", " (｡•̀ᴗ-)✧"])
    return result


def bump_daily_stat(connection_id: str, metric: str, amount: int = 1) -> None:
    if metric not in {"messages", "commands", "deleted"}:
        return
    stat_date = datetime.now().strftime("%Y-%m-%d")
    DB.execute(
        "INSERT INTO business_daily_stats(connection_id, stat_date, messages, commands, deleted) VALUES (?, ?, 0, 0, 0) "
        f"ON CONFLICT(connection_id, stat_date) DO UPDATE SET {metric}={metric}+excluded.{metric}",
        (connection_id, stat_date),
    )
    DB.execute(
        f"UPDATE business_daily_stats SET {metric}={metric}+? WHERE connection_id=? AND stat_date=?",
        (amount, connection_id, stat_date),
    )
    DB.commit()


def safe_calculate(expression: str):
    if len(expression) > 120:
        raise ValueError("Слишком длинное выражение.")
    tree = ast.parse(expression, mode="eval")
    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if abs(node.value) > 10**15:
                raise ValueError("Слишком большое число.")
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("Степень ограничена числом 10.")
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ValueError("На ноль делить нельзя.")
            result = {ast.Add: lambda: left + right, ast.Sub: lambda: left - right,
                      ast.Mult: lambda: left * right, ast.Div: lambda: left / right,
                      ast.FloorDiv: lambda: left // right, ast.Mod: lambda: left % right,
                      ast.Pow: lambda: left ** right}[type(node.op)]()
            if isinstance(result, (int, float)) and (abs(result) > 10**30):
                raise ValueError("Слишком большой результат.")
            return result
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = walk(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        raise ValueError("Разрешены только числа, скобки и операции + - * / // % **.")
    return walk(tree)


async def gemini_answer(prompt: str) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY не задан в переменных окружения Wispbyte.")
    if not prompt.strip():
        raise ValueError("Напиши вопрос после .ai.")

    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt[:12000]}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 1400},
    }
    timeout = aiohttp.ClientTimeout(total=22, connect=8, sock_read=17)

    models = []
    for model in (GEMINI_MODEL, "gemini-3.6-flash", "gemini-3.5-flash-lite"):
        clean_model = model.strip().removeprefix("models/")
        if clean_model and clean_model not in models:
            models.append(clean_model)

    last_error = "Gemini API временно недоступен."
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for model_index, model in enumerate(models):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            max_attempts = 2 if model_index == 0 else 1
            for attempt in range(max_attempts):
                try:
                    async with session.post(url, headers=headers, json=payload) as response:
                        try:
                            data = await response.json(content_type=None)
                        except (ValueError, aiohttp.ContentTypeError):
                            data = {}
                        if response.status >= 400:
                            err = data.get("error", {}) if isinstance(data, dict) else {}
                            message = str(err.get("message", "Gemini API вернул ошибку"))[:220]
                            last_error = f"Gemini API: {response.status} — {message}"
                            if response.status in (500, 502, 503, 504):
                                log.warning("Gemini model %s returned %s (attempt %s)", model, response.status, attempt + 1)
                                if attempt + 1 < max_attempts:
                                    await asyncio.sleep(1.0)
                                    continue
                                break
                            raise RuntimeError(last_error)

                    candidates = data.get("candidates", []) if isinstance(data, dict) else []
                    parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
                    answer = "\n".join(str(part.get("text", "")) for part in parts if part.get("text"))
                    if answer.strip():
                        return answer.strip()[:3900]
                    last_error = "Gemini не вернул текст. Возможно, запрос заблокирован фильтром безопасности."
                    break
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    last_error = f"Gemini временно недоступен: {type(exc).__name__}"
                    log.warning("Gemini connection error for %s (attempt %s): %s", model, attempt + 1, exc)
                    if attempt + 1 < max_attempts:
                        await asyncio.sleep(1.0)
                        continue
                    break

    raise RuntimeError(last_error)


async def shorten_url(long_url: str) -> str:
    timeout = aiohttp.ClientTimeout(total=15, connect=6, sock_read=8)
    errors = []
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "DeeSeekBot/1.0"}) as session:
        try:
            async with session.get(
                "https://is.gd/create.php",
                params={"format": "simple", "url": long_url},
            ) as response:
                body = (await response.text()).strip()
                if response.status < 400 and body.startswith(("https://", "http://")) and " " not in body:
                    return body
                errors.append(f"is.gd HTTP {response.status}: {body[:120]}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            errors.append(f"is.gd: {type(exc).__name__}")

        try:
            async with session.get(
                "https://tinyurl.com/api-create.php",
                params={"url": long_url},
            ) as response:
                body = (await response.text()).strip()
                if response.status < 400 and body.startswith(("https://", "http://")) and " " not in body and not body.lower().startswith("error"):
                    return body
                errors.append(f"TinyURL HTTP {response.status}: {body[:120]}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            errors.append(f"TinyURL: {type(exc).__name__}")

        try:
            async with session.post(
                "https://cleanuri.com/api/v1/shorten",
                data={"url": long_url},
            ) as response:
                data = await response.json(content_type=None)
                candidate = data.get("result_url") if isinstance(data, dict) else None
                if response.status < 400 and isinstance(candidate, str) and candidate.startswith(("https://", "http://")):
                    return candidate
                errors.append(f"CleanURI HTTP {response.status}: {str(data)[:120]}")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            errors.append(f"CleanURI: {type(exc).__name__}")

    raise RuntimeError("Не сработали сервисы сокращения: " + "; ".join(errors))


async def fetch_qr_bytes(payload: str) -> bytes:
    if not payload.strip():
        raise ValueError("Текст для QR пустой.")
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            "https://api.qrserver.com/v1/create-qr-code/",
            params={"size": "600x600", "format": "png", "data": payload[:2500]},
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            data = await response.read()
    if not content_type.startswith("image/") or not data:
        raise RuntimeError("Сервис QR не вернул картинку.")
    return data


# ── Кланы и клановые битвы ──────────────────────────────────────────────
CLAN_RANKS = {
    1: "Отшитый",
    2: "Освоившийся",
    3: "Блатной",
    4: "Вор",
    5: "Глава",
    6: "Вор В законе",
}
CLAN_CHAT_COOLDOWN = 10
CLAN_WAR_SECONDS = 9 * 60
CLAN_START_TREASURY = 50
CLAN_MAX_SLOTS = 50


class ClanCreateState(StatesGroup):
    name = State()
    tag = State()
    confirm = State()


class ClanMoneyState(StatesGroup):
    deposit = State()


class ClanInviteState(StatesGroup):
    target = State()


class ClanPlayerInviteState(StatesGroup):
    target = State()


class ClanAdvertState(StatesGroup):
    text = State()


def clan_member(user_id: int):
    return DB.execute(
        "SELECT c.*, m.rank FROM clan_members m JOIN clans c ON c.id=m.clan_id WHERE m.user_id=?",
        (user_id,),
    ).fetchone()


def clan_is_leader(user_id: int) -> bool:
    row = clan_member(user_id)
    return bool(row and int(row["leader_id"]) == user_id and int(row["rank"]) == 6)


def clan_rank(user_id: int) -> int:
    row = clan_member(user_id)
    return int(row["rank"]) if row else 0


def clan_has_permission(user_id: int, minimum_rank: int) -> bool:
    return clan_rank(user_id) >= minimum_rank


def clan_menu_markup(user_id: int) -> InlineKeyboardMarkup:
    member = clan_member(user_id)
    if not member:
        return kb([[("➕ Создать клан", "clan_create", "success")],
                   [("📋 Список кланов", "clan_list", "primary")],
                   [("🏠 Главное меню", "home", "primary")]])
    rows = [
        [("👥 Участники", "clan_members", "primary"), ("💰 Пополнить казну", "clan_deposit", "success")],
        [("📋 Список кланов", "clan_list", "primary")],
    ]
    if int(member["rank"]) >= 2:
        rows.append([("📣 Реклама клана", "clan_advert", "primary")])
    if int(member["rank"]) >= 3:
        rows.append([("📨 Пригласить игрока", "clan_player_invite", "primary")])
    if int(member["rank"]) >= 5:
        rows.append([("🧤 Ограбить казну", "clan_rob", "danger")])
    if int(member["rank"]) == 6 and int(member["leader_id"]) == user_id:
        rows.extend([
            [("🛠 Улучшения", "clan_upgrades", "primary"), ("⚙️ Управление кланом", "clan_manage", "primary")],
            [("⚔️ Клановые битвы", "wars", "danger")],
        ])
    rows.append([("🚪 Покинуть клан", "clan_leave", "danger")])
    rows.append([("🏠 Главное меню", "home", "primary")])
    return kb(rows)


def clan_screen_text(member) -> str:
    clan_id = int(member["id"])
    count = DB.execute("SELECT COUNT(*) FROM clan_members WHERE clan_id=?", (clan_id,)).fetchone()[0]
    return (
        f"🏴 <b>{html.escape(member['name'])}</b> [{html.escape(member['tag'])}]\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"💰 Казна: <b>{money(int(member['treasury']))}</b>\n"
        f"👥 Участники: <b>{count}/{int(member['slots'])}</b>\n"
        f"🎖 Твой ранг: <b>{CLAN_RANKS.get(int(member['rank']), 'Неизвестно')}</b>\n"
        f"👑 Лидер: <code>{int(member['leader_id'])}</code>"
    )


async def show_my_clan(message: Message, user_id: int, edit: bool = True):
    member = clan_member(user_id)
    if not member:
        text = "🏴 <b>МОЙ КЛАН</b>\n━━━━━━━━━━━━━━━━━━\nУ тебя пока нет клана. Создай свой или выбери клан из списка."
        markup = clan_menu_markup(user_id)
    else:
        text = clan_screen_text(member)
        markup = clan_menu_markup(user_id)
    if edit:
        await edit_screen(message, text, markup)
    else:
        await message.answer(text, reply_markup=markup)


async def clan_dm(user_id: int, text: str, reply_markup=None):
    try:
        await bot.send_message(user_id, text, reply_markup=reply_markup)
    except TelegramAPIError as exc:
        log.info("Не удалось отправить клановое сообщение пользователю %s: %s", user_id, exc)


def clan_id_for_user(user_id: int) -> Optional[int]:
    row = DB.execute("SELECT clan_id FROM clan_members WHERE user_id=?", (user_id,)).fetchone()
    return int(row["clan_id"]) if row else None


@dp.callback_query(F.data == "clans")
async def clans_root(call: CallbackQuery):
    await edit_screen(call.message, "🏴 <b>КЛАНЫ</b>\n━━━━━━━━━━━━━━━━━━\nВыбери раздел:", kb([
        [("👤 Мой клан", "clan_mine", "primary")],
        [("📋 Список кланов", "clan_list", "primary")],
        [("➕ Создать клан", "clan_create", "success")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "clan_mine")
async def clan_mine(call: CallbackQuery):
    await show_my_clan(call.message, call.from_user.id)
    await call.answer()


@dp.callback_query(F.data == "clan_create")
async def clan_create_start(call: CallbackQuery, state: FSMContext):
    if clan_member(call.from_user.id):
        await call.answer("Ты уже состоишь в клане.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ClanCreateState.name)
    await call.message.answer("✍️ Введи название клана (от 3 до 32 символов).")
    await call.answer()


@dp.message(ClanCreateState.name)
async def clan_create_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not 3 <= len(name) <= 32 or "\n" in name:
        await message.answer("Название должно быть длиной от 3 до 32 символов.")
        return
    await state.update_data(clan_name=name)
    await state.set_state(ClanCreateState.tag)
    await message.answer("Теперь введи тег клана: 3–8 латинских букв/цифр, например TESTOV.")


@dp.message(ClanCreateState.tag)
async def clan_create_tag(message: Message, state: FSMContext):
    tag = re.sub(r"[^A-Za-z0-9]", "", (message.text or "").strip()).upper()
    if not re.fullmatch(r"[A-Z0-9]{3,8}", tag):
        await message.answer("Тег должен содержать 3–8 латинских букв или цифр.")
        return
    if DB.execute("SELECT 1 FROM clans WHERE tag=?", (tag,)).fetchone():
        await message.answer("Этот тег уже занят. Введи другой.")
        return
    await state.update_data(clan_tag=tag)
    await state.set_state(ClanCreateState.confirm)
    await message.answer(
        "⚠️ <b>Подтверждение создания клана</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Название: <b>{html.escape((await state.get_data())['clan_name'])}</b>\n"
        f"Тег: <b>[{tag}]</b>\n\n"
        "Для создания нужно минимум <b>50 ₽</b> на твоём личном балансе. "
        "Эти 50 ₽ будут списаны и зачислены в казну клана.",
        reply_markup=kb([[("✅ Подтвердить", "clan_create_confirm", "success")],
                         [("❌ Отмена", "clan_create_cancel", "danger")]])
    )


@dp.callback_query(F.data == "clan_create_cancel", ClanCreateState.confirm)
async def clan_create_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Создание клана отменено.", reply_markup=kb([[("🏴 Кланы", "clans", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "clan_create_confirm", ClanCreateState.confirm)
async def clan_create_confirm(call: CallbackQuery, state: FSMContext):
    user_id = call.from_user.id
    data = await state.get_data()
    user = get_user(user_id)
    if clan_member(user_id):
        await state.clear()
        await call.answer("Ты уже состоишь в клане.", show_alert=True)
        return
    if int(user["balance"]) < CLAN_START_TREASURY:
        await call.answer("Нужно минимум 50 ₽ на личном балансе.", show_alert=True)
        return
    try:
        DB.execute("BEGIN IMMEDIATE")
        cur = DB.execute("UPDATE users SET balance=balance-50 WHERE user_id=? AND balance>=50", (user_id,))
        if cur.rowcount != 1:
            DB.rollback()
            await call.answer("Недостаточно денег на балансе.", show_alert=True)
            return
        cur = DB.execute(
            "INSERT INTO clans(name,tag,leader_id,treasury,slots,created_at) VALUES(?,?,?,?,?,?)",
            (data["clan_name"], data["clan_tag"], user_id, 50, 10, int(time.time())),
        )
        clan_id = cur.lastrowid
        DB.execute("INSERT INTO clan_members(clan_id,user_id,rank,joined_at) VALUES(?,?,6,?)",
                   (clan_id, user_id, int(time.time())))
        DB.commit()
    except sqlite3.IntegrityError:
        DB.rollback()
        await call.answer("Тег уже занят. Начни создание заново.", show_alert=True)
        return
    await state.clear()
    await edit_screen(call.message, "✅ Клан создан!\n\n" + clan_screen_text(clan_member(user_id)),
                      clan_menu_markup(user_id))
    await call.answer("Создан! Твой ранг — Вор В законе.")


@dp.callback_query(F.data == "clan_list")
async def clan_list(call: CallbackQuery):
    rows = DB.execute(
        "SELECT c.*, COUNT(m.user_id) AS member_count FROM clans c LEFT JOIN clan_members m ON m.clan_id=c.id "
        "GROUP BY c.id ORDER BY c.created_at DESC LIMIT 30"
    ).fetchall()
    if not rows:
        text = "📋 <b>СПИСОК КЛАНОВ</b>\n\nПока кланов нет."
        markup = kb([[("➕ Создать клан", "clan_create", "success")], [("↩️ Назад", "clans", "primary")]])
    else:
        text = "📋 <b>СПИСОК КЛАНОВ</b>\n━━━━━━━━━━━━━━━━━━\nВыбери клан, чтобы посмотреть его:"
        buttons = []
        for row in rows:
            buttons.append([(f"[{row['tag']}] {row['name']} · {row['member_count']}/{row['slots']}",
                             f"clan_view:{row['id']}", "primary")])
        buttons.append([("↩️ Назад", "clans", "primary")])
        markup = kb(buttons)
    await edit_screen(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data.startswith("clan_view:"))
async def clan_view(call: CallbackQuery):
    clan_id = int(call.data.split(":", 1)[1])
    clan = DB.execute(
        "SELECT c.*, COUNT(m.user_id) AS member_count FROM clans c LEFT JOIN clan_members m ON m.clan_id=c.id "
        "WHERE c.id=? GROUP BY c.id", (clan_id,)
    ).fetchone()
    if not clan:
        await call.answer("Клан не найден.", show_alert=True)
        return
    text = (f"🏴 <b>{html.escape(clan['name'])}</b> [{html.escape(clan['tag'])}]\n"
            f"👥 Участники: {clan['member_count']}/{clan['slots']}\n"
            f"💰 Казна: {money(int(clan['treasury']))}")
    buttons = []
    if not clan_member(call.from_user.id):
        buttons.append([("📨 Подать заявку", f"clan_join:{clan_id}", "success")])
    buttons.append([("↩️ К списку", "clan_list", "primary")])
    await edit_screen(call.message, text, kb(buttons))
    await call.answer()


@dp.callback_query(F.data.startswith("clan_join:"))
async def clan_join(call: CallbackQuery):
    user_id = call.from_user.id
    if clan_member(user_id):
        await call.answer("Ты уже состоишь в клане.", show_alert=True)
        return
    clan_id = int(call.data.split(":", 1)[1])
    clan = DB.execute("SELECT * FROM clans WHERE id=?", (clan_id,)).fetchone()
    if not clan:
        await call.answer("Клан не найден.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_members WHERE clan_id=?", (clan_id,)).fetchone()[0]
    if count >= int(clan["slots"]):
        await call.answer("В клане нет свободных слотов.", show_alert=True)
        return
    DB.execute("INSERT OR IGNORE INTO clan_members(clan_id,user_id,rank,joined_at) VALUES(?,?,1,?)",
               (clan_id, user_id, int(time.time())))
    DB.commit()
    await clan_dm(int(clan["leader_id"]),
                  f"📨 Игрок <code>{user_id}</code> вступил в твой клан [{html.escape(clan['tag'])}].")
    await edit_screen(call.message, "✅ Ты вступил в клан!\n\n" + clan_screen_text(clan_member(user_id)),
                      clan_menu_markup(user_id))
    await call.answer("Добро пожаловать в клан!")


@dp.callback_query(F.data == "clan_members")
async def clan_members(call: CallbackQuery):
    member = clan_member(call.from_user.id)
    if not member:
        await call.answer("Сначала вступи в клан.", show_alert=True)
        return
    rows = DB.execute(
        "SELECT m.user_id,m.rank,u.username FROM clan_members m LEFT JOIN users u ON u.user_id=m.user_id "
        "WHERE m.clan_id=? ORDER BY m.rank DESC,m.joined_at", (member["id"],)
    ).fetchall()
    lines = ["👥 <b>УЧАСТНИКИ КЛАНА</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        name = "@" + html.escape(row["username"]) if row["username"] else f"ID {row['user_id']}"
        lines.append(f"• {name} — <b>{CLAN_RANKS[int(row['rank'])]}</b>")
    await edit_screen(call.message, "\n".join(lines), kb([[("↩️ В мой клан", "clan_mine", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "clan_leave")
async def clan_leave(call: CallbackQuery):
    member = clan_member(call.from_user.id)
    if not member:
        await call.answer("Ты не состоишь в клане.", show_alert=True)
        return
    if int(member["leader_id"]) == call.from_user.id:
        await call.answer("Лидер не может покинуть клан. Передай лидерство или распусти клан через поддержку.", show_alert=True)
        return
    DB.execute("DELETE FROM clan_members WHERE user_id=?", (call.from_user.id,))
    DB.commit()
    await edit_screen(call.message, "Ты покинул клан.", kb([[("🏴 Кланы", "clans", "primary")], [("🏠 Главное меню", "home", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "clan_upgrades")
async def clan_upgrades(call: CallbackQuery):
    member = clan_member(call.from_user.id)
    if not member or not clan_is_leader(call.from_user.id):
        await call.answer("Улучшения доступны только лидеру.", show_alert=True)
        return
    await edit_screen(call.message,
        f"🛠 <b>УЛУЧШЕНИЯ КЛАНА</b>\n\nСвободных слотов сейчас: <b>{member['slots']}</b>\n"
        f"Казна: <b>{money(int(member['treasury']))}</b>\n\n"
        "Дополнительные 5 слотов стоят 100 ₽ из казны.",
        kb([[("➕ +5 слотов · 100 ₽", "clan_upgrade_slots", "success")],
            [("↩️ В мой клан", "clan_mine", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "clan_upgrade_slots")
async def clan_upgrade_slots(call: CallbackQuery):
    member = clan_member(call.from_user.id)
    if not member or not clan_is_leader(call.from_user.id):
        await call.answer("Только лидер может улучшать клан.", show_alert=True)
        return
    if int(member["slots"]) >= CLAN_MAX_SLOTS:
        await call.answer("Достигнут максимум слотов.", show_alert=True)
        return
    cur = DB.execute("UPDATE clans SET treasury=treasury-100, slots=MIN(slots+5, ?) WHERE id=? AND treasury>=100",
                     (CLAN_MAX_SLOTS, member["id"]))
    DB.commit()
    if cur.rowcount != 1:
        await call.answer("В казне недостаточно 100 ₽.", show_alert=True)
        return
    await call.answer("Слоты улучшены!")
    await clan_upgrades(call)


@dp.callback_query(F.data == "clan_manage")
async def clan_manage(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Управление доступно только лидеру.", show_alert=True)
        return
    member = clan_member(call.from_user.id)
    rows = DB.execute("SELECT m.user_id,m.rank,u.username FROM clan_members m LEFT JOIN users u ON u.user_id=m.user_id "
                      "WHERE m.clan_id=? AND m.user_id<>? ORDER BY m.joined_at", (member["id"], call.from_user.id)).fetchall()
    buttons = []
    for row in rows[:30]:
        display = ("@" + row["username"]) if row["username"] else f"ID {row['user_id']}"
        buttons.append([(f"🎖 {display} · {CLAN_RANKS[int(row['rank'])]}", f"clan_manage_user:{row['user_id']}", "primary")])
    buttons.append([("↩️ В мой клан", "clan_mine", "primary")])
    await edit_screen(call.message, "⚙️ <b>УПРАВЛЕНИЕ КЛАНОМ</b>\nВыбери участника:", kb(buttons))
    await call.answer()


@dp.callback_query(F.data.startswith("clan_manage_user:"))
async def clan_manage_user(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Только лидер может управлять участниками.", show_alert=True)
        return
    target_id = int(call.data.split(":", 1)[1])
    member = clan_member(call.from_user.id)
    target = DB.execute("SELECT * FROM clan_members WHERE clan_id=? AND user_id=?", (member["id"], target_id)).fetchone()
    if not target:
        await call.answer("Участник не найден.", show_alert=True)
        return
    rank = int(target["rank"])
    await edit_screen(call.message,
        f"👤 <b>Участник {target_id}</b>\nТекущий ранг: <b>{CLAN_RANKS[rank]}</b>",
        kb([[("⬆️ Повысить", f"clan_rank_up:{target_id}", "success"), ("⬇️ Понизить", f"clan_rank_down:{target_id}", "danger")],
            [("🚫 Выгнать", f"clan_kick:{target_id}", "danger")],
            [("↩️ К участникам", "clan_manage", "primary")]]))
    await call.answer()


@dp.callback_query(F.data.startswith("clan_rank_up:"))
@dp.callback_query(F.data.startswith("clan_rank_down:"))
async def clan_change_rank(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Ранги меняет только лидер.", show_alert=True)
        return
    action, raw_id = call.data.split(":", 1)
    target_id = int(raw_id)
    member = clan_member(call.from_user.id)
    target = DB.execute("SELECT rank FROM clan_members WHERE clan_id=? AND user_id=? AND user_id<>?",
                        (member["id"], target_id, call.from_user.id)).fetchone()
    if not target:
        await call.answer("Участник не найден.", show_alert=True)
        return
    old = int(target["rank"])
    new = min(5, old + 1) if action == "clan_rank_up" else max(1, old - 1)
    DB.execute("UPDATE clan_members SET rank=? WHERE clan_id=? AND user_id=?", (new, member["id"], target_id))
    DB.commit()
    await clan_dm(target_id, f"🎖 Твой ранг изменён: <b>{CLAN_RANKS[new]}</b>.")
    await call.answer(f"Новый ранг: {CLAN_RANKS[new]}")
    await clan_manage(call)


@dp.callback_query(F.data.startswith("clan_kick:"))
async def clan_kick(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Выгонять может только лидер.", show_alert=True)
        return
    target_id = int(call.data.split(":", 1)[1])
    member = clan_member(call.from_user.id)
    cur = DB.execute("DELETE FROM clan_members WHERE clan_id=? AND user_id=? AND user_id<>?",
                     (member["id"], target_id, call.from_user.id))
    DB.commit()
    if cur.rowcount:
        await clan_dm(target_id, "🚫 Тебя исключили из клана.")
    await call.answer("Игрок исключён." if cur.rowcount else "Не удалось исключить игрока.")
    await clan_manage(call)


@dp.callback_query(F.data == "clan_deposit")
async def clan_deposit_start(call: CallbackQuery, state: FSMContext):
    member = clan_member(call.from_user.id)
    if not member:
        await call.answer("Сначала вступи в клан.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ClanMoneyState.deposit)
    await call.message.answer(f"Введи сумму пополнения казны в рублях. На личном балансе: {money(int(get_user(call.from_user.id)['balance']))}.")
    await call.answer()


@dp.message(ClanMoneyState.deposit)
async def clan_deposit_finish(message: Message, state: FSMContext):
    try:
        amount = int((message.text or "").strip())
        if not 1 <= amount <= 100000000:
            raise ValueError
    except ValueError:
        await message.answer("Введи целое число от 1 до 100 000 000 ₽.")
        return
    member = clan_member(message.from_user.id)
    if not member:
        await state.clear()
        await message.answer("Ты больше не состоишь в клане.")
        return
    try:
        DB.execute("BEGIN IMMEDIATE")
        cur = DB.execute("UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                         (amount, message.from_user.id, amount))
        if cur.rowcount != 1:
            DB.rollback()
            await message.answer("На личном балансе недостаточно средств.")
            return
        DB.execute("UPDATE clans SET treasury=treasury+? WHERE id=?", (amount, member["id"]))
        DB.commit()
    except Exception:
        DB.rollback()
        raise
    await state.clear()
    await message.answer(f"✅ В казну зачислено {money(amount)}.", reply_markup=clan_menu_markup(message.from_user.id))


@dp.callback_query(F.data == "clan_chat")
async def clan_chat_connect(call: CallbackQuery):
    DB.execute("INSERT INTO clan_chat_members(user_id,joined_at,last_sent) VALUES(?,?,0) "
               "ON CONFLICT(user_id) DO UPDATE SET joined_at=excluded.joined_at",
               (call.from_user.id, int(time.time())))
    DB.commit()
    await call.answer()
    await edit_screen(call.message, "<code>connect chat...</code>", kb([]))
    await asyncio.sleep(5)
    await edit_screen(call.message,
        "💬 <b>КЛАНОВЫЙ ЧАТ ПОДКЛЮЧЁН</b>\n━━━━━━━━━━━━━━━━━━\n"
        "Теперь отправляй сообщения прямо сюда в личку боту. КД — 10 секунд. "
        "Чтобы отключиться, нажми кнопку ниже.",
        kb([[("🔌 Отключить чат", "clan_chat_disconnect", "danger")], [("🏠 Главное меню", "home", "primary")]]))


@dp.callback_query(F.data == "clan_chat_disconnect")
async def clan_chat_disconnect(call: CallbackQuery):
    DB.execute("DELETE FROM clan_chat_members WHERE user_id=?", (call.from_user.id,))
    DB.commit()
    await edit_screen(call.message, "🔌 Ты отключён от кланового чата.", kb([[("🏠 Главное меню", "home", "primary")]]))
    await call.answer()


@dp.message(F.text, ~F.text.startswith("/"), F.business_connection_id == None)
async def clan_chat_message_router(message: Message):
    if not message.from_user or message.business_connection_id:
        return
    row = DB.execute("SELECT last_sent FROM clan_chat_members WHERE user_id=?", (message.from_user.id,)).fetchone()
    if not row:
        return
    now = int(time.time())
    remaining = CLAN_CHAT_COOLDOWN - (now - int(row["last_sent"]))
    if remaining > 0:
        await message.answer(f"⏳ Подожди ещё {remaining} сек. перед следующим сообщением.")
        return
    text = (message.text or "").strip()
    if not text:
        return
    DB.execute("UPDATE clan_chat_members SET last_sent=? WHERE user_id=?", (now, message.from_user.id))
    DB.commit()
    user = message.from_user
    display = ("@" + user.username) if user.username else (user.full_name or str(user.id))
    recipients = DB.execute("SELECT user_id FROM clan_chat_members WHERE user_id<>?", (user.id,)).fetchall()
    outgoing = f"💬 <b>{html.escape(display)}</b>\n{html.escape(text[:3000])}"
    sent = 0
    for recipient in recipients:
        try:
            await bot.send_message(int(recipient["user_id"]), outgoing)
            sent += 1
        except TelegramAPIError:
            pass
    await message.answer(f"✅ Отправлено участникам чата: {sent}.")


@dp.callback_query(F.data == "clan_rob")
async def clan_rob(call: CallbackQuery):
    member = clan_member(call.from_user.id)
    if not member or int(member["rank"]) < 5:
        await call.answer("Ограбить казну могут только ранги «Глава» и «Вор В законе».", show_alert=True)
        return
    if random.random() < 0.5:
        prizes = [(100, 40), (250, 25), (500, 15), (750, 8), (1000, 3)]
        amount = random.choices([x[0] for x in prizes], weights=[x[1] for x in prizes], k=1)[0]
        DB.execute("UPDATE clans SET treasury=treasury+? WHERE id=?", (amount, member["id"]))
        DB.commit()
        text = f"🧤 Удача! В казну поступило <b>{money(amount)}</b>."
    else:
        DB.execute("UPDATE clans SET treasury=treasury-100 WHERE id=?", (member["id"],))
        DB.commit()
        text = "🚨 Неудача! Из казны списано <b>100 ₽</b>."
    updated = clan_member(call.from_user.id)
    await edit_screen(call.message, "🧤 <b>ОГРАБЛЕНИЕ КАЗНЫ</b>\n━━━━━━━━━━━━━━━━━━\n" +
                      text + f"\n\nБаланс казны: <b>{money(int(updated['treasury']))}</b>",
                      kb([[("↩️ В мой клан", "clan_mine", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "clan_player_invite")
async def clan_player_invite_start(call: CallbackQuery, state: FSMContext):
    member = clan_member(call.from_user.id)
    if not member or int(member["rank"]) < 3:
        await call.answer("Приглашать игроков можно с третьего ранга.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ClanPlayerInviteState.target)
    await call.message.answer("Введи числовой Telegram ID игрока, которого хочешь пригласить в клан.")
    await call.answer()


@dp.message(ClanPlayerInviteState.target)
async def clan_player_invite_finish(message: Message, state: FSMContext):
    try:
        target_id = int((message.text or "").strip())
        if target_id <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введи корректный числовой Telegram ID.")
        return
    member = clan_member(message.from_user.id)
    if not member or int(member["rank"]) < 3:
        await state.clear()
        await message.answer("Недостаточно прав.")
        return
    if clan_member(target_id):
        await message.answer("Этот игрок уже состоит в клане.")
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_members WHERE clan_id=?", (member["id"],)).fetchone()[0]
    if count >= int(member["slots"]):
        await message.answer("В клане нет свободных слотов.")
        await state.clear()
        return
    DB.execute("INSERT INTO clan_invites(clan_id,inviter_id,invitee_id,kind,status,created_at) VALUES(?,?,?,'join','pending',?)",
               (member["id"], message.from_user.id, target_id, int(time.time())))
    DB.commit()
    await clan_dm(target_id,
        f"📨 Тебя пригласили в клан <b>{html.escape(member['name'])}</b> [{html.escape(member['tag'])}].",
        kb([[("✅ Вступить", f"clan_invite_accept:{member['id']}", "success")],
            [("❌ Отклонить", f"clan_invite_decline:{member['id']}", "danger")]]))
    await state.clear()
    await message.answer("📨 Приглашение отправлено.")


@dp.callback_query(F.data.startswith("clan_invite_accept:"))
async def clan_invite_accept(call: CallbackQuery):
    user_id = call.from_user.id
    if clan_member(user_id):
        await call.answer("Ты уже состоишь в клане.", show_alert=True)
        return
    clan_id = int(call.data.split(":", 1)[1])
    invite = DB.execute("SELECT * FROM clan_invites WHERE clan_id=? AND invitee_id=? AND kind='join' AND status='pending' ORDER BY id DESC LIMIT 1",
                        (clan_id, user_id)).fetchone()
    clan = DB.execute("SELECT * FROM clans WHERE id=?", (clan_id,)).fetchone()
    if not invite or not clan:
        await call.answer("Приглашение недействительно.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_members WHERE clan_id=?", (clan_id,)).fetchone()[0]
    if count >= int(clan["slots"]):
        await call.answer("В клане больше нет мест.", show_alert=True)
        return
    DB.execute("INSERT INTO clan_members(clan_id,user_id,rank,joined_at) VALUES(?,?,1,?)",
               (clan_id, user_id, int(time.time())))
    DB.execute("UPDATE clan_invites SET status='accepted' WHERE id=?", (invite["id"],))
    DB.commit()
    await call.answer("Ты вступил в клан!")
    await show_my_clan(call.message, user_id)


@dp.callback_query(F.data.startswith("clan_invite_decline:"))
async def clan_invite_decline(call: CallbackQuery):
    clan_id = int(call.data.split(":", 1)[1])
    DB.execute("UPDATE clan_invites SET status='declined' WHERE clan_id=? AND invitee_id=? AND kind='join' AND status='pending'",
               (clan_id, call.from_user.id))
    DB.commit()
    await call.answer("Приглашение отклонено.")
    try:
        await call.message.edit_text("❌ Приглашение в клан отклонено.")
    except TelegramAPIError:
        pass


@dp.callback_query(F.data == "clan_advert")
async def clan_advert_start(call: CallbackQuery, state: FSMContext):
    member = clan_member(call.from_user.id)
    if not member or int(member["rank"]) < 2:
        await call.answer("Реклама доступна со второго ранга.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ClanAdvertState.text)
    await call.message.answer("Напиши рекламное сообщение — оно будет отправлено участникам твоего клана.")
    await call.answer()


@dp.message(ClanAdvertState.text)
async def clan_advert_finish(message: Message, state: FSMContext):
    member = clan_member(message.from_user.id)
    text = (message.text or "").strip()
    if not member or int(member["rank"]) < 2:
        await state.clear()
        await message.answer("Недостаточно прав.")
        return
    if not text:
        await message.answer("Сообщение не должно быть пустым.")
        return
    players = DB.execute("SELECT user_id FROM clan_members WHERE clan_id=? AND user_id<>?",
                         (member["id"], message.from_user.id)).fetchall()
    outgoing = f"📣 <b>ОБЪЯВЛЕНИЕ КЛАНА [{html.escape(member['tag'])}]</b>\n{html.escape(text[:2500])}"
    sent = 0
    for player in players:
        try:
            await bot.send_message(int(player["user_id"]), outgoing)
            sent += 1
        except TelegramAPIError:
            pass
    await state.clear()
    await message.answer(f"📣 Объявление отправлено участникам: {sent}.", reply_markup=clan_menu_markup(message.from_user.id))


@dp.callback_query(F.data == "wars")
async def wars_root(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Клановые битвы доступны только лидеру.", show_alert=True)
        return
    await edit_screen(call.message, "⚔️ <b>КЛАНОВЫЕ БИТВЫ</b>\n━━━━━━━━━━━━━━━━━━\n"
                      "Собери команду из 2–5 игроков своего клана. Матч длится 9 минут.",
                      kb([[("👥 Собрать команду", "war_team_create", "success")],
                          [("🔎 Найти соперника", "war_search", "primary")],
                          [("🆔 Вызвать клан по ID", "war_custom", "primary")],
                          [("↩️ В мой клан", "clan_mine", "primary")]]))
    await call.answer()


@dp.callback_query(F.data == "war_team_create")
async def war_team_create(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Только лидер может собрать команду.", show_alert=True)
        return
    member = clan_member(call.from_user.id)
    existing = DB.execute("SELECT id FROM clan_war_teams WHERE leader_id=? AND status IN ('forming','searching')",
                           (call.from_user.id,)).fetchone()
    if existing:
        team_id = int(existing["id"])
    else:
        cur = DB.execute("INSERT INTO clan_war_teams(clan_id,leader_id,status,created_at) VALUES(?,?,'forming',?)",
                         (member["id"], call.from_user.id, int(time.time())))
        team_id = cur.lastrowid
        DB.execute("INSERT INTO clan_war_players(team_id,user_id,score) VALUES(?,?,0)", (team_id, call.from_user.id))
        DB.commit()
    rows = DB.execute("SELECT m.user_id,u.username FROM clan_members m LEFT JOIN users u ON u.user_id=m.user_id "
                      "WHERE m.clan_id=? AND m.user_id<>? ORDER BY m.joined_at", (member["id"], call.from_user.id)).fetchall()
    buttons = []
    for row in rows[:30]:
        label = "@" + row["username"] if row["username"] else f"ID {row['user_id']}"
        buttons.append([(f"➕ Пригласить {label}", f"war_invite:{team_id}:{row['user_id']}", "success")])
    buttons.append([("🔎 Найти соперника", "war_search", "primary")])
    buttons.append([("↩️ К битвам", "wars", "primary")])
    await edit_screen(call.message, "👥 <b>СБОР КОМАНДЫ</b>\nВыбери участников. В команде должно быть от 2 до 5 игроков.",
                      kb(buttons))
    await call.answer()


@dp.callback_query(F.data.startswith("war_invite:"))
async def war_invite(call: CallbackQuery):
    try:
        _, team_raw, target_raw = call.data.split(":")
        team_id, target_id = int(team_raw), int(target_raw)
    except ValueError:
        await call.answer("Некорректное приглашение.", show_alert=True)
        return
    team = DB.execute("SELECT * FROM clan_war_teams WHERE id=? AND leader_id=? AND status='forming'",
                      (team_id, call.from_user.id)).fetchone()
    if not team or clan_id_for_user(target_id) != int(team["clan_id"]):
        await call.answer("Нельзя пригласить этого игрока.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_war_players WHERE team_id=?", (team_id,)).fetchone()[0]
    if count >= 5:
        await call.answer("Команда уже заполнена.", show_alert=True)
        return
    DB.execute("INSERT OR IGNORE INTO clan_invites(clan_id,inviter_id,invitee_id,kind,status,created_at) "
               "VALUES(?,?,?,'war','pending',?)",
               (team["clan_id"], call.from_user.id, target_id, int(time.time())))
    DB.commit()
    await clan_dm(target_id, "⚔️ Тебя пригласили в команду на клановую битву.",
                  kb([[("✅ Принять", f"war_accept:{team_id}", "success")],
                      [("❌ Отклонить", f"war_decline:{team_id}", "danger")]]))
    await call.answer("Приглашение отправлено.")


@dp.callback_query(F.data.startswith("war_accept:"))
async def war_accept(call: CallbackQuery):
    team_id = int(call.data.split(":", 1)[1])
    team = DB.execute("SELECT * FROM clan_war_teams WHERE id=? AND status='forming'", (team_id,)).fetchone()
    if not team or clan_id_for_user(call.from_user.id) != int(team["clan_id"]):
        await call.answer("Приглашение недействительно.", show_alert=True)
        return
    if clan_id_for_user(call.from_user.id) != int(team["clan_id"]):
        await call.answer("Ты должен состоять в этом клане.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_war_players WHERE team_id=?", (team_id,)).fetchone()[0]
    if count >= 5:
        await call.answer("Команда уже заполнена.", show_alert=True)
        return
    DB.execute("INSERT OR IGNORE INTO clan_war_players(team_id,user_id,score) VALUES(?,?,0)", (team_id, call.from_user.id))
    DB.execute("UPDATE clan_invites SET status='accepted' WHERE invitee_id=? AND kind='war' AND status='pending'",
               (call.from_user.id,))
    DB.commit()
    await call.message.answer("✅ Ты вошёл в команду клановой битвы.")
    await call.answer("Принято!")


@dp.callback_query(F.data.startswith("war_decline:"))
async def war_decline(call: CallbackQuery):
    DB.execute("UPDATE clan_invites SET status='declined' WHERE invitee_id=? AND kind='war' AND status='pending'",
               (call.from_user.id,))
    DB.commit()
    await call.answer("Приглашение отклонено.")
    try:
        await call.message.edit_text("❌ Ты отклонил приглашение.")
    except TelegramAPIError:
        pass


@dp.callback_query(F.data == "war_search")
async def war_search(call: CallbackQuery):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Только лидер может искать соперника.", show_alert=True)
        return
    member = clan_member(call.from_user.id)
    team = DB.execute("SELECT * FROM clan_war_teams WHERE leader_id=? AND clan_id=? AND status IN ('forming','searching') ORDER BY id DESC LIMIT 1",
                      (call.from_user.id, member["id"])).fetchone()
    if not team:
        await call.answer("Сначала собери команду.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM clan_war_players WHERE team_id=?", (team["id"],)).fetchone()[0]
    if count < 2:
        await call.answer("Нужно минимум 2 игрока в команде.", show_alert=True)
        return
    DB.execute("UPDATE clan_war_teams SET status='searching' WHERE id=?", (team["id"],))
    opponent = DB.execute("SELECT * FROM clan_war_teams WHERE status='searching' AND clan_id<>? AND id<>? ORDER BY created_at LIMIT 1",
                          (member["id"], team["id"])).fetchone()
    if not opponent:
        await call.message.answer(f"🔎 Команда ожидает соперника. ID команды: <code>{team['id']}</code>")
        await call.answer("Поиск запущен.")
        return
    cur = DB.execute("INSERT INTO clan_wars(team_a,team_b,challenger_id,status,created_at) VALUES(?,?,?,'running',?)",
                     (opponent["id"], team["id"], call.from_user.id, int(time.time())))
    war_id = cur.lastrowid
    start = int(time.time())
    end = start + CLAN_WAR_SECONDS
    DB.execute("UPDATE clan_war_teams SET status='fighting' WHERE id IN (?,?)", (opponent["id"], team["id"]))
    DB.execute("UPDATE clan_wars SET started_at=?,ends_at=? WHERE id=?", (start, end, war_id))
    DB.commit()
    await launch_clan_war(war_id)


async def launch_clan_war(war_id: int):
    war = DB.execute("SELECT * FROM clan_wars WHERE id=?", (war_id,)).fetchone()
    if not war:
        return
    for team_id in (int(war["team_a"]), int(war["team_b"])):
        players = DB.execute("SELECT user_id FROM clan_war_players WHERE team_id=?", (team_id,)).fetchall()
        for player in players:
            await clan_dm(int(player["user_id"]),
                f"⚔️ <b>КЛАНОВАЯ БИТВА #{war_id}</b>\nБей по кнопке! Матч длится 9 минут.",
                kb([[("👊 УДАР!", f"war_hit:{war_id}", "danger")]]))
    asyncio.create_task(clan_war_finish_worker(war_id))


@dp.callback_query(F.data.startswith("war_hit:"))
async def war_hit(call: CallbackQuery):
    war_id = int(call.data.split(":", 1)[1])
    war = DB.execute("SELECT * FROM clan_wars WHERE id=? AND status='running' AND ends_at>?",
                     (war_id, int(time.time()))).fetchone()
    if not war:
        await call.answer("Битва уже завершена.", show_alert=True)
        return
    team_ids = (int(war["team_a"]), int(war["team_b"]))
    cur = DB.execute("UPDATE clan_war_players SET score=score+1 WHERE user_id=? AND team_id IN (?,?)",
                     (call.from_user.id, team_ids[0], team_ids[1]))
    DB.commit()
    if cur.rowcount != 1:
        await call.answer("Ты не участник этой битвы.", show_alert=True)
        return
    score = DB.execute("SELECT score FROM clan_war_players WHERE user_id=? AND team_id IN (?,?)",
                       (call.from_user.id, team_ids[0], team_ids[1])).fetchone()
    await call.answer(f"Удар засчитан! Твои очки: {int(score['score'])}")


async def clan_war_finish_worker(war_id: int):
    war = DB.execute("SELECT * FROM clan_wars WHERE id=? AND status='running'", (war_id,)).fetchone()
    if not war:
        return
    await asyncio.sleep(max(1, int(war["ends_at"]) - int(time.time())))
    war = DB.execute("SELECT * FROM clan_wars WHERE id=? AND status='running'", (war_id,)).fetchone()
    if not war:
        return
    teams = [int(war["team_a"]), int(war["team_b"])]
    totals = []
    clan_ids = []
    for team_id in teams:
        totals.append(int(DB.execute("SELECT COALESCE(SUM(score),0) FROM clan_war_players WHERE team_id=?", (team_id,)).fetchone()[0]))
        team = DB.execute("SELECT clan_id FROM clan_war_teams WHERE id=?", (team_id,)).fetchone()
        clan_ids.append(int(team["clan_id"]))
    winner_index = 0 if totals[0] >= totals[1] else 1
    winner_clan, loser_clan = clan_ids[winner_index], clan_ids[1-winner_index]
    DB.execute("UPDATE clans SET treasury=treasury+50 WHERE id=?", (winner_clan,))
    DB.execute("UPDATE clans SET treasury=treasury-50 WHERE id=?", (loser_clan,))
    winner_team = teams[winner_index]
    winners = DB.execute("SELECT user_id FROM clan_war_players WHERE team_id=?", (winner_team,)).fetchall()
    for player in winners:
        add_cash(int(player["user_id"]), 100)
    DB.execute("UPDATE clan_wars SET status='finished' WHERE id=?", (war_id,))
    DB.execute("UPDATE clan_war_teams SET status='finished' WHERE id IN (?,?)", (teams[0], teams[1]))
    DB.commit()
    for team_id in teams:
        for player in DB.execute("SELECT user_id FROM clan_war_players WHERE team_id=?", (team_id,)).fetchall():
            won = team_id == winner_team
            await clan_dm(int(player["user_id"]),
                f"🏁 <b>БИТВА #{war_id} ЗАВЕРШЕНА</b>\n"
                f"Очки команд: {totals[0]} : {totals[1]}\n"
                + ("🏆 Победа! Тебе начислено 100 ₽, в казну клана — 50 ₽."
                   if won else "❌ Поражение. Из казны твоего клана списано 50 ₽."))


@dp.callback_query(F.data == "war_custom")
async def war_custom_start(call: CallbackQuery, state: FSMContext):
    if not clan_is_leader(call.from_user.id):
        await call.answer("Только лидер может вызывать кланы.", show_alert=True)
        return
    await state.clear()
    await state.set_state(ClanInviteState.target)
    await call.message.answer("Введи ID другого клана, который хочешь вызвать на битву.")
    await call.answer()


@dp.message(ClanInviteState.target)
async def war_custom_target(message: Message, state: FSMContext):
    try:
        target_clan_id = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введи числовой ID клана.")
        return
    own = clan_member(message.from_user.id)
    target = DB.execute("SELECT * FROM clans WHERE id=?", (target_clan_id,)).fetchone()
    if not own or not target or int(target["id"]) == int(own["id"]):
        await message.answer("Клан не найден или нельзя вызвать свой клан.")
        return
    cur = DB.execute("INSERT INTO clan_invites(clan_id,inviter_id,invitee_id,kind,status,created_at) "
                     "VALUES(?,?,?,'challenge','pending',?)",
                     (own["id"], message.from_user.id, int(target["leader_id"]), int(time.time())))
    invite_id = cur.lastrowid
    DB.commit()
    await clan_dm(int(target["leader_id"]),
        f"⚔️ Клан [{html.escape(own['tag'])}] вызывает вас на битву. ID вызова: <code>{invite_id}</code>",
        kb([[("✅ Принять вызов", f"war_challenge_accept:{invite_id}", "success")],
            [("❌ Отклонить", f"war_challenge_decline:{invite_id}", "danger")]]))
    await state.clear()
    await message.answer(f"📨 Вызов отправлен лидеру клана [{html.escape(target['tag'])}].")


@dp.callback_query(F.data.startswith("war_challenge_accept:"))
async def war_challenge_accept(call: CallbackQuery):
    invite_id = int(call.data.split(":", 1)[1])
    invite = DB.execute("SELECT * FROM clan_invites WHERE id=? AND kind='challenge' AND status='pending' AND invitee_id=?",
                        (invite_id, call.from_user.id)).fetchone()
    if not invite or not clan_is_leader(call.from_user.id):
        await call.answer("Вызов недействителен.", show_alert=True)
        return
    team_a = DB.execute("SELECT * FROM clan_war_teams WHERE clan_id=? AND status='searching' ORDER BY id DESC LIMIT 1",
                         (invite["clan_id"],)).fetchone()
    own = clan_member(call.from_user.id)
    team_b = DB.execute("SELECT * FROM clan_war_teams WHERE clan_id=? AND leader_id=? AND status='searching' ORDER BY id DESC LIMIT 1",
                        (own["id"], call.from_user.id)).fetchone()
    if not team_a or not team_b:
        await call.answer("Оба лидера должны собрать команду минимум из двух игроков и нажать «Найти соперника».", show_alert=True)
        return
    now = int(time.time())
    cur = DB.execute("INSERT INTO clan_wars(team_a,team_b,challenger_id,status,started_at,ends_at,created_at) "
                     "VALUES(?,?,?,'running',?,?,?)",
                     (team_a["id"], team_b["id"], int(invite["inviter_id"]), now, now+CLAN_WAR_SECONDS, now))
    war_id = cur.lastrowid
    DB.execute("UPDATE clan_war_teams SET status='fighting' WHERE id IN (?,?)", (team_a["id"], team_b["id"]))
    DB.execute("UPDATE clan_invites SET status='accepted' WHERE id=?", (invite_id,))
    DB.commit()
    await call.answer("Битва начинается!")
    await launch_clan_war(war_id)


@dp.callback_query(F.data.startswith("war_challenge_decline:"))
async def war_challenge_decline(call: CallbackQuery):
    invite_id = int(call.data.split(":", 1)[1])
    DB.execute("UPDATE clan_invites SET status='declined' WHERE id=? AND kind='challenge' AND invitee_id=?",
               (invite_id, call.from_user.id))
    DB.commit()
    await call.answer("Вызов отклонён.")
    try:
        await call.message.edit_text("❌ Вызов на битву отклонён.")
    except TelegramAPIError:
        pass


async def reminders_worker():
    while True:
        now = int(time.time())
        rows = DB.execute(
            "SELECT * FROM business_reminders WHERE done=0 AND remind_at<=? ORDER BY remind_at LIMIT 20",
            (now,),
        ).fetchall()
        for row in rows:
            message_text = "⏰ <b>НАПОМИНАНИЕ</b>\n\n" + html.escape(row["body"])
            delivered = False
            try:
                await bot.send_message(int(row["owner_id"]), message_text)
                delivered = True
            except TelegramAPIError as exc:
                log.info("Reminder %s could not reach DM, trying original chat: %s", row["id"], exc)
            if not delivered:
                try:
                    await bot.send_message(
                        chat_id=int(row["chat_id"]),
                        text=message_text,
                        business_connection_id=str(row["connection_id"]),
                    )
                    delivered = True
                except TelegramAPIError as exc:
                    log.warning("Reminder %s could not be delivered: %s", row["id"], exc)
            DB.execute("UPDATE business_reminders SET done=1 WHERE id=?", (row["id"],))
            DB.commit()
        await asyncio.sleep(5)


async def fetch_rates_text() -> str:
    timeout = aiohttp.ClientTimeout(total=15)
    fiat_url = "https://open.er-api.com/v6/latest/USD"

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(fiat_url) as response:
            response.raise_for_status()
            fiat = await response.json(content_type=None)

        if (
            not isinstance(fiat, dict)
            or fiat.get("result") != "success"
            or not isinstance(fiat.get("rates"), dict)
            or "RUB" not in fiat["rates"]
            or "EUR" not in fiat["rates"]
        ):
            raise ValueError("Сервис фиатных курсов вернул некорректные данные")

        usd_rub = float(fiat["rates"]["RUB"])
        eur_per_usd = float(fiat["rates"]["EUR"])
        if not (usd_rub > 0 and eur_per_usd > 0):
            raise ValueError("Некорректные курсы фиатных валют")

        coin_ids = [
            ("bitcoin", "btc-bitcoin", "₿ Bitcoin"),
            ("ethereum", "eth-ethereum", "◆ Ethereum"),
            ("the-open-network", "ton-toncoin", "💎 TON"),
            ("tether", "usdt-tether", "₮ USDT"),
            ("tron", "trx-tron", "🔺 TRX"),
        ]
        crypto: dict = {}
        crypto_source = "CoinPaprika (публичный API)"

        if COINGECKO_API_KEY:
            crypto_url = (
                "https://api.coingecko.com/api/v3/simple/price"
                "?ids=bitcoin,ethereum,the-open-network,tether,tron"
                "&vs_currencies=usd,rub,eur&include_24hr_change=true"
            )
            try:
                async with session.get(
                    crypto_url,
                    headers={"x-cg-demo-api-key": COINGECKO_API_KEY},
                ) as response:
                    response.raise_for_status()
                    candidate = await response.json(content_type=None)
                complete = isinstance(candidate, dict) and all(
                    isinstance(candidate.get(cg_id), dict)
                    and _is_positive_rate(candidate[cg_id].get("usd"))
                    for cg_id, _paprika_id, _label in coin_ids
                )
                if complete:
                    crypto = candidate
                    crypto_source = "CoinGecko"
                else:
                    log.warning("CoinGecko вернул неполные данные; используется запасной источник")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError) as exc:
                log.warning("CoinGecko недоступен, переключаюсь на CoinPaprika: %s", exc)

        if not crypto:
            async def get_paprika_coin(coin_id: str):
                url = f"https://api.coinpaprika.com/v1/tickers/{coin_id}"
                async with session.get(url, params={"quotes": "USD,RUB,EUR"}) as response:
                    response.raise_for_status()
                    data = await response.json(content_type=None)
                quotes = data.get("quotes", {}) if isinstance(data, dict) else {}
                usd_quote = quotes.get("USD", {}) if isinstance(quotes, dict) else {}
                price = usd_quote.get("price") if isinstance(usd_quote, dict) else None
                if not _is_positive_rate(price):
                    raise ValueError(f"CoinPaprika не вернул корректную цену для {coin_id}")
                return {
                    "usd": float(price),
                    "rub": _positive_or_none((quotes.get("RUB") or {}).get("price")) if isinstance(quotes, dict) else None,
                    "eur": _positive_or_none((quotes.get("EUR") or {}).get("price")) if isinstance(quotes, dict) else None,
                    "usd_24h_change": usd_quote.get("percent_change_24h"),
                }

            paprika_results = await asyncio.gather(
                *(get_paprika_coin(paprika_id) for _cg_id, paprika_id, _label in coin_ids),
                return_exceptions=True,
            )
            for (cg_id, _paprika_id, _label), item in zip(coin_ids, paprika_results):
                if isinstance(item, Exception):
                    log.warning("CoinPaprika не вернул %s: %s", cg_id, item)
                    continue
                crypto[cg_id] = item
            if not crypto:
                raise ValueError("CoinGecko и CoinPaprika не вернули актуальные котировки")

    def _format_rate(value: float) -> str:
        if value >= 1000:
            return f"{value:,.2f}".replace(",", " ")
        if value >= 1:
            return f"{value:,.4f}".replace(",", " ")
        return f"{value:.8f}".rstrip("0").rstrip(".")

    def format_change(value) -> str:
        if value is None:
            return "нет данных"
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "нет данных"
        if not (-1000 < number < 1000):
            return "нет данных"
        return f"{'+' if number >= 0 else ''}{number:.2f}%"

    eur_rub = usd_rub / eur_per_usd
    eur_usd = 1.0 / eur_per_usd
    fiat_lines = [
        f"💵 USD/RUB: <b>{_format_rate(usd_rub)} ₽</b>",
        f"💶 EUR/RUB: <b>{_format_rate(eur_rub)} ₽</b>",
        f"💱 EUR/USD: <b>{_format_rate(eur_usd)} $</b>",
    ]

    coin_lines = []
    for cg_id, _paprika_id, label in coin_ids:
        item = crypto.get(cg_id)
        if not isinstance(item, dict) or not _is_positive_rate(item.get("usd")):
            coin_lines.append(f"{label}: <i>сейчас нет данных от API</i>")
            continue
        usd_price = float(item["usd"])
        rub_price = _positive_or_none(item.get("rub")) or (usd_price * usd_rub)
        eur_price = _positive_or_none(item.get("eur")) or (usd_price * eur_per_usd)
        coin_lines.append(
            f"{label}: <b>${_format_rate(usd_price)}</b> · "
            f"<b>{_format_rate(rub_price)} ₽</b> · "
            f"<b>€{_format_rate(eur_price)}</b>\n"
            f"   За 24 ч: <b>{format_change(item.get('usd_24h_change'))}</b>"
        )

    source_note = (
        "CoinGecko" if crypto_source == "CoinGecko"
        else "CoinPaprika — ключ не требуется"
    )
    return (
        "📊 <b>КУРСЫ ВАЛЮТ И КРИПТОВАЛЮТ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        + "\n".join(fiat_lines)
        + "\n\n<b>Криптовалюты</b>\n"
        + "\n".join(coin_lines)
        + f"\n\n<i>Криптоданные: {html.escape(source_note)}. Курсы онлайн и могут отличаться на биржах.</i>"
    )


def _is_positive_rate(value) -> bool:
    try:
        number = float(value)
        return number > 0 and number < 1e18
    except (TypeError, ValueError, OverflowError):
        return False


def _positive_or_none(value):
    return float(value) if _is_positive_rate(value) else None


ENCRYPTION_MAP_PATH = os.getenv(
    "ENCRYPTION_MAP_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "deeseek_encryption_map.json"),
)

def load_encryption_map() -> dict:
    try:
        with open(ENCRYPTION_MAP_PATH, "r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data.get("morse"), dict) or not isinstance(data.get("digits"), dict):
            raise ValueError("В карте должны быть словари 'morse' и 'digits'.")
        return data
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        log.error("Не удалось загрузить таблицу шифров %s: %s", ENCRYPTION_MAP_PATH, exc)
        return {"morse": {}, "digits": {}}

ENCRYPTION_MAP = load_encryption_map()


def encode_morse(text: str) -> str:
    table = ENCRYPTION_MAP.get("morse", {})
    parts: list[str] = []
    for char in text.upper():
        if char.isspace():
            if parts and parts[-1] != "/":
                parts.append("/")
            continue
        code = table.get(char, table.get("?", "..--.."))
        code = str(code).replace(".", "·").replace("-", "−")
        parts.append(code)
    return html.escape(" ".join(parts).strip())


def encode_digits(text: str) -> str:
    table = ENCRYPTION_MAP.get("digits", {})
    return "".join(str(table.get(char.upper(), "999")) for char in text)


def decode_morse(text: str) -> str:
    reverse = {str(code).replace("·", ".").replace("−", "-"): char
               for char, code in ENCRYPTION_MAP.get("morse", {}).items()}
    tokens = text.replace("·", ".").replace("−", "-").split()
    out = []
    for token in tokens:
        if token == "/":
            out.append(" ")
        else:
            out.append(reverse.get(token, " "))
    return "".join(out).replace("  ", " ").strip()


def decode_digits(text: str) -> str:
    digits = "".join(ch for ch in text if ch.isdigit())
    table = ENCRYPTION_MAP.get("digits", {})
    reverse = {str(code): char for char, code in table.items()}
    if not digits or len(digits) % 3:
        return ""
    return "".join(reverse.get(digits[i:i + 3], " ") for i in range(0, len(digits), 3))


def encode_mixed(text: str) -> str:
    table = ENCRYPTION_MAP.get("mixed", {})
    fallback = table.get("?", "A0А")
    return "".join(str(table.get(ch.upper(), fallback)) for ch in text)


def decode_mixed(text: str) -> str:
    table = ENCRYPTION_MAP.get("mixed", {})
    reverse = {str(code): char for char, code in table.items()}
    if not text or len(text) % 3:
        return ""
    tokens = [text[i:i + 3] for i in range(0, len(text), 3)]
    if not all(token in reverse for token in tokens):
        return ""
    return "".join(reverse[token] for token in tokens)


def normalize_language_code(language: str) -> str:
    key = language.strip().lower().replace('_', '-').replace('ё', 'е')
    aliases = {
        "русский": "ru", "рус": "ru", "russian": "ru",
        "английский": "en", "англ": "en", "english": "en",
        "латышский": "lv", "латыш": "lv", "latvian": "lv",
        "литовский": "lt", "эстонский": "et", "немецкий": "de", "нем": "de",
        "французский": "fr", "испанский": "es", "итальянский": "it",
        "португальский": "pt", "польский": "pl", "украинский": "uk",
        "турецкий": "tr", "японский": "ja", "корейский": "ko",
        "китайский": "zh-cn", "китайский-упрощенный": "zh-cn",
        "арабский": "ar", "нидерландский": "nl", "голландский": "nl",
        "шведский": "sv", "финский": "fi", "чешский": "cs",
        "румынский": "ro", "греческий": "el", "венгерский": "hu", "болгарский": "bg",
    }
    key = aliases.get(key, key)
    allowed = {"ru", "en", "lv", "lt", "et", "de", "fr", "es", "it", "pt", "pl", "uk", "tr", "ja", "ko", "zh-cn", "ar", "nl", "sv", "fi", "cs", "ro", "el", "hu", "bg"}
    if key not in allowed:
        raise ValueError("unknown target language")
    return "zh-CN" if key == "zh-cn" else key


async def _translate_google(session: aiohttp.ClientSession, text: str, target_lang: str) -> str:
    params = {"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t", "q": text[:4500]}
    async with session.get(
        "https://translate.googleapis.com/translate_a/single",
        params=params,
        headers={"User-Agent": "Mozilla/5.0 DeeSeekTranslator/1.0"},
    ) as response:
        response.raise_for_status()
        payload = await response.json(content_type=None)
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        raise ValueError("unexpected Google translation response")
    chunks = []
    for row in payload[0]:
        if isinstance(row, list) and row and isinstance(row[0], str):
            chunks.append(row[0])
    translated = "".join(chunks).strip()
    if not translated:
        raise ValueError("Google returned an empty translation")
    return translated


async def _translate_mymemory(session: aiohttp.ClientSession, text: str, target_lang: str) -> str:
    if len(text.encode("utf-8")) > 450:
        raise ValueError("text exceeds fallback translator limit")
    params = {"q": text, "langpair": f"autodetect|{target_lang}"}
    async with session.get("https://api.mymemory.translated.net/get", params=params) as response:
        response.raise_for_status()
        data = await response.json(content_type=None)
    if not isinstance(data, dict) or int(data.get("responseStatus", 200)) != 200:
        raise ValueError("MyMemory returned an API error")
    translated = data.get("responseData", {}).get("translatedText", "")
    translated = str(translated).strip()
    error_phrases = (
        "PLEASE SELECT TWO DISTINCT LANGUAGES", "MYMEMORY WARNING", "QUOTA FINISHED",
        "NO QUERY SPECIFIED", "INVALID LANGUAGE PAIR", "PLEASE SELECT TWO DISTINCT LANGUAGES",
    )
    if not translated or any(phrase in translated.upper() for phrase in error_phrases):
        raise ValueError("MyMemory returned an error instead of a translation")
    return translated


async def translate_text(text: str, target_lang: str) -> str:
    target_lang = normalize_language_code(target_lang)
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("empty translation input")
    if len(clean_text) > 4500:
        clean_text = clean_text[:4500]

    timeout = aiohttp.ClientTimeout(total=20, connect=8, sock_read=12)
    errors = []
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for translator in (_translate_google, _translate_mymemory):
            try:
                translated = await translator(session, clean_text, target_lang)
                return html.escape(translated)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"{translator.__name__}: {exc}")
                log.warning("Translation provider %s failed: %s", translator.__name__, exc)
    raise RuntimeError("Все сервисы перевода недоступны: " + "; ".join(errors))


def encryption_menu() -> InlineKeyboardMarkup:
    return kb([
        [("·− Азбука Морзе", "encsel:morse", "primary")],
        [("🔢 Цифровой шифр", "encsel:digits", "primary")],
        [("🧬 Смешанный шифр", "encsel:mixed", "primary")],
        [("⏹ Выключить шифрование", "encsel:off", "danger")],
    ])


@dp.business_connection()
async def on_business_connection(connection: BusinessConnection):
    enabled = bool(connection.is_enabled)
    owner_id = connection.user.id
    if enabled:
        DB.execute(
            """INSERT INTO business_owners(connection_id, owner_id, is_enabled) VALUES (?, ?, 1)
               ON CONFLICT(connection_id) DO UPDATE SET owner_id=excluded.owner_id, is_enabled=1""",
            (connection.id, owner_id),
        )
        log.info("Connection enabled for owner id=%s", owner_id)
        notice = "✅ DeeSeek подключён."
    else:
        DB.execute("UPDATE business_owners SET is_enabled=0 WHERE connection_id=?", (connection.id,))
        log.info("Connection disabled: %s", connection.id)
        notice = "🔌 Подключение DeeSeek отключено."
    DB.commit()
    try:
        await bot.send_message(owner_id, notice)
    except TelegramAPIError as exc:
        log.info("Не удалось отправить уведомление о подключении владельцу %s: %s", owner_id, exc)


@dp.deleted_business_messages()
async def on_deleted_business_messages(event: BusinessMessagesDeleted):
    connection_id = event.business_connection_id
    chat_id = event.chat.id
    owner_id = business_owner_id(connection_id) or OWNER_ID
    for message_id in event.message_ids:
        expected = DB.execute(
            "SELECT 1 FROM business_expected_deletions WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        ).fetchone()
        if expected:
            DB.execute(
                "DELETE FROM business_expected_deletions WHERE connection_id=? AND chat_id=? AND message_id=?",
                (connection_id, chat_id, message_id),
            )
            continue

        saved = DB.execute(
            "SELECT sender_id, sender_name, message_text, message_ts FROM business_chat_messages "
            "WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        ).fetchone()
        if saved and owner_id and business_mode_enabled(connection_id, chat_id, "safemod"):
            deleted_at = datetime.now().strftime('%d.%m.%Y %H:%M:%S')
            body = saved["message_text"] or "[сообщение без текста]"
            notice = (
                "🛡️ <b>SAFEMOD • СООБЩЕНИЕ УДАЛЕНО ВРУЧНУЮ</b>\n"
                f"Чат ID: <code>{chat_id}</code>\n"
                f"От кого: {html.escape(saved['sender_name'] or 'Неизвестный')}\n"
                f"ID отправителя: <code>{saved['sender_id']}</code>\n"
                f"Время удаления: <code>{deleted_at}</code>\n\n"
                f"<blockquote>{html.escape(body[:3500])}</blockquote>"
            )
            try:
                await bot.send_message(owner_id, notice)
            except TelegramAPIError as exc:
                log.warning("Не удалось прислать удалённое сообщение владельцу %s: %s", owner_id, exc)
        DB.execute(
            "DELETE FROM business_chat_messages WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        )
    DB.execute("DELETE FROM business_expected_deletions WHERE created_at<?", (int(time.time()) - 86400,))
    DB.commit()



# ── Text animations (.boom / .love / .void) ───────────────────────────────
async def animate_business_frames(message: Message, frames: list[str], delay: float = 0.45) -> None:
    """Send one business message and edit it through animation frames."""
    if not message.business_connection_id or not frames:
        return
    connection_id = message.business_connection_id
    chat_id = message.chat.id
    sent = await bot.send_message(
        chat_id=chat_id,
        text=frames[0],
        business_connection_id=connection_id,
    )
    for frame in frames[1:]:
        await asyncio.sleep(delay)
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=sent.message_id,
                text=frame,
                business_connection_id=connection_id,
            )
        except TelegramAPIError as exc:
            if "message is not modified" in str(exc).lower():
                continue
            log.debug("Animation frame edit failed: %s", exc)
            break


def boom_frames() -> list[str]:
    stages = [
        "·",
        "•",
        "●",
        "◉",
        "💥",
        "💥💥",
        "💥 💥 💥",
        "🔥💥🔥",
        "ＢＯＯＭ",
        "<b>Ｂ Ｏ Ｏ Ｍ</b>",
        "<b>Ｂ　Ｏ　Ｏ　Ｍ</b>\n\n<code>████████████</code>",
        "<b>Ｂ　Ｏ　Ｏ　Ｍ</b>\n\n<code>▓▓▓▓▓▓▓▓▓▓▓▓</code>\n💥 💥 💥 💥 💥",
        "<b>Ｂ　Ｏ　Ｏ　Ｍ</b>\n\n<code>░░░░░░░░░░░░</code>\n✨ ✨ ✨ ✨ ✨",
        "<b>Ｂ　Ｏ　Ｏ　Ｍ</b>\n\n<code>            </code>\n💨",
        "💨 <i>boom…</i>",
    ]
    return stages


def love_frames() -> list[str]:
    hearts = ["❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍", "💗", "💖", "💝", "💕"]
    frames = []
    line = ""
    for i, h in enumerate(hearts):
        line = (line + " " + h).strip()
        frames.append("💗 <b>LOVE</b>\n" + line)
    frames.append("💗 <b>LOVE</b>\n" + " ".join(hearts) + "\n\n<b>❤ ＬＯＶＥ ❤</b>")
    frames.append(
        "💗 <b>LOVE</b>\n"
        + "\n".join(
            " ".join(hearts[(i + j) % len(hearts)] for j in range(6))
            for i in range(4)
        )
        + "\n\n<b>❤ ＬＯＶＥ ❤</b>"
    )
    frames.append("💕 <b>LOVE FOREVER</b> 💕\n" + " ".join(hearts[:6]) + "\n" + " ".join(hearts[6:]))
    return frames


def void_frames() -> list[str]:
    stars = ["·", "✦", "✧", "★", "☆", "✶", "✹", "✵"]
    frames = []
    sky = [[" " for _ in range(12)] for _ in range(5)]
    for step in range(12):
        for r in range(5):
            for c in range(12):
                if (r * 7 + c * 3 + step) % 5 == 0:
                    sky[r][c] = random.choice(stars)
                elif (r + c + step) % 9 == 0:
                    sky[r][c] = "·"
                else:
                    sky[r][c] = " "
        art = "\n".join("".join(row) for row in sky)
        title = "⬛ <b>VOID</b>" if step % 2 == 0 else "🌌 <b>VOID</b>"
        frames.append(f"{title}\n<pre>{html.escape(art)}</pre>")
    frames.append("⬛ <b>VOID</b>\n<pre>            \n   ✦   ·    \n      ✧     \n ·       ★  \n            </pre>\n<i>тишина…</i>")
    return frames


def glitchwave_frames(text: str) -> list[str]:
    body = (text or "GLITCH").strip()[:80]
    esc = html.escape(body)
    frames = []
    noise = ["░", "▒", "▓", "█", "▄", "▀", "■", "□"]
    for step in range(10):
        chars = list(body)
        for i in range(len(chars)):
            if (i + step) % 3 == 0:
                chars[i] = random.choice(noise)
        wave = html.escape("".join(chars))
        bar = "".join(noise[(i + step) % len(noise)] for i in range(12))
        frames.append(f"👾 <b>GLITCHWAVE</b>\n<code>{bar}</code>\n{wave}\n<code>{bar[::-1]}</code>")
    frames.append(f"👾 <b>GLITCHWAVE</b>\n✨ {esc} ✨")
    return frames


def pulse_frames(name: str) -> list[str]:
    nick = (name or "target").strip()[:40]
    esc = html.escape(nick)
    rings = ["·", "o", "O", "◎", "◉", "●", "◉", "◎", "O", "o", "·"]
    frames = []
    for i, r in enumerate(rings):
        pad = " " * (i % 3)
        frames.append(f"💓 <b>PULSE</b>\n{pad}{r} {r} {r}\n   <b>{esc}</b>\n{pad}{r} {r} {r}")
    frames.append(f"💓 <b>PULSE</b>\n◉ <b>{esc}</b> ◉\n<i>signal locked</i>")
    return frames


def mirror_frames(text: str) -> list[str]:
    body = (text or "mirror").strip()[:120]
    esc = html.escape(body)
    rev = html.escape(body[::-1])
    frames = [
        f"🪞 <b>MIRROR</b>\n{esc}",
        f"🪞 <b>MIRROR</b>\n{esc}\n<i>…</i>",
        f"🪞 <b>MIRROR</b>\n{esc}\n{rev}",
        f"🪞 <b>MIRROR</b>\n<code>{esc}</code>\n<code>{rev}</code>",
        f"🪞 <b>MIRROR</b>\n<b>{esc}</b>\n<b>{rev}</b>\n✨",
    ]
    return frames


def storm_frames() -> list[str]:
    stages = [
        "☁️ <b>STORM</b>\n· · ·",
        "☁️☁️ <b>STORM</b>\n· · · · ·",
        "⛈️ <b>STORM</b>\n⚡",
        "⛈️ <b>STORM</b>\n⚡ ⚡",
        "🌩️ <b>STORM</b>\n⚡ ⚡ ⚡\n<i>boom</i>",
        "🌧️ <b>STORM</b>\n` ` ` ` ` ` `",
        "🌧️ <b>STORM</b>\n. . . . . . .",
        "🌫️ <b>STORM</b>\n· · ·",
        "🌤️ <b>STORM</b>\n<i>тишина</i>",
        "☀️ <b>STORM</b>\n<code>survivors: 1</code>",
    ]
    return stages


def ghostping_frames(target: str) -> list[str]:
    who = (target or "someone").strip()[:40]
    esc = html.escape(who)
    return [
        f"👻 <b>GHOSTPING</b>\n{esc}",
        f"👻 <b>GHOSTPING</b>\n<i>{esc}</i>",
        "👻 <b>GHOSTPING</b>\n· · ·",
        "👻",
        " ",
        f"👻 <b>GHOSTPING</b>\n{esc}\n<code>seen?</code>",
        f"👻 <b>GHOSTPING</b>\n{esc}\n<code>👻 seen</code>",
    ]


# ── Крестики-нолики (.xox) ────────────────────────────────────────────────
XOX_GAMES: dict[str, dict] = {}


def _xox_key(connection_id: str, chat_id: int) -> str:
    return f"{connection_id}:{chat_id}"


def _xox_symbol_cell(value: str) -> str:
    if value == "X":
        return "❌"
    if value == "O":
        return "⭕️"
    return "·"


def _xox_board_markup(game: dict, finished: bool = False) -> InlineKeyboardMarkup:
    rows = []
    board = game["board"]
    for r in range(3):
        row = []
        for c in range(3):
            idx = r * 3 + c
            cell = board[idx]
            if cell:
                # occupied — red style
                row.append(_make_btn(_xox_symbol_cell(cell), f"xox:cell:{idx}", "danger"))
            elif finished:
                row.append(_make_btn(" ", f"xox:noop:{idx}", "primary"))
            else:
                row.append(_make_btn(" ", f"xox:cell:{idx}", "success"))
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _xox_check_winner(board: list[str]) -> Optional[str]:
    wins = (
        (0, 1, 2), (3, 4, 5), (6, 7, 8),
        (0, 3, 6), (1, 4, 7), (2, 5, 8),
        (0, 4, 8), (2, 4, 6),
    )
    for a, b, c in wins:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a]
    if all(board):
        return "draw"
    return None


def _xox_status_text(game: dict) -> str:
    p1 = game["p1"]
    p2 = game["p2"]
    names = game["names"]
    symbols = game["symbols"]
    turn = game["turn"]
    lines = [
        "🎮 <b>КРЕСТИКИ-НОЛИКИ</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"{html.escape(names.get(p1, str(p1)))} — <b>{_xox_symbol_cell(symbols[p1])}</b>",
        f"{html.escape(names.get(p2, str(p2)))} — <b>{_xox_symbol_cell(symbols[p2])}</b>",
        "",
    ]
    winner = _xox_check_winner(game["board"])
    if winner == "draw":
        lines.append("🤝 <b>Ничья!</b>")
    elif winner in ("X", "O"):
        winner_id = p1 if symbols[p1] == winner else p2
        lines.append(f"🏆 Победитель: <b>{html.escape(names.get(winner_id, str(winner_id)))}</b> {_xox_symbol_cell(winner)}")
    else:
        lines.append(f"Ход: <b>{html.escape(names.get(turn, str(turn)))}</b> {_xox_symbol_cell(symbols[turn])}")
    return "\n".join(lines)


async def business_command_owner(message: Message) -> bool:
    """Разрешает команды только владельцу Business-аккаунта.
    Если запись в БД пропала (рестарт/новая БД) — подтягиваем владельца из Telegram и сохраняем.
    """
    if not message.business_connection_id or not message.from_user:
        return False
    connection_id = message.business_connection_id
    owner_id = business_owner_id(connection_id)

    # Если в БД нет активного владельца — восстановить из Telegram API
    if owner_id is None:
        try:
            conn = await bot.get_business_connection(connection_id)
            if conn and getattr(conn, "user", None):
                owner_id = int(conn.user.id)
                enabled = 1 if getattr(conn, "is_enabled", True) else 0
                DB.execute(
                    """INSERT INTO business_owners(connection_id, owner_id, is_enabled) VALUES (?, ?, ?)
                       ON CONFLICT(connection_id) DO UPDATE SET owner_id=excluded.owner_id, is_enabled=excluded.is_enabled""",
                    (connection_id, owner_id, enabled),
                )
                DB.commit()
                log.info(
                    "Restored business owner from API: connection=%s owner=%s enabled=%s",
                    connection_id, owner_id, enabled,
                )
        except Exception as exc:
            log.warning("get_business_connection failed for %s: %s", connection_id, exc)
            if OWNER_ID and message.from_user.id == OWNER_ID:
                owner_id = OWNER_ID
            else:
                owner_id = message.from_user.id
            DB.execute(
                """INSERT INTO business_owners(connection_id, owner_id, is_enabled) VALUES (?, ?, 1)
                   ON CONFLICT(connection_id) DO UPDATE SET owner_id=excluded.owner_id, is_enabled=1""",
                (connection_id, owner_id),
            )
            DB.commit()
            log.info("Registered provisional business owner: connection=%s owner=%s", connection_id, owner_id)

    if owner_id is None:
        owner_id = OWNER_ID if OWNER_ID else message.from_user.id

    if message.from_user.id != owner_id:
        # Не спамим в чат «команды только владельцу» — просто игнорируем.
        log.info(
            "Ignore non-owner command: user=%s owner=%s connection=%s",
            message.from_user.id, owner_id, connection_id,
        )
        return False
    return True


def unmute1_status_text(connection_id: str, chat_id: int, enabled: bool, chat_label: str = "Собеседник", initiator_label: str = "DeeSeek_robot") -> str:
    state = "ВКЛЮЧЕНО" if enabled else "ВЫКЛЮЧЕНО"
    return (
        f"🏴‍☠️ <b>Обход мута {state}</b>\n"
        "┌ Инициатор: " + html.escape(initiator_label[:100]) + "\n"
        "└ Собеседник: " + html.escape(chat_label[:100])
    )


def unmute1_keyboard(connection_id: str, chat_id: int, enabled: bool) -> InlineKeyboardMarkup:
    label = "ВКЛЮЧЕНО" if enabled else "ВЫКЛЮЧЕНО"
    style = "success" if enabled else "danger"
    return InlineKeyboardMarkup(inline_keyboard=[[
        _make_btn(label, f"unmute1:toggle:{connection_id}:{chat_id}", style)
    ]])


def command_page_text(page: int) -> str:
    # Только команды с галочкой + новая .temp
    pages = {
        1: [
            (".cmd", "список команд"),
            (".mute 30m причина", "включить мут"),
            (".unmute", "снять мут"),
            (".unmute1", "обход мута"),
            (".warn 100", "лимит сообщений"),
            (".unwarn", "выключить лимит"),
            (".blink", "фильтр ссылок"),
            (".unblink", "выключить фильтр ссылок"),
            (".safemod", "копии удалений"),
            (".unsafemod", "выключить копии удалений"),
            (".trigger", "слова-триггеры"),
            (".clear", "удалить сохранённые сообщения"),
            (".id", "ID чата"),
            (".userinfo", "информация о чате"),
            (".encryption", "шифрование"),
            (".tl текст", "перевод / расшифровка"),
        ],
        2: [
            (".qr текст", "QR-код"),
            (".genpass 16", "пароль"),
            (".note add/get/list", "заметки"),
            (".ping", "задержка"),
            (".remind 10m текст", "напоминание"),
            (".whois сайт.com", "информация о домене"),
            (".stats", "статистика"),
            (".time", "мировое время"),
            (".temp текст", "печать по словам (медленно)"),
        ],
        3: [
            (".spam 5 текст", "повторить текст"),
            (".fakechat текст", "шуточный диалог"),
            (".clone текст", "копия текста"),
            (".love", "радужные сердечки"),
            (".duel", "дуэль"),
            (".xox", "крестики-нолики"),
            (".glitchwave текст", "глитч-волна"),
            (".pulse ник", "пульс вокруг ника"),
            (".mirror текст", "зеркало текста"),
            (".storm", "шторм"),
            (".ghostping цель", "призрачный пинг"),
        ],
        4: [
            (".check", "досье по чату"),
            (".filter on слово", "тихий фильтр слов"),
            (".last 20", "последние сообщения"),
            (".alias .м .mute", "алиас команды"),
            (".auto on текст", "автоответ после тишины"),
            (".boom", "взрыв"),
            (".void", "пустота"),
            (".temp текст", "печать по словам"),
        ],
    }
    total = 4
    page = max(1, min(total, page))
    lines = [f"<b>DEESEEK · КОМАНДЫ {page}/{total}</b>", "━━━━━━━━━━━━━━━━━━", ""]
    lines.extend(f"<code>{html.escape(cmd)}</code> — {html.escape(desc)}" for cmd, desc in pages[page])
    return "\n".join(lines)


def command_page_keyboard(page: int) -> InlineKeyboardMarkup:
    total = 4
    buttons = []
    if page > 1:
        buttons.append(_make_btn("НАЗАД", f"cmdpage:{page-1}", "primary"))
    buttons.append(_make_btn(f"{page}/{total}", "cmdpage:noop", "primary"))
    if page < total:
        buttons.append(_make_btn("ВПЕРЁД", f"cmdpage:{page+1}", "success"))
    return InlineKeyboardMarkup(inline_keyboard=[buttons])



@dp.callback_query(F.data.startswith("xox:"))
async def cb_xox(call: CallbackQuery):
    if not call.message or not call.from_user:
        await call.answer()
        return
    parts = (call.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    connection_id = getattr(call.message, "business_connection_id", None)
    chat_id = call.message.chat.id

    if action == "noop":
        await call.answer()
        return

    if action == "accept":
        # data: xox:accept:connection_id:chat_id
        if len(parts) < 4:
            await call.answer("Некорректная кнопка", show_alert=True)
            return
        connection_id = parts[2]
        try:
            chat_id = int(parts[3])
        except ValueError:
            await call.answer("Некорректный чат", show_alert=True)
            return
        key = _xox_key(connection_id, chat_id)
        game = XOX_GAMES.get(key)
        if not game or game.get("status") != "pending":
            await call.answer("Вызов уже неактуален.", show_alert=True)
            return
        if call.from_user.id == game["challenger_id"]:
            await call.answer("Ты кинул вызов — принять может только собеседник.", show_alert=True)
            return
        if call.from_user.id != game["invitee_id"]:
            await call.answer("Этот вызов не для тебя.", show_alert=True)
            return

        # Assign symbols randomly
        symbols_order = ["X", "O"]
        random.shuffle(symbols_order)
        p1 = game["challenger_id"]
        p2 = game["invitee_id"]
        game["p1"] = p1
        game["p2"] = p2
        game["symbols"] = {p1: symbols_order[0], p2: symbols_order[1]}
        game["turn"] = p1  # challenger starts
        game["status"] = "playing"
        game["board"] = [""] * 9
        # update invitee display name from clicker if available
        uname = ("@" + call.from_user.username) if call.from_user.username else (call.from_user.full_name or str(call.from_user.id))
        game["names"][p2] = uname
        XOX_GAMES[key] = game

        text = _xox_status_text(game)
        markup = _xox_board_markup(game)
        try:
            await call.message.edit_text(text, reply_markup=markup)
        except TelegramAPIError:
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                business_connection_id=connection_id,
                reply_markup=markup,
            )
        await call.answer("Вызов принят! Игра началась.")
        return

    if action == "cell":
        if not connection_id:
            # try recover from any active game matching this chat
            for k, g in list(XOX_GAMES.items()):
                if g.get("chat_id") == chat_id and g.get("status") == "playing":
                    connection_id = g.get("connection_id")
                    break
        if not connection_id:
            await call.answer("Игра не найдена.", show_alert=True)
            return
        key = _xox_key(connection_id, chat_id)
        game = XOX_GAMES.get(key)
        if not game or game.get("status") != "playing":
            await call.answer("Партия уже завершена или не найдена.", show_alert=True)
            return
        try:
            idx = int(parts[2])
        except (ValueError, IndexError):
            await call.answer()
            return
        if idx < 0 or idx > 8:
            await call.answer()
            return
        uid = call.from_user.id
        if uid not in (game["p1"], game["p2"]):
            await call.answer("Ты не участник этой партии.", show_alert=True)
            return
        if uid != game["turn"]:
            await call.answer("Сейчас ход соперника.", show_alert=True)
            return
        if game["board"][idx]:
            await call.answer("Клетка уже занята.", show_alert=True)
            return

        symbol = game["symbols"][uid]
        game["board"][idx] = symbol
        winner = _xox_check_winner(game["board"])
        if winner:
            game["status"] = "finished"
            text = _xox_status_text(game)
            markup = _xox_board_markup(game, finished=True)
            try:
                await call.message.edit_text(text, reply_markup=markup)
            except TelegramAPIError:
                pass
            # keep finished game briefly then drop
            XOX_GAMES[key] = game
            await call.answer("Партия окончена!")
            return

        # switch turn
        game["turn"] = game["p2"] if uid == game["p1"] else game["p1"]
        XOX_GAMES[key] = game
        text = _xox_status_text(game)
        markup = _xox_board_markup(game)
        try:
            await call.message.edit_text(text, reply_markup=markup)
        except TelegramAPIError as exc:
            if "message is not modified" not in str(exc).lower():
                log.warning("xox board edit failed: %s", exc)
        await call.answer()
        return

    await call.answer()


@dp.callback_query(F.data.startswith("mg:"))
async def cb_minigame(call: CallbackQuery):
    if not call.message:
        await call.answer()
        return
    parts = call.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    try:
        if action in {"quiz", "riddle"}:
            correct, selected = int(parts[2]), int(parts[3])
            options = call.message.reply_markup.inline_keyboard if call.message.reply_markup else []
            chosen = ""
            correct_text = ""
            flat = [button for row in options for button in row]
            if 0 <= selected < len(flat):
                chosen = flat[selected].text
            if 0 <= correct < len(flat):
                correct_text = flat[correct].text
            ok = selected == correct
            result = "Верно!" if ok else f"Неверно. Правильный ответ: {correct_text}."
            await call.message.edit_text((call.message.text or "") + "\n\n" + result, reply_markup=None)
            await call.answer("Верно!" if ok else "Неправильно")
            return
        if action == "roulette":
            tasks = ["Придумай смешной ник", "Напиши комплимент собеседнику", "Загадай загадку", "Расскажи короткий факт", "Придумай название игры", "Опиши настроение тремя словами"]
            task = random.choice(tasks)
            await call.message.edit_text("<b>РУЛЕТКА</b>\nЗадание: " + html.escape(task), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_make_btn("ЕЩЁ ЗАДАНИЕ", "mg:roulette", "success")]]))
            await call.answer()
            return
        if action == "duel":
            move = parts[2] if len(parts) > 2 else "attack"
            if move == "again":
                await call.message.edit_text("<b>ДУЭЛЬ</b>\nВыбери действие:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_make_btn("АТАКА", "mg:duel:attack", "danger"), _make_btn("ЗАЩИТА", "mg:duel:defend", "success")]]))
                await call.answer()
                return
            player_score = random.randint(1, 100) + (10 if move == "defend" else 0)
            rival_score = random.randint(1, 100)
            winner = "Ты победил" if player_score >= rival_score else "Соперник победил"
            await call.message.edit_text(f"<b>ДУЭЛЬ</b>\nТвой результат: <b>{player_score}</b>\nРезультат соперника: <b>{rival_score}</b>\n{winner}.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_make_btn("ЕЩЁ РАУНД", "mg:duel:again", "success")]]))
            await call.answer()
            return
        if action in {"boss", "heal"}:
            player_hp, boss_hp = int(parts[2]), int(parts[3])
            if action == "boss":
                boss_hp = max(0, boss_hp - random.randint(12, 28))
            else:
                player_hp = min(100, player_hp + random.randint(12, 22))
            if boss_hp > 0:
                player_hp = max(0, player_hp - random.randint(5, 17))
            if player_hp <= 0 or boss_hp <= 0:
                result = "Ты победил босса!" if boss_hp <= 0 else "Босс победил. Начни заново командой .bossfight."
                await call.message.edit_text(f"<b>BOSS FIGHT</b>\nТвоё здоровье: <b>{player_hp}</b>\nЗдоровье босса: <b>{boss_hp}</b>\n{result}", reply_markup=None)
            else:
                markup = InlineKeyboardMarkup(inline_keyboard=[[_make_btn("АТАКОВАТЬ", f"mg:boss:{player_hp}:{boss_hp}", "danger"), _make_btn("ЛЕЧИТЬСЯ", f"mg:heal:{player_hp}:{boss_hp}", "success")]])
                await call.message.edit_text(f"<b>BOSS FIGHT</b>\nТвоё здоровье: <b>{player_hp}</b>\nЗдоровье босса: <b>{boss_hp}</b>\nВыбери действие:", reply_markup=markup)
            await call.answer()
            return
        if action == "story":
            choice = parts[2] if len(parts) > 2 else "1"
            endings = {"1": "Ты открыл дверь и нашёл старую карту.", "2": "Терминал включился и показал секретный код.", "3": "Ты вернулся назад, сохранив найденные записи."}
            await call.message.edit_text("<b>ИСТОРИЯ</b>\n" + endings.get(choice, endings["1"]), reply_markup=None)
            await call.answer()
            return
    except (ValueError, IndexError, TelegramAPIError) as exc:
        log.warning("Mini-game callback failed: %s", exc)
        await call.answer("Не удалось выполнить ход. Запусти игру заново.", show_alert=True)
        return
    await call.answer()


@dp.callback_query(F.data.startswith("unmute1:"))
async def cb_unmute1_toggle(call: CallbackQuery):
    try:
        _, action, connection_id, chat_id_raw = call.data.split(":", 3)
        chat_id = int(chat_id_raw)
    except (ValueError, AttributeError):
        await call.answer("Некорректная кнопка", show_alert=True)
        return
    owner_id = business_owner_id(connection_id) or OWNER_ID
    if not call.from_user or call.from_user.id != owner_id:
        await call.answer("Эта кнопка доступна только владельцу аккаунта", show_alert=True)
        return
    enabled = not business_mode_enabled(connection_id, chat_id, "unmute1")
    set_business_mode(connection_id, chat_id, "unmute1", enabled)
    chat_label = "Собеседник"
    if call.message and getattr(call.message, "chat", None):
        chat = call.message.chat
        chat_label = (f"{chat.first_name or ''} {chat.last_name or ''}".strip() or (f"@{chat.username}" if chat.username else str(chat.id)))
    try:
        me = await bot.get_me()
        initiator_label = f"@{me.username}" if me.username else me.first_name
    except TelegramAPIError:
        initiator_label = "DeeSeek_robot"
    status = unmute1_status_text(connection_id, chat_id, enabled, chat_label, initiator_label)
    try:
        await call.message.edit_text(status, reply_markup=unmute1_keyboard(connection_id, chat_id, enabled))
    except TelegramAPIError:
        if call.message:
            await call.message.answer(status, reply_markup=unmute1_keyboard(connection_id, chat_id, enabled))
    await call.answer("Обход мута включён" if enabled else "Обход мута выключен")


@dp.callback_query(F.data.startswith("cmdpage:"))
async def cb_command_page(call: CallbackQuery):
    try:
        page_raw = call.data.split(":", 1)[1]
        if page_raw == "noop":
            await call.answer()
            return
        page = max(1, min(4, int(page_raw)))
    except (ValueError, AttributeError):
        await call.answer()
        return
    try:
        await call.message.edit_text(command_page_text(page), reply_markup=command_page_keyboard(page))
    except TelegramAPIError:
        pass
    await call.answer()


@dp.business_message()
async def handle_business_message(message: Message):
    connection_id = message.business_connection_id
    # Важное: у некоторых сообщений, отправленных Business-ботами,
    # message.from_user может отсутствовать. Не выходим до проверки мута.
    if not connection_id:
        return

    raw_content = message.text or message.caption or ""
    text = raw_content.strip()
    lowered = text.lower()

    owner_id = business_owner_id(connection_id) or OWNER_ID
    is_owner_message = bool(message.from_user and message.from_user.id == owner_id)
    sender_business_bot = getattr(message, "sender_business_bot", None)
    is_our_business_bot = (
        sender_business_bot is not None and sender_business_bot.id == bot.id
    )
    # Сообщения владельца, отправленные вручную, не блокируем.
    # Сообщение стороннего Business-бота не считается сообщением владельца,
    # даже если Telegram показывает владельца в from_user.
    is_owner_manual_message = is_owner_message and sender_business_bot is None

    # Собственная защита от обхода классического Business-мута:
    # проверяем мут ДО триггеров/автоответов и ДО игнорирования сообщений
    # сторонних Business-ботов. Иначе их повторный текст проскальзывает.
    mute = DB.execute(
        "SELECT until_ts FROM business_mutes WHERE connection_id=? AND chat_id=?",
        (connection_id, message.chat.id),
    ).fetchone()
    if mute:
        expiry = mute["until_ts"]
        if expiry is None or int(expiry) > int(time.time()):
            if not is_our_business_bot and not is_owner_manual_message:
                await auto_delete_business_message(message, "активный собственный мут")
                return
        else:
            DB.execute(
                "DELETE FROM business_mutes WHERE connection_id=? AND chat_id=?",
                (connection_id, message.chat.id),
            )
            DB.commit()

    # Архивируем также сообщения, пришедшие от Business-ботов: .clear сможет
    # удалить их, если Telegram разрешает удаление и сообщение было получено этим ботом.
    if sender_business_bot is not None:
        record_business_message(message, raw_content)
        return

    # Если это не мут и отправитель не определён, дальше команды обрабатывать нельзя.
    if not message.from_user:
        return

    # .unmute1: relay manual owner messages through DeeSeek while enabled.
    # Commands still pass through the normal command handler.
    if is_owner_manual_message and business_mode_enabled(connection_id, message.chat.id, "unmute1") and text and not text.startswith("."):
        await try_delete_business_message(message)
        await business_send(message, html.escape(raw_content))
        return

    record_business_message(message, raw_content)
    if not is_owner_message:
        warn = DB.execute(
            "SELECT * FROM business_warn_rules WHERE connection_id=? AND chat_id=? AND enabled=1",
            (connection_id, message.chat.id),
        ).fetchone()
        if warn:
            next_count = int(warn["seen_count"]) + 1
            DB.execute(
                "UPDATE business_warn_rules SET seen_count=? WHERE connection_id=? AND chat_id=?",
                (next_count, connection_id, message.chat.id),
            )
            DB.commit()
            if next_count >= int(warn["threshold"]):
                DB.execute(
                    "INSERT INTO business_mutes(connection_id, chat_id, until_ts, reason, moderator_id, created_at) VALUES (?, ?, NULL, ?, ?, ?) "
                    "ON CONFLICT(connection_id, chat_id) DO UPDATE SET until_ts=NULL, reason=excluded.reason, moderator_id=excluded.moderator_id, created_at=excluded.created_at",
                    (connection_id, message.chat.id, f"Лимит сообщений {warn['threshold']} достигнут", owner_id, int(time.time())),
                )
                DB.execute("UPDATE business_warn_rules SET enabled=0 WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
                DB.commit()
                await auto_delete_business_message(message, "достигнут лимит сообщений (.warn)")
                try:
                    await bot.send_message(owner_id, f"⚠️ Чат <code>{message.chat.id}</code> замучен навсегда: достигнут лимит {warn['threshold']} сообщений.")
                except TelegramAPIError:
                    pass
                return

        if business_mode_enabled(connection_id, message.chat.id, "blink") and message_contains_link(message, raw_content):
            await auto_delete_business_message(message, "ссылка (.blink)")
            return

        if business_mode_enabled(connection_id, message.chat.id, "triggers") and raw_content:
            triggers = DB.execute(
                "SELECT trigger_text FROM business_triggers WHERE connection_id=? AND chat_id=?",
                (connection_id, message.chat.id),
            ).fetchall()
            matched = next((row["trigger_text"] for row in triggers if row["trigger_text"] and row["trigger_text"].casefold() in raw_content.casefold()), None)
            if matched:
                await auto_delete_business_message(message, f"триггер: {matched}")
                return

        # .filter — тихое удаление по словам
        if business_mode_enabled(connection_id, message.chat.id, "wordfilter") and raw_content:
            frows = DB.execute(
                "SELECT word FROM business_filters WHERE connection_id=? AND chat_id=?",
                (connection_id, message.chat.id),
            ).fetchall()
            hit = next((r["word"] for r in frows if r["word"] and r["word"].casefold() in raw_content.casefold()), None)
            if hit:
                await auto_delete_business_message(message, f"filter: {hit}")
                return

        # .auto — автоответ после тишины
        auto_row = DB.execute(
            "SELECT body, silence_hours, last_peer_ts FROM business_auto_replies WHERE connection_id=? AND chat_id=? AND enabled=1",
            (connection_id, message.chat.id),
        ).fetchone()
        if auto_row and auto_row["body"]:
            now_ts = int(time.time())
            last_ts = int(auto_row["last_peer_ts"] or 0)
            silence = max(1, int(auto_row["silence_hours"] or 6)) * 3600
            # обновляем last_peer всегда
            DB.execute(
                "UPDATE business_auto_replies SET last_peer_ts=? WHERE connection_id=? AND chat_id=?",
                (now_ts, connection_id, message.chat.id),
            )
            DB.commit()
            if last_ts > 0 and (now_ts - last_ts) >= silence:
                try:
                    await business_send(message, html.escape(str(auto_row["body"])[:3500]))
                except Exception:
                    pass

        # Сообщения собеседника (не владельца автоматизации) — только фильтры.
        return

    if not await business_command_owner(message):
        return
    if not text:
        return

    # Раскрытие .alias перед разбором команд
    if message.from_user and text.startswith("."):
        parts_alias = text.split(maxsplit=1)
        alias_key = parts_alias[0].casefold()
        alias_row = DB.execute(
            "SELECT target FROM business_aliases WHERE connection_id=? AND owner_id=? AND alias=?",
            (connection_id, message.from_user.id, alias_key),
        ).fetchone()
        if alias_row and alias_row["target"]:
            rest = parts_alias[1] if len(parts_alias) > 1 else ""
            text = (str(alias_row["target"]) + (" " + rest if rest else "")).strip()
            lowered = text.lower()

    pending_key = (connection_id, message.chat.id, message.from_user.id)
    if pending_key in TRIGGER_PENDING and not lowered.startswith(".trigger"):
        TRIGGER_PENDING.discard(pending_key)
        added = await add_trigger_words(connection_id, message.chat.id, text)
        await business_send(message, f"✅ Добавлено записей триггеров: <b>{added}</b>. Всего: <b>{DB.execute('SELECT COUNT(*) FROM business_triggers WHERE connection_id=? AND chat_id=?', (connection_id, message.chat.id)).fetchone()[0]}</b>.")
        return

    command_names = (
        ".cmd", ".id", ".userinfo", ".warn", ".unwarn", ".blink", ".unblink",
        ".clear", ".safemod", ".unsafemod", ".trigger", ".encryption", ".tl",
        ".mute", ".unmute", ".unmute1", ".spam", ".time", ".qr", ".genpass",
        ".note", ".ping", ".remind", ".whois", ".stats", ".fakechat", ".clone",
        ".love", ".duel", ".xox", ".temp",
        ".glitchwave", ".pulse", ".mirror", ".storm", ".ghostping",
        ".check", ".filter", ".last", ".alias", ".auto",
        ".boom", ".void",
    )
    is_business_command = any(lowered == name or lowered.startswith(name + " ") for name in command_names)
    anime_enabled = business_mode_enabled(connection_id, message.chat.id, "anime")
    morse_enabled = business_mode_enabled(connection_id, message.chat.id, "encryption_morse")
    digits_enabled = business_mode_enabled(connection_id, message.chat.id, "encryption_digits")
    mixed_enabled = business_mode_enabled(connection_id, message.chat.id, "encryption_mixed")
    if not is_business_command and not (anime_enabled or morse_enabled or digits_enabled or mixed_enabled):
        return

    if is_business_command and command_already_handled(connection_id, message.message_id):
        return
    if is_business_command:
        bump_daily_stat(connection_id, "commands", 1)

    if owner_id is None:
        owner_id = message.from_user.id
    account = get_user(owner_id)
    # Free-тариф разрешён; проверка доступа к конкретной команде ниже
    if is_business_command:
        cmd_base = lowered.split()[0] if lowered else ""
        ok, deny_msg = can_use_command(account, cmd_base)
        if not ok:
            await try_delete_business_message(message)
            await business_send(message, deny_msg + f"\n\nТарифы: /start → 💎 Тарифы\nВладелец: @{OWNER_USERNAME}")
            return

    # ── DeeSeek Fun / Hardcore commands ────────────────────────────────
    arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
    profile = get_fun_profile(connection_id, message.chat.id, owner_id)
    if lowered == ".unmute1":
        enabled = not business_mode_enabled(connection_id, message.chat.id, "unmute1")
        set_business_mode(connection_id, message.chat.id, "unmute1", enabled)
        await try_delete_business_message(message)
        chat_label = (f"{message.chat.first_name or ''} {message.chat.last_name or ''}".strip() or (f"@{message.chat.username}" if message.chat.username else str(message.chat.id)))
        try:
            me = await bot.get_me()
            initiator_label = f"@{me.username}" if me.username else me.first_name
        except TelegramAPIError:
            initiator_label = "DeeSeek_robot"
        status = unmute1_status_text(connection_id, message.chat.id, enabled, chat_label, initiator_label)
        await business_send(message, status, unmute1_keyboard(connection_id, message.chat.id, enabled))
        return

    if lowered.startswith(".fakechat"):
        body = arg or "Придумай смешной диалог"
        await try_delete_business_message(message)
        await business_send(message, "🎭 <b>FAKE CHAT</b>\n\n<blockquote>Ты: " + html.escape(body[:1200]) + "\nСобеседник: Ого, вот это поворот 😭\nТы: Я сам не ожидал.</blockquote>\n<i>Шуточная постановка, не реальная переписка.</i>")
        return
    if lowered.startswith(".clone"):
        body = arg or ((message.reply_to_message.text or message.reply_to_message.caption or "") if message.reply_to_message else "")
        if not body:
            await business_send(message, "Формат: <code>.clone текст</code> — оформить копию текста.")
            return
        await try_delete_business_message(message)
        await business_send(message, "📋 <b>КЛОН ТЕКСТА</b>\n<blockquote>" + html.escape(body[:3500]) + "</blockquote>")
        return
    if lowered.startswith(".reverse"):
        if not arg:
            await business_send(message, "Формат: <code>.reverse текст</code>")
            return
        await try_delete_business_message(message)
        await business_send(message, "🔄 <b>REVERSE</b>\n<code>" + html.escape(arg[::-1][:3500]) + "</code>")
        return
    if lowered.startswith(".glitch"):
        if not arg:
            await business_send(message, "Формат: <code>.glitch текст</code>")
            return
        glitch = "̷".join(list(arg[:800])) + "̸"
        await try_delete_business_message(message)
        await business_send(message, "👾 <b>GLITCH</b>\n" + html.escape(glitch))
        return
    if lowered.startswith(".ascii"):
        if not arg:
            await business_send(message, "Формат: <code>.ascii текст</code>")
            return
        body = arg[:250]
        framed = "┏" + "━" * min(len(body) + 2, 60) + "┓\n┃ " + body + " ┃\n┗" + "━" * min(len(body) + 2, 60) + "┛"
        await try_delete_business_message(message)
        await business_send(message, "🖼 <b>ASCII ART</b>\n<pre>" + html.escape(framed) + "</pre>")
        return
    if lowered == ".hack" or lowered.startswith(".hack "):
        target = arg[:80] or "target"
        lines = ["[ DeeSeek terminal ]", f"> target: {target}", "> initializing modules...", "> scanning: [##########] 100%", "> access: SIMULATED", "> status: JUST A JOKE"]
        await try_delete_business_message(message)
        await business_send(message, "💻 <b>HACK SIMULATOR</b>\n<pre>" + html.escape("\n".join(lines)) + "</pre>\n<i>Это визуальная имитация, никаких устройств бот не взламывает.</i>")
        return
    if lowered == ".matrix":
        glyphs = "01▓▒░アカサタナハマヤラワ"
        rows = ["".join(random.choice(glyphs) for _ in range(18)) for _ in range(7)]
        await try_delete_business_message(message)
        await business_send(message, "🟩 <b>MATRIX</b>\n<pre>" + html.escape("\n".join(rows)) + "</pre>")
        return
    if lowered == ".roulette":
        tasks = ["Придумай смешной ник", "Напиши комплимент собеседнику", "Загадай загадку", "Расскажи короткий факт", "Придумай название игры", "Опиши настроение тремя словами"]
        task = random.choice(tasks)
        await try_delete_business_message(message)
        await business_send(message, "<b>РУЛЕТКА</b>\nЗадание: " + html.escape(task), InlineKeyboardMarkup(inline_keyboard=[[_make_btn("ЕЩЁ ЗАДАНИЕ", "mg:roulette", "success")]]))
        return
    if lowered == ".duel" or lowered.startswith(".duel "):
        await try_delete_business_message(message)
        await business_send(message, "<b>ДУЭЛЬ</b>\nВыбери действие:", InlineKeyboardMarkup(inline_keyboard=[[
            _make_btn("АТАКА", "mg:duel:attack", "danger"),
            _make_btn("ЗАЩИТА", "mg:duel:defend", "success"),
        ]]))
        return
    if lowered == ".bossfight" or lowered.startswith(".bossfight "):
        await try_delete_business_message(message)
        await business_send(message, "<b>BOSS FIGHT</b>\nТвоё здоровье: <b>100</b>\nЗдоровье босса: <b>100</b>\nВыбери действие:", InlineKeyboardMarkup(inline_keyboard=[[
            _make_btn("АТАКОВАТЬ", "mg:boss:100:100", "danger"),
            _make_btn("ЛЕЧИТЬСЯ", "mg:heal:100:100", "success"),
        ]]))
        return
    if lowered.startswith(".roast"):
        body = arg or "сам себя"
        jokes = ["уровень легенды: даже загрузка Windows ждёт тебя быстрее", "у тебя настолько мощная энергетика, что Wi‑Fi сам просит пароль", "ты не опоздал — ты просто живёшь в другой временной зоне", "твоя логика настолько редкая, что её ищут учёные"]
        await try_delete_business_message(message)
        await business_send(message, "🔥 <b>ROAST</b>\n" + html.escape(body[:300]) + " — " + html.escape(random.choice(jokes)))
        return
    if lowered.startswith(".persona"):
        pieces = arg.split(maxsplit=1)
        if not pieces:
            await business_send(message, "Формат: <code>.persona стиль текст</code> — например <code>.persona пират Привет</code>")
            return
        style = pieces[0][:40]
        body = pieces[1] if len(pieces) > 1 else "Привет!"
        try:
            result = await gemini_answer(f"Перепиши сообщение в стиле {style}. Не выдавай себя за реального человека, сохрани смысл, ответь только текстом: {body[:1500]}")
        except Exception:
            result = f"[{style}] {body}"
        await try_delete_business_message(message)
        await business_send(message, "🎭 <b>PERSONA • " + html.escape(style) + "</b>\n" + html.escape(result[:3500]))
        return
    if lowered.startswith(".detective"):
        if not arg:
            await business_send(message, "Формат: <code>.detective текст</code>")
            return
        try:
            result = await gemini_answer("Разбери данный текст как детектив: факты, предположения и противоречия. Не утверждай, что можешь установить личность или скрытые намерения без доказательств. Текст: " + arg[:2500])
        except Exception as exc:
            log.exception(".detective Gemini error")
            result = f"ИИ-анализ не выполнен: {str(exc)[:500]}. Проверь GEMINI_API_KEY и доступность модели в Wispbyte."
        await try_delete_business_message(message)
        await business_send(message, "DETECTIVE\n" + html.escape(result[:3500]))
        return
    if lowered.startswith(".debate"):
        topic = arg or "Нужны ли видеоигры?"
        try:
            result = await gemini_answer("Представь короткие дебаты: 3 аргумента ЗА, 3 аргумента ПРОТИВ и нейтральный итог. Тема: " + topic[:1000])
        except Exception:
            result = "ЗА: есть полезные стороны. ПРОТИВ: есть риски и ограничения. Итог зависит от ситуации."
        await try_delete_business_message(message)
        await business_send(message, "🥊 <b>DEBATE</b>\n" + html.escape(result[:3500]))
        return
    if lowered.startswith(".story"):
        topic = arg or random.choice(["заброшенный город", "космическая станция", "тайный сервер", "магический лес"])
        await try_delete_business_message(message)
        await business_send(message, "<b>ИСТОРИЯ</b>\n" + html.escape(f"Ты оказываешься в месте: {topic[:300]}. Впереди три пути. Что выберешь?"), InlineKeyboardMarkup(inline_keyboard=[[
            _make_btn("ОТКРЫТЬ ДВЕРЬ", "mg:story:1", "primary")],
            [_make_btn("ПРОВЕРИТЬ ТЕРМИНАЛ", "mg:story:2", "success")],
            [_make_btn("УЙТИ НАЗАД", "mg:story:3", "danger")]
        ]))
        return
    if lowered == ".oracle":
        predictions = ["Сегодня ты найдёшь ответ на старый вопрос.", "Не торопись: лучший ход иногда — пауза.", "Случайная идея может оказаться полезной.", "Пора обновить плейлист и настроение.", "Твой следующий квест — сделать что-то новое."]
        await try_delete_business_message(message)
        await business_send(message, "🔮 <b>ORACLE</b>\n" + html.escape(random.choice(predictions)) + "\n<i>Развлекательный случайный прогноз.</i>")
        return
    if lowered == ".quiz" or lowered.startswith(".quiz "):
        quizzes = [
            ("Какой газ растения поглощают при фотосинтезе?", ["Кислород", "Углекислый газ", "Азот", "Водород"], 1),
            ("Сколько сторон у шестиугольника?", ["5", "6", "7", "8"], 1),
            ("Какая планета известна как Красная планета?", ["Венера", "Марс", "Юпитер", "Меркурий"], 1),
            ("Как называется столица Латвии?", ["Вильнюс", "Таллин", "Рига", "Варшава"], 2),
        ]
        q, options, correct = random.choice(quizzes)
        rows = [[_make_btn(option, f"mg:quiz:{correct}:{idx}", "primary")] for idx, option in enumerate(options)]
        await try_delete_business_message(message)
        await business_send(message, "<b>ВИКТОРИНА</b>\n" + html.escape(q) + "\nВыбери ответ:", InlineKeyboardMarkup(inline_keyboard=rows))
        return
    if lowered == ".riddle" or lowered.startswith(".riddle "):
        riddles = [
            ("Что можно увидеть с закрытыми глазами?", ["Сон", "Солнце", "Книгу"], 0),
            ("Чем больше из неё берёшь, тем больше она становится?", ["Коробка", "Яма", "Куча"], 1),
            ("Без рук, без ног, а рисовать умеет?", ["Ветер", "Мороз", "Дождь"], 1),
        ]
        q, options, correct = random.choice(riddles)
        rows = [[_make_btn(option, f"mg:riddle:{correct}:{idx}", "primary")] for idx, option in enumerate(options)]
        await try_delete_business_message(message)
        await business_send(message, "<b>ЗАГАДКА</b>\n" + html.escape(q) + "\nВыбери ответ:", InlineKeyboardMarkup(inline_keyboard=rows))
        return
    if lowered.startswith(".cipher"):
        if not arg:
            await business_send(message, "Формат: <code>.cipher текст</code> — шифр ROT13 для латиницы и ROT33 для кириллицы.")
            return
        def _rotate_char(ch):
            ranges = [(ord('a'), 26), (ord('A'), 26), (ord('а'), 32), (ord('А'), 32)]
            for start, size in ranges:
                if start <= ord(ch) < start + size:
                    return chr(start + ((ord(ch) - start + 13) % size))
            if ch == 'ё': return 'ё'
            if ch == 'Ё': return 'Ё'
            return ch
        cipher = ''.join(_rotate_char(ch) for ch in arg)
        await try_delete_business_message(message)
        await business_send(message, "🔐 <b>CIPHER</b>\nКлюч: ROT13/ROT33\n<code>" + html.escape(cipher[:3500]) + "</code>")
        return
    if lowered.startswith(".react"):
        body = arg or "сообщение"
        emoji = random.choice(["🔥", "😂", "💀", "🤝", "👀", "💯", "🗿", "✨"])
        await try_delete_business_message(message)
        await business_send(message, emoji + " <b>REACTION</b>\n" + html.escape(body[:1000]))
        return
    if lowered.startswith(".quote"):
        body = arg or ((message.reply_to_message.text or message.reply_to_message.caption or "") if message.reply_to_message else "")
        if not body:
            await business_send(message, "Формат: <code>.quote текст</code> или ответь на сообщение командой <code>.quote</code>.")
            return
        await try_delete_business_message(message)
        await business_send(message, "💬 <b>QUOTE</b>\n<blockquote>" + html.escape(body[:3500]) + "</blockquote>")
        return
    if lowered == ".confess":
        prompts = ["Какую странную привычку ты считаешь смешной?", "Какой самый неожиданный комплимент ты получал?", "Какую песню ты слушаешь на повторе?", "Какой вымышленный мир ты бы посетил?"]
        await try_delete_business_message(message)
        await business_send(message, "🗣 <b>CONFESS</b>\n" + html.escape(random.choice(prompts)))
        return
    if lowered == ".truth":
        prompts = ["Какой навык ты хотел бы освоить?", "Какой фильм ты можешь пересматривать?", "Что тебя моментально смешит?", "Какое место ты хотел бы посетить?"]
        await try_delete_business_message(message)
        await business_send(message, "🎯 <b>TRUTH</b>\n" + html.escape(random.choice(prompts)))
        return
    if lowered == ".challenge":
        tasks = ["Придумай название своей команды за 10 секунд.", "Опиши настроение тремя эмодзи.", "Назови три вещи на одну и ту же букву.", "Придумай короткую загадку.", "Напиши мини-историю из пяти слов."]
        await try_delete_business_message(message)
        await business_send(message, "🏁 <b>CHALLENGE</b>\n" + html.escape(random.choice(tasks)))
        return
    if lowered == ".boom" or lowered.startswith(".boom "):
        await try_delete_business_message(message)
        await animate_business_frames(message, boom_frames(), delay=0.35)
        return
    if lowered == ".love" or lowered.startswith(".love "):
        await try_delete_business_message(message)
        await animate_business_frames(message, love_frames(), delay=0.4)
        return
    if lowered == ".void" or lowered.startswith(".void "):
        await try_delete_business_message(message)
        await animate_business_frames(message, void_frames(), delay=0.35)
        return
    if lowered == ".glitchwave" or lowered.startswith(".glitchwave "):
        body = text[len(".glitchwave"):].strip() or "GLITCH"
        await try_delete_business_message(message)
        await animate_business_frames(message, glitchwave_frames(body), delay=0.28)
        return
    if lowered == ".pulse" or lowered.startswith(".pulse "):
        body = text[len(".pulse"):].strip() or (message.from_user.full_name if message.from_user else "target")
        await try_delete_business_message(message)
        await animate_business_frames(message, pulse_frames(body), delay=0.3)
        return
    if lowered == ".mirror" or lowered.startswith(".mirror "):
        body = text[len(".mirror"):].strip() or "mirror"
        await try_delete_business_message(message)
        await animate_business_frames(message, mirror_frames(body), delay=0.35)
        return
    if lowered == ".storm" or lowered.startswith(".storm "):
        await try_delete_business_message(message)
        await animate_business_frames(message, storm_frames(), delay=0.35)
        return
    if lowered == ".ghostping" or lowered.startswith(".ghostping "):
        body = text[len(".ghostping"):].strip() or "someone"
        await try_delete_business_message(message)
        await animate_business_frames(message, ghostping_frames(body), delay=0.4)
        return
    if lowered == ".check" or lowered.startswith(".check "):
        stats = DB.execute(
            "SELECT first_seen, message_count FROM business_chat_stats WHERE connection_id=? AND chat_id=?",
            (connection_id, message.chat.id),
        ).fetchone()
        mute = DB.execute(
            "SELECT until_ts, reason FROM business_mutes WHERE connection_id=? AND chat_id=?",
            (connection_id, message.chat.id),
        ).fetchone()
        warn = DB.execute(
            "SELECT threshold, seen_count, enabled FROM business_warn_rules WHERE connection_id=? AND chat_id=?",
            (connection_id, message.chat.id),
        ).fetchone()
        first_seen = int(stats["first_seen"]) if stats else 0
        count = int(stats["message_count"]) if stats else 0
        lines = ["🕵️ <b>CHECK</b>", "━━━━━━━━━━━━━━━━━━", f"Чат: <code>{message.chat.id}</code>"]
        if first_seen:
            lines.append(f"Первый контакт: <code>{datetime.fromtimestamp(first_seen).strftime('%d.%m.%Y %H:%M')}</code>")
        lines.append(f"Сообщений замечено: <b>{count}</b>")
        if mute:
            until = mute["until_ts"]
            until_s = "навсегда" if until is None else datetime.fromtimestamp(int(until)).strftime("%d.%m.%Y %H:%M")
            lines.append(f"Мут: <b>да</b> · до {until_s}")
            if mute["reason"]:
                lines.append(f"Причина мута: {html.escape(str(mute['reason'])[:200])}")
        else:
            lines.append("Мут: <b>нет</b>")
        if warn and int(warn["enabled"] or 0):
            lines.append(f"Warn: <b>{int(warn['seen_count'])}/{int(warn['threshold'])}</b>")
        else:
            lines.append("Warn: <b>выкл</b>")
        await try_delete_business_message(message)
        await business_send(message, "\n".join(lines))
        return
    if lowered == ".filter" or lowered.startswith(".filter "):
        parts = text.split(maxsplit=2)
        if len(parts) < 2:
            await business_send(message, "Формат:\n<code>.filter on слово</code>\n<code>.filter off слово</code>\n<code>.filter list</code>\n<code>.filter clear</code>")
            return
        action = parts[1].lower()
        if action == "list":
            rows = DB.execute(
                "SELECT word FROM business_filters WHERE connection_id=? AND chat_id=? ORDER BY word LIMIT 100",
                (connection_id, message.chat.id),
            ).fetchall()
            enabled = business_mode_enabled(connection_id, message.chat.id, "wordfilter")
            body = "\n".join("• " + html.escape(r["word"]) for r in rows) if rows else "пусто"
            await try_delete_business_message(message)
            await business_send(message, f"🔇 <b>FILTER</b> · {'ВКЛ' if enabled else 'ВЫКЛ'}\n{body}")
            return
        if action == "clear":
            DB.execute("DELETE FROM business_filters WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
            set_business_mode(connection_id, message.chat.id, "wordfilter", False)
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, "🔇 Фильтр очищен и выключен.")
            return
        if action in {"on", "off"} and len(parts) >= 3:
            word = parts[2].strip().casefold()[:80]
            if not word:
                await business_send(message, "Укажи слово.")
                return
            if action == "on":
                DB.execute(
                    "INSERT OR IGNORE INTO business_filters(connection_id, chat_id, word, created_at) VALUES (?, ?, ?, ?)",
                    (connection_id, message.chat.id, word, int(time.time())),
                )
                set_business_mode(connection_id, message.chat.id, "wordfilter", True)
                DB.commit()
                await try_delete_business_message(message)
                await business_send(message, f"🔇 Фильтр <b>вкл</b> для: <code>{html.escape(word)}</code>")
            else:
                DB.execute(
                    "DELETE FROM business_filters WHERE connection_id=? AND chat_id=? AND word=?",
                    (connection_id, message.chat.id, word),
                )
                left = DB.execute(
                    "SELECT COUNT(*) FROM business_filters WHERE connection_id=? AND chat_id=?",
                    (connection_id, message.chat.id),
                ).fetchone()[0]
                if not left:
                    set_business_mode(connection_id, message.chat.id, "wordfilter", False)
                DB.commit()
                await try_delete_business_message(message)
                await business_send(message, f"🔇 Слово <code>{html.escape(word)}</code> убрано из фильтра.")
            return
        await business_send(message, "Формат: <code>.filter on/off слово</code> · <code>.filter list</code> · <code>.filter clear</code>")
        return
    if lowered == ".last" or lowered.startswith(".last "):
        parts = text.split(maxsplit=1)
        try:
            n = int(parts[1]) if len(parts) > 1 else 10
            n = max(1, min(50, n))
        except ValueError:
            n = 10
        rows = DB.execute(
            "SELECT sender_name, message_text, message_ts FROM business_chat_messages "
            "WHERE connection_id=? AND chat_id=? ORDER BY message_ts DESC LIMIT ?",
            (connection_id, message.chat.id, n),
        ).fetchall()
        if not rows:
            await business_send(message, "📜 Архив пуст — бот ещё не сохранил сообщения этого чата.")
            return
        lines = [f"📜 <b>LAST {len(rows)}</b>", "━━━━━━━━━━━━━━━━━━"]
        for row in reversed(list(rows)):
            ts = datetime.fromtimestamp(int(row["message_ts"])).strftime("%H:%M:%S")
            name = html.escape((row["sender_name"] or "?")[:40])
            body = html.escape((row["message_text"] or "")[:180])
            lines.append(f"<code>{ts}</code> <b>{name}</b>: {body}")
        await try_delete_business_message(message)
        await business_send(message, "\n".join(lines)[:3900])
        return
    if lowered == ".alias" or lowered.startswith(".alias "):
        parts = text.split(maxsplit=2)
        owner = message.from_user.id
        if len(parts) == 1:
            await business_send(message, "Формат:\n<code>.alias .м .mute</code>\n<code>.alias list</code>\n<code>.alias del .м</code>")
            return
        action = parts[1].lower()
        if action == "list":
            rows = DB.execute(
                "SELECT alias, target FROM business_aliases WHERE connection_id=? AND owner_id=? ORDER BY alias",
                (connection_id, owner),
            ).fetchall()
            body = "\n".join(f"<code>{html.escape(r['alias'])}</code> → <code>{html.escape(r['target'])}</code>" for r in rows) if rows else "пусто"
            await try_delete_business_message(message)
            await business_send(message, "🏷️ <b>ALIASES</b>\n" + body)
            return
        if action == "del" and len(parts) >= 3:
            key = parts[2].strip().casefold()
            if not key.startswith("."):
                key = "." + key
            DB.execute(
                "DELETE FROM business_aliases WHERE connection_id=? AND owner_id=? AND alias=?",
                (connection_id, owner, key),
            )
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, f"🏷️ Алиас <code>{html.escape(key)}</code> удалён.")
            return
        # .alias .м .mute
        if len(parts) >= 3:
            alias = parts[1].strip().casefold()
            target = parts[2].strip()
            if not alias.startswith("."):
                alias = "." + alias
            if not target.startswith("."):
                target = "." + target
            if alias in {".alias", ".cmd"}:
                await business_send(message, "Этот алиас нельзя переопределить.")
                return
            DB.execute(
                "INSERT INTO business_aliases(connection_id, owner_id, alias, target, created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(connection_id, owner_id, alias) DO UPDATE SET target=excluded.target, created_at=excluded.created_at",
                (connection_id, owner, alias, target, int(time.time())),
            )
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, f"🏷️ <code>{html.escape(alias)}</code> → <code>{html.escape(target)}</code>")
            return
        await business_send(message, "Формат: <code>.alias .м .mute</code>")
        return
    if lowered == ".auto" or lowered.startswith(".auto "):
        parts = text.split(maxsplit=1)
        arg = parts[1].strip() if len(parts) > 1 else ""
        if not arg or arg.lower() in {"help", "?"}:
            await business_send(
                message,
                "🤖 <b>AUTO</b>\n"
                "<code>.auto on текст</code> — включить автоответ\n"
                "<code>.auto off</code> — выключить\n"
                "<code>.auto hours 6</code> — тишина в часах перед ответом\n"
                "<code>.auto show</code> — текущие настройки",
            )
            return
        if arg.lower() == "off":
            DB.execute(
                "INSERT INTO business_auto_replies(connection_id, chat_id, enabled, updated_at) VALUES (?, ?, 0, ?) "
                "ON CONFLICT(connection_id, chat_id) DO UPDATE SET enabled=0, updated_at=excluded.updated_at",
                (connection_id, message.chat.id, int(time.time())),
            )
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, "🤖 Автоответ выключен.")
            return
        if arg.lower() == "show":
            row = DB.execute(
                "SELECT body, silence_hours, enabled FROM business_auto_replies WHERE connection_id=? AND chat_id=?",
                (connection_id, message.chat.id),
            ).fetchone()
            if not row:
                await business_send(message, "🤖 Автоответ не настроен.")
                return
            await try_delete_business_message(message)
            await business_send(
                message,
                "🤖 <b>AUTO</b>\n"
                f"Статус: <b>{'ВКЛ' if int(row['enabled']) else 'ВЫКЛ'}</b>\n"
                f"Тишина: <b>{int(row['silence_hours'])} ч.</b>\n"
                f"Текст:\n{html.escape((row['body'] or '')[:1500])}",
            )
            return
        if arg.lower().startswith("hours "):
            try:
                hours = int(arg.split(maxsplit=1)[1])
                if not 1 <= hours <= 168:
                    raise ValueError
            except ValueError:
                await business_send(message, "Укажи часы от 1 до 168. Пример: <code>.auto hours 6</code>")
                return
            DB.execute(
                "INSERT INTO business_auto_replies(connection_id, chat_id, silence_hours, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(connection_id, chat_id) DO UPDATE SET silence_hours=excluded.silence_hours, updated_at=excluded.updated_at",
                (connection_id, message.chat.id, hours, int(time.time())),
            )
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, f"🤖 Тишина перед автоответом: <b>{hours} ч.</b>")
            return
        if arg.lower().startswith("on "):
            body = arg[3:].strip()
            if not body:
                await business_send(message, "Укажи текст: <code>.auto on Скоро отвечу</code>")
                return
            DB.execute(
                "INSERT INTO business_auto_replies(connection_id, chat_id, body, enabled, silence_hours, updated_at) VALUES (?, ?, ?, 1, 6, ?) "
                "ON CONFLICT(connection_id, chat_id) DO UPDATE SET body=excluded.body, enabled=1, updated_at=excluded.updated_at",
                (connection_id, message.chat.id, body[:2000], int(time.time())),
            )
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, "🤖 Автоответ <b>включён</b>.")
            return
        # shorthand: .auto текст
        DB.execute(
            "INSERT INTO business_auto_replies(connection_id, chat_id, body, enabled, silence_hours, updated_at) VALUES (?, ?, ?, 1, 6, ?) "
            "ON CONFLICT(connection_id, chat_id) DO UPDATE SET body=excluded.body, enabled=1, updated_at=excluded.updated_at",
            (connection_id, message.chat.id, arg[:2000], int(time.time())),
        )
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, "🤖 Автоответ сохранён и включён.")
        return
    if lowered == ".xox" or lowered.startswith(".xox "):
        # Owner challenges the peer in this business chat
        key = _xox_key(connection_id, message.chat.id)
        existing = XOX_GAMES.get(key)
        if existing and existing.get("status") in {"pending", "playing"}:
            await business_send(message, "⚠️ В этом чате уже есть активный вызов или партия .xox. Дождись окончания.")
            return
        challenger_id = message.from_user.id
        # peer is the chat counterpart; for private business chat chat.id is the peer user id
        peer_id = int(message.chat.id)
        if peer_id == challenger_id:
            await business_send(message, "❌ Не удалось определить собеседника для вызова.")
            return
        challenger_name = (
            ("@" + message.from_user.username)
            if message.from_user.username
            else (message.from_user.full_name or str(challenger_id))
        )
        peer_name = (
            (f"@{message.chat.username}" if getattr(message.chat, "username", None) else None)
            or " ".join(x for x in (getattr(message.chat, "first_name", None), getattr(message.chat, "last_name", None)) if x).strip()
            or str(peer_id)
        )
        XOX_GAMES[key] = {
            "status": "pending",
            "challenger_id": challenger_id,
            "invitee_id": peer_id,
            "connection_id": connection_id,
            "chat_id": message.chat.id,
            "names": {challenger_id: challenger_name, peer_id: peer_name},
            "board": [""] * 9,
            "symbols": {},
            "turn": None,
            "p1": None,
            "p2": None,
            "message_id": None,
        }
        await try_delete_business_message(message)
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            _make_btn("Принять", f"xox:accept:{connection_id}:{message.chat.id}", "success")
        ]])
        sent = await bot.send_message(
            chat_id=message.chat.id,
            text=(
                "⚔️ <b>КРЕСТИКИ-НОЛИКИ</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"Тебе кинули вызов в крестики-нолики — принимай!\n"
                f"Вызов от: <b>{html.escape(challenger_name)}</b>"
            ),
            business_connection_id=connection_id,
            reply_markup=markup,
        )
        XOX_GAMES[key]["message_id"] = sent.message_id
        return
    if lowered == ".rank":

        profile = get_fun_profile(connection_id, message.chat.id, owner_id)
        await try_delete_business_message(message)
        await business_send(message, f"🏅 <b>RANK</b>\nУровень: <b>{profile['level']}</b>\nОпыт: <b>{profile['xp']}</b> XP\nМонеты: <b>{profile['coins']}</b>")
        return
    if lowered == ".achievement":
        profile = get_fun_profile(connection_id, message.chat.id, owner_id)
        achievements = ["Новичок" if int(profile["xp"]) >= 0 else None]
        if int(profile["level"]) >= 2: achievements.append("Первый уровень вверх")
        if int(profile["coins"]) >= 5: achievements.append("Коллекционер монет")
        try: inv_count = len(json.loads(profile["inventory"] or "[]"))
        except (ValueError, TypeError): inv_count = 0
        if inv_count >= 5: achievements.append("Собиратель")
        await try_delete_business_message(message)
        await business_send(message, "🏆 <b>ACHIEVEMENTS</b>\n" + "\n".join("✅ " + html.escape(x) for x in achievements if x))
        return
    if lowered == ".evolve":
        profile = add_fun_xp(connection_id, message.chat.id, owner_id, random.randint(10, 35))
        bonus = random.randint(1, 3)
        DB.execute("UPDATE business_fun_profiles SET coins=coins+?, updated_at=? WHERE connection_id=? AND chat_id=? AND owner_id=?", (bonus, int(time.time()), connection_id, message.chat.id, owner_id))
        DB.commit()
        new_profile = get_fun_profile(connection_id, message.chat.id, owner_id)
        await try_delete_business_message(message)
        await business_send(message, f"🧬 <b>EVOLVE</b>\n+{bonus} монеты\nУровень: <b>{new_profile['level']}</b>\nОпыт: <b>{new_profile['xp']}</b> XP")
        return

    if not is_business_command:
        if morse_enabled:
            await try_delete_business_message(message)
            await business_send(message, encode_morse(text))
        elif digits_enabled:
            await try_delete_business_message(message)
            await business_send(message, encode_digits(text))
        elif mixed_enabled:
            await try_delete_business_message(message)
            await business_send(message, encode_mixed(text))
        elif anime_enabled:
            await try_delete_business_message(message)
            await business_send(message, transform_anime(text))
        return

    if lowered == ".cmd" or lowered.startswith(".cmd "):
        page = 1
        if len(text.split(maxsplit=1)) > 1:
            try:
                page = max(1, min(4, int(text.split(maxsplit=1)[1].strip())))
            except ValueError:
                page = 1
        await try_delete_business_message(message)
        await business_send(message, command_page_text(page), command_page_keyboard(page))
        return

    if lowered == ".tl" or lowered.startswith(".tl "):
        raw = text[3:].strip()
        if not raw:
            await business_send(
                message,
                "🌐 <b>DEESEEK • ПЕРЕВОДЧИК</b>\n\n"
                "Расшифровка: <code>.tl ··· −−− ···</code> или <code>.tl 065066067</code>\n"
                "Перевод на язык: <code>.tl en Привет, как дела?</code>\n"
                "Примеры: <code>.tl en Привет</code>, <code>.tl ru Hello</code>, <code>.tl lv Hello</code>. "
                "Можно указывать и название языка: <code>.tl английский Привет</code>. "
                "Также понимает Морзе и цифровой шифр."
            )
            return

        pieces = raw.split(maxsplit=1)
        try:
            if len(pieces) == 2:
                try:
                    normalize_language_code(pieces[0])
                    has_target_language = True
                except ValueError:
                    has_target_language = False
                if has_target_language:
                    result = await translate_text(pieces[1], pieces[0])
                    await business_send(message, "🌐 <b>ПЕРЕВОД</b>\n" + result)
                    return

            mixed_decoded = decode_mixed(raw)
            if mixed_decoded:
                await business_send(message, "🔓 <b>РАСШИФРОВКА СМЕШАННОГО ШИФРА</b>\n" + html.escape(mixed_decoded))
                return

            normalized = raw.replace("·", ".").replace("−", "-").replace("–", "-")
            if normalized and all(ch in ".-/ \t\n" for ch in normalized) and any(ch in ".-" for ch in normalized):
                decoded = decode_morse(normalized)
                await business_send(message, "🔓 <b>РАСШИФРОВКА МОРЗЕ</b>\n" + html.escape(decoded or "Не удалось распознать код."))
                return
            compact_digits = "".join(ch for ch in raw if ch.isdigit())
            if compact_digits and len(compact_digits) % 3 == 0 and len(compact_digits) >= 3 and len(compact_digits) == len(raw.replace(" ", "")):
                decoded = decode_digits(compact_digits)
                await business_send(message, "🔓 <b>РАСШИФРОВКА ЦИФРОВОГО ШИФРА</b>\n" + html.escape(decoded or "Не удалось распознать код."))
                return

            result = await translate_text(raw, "ru")
            await business_send(message, "🌐 <b>ПЕРЕВОД НА РУССКИЙ</b>\n" + result)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, RuntimeError, TypeError) as exc:
            log.warning(".tl failed: %s", exc)
            await business_send(message, "⚠️ Перевод сейчас не сработал: сервисы перевода недоступны или ограничили запрос. Повтори позже. Формат: <code>.tl en Привет</code> или <code>.tl английский Привет</code>.")
        return

    if lowered == ".encryption" or lowered.startswith(".encryption "):
        await try_delete_business_message(message)
        if not ENCRYPTION_MAP.get("morse") or not ENCRYPTION_MAP.get("digits"):
            await business_send(message, "⚠️ Не найдена таблица deeseek_encryption_map.json. Загрузи её рядом с файлом бота и перезапусти его.")
            return
        await business_send(
            message,
            "🔐 <b>DEESEEK • ШИФРОВАНИЕ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Выбери режим. После этого обычные текстовые сообщения в этом чате будут автоматически переводиться.\n\n"
            "<b>·− Азбука Морзе</b> — точки и тире для русского и английского текста, цифр и знаков.\n"
            "<b>🔢 Цифровой шифр</b> — каждый символ заменяется трёхзначным кодом.\n"
            "<b>🧬 Смешанный шифр</b> — смесь латиницы, кириллицы и цифр; команда <code>.tl</code> расшифровывает её.\n\n"
            "Режим сохраняется отдельно для этого чата.",
            reply_markup=encryption_menu(),
        )
        return

    if lowered == ".anime" or lowered.startswith(".anime "):
        set_business_mode(connection_id, message.chat.id, "anime", True)
        for mode in ("encryption_morse", "encryption_digits", "encryption_mixed"):
            set_business_mode(connection_id, message.chat.id, mode, False)
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, "🌸 <b>АНИМЕ-РЕЖИМ ВКЛЮЧЁН!</b>\nТеперь твои сообщения будут звучать по-анимешному: ня~ ✨💗\nОтключить: <code>.unanime</code>")
        return

    if lowered == ".unanime" or lowered.startswith(".unanime "):
        DB.execute(
            "INSERT INTO business_modes(connection_id, chat_id, mode, enabled, updated_at) VALUES (?, ?, 'anime', 0, ?) "
            "ON CONFLICT(connection_id, chat_id, mode) DO UPDATE SET enabled=0, updated_at=excluded.updated_at",
            (connection_id, message.chat.id, int(time.time())),
        )
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, "🌙 <b>АНИМЕ-РЕЖИМ ВЫКЛЮЧЕН</b>\nОбычный стиль сообщений снова включён.")
        return

    if lowered == ".qr" or lowered.startswith(".qr "):
        payload = text[3:].strip()
        if not payload:
            await business_send(message, "Формат: <code>.qr ссылка или любой текст</code>")
            return
        await try_delete_business_message(message)
        try:
            qr_data = await fetch_qr_bytes(payload)
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=BufferedInputFile(qr_data, filename="deeseek_qr.png"),
                caption="🔳 QR-код готов. Внутри текст/ссылка из команды.",
                business_connection_id=connection_id,
            )
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError) as exc:
            log.warning("QR generation failed: %s", exc)
            await business_send(message, "⚠️ Не получилось создать QR-код. Попробуй позже.")
        return

    if lowered == ".qrref" or lowered.startswith(".qrref "):
        inviter_id = business_owner_id(connection_id) or OWNER_ID
        try:
            me = await bot.get_me()
            if not me.username:
                raise RuntimeError("У бота не задан username")
            ensure_user(inviter_id)
            ref_link = f"https://t.me/{me.username}?start=ref_{inviter_id}"
            qr_data = await fetch_qr_bytes(ref_link)
            await try_delete_business_message(message)
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=BufferedInputFile(qr_data, filename="deeseek_referral_qr.png"),
                caption="🎁 <b>Твоя реферальная QR-ссылка</b>\n" + html.escape(ref_link) + "\n\nЗа нового пользователя, который впервые запустит бота по ссылке, начисляется 10 ₽.",
                business_connection_id=connection_id,
            )
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, TelegramAPIError, ValueError) as exc:
            log.warning("Referral QR failed: %s", exc)
            await business_send(message, "⚠️ Не удалось создать QR для реферальной ссылки.")
        return

    if lowered == ".genpass" or lowered.startswith(".genpass "):
        parts = text.split(maxsplit=1)
        try:
            length = int(parts[1]) if len(parts) > 1 else 16
            if not 4 <= length <= 128:
                raise ValueError
        except ValueError:
            await business_send(message, "Укажи длину от 4 до 128. Пример: <code>.genpass 16</code>")
            return
        alphabet_lower = "abcdefghijkmnopqrstuvwxyz"
        alphabet_upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        digits = "23456789"
        symbols = "!@#$%&*_-+=?"
        password = [secrets.choice(alphabet_lower), secrets.choice(alphabet_upper), secrets.choice(digits), secrets.choice(symbols)]
        alphabet = alphabet_lower + alphabet_upper + digits + symbols
        password.extend(secrets.choice(alphabet) for _ in range(length - 4))
        secrets.SystemRandom().shuffle(password)
        await try_delete_business_message(message)
        await business_send(message, "🔐 <b>СЛУЧАЙНЫЙ ПАРОЛЬ</b>\n\n<code>" + html.escape("".join(password)) + "</code>\n\n<i>Сохрани пароль в надёжном месте; не отправляй его посторонним.</i>")
        return

    if lowered == ".note" or lowered.startswith(".note "):
        parts = text.split(maxsplit=3)
        owner = business_owner_id(connection_id) or message.from_user.id
        if len(parts) < 2:
            await business_send(message, "Форматы: <code>.note add название текст</code>, <code>.note get название</code>, <code>.note del название</code>, <code>.note list</code>")
            return
        action = parts[1].lower()
        if action == "add" and len(parts) >= 4:
            title, body = parts[2].strip()[:80], parts[3].strip()[:3500]
            if not title or not body:
                await business_send(message, "Название и текст заметки не должны быть пустыми.")
                return
            DB.execute("INSERT INTO business_notes(connection_id, owner_id, title, body, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(connection_id, owner_id, title) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at", (connection_id, owner, title.casefold(), body, int(time.time())))
            DB.commit()
            await try_delete_business_message(message)
            await business_send(message, f"📝 Заметка <b>{html.escape(title)}</b> сохранена.")
        elif action == "get" and len(parts) >= 3:
            title = parts[2].strip().casefold()
            row = DB.execute("SELECT title, body FROM business_notes WHERE connection_id=? AND owner_id=? AND title=?", (connection_id, owner, title)).fetchone()
            await business_send(message, (f"📝 <b>{html.escape(row['title'])}</b>\n\n{html.escape(row['body'])}" if row else "Заметка с таким названием не найдена."))
        elif action == "del" and len(parts) >= 3:
            title = parts[2].strip().casefold()
            DB.execute("DELETE FROM business_notes WHERE connection_id=? AND owner_id=? AND title=?", (connection_id, owner, title)); DB.commit()
            await business_send(message, "✅ Заметка удалена (если существовала).")
        elif action == "list":
            rows = DB.execute("SELECT title FROM business_notes WHERE connection_id=? AND owner_id=? ORDER BY title LIMIT 100", (connection_id, owner)).fetchall()
            await business_send(message, "📝 <b>МОИ ЗАМЕТКИ</b>\n" + ("\n".join("• " + html.escape(row["title"]) for row in rows) if rows else "Пока пусто."))
        else:
            await business_send(message, "Форматы: <code>.note add название текст</code>, <code>.note get название</code>, <code>.note del название</code>, <code>.note list</code>")
        return

    if lowered.startswith(".short ") or lowered.startswith(".shorten "):
        prefix = ".shorten" if lowered.startswith(".shorten ") else ".short"
        long_url = text[len(prefix):].strip()
        parsed = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(long_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            await business_send(message, "Формат: <code>.short https://example.com/long/link</code>")
            return
        await try_delete_business_message(message)
        try:
            short_url = await shorten_url(long_url)
            await business_send(message, "🔗 <b>КОРОТКАЯ ССЫЛКА</b>\n" + html.escape(short_url))
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError) as exc:
            log.warning("Shortener failed: %s", exc)
            await business_send(message, "⚠️ Все сервисы сокращения временно недоступны. Попробуй позже; исходная ссылка не потеряна.")
        return

    if lowered == ".randnum" or lowered.startswith(".randnum "):
        parts = text.split()
        try:
            if len(parts) != 3:
                raise ValueError
            low, high = int(parts[1]), int(parts[2])
            if low > high or high - low > 10**12:
                raise ValueError
        except ValueError:
            await business_send(message, "Формат: <code>.randnum 1 100</code> — целое число между границами.")
            return
        await try_delete_business_message(message)
        await business_send(message, f"🎲 Случайное число: <b>{random.randint(low, high)}</b>")
        return

    if lowered == ".calc" or lowered.startswith(".calc "):
        expression = text[5:].strip()
        try:
            if not expression:
                raise ValueError("Напиши выражение после .calc.")
            answer = safe_calculate(expression)
            shown = f"{answer:.10g}" if isinstance(answer, float) else str(answer)
            if len(shown) > 200:
                shown = shown[:200]
        except (ValueError, SyntaxError, ZeroDivisionError, OverflowError) as exc:
            await business_send(message, "⚠️ Не получилось посчитать. Пример: <code>.calc 150 * 45</code>\n" + html.escape(str(exc)))
            return
        await try_delete_business_message(message)
        await business_send(message, f"🧮 <code>{html.escape(expression)}</code> = <b>{html.escape(shown)}</b>")
        return

    if lowered == ".ping" or lowered.startswith(".ping "):
        start = time.perf_counter()
        try:
            sent = await bot.send_message(chat_id=message.chat.id, text="🏓 Проверяю задержку…", business_connection_id=connection_id)
            elapsed_ms = (time.perf_counter() - start) * 1000
            await bot.edit_message_text(chat_id=message.chat.id, message_id=sent.message_id, text=f"🏓 <b>PING</b> · задержка ответа бота: <b>{elapsed_ms:.0f} мс</b>", business_connection_id=connection_id)
            await try_delete_business_message(message)
        except TelegramAPIError as exc:
            log.info("Ping reply failed: %s", exc)
            await business_send(message, "⚠️ Не удалось измерить задержку через Telegram API.")
        return

    if lowered == ".anon" or lowered.startswith(".anon "):
        payload = text[5:].strip()
        if not payload:
            await business_send(message, "Формат: <code>.anon текст</code>")
            return
        await try_delete_business_message(message)
        await business_send(message, html.escape(payload[:4000]))
        return

    if lowered == ".remind" or lowered.startswith(".remind "):
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            await business_send(message, "Формат: <code>.remind 10m зайти в игру</code>. Время: 10m, 2h, 1d и т.п.")
            return
        seconds = parse_duration(parts[1])
        body = parts[2].strip()
        if seconds is None or seconds <= 0 or not body:
            await business_send(message, "Укажи корректное время и текст. Пример: <code>.remind 10m зайти в игру</code>")
            return
        due = int(time.time()) + int(seconds)
        DB.execute("INSERT INTO business_reminders(owner_id, chat_id, connection_id, remind_at, body, done, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)", (business_owner_id(connection_id) or message.from_user.id, message.chat.id, connection_id, due, body[:2000], int(time.time())))
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, f"⏰ Напоминание сохранено на <b>{datetime.fromtimestamp(due).strftime('%d.%m.%Y %H:%M:%S')}</b>. Постараюсь отправить в личку; если она недоступна, напоминание придёт сюда.")
        return

    if lowered == ".whois" or lowered.startswith(".whois "):
        target = text[6:].strip()
        if not target:
            await business_send(message, "Формат: <code>.whois example.com</code> или <code>.whois 8.8.8.8</code>")
            return
        from urllib.parse import urlparse
        host = urlparse(target if "://" in target else "//" + target).hostname
        if not host or len(host) > 253:
            await business_send(message, "Не удалось распознать домен или IP.")
            return
        try:
            try:
                addr = ipaddress.ip_address(host)
                ip = str(addr)
            except ValueError:
                infos = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, host, None, 0, socket.SOCK_STREAM), timeout=5)
                ip = next((info[4][0] for info in infos if info and info[4]), "")
                if not ip:
                    raise RuntimeError("Домен не разрешился в IP")
            ip_obj = ipaddress.ip_address(ip)
            if not ip_obj.is_global:
                raise ValueError("Разрешены только публичные IP-адреса.")
            timeout = aiohttp.ClientTimeout(total=12)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"http://ip-api.com/json/{ip}", params={"fields": "status,message,country,regionName,city,isp,org,as,query"}) as response:
                    response.raise_for_status()
                    details = await response.json(content_type=None)
            if details.get("status") != "success":
                raise RuntimeError(str(details.get("message", "геоданные недоступны")))
            lines = ["🌐 <b>ПУБЛИЧНАЯ ИНФОРМАЦИЯ</b>", f"Хост: <code>{html.escape(host)}</code>", f"IP: <code>{html.escape(ip)}</code>"]
            for key, label in (("country", "Страна"), ("regionName", "Регион"), ("city", "Город"), ("isp", "Провайдер"), ("org", "Организация"), ("as", "AS")):
                if details.get(key): lines.append(f"{label}: {html.escape(str(details[key]))}")
            await try_delete_business_message(message)
            await business_send(message, "\n".join(lines))
        except (OSError, ValueError, RuntimeError, asyncio.TimeoutError, aiohttp.ClientError, KeyError) as exc:
            log.warning("WHOIS lookup failed: %s", exc)
            await business_send(message, "⚠️ Не удалось получить публичную информацию о домене/IP. Проверь адрес и попробуй позже.")
        return

    if lowered == ".gennick" or lowered.startswith(".gennick "):
        left = ["Neon", "Void", "Cyber", "Ghost", "Pixel", "Night", "Frost", "Nova", "Zero", "Shadow", "Lunar", "Rogue"]
        right = ["Wolf", "Byte", "Kira", "Pulse", "Neko", "Storm", "Vex", "Drift", "Echo", "Fox", "Raven", "Glitch"]
        suffix = random.choice([str(random.randint(10, 999)), "", "_x", ".gg", "_lv", "01"])
        nick = random.choice(left) + random.choice(right) + suffix
        stylized = "".join({"A":"𝘈", "E":"𝘌", "I":"𝘐", "O":"𝘖", "U":"𝘜", "a":"𝘢", "e":"𝘦", "i":"𝘪", "o":"𝘰", "u":"𝘶"}.get(ch, ch) for ch in nick)
        await try_delete_business_message(message)
        await business_send(message, f"🎮 <b>ТВОЙ НИК</b>\n<code>{html.escape(nick)}</code>\n<code>{html.escape(stylized)}</code>")
        return

    if lowered == ".fast" or lowered.startswith(".fast "):
        parts = text.split(maxsplit=2)
        owner = business_owner_id(connection_id) or message.from_user.id
        defaults = {
            "rules": "Пожалуйста, соблюдай правила чата и общайся уважительно.",
            "support": "Открой главное меню DeeSeek и выбери «Техподдержка», чтобы создать тикет.",
            "subscribe": f"Информация о подписке: https://t.me/{CHANNEL_USERNAME}",
        }
        if len(parts) == 1:
            await business_send(message, "Форматы: <code>.fast rules</code>, <code>.fast add ключ текст</code>, <code>.fast del ключ</code>, <code>.fast list</code>")
        elif parts[1].lower() == "add" and len(parts) >= 3:
            sub = parts[2].split(maxsplit=1)
            if len(sub) != 2:
                await business_send(message, "Формат: <code>.fast add rules Текст быстрого ответа</code>")
                return
            key, body = sub[0].lower()[:60], sub[1][:3500]
            DB.execute("INSERT INTO business_fast_replies(connection_id, owner_id, reply_key, body, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(connection_id, owner_id, reply_key) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at", (connection_id, owner, key, body, int(time.time()))); DB.commit()
            await business_send(message, f"✅ Быстрый ответ <code>{html.escape(key)}</code> сохранён.")
        elif parts[1].lower() == "del" and len(parts) >= 3:
            DB.execute("DELETE FROM business_fast_replies WHERE connection_id=? AND owner_id=? AND reply_key=?", (connection_id, owner, parts[2].lower())); DB.commit()
            await business_send(message, "✅ Быстрый ответ удалён (если был сохранён).")
        elif parts[1].lower() == "list":
            rows = DB.execute("SELECT reply_key FROM business_fast_replies WHERE connection_id=? AND owner_id=? ORDER BY reply_key LIMIT 100", (connection_id, owner)).fetchall()
            keys = sorted(set(defaults) | {row["reply_key"] for row in rows})
            await business_send(message, "⚡ <b>БЫСТРЫЕ ОТВЕТЫ</b>\n" + "\n".join("• <code>" + html.escape(key) + "</code>" for key in keys))
        else:
            key = parts[1].lower()
            row = DB.execute("SELECT body FROM business_fast_replies WHERE connection_id=? AND owner_id=? AND reply_key=?", (connection_id, owner, key)).fetchone()
            body = row["body"] if row else defaults.get(key)
            if body is None:
                await business_send(message, "Ключ не найден. Напиши <code>.fast list</code>.")
            else:
                await try_delete_business_message(message)
                await business_send(message, html.escape(body))
        return

    if lowered == ".stats" or lowered.startswith(".stats "):
        stat_date = datetime.now().strftime("%Y-%m-%d")
        row = DB.execute("SELECT messages, commands, deleted FROM business_daily_stats WHERE connection_id=? AND stat_date=?", (connection_id, stat_date)).fetchone()
        data = row or {"messages": 0, "commands": 0, "deleted": 0}
        await try_delete_business_message(message)
        await business_send(message, "📊 <b>СТАТИСТИКА СЕГОДНЯ</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Сообщений замечено: <b>{int(data['messages'])}</b>\n"
            f"Команд выполнено: <b>{int(data['commands'])}</b>\n"
            f"Автоматически удалено: <b>{int(data['deleted'])}</b>\n"
            f"Дата: <code>{stat_date}</code>")
        return

    if lowered == ".ai" or lowered.startswith(".ai "):
        prompt = text[3:].strip()
        if not prompt:
            await business_send(message, "Формат: <code>.ai объясни, как работает DNS</code>")
            return
        await try_delete_business_message(message)
        try:
            response = await gemini_answer(prompt)
            await business_send(message, "🤖 <b>GEMINI</b>\n\n" + html.escape(response))
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            log.warning("Gemini request failed: %s", exc)
            message_text = str(exc)
            if "GEMINI_API_KEY" in message_text:
                friendly = "⚠️ Не задан ключ Gemini. Добавь переменную <code>GEMINI_API_KEY</code> в Variables на Wispbyte и перезапусти бота."
            elif "429" in message_text or "quota" in message_text.lower():
                friendly = "⚠️ У Gemini закончился лимит запросов. Проверь квоту API или повтори позже."
            elif "503" in message_text or "502" in message_text or "504" in message_text or "500" in message_text:
                friendly = "⚠️ Gemini временно перегружен. Я уже попробовал повторный запрос и резервную модель — попробуй ещё раз через минуту."
            elif "400" in message_text or "403" in message_text or "401" in message_text or "404" in message_text:
                friendly = "⚠️ Gemini отклонил запрос. Проверь, что ключ правильный, API доступен, а <code>GEMINI_MODEL</code> не задан на несуществующую модель. По умолчанию используется <code>gemini-3.8-flash</code>."
            else:
                friendly = "⚠️ Gemini сейчас не ответил. Проверь ключ и подключение хостинга, затем повтори запрос."
            await business_send(message, friendly)
        return

    if lowered == ".rates" or lowered.startswith(".rates "):
        await try_delete_business_message(message)
        try:
            rates_text = await fetch_rates_text()
            await business_send(message, rates_text)
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as exc:
            log.warning("Не удалось получить курсы: %s", exc)
            await business_send(message, "⚠️ Не удалось загрузить курсы сейчас. Попробуй команду <code>.rates</code> чуть позже.")
        return

    if lowered == ".id" or lowered.startswith(".id "):
        await try_delete_business_message(message)
        peer_name = message.chat.full_name if hasattr(message.chat, "full_name") else (message.chat.first_name or "Собеседник")
        await business_send(message, "🆔 <b>ИНФОРМАЦИЯ ID</b>\n"
            f"Чат / собеседник: <code>{message.chat.id}</code>\n"
            f"Автор команды: <code>{message.from_user.id}</code>\n"
            f"Имя: {html.escape(str(peer_name))}")
        return

    if lowered == ".userinfo" or lowered.startswith(".userinfo "):
        row = DB.execute("SELECT first_seen, message_count FROM business_chat_stats WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id)).fetchone()
        first_seen = int(row["first_seen"]) if row else int(time.time())
        count = int(row["message_count"]) if row else 0
        elapsed = max(0, int(time.time()) - first_seen)
        days, rem = divmod(elapsed, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        await try_delete_business_message(message)
        await business_send(message, "👤 <b>USER INFO</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"ID чата: <code>{message.chat.id}</code>\n"
            f"Первое сообщение, замеченное ботом: <code>{datetime.fromtimestamp(first_seen).strftime('%d.%m.%Y %H:%M:%S')}</code>\n"
            f"Чат наблюдается ботом: <b>{days} дн. {hours} ч. {minutes} мин.</b>\n"
            f"Сообщений, замеченных ботом: <b>{count}</b>\n\n"
            "<i>Дату регистрации Telegram-аккаунта и историю до установки бота Telegram не предоставляет.</i>")
        return

    if lowered == ".warn" or lowered.startswith(".warn "):
        parts = text.split(maxsplit=1)
        try:
            threshold = int(parts[1]) if len(parts) > 1 else 100
            if not 1 <= threshold <= 1_000_000:
                raise ValueError
        except ValueError:
            await business_send(message, "Формат: <code>.warn 100</code> — мут навсегда после 100 входящих сообщений (от 1 до 1000000).")
            return
        DB.execute("INSERT INTO business_warn_rules(connection_id, chat_id, threshold, seen_count, enabled, created_at) VALUES (?, ?, ?, 0, 1, ?) "
                   "ON CONFLICT(connection_id, chat_id) DO UPDATE SET threshold=excluded.threshold, seen_count=0, enabled=1, created_at=excluded.created_at",
                   (connection_id, message.chat.id, threshold, int(time.time())))
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, f"⚠️ <b>ЛИМИТ ВКЛЮЧЁН</b>\nПосле <b>{threshold}</b> новых входящих сообщений собеседник будет замучен навсегда.\nОтключить: <code>.unwarn</code>")
        return

    if lowered == ".unwarn" or lowered.startswith(".unwarn "):
        DB.execute("DELETE FROM business_warn_rules WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
        DB.execute("DELETE FROM business_mutes WHERE connection_id=? AND chat_id=? AND reason LIKE 'Лимит сообщений %'", (connection_id, message.chat.id))
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, "✅ <b>WARN ВЫКЛЮЧЕН</b>\nЛимит сообщений удалён; авто-мут, созданный им, снят.")
        return

    if lowered == ".blink" or lowered.startswith(".blink "):
        set_business_mode(connection_id, message.chat.id, "blink", True)
        await try_delete_business_message(message)
        await business_send(message, "🔗 <b>BLINK ВКЛЮЧЁН</b>\nВходящие сообщения со ссылками будут удаляться.")
        return

    if lowered == ".unblink" or lowered.startswith(".unblink "):
        set_business_mode(connection_id, message.chat.id, "blink", False)
        await try_delete_business_message(message)
        await business_send(message, "🔗 <b>BLINK ВЫКЛЮЧЕН</b>")
        return

    if lowered == ".safemod" or lowered.startswith(".safemod "):
        set_business_mode(connection_id, message.chat.id, "safemod", True)
        await try_delete_business_message(message)
        await business_send(message, "🛡️ <b>SAFEMOD ВКЛЮЧЁН</b>\nКопии автоматически удалённых сообщений будут приходить тебе в личные сообщения с причиной, ID отправителя и временем.")
        return

    if lowered == ".unsafemod" or lowered.startswith(".unsafemod "):
        set_business_mode(connection_id, message.chat.id, "safemod", False)
        await try_delete_business_message(message)
        await business_send(message, "🛡️ <b>SAFEMOD ВЫКЛЮЧЕН</b>")
        return

    if lowered == ".trigger" or lowered.startswith(".trigger "):
        count = DB.execute("SELECT COUNT(*) FROM business_triggers WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id)).fetchone()[0]
        enabled = business_mode_enabled(connection_id, message.chat.id, "triggers")
        trigger_markup = kb([
            [("➕ Добавить слова", "trig:add", "success")],
            [("📋 Показать слова", "trig:list", "primary")],
            [("🗑 Удалить все слова", "trig:clear", "danger")],
            [(("🟢 Триггеры включены" if enabled else "⚪ Триггеры выключены"), "trig:toggle", "primary")],
        ])
        await try_delete_business_message(message)
        await business_send(message, f"🎯 <b>TRIGGER MANAGER</b>\n\nСлов и фраз: <b>{count}</b>\nСтатус: <b>{'ВКЛ' if enabled else 'ВЫКЛ'}</b>\n\nДобавление: нажми кнопку и отправь слова/фразы через запятую или с новой строки. Количество не ограничено общей квотой меню; за одно добавление — до 1000 записей.", reply_markup=trigger_markup)
        return

    if lowered == ".clear" or lowered.startswith(".clear "):
        rows = DB.execute(
            "SELECT message_id FROM business_chat_messages WHERE connection_id=? AND chat_id=? ORDER BY message_ts DESC",
            (connection_id, message.chat.id),
        ).fetchall()
        ids = list(dict.fromkeys(int(row["message_id"]) for row in rows))
        deleted_ids: set[int] = set()
        failed_ids: set[int] = set()
        for start_idx in range(0, len(ids), 100):
            batch = ids[start_idx:start_idx + 100]
            for message_id in batch:
                DB.execute(
                    "INSERT OR REPLACE INTO business_expected_deletions(connection_id, chat_id, message_id, created_at) VALUES (?, ?, ?, ?)",
                    (connection_id, message.chat.id, message_id, int(time.time())),
                )
            DB.commit()
            try:
                await bot.delete_business_messages(business_connection_id=connection_id, message_ids=batch)
                deleted_ids.update(batch)
            except TelegramAPIError as exc:
                log.info(".clear batch failed (%s IDs): %s; retrying individually", len(batch), exc)
                for message_id in batch:
                    try:
                        await bot.delete_business_messages(business_connection_id=connection_id, message_ids=[message_id])
                        deleted_ids.add(message_id)
                    except TelegramAPIError as item_exc:
                        failed_ids.add(message_id)
                        log.debug(".clear cannot delete message %s: %s", message_id, item_exc)
                        DB.execute(
                            "DELETE FROM business_expected_deletions WHERE connection_id=? AND chat_id=? AND message_id=?",
                            (connection_id, message.chat.id, message_id),
                        )
                DB.commit()
        if deleted_ids:
            placeholders = ",".join("?" for _ in deleted_ids)
            DB.execute(
                f"DELETE FROM business_chat_messages WHERE connection_id=? AND chat_id=? AND message_id IN ({placeholders})",
                (connection_id, message.chat.id, *sorted(deleted_ids)),
            )
        DB.commit()
        await business_send(
            message,
            "<b>CLEAR</b>\n"
            f"Удалено: <b>{len(deleted_ids)}</b>\n"
            f"Не удалось удалить: <b>{len(failed_ids)}</b>\n"
            "<i>Можно удалить только сообщения, которые Telegram разрешает удалять и которые DeeSeek получил после подключения Business. Если не удалось удалить, запусти .clear ещё раз позже.</i>"
        )
        return

    if lowered == ".mute" or lowered.startswith(".mute "):
        if message.chat.id == message.from_user.id:
            await business_send(message, "❌ Не удалось определить собеседника этого чата.")
            return
        ok_mute, mute_msg = check_and_inc_mute(owner_id)
        if not ok_mute:
            await try_delete_business_message(message)
            await business_send(message, mute_msg)
            return
        raw_args = text[5:].strip() if len(text) > 5 else ""
        seconds, reason = parse_mute_args(raw_args)
        until_ts = None if seconds == 0 else int(time.time()) + int(seconds or 0)
        DB.execute(
            """INSERT INTO business_mutes(connection_id, chat_id, until_ts, reason, moderator_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(connection_id, chat_id) DO UPDATE SET
                 until_ts=excluded.until_ts, reason=excluded.reason,
                 moderator_id=excluded.moderator_id, created_at=excluded.created_at""",
            (connection_id, message.chat.id, until_ts, reason, message.from_user.id, int(time.time())),
        )
        DB.commit()
        await try_delete_business_message(message)
        until_text = "навсегда" if until_ts is None else datetime.fromtimestamp(until_ts).strftime("%d.%m.%Y %H:%M:%S")
        try:
            me = await bot.get_me()
            initiator_label = f"@{me.username}" if me.username else me.first_name
        except TelegramAPIError:
            initiator_label = "DeeSeek_robot"
        chat_label = (f"{message.chat.first_name or ''} {message.chat.last_name or ''}".strip() or (f"@{message.chat.username}" if message.chat.username else str(message.chat.id)))
        safe_reason = html.escape(reason) if reason else "не указана"
        await business_send(
            message,
            "🔇 <b>Мут включён</b>\n"
            f"┌ Инициатор: {html.escape(initiator_label)}\n"
            f"└ Собеседник: {html.escape(chat_label[:100])}\n\n"
            f"Срок: <b>{until_text}</b>\nПричина: {safe_reason}",
        )
        return

    if lowered == ".unmute" or lowered.startswith(".unmute "):
        DB.execute(
            "DELETE FROM business_mutes WHERE connection_id=? AND chat_id=?",
            (connection_id, message.chat.id),
        )
        DB.commit()
        await try_delete_business_message(message)
        await business_send(message, "🔊 <b>МУТ СНЯТ</b>\nСообщения собеседника больше не будут удаляться ботом.")
        return

    if lowered == ".time" or lowered.startswith(".time "):
        zones = [
            ("🇷🇺 Москва", "Europe/Moscow"),
            ("🇬🇧 Лондон", "Europe/London"),
            ("🇫🇷 Париж", "Europe/Paris"),
            ("🇺🇸 Нью-Йорк", "America/New_York"),
            ("🇺🇸 Лос-Анджелес", "America/Los_Angeles"),
            ("🇦🇪 Дубай", "Asia/Dubai"),
            ("🇮🇳 Мумбаи", "Asia/Kolkata"),
            ("🇨🇳 Пекин", "Asia/Shanghai"),
            ("🇯🇵 Токио", "Asia/Tokyo"),
            ("🇦🇺 Сидней", "Australia/Sydney"),
        ]
        now_utc = datetime.now(ZoneInfo("UTC"))
        lines = ["🕒 <b>ВРЕМЯ В ПОПУЛЯРНЫХ ГОРОДАХ</b>", "━━━━━━━━━━━━━━━━━━"]
        for label, zone in zones:
            local = now_utc.astimezone(ZoneInfo(zone))
            lines.append(f"{label}: <b>{local.strftime('%H:%M')}</b> · {local.strftime('%d.%m.%Y')}")
        await try_delete_business_message(message)
        await business_send(message, "\n".join(lines))
        return

    if lowered == ".random" or lowered.startswith(".random "):
        question = text[len(".random"):].strip()
        if not question:
            await business_send(message, "🎲 Напиши вопрос после команды. Пример: <code>.random Получится ли у меня?</code>")
            return
        sensitive_patterns = ("умру", "поконч", "убью себя", "самоуб", "причиню себе вред", "не хочу жить")
        if any(pattern in question.lower() for pattern in sensitive_patterns):
            await business_send(message, "Я не могу предсказывать такое. Если это не шутка и тебе сейчас небезопасно, пожалуйста, обратись к близкому человеку или в местную экстренную службу. Ты не обязан справляться в одиночку.")
            return
        placeholder = await bot.send_message(
            chat_id=message.chat.id,
            text="🤔 Так, дай подумаю...",
            business_connection_id=connection_id,
        )
        await asyncio.sleep(1.5)
        answer = random.choice(["Я думаю: да.", "Скорее да.", "Думаю, нет.", "Скорее нет.", "Похоже, да.", "Не уверен, попробуй позже."])
        try:
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=placeholder.message_id,
                text=f"🎲 <b>{html.escape(answer)}</b>",
                business_connection_id=connection_id,
            )
        except TelegramAPIError:
            await business_send(message, f"🎲 <b>{html.escape(answer)}</b>")
        return

    if lowered == ".spam" or lowered.startswith(".spam "):
        spam_limit = get_spam_limit(account)
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            await business_send(message, f"Формат: <code>.spam 5 текст сообщения</code> (максимум {spam_limit}).")
            return
        try:
            count = int(parts[1])
            if not 1 <= count <= spam_limit:
                raise ValueError
        except ValueError:
            await business_send(message, f"Укажи количество от 1 до {spam_limit}.")
            return
        payload = parts[2].strip()
        if not payload:
            await business_send(message, "Текст сообщения не может быть пустым.")
            return
        await try_delete_business_message(message)
        sent = 0
        for _ in range(count):
            retries = 0
            while True:
                try:
                    await bot.send_message(
                        chat_id=message.chat.id,
                        text=html.escape(payload),
                        business_connection_id=connection_id,
                    )
                    sent += 1
                    break
                except TelegramRetryAfter as exc:
                    retries += 1
                    if retries > 5:
                        await business_send(message, f"⚠️ Telegram продолжает ограничивать отправку. Отправлено {sent} из {count} сообщений.")
                        return
                    await asyncio.sleep(float(exc.retry_after) + 0.2)
                except TelegramAPIError as exc:
                    log.warning("Отправка остановлена после %s/%s сообщений: %s", sent, count, exc)
                    await business_send(message, f"⚠️ Telegram отклонил отправку. Ушло {sent} из {count} сообщений.")
                    return
        log.info(".spam finished: owner=%s chat=%s sent=%s", message.from_user.id, message.chat.id, sent)
        return

    # .temp — печать текста по словам медленно в одну строку
    if lowered == ".temp" or lowered.startswith(".temp "):
        body = text[5:].strip() if len(text) > 5 else ""
        if not body:
            await business_send(message, "Формат: <code>.temp ваш текст</code>\nБот напечатает слова по одному с паузой.")
            return
        await try_delete_business_message(message)
        words = body.split()
        if not words:
            return
        # Отправляем первое слово, затем редактируем, добавляя следующие
        current = words[0]
        try:
            msg = await bot.send_message(
                chat_id=message.chat.id,
                text=html.escape(current),
                business_connection_id=connection_id,
            )
        except TelegramAPIError as exc:
            log.warning(".temp send failed: %s", exc)
            return
        for w in words[1:]:
            await asyncio.sleep(0.55)
            current = current + " " + w
            try:
                await bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=msg.message_id,
                    text=html.escape(current),
                    business_connection_id=connection_id,
                )
            except TelegramAPIError:
                break
        return


@dp.callback_query(F.data.startswith("trig:"))
async def trigger_menu_action(call: CallbackQuery):
    message = call.message
    connection_id = getattr(message, "business_connection_id", None) if message else None
    if not connection_id or not message:
        await call.answer("Это меню доступно только в подключённом чате.", show_alert=True)
        return
    owner_id = business_owner_id(connection_id) or OWNER_ID
    if not owner_id or call.from_user.id != owner_id:
        await call.answer("Только владелец может менять триггеры.", show_alert=True)
        return
    action = (call.data or "").split(":", 1)[1]
    if action == "add":
        TRIGGER_PENDING.add((connection_id, message.chat.id, call.from_user.id))
        await call.answer("Жду список слов", show_alert=False)
        try:
            await bot.send_message(message.chat.id, "✍️ Отправь слова или фразы через запятую либо каждую с новой строки.", business_connection_id=connection_id)
        except TelegramAPIError as exc:
            log.warning("Could not prompt for triggers: %s", exc)
        return
    if action == "list":
        rows = DB.execute("SELECT trigger_text FROM business_triggers WHERE connection_id=? AND chat_id=? ORDER BY trigger_text COLLATE NOCASE LIMIT 200", (connection_id, message.chat.id)).fetchall()
        if not rows:
            result = "Список пока пуст."
        else:
            result = "\n".join(f"• {html.escape(row['trigger_text'])}" for row in rows)
            if len(rows) == 200:
                result += "\n… показаны первые 200"
        await call.answer("Список отправлен", show_alert=False)
        try:
            await bot.send_message(message.chat.id, "📋 <b>ТРИГГЕРЫ</b>\n" + result, business_connection_id=connection_id)
        except TelegramAPIError:
            pass
        return
    if action == "clear":
        DB.execute("DELETE FROM business_triggers WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
        DB.commit()
        await call.answer("Все триггеры удалены", show_alert=True)
        return
    if action == "toggle":
        new_value = not business_mode_enabled(connection_id, message.chat.id, "triggers")
        set_business_mode(connection_id, message.chat.id, "triggers", new_value)
        await call.answer("Триггеры включены" if new_value else "Триггеры выключены", show_alert=True)
        try:
            await bot.send_message(message.chat.id, "🎯 Триггеры " + ("включены." if new_value else "выключены."), business_connection_id=connection_id)
        except TelegramAPIError:
            pass


@dp.callback_query(F.data.startswith("encsel:"))
async def encryption_mode_selected(call: CallbackQuery):
    message = call.message
    connection_id = getattr(message, "business_connection_id", None) if message else None
    if not connection_id or not message:
        await call.answer("Это меню доступно только в чате с подключённым ботом.", show_alert=True)
        return

    saved_owner = business_owner_id(connection_id)
    permitted_owner = saved_owner if saved_owner is not None else OWNER_ID
    if not permitted_owner or call.from_user.id != permitted_owner:
        await call.answer("Менять режим может только владелец аккаунта.", show_alert=True)
        return

    account = get_user(permitted_owner)
    ok, deny = can_use_command(account, ".encryption")
    if not ok:
        await call.answer("Нужен тариф Classic или выше.", show_alert=True)
        return

    choice = (call.data or "").split(":", 1)[1]
    now = int(time.time())
    mode_choices = {
        "encryption_morse": "morse",
        "encryption_digits": "digits",
        "encryption_mixed": "mixed",
    }
    for mode, mode_choice in mode_choices.items():
        enabled = int(choice == mode_choice)
        DB.execute(
            "INSERT INTO business_modes(connection_id, chat_id, mode, enabled, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(connection_id, chat_id, mode) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at",
            (connection_id, message.chat.id, mode, enabled, now),
        )

    if choice in ("morse", "digits", "mixed"):
        DB.execute(
            "INSERT INTO business_modes(connection_id, chat_id, mode, enabled, updated_at) VALUES (?, ?, 'anime', 0, ?) "
            "ON CONFLICT(connection_id, chat_id, mode) DO UPDATE SET enabled=0, updated_at=excluded.updated_at",
            (connection_id, message.chat.id, now),
        )
    DB.commit()

    if choice == "morse":
        notice = "✅ Включена <b>азбука Морзе</b>. Теперь обычный текст будет переводиться в точки и тире."
    elif choice == "digits":
        notice = "✅ Включён <b>цифровой шифр</b>. Каждый символ будет кодироваться тремя цифрами."
    elif choice == "mixed":
        notice = "✅ Включён <b>смешанный шифр</b>. Текст кодируется смесью латиницы, кириллицы и цифр; .tl расшифровывает его обратно."
    elif choice == "off":
        notice = "⏹ <b>Шифрование выключено.</b> Обычные сообщения больше не преобразуются этим режимом."
    else:
        await call.answer("Неизвестный режим.", show_alert=True)
        return

    await call.answer("Режим сохранён.")
    try:
        await bot.send_message(
            chat_id=message.chat.id,
            text=notice,
            business_connection_id=connection_id,
        )
    except TelegramAPIError as exc:
        log.warning("Не удалось отправить подтверждение режима шифрования: %s", exc)


async def trial_expiration_worker():
    while True:
        now = int(time.time())
        rows = DB.execute(
            "SELECT user_id FROM users WHERE trial_claimed=1 AND trial_until>0 AND trial_until<=? AND trial_notified=0",
            (now,),
        ).fetchall()
        for row in rows:
            user_id = int(row["user_id"])
            try:
                await bot.send_message(
                    user_id,
                    "⏳ <b>Ваш тестовый период закончился.</b>\n\n"
                    "Чтобы оформить подписку, напишите владельцу DeeSeek:",
                    reply_markup=kb([[("➢ Оформить подписку", "trial:contact_owner", "success")]]),
                )
                DB.execute("UPDATE users SET trial_notified=1 WHERE user_id=?", (user_id,))
                DB.commit()
            except TelegramAPIError as exc:
                log.info("Could not notify trial expiry for %s: %s", user_id, exc)
                DB.execute("UPDATE users SET trial_notified=1 WHERE user_id=?", (user_id,))
                DB.commit()
        await asyncio.sleep(30)


@dp.callback_query(F.data == "trial:contact_owner")
async def trial_contact_owner(call: CallbackQuery):
    await call.answer()
    await bot.send_message(
        call.from_user.id,
        f"Для оформления подписки напиши владельцу: https://t.me/{OWNER_USERNAME}",
        disable_web_page_preview=True,
    )


async def main():
    if not BOT_TOKEN or BOT_TOKEN == "ВСТАВЬ_ТОКЕН_ОТ_BOTFATHER":
        raise RuntimeError("Заполни BOT_TOKEN в коде или добавь переменную окружения BOT_TOKEN.")
    if OWNER_ID == 0:
        log.warning("OWNER_ID не задан: /sab, /givecash, /create_promo, /new и /stat в личке не будут работать. Узнай ID через /myid и задай OWNER_ID.")
    log.info("%s started", BRAND)
    expiry_task = asyncio.create_task(trial_expiration_worker())
    reminders_task = asyncio.create_task(reminders_worker())
    stats_task = asyncio.create_task(real_user_stats_worker())
    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        expiry_task.cancel()
        reminders_task.cancel()
        stats_task.cancel()
        for task in (expiry_task, reminders_task, stats_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        await bot.session.close()
        DB.close()


if __name__ == "__main__":
    asyncio.run(main())
