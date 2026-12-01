import os
import aiosqlite
from datetime import datetime

# Render Persistent Disk ulansa /var/data ishlaydi, aks holda joriy papka
DATA_DIR = os.getenv("DATA_DIR", ".")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "donat_pin.db")


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        # Foydalanuvchilar
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT,
                username TEXT,
                photo_url TEXT,
                balance REAL DEFAULT 0,
                total_donated REAL DEFAULT 0,
                referred_by INTEGER,
                lang TEXT DEFAULT 'uz',
                theme TEXT DEFAULT 'dark',
                created_at TEXT,
                last_active TEXT
            )
        """)

        # O'yinlar (boshida bo'sh, admin paneldan qo'shiladi)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                image_url TEXT NOT NULL,
                category TEXT DEFAULT 'UC',
                rating REAL DEFAULT 5.0
            )
        """)

        # O'yin paketlari (60 UC, 325 UC va h.k. - PNG ikonka bilan)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS packages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                price REAL NOT NULL,
                cost_usd REAL DEFAULT 0,
                stock INTEGER DEFAULT 999,
                icon_url TEXT,
                tag TEXT DEFAULT 'UC',
                FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
            )
        """)

        # Reklama bannerlari (3 ta rasm)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS banners (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                image_url TEXT NOT NULL,
                sort_order INTEGER DEFAULT 0
            )
        """)

        # To'lov usullari rasmlari (Karta va Bankomat)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        # Buyurtmalar va To'lovlar (Kirim-chiqim hisobotlari)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL, -- 'topup_card', 'topup_atm', 'order', 'referral', 'promo'
                title TEXT,
                amount REAL NOT NULL,
                cost_usd REAL DEFAULT 0,
                status TEXT DEFAULT 'pending', -- 'pending', 'approved', 'rejected', 'expired'
                proof_file_id TEXT,
                game_player_id TEXT,
                created_at TEXT
            )
        """)

        # Sharhlar (boshida 0 ta bo'ladi)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                author_name TEXT,
                text TEXT,
                stars INTEGER DEFAULT 5,
                created_at TEXT
            )
        """)

        # Promokodlar (boshida o'chiq, admin yoqadi va yaratadi)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                reward_type TEXT NOT NULL, -- 'balance' (so'm) yoki 'discount' (%)
                reward_value REAL NOT NULL,
                max_uses INTEGER DEFAULT 100,
                used_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_uses (
                user_id INTEGER,
                code TEXT,
                PRIMARY KEY (user_id, code)
            )
        """)

        # Boshlang'ich sozlamalar
        defaults = {
            "card_number": "6262 9102 2412 0022",
            "card_holder": "Qadamboyev Zohir",
            "card_icon": "",
            "atm_icon": "",
            "promo_enabled": "0",
            "api_balance_usd": "0.0",
            "api_key": "",
            "api_url": "",
            "referral_bonus": "300"
        }
        for k, v in defaults.items():
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )

        await db.commit()


async def get_setting(key: str, default: str = "") -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row[0] if row else default


async def set_setting(key: str, value: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value))
        )
        await db.commit()
