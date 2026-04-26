import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DB_PATH = Path(__file__).resolve().parent / "casino.db"
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_conn()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                address TEXT PRIMARY KEY,
                token TEXT UNIQUE NOT NULL,
                coins INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tx (
                tx_id TEXT PRIMARY KEY,
                from_address TEXT NOT NULL,
                to_address TEXT NOT NULL,
                amount INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.commit()


def new_address() -> str:
    return "KYX-" + secrets.token_hex(8).upper()


def require_admin(key: Optional[str]) -> None:
    if not ADMIN_KEY:
        raise HTTPException(status_code=500, detail="ADMIN_KEY not configured on server")
    if key != ADMIN_KEY:
        raise HTTPException(status_code=403, detail="Invalid admin key")


def auth_user(token: Optional[str]) -> sqlite3.Row:
    if not token:
        raise HTTPException(status_code=401, detail="Missing X-Player-Token")
    with closing(get_conn()) as conn:
        row = conn.execute("SELECT * FROM users WHERE token = ?", (token,)).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid token")
        return row


class RegisterOut(BaseModel):
    address: str
    token: str
    coins: int


class MeOut(BaseModel):
    address: str
    coins: int


class TransferIn(BaseModel):
    to_address: str = Field(min_length=8, max_length=64)
    amount: int = Field(gt=0)


class TransferOut(BaseModel):
    tx_id: str
    from_address: str
    to_address: str
    amount: int
    sender_balance: int


class AdminSetCoinsIn(BaseModel):
    coins: int = Field(ge=0)


app = FastAPI(title="Kyrexie Casino API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "ts": int(time.time())}


@app.post("/register", response_model=RegisterOut)
def register() -> RegisterOut:
    address = new_address()
    token = secrets.token_urlsafe(24)
    now = int(time.time())
    with closing(get_conn()) as conn:
        conn.execute(
            "INSERT INTO users(address, token, coins, created_at) VALUES(?,?,?,?)",
            (address, token, 0, now),
        )
        conn.commit()
    return RegisterOut(address=address, token=token, coins=0)


@app.get("/me", response_model=MeOut)
def me(x_player_token: Optional[str] = Header(default=None)) -> MeOut:
    user = auth_user(x_player_token)
    return MeOut(address=user["address"], coins=int(user["coins"]))


@app.post("/transfer", response_model=TransferOut)
def transfer(inp: TransferIn, x_player_token: Optional[str] = Header(default=None)) -> TransferOut:
    sender = auth_user(x_player_token)
    if inp.to_address == sender["address"]:
        raise HTTPException(status_code=400, detail="Cannot transfer to yourself")
    now = int(time.time())
    tx_id = secrets.token_hex(12)
    with closing(get_conn()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        sender_row = conn.execute(
            "SELECT address, coins FROM users WHERE address = ?",
            (sender["address"],),
        ).fetchone()
        receiver_row = conn.execute(
            "SELECT address, coins FROM users WHERE address = ?",
            (inp.to_address,),
        ).fetchone()
        if not receiver_row:
            conn.rollback()
            raise HTTPException(status_code=404, detail="Recipient address not found")
        if int(sender_row["coins"]) < inp.amount:
            conn.rollback()
            raise HTTPException(status_code=400, detail="Not enough coins")

        conn.execute(
            "UPDATE users SET coins = coins - ? WHERE address = ?",
            (inp.amount, sender["address"]),
        )
        conn.execute(
            "UPDATE users SET coins = coins + ? WHERE address = ?",
            (inp.amount, inp.to_address),
        )
        conn.execute(
            "INSERT INTO tx(tx_id, from_address, to_address, amount, created_at) VALUES(?,?,?,?,?)",
            (tx_id, sender["address"], inp.to_address, inp.amount, now),
        )
        sender_balance = conn.execute(
            "SELECT coins FROM users WHERE address = ?",
            (sender["address"],),
        ).fetchone()["coins"]
        conn.commit()
    return TransferOut(
        tx_id=tx_id,
        from_address=sender["address"],
        to_address=inp.to_address,
        amount=inp.amount,
        sender_balance=int(sender_balance),
    )


@app.get("/admin/users")
def admin_users(x_admin_key: Optional[str] = Header(default=None)) -> dict:
    require_admin(x_admin_key)
    with closing(get_conn()) as conn:
        rows = conn.execute(
            "SELECT address, coins, created_at FROM users ORDER BY created_at DESC"
        ).fetchall()
    return {
        "users": [
            {"address": r["address"], "coins": int(r["coins"]), "created_at": int(r["created_at"])}
            for r in rows
        ]
    }


@app.patch("/admin/users/{address}/coins")
def admin_set_coins(
    address: str,
    inp: AdminSetCoinsIn,
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    require_admin(x_admin_key)
    with closing(get_conn()) as conn:
        cur = conn.execute("UPDATE users SET coins = ? WHERE address = ?", (inp.coins, address))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Address not found")
    return {"ok": True, "address": address, "coins": inp.coins}
