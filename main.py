import os
import time
import json
import sqlite3
import httpx
from typing import Optional
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ---------- Config (از Railway Variables ست کن) ----------
PORTALS_TOKEN = os.getenv("PORTALS_TOKEN", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
YOUR_CHAT_ID = os.getenv("YOUR_CHAT_ID", "")
DB_PATH = os.getenv("DB_PATH", "data.db")
ADMIN_ID = int(os.getenv("ADMIN_ID", "6973598061"))

# ---------- DB ----------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            balance REAL DEFAULT 0,
            can_withdraw INTEGER DEFAULT 0,
            referrer_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            type TEXT,
            amount REAL,
            description TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS gifts_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            price REAL,
            image_url TEXT,
            link TEXT,
            bg_color TEXT,
            fetched_at INTEGER
        );
        """)

init_db()

# ---------- App ----------
app = FastAPI(title="Gift API")

@app.get("/health")
async def health():
    return {"status": "ok"}

# ---------- Login ----------
class LoginBody(BaseModel):
    user_id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    start_param: Optional[str] = None
    platform: Optional[str] = None
    version: Optional[str] = None
    ip_address: Optional[str] = None

@app.post("/api/webapp/login")
async def login(body: LoginBody):
    with db() as c:
        row = c.execute("SELECT * FROM users WHERE user_id=?", (body.user_id,)).fetchone()
        if not row:
            referrer = None
            if body.start_param and body.start_param.startswith("ref_"):
                try:
                    referrer = int(body.start_param.replace("ref_", ""))
                except ValueError:
                    referrer = None
            c.execute(
                "INSERT INTO users (user_id, username, first_name, referrer_id) VALUES (?,?,?,?)",
                (body.user_id, body.username, body.first_name, referrer)
            )
        else:
            c.execute(
                "UPDATE users SET username=?, first_name=? WHERE user_id=?",
                (body.username, body.first_name, body.user_id)
            )
        row = c.execute("SELECT * FROM users WHERE user_id=?", (body.user_id,)).fetchone()

        invited = c.execute(
            "SELECT user_id, username FROM users WHERE referrer_id=?",
            (body.user_id,)
        ).fetchall()

    invited_users = [{"id": r["user_id"], "username": r["username"]} for r in invited]

    return {
        "status": "success",
        "balance": row["balance"],
        "can_withdraw": bool(row["can_withdraw"]),
        "user_data": {"invited_users": invited_users}
    }

# ---------- Transactions ----------
class TxBody(BaseModel):
    user_id: int
    amount: float
    type: str
    description: Optional[str] = ""

@app.post("/api/transaction/record")
async def record_tx(body: TxBody):
    with db() as c:
        c.execute(
            "INSERT INTO transactions (user_id, type, amount, description) VALUES (?,?,?,?)",
            (body.user_id, body.type, body.amount, body.description)
        )
        if body.type == "deposit":
            c.execute(
                "UPDATE users SET balance = balance + ?, can_withdraw=1 WHERE user_id=?",
                (body.amount, body.user_id)
            )
        row = c.execute("SELECT balance, can_withdraw FROM users WHERE user_id=?", (body.user_id,)).fetchone()

    # اطلاع به ادمین در تلگرام
    if TELEGRAM_BOT_TOKEN and YOUR_CHAT_ID:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": YOUR_CHAT_ID,
                        "text": f"🔔 {body.type}\nuser: {body.user_id}\namount: {body.amount}\n{body.description}"
                    }
                )
        except Exception:
            pass

    return {
        "status": "success",
        "balance": row["balance"],
        "can_withdraw": bool(row["can_withdraw"])
    }

# ---------- Withdraw ----------
class WithdrawBody(BaseModel):
    user_id: int
    amount: float
    wallet_address: Optional[str] = ""

@app.post("/api/withdraw")
async def withdraw(body: WithdrawBody):
    with db() as c:
        row = c.execute("SELECT balance, can_withdraw FROM users WHERE user_id=?", (body.user_id,)).fetchone()
        if not row:
            raise HTTPException(404, "User not found")
        if not row["can_withdraw"]:
            return {"status": "error", "message": "Withdraw not allowed yet"}
        if row["balance"] < body.amount:
            return {"status": "error", "message": "Insufficient balance"}

        new_balance = row["balance"] - body.amount
        c.execute("UPDATE users SET balance=? WHERE user_id=?", (new_balance, body.user_id))
        c.execute(
            "INSERT INTO transactions (user_id, type, amount, description) VALUES (?,?,?,?)",
            (body.user_id, "withdraw", body.amount, f"to {body.wallet_address}")
        )

    if TELEGRAM_BOT_TOKEN and YOUR_CHAT_ID:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": YOUR_CHAT_ID,
                        "text": f"💸 Withdraw request\nuser: {body.user_id}\namount: {body.amount}\nwallet: {body.wallet_address}"
                    }
                )
        except Exception:
            pass

    return {"status": "success", "new_balance": new_balance}

# ---------- Gifts (از Portals API) ----------
CACHE_TTL = 300  # 5 min

@app.get("/api/gifts")
async def gifts(offset: int = 0, limit: int = 50):
    # کش
    with db() as c:
        last = c.execute("SELECT MAX(fetched_at) AS t FROM gifts_cache").fetchone()
        now = int(time.time())
        if last and last["t"] and now - last["t"] < CACHE_TTL:
            rows = c.execute(
                "SELECT name, price, image_url, link, bg_color FROM gifts_cache"
            ).fetchall()
            data = [dict(r) for r in rows]
            return {"status": "success", "data": data[offset:offset+limit]}

    # fetch از Portals
    if not PORTALS_TOKEN:
        # اگر توکن نیست، لیست خالی برگردون (تا فرانت خطای شبکه نده)
        return {"status": "success", "data": []}

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                "https://portals.tools/api/gifts",
                headers={"Authorization": f"Bearer {PORTALS_TOKEN}"}
            )
            resp.raise_for_status()
            payload = resp.json()
    except Exception as e:
        return JSONResponse(
            {"status": "error", "message": f"Portals fetch failed: {e}"},
            status_code=502
        )

    items = payload if isinstance(payload, list) else payload.get("data", [])
    normalized = []
    for g in items:
        normalized.append({
            "name": g.get("name") or g.get("title") or "Gift",
            "price": float(g.get("price") or g.get("floor_price") or 0),
            "image_url": g.get("image_url") or g.get("image") or "",
            "link": g.get("link") or g.get("url") or "",
            "bg_color": g.get("bg_color") or "#1c1c1e",
        })

    with db() as c:
        c.execute("DELETE FROM gifts_cache")
        c.executemany(
            "INSERT INTO gifts_cache (name, price, image_url, link, bg_color, fetched_at) VALUES (?,?,?,?,?,?)",
            [(g["name"], g["price"], g["image_url"], g["link"], g["bg_color"], int(time.time())) for g in normalized]
        )

    return {"status": "success", "data": normalized[offset:offset+limit]}

# ---------- Static frontend ----------
# index.html باید کنار main.py باشه
@app.get("/")
async def root():
    return FileResponse("index.html")

@app.get("/tonconnect-manifest.json")
async def manifest():
    return FileResponse("tonconnect-manifest.json")

# هر فایل استاتیک دیگه‌ای (icon.png و ...)
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")
