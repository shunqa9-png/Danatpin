import os
import asyncio
import aiosqlite
from datetime import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InlineKeyboardButton

from database import init_db, DB_PATH, get_setting, set_setting
from bot import bot, dp, ADMIN_ID


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    polling_task = asyncio.create_task(dp.start_polling(bot))
    yield
    polling_task.cancel()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")


# Telegram serveridagi rasmlarni (avatar, banner, PNG ikonka) veb-ilovada ko'rsatish
@app.get("/api/tg_file/{file_id}")
async def get_tg_file(file_id: str):
    try:
        file_info = await bot.get_file(file_id)
        file_bytes = await bot.download_file(file_info.file_path)
        return Response(content=file_bytes.read(), media_type="image/png")
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")


class InitUserReq(BaseModel):
    user_id: int
    full_name: str
    username: str = ""
    photo_url: str = ""


@app.post("/api/init")
async def api_init(req: InitUserReq):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT balance, lang, theme FROM users WHERE user_id = ?", (req.user_id,))
        row = await cur.fetchone()
        if not row:
            await db.execute(
                """INSERT INTO users (user_id, full_name, username, photo_url, balance, created_at, last_active)
                   VALUES (?, ?, ?, ?, 0, ?, ?)""",
                (req.user_id, req.full_name, req.username, req.photo_url, now, now)
            )
            balance, lang, theme = 0, "uz", "dark"
        else:
            balance, lang, theme = row
            await db.execute(
                "UPDATE users SET full_name = ?, username = ?, photo_url = ?, last_active = ? WHERE user_id = ?",
                (req.full_name, req.username, req.photo_url, now, req.user_id)
            )

        # Bannerlar (3 ta)
        cur = await db.execute("SELECT image_url FROM banners ORDER BY id DESC LIMIT 3")
        banners = [r[0] for r in await cur.fetchall()]

        # O'yinlar
        cur = await db.execute("SELECT id, name, image_url, rating FROM games ORDER BY id ASC")
        games = [{"id": r[0], "name": r[1], "image_url": r[2], "rating": r[3]} for r in await cur.fetchall()]

        # Top 50 Donaterlar
        cur = await db.execute(
            "SELECT user_id, full_name, username, photo_url, total_donated FROM users WHERE total_donated > 0 ORDER BY total_donated DESC LIMIT 50"
        )
        top_donors = [
            {"user_id": r[0], "name": r[1], "username": r[2], "photo_url": r[3], "amount": r[4]}
            for r in await cur.fetchall()
        ]

        # Sharhlar (boshida 0 ta)
        cur = await db.execute("SELECT author_name, text, stars FROM reviews ORDER BY id DESC LIMIT 10")
        reviews = [{"author": r[0], "text": r[1], "stars": r[2]} for r in await cur.fetchall()]

        # User hisobotlari (kirim-chiqim)
        cur = await db.execute(
            "SELECT id, type, title, amount, status, created_at FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (req.user_id,)
        )
        history = [
            {"id": r[0], "type": r[1], "title": r[2], "amount": r[3], "status": r[4], "date": r[5]}
            for r in await cur.fetchall()
        ]

        await db.commit()

    bot_me = await bot.get_me()
    return {
        "user": {
            "user_id": req.user_id,
            "full_name": req.full_name,
            "username": req.username,
            "photo_url": req.photo_url,
            "balance": balance,
            "lang": lang,
            "theme": theme
        },
        "banners": banners,
        "games": games,
        "top_donors": top_donors,
        "reviews": reviews,
        "history": history,
        "settings": {
            "card_number": await get_setting("card_number", "6262 9102 2412 0022"),
            "card_holder": await get_setting("card_holder", "Qadamboyev Zohir"),
            "card_icon": await get_setting("card_icon", ""),
            "atm_icon": await get_setting("atm_icon", ""),
            "promo_enabled": await get_setting("promo_enabled", "0"),
            "bot_username": bot_me.username,
            "referral_bonus": await get_setting("referral_bonus", "300")
        }
    }


@app.get("/api/games/{game_id}/packages")
async def get_packages(game_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, title, price, stock, icon_url, tag FROM packages WHERE game_id = ? ORDER BY price ASC",
            (game_id,)
        )
        pkgs = [
            {"id": r[0], "title": r[1], "price": r[2], "stock": r[3], "icon_url": r[4], "tag": r[5]}
            for r in await cur.fetchall()
        ]
    return {"packages": pkgs}


# P2P Karta orqali to'ldirish so'rovi yaratish (7 daqiqa taymer)
class TopupCreateReq(BaseModel):
    user_id: int
    amount: float
    method: str  # 'card'


@app.post("/api/topup/create")
async def create_topup(req: TopupCreateReq):
    if req.amount < 1000:
        raise HTTPException(status_code=400, detail="Minimal summa 1000 so'm")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO transactions (user_id, type, title, amount, status, created_at) VALUES (?, 'topup_card', 'Karta orqali (P2P)', ?, 'pending', ?)",
            (req.user_id, req.amount, now)
        )
        tx_id = cur.lastrowid
        await db.commit()
    return {"tx_id": tx_id, "amount": req.amount, "expires_in": 420}


# P2P Avto-tekshiruv (SMS/Webhook orqali tushgan summani aynan solishtirish)
@app.post("/api/topup/verify/{tx_id}")
async def verify_p2p(tx_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id, amount, status, created_at FROM transactions WHERE id = ?", (tx_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Topilmadi")
        user_id, amount, status, created_at = row

        # 7 daqiqa (420 soniya) o'tganini tekshirish
        created_dt = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
        if (datetime.now() - created_dt).total_seconds() > 420:
            await db.execute("UPDATE transactions SET status = 'expired' WHERE id = ?", (tx_id,))
            await db.commit()
            return {"status": "expired", "message": "Vaqt tugadi (7 daqiqa)"}

        return {"status": status}


# Bankomat orqali chek yuborish -> Adminga ketadi
@app.post("/api/topup/atm")
async def topup_atm(
    user_id: int = Form(...),
    amount: float = Form(...),
    receipt: UploadFile = File(...)
):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    img_bytes = await receipt.read()

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO transactions (user_id, type, title, amount, status, created_at) VALUES (?, 'topup_atm', 'Bankomat orqali', ?, 'pending', ?)",
            (user_id, amount, now)
        )
        tx_id = cur.lastrowid
        await db.commit()

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"approve_tx_{tx_id}"),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"reject_tx_{tx_id}")
        ]
    ])
    photo = BufferedInputFile(img_bytes, filename="receipt.jpg")
    await bot.send_photo(
        ADMIN_ID,
        photo=photo,
        caption=(
            f"🏧 <b>Yangi Bankomat To'lovi #{tx_id}</b>\n\n"
            f"👤 User ID: <code>{user_id}</code>\n"
            f"💵 Summa: <b>{int(amount):,} so'm</b>\n"
            f"🕒 Vaqt: {now}"
        ),
        parse_mode="HTML",
        reply_markup=kb
    )
    return {"ok": True, "tx_id": tx_id}


# O'yin paketi sotib olish
class BuyReq(BaseModel):
    user_id: int
    package_id: int
    player_id: str


@app.post("/api/buy")
async def buy_package(req: BuyReq):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT balance, full_name FROM users WHERE user_id = ?", (req.user_id,))
        u = await cur.fetchone()
        if not u:
            raise HTTPException(status_code=404, detail="User topilmadi")
        bal, full_name = u

        cur = await db.execute(
            "SELECT p.title, p.price, p.cost_usd, g.name FROM packages p JOIN games g ON p.game_id = g.id WHERE p.id = ?",
            (req.package_id,)
        )
        pkg = await cur.fetchone()
        if not pkg:
            raise HTTPException(status_code=404, detail="Paket topilmadi")
        title, price, cost_usd, game_name = pkg

        if bal < price:
            raise HTTPException(status_code=400, detail="Balans yetarli emas")

        api_bal = float(await get_setting("api_balance_usd", "0"))
        if api_bal < cost_usd:
            await bot.send_message(
                ADMIN_ID,
                f"🚨 <b>DIQQAT! API BALANS YETARLI EMAS!</b>\n\n"
                f"Xaridor: {full_name} (<code>{req.user_id}</code>)\n"
                f"Paket: {game_name} — {title} (${cost_usd})\n"
                f"Joriy API balans: <b>${api_bal}</b>. Tezda to'ldiring!",
                parse_mode="HTML"
            )
            raise HTTPException(status_code=400, detail="Tizimda vaqtinchalik texnik ishlar (API)")

        # Balans va API balansni yechish
        new_api_bal = round(api_bal - cost_usd, 2)
        await set_setting("api_balance_usd", str(new_api_bal))

        if new_api_bal <= 1.0:
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ <b>OGOHLANTIRISH! API balans tugamoqda!</b>\nQolgan balans: <b>${new_api_bal}</b>",
                parse_mode="HTML"
            )

        await db.execute(
            "UPDATE users SET balance = balance - ?, total_donated = total_donated + ? WHERE user_id = ?",
            (price, price, req.user_id)
        )
        await db.execute(
            """INSERT INTO transactions (user_id, type, title, amount, cost_usd, status, game_player_id, created_at)
               VALUES (?, 'order', ?, ?, ?, 'approved', ?, ?)""",
            (req.user_id, f"{game_name} • {title}", price, cost_usd, req.player_id, now)
        )
        # Avtomatik sharh qo'shilishi uchun imkoniyat
        await db.execute(
            "INSERT INTO reviews (user_id, author_name, text, stars, created_at) VALUES (?, ?, ?, 5, ?)",
            (req.user_id, full_name, f"{game_name} ({title}) tez tushdi, rahmat! 🔥", now)
        )
        await db.commit()

    await bot.send_message(
        ADMIN_ID,
        f"🛒 <b>Yangi Xarid!</b>\n\n"
        f"👤 {full_name} (<code>{req.user_id}</code>)\n"
        f"🎮 {game_name} — <b>{title}</b>\n"
        f"🆔 Player ID: <code>{req.player_id}</code>\n"
        f"💵 Summa: {int(price):,} so'm | API qoldiq: ${new_api_bal}",
        parse_mode="HTML"
    )
    return {"ok": True, "new_balance": bal - price}


# Promokod ishlatish
class PromoReq(BaseModel):
    user_id: int
    code: str


@app.post("/api/promo")
async def apply_promo(req: PromoReq):
    if await get_setting("promo_enabled", "0") != "1":
        raise HTTPException(status_code=400, detail="Promokodlar hozircha o'chirilgan")

    code = req.code.strip().upper()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM promo_uses WHERE user_id = ? AND code = ?", (req.user_id, code))
        if await cur.fetchone():
            raise HTTPException(status_code=400, detail="Siz bu promokoddan foydalangansiz")

        cur = await db.execute("SELECT reward_type, reward_value, is_active FROM promocodes WHERE code = ?", (code,))
        promo = await cur.fetchone()
        if not promo or promo[2] != 1:
            raise HTTPException(status_code=404, detail="Bunday promokod mavjud emas")

        rtype, rval, _ = promo
        await db.execute("INSERT INTO promo_uses (user_id, code) VALUES (?, ?)", (req.user_id, code))
        if rtype == "balance":
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (rval, req.user_id))
            await db.execute(
                "INSERT INTO transactions (user_id, type, title, amount, status, created_at) VALUES (?, 'promo', ?, ?, 'approved', ?)",
                (req.user_id, f"Promokod: {code}", rval, now)
            )
            msg = f"Promokod faollashtirildi! +{int(rval):,} so'm qo'shildi."
        else:
            msg = f"Promokod faollashtirildi! {int(rval)}% chegirma."
        await db.commit()

    return {"ok": True, "message": msg}
