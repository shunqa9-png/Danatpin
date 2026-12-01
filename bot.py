import os
import asyncio
import aiosqlite
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
)
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from database import DB_PATH, get_setting, set_setting

BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_ID = int(os.getenv("ADMIN_ID", "123456789"))  # O'zingizning Telegram ID raqamingiz
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://your-app.onrender.com")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)


class AdminStates(StatesGroup):
    add_game_name = State()
    add_game_photo = State()
    add_pkg_game = State()
    add_pkg_title = State()
    add_pkg_price = State()
    add_pkg_cost = State()
    add_pkg_icon = State()
    add_banner_photo = State()
    set_card_icon = State()
    set_atm_icon = State()
    add_promo_code = State()
    add_promo_type = State()
    add_promo_val = State()
    set_api_balance = State()
    set_api_key = State()
    add_user_balance = State()


def admin_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="🎮 O'yin qo'shish")],
            [KeyboardButton(text="💎 Paket qo'shish"), KeyboardButton(text="🖼 Banner (3 ta rasm)")],
            [KeyboardButton(text="💳 To'lov rasmlari"), KeyboardButton(text="🎁 Promokodlar")],
            [KeyboardButton(text="🔌 API va Balans"), KeyboardButton(text="💰 Userga pul berish")],
            [KeyboardButton(text="🧾 Kutilayotgan cheklar")]
        ],
        resize_keyboard=True
    )


@router.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user
    args = message.text.split()
    ref_id = None
    if len(args) > 1 and args[1].isdigit():
        potential_ref = int(args[1])
        if potential_ref != user.id:
            ref_id = potential_ref

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id FROM users WHERE user_id = ?", (user.id,))
        exists = await cur.fetchone()
        if not exists:
            await db.execute(
                """INSERT INTO users (user_id, full_name, username, balance, referred_by, created_at, last_active)
                   VALUES (?, ?, ?, 0, ?, ?, ?)""",
                (user.id, user.full_name, user.username or "", ref_id, now, now)
            )
            if ref_id:
                bonus = float(await get_setting("referral_bonus", "300"))
                await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (bonus, ref_id))
                await db.execute(
                    """INSERT INTO transactions (user_id, type, title, amount, status, created_at)
                       VALUES (?, 'referral', ?, ?, 'approved', ?)""",
                    (ref_id, f"Do'st taklifi ({user.full_name})", bonus, now)
                )
                try:
                    await bot.send_message(ref_id, f"🎉 Yangi do'stingiz botga kirdi! Balansingizga +{int(bonus)} so'm qo'shildi.")
                except Exception:
                    pass
        else:
            await db.execute(
                "UPDATE users SET full_name = ?, username = ?, last_active = ? WHERE user_id = ?",
                (user.full_name, user.username or "", now, user.id)
            )
        await db.commit()

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Donat Pin'ni ochish", web_app=WebAppInfo(url=WEBAPP_URL))],
        [InlineKeyboardButton(text="🆘 Yordam markazi (@x7fan)", url="https://t.me/x7fan")]
    ])
    await message.answer(
        f"👋 Salom, <b>{user.full_name}</b>!\n\n"
        f"<b>Donat Pin</b> — o'yinlar uchun eng tez va arzon donat xizmati.\n"
        f"Ilovani ochish uchun quyidagi tugmani bosing:",
        parse_mode="HTML",
        reply_markup=kb
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("🛠 <b>Donat Pin Admin Paneli</b>", parse_mode="HTML", reply_markup=admin_kb())


# 1. STATISTIKA
@router.message(F.text == "📊 Statistika")
async def stats_handler(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    now = datetime.now()
    day_ago = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    month_ago = (now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*), SUM(balance) FROM users")
        total_users, total_user_bal = await cur.fetchone()

        cur = await db.execute("SELECT COUNT(*) FROM users WHERE last_active >= ?", (day_ago,))
        active_today = (await cur.fetchone())[0]

        async def get_sales(since):
            c = await db.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0), COALESCE(SUM(cost_usd), 0) FROM transactions WHERE type='order' AND status='approved' AND created_at >= ?",
                (since,)
            )
            return await c.fetchone()

        d_cnt, d_sum, d_cost = await get_sales(day_ago)
        w_cnt, w_sum, w_cost = await get_sales(week_ago)
        m_cnt, m_sum, m_cost = await get_sales(month_ago)

        cur = await db.execute("SELECT full_name, username, last_active FROM users ORDER BY last_active DESC LIMIT 5")
        recent_users = await cur.fetchall()

    api_bal = await get_setting("api_balance_usd", "0")
    usd_rate = 12800  # Taxminiy kurs hisob-kitob uchun
    d_profit = d_sum - (d_cost * usd_rate)
    m_profit = m_sum - (m_cost * usd_rate)

    recent_txt = "\n".join([f"• {u[0]} (@{u[1] or 'yoq'}) — {u[2]}" for u in recent_users])

    text = (
        f"📊 <b>DONAT PIN STATISTIKA</b>\n\n"
        f"👥 Jami foydalanuvchilar: <b>{total_users} ta</b> (Bugun faol: {active_today})\n"
        f"💼 Userlar balansidagi pul: <b>{int(total_user_bal or 0):,} so'm</b>\n"
        f"🔌 API Balans: <b>${api_bal}</b>\n\n"
        f"📅 <b>Bugungi savdo:</b> {d_cnt} ta | {int(d_sum):,} so'm (Sof foyda: ~{int(d_profit):,} so'm)\n"
        f"📆 <b>Haftalik savdo:</b> {w_cnt} ta | {int(w_sum):,} so'm\n"
        f"🗓 <b>Oylik savdo:</b> {m_cnt} ta | {int(m_sum):,} so'm (Sof foyda: ~{int(m_profit):,} so'm)\n\n"
        f"🕒 <b>Oxirgi kirganlar:</b>\n{recent_txt}"
    )
    await message.answer(text, parse_mode="HTML")


# 2. O'YIN QO'SHISH
@router.message(F.text == "🎮 O'yin qo'shish")
async def add_game_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.set_state(AdminStates.add_game_name)
    await message.answer("🎮 Yangi o'yin nomini yozing (masalan: <code>PUBG Mobile</code>):", parse_mode="HTML")


@router.message(AdminStates.add_game_name)
async def add_game_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(AdminStates.add_game_photo)
    await message.answer("🖼 Endi o'yin uchun rasm (avatar) yuboring:")


@router.message(AdminStates.add_game_photo, F.photo)
async def add_game_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    file_id = message.photo[-1].file_id
    photo_url = f"/api/tg_file/{file_id}"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO games (name, image_url) VALUES (?, ?)", (data["name"], photo_url))
        await db.commit()
    await state.clear()
    await message.answer(f"✅ <b>{data['name']}</b> o'yini qo'shildi! Endi unga 💎 Paket qo'shing.", parse_mode="HTML")


# 3. PAKET QO'SHISH (PNG IKONKA BILAN)
@router.message(F.text == "💎 Paket qo'shish")
async def add_pkg_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id, name FROM games")
        games = await cur.fetchall()
    if not games:
        await message.answer("❌ Avval o'yin qo'shing!")
        return
    txt = "Qaysi o'yinga paket qo'shasiz? ID raqamini yozing:\n\n" + "\n".join([f"<b>{g[0]}</b> — {g[1]}" for g in games])
    await state.set_state(AdminStates.add_pkg_game)
    await message.answer(txt, parse_mode="HTML")


@router.message(AdminStates.add_pkg_game)
async def add_pkg_game(message: Message, state: FSMContext):
    await state.update_data(game_id=int(message.text))
    await state.set_state(AdminStates.add_pkg_title)
    await message.answer("💎 Paket nomini yozing (masalan: <code>60 UC</code>):")


@router.message(AdminStates.add_pkg_title)
async def add_pkg_title(message: Message, state: FSMContext):
    await state.update_data(title=message.text)
    await state.set_state(AdminStates.add_pkg_price)
    await message.answer("💵 Sotilish narxini so'mda yozing (masalan: <code>12000</code>):")


@router.message(AdminStates.add_pkg_price)
async def add_pkg_price(message: Message, state: FSMContext):
    await state.update_data(price=float(message.text))
    await state.set_state(AdminStates.add_pkg_cost)
    await message.answer("🔌 API tannarxini ($) yozing (masalan: <code>0.85</code>):")


@router.message(AdminStates.add_pkg_cost)
async def add_pkg_cost(message: Message, state: FSMContext):
    await state.update_data(cost_usd=float(message.text))
    await state.set_state(AdminStates.add_pkg_icon)
    await message.answer("🖼 Paket uchun <b>PNG ikonka</b> (UC/Olmos rasmi) yuboring (fayl yoki rasm ko'rinishida):", parse_mode="HTML")


@router.message(AdminStates.add_pkg_icon, F.photo | F.document)
async def add_pkg_icon(message: Message, state: FSMContext):
    data = await state.get_data()
    file_id = message.document.file_id if message.document else message.photo[-1].file_id
    icon_url = f"/api/tg_file/{file_id}"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO packages (game_id, title, price, cost_usd, icon_url) VALUES (?, ?, ?, ?, ?)",
            (data["game_id"], data["title"], data["price"], data["cost_usd"], icon_url)
        )
        await db.commit()
    await state.clear()
    await message.answer(f"✅ Paket <b>{data['title']}</b> muvaffaqiyatli qo'shildi!", parse_mode="HTML")


# 4. BANNER (3 TA RASM)
@router.message(F.text == "🖼 Banner (3 ta rasm)")
async def banner_menu(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.set_state(AdminStates.add_banner_photo)
    await message.answer("🖼 Reklama banneri uchun rasm yuboring (eng oxirgi 3 ta rasm avtomatik aylanadi):")


@router.message(AdminStates.add_banner_photo, F.photo)
async def save_banner_photo(message: Message, state: FSMContext):
    file_id = message.photo[-1].file_id
    url = f"/api/tg_file/{file_id}"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO banners (image_url) VALUES (?)", (url,))
        await db.execute("DELETE FROM banners WHERE id NOT IN (SELECT id FROM banners ORDER BY id DESC LIMIT 3)")
        await db.commit()
    await state.clear()
    await message.answer("✅ Banner rasmi saqlandi! Mini Appda har 3 soniyada almashadi.")


# 5. TO'LOV USULLARI RASMLARI (KARTA / BANKOMAT)
@router.message(F.text == "💳 To'lov rasmlari")
async def pay_icons_menu(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Karta orqali rasmini qo'yish", callback_data="icon_card")],
        [InlineKeyboardButton(text="🏧 Bankomat orqali rasmini qo'yish", callback_data="icon_atm")]
    ])
    await message.answer("Qaysi to'lov usuliga rasm o'rnatasiz?", reply_markup=kb)


@router.callback_query(F.data.in_({"icon_card", "icon_atm"}))
async def ask_pay_icon(call: CallbackQuery, state: FSMContext):
    if call.data == "icon_card":
        await state.set_state(AdminStates.set_card_icon)
        await call.message.answer("💳 Karta orqali to'ldirish tugmasi uchun rasm yuboring:")
    else:
        await state.set_state(AdminStates.set_atm_icon)
        await call.message.answer("🏧 Bankomat orqali to'ldirish tugmasi uchun rasm yuboring:")


@router.message(AdminStates.set_card_icon, F.photo)
async def save_card_icon(message: Message, state: FSMContext):
    await set_setting("card_icon", f"/api/tg_file/{message.photo[-1].file_id}")
    await state.clear()
    await message.answer("✅ Karta to'lov rasmi o'rnatildi!")


@router.message(AdminStates.set_atm_icon, F.photo)
async def save_atm_icon(message: Message, state: FSMContext):
    await set_setting("atm_icon", f"/api/tg_file/{message.photo[-1].file_id}")
    await state.clear()
    await message.answer("✅ Bankomat to'lov rasmi o'rnatildi!")


# 6. PROMOKODLAR BOSHQARUVI
@router.message(F.text == "🎁 Promokodlar")
async def promo_menu(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    enabled = await get_setting("promo_enabled", "0")
    status_txt = "🟢 YOQILGAN" if enabled == "1" else "🔴 O'CHIRILGAN"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Yoqish / O'chirish", callback_data="toggle_promo")],
        [InlineKeyboardButton(text="➕ Yangi promokod yaratish", callback_data="new_promo")]
    ])
    await message.answer(f"🎁 Promokod tizimi holati: <b>{status_txt}</b>", parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "toggle_promo")
async def toggle_promo(call: CallbackQuery):
    curr = await get_setting("promo_enabled", "0")
    new_val = "0" if curr == "1" else "1"
    await set_setting("promo_enabled", new_val)
    status_txt = "🟢 YOQILGAN" if new_val == "1" else "🔴 O'CHIRILGAN"
    await call.message.edit_text(f"🎁 Promokod tizimi holati: <b>{status_txt}</b>", parse_mode="HTML")


@router.callback_query(F.data == "new_promo")
async def new_promo_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.add_promo_code)
    await call.message.answer("🎁 Promokod nomini yozing (masalan: <code>ZOHIR</code>):", parse_mode="HTML")


@router.message(AdminStates.add_promo_code)
async def new_promo_code(message: Message, state: FSMContext):
    await state.update_data(code=message.text.strip().upper())
    await state.set_state(AdminStates.add_promo_type)
    await message.answer("Turini tanlang: <code>balance</code> (so'm beradi) yoki <code>discount</code> (% chegirma beradi):", parse_mode="HTML")


@router.message(AdminStates.add_promo_type)
async def new_promo_type(message: Message, state: FSMContext):
    await state.update_data(rtype=message.text.strip().lower())
    await state.set_state(AdminStates.add_promo_val)
    await message.answer("Miqdorini yozing (masalan: <code>5000</code> so'm yoki <code>10</code> %):", parse_mode="HTML")


@router.message(AdminStates.add_promo_val)
async def new_promo_val(message: Message, state: FSMContext):
    data = await state.get_data()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO promocodes (code, reward_type, reward_value, is_active) VALUES (?, ?, ?, 1)",
            (data["code"], data["rtype"], float(message.text))
        )
        await db.commit()
    await state.clear()
    await message.answer(f"✅ Promokod <b>{data['code']}</b> yaratildi!", parse_mode="HTML")


# 7. API VA BALANS BOSHQARUVI
@router.message(F.text == "🔌 API va Balans")
async def api_menu(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    bal = await get_setting("api_balance_usd", "0")
    key = await get_setting("api_key", "Kiritilmagan")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💵 API Balansni kiritish ($)", callback_data="set_api_bal")],
        [InlineKeyboardButton(text="🔑 API Key / URL ulash", callback_data="set_api_key")]
    ])
    await message.answer(
        f"🔌 <b>API Holati</b>\n\n"
        f"💵 Joriy API Balans: <b>${bal}</b>\n"
        f"🔑 API Key: <code>{key}</code>\n\n"
        f"<i>Eslatma: API balans $1 dan kam qolsa sizga darhol xabar yuboriladi!</i>",
        parse_mode="HTML",
        reply_markup=kb
    )


@router.callback_query(F.data == "set_api_bal")
async def ask_api_bal(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_api_balance)
    await call.message.answer("💵 API hisobingizdagi dollar miqdorini yozing (masalan: <code>5</code>):", parse_mode="HTML")


@router.message(AdminStates.set_api_balance)
async def save_api_bal(message: Message, state: FSMContext):
    await set_setting("api_balance_usd", str(float(message.text)))
    await state.clear()
    await message.answer(f"✅ API balans <b>${message.text}</b> qilib belgilandi!", parse_mode="HTML")


@router.callback_query(F.data == "set_api_key")
async def ask_api_key(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_api_key)
    await call.message.answer("🔑 API kalitni yuboring (keyinchalik ulash uchun saqlanadi):")


@router.message(AdminStates.set_api_key)
async def save_api_key(message: Message, state: FSMContext):
    await set_setting("api_key", message.text.strip())
    await state.clear()
    await message.answer("✅ API kalit saqlandi!")


# 8. BANKOMAT CHEKLARINI TASDIQLASH VA AVTO P2P TASDIQLASH
@router.callback_query(F.data.startswith("approve_tx_"))
async def approve_tx(call: CallbackQuery):
    tx_id = int(call.data.split("_")[-1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id, amount, status FROM transactions WHERE id = ?", (tx_id,))
        row = await cur.fetchone()
        if not row or row[2] != "pending":
            await call.answer("Bu to'lov allaqachon ko'rib chiqilgan!", show_alert=True)
            return
        user_id, amount, _ = row
        await db.execute("UPDATE transactions SET status = 'approved' WHERE id = ?", (tx_id,))
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        await db.commit()

    await call.message.edit_caption(caption=f"✅ To'lov #{tx_id} tasdiqlandi! (+{int(amount):,} so'm)")
    try:
        await bot.send_message(user_id, f"✅ To'lovingiz tasdiqlandi! Balansingizga <b>{int(amount):,} so'm</b> qo'shildi.", parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data.startswith("reject_tx_"))
async def reject_tx(call: CallbackQuery):
    tx_id = int(call.data.split("_")[-1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id FROM transactions WHERE id = ?", (tx_id,))
        row = await cur.fetchone()
        await db.execute("UPDATE transactions SET status = 'rejected' WHERE id = ?", (tx_id,))
        await db.commit()
    await call.message.edit_caption(caption=f"❌ To'lov #{tx_id} rad etildi.")
    if row:
        try:
            await bot.send_message(row[0], "❌ Yuborgan to'lov chekingiz rad etildi. Ma'lumotlarni tekshirib qayta urining.")
        except Exception:
            pass
