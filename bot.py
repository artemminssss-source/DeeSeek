import asyncio
import html
import logging
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from aiogram import Bot, Dispatcher, BaseMiddleware, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BusinessConnection,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    FSInputFile,
)

# ============================================================
# DeeSeek — минимальная версия: mute / unmute / spam / меню,
# пользовательская статистика, подписка, рефералы, видео тутор.
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "9089312189:AAHZN55e-ENuWntdMnX_NX6plEF-iHy2gKw").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8640373249"))
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "sosixuyeblan67").strip().lstrip("@")
DB_PATH = os.getenv("DB_PATH", "deeseek.sqlite3")
VIDEO_TUTOR_FILE = os.getenv("VIDEO_TUTOR_FILE", "video_tutorial.mp4").strip()
BRAND = "DeeSeek"

# Цены в рублях. Покупка проходит с внутреннего баланса пользователя.
TIER_PRICES = {
    "classic_week": 25,
    "classic_month": 60,
    "classic_year": 150,
    "classic_forever": 250,
    "ghost_week": 50,
    "ghost_month": 200,
    "ghost_year": 400,
    "ghost_forever": 500,
}
TIER_NAMES = {"free": "Free", "classic": "Classic", "ghost": "Ghost"}
DURATION_NAMES = {"week": "Неделя", "month": "Месяц", "year": "Год", "forever": "Навсегда"}
DURATION_SECONDS = {"week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}
REFERRAL_REWARD = 10
SPAM_LIMITS = {"free": 5, "classic": 10, "ghost": 10}
MUTE_DAILY_LIMITS = {"free": 5, "classic": 50, "ghost": 9999}
SPAM_DELAY = 1.0

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("deeseek")

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Добавь BOT_TOKEN в Variables на хостинге.")

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher(storage=MemoryStorage())

# ------------------------- Database -------------------------
DB = sqlite3.connect(DB_PATH, check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA foreign_keys=ON")
DB.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL DEFAULT '',
    balance INTEGER NOT NULL DEFAULT 0,
    sub_until INTEGER NOT NULL DEFAULT 0,
    sub_forever INTEGER NOT NULL DEFAULT 0,
    sub_tier TEXT NOT NULL DEFAULT 'free',
    mute_uses_day TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS referrals (
    invited_user_id INTEGER PRIMARY KEY,
    inviter_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id);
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
CREATE TABLE IF NOT EXISTS user_activity (
    user_id INTEGER PRIMARY KEY,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    verified_at INTEGER NOT NULL DEFAULT 0,
    username TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'private_update'
);
""")
# Upgrade an existing DeeSeek database without deleting its users or balances.
_user_cols = {row[1] for row in DB.execute("PRAGMA table_info(users)")}
for _name, _definition in (
    ("sub_tier", "TEXT NOT NULL DEFAULT 'free'"),
    ("mute_uses_day", "TEXT NOT NULL DEFAULT ''"),
):
    if _name not in _user_cols:
        DB.execute(f"ALTER TABLE users ADD COLUMN {_name} {_definition}")
DB.commit()


def money(amount: int) -> str:
    return f"{int(amount):,}".replace(",", " ") + " ₽"


def ensure_user(user_id: int, username: Optional[str] = None) -> sqlite3.Row:
    DB.execute(
        "INSERT INTO users(user_id, username) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET username=CASE WHEN excluded.username!='' THEN excluded.username ELSE users.username END",
        (user_id, username or ""),
    )
    DB.commit()
    return DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def get_user(user_id: int) -> sqlite3.Row:
    row = DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row if row else ensure_user(user_id)


def touch_user(user_id: int, username: Optional[str] = None) -> None:
    now = int(time.time())
    DB.execute(
        "INSERT INTO user_activity(user_id, first_seen, last_seen, verified_at, username, source) VALUES (?, ?, ?, ?, ?, 'private_update') "
        "ON CONFLICT(user_id) DO UPDATE SET last_seen=excluded.last_seen, verified_at=excluded.verified_at, "
        "username=CASE WHEN excluded.username!='' THEN excluded.username ELSE user_activity.username END",
        (user_id, now, now, now, username or ""),
    )
    DB.commit()


def user_tier(user: sqlite3.Row) -> str:
    if int(user["sub_forever"] or 0):
        return user["sub_tier"] if user["sub_tier"] in ("classic", "ghost") else "classic"
    if int(user["sub_until"] or 0) > int(time.time()):
        return user["sub_tier"] if user["sub_tier"] in ("classic", "ghost") else "classic"
    return "free"


def subscription_status(user: sqlite3.Row) -> str:
    tier = user_tier(user)
    if tier == "free":
        return "🆓 Free · базовые лимиты"
    if int(user["sub_forever"] or 0):
        return f"💎 {TIER_NAMES[tier]} · навсегда"
    return f"💎 {TIER_NAMES[tier]} · до {datetime.fromtimestamp(int(user['sub_until'])).strftime('%d.%m.%Y %H:%M')}"


def add_subscription(user_id: int, tier: str, duration: str) -> None:
    user = get_user(user_id)
    if duration == "forever":
        DB.execute("UPDATE users SET sub_forever=1, sub_until=0, sub_tier=? WHERE user_id=?", (tier, user_id))
    else:
        start = max(int(time.time()), int(user["sub_until"] or 0))
        DB.execute("UPDATE users SET sub_forever=0, sub_until=?, sub_tier=? WHERE user_id=?",
                   (start + DURATION_SECONDS[duration], tier, user_id))
    DB.commit()


def register_referral(inviter_id: int, invited_id: int) -> bool:
    if inviter_id <= 0 or invited_id <= 0 or inviter_id == invited_id:
        return False
    if not DB.execute("SELECT 1 FROM users WHERE user_id=?", (inviter_id,)).fetchone():
        return False
    cur = DB.execute(
        "INSERT OR IGNORE INTO referrals(invited_user_id, inviter_id, created_at) VALUES (?, ?, ?)",
        (invited_id, inviter_id, int(time.time())),
    )
    if cur.rowcount != 1:
        DB.commit()
        return False
    DB.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (REFERRAL_REWARD, inviter_id))
    DB.commit()
    return True

# --------------------------- Buttons ------------------------
_BTN_FIELDS = getattr(InlineKeyboardButton, "model_fields", None) or getattr(InlineKeyboardButton, "__fields__", {})
_HAS_STYLE = "style" in _BTN_FIELDS


def button(text: str, data: str, style: str = "primary") -> InlineKeyboardButton:
    kwargs = {"text": text, "callback_data": data}
    if _HAS_STYLE:
        kwargs["style"] = style
    return InlineKeyboardButton(**kwargs)


def keyboard(rows: list[list[tuple[str, str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [button(label, data, style) for label, data, style in row] for row in rows
    ])


def main_menu() -> InlineKeyboardMarkup:
    return keyboard([
        [("📊 Моя статистика", "profile", "primary"), ("💎 Подписка", "subscription", "success")],
        [("👥 Рефералы", "referrals", "primary")],
        [("🎬 Видео туториал", "video", "success")],
    ])


async def edit_screen(message: Message, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            await message.answer(text, reply_markup=markup)
    except TelegramAPIError:
        await message.answer(text, reply_markup=markup)


async def show_menu(message: Message, edit: bool = False) -> None:
    text = f"✨ <b>{BRAND.upper()}</b>\n━━━━━━━━━━━━━━━━━━\nВыбери нужный раздел:"
    if edit:
        await edit_screen(message, text, main_menu())
    else:
        await message.answer(text, reply_markup=main_menu())

# -------------------------- Activity ------------------------
class ActivityMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user and not user.is_bot and getattr(event, "chat", None) and event.chat.type == "private":
            touch_user(user.id, user.username)
        return await handler(event, data)


dp.message.outer_middleware(ActivityMiddleware())
dp.callback_query.outer_middleware(ActivityMiddleware())

# -------------------------- Main menu ------------------------
@dp.message(CommandStart())
async def start_handler(message: Message):
    user_id = message.from_user.id
    existed = DB.execute("SELECT 1 FROM users WHERE user_id=?", (user_id,)).fetchone() is not None
    ensure_user(user_id, message.from_user.username)
    parts = (message.text or "").split(maxsplit=1)
    if not existed and len(parts) == 2 and parts[1].startswith("ref_"):
        try:
            inviter_id = int(parts[1][4:])
        except ValueError:
            inviter_id = 0
        if register_referral(inviter_id, user_id):
            try:
                count = DB.execute("SELECT COUNT(*) FROM referrals WHERE inviter_id=?", (inviter_id,)).fetchone()[0]
                await bot.send_message(inviter_id,
                    f"🎉 Новый реферал! Начислено <b>{money(REFERRAL_REWARD)}</b>.\nВсего приглашено: <b>{count}</b>.")
            except TelegramAPIError:
                pass
    await show_menu(message)


@dp.message(F.text.casefold() == ".menu")
async def menu_handler(message: Message):
    ensure_user(message.from_user.id, message.from_user.username)
    await show_menu(message)


@dp.callback_query(F.data == "home")
async def home_handler(call: CallbackQuery):
    await show_menu(call.message, edit=True)
    await call.answer()


@dp.callback_query(F.data == "profile")
async def profile_handler(call: CallbackQuery):
    user = get_user(call.from_user.id)
    count = DB.execute("SELECT COUNT(*) FROM referrals WHERE inviter_id=?", (call.from_user.id,)).fetchone()[0]
    username = "@" + html.escape(user["username"]) if user["username"] else "не указан"
    text = (
        "📊 <b>ТВОЯ СТАТИСТИКА</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"👤 Пользователь: <b>{username}</b>\n"
        f"🆔 ID: <code>{call.from_user.id}</code>\n"
        f"💎 Подписка: <b>{html.escape(subscription_status(user))}</b>\n"
        f"💰 Баланс: <b>{money(user['balance'])}</b>\n"
        f"👥 Приглашено друзей: <b>{count}</b>\n"
        f"🎁 Доход с рефералов: <b>{money(count * REFERRAL_REWARD)}</b>"
    )
    await edit_screen(call.message, text, keyboard([
        [("👥 Реферальная программа", "referrals", "success")],
        [("💎 Моя подписка", "subscription", "primary")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "referrals")
async def referrals_handler(call: CallbackQuery):
    me = await bot.get_me()
    if not me.username:
        await call.answer("У бота не задан username.", show_alert=True)
        return
    count = DB.execute("SELECT COUNT(*) FROM referrals WHERE inviter_id=?", (call.from_user.id,)).fetchone()[0]
    link = f"https://t.me/{me.username}?start=ref_{call.from_user.id}"
    text = (
        "👥 <b>РЕФЕРАЛЬНАЯ ПРОГРАММА</b>\n━━━━━━━━━━━━━━━━━━\n"
        "Приглашай новых пользователей по своей ссылке. За каждого, кто впервые запустит бота, начисляется "
        f"<b>{money(REFERRAL_REWARD)}</b>.\n\n"
        f"🔗 Твоя ссылка:\n<a href=\"{link}\">{link}</a>\n\n"
        f"👤 Приглашено: <b>{count}</b>\n"
        f"💰 Заработано: <b>{money(count * REFERRAL_REWARD)}</b>"
    )
    await edit_screen(call.message, text, keyboard([
        [("📊 Моя статистика", "profile", "primary")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "subscription")
async def subscription_handler(call: CallbackQuery):
    user = get_user(call.from_user.id)
    text = (
        "💎 <b>ПОДПИСКА DeeSeek</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Текущий статус: <b>{html.escape(subscription_status(user))}</b>\n"
        f"Баланс: <b>{money(user['balance'])}</b>\n\n"
        "<b>Classic</b> — расширенные лимиты\n"
        "Неделя: 25 ₽ · Месяц: 60 ₽ · Год: 150 ₽ · Навсегда: 250 ₽\n\n"
        "<b>Ghost</b> — максимальные лимиты\n"
        "Неделя: 50 ₽ · Месяц: 200 ₽ · Год: 400 ₽ · Навсегда: 500 ₽\n\n"
        "Выбери тариф. Покупка списывает деньги с внутреннего баланса. "
        "Пополнить баланс можно через владельца или приглашая друзей (+10 ₽ за нового пользователя)."
    )
    await edit_screen(call.message, text, keyboard([
        [("💠 Classic", "tier:classic", "primary"), ("👻 Ghost", "tier:ghost", "success")],
        [("✉️ Пополнить баланс", "contact_owner", "primary")],
        [("🏠 Главное меню", "home", "primary")],
    ]))
    await call.answer()


@dp.callback_query(F.data.startswith("tier:"))
async def tier_handler(call: CallbackQuery):
    tier = (call.data or "").split(":", 1)[1]
    if tier not in ("classic", "ghost"):
        await call.answer("Неизвестный тариф.", show_alert=True)
        return
    prices = {period: amount for key, amount in TIER_PRICES.items()
              if key.startswith(tier + "_") for period in [key.split("_", 1)[1]]}
    rows = [
        [(f"Неделя · {prices['week']} ₽", f"buy:{tier}:week", "success"),
         (f"Месяц · {prices['month']} ₽", f"buy:{tier}:month", "success")],
        [(f"Год · {prices['year']} ₽", f"buy:{tier}:year", "success"),
         (f"Навсегда · {prices['forever']} ₽", f"buy:{tier}:forever", "success")],
        [("↩️ К подписке", "subscription", "primary")],
    ]
    await edit_screen(call.message, f"💎 <b>{TIER_NAMES[tier]}</b>\nВыбери срок действия:", keyboard(rows))
    await call.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy_handler(call: CallbackQuery):
    parts = (call.data or "").split(":")
    if len(parts) != 3:
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    _, tier, duration = parts
    key = f"{tier}_{duration}"
    if key not in TIER_PRICES or duration not in DURATION_NAMES:
        await call.answer("Неизвестный тариф или срок.", show_alert=True)
        return
    user = get_user(call.from_user.id)
    price = TIER_PRICES[key]
    if int(user["balance"]) < price:
        await edit_screen(call.message,
            "❌ <b>НЕ ХВАТАЕТ БАЛАНСА</b>\n\n"
            f"Стоимость: <b>{money(price)}</b>\nТвой баланс: <b>{money(user['balance'])}</b>\n\n"
            "Пригласи друзей, чтобы получить бонус, или свяжись с владельцем для пополнения.",
            keyboard([
                [("👥 Пригласить друга", "referrals", "success")],
                [("✉️ Связаться с владельцем", "contact_owner", "primary")],
                [("↩️ Назад", "subscription", "primary")],
            ]))
        await call.answer()
        return
    cur = DB.execute("UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                     (price, call.from_user.id, price))
    DB.commit()
    if cur.rowcount != 1:
        await call.answer("Баланс изменился. Открой подписку заново.", show_alert=True)
        return
    add_subscription(call.from_user.id, tier, duration)
    await edit_screen(call.message,
        "✅ <b>ПОДПИСКА АКТИВИРОВАНА</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Тариф: <b>{TIER_NAMES[tier]}</b>\nСрок: <b>{DURATION_NAMES[duration]}</b>\n"
        f"Списано: <b>{money(price)}</b>\n\nСпасибо за покупку!",
        keyboard([[("📊 Моя статистика", "profile", "primary")], [("🏠 Главное меню", "home", "success")]]))
    await call.answer("Подписка активирована!")


@dp.callback_query(F.data == "contact_owner")
async def contact_owner_handler(call: CallbackQuery):
    await call.answer()
    await bot.send_message(call.from_user.id,
        f"Для пополнения баланса или вопросов по подписке напиши владельцу: https://t.me/{OWNER_USERNAME}",
        disable_web_page_preview=True)


@dp.callback_query(F.data == "video")
async def video_handler(call: CallbackQuery):
    await call.answer()
    path = Path(VIDEO_TUTOR_FILE)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    if not path.is_file():
        await bot.send_message(call.from_user.id,
            "⚠️ Видео туториал не найден. Положи <code>video_tutorial.mp4</code> рядом с <code>bot.py</code>.")
        return
    try:
        await bot.send_video(call.from_user.id, FSInputFile(str(path)), caption="🎬 <b>Видео туториал DeeSeek</b>")
    except (TelegramAPIError, OSError) as exc:
        log.warning("Не удалось отправить видео туториал: %s", exc)
        await bot.send_message(call.from_user.id, "Не удалось отправить видео. Проверь файл на хостинге.")

# -------------------------- Owner stats ---------------------
@dp.message(Command("stat"))
async def owner_stats(message: Message):
    if not OWNER_ID or message.from_user.id != OWNER_ID:
        return
    now = int(time.time())
    total = DB.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    active24 = DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 86400,)).fetchone()[0]
    active7 = DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 7 * 86400,)).fetchone()[0]
    active30 = DB.execute("SELECT COUNT(*) FROM user_activity WHERE last_seen>=?", (now - 30 * 86400,)).fetchone()[0]
    referrals = DB.execute("SELECT COUNT(*) FROM referrals").fetchone()[0]
    active_subs = DB.execute("SELECT COUNT(*) FROM users WHERE sub_forever=1 OR sub_until>?", (now,)).fetchone()[0]
    text = (
        "📊 <b>СТАТИСТИКА DeeSeek</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"👥 Пользователей в базе: <b>{total}</b>\n"
        f"🟢 Активны за 24 часа: <b>{active24}</b>\n"
        f"📅 Активны за 7 дней: <b>{active7}</b>\n"
        f"🗓 Активны за 30 дней: <b>{active30}</b>\n"
        f"💎 Активных подписок: <b>{active_subs}</b>\n"
        f"👥 Приглашено по рефералам: <b>{referrals}</b>\n"
        f"🕒 Время: <code>{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}</code>"
    )
    await message.answer(text)

# -------------------- Telegram Business helpers ------------
async def business_send(message: Message, text: str) -> None:
    await bot.send_message(message.chat.id, text, business_connection_id=message.business_connection_id)


async def delete_business_message(message: Message) -> bool:
    if not message.business_connection_id:
        return False
    try:
        await bot.delete_business_messages(
            business_connection_id=message.business_connection_id,
            message_ids=[message.message_id],
        )
        return True
    except TelegramAPIError as exc:
        log.info("Не удалось удалить business-сообщение %s: %s", message.message_id, exc)
        return False


def owner_for_connection(connection_id: str) -> Optional[int]:
    row = DB.execute("SELECT owner_id FROM business_owners WHERE connection_id=? AND is_enabled=1", (connection_id,)).fetchone()
    return int(row["owner_id"]) if row else None


@dp.business_connection()
async def business_connection_handler(connection: BusinessConnection):
    if connection.is_enabled:
        DB.execute(
            "INSERT INTO business_owners(connection_id, owner_id, is_enabled) VALUES (?, ?, 1) "
            "ON CONFLICT(connection_id) DO UPDATE SET owner_id=excluded.owner_id, is_enabled=1",
            (connection.id, connection.user.id),
        )
        log.info("Business connection enabled for owner %s", connection.user.id)
    else:
        DB.execute("UPDATE business_owners SET is_enabled=0 WHERE connection_id=?", (connection.id,))
        log.info("Business connection disabled: %s", connection.id)
    DB.commit()


def parse_mute(value: str) -> tuple[Optional[int], str]:
    """Returns (duration_seconds_or_None_for_forever, reason)."""
    value = value.strip()
    if not value:
        return None, "не указана"
    first, *rest = value.split(maxsplit=1)
    match = re.fullmatch(r"(\d+)([mhd])", first.lower())
    if first.lower() in {"forever", "навсегда"}:
        return None, rest[0] if rest else "не указана"
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        multiplier = {"m": 60, "h": 3600, "d": 86400}[unit]
        if amount < 1 or amount > 365:
            raise ValueError("Укажи срок от 1 до 365 единиц времени.")
        return amount * multiplier, rest[0] if rest else "не указана"
    # Если срок не указан, весь аргумент считается причиной, мут — навсегда.
    return None, value


def can_mute_today(user_id: int) -> tuple[bool, str]:
    user = get_user(user_id)
    tier = user_tier(user)
    limit = MUTE_DAILY_LIMITS[tier]
    today = datetime.now().strftime("%Y-%m-%d")
    raw = user["mute_uses_day"] or ""
    stored_day, _, stored_count = raw.partition(":")
    count = int(stored_count) if stored_day == today and stored_count.isdigit() else 0
    if count >= limit:
        return False, f"Лимит мутов на сегодня исчерпан: {limit}. Тариф: {TIER_NAMES[tier]}."
    DB.execute("UPDATE users SET mute_uses_day=? WHERE user_id=?", (f"{today}:{count + 1}", user_id))
    DB.commit()
    return True, ""


@dp.business_message()
async def business_message_handler(message: Message):
    connection_id = message.business_connection_id
    if not connection_id:
        return
    owner_id = owner_for_connection(connection_id)
    sender = message.from_user
    is_owner = bool(sender and owner_id and sender.id == owner_id)
    is_our_business_bot = bool(getattr(message, "sender_business_bot", None) and message.sender_business_bot.id == bot.id)
    is_owner_manual = is_owner and getattr(message, "sender_business_bot", None) is None

    # Активный мут проверяется на каждом входящем сообщении собеседника.
    mute = DB.execute("SELECT until_ts FROM business_mutes WHERE connection_id=? AND chat_id=?",
                      (connection_id, message.chat.id)).fetchone()
    if mute and not is_our_business_bot and not is_owner_manual:
        until_ts = mute["until_ts"]
        if until_ts is None or int(until_ts) > int(time.time()):
            await delete_business_message(message)
            return
        DB.execute("DELETE FROM business_mutes WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
        DB.commit()

    if not is_owner or not sender:
        return
    text = (message.text or message.caption or "").strip()
    if not text:
        return
    lowered = text.casefold()
    command = lowered.split(maxsplit=1)[0]
    if command not in {".mute", ".unmute", ".spam"}:
        return

    cur = DB.execute("INSERT OR IGNORE INTO handled_commands(connection_id, message_id, created_at) VALUES (?, ?, ?)",
                     (connection_id, message.message_id, int(time.time())))
    DB.commit()
    if cur.rowcount == 0:
        return

    if command == ".mute":
        if message.chat.id == owner_id:
            await business_send(message, "❌ Нельзя замутить личный чат с самим собой.")
            return
        raw_args = text[len(".mute"):].strip()
        try:
            duration, reason = parse_mute(raw_args)
        except ValueError as exc:
            await business_send(message, html.escape(str(exc)))
            return
        ok, reason_text = can_mute_today(owner_id)
        if not ok:
            await delete_business_message(message)
            await business_send(message, reason_text)
            return
        until_ts = None if duration is None else int(time.time()) + duration
        DB.execute(
            "INSERT INTO business_mutes(connection_id, chat_id, until_ts, reason, moderator_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(connection_id, chat_id) DO UPDATE SET "
            "until_ts=excluded.until_ts, reason=excluded.reason, moderator_id=excluded.moderator_id, created_at=excluded.created_at",
            (connection_id, message.chat.id, until_ts, reason, owner_id, int(time.time())),
        )
        DB.commit()
        await delete_business_message(message)
        duration_label = "навсегда" if until_ts is None else datetime.fromtimestamp(until_ts).strftime("%d.%m.%Y %H:%M")
        await business_send(message,
            "🔇 <b>МУТ ВКЛЮЧЁН</b>\n"
            f"Срок: <b>{duration_label}</b>\nПричина: {html.escape(reason)}")
        return

    if command == ".unmute":
        DB.execute("DELETE FROM business_mutes WHERE connection_id=? AND chat_id=?", (connection_id, message.chat.id))
        DB.commit()
        await delete_business_message(message)
        await business_send(message, "🔊 <b>МУТ СНЯТ</b>\nСообщения собеседника больше не удаляются ботом.")
        return

    if command == ".spam":
        user = get_user(owner_id)
        limit = SPAM_LIMITS[user_tier(user)]
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            await business_send(message, f"Формат: <code>.spam 5 текст</code> · максимум {limit} сообщений за запуск.")
            return
        try:
            count = int(parts[1])
            if not 1 <= count <= limit:
                raise ValueError
        except ValueError:
            await business_send(message, f"Количество должно быть от 1 до {limit}.")
            return
        payload = parts[2].strip()
        if not payload:
            await business_send(message, "Добавь текст после количества сообщений.")
            return
        await delete_business_message(message)
        sent = 0
        for index in range(count):
            try:
                await bot.send_message(message.chat.id, html.escape(payload), business_connection_id=connection_id)
                sent += 1
            except TelegramRetryAfter as exc:
                await asyncio.sleep(float(exc.retry_after) + 0.3)
                try:
                    await bot.send_message(message.chat.id, html.escape(payload), business_connection_id=connection_id)
                    sent += 1
                except TelegramAPIError as retry_exc:
                    log.warning("Spam stopped: %s", retry_exc)
                    break
            except TelegramAPIError as exc:
                log.warning("Spam stopped: %s", exc)
                break
            if index < count - 1:
                await asyncio.sleep(SPAM_DELAY)
        log.info(".spam sent %s/%s messages for owner %s", sent, count, owner_id)

# -------------------------- Run bot -------------------------
async def main():
    log.info("%s started", BRAND)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        DB.close()


if __name__ == "__main__":
    asyncio.run(main())
