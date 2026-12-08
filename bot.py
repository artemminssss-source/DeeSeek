import asyncio
import logging
import os
import re
import sqlite3
import time
from typing import Optional

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BusinessConnection,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

# DeeSeek | minimal edition + video tutorial + .spam
# Команды в бизнес-чатах: .mute / .unmute / .spam
# Python 3.10+ | aiogram 3.7+

BOT_TOKEN = os.getenv("BOT_TOKEN", "9089312189:AAHZN55e-ENuWntdMnX_NX6plEF-iHy2gKw").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8640373249"))
OWNER_USERNAME = "sosixuyeblan67"
CHANNEL_USERNAME = "DeeSeek_sex"
CHANNEL_URL = "https://t.me/DeeSeek_sex"
BRAND = "DeeSeek"
DB_PATH = os.getenv("DB_PATH", "deeseek.sqlite3")
VIDEO_TUTOR_FILE = os.getenv("VIDEO_TUTOR_FILE", "video_tutorial.mp4").strip()
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "CG-3syW5sxpcw9QD7c6SVMoQHL2").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6Lg-dgmIhO8LFb_dSfjTCtziZPZjkZPVemAYPiqMcJT8w").strip()

# Лимит сообщений за один .spam (защита от flood-бана Telegram)
SPAM_MAX_MESSAGES = 100
SPAM_DELAY = 0.35  # секунды между сообщениями

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("deeseek")

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN.")

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# ── Цветные кнопки ──────────────────────────────────────────────────────
_INLINE_BTN_FIELDS = getattr(InlineKeyboardButton, "model_fields", None) or getattr(InlineKeyboardButton, "__fields__", {})
_INLINE_BTN_HAS_STYLE = "style" in _INLINE_BTN_FIELDS


def _make_btn(text: str, callback_data: str, style: Optional[str] = None) -> InlineKeyboardButton:
    kwargs = {"text": text, "callback_data": callback_data}
    if _INLINE_BTN_HAS_STYLE:
        kwargs["style"] = style or "primary"
    return InlineKeyboardButton(**kwargs)


def _make_url_btn(text: str, url: str, style: Optional[str] = None) -> InlineKeyboardButton:
    kwargs = {"text": text, "url": url}
    if _INLINE_BTN_HAS_STYLE:
        kwargs["style"] = style or "primary"
    return InlineKeyboardButton(**kwargs)


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in rows:
        btn_row: list[InlineKeyboardButton] = []
        for btn in row:
            btn_row.append(_make_btn(btn[0], btn[1], btn[2] if len(btn) > 2 else None))
        keyboard.append(btn_row)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


# ── База ────────────────────────────────────────────────────────────────
DB = sqlite3.connect(DB_PATH, check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.executescript(
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT NOT NULL DEFAULT '',
        access_granted INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS business_owners (
        connection_id TEXT PRIMARY KEY,
        owner_id INTEGER NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS business_mutes (
        connection_id TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        until_ts INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT '',
        moderator_id INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (connection_id, chat_id, user_id)
    );
    """
)
DB.commit()


def ensure_user(user_id: int, username: Optional[str] = None) -> sqlite3.Row:
    DB.execute(
        """INSERT INTO users(user_id, username, created_at) VALUES (?, ?, ?)
           ON CONFLICT(user_id) DO UPDATE SET username=excluded.username""",
        (user_id, username or "", int(time.time())),
    )
    DB.commit()
    return DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def get_user(user_id: int) -> sqlite3.Row:
    row = DB.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row if row is not None else ensure_user(user_id)


# ── Подписка на канал ───────────────────────────────────────────────────
async def is_channel_member(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(f"@{CHANNEL_USERNAME}", user_id)
        status = str(getattr(member.status, "value", member.status)).lower()
        if status in {"creator", "administrator", "member"}:
            return True
        return status == "restricted" and bool(getattr(member, "is_member", False))
    except TelegramAPIError as exc:
        log.warning("Не удалось проверить подписку на @%s: %s", CHANNEL_USERNAME, exc)
        return False


def channel_gate_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_make_url_btn("📢 Подписаться на канал", CHANNEL_URL, "primary")],
        [_make_btn("✅ Я подписался", "channel:check", "success")],
    ])


def main_menu() -> InlineKeyboardMarkup:
    return kb([
        [("👤 Профиль", "profile", "primary"), ("📢 Проверка подписки", "check_sub", "success")],
        [("🎬 Видео тутор", "video_tutorial", "success")],
    ])


async def edit_screen(message: Message, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        await message.answer(text, reply_markup=markup)
    except TelegramAPIError:
        await message.answer(text, reply_markup=markup)


async def show_channel_gate(message: Message, *, edit: bool = False) -> None:
    text = (
        "🔒 <b>ДОСТУП К DeeSeek</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Чтобы продолжить, подпишись на наш канал.\n\n"
        "После подписки нажми «Я подписался» — бот проверит её."
    )
    if edit:
        await edit_screen(message, text, channel_gate_keyboard())
    else:
        await message.answer(text, reply_markup=channel_gate_keyboard())


async def show_menu(message: Message, *, edit: bool = False) -> None:
    text = f"✨ <b>{BRAND.upper()}</b>\n━━━━━━━━━━━━━━━━━━\nВыбирай раздел:"
    if edit:
        await edit_screen(message, text, main_menu())
    else:
        await message.answer(text, reply_markup=main_menu())


# ── Приватные команды ───────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    u = ensure_user(message.from_user.id, message.from_user.username)
    if not u["access_granted"]:
        await show_channel_gate(message)
        return
    await show_menu(message)


@dp.message(F.text.casefold() == ".menu")
async def cmd_menu(message: Message):
    u = get_user(message.from_user.id)
    if not u["access_granted"]:
        await show_channel_gate(message)
    else:
        await show_menu(message)


@dp.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>")


@dp.callback_query(F.data == "channel:check")
async def channel_check(call: CallbackQuery):
    if await is_channel_member(call.from_user.id):
        DB.execute("UPDATE users SET access_granted=1 WHERE user_id=?", (call.from_user.id,))
        DB.commit()
        await show_menu(call.message, edit=True)
        await call.answer("Подписка подтверждена ✅")
        return
    await call.answer("Сначала подпишись на канал, затем нажми проверку ещё раз.", show_alert=True)


@dp.callback_query(F.data == "check_sub")
async def cb_check_sub(call: CallbackQuery):
    member = await is_channel_member(call.from_user.id)
    DB.execute("UPDATE users SET access_granted=? WHERE user_id=?", (1 if member else 0, call.from_user.id))
    DB.commit()
    if member:
        await edit_screen(
            call.message,
            "✅ <b>ПОДПИСКА ПОДТВЕРЖДЕНА</b>\n━━━━━━━━━━━━━━━━━━\nДоступ к боту открыт.",
            main_menu(),
        )
        await call.answer("Всё в порядке ✅")
    else:
        await edit_screen(
            call.message,
            "❌ <b>ПОДПИСКА НЕ НАЙДЕНА</b>\n━━━━━━━━━━━━━━━━━━\nПодпишись на канал и повтори проверку.",
            channel_gate_keyboard(),
        )
        await call.answer("Ты не подписан на канал.", show_alert=True)


@dp.callback_query(F.data == "profile")
async def cb_profile(call: CallbackQuery):
    u = get_user(call.from_user.id)
    username = "@" + u["username"] if u["username"] else "не указан"
    member = await is_channel_member(call.from_user.id)
    text = (
        "👤 <b>ПРОФИЛЬ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"▫️ Ник: <b>{username}</b>\n"
        f"▫️ ID: <code>{call.from_user.id}</code>\n"
        f"▫️ Подписка на канал: <b>{'✅ активна' if member else '❌ нет'}</b>\n"
        f"▫️ Доступ к боту: <b>{'✅ открыт' if u['access_granted'] else '🔒 закрыт'}</b>"
    )
    await edit_screen(call.message, text, kb([[("🏠 Главное меню", "home", "primary")]]))
    await call.answer()


# ── Видео-туториал ──────────────────────────────────────────────────────
@dp.callback_query(F.data == "video_tutorial")
async def cb_video_tutorial(call: CallbackQuery):
    await call.answer()
    video_path = (
        VIDEO_TUTOR_FILE
        if os.path.isabs(VIDEO_TUTOR_FILE)
        else os.path.join(os.path.dirname(os.path.abspath(__file__)), VIDEO_TUTOR_FILE)
    )
    if not os.path.isfile(video_path):
        await bot.send_message(
            call.from_user.id,
            "⚠️ Видео-туториал пока не найден на хостинге.\n"
            "Загрузи файл <code>video_tutorial.mp4</code> в ту же папку, где лежит <code>bot.py</code>.",
        )
        log.warning("Video tutorial file not found: %s", video_path)
        return
    try:
        await bot.send_video(
            chat_id=call.from_user.id,
            video=FSInputFile(video_path),
            caption="🎬 <b>Видео-туториал DeeSeek</b>",
        )
    except (TelegramAPIError, OSError) as exc:
        log.exception("Не удалось отправить видео-туториал: %s", exc)
        await bot.send_message(
            call.from_user.id,
            "❌ Не удалось отправить видео. Проверь формат и размер файла на хостинге.",
        )


@dp.callback_query(F.data == "home")
async def cb_home(call: CallbackQuery):
    u = get_user(call.from_user.id)
    if not u["access_granted"]:
        await show_channel_gate(call.message, edit=True)
    else:
        await show_menu(call.message, edit=True)
    await call.answer()


# ── Бизнес-чаты: .mute / .unmute / .spam ────────────────────────────────
def business_owner_id(connection_id: str) -> Optional[int]:
    row = DB.execute(
        "SELECT owner_id, is_enabled FROM business_owners WHERE connection_id=?",
        (connection_id,),
    ).fetchone()
    if not row:
        return None
    if int(row["is_enabled"] or 0) != 1:
        DB.execute("UPDATE business_owners SET is_enabled=1 WHERE connection_id=?", (connection_id,))
        DB.commit()
    return int(row["owner_id"])


@dp.business_connection()
async def on_business_connection(connection: BusinessConnection):
    DB.execute(
        """INSERT INTO business_owners(connection_id, owner_id, is_enabled) VALUES (?, ?, ?)
           ON CONFLICT(connection_id) DO UPDATE SET owner_id=excluded.owner_id, is_enabled=excluded.is_enabled""",
        (connection.id, connection.user.id, 1 if connection.is_enabled else 0),
    )
    DB.commit()
    log.info("Business connection: %s -> %s", connection.id, connection.user.id)


def parse_duration(token: str) -> Optional[int]:
    token = token.strip().lower()
    if token in {"forever", "perm", "permanent", "навсегда", "бессрочно", "0"}:
        return 0
    match = re.fullmatch(r"(\d{1,5})(s|sec|сек|m|min|м|мин|h|hr|ч|час|d|д|дн|w|н|нед)", token)
    if not match:
        return None
    number = int(match.group(1))
    multipliers = {
        "s": 1, "sec": 1, "сек": 1,
        "m": 60, "min": 60, "м": 60, "мин": 60,
        "h": 3600, "hr": 3600, "ч": 3600, "час": 3600,
        "d": 86400, "д": 86400, "дн": 86400,
        "w": 604800, "н": 604800, "нед": 604800,
    }
    seconds = number * multipliers[match.group(2)]
    return seconds if 1 <= seconds <= 365 * 86400 else None


def human_duration(seconds: int) -> str:
    if seconds == 0:
        return "навсегда"
    if seconds % 86400 == 0:
        return f"{seconds // 86400} дн."
    if seconds % 3600 == 0:
        return f"{seconds // 3600} ч."
    if seconds % 60 == 0:
        return f"{seconds // 60} мин."
    return f"{seconds} сек."


def split_command(text: str) -> tuple[str, str]:
    text = (text or "").strip()
    if not text:
        return "", ""
    first, _, rest = text.partition(" ")
    return first.split("@", 1)[0].lower(), rest.strip()


async def business_send(message: Message, text: str, reply_markup: Optional[InlineKeyboardMarkup] = None) -> None:
    if not message.business_connection_id:
        return
    try:
        await bot.send_message(
            chat_id=message.chat.id,
            text=text,
            business_connection_id=message.business_connection_id,
            reply_markup=reply_markup,
        )
    except TelegramAPIError as exc:
        log.warning("business_send failed: %s", exc)


async def business_delete(message: Message) -> bool:
    if not message.business_connection_id:
        return False
    try:
        await bot.delete_business_messages(
            business_connection_id=message.business_connection_id,
            message_ids=[message.message_id],
        )
        return True
    except TelegramAPIError as exc:
        log.warning("Не удалось удалить сообщение %s: %s", message.message_id, exc)
        return False


def resolve_target(message: Message, args: str) -> tuple[Optional[int], Optional[str], str]:
    if message.reply_to_message and message.reply_to_message.from_user:
        sender = message.reply_to_message.from_user
        name = " ".join(x for x in (sender.first_name, sender.last_name) if x).strip() or str(sender.id)
        if sender.username:
            name += f" (@{sender.username})"
        return sender.id, name, args

    tokens = args.split()
    if not tokens:
        return None, None, ""

    first = tokens[0]
    rest = " ".join(tokens[1:]).strip()
    if first.lstrip("-").isdigit():
        return int(first), f"<code>{int(first)}</code>", rest
    if first.startswith("@") and len(first) > 1:
        row = DB.execute(
            "SELECT user_id FROM users WHERE LOWER(username)=?",
            (first[1:].lower(),),
        ).fetchone()
        if row:
            return int(row["user_id"]), first, rest
        return None, None, args
    return None, None, ""


async def do_mute(message: Message, args: str) -> None:
    user_id, name, rest = resolve_target(message, args)
    if user_id is None:
        await business_send(
            message,
            "❌ <b>Использование</b>\n"
            "<code>.mute</code> (ответом на сообщение) <code>[срок] [причина]</code>\n"
            "<code>.mute ID [срок] [причина]</code>\n\n"
            "Сроки: <code>10m</code>, <code>2h</code>, <code>7d</code>, <code>forever</code>.",
        )
        return

    duration = 0
    reason = ""
    if rest:
        tokens = rest.split()
        parsed = parse_duration(tokens[0])
        if parsed is not None:
            duration = parsed
            reason = " ".join(tokens[1:]).strip()
        else:
            reason = rest

    until_ts = 0 if duration == 0 else int(time.time()) + duration
    moderator_id = message.from_user.id if message.from_user else 0
    DB.execute(
        """INSERT INTO business_mutes(connection_id, chat_id, user_id, until_ts, reason, moderator_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(connection_id, chat_id, user_id) DO UPDATE SET
               until_ts=excluded.until_ts, reason=excluded.reason,
               moderator_id=excluded.moderator_id, created_at=excluded.created_at""",
        (message.business_connection_id, message.chat.id, user_id, until_ts, reason[:300], moderator_id, int(time.time())),
    )
    DB.commit()

    text = f"🔇 <b>Замьючен</b> {name}\nСрок: <b>{human_duration(duration)}</b>"
    if reason:
        text += f"\nПричина: {reason[:300]}"
    await business_send(message, text)
    await business_delete(message)


async def do_unmute(message: Message, args: str) -> None:
    user_id, name, _ = resolve_target(message, args)
    if user_id is None:
        await business_send(
            message,
            "❌ <b>Использование</b>\n"
            "<code>.unmute</code> (ответом на сообщение)\n"
            "<code>.unmute ID</code>",
        )
        return

    cur = DB.execute(
        "DELETE FROM business_mutes WHERE connection_id=? AND chat_id=? AND user_id=?",
        (message.business_connection_id, message.chat.id, user_id),
    )
    DB.commit()
    if cur.rowcount:
        await business_send(message, f"🔊 <b>Размьючен</b> {name}")
    else:
        await business_send(message, f"ℹ️ {name} не находился в муте.")
    await business_delete(message)


async def do_spam(message: Message, args: str) -> None:
    """
    .spam N текст            — отправить текст N раз
    .spam N (ответом)        — повторить то сообщение N раз
    .spam текст              — 5 раз по умолчанию
    """
    text = args.strip()
    if not text:
        await business_send(
            message,
            "❌ <b>Использование</b>\n"
            "<code>.spam N текст</code>\n"
            "<code>.spam N</code> (ответом на сообщение)\n"
            "<code>.spam текст</code> — 5 раз по умолчанию",
        )
        return

    count = 5
    body = text
    first, _, rest = text.partition(" ")
    if first.isdigit():
        count = int(first)
        body = rest.strip()

    reply = message.reply_to_message
    if not body:
        if reply:
            body = reply.text or reply.caption or ""
        if not body:
            await business_send(message, "❌ Нет текста для спама.")
            return

    if count < 1:
        await business_send(message, "❌ Количество должно быть больше нуля.")
        return
    if count > SPAM_MAX_MESSAGES:
        count = SPAM_MAX_MESSAGES
        await business_send(message, f"⚠️ Лимит: не больше {SPAM_MAX_MESSAGES} сообщений за раз.")

    for _ in range(count):
        try:
            await bot.send_message(
                chat_id=message.chat.id,
                text=body,
                business_connection_id=message.business_connection_id,
            )
        except TelegramAPIError as exc:
            log.warning("spam send failed: %s", exc)
            break
        await asyncio.sleep(SPAM_DELAY)

    await business_delete(message)


def active_mute(connection_id: str, chat_id: int, user_id: int) -> Optional[sqlite3.Row]:
    row = DB.execute(
        "SELECT until_ts FROM business_mutes WHERE connection_id=? AND chat_id=? AND user_id=?",
        (connection_id, chat_id, user_id),
    ).fetchone()
    if not row:
        return None
    until_ts = int(row["until_ts"] or 0)
    if until_ts and until_ts <= int(time.time()):
        DB.execute(
            "DELETE FROM business_mutes WHERE connection_id=? AND chat_id=? AND user_id=?",
            (connection_id, chat_id, user_id),
        )
        DB.commit()
        return None
    return row


async def enforce_mute(message: Message) -> None:
    if not message.business_connection_id:
        return
    sender = message.from_user
    if not sender or sender.is_bot:
        return
    owner_id = business_owner_id(message.business_connection_id)
    if owner_id and sender.id == owner_id:
        return
    if active_mute(message.business_connection_id, message.chat.id, sender.id):
        await business_delete(message)


@dp.business_message(F.text)
async def business_text_router(message: Message):
    if not message.business_connection_id:
        return

    sender = message.from_user
    owner_id = business_owner_id(message.business_connection_id)
    is_moderator = owner_id is None or (sender is not None and sender.id == owner_id)

    command, args = split_command(message.text or "")
    if is_moderator:
        if command == ".mute":
            await do_mute(message, args)
            return
        if command == ".unmute":
            await do_unmute(message, args)
            return
        if command == ".spam":
            await do_spam(message, args)
            return

    await enforce_mute(message)


@dp.business_message()
async def business_media_router(message: Message):
    await enforce_mute(message)


# ── Запуск ──────────────────────────────────────────────────────────────
async def main() -> None:
    log.info("Запуск %s…", BRAND)
    await dp.start_polling(
        bot,
        allowed_updates=[
            "message",
            "callback_query",
            "business_connection",
            "business_message",
            "edited_business_message",
            "deleted_business_messages",
        ],
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Остановлено.")
