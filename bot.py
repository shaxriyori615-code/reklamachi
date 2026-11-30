import asyncio
import html
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import aiosqlite
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    User,
)

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

# Token FAQAT muhit o'zgaruvchisidan olinadi (Render -> Environment -> BOT_TOKEN)
BOT_TOKEN = os.getenv("9105023419:AAEf5K3GpYqOIK4jFx7gQ7MjsVScsgOaeo4", "").strip()
OWNER_LOGIN = os.getenv("OWNER_LOGIN", "shaxri17").strip()
OWNER_PASSWORD = os.getenv("OWNER_PASSWORD", "shaxri17").strip()
DB_PATH = os.getenv("DB_PATH", "ads_platform.db").strip()
PAYMENT_CONTACT = "@pomirot"

router = Router()


# ==================== FSM HOLATLARI ====================
class AdFlow(StatesGroup):
    waiting_content = State()
    waiting_ask_buttons = State()
    waiting_button_pair = State()
    waiting_category = State()
    waiting_schedule = State()
    waiting_loop_minutes = State()


class OwnerAuth(StatesGroup):
    waiting_login = State()
    waiting_password = State()


class OwnerSettings(StatesGroup):
    waiting_start_msg = State()
    waiting_restart_msg = State()
    waiting_antiflood = State()
    waiting_autodelete = State()
    waiting_sponsor = State()
    waiting_tariff = State()
    waiting_tariff_photo_code = State()


# ==================== STANDART SOZLAMALAR VA TARIFLAR ====================
DEFAULT_SETTINGS = {
    "start_msg": (
        "👋 Assalomu alaykum! Bu ko‘p guruhli <b>Reklama Tarqatuvchi Bot</b>.\n\n"
        "💎 Tarif tanlash: <b>💎 Tariflar</b> yoki <code>/tariffs</code>\n"
        "📢 Reklama berish: <b>📢 Reklama berish</b> yoki <code>/ad</code>\n"
        "📊 Ochiq <b>Admin Panel</b>: <code>/admin</code> | 👑 <b>Owner Panel</b>: <code>/owner</code>"
    ),
    "restart_msg": (
        "♻️ Bot holati yangilandi va qayta ishga tushirildi!\n"
        "Barcha vaqtinchalik amallar tozalandi. Davom etishingiz mumkin."
    ),
    "anti_flood_sec": "1.5",
    "auto_delete_hours": "24",
    "auto_pin": "off",
    "sponsor_channel": "",
    "tariff_stars": "40",
    "total_sent_ads": "0",
    "total_delivered_groups": "0",
    "total_failed_groups": "0",
    "last_signal_status": "OK - Tizim barqaror",
}

DEFAULT_TARIFFS = [
    (
        "start",
        "Start (40 guruh)",
        40,
        11000,
        40,
        0,
        "40 ta guruhga bir martalik reklama tarqatish (40 Stars yoki 11 000 so‘m).",
        "",
    ),
    (
        "pro",
        "Pro Paket (120 guruh)",
        100,
        28000,
        120,
        0,
        "120 ta guruhga reklama tarqatish krediti + shablonlar.",
        "",
    ),
    (
        "vip",
        "VIP Cheksiz (7 kun)",
        250,
        65000,
        999999,
        7,
        "7 kun davomida guruhlarga cheksiz reklama va avto-interval imkoniyati.",
        "",
    ),
]


async def init_db() -> None:
    db_file = Path(DB_PATH)
    if db_file.parent and str(db_file.parent) not in ("", "."):
        db_file.parent.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS tariffs (
                code TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                stars_price INTEGER NOT NULL,
                som_price INTEGER NOT NULL,
                ad_credits INTEGER NOT NULL,
                vip_days INTEGER DEFAULT 0,
                description TEXT NOT NULL,
                photo_file_id TEXT DEFAULT ''
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                ad_credits INTEGER DEFAULT 0,
                vip_until TEXT DEFAULT '',
                joined_at TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS owner_sessions (
                user_id INTEGER PRIMARY KEY,
                logged_in_at TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS groups_chat (
                chat_id INTEGER PRIMARY KEY,
                title TEXT,
                category TEXT DEFAULT 'Umumiy',
                member_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                last_ad_msg_id INTEGER,
                last_ad_sent_at TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                title TEXT,
                payload_json TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                payload_json TEXT,
                category TEXT,
                run_at TEXT,
                loop_minutes INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending'
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS signals_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT,
                message TEXT,
                created_at TEXT
            )
            """
        )

        for k, v in DEFAULT_SETTINGS.items():
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, v),
            )

        for code, title, stars_p, som_p, credits, vip_days, desc, photo_id in DEFAULT_TARIFFS:
            await db.execute(
                """
                INSERT OR IGNORE INTO tariffs
                (code, title, stars_price, som_price, ad_credits, vip_days, description, photo_file_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, title, stars_p, som_p, credits, vip_days, desc, photo_id),
            )

        await db.commit()


async def get_setting(key: str) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else DEFAULT_SETTINGS.get(key, "")


async def set_setting(key: str, value: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        await db.commit()


async def inc_setting(key: str, delta: int = 1) -> None:
    current = int(await get_setting(key) or "0")
    await set_setting(key, str(current + delta))


async def log_signal(level: str, message: str) -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe_msg = message[:300]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO signals_log (level, message, created_at) VALUES (?, ?, ?)",
            (level, safe_msg, now_str),
        )
        await db.commit()
    await set_setting("last_signal_status", f"{level}: {safe_msg} ({now_str})")


async def register_user(user_id: int, username: str | None) -> None:
    clean_user = (username or "").lstrip("@").lower()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, username, ad_credits, vip_until, joined_at)
            VALUES (?, ?, 0, '', ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = CASE WHEN excluded.username != '' THEN excluded.username ELSE users.username END
            """,
            (user_id, clean_user, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        await db.commit()


async def has_active_access(user_id: int) -> tuple[bool, str]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT ad_credits, vip_until FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return False, "Tarif faol emas"
    credits = int(row[0] or 0)
    vip_until = row[1] or ""
    if vip_until:
        try:
            exp_dt = datetime.fromisoformat(vip_until)
            if exp_dt > datetime.now():
                return True, f"VIP ({exp_dt.strftime('%Y-%m-%d %H:%M')} gacha)"
        except ValueError:
            pass
    if credits > 0:
        return True, f"{credits} ta reklama krediti"
    return False, "0 kredit"


async def consume_credit_if_needed(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT ad_credits, vip_until FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return
    credits = int(row[0] or 0)
    vip_until = row[1] or ""
    if vip_until:
        try:
            if datetime.fromisoformat(vip_until) > datetime.now():
                return
        except ValueError:
            pass
    if credits > 0:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE users SET ad_credits = MAX(0, ad_credits - 1) WHERE user_id = ?",
                (user_id,),
            )
            await db.commit()


async def set_owner_session(user_id: int, active: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        if active:
            await db.execute(
                "INSERT INTO owner_sessions (user_id, logged_in_at) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET logged_in_at = excluded.logged_in_at",
                (user_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
        else:
            await db.execute("DELETE FROM owner_sessions WHERE user_id = ?", (user_id,))
        await db.commit()


async def is_owner_user(user_id: int | None) -> bool:
    if not user_id:
        return False
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM owner_sessions WHERE user_id = ?", (user_id,)) as cur:
            return (await cur.fetchone()) is not None


# ==================== KLAVIATURALAR ====================
def main_menu_kb(is_owner: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="📢 Reklama berish"), KeyboardButton(text="💎 Tariflar")],
        [KeyboardButton(text="📁 Shablonlar"), KeyboardButton(text="📊 Admin Panel")],
        [
            KeyboardButton(text="👑 Owner Panel"),
            KeyboardButton(text="🔄 Restart (/restart)"),
        ],
    ]
    if is_owner:
        rows.append([KeyboardButton(text="🔓 Owner Chiqish (/logout)")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def ask_buttons_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Ha", callback_data="btn_ask:yes"),
                InlineKeyboardButton(text="❌ Yo‘q", callback_data="btn_ask:no"),
            ]
        ]
    )


def add_more_buttons_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Yana tugma qo‘shish", callback_data="btn_more:add"),
                InlineKeyboardButton(text="➡️ Davom etish", callback_data="btn_more:next"),
            ]
        ]
    )


def send_mode_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Hozir tarqatish", callback_data="mode:now")],
            [
                InlineKeyboardButton(text="⏰ Vaqtga qo‘yish", callback_data="mode:schedule"),
                InlineKeyboardButton(text="🔁 Avto-interval", callback_data="mode:loop"),
            ],
            [InlineKeyboardButton(text="💾 Shablon qilib saqlash", callback_data="mode:save_tpl")],
        ]
    )


def build_url_markup(buttons: list[dict[str, str]]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    keyboard = []
    for item in buttons:
        text = (item.get("text") or "").strip()
        url = (item.get("url") or "").strip()
        if text and url.startswith(("http://", "https://", "tg://")):
            keyboard.append([InlineKeyboardButton(text=text[:64], url=url)])
    return InlineKeyboardMarkup(inline_keyboard=keyboard) if keyboard else None


# ==================== GURUHNI KUZATISH ====================
@router.my_chat_member()
async def on_my_chat_member(event, bot: Bot) -> None:
    chat = event.chat
    if chat.type not in ("group", "supergroup"):
        return
    status = event.new_chat_member.status
    is_active = 1 if status in ("member", "administrator") else 0
    member_count = 0
    try:
        member_count = await bot.get_chat_member_count(chat.id)
    except Exception:
        pass

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO groups_chat (chat_id, title, member_count, is_active)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title = excluded.title,
                member_count = CASE WHEN excluded.member_count > 0 THEN excluded.member_count ELSE groups_chat.member_count END,
                is_active = excluded.is_active
            """,
            (chat.id, chat.title or "Guruh", member_count, is_active),
        )
        await db.commit()
    await log_signal("GROUP", f"{chat.title or chat.id} -> active={is_active}")


# ==================== REKLAMA YUBORISH YADROSI ====================
async def dispatch_ad(
    bot: Bot,
    initiator_id: int,
    payload: dict,
    category: str = "Barchasi",
) -> tuple[int, int, int]:
    anti_flood = float(await get_setting("anti_flood_sec") or "1.5")
    auto_pin = (await get_setting("auto_pin") or "off").lower() == "on"
    auto_delete_hours = int(await get_setting("auto_delete_hours") or "24")

    query = "SELECT chat_id, title, last_ad_msg_id, member_count FROM groups_chat WHERE is_active = 1"
    params: list = []
    if category and category != "Barchasi":
        query += " AND category = ?"
        params.append(category)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(query, params) as cur:
            groups = await cur.fetchall()

    markup = build_url_markup(payload.get("buttons", []))
    sent_count = 0
    failed_count = 0
    reached_members = 0

    for chat_id, title, old_msg_id, member_count in groups:
        if old_msg_id and auto_delete_hours > 0:
            try:
                await bot.delete_message(chat_id=chat_id, message_id=old_msg_id)
            except Exception:
                pass

        sent_msg = None
        try:
            kind = payload.get("kind")
            raw_text = payload.get("text") or ""
            safe_caption = html.escape(raw_text) if raw_text else None

            if kind == "photo":
                sent_msg = await bot.send_photo(
                    chat_id=chat_id,
                    photo=payload["file_id"],
                    caption=safe_caption,
                    reply_markup=markup,
                )
            elif kind == "video":
                sent_msg = await bot.send_video(
                    chat_id=chat_id,
                    video=payload["file_id"],
                    caption=safe_caption,
                    reply_markup=markup,
                )
            elif kind == "voice":
                sent_msg = await bot.send_voice(
                    chat_id=chat_id,
                    voice=payload["file_id"],
                    caption=safe_caption,
                    reply_markup=markup,
                )
            else:
                sent_msg = await bot.send_message(
                    chat_id=chat_id,
                    text=html.escape(raw_text),
                    reply_markup=markup,
                    disable_web_page_preview=False,
                )

            if auto_pin and sent_msg:
                try:
                    await bot.pin_chat_message(
                        chat_id=chat_id,
                        message_id=sent_msg.message_id,
                        disable_notification=True,
                    )
                except Exception:
                    pass

            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE groups_chat SET last_ad_msg_id = ?, last_ad_sent_at = ? WHERE chat_id = ?",
                    (sent_msg.message_id if sent_msg else None, datetime.now().isoformat(), chat_id),
                )
                await db.commit()

            reached_members += int(member_count or 0)
            sent_count += 1
        except Exception as exc:
            failed_count += 1
            await log_signal("WARN", f"Guruh {chat_id} ({title}): {exc}")

        await asyncio.sleep(max(0.2, anti_flood))

    await inc_setting("total_sent_ads", 1)
    await inc_setting("total_delivered_groups", sent_count)
    await inc_setting("total_failed_groups", failed_count)
    await consume_credit_if_needed(initiator_id)
    await log_signal(
        "BROADCAST",
        f"User={initiator_id} cat={category} ok={sent_count} fail={failed_count}",
    )
    return sent_count, failed_count, reached_members


# ==================== /START VA /RESTART ====================
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    username = message.from_user.username if message.from_user else None
    await register_user(user_id, username)
    owner = await is_owner_user(user_id)
    start_text = await get_setting("start_msg")
    await message.answer(start_text, reply_markup=main_menu_kb(owner))
    await log_signal("SIGNAL", f"/start by {user_id}")


@router.message(Command("restart"))
@router.message(F.text == "🔄 Restart (/restart)")
async def cmd_restart(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    owner = await is_owner_user(user_id)
    await state.clear()
    restart_text = await get_setting("restart_msg")
    await message.answer(restart_text, reply_markup=main_menu_kb(owner))
    await log_signal("RESTART", f"Session reset by {user_id}")


# ==================== TARIFLAR VA TO‘LOV (@pomirot) ====================
async def send_tariffs(message: Message, user: User | None) -> None:
    user_id = user.id if user else 0
    username = user.username if user else None
    await register_user(user_id, username)
    allowed, status_label = await has_active_access(user_id)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT code, title, stars_price, som_price, description FROM tariffs ORDER BY stars_price ASC"
        ) as cur:
            rows = await cur.fetchall()

    lines = [
        "💎 <b>REKLAMA TARIFLARI</b>",
        f"👤 Sizning holatingiz: <b>{html.escape(status_label)}</b> ({'Faol ✅' if allowed else 'Faol emas ❌'})",
        "━━━━━━━━━━━━━━━━━━━━━━",
    ]
    kb_rows = []
    for code, title, stars_p, som_p, desc in rows:
        lines.append(
            f"🔹 <b>{html.escape(title)}</b> (<code>{html.escape(code)}</code>)\n"
            f"   ⭐ <b>{stars_p} Stars</b>  yoki  💵 <b>{som_p:,} so‘m</b> (telefon raqamga)\n"
            f"   <i>{html.escape(desc)}</i>"
        )
        kb_rows.append(
            [InlineKeyboardButton(text=f"💎 {title} — {stars_p}⭐ / {som_p:,} so‘m", callback_data=f"pick_tariff:{code}")]
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(
        f"💳 To‘lov qilgach <b>{PAYMENT_CONTACT}</b> ga yozing — Owner sizning username/ID orqali tarifni faollashtiradi."
    )
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))


@router.message(Command("tariffs"))
@router.message(F.text == "💎 Tariflar")
async def cmd_tariffs(message: Message) -> None:
    await send_tariffs(message, message.from_user)


@router.callback_query(F.data.startswith("pick_tariff:"))
async def on_pick_tariff(callback: CallbackQuery) -> None:
    code = callback.data.split(":", 1)[1]
    await callback.answer()

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT code, title, stars_price, som_price, description, photo_file_id FROM tariffs WHERE code = ?",
            (code,),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        await callback.message.answer("⚠️ Tarif topilmadi.")
        return

    t_code, title, stars_p, som_p, desc, photo_id = row
    user = callback.from_user
    u_tag = f"@{user.username}" if user.username else f"ID: {user.id}"

    req_text = (
        f"Assalomu alaykum! Tarif olmoqchiman:\n"
        f"• Tarif: {title} ({t_code})\n"
        f"• Narx: {stars_p} Stars / {som_p:,} so‘m\n"
        f"• Mening profilim: {u_tag} (ID: {user.id})"
    )
    pm_url = f"https://t.me/{PAYMENT_CONTACT.lstrip('@')}?text={quote(req_text)}"

    caption = (
        f"💎 <b>{html.escape(title)}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 {html.escape(desc)}\n\n"
        f"💰 <b>To‘lov usullari:</b>\n"
        f"1️⃣ <b>Telegram Stars:</b> <code>{stars_p} Stars</code>\n"
        f"2️⃣ <b>Telefon raqamga (naqd/o‘tkazma):</b> <code>{som_p:,} so‘m</code>\n\n"
        f"📩 To‘lov qilgach <b>{PAYMENT_CONTACT}</b> ga yozing.\n"
        f"Sizning profilingiz: <code>{html.escape(u_tag)}</code>\n"
        f"Owner faollashtirgach darhol reklama tarqata olasiz!"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"📩 {PAYMENT_CONTACT} ga yozish", url=pm_url)],
            [InlineKeyboardButton(text="⬅️ Barcha tariflar", callback_data="back_tariffs")],
        ]
    )

    if photo_id:
        await callback.message.answer_photo(photo=photo_id, caption=caption, reply_markup=kb)
    else:
        await callback.message.answer(caption, reply_markup=kb)


@router.callback_query(F.data == "back_tariffs")
async def on_back_tariffs(callback: CallbackQuery) -> None:
    await callback.answer()
    await send_tariffs(callback.message, callback.from_user)


# ==================== REKLAMA YARATISH (/ad) ====================
@router.message(Command("ad"))
@router.message(F.text == "📢 Reklama berish")
async def start_ad_creation(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    username = message.from_user.username if message.from_user else None
    await register_user(user_id, username)

    allowed, status_label = await has_active_access(user_id)
    if not allowed and not await is_owner_user(user_id):
        await message.answer(
            "⛔ <b>Reklama berish uchun avval tarif faollashtirilishi kerak!</b>\n"
            f"Holatingiz: <b>{html.escape(status_label)}</b>\n\n"
            f"1️⃣ <b>💎 Tariflar</b> (<code>/tariffs</code>) tugmasini bosing\n"
            f"2️⃣ Tarif tanlang va <b>{PAYMENT_CONTACT}</b> ga yozing\n"
            f"3️⃣ Owner tarifni faollashtirgach <code>/ad</code> orqali reklama tarqating!"
        )
        return

    await state.update_data(ad_payload={}, ad_buttons=[])
    await state.set_state(AdFlow.waiting_content)
    await message.answer(
        "📝 <b>Yangi reklama yuboring!</b>\n\n"
        "Quyidagilardan birini yuborishingiz mumkin:\n"
        "• <b>Matn</b>\n"
        "• <b>Rasm</b>\n"
        "• <b>Video</b>\n"
        "• <b>Ovozli xabar (Voice)</b>"
    )


@router.message(AdFlow.waiting_content)
async def receive_ad_content(message: Message, state: FSMContext) -> None:
    payload: dict = {}
    if message.photo:
        payload = {
            "kind": "photo",
            "file_id": message.photo[-1].file_id,
            "text": message.caption or "",
        }
    elif message.video:
        payload = {
            "kind": "video",
            "file_id": message.video.file_id,
            "text": message.caption or "",
        }
    elif message.voice:
        payload = {
            "kind": "voice",
            "file_id": message.voice.file_id,
            "text": message.caption or "",
        }
    elif message.text:
        payload = {
            "kind": "text",
            "text": message.text,
        }
    else:
        await message.answer("⚠️ Faqat matn, rasm, video yoki ovozli xabar yuboring.")
        return

    await state.update_data(ad_payload=payload, ad_buttons=[])
    await state.set_state(AdFlow.waiting_ask_buttons)
    await message.answer(
        "🔘 <b>Pastdan tugma qo‘shishni xohlaysizmi?</b>",
        reply_markup=ask_buttons_kb(),
    )


@router.callback_query(AdFlow.waiting_ask_buttons, F.data.startswith("btn_ask:"))
async def on_ask_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    choice = callback.data.split(":", 1)[1]
    await callback.answer()
    if choice == "yes":
        await state.set_state(AdFlow.waiting_button_pair)
        await callback.message.edit_text(
            "🔗 Tugmani quyidagi formatda yuboring:\n"
            "<code>Matn - https://havola.uz</code>\n\n"
            "Masalan:\n"
            "<code>Kanalga o‘tish - https://t.me/telegram</code>"
        )
    else:
        await state.set_state(AdFlow.waiting_category)
        await callback.message.edit_text(
            "🏷 Qaysi kategoriyadagi guruhlarga yuborilsin?\n"
            "Masalan: <code>Barchasi</code>, <code>Taksi</code>, <code>Bozor</code>, <code>Umumiy</code>"
        )


@router.message(AdFlow.waiting_button_pair)
async def receive_button_pair(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if " - " not in raw:
        await message.answer(
            "⚠️ Format noto‘g‘ri! <code>Matn - https://havola.uz</code> ko‘rinishida yuboring."
        )
        return
    btn_text, btn_url = [part.strip() for part in raw.split(" - ", 1)]
    if not btn_text or not btn_url.startswith(("http://", "https://", "tg://")):
        await message.answer(
            "⚠️ Tugma matni va to‘g‘ri havola (<code>https://...</code>) kiriting."
        )
        return

    data = await state.get_data()
    buttons = data.get("ad_buttons", [])
    buttons.append({"text": btn_text, "url": btn_url})
    await state.update_data(ad_buttons=buttons)

    list_preview = "\n".join(
        f"• {html.escape(b['text'])} → {html.escape(b['url'])}" for b in buttons
    )
    await message.answer(
        f"✅ Tugma qo‘shildi ({len(buttons)} ta):\n{list_preview}\n\n"
        "Yana tugma qo‘shasizmi?",
        reply_markup=add_more_buttons_kb(),
    )


@router.callback_query(AdFlow.waiting_button_pair, F.data.startswith("btn_more:"))
async def on_more_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    action = callback.data.split(":", 1)[1]
    await callback.answer()
    if action == "add":
        await callback.message.edit_text(
            "🔗 Navbatdagi tugmani yuboring:\n<code>Matn - https://havola.uz</code>"
        )
    else:
        await state.set_state(AdFlow.waiting_category)
        await callback.message.edit_text(
            "🏷 Qaysi kategoriyadagi guruhlarga yuborilsin?\n"
            "Masalan: <code>Barchasi</code>, <code>Taksi</code>, <code>Bozor</code>, <code>Umumiy</code>"
        )


@router.message(AdFlow.waiting_category)
async def receive_category(message: Message, state: FSMContext) -> None:
    category = (message.text or "Barchasi").strip() or "Barchasi"
    await state.update_data(ad_category=category)
    await message.answer(
        f"📌 Kategoriya: <b>{html.escape(category)}</b>\n"
        "Tarqatish rejimini tanlang:",
        reply_markup=send_mode_kb(),
    )


@router.callback_query(F.data == "mode:now")
async def mode_send_now(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    user_id = callback.from_user.id
    allowed, _ = await has_active_access(user_id)
    if not allowed and not await is_owner_user(user_id):
        await callback.answer("Tarif faol emas!", show_alert=True)
        return

    await callback.answer("Tarqatish boshlandi...")
    data = await state.get_data()
    payload = data.get("ad_payload", {})
    payload["buttons"] = data.get("ad_buttons", [])
    category = data.get("ad_category", "Barchasi")
    owner = await is_owner_user(user_id)
    await state.clear()

    await callback.message.edit_text("⏳ Reklama guruhlarga navbat bilan tarqatilmoqda...")
    ok, fail, reach = await dispatch_ad(bot, user_id, payload, category)
    await callback.message.answer(
        f"✅ <b>Tarqatish yakunlandi!</b>\n"
        f"• Yuborildi: <b>{ok}</b> ta guruh\n"
        f"• Xato/Blok: <b>{fail}</b> ta guruh\n"
        f"• Taxminiy qamrov: <b>{reach}</b> a’zo",
        reply_markup=main_menu_kb(owner),
    )


@router.callback_query(F.data == "mode:schedule")
async def mode_schedule(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(AdFlow.waiting_schedule)
    await callback.message.edit_text(
        "⏰ Vaqtni <code>YYYY-MM-DD HH:MM</code> formatida kiriting.\n"
        "Masalan: <code>2026-12-01 20:00</code>"
    )


@router.message(AdFlow.waiting_schedule)
async def save_schedule(message: Message, state: FSMContext) -> None:
    raw_dt = (message.text or "").strip()
    try:
        datetime.strptime(raw_dt, "%Y-%m-%d %H:%M")
    except ValueError:
        await message.answer("⚠️ Format xato! <code>YYYY-MM-DD HH:MM</code> yozing.")
        return

    data = await state.get_data()
    payload = data.get("ad_payload", {})
    payload["buttons"] = data.get("ad_buttons", [])
    category = data.get("ad_category", "Barchasi")
    user_id = message.from_user.id if message.from_user else 0

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO scheduled_ads (user_id, payload_json, category, run_at, loop_minutes, status) "
            "VALUES (?, ?, ?, ?, 0, 'pending')",
            (user_id, json.dumps(payload), category, raw_dt),
        )
        await db.commit()

    owner = await is_owner_user(user_id)
    await state.clear()
    await message.answer(
        f"✅ Reklama <b>{html.escape(raw_dt)}</b> ga rejalashtirildi ({html.escape(category)}).",
        reply_markup=main_menu_kb(owner),
    )


@router.callback_query(F.data == "mode:loop")
async def mode_loop(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(AdFlow.waiting_loop_minutes)
    await callback.message.edit_text(
        "🔁 Takrorlash intervalini daqiqalarda kiriting (masalan: <code>60</code> yoki <code>180</code>):"
    )


@router.message(AdFlow.waiting_loop_minutes)
async def save_loop(message: Message, state: FSMContext) -> None:
    txt = (message.text or "").strip()
    if not txt.isdigit() or int(txt) < 1:
        await message.answer("⚠️ Musbat butun son kiriting (daqiqa).")
        return
    mins = int(txt)
    run_at = (datetime.now() + timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M")
    data = await state.get_data()
    payload = data.get("ad_payload", {})
    payload["buttons"] = data.get("ad_buttons", [])
    category = data.get("ad_category", "Barchasi")
    user_id = message.from_user.id if message.from_user else 0

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO scheduled_ads (user_id, payload_json, category, run_at, loop_minutes, status) "
            "VALUES (?, ?, ?, ?, ?, 'pending')",
            (user_id, json.dumps(payload), category, run_at, mins),
        )
        await db.commit()

    owner = await is_owner_user(user_id)
    await state.clear()
    await message.answer(
        f"✅ Avto-reklama har <b>{mins}</b> daqiqada yuboriladigan qilib saqlandi!",
        reply_markup=main_menu_kb(owner),
    )


@router.callback_query(F.data == "mode:save_tpl")
async def save_template_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Shablon saqlandi")
    data = await state.get_data()
    payload = data.get("ad_payload", {})
    payload["buttons"] = data.get("ad_buttons", [])
    title = (payload.get("text") or payload.get("kind") or "Shablon")[:30]

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO templates (user_id, title, payload_json) VALUES (?, ?, ?)",
            (callback.from_user.id, title, json.dumps(payload)),
        )
        await db.commit()
    await callback.message.edit_text(
        f"💾 Shablon saqlandi: <b>{html.escape(title)}</b>\nKo‘rish uchun: <code>/templates</code>"
    )


@router.message(Command("templates"))
@router.message(F.text == "📁 Shablonlar")
async def list_templates(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, title FROM templates WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
    if not rows:
        await message.answer("📁 Sizda hali shablonlar yo‘q. <code>/ad</code> orqali yaratib saqlashingiz mumkin.")
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🚀 {t_title[:40]}", callback_data=f"run_tpl:{t_id}")]
            for t_id, t_title in rows
        ]
    )
    await message.answer("📁 <b>Saqlangan shablonlar:</b>", reply_markup=kb)


@router.callback_query(F.data.startswith("run_tpl:"))
async def run_template_cb(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    allowed, _ = await has_active_access(user_id)
    if not allowed and not await is_owner_user(user_id):
        await callback.answer("Avval tarif faollashtiring!", show_alert=True)
        return

    tpl_id = int(callback.data.split(":", 1)[1])
    await callback.answer("Shablon yuborilmoqda...")
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT payload_json FROM templates WHERE id = ? AND user_id = ?",
            (tpl_id, user_id),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        await callback.message.answer("⚠️ Shablon topilmadi.")
        return
    payload = json.loads(row[0])
    ok, fail, reach = await dispatch_ad(bot, user_id, payload, "Barchasi")
    await callback.message.answer(
        f"✅ Shablon tarqatildi: <b>{ok}</b> muvaffaqiyatli, <b>{fail}</b> xato, qamrov: <b>{reach}</b>."
    )


# ==================== OCHIQ ADMIN PANEL (LOGIN/PAROLSIZ) ====================
async def render_admin_panel(bot: Bot) -> str:
    t0 = time.perf_counter()
    await bot.get_me()
    ping_ms = round((time.perf_counter() - t0) * 1000, 1)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*), COALESCE(SUM(member_count), 0) FROM groups_chat WHERE is_active = 1") as c1:
            active_groups, total_reach = await c1.fetchone()
        async with db.execute("SELECT COUNT(*) FROM users") as c2:
            (users_count,) = await c2.fetchone()
        async with db.execute("SELECT COUNT(*) FROM scheduled_ads WHERE status = 'pending'") as c3:
            (pending_ads,) = await c3.fetchone()
        async with db.execute("SELECT category, COUNT(*) FROM groups_chat WHERE is_active = 1 GROUP BY category") as c4:
            cats = await c4.fetchall()

    sent_ads = await get_setting("total_sent_ads")
    deliv = await get_setting("total_delivered_groups")
    failed = await get_setting("total_failed_groups")
    anti_flood = await get_setting("anti_flood_sec")
    auto_del = await get_setting("auto_delete_hours")
    auto_pin = await get_setting("auto_pin")
    last_sig = await get_setting("last_signal_status")

    cat_text = (
        ", ".join(f"{html.escape(str(name))}: {cnt}" for name, cnt in cats)
        if cats
        else "Hali guruh yo‘q"
    )

    return (
        "📊 <b>ADMIN PANEL (Ochiq rejim - Login/Parolsiz)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📡 <b>Signal / Ping:</b> <code>{ping_ms} ms</code> (ONLINE)\n"
        f"👥 <b>Foydalanuvchilar:</b> <b>{users_count}</b>\n"
        f"💬 <b>Faol guruhlar:</b> <b>{active_groups}</b> (~<b>{total_reach}</b> a’zo)\n"
        f"🏷 <b>Kategoriyalar:</b> {cat_text}\n"
        f"📢 <b>Jami yuborilgan reklamalar:</b> <b>{sent_ads}</b>\n"
        f"✅ <b>Muvaffaqiyatli / ❌ Xato:</b> <b>{deliv}</b> / <b>{failed}</b>\n"
        f"⏳ <b>Navbatdagi/Rejali reklamalar:</b> <b>{pending_ads}</b>\n"
        f"🛡 <b>Anti-Flood:</b> <code>{html.escape(anti_flood)}s</code> | 🗑 <b>Auto-Delete:</b> <code>{html.escape(auto_del)}h</code> | 📌 <b>Auto-Pin:</b> <code>{html.escape(auto_pin)}</code>\n"
        f"📶 <b>So‘nggi signal:</b> <code>{html.escape(last_sig)}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Buyruqlar: <code>/stats</code> • <code>/ping</code> • <code>/tariffs</code> • <code>/ad</code> • <code>/owner</code>"
    )


@router.message(Command("admin"))
@router.message(Command("stats"))
@router.message(Command("ping"))
@router.message(F.text == "📊 Admin Panel")
async def open_admin_panel(message: Message, bot: Bot) -> None:
    text = await render_admin_panel(bot)
    await message.answer(text)


# ==================== OWNER PANEL ====================
def owner_panel_text(
    anti_flood: str,
    auto_del: str,
    auto_pin: str,
    sponsor: str,
    start_msg: str,
    restart_msg: str,
    tariffs_rows: list,
) -> str:
    t_lines = []
    for code, title, stars_p, som_p, credits, vip_days, photo_id in tariffs_rows:
        p_flag = "🖼 rasm bor" if photo_id else "🖼 rasmsiz"
        v_flag = f", {vip_days}d VIP" if vip_days else ""
        t_lines.append(
            f"• <code>{html.escape(code)}</code>: <b>{html.escape(title)}</b> — {stars_p}⭐ / {som_p:,} so‘m ({credits} kr{v_flag}, {p_flag})"
        )

    return (
        "👑 <b>OWNER PANEL (To‘liq boshqaruv)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "👤 <b>Foydalanuvchini faollashtirish:</b>\n"
        "• <code>/activate @username 40</code> (40 ta reklama krediti)\n"
        "• <code>/activate @username 0 7</code> (7 kunlik VIP)\n"
        "• <code>/deactivate @username</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💎 <b>Tariflarni boshqarish:</b>\n"
        + "\n".join(t_lines)
        + "\n• Matn: <code>/settariff_text start Yangi matn</code>\n"
        "• Narx: <code>/settariff_price start 40 11000</code>\n"
        "• Rasm: <code>/settariff_photo start</code> (keyin rasm yuboring)\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🛡 Anti-Flood: <code>{html.escape(anti_flood)}s</code> → <code>/antiflood 2</code>\n"
        f"🗑 Auto-Delete: <code>{html.escape(auto_del)}h</code> → <code>/autodelete 12</code>\n"
        f"📌 Auto-Pin: <code>{html.escape(auto_pin)}</code> → <code>/autopin on</code>\n"
        f"📣 Sponsor: <code>{html.escape(sponsor or 'Yo‘q')}</code> → <code>/sponsor @kanal</code>\n"
        f"🏷 Kategoriya → <code>/category -100123456789 Taksi</code>\n"
        f"📶 Signallar → <code>/signals</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🟢 <b>/start:</b> <code>{html.escape(start_msg[:120])}</code> → <code>/setstart ...</code>\n"
        f"♻️ <b>/restart:</b> <code>{html.escape(restart_msg[:120])}</code> → <code>/setrestart ...</code>\n"
        "Chiqish: <code>/logout</code>"
    )


async def send_owner_dashboard(message: Message) -> None:
    anti_flood = await get_setting("anti_flood_sec")
    auto_del = await get_setting("auto_delete_hours")
    auto_pin = await get_setting("auto_pin")
    sponsor = await get_setting("sponsor_channel")
    start_msg = await get_setting("start_msg")
    restart_msg = await get_setting("restart_msg")

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT code, title, stars_price, som_price, ad_credits, vip_days, photo_file_id FROM tariffs ORDER BY stars_price ASC"
        ) as cur:
            tariffs_rows = await cur.fetchall()

    await message.answer(
        owner_panel_text(anti_flood, auto_del, auto_pin, sponsor, start_msg, restart_msg, tariffs_rows),
        reply_markup=main_menu_kb(is_owner=True),
    )


@router.message(Command("owner"))
@router.message(F.text == "👑 Owner Panel")
async def cmd_owner_entry(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if await is_owner_user(user_id):
        await send_owner_dashboard(message)
        return
    await state.set_state(OwnerAuth.waiting_login)
    await message.answer("🔐 <b>Owner Panel</b>ga kirish uchun <b>login</b>ni kiriting:")


@router.message(OwnerAuth.waiting_login)
async def owner_check_login(message: Message, state: FSMContext) -> None:
    login = (message.text or "").strip()
    user_id = message.from_user.id if message.from_user else 0
    if login != OWNER_LOGIN:
        await log_signal("AUTH_FAIL", f"Wrong login by {user_id}")
        await message.answer("❌ Login noto‘g‘ri! Qayta kiriting:")
        return
    await state.update_data(temp_login=login)
    await state.set_state(OwnerAuth.waiting_password)
    await message.answer("🔑 Endi <b>parol</b>ni kiriting:")


@router.message(OwnerAuth.waiting_password)
async def owner_check_password(message: Message, state: FSMContext) -> None:
    password = (message.text or "").strip()
    user_id = message.from_user.id if message.from_user else 0
    try:
        await message.delete()
    except Exception:
        pass

    if password != OWNER_PASSWORD:
        await log_signal("AUTH_FAIL", f"Wrong password by {user_id}")
        await message.answer("❌ Parol noto‘g‘ri! Qayta kiriting:")
        return

    await state.clear()
    await set_owner_session(user_id, True)
    await log_signal("OWNER_LOGIN", f"Owner authenticated: {user_id}")
    await message.answer("✅ Xush kelibsiz, <b>Owner</b>! Sessiya faollashtirildi.")
    await send_owner_dashboard(message)


@router.message(Command("logout"))
@router.message(F.text == "🔓 Owner Chiqish (/logout)")
async def owner_logout(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    await set_owner_session(user_id, False)
    await message.answer("🔒 Owner sessiyasi yopildi.", reply_markup=main_menu_kb(is_owner=False))


async def require_owner(message: Message, state: FSMContext) -> bool:
    user_id = message.from_user.id if message.from_user else 0
    if not await is_owner_user(user_id):
        await message.answer("⛔ Bu buyruq faqat <b>Owner Panel</b> uchun. <code>/owner</code> orqali kiring.")
        return False
    return True


@router.message(Command("activate"))
async def cmd_activate_user(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split()
    if len(parts) < 3:
        await message.answer(
            "Ishlatish:\n"
            "<code>/activate @username 40</code> — 40 ta reklama krediti berish\n"
            "<code>/activate @username 0 7</code> — 7 kunlik VIP berish"
        )
        return

    target_raw = parts[1].strip()
    if not parts[2].isdigit():
        await message.answer("⚠️ Kredit soni butun son bo‘lishi kerak (masalan: <code>40</code>).")
        return
    add_credits = int(parts[2])
    vip_days = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0

    async with aiosqlite.connect(DB_PATH) as db:
        if target_raw.lstrip("-").isdigit():
            uid = int(target_raw)
            await db.execute(
                "INSERT OR IGNORE INTO users (user_id, username, ad_credits, vip_until, joined_at) VALUES (?, '', 0, '', ?)",
                (uid, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            async with db.execute("SELECT user_id, username, ad_credits, vip_until FROM users WHERE user_id = ?", (uid,)) as cur:
                row = await cur.fetchone()
        else:
            uname = target_raw.lstrip("@").lower()
            async with db.execute("SELECT user_id, username, ad_credits, vip_until FROM users WHERE LOWER(username) = ?", (uname,)) as cur:
                row = await cur.fetchone()

        if not row:
            await message.answer(
                f"⚠️ <code>{html.escape(target_raw)}</code> bazada topilmadi. Foydalanuvchi avval botga <code>/start</code> bosgan bo‘lishi kerak (yoki uning raqamli ID sini kiriting)."
            )
            return

        uid, uname, cur_credits, cur_vip = row
        new_credits = int(cur_credits or 0) + add_credits
        new_vip_iso = cur_vip or ""
        if vip_days > 0:
            base_dt = datetime.now()
            if cur_vip:
                try:
                    parsed = datetime.fromisoformat(cur_vip)
                    if parsed > base_dt:
                        base_dt = parsed
                except ValueError:
                    pass
            new_vip_iso = (base_dt + timedelta(days=vip_days)).isoformat()

        await db.execute(
            "UPDATE users SET ad_credits = ?, vip_until = ? WHERE user_id = ?",
            (new_credits, new_vip_iso, uid),
        )
        await db.commit()

    await log_signal("ACTIVATE", f"User={uid} (@{uname}) +{add_credits}cr +{vip_days}d VIP")
    await message.answer(
        f"✅ Foydalanuvchi faollashtirildi!\n"
        f"• User: <code>@{html.escape(uname or str(uid))}</code> (ID: <code>{uid}</code>)\n"
        f"• Jami kreditlar: <b>{new_credits}</b>\n"
        f"• VIP muddat: <b>{html.escape(new_vip_iso[:16] or 'Yo‘q')}</b>"
    )
    try:
        await bot.send_message(
            chat_id=uid,
            text=(
                "🎉 <b>Tabriklaymiz! To‘lovingiz tasdiqlandi va tarifingiz faollashtirildi!</b>\n"
                f"• Qo‘shilgan kredit: <b>+{add_credits}</b> (jami: <b>{new_credits}</b>)\n"
                + (f"• VIP muddat: <b>{vip_days} kun</b>\n" if vip_days > 0 else "")
                + "Endi <b>📢 Reklama berish</b> (<code>/ad</code>) tugmasini bosib guruhlarga reklama tarqatishingiz mumkin!"
            ),
        )
    except Exception:
        pass


@router.message(Command("deactivate"))
async def cmd_deactivate_user(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Ishlatish: <code>/deactivate @username</code>")
        return
    target_raw = parts[1].strip()
    async with aiosqlite.connect(DB_PATH) as db:
        if target_raw.lstrip("-").isdigit():
            await db.execute(
                "UPDATE users SET ad_credits = 0, vip_until = '' WHERE user_id = ?",
                (int(target_raw),),
            )
        else:
            await db.execute(
                "UPDATE users SET ad_credits = 0, vip_until = '' WHERE LOWER(username) = ?",
                (target_raw.lstrip("@").lower(),),
            )
        await db.commit()
    await message.answer(f"🔒 <code>{html.escape(target_raw)}</code> tariflari bekor qilindi.")


@router.message(Command("settariff_text"))
async def cmd_settariff_text(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Ishlatish: <code>/settariff_text start Yangi tarif tavsifi</code>")
        return
    code = parts[1].strip().lower()
    desc = parts[2].strip()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("UPDATE tariffs SET description = ? WHERE code = ?", (desc, code))
        await db.commit()
    if cur.rowcount == 0:
        await message.answer("⚠️ Bunday tarif kodi topilmadi (<code>start</code>, <code>pro</code>, <code>vip</code>).")
        return
    await message.answer(f"✅ <code>{html.escape(code)}</code> tarif matni yangilandi!")


@router.message(Command("settariff_price"))
async def cmd_settariff_price(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split()
    if len(parts) < 4 or not parts[2].isdigit() or not parts[3].isdigit():
        await message.answer("Ishlatish: <code>/settariff_price start 40 11000</code>")
        return
    code = parts[1].strip().lower()
    stars_p = int(parts[2])
    som_p = int(parts[3])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE tariffs SET stars_price = ?, som_price = ? WHERE code = ?",
            (stars_p, som_p, code),
        )
        await db.commit()
    if cur.rowcount == 0:
        await message.answer("⚠️ Bunday tarif kodi topilmadi.")
        return
    await message.answer(f"✅ <code>{html.escape(code)}</code> narxi: <b>{stars_p}⭐</b> / <b>{som_p:,} so‘m</b>.")


@router.message(Command("settariff_photo"))
async def cmd_settariff_photo(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Ishlatish: <code>/settariff_photo start</code> (keyin rasm yuboring)")
        return
    code = parts[1].strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM tariffs WHERE code = ?", (code,)) as cur:
            if not await cur.fetchone():
                await message.answer("⚠️ Bunday tarif kodi topilmadi (<code>start</code>, <code>pro</code>, <code>vip</code>).")
                return
    await state.set_state(OwnerSettings.waiting_tariff_photo_code)
    await state.update_data(target_tariff_code=code)
    await message.answer(f"🖼 Endi <code>{html.escape(code)}</code> tarifi uchun rasm yuboring:")


@router.message(OwnerSettings.waiting_tariff_photo_code, F.photo)
async def save_tariff_photo(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    code = data.get("target_tariff_code", "start")
    file_id = message.photo[-1].file_id
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tariffs SET photo_file_id = ? WHERE code = ?", (file_id, code))
        await db.commit()
    await state.set_state(None)
    await message.answer(f"✅ <code>{html.escape(code)}</code> tarifi rasmi saqlandi!")


@router.message(Command("setstart"))
async def cmd_setstart(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await state.set_state(OwnerSettings.waiting_start_msg)
        await message.answer("✍️ Yangi <code>/start</code> xabar matnini yuboring:")
        return
    await set_setting("start_msg", html.escape(parts[1].strip()))
    await message.answer("✅ <code>/start</code> xabari yangilandi!")


@router.message(OwnerSettings.waiting_start_msg)
async def save_start_msg(message: Message, state: FSMContext) -> None:
    await set_setting("start_msg", html.escape((message.text or "").strip()))
    await state.set_state(None)
    await message.answer("✅ <code>/start</code> xabari saqlandi!")


@router.message(Command("setrestart"))
async def cmd_setrestart(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await state.set_state(OwnerSettings.waiting_restart_msg)
        await message.answer("✍️ Yangi <code>/restart</code> xabar matnini yuboring:")
        return
    await set_setting("restart_msg", html.escape(parts[1].strip()))
    await message.answer("✅ <code>/restart</code> xabari yangilandi!")


@router.message(OwnerSettings.waiting_restart_msg)
async def save_restart_msg(message: Message, state: FSMContext) -> None:
    await set_setting("restart_msg", html.escape((message.text or "").strip()))
    await state.set_state(None)
    await message.answer("✅ <code>/restart</code> xabari saqlandi!")


@router.message(Command("antiflood"))
async def cmd_antiflood(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Ishlatish: <code>/antiflood 1.5</code>")
        return
    try:
        val = max(0.2, float(parts[1].strip()))
    except ValueError:
        await message.answer("⚠️ Son kiriting, masalan: <code>/antiflood 2</code>")
        return
    await set_setting("anti_flood_sec", str(val))
    await message.answer(f"🛡 Anti-Flood kechikishi <b>{val}s</b> qilib o‘rnatildi.")


@router.message(Command("autodelete"))
async def cmd_autodelete(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Ishlatish: <code>/autodelete 24</code> (0 = o‘chirmaslik)")
        return
    await set_setting("auto_delete_hours", parts[1].strip())
    await message.answer(f"🗑 Auto-Delete <b>{parts[1].strip()} soat</b> qilib sozlandi.")


@router.message(Command("autopin"))
async def cmd_autopin(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    val = parts[1].strip().lower() if len(parts) > 1 else ""
    if val not in ("on", "off"):
        await message.answer("Ishlatish: <code>/autopin on</code> yoki <code>/autopin off</code>")
        return
    await set_setting("auto_pin", val)
    await message.answer(f"📌 Auto-Pin holati: <b>{val}</b>")


@router.message(Command("sponsor"))
async def cmd_sponsor(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=1)
    ch = parts[1].strip() if len(parts) > 1 else ""
    await set_setting("sponsor_channel", ch)
    await message.answer(f"📣 Majburiy a’zolik kanali: <code>{html.escape(ch or 'O‘chirildi')}</code>")


@router.message(Command("category"))
async def cmd_category(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Ishlatish: <code>/category -100123456789 Taksi</code>")
        return
    try:
        chat_id = int(parts[1].strip())
    except ValueError:
        await message.answer("⚠️ Noto‘g‘ri chat_id.")
        return
    cat_name = parts[2].strip()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE groups_chat SET category = ? WHERE chat_id = ?", (cat_name, chat_id))
        await db.commit()
    await message.answer(f"🏷 Guruh <code>{chat_id}</code> kategoriyasi <b>{html.escape(cat_name)}</b> ga o‘zgartirildi.")


@router.message(Command("signals"))
async def cmd_signals(message: Message, state: FSMContext) -> None:
    if not await require_owner(message, state):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT level, message, created_at FROM signals_log ORDER BY id DESC LIMIT 12"
        ) as cur:
            rows = await cur.fetchall()
    if not rows:
        await message.answer("📶 Signallar jurnali bo‘sh.")
        return
    lines = [
        f"• [<code>{html.escape(str(lvl))}</code>] {html.escape(str(msg))} <i>({html.escape(str(dt))})</i>"
        for lvl, msg, dt in rows
    ]
    await message.answer("📶 <b>Oxirgi 12 ta signal:</b>\n" + "\n".join(lines))


# ==================== FON REJALASHTIRUVCHI (SCHEDULER / LOOP) ====================
async def scheduler_worker(bot: Bot) -> None:
    while True:
        try:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            async with aiosqlite.connect(DB_PATH) as db:
                async with db.execute(
                    "SELECT id, user_id, payload_json, category, loop_minutes "
                    "FROM scheduled_ads WHERE status = 'pending' AND run_at <= ?",
                    (now_str,),
                ) as cur:
                    due_rows = await cur.fetchall()

            for ad_id, user_id, payload_json, category, loop_minutes in due_rows:
                payload = json.loads(payload_json)
                await dispatch_ad(bot, user_id, payload, category)

                async with aiosqlite.connect(DB_PATH) as db:
                    if loop_minutes and int(loop_minutes) > 0:
                        next_run = (datetime.now() + timedelta(minutes=int(loop_minutes))).strftime("%Y-%m-%d %H:%M")
                        await db.execute(
                            "UPDATE scheduled_ads SET run_at = ? WHERE id = ?",
                            (next_run, ad_id),
                        )
                    else:
                        await db.execute(
                            "UPDATE scheduled_ads SET status = 'done' WHERE id = ?",
                            (ad_id,),
                        )
                    await db.commit()
        except Exception as exc:
            logging.exception("Scheduler xatosi")
            try:
                await log_signal("SCHEDULER_ERR", str(exc))
            except Exception:
                pass

        await asyncio.sleep(20)


# ==================== RENDER UCHUN VEB-SERVER (Free Web Service) ====================
async def start_web_server() -> None:
    async def health(request: web.Request) -> web.Response:
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info("Veb-server %s portda ishga tushdi", port)


# ==================== ISHGA TUSHIRISH ====================
async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN muhit o‘zgaruvchisida (Environment Variables) ko‘rsatilmagan!")

    await init_db()
    await start_web_server()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)
    scheduler_task = asyncio.create_task(scheduler_worker(bot))
    await log_signal("BOOT", "Bot ishga tushdi")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler_task.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
