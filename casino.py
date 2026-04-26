import hashlib
import hmac
import json
import random
import struct
import sys
import time
import tkinter as tk
import os
import uuid
from pathlib import Path
from tkinter import filedialog
from tkinter import font as tkfont

def get_save_dir() -> Path:
    appdata = os.environ.get("LOCALAPPDATA")
    if appdata:
        return Path(appdata) / "KyrexieCasino"
    return Path.home() / "AppData" / "Local" / "KyrexieCasino"


SAVE_DIR = get_save_dir()
SAVE_PATH = SAVE_DIR / "If edited=reset data"
OLD_SAVE_DAT = SAVE_DIR / "save.dat"
LEGACY_SAVE_PATH = SAVE_DIR / "save.json"
LOCAL_DIR = Path(__file__).resolve().parent
LOCAL_SAVE_PATH = LOCAL_DIR / "If edited=reset data"
LOCAL_OLD_SAVE_DAT = LOCAL_DIR / "save.dat"
LOCAL_LEGACY_SAVE_PATH = LOCAL_DIR / "save.json"
ADDRESS_PATH = SAVE_DIR / "player_address.txt"
CLAIMED_TRANSFERS_PATH = SAVE_DIR / "claimed_transfers.json"
INCOMING_DIR = SAVE_DIR / "incoming_transfers"


def get_desktop_dir() -> Path:
    userprofile = os.environ.get("USERPROFILE")
    if userprofile:
        return Path(userprofile) / "Desktop"
    return Path.home() / "Desktop"


OUTGOING_DIR = get_desktop_dir()


def load_or_create_player_address() -> str:
    try:
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        existing = ADDRESS_PATH.read_text(encoding="utf-8").strip()
        if existing.startswith("KYX-") and len(existing) >= 12:
            return existing
    except OSError:
        pass
    addr = "KYX-" + uuid.uuid4().hex[:16].upper()
    try:
        ADDRESS_PATH.write_text(addr, encoding="utf-8")
    except OSError:
        pass
    return addr


def load_claimed_transfers() -> set[str]:
    try:
        data = json.loads(CLAIMED_TRANSFERS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(x) for x in data}
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return set()


def save_claimed_transfers(claimed: set[str]) -> None:
    try:
        CLAIMED_TRANSFERS_PATH.write_text(json.dumps(sorted(claimed)), encoding="utf-8")
    except OSError:
        pass


def process_incoming_transfers(player_address: str, claimed: set[str]) -> tuple[int, int]:
    try:
        INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return 0, 0
    added = 0
    count = 0
    for path in INCOMING_DIR.glob("*.kyxcoin"):
        try:
            tx = json.loads(path.read_text(encoding="utf-8"))
            tx_id = str(tx.get("tx_id", "")).strip()
            to_addr = str(tx.get("to", "")).strip()
            amount = int(tx.get("amount", 0))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            continue
        if not tx_id or tx_id in claimed:
            continue
        if to_addr != player_address or amount <= 0:
            continue
        claimed.add(tx_id)
        added += amount
        count += 1
        try:
            path.unlink()
        except OSError:
            pass
    if count > 0:
        save_claimed_transfers(claimed)
    return added, count


def claim_transfer_file(path: Path, player_address: str, claimed: set[str]) -> int:
    try:
        tx = json.loads(path.read_text(encoding="utf-8"))
        tx_id = str(tx.get("tx_id", "")).strip()
        to_addr = str(tx.get("to", "")).strip()
        from_addr = str(tx.get("from", "")).strip()
        amount = int(tx.get("amount", 0))
        created_at = int(tx.get("created_at", 0))
        sig = str(tx.get("sig", "")).strip()
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return 0
    if not verify_transfer_signature(tx_id, from_addr, to_addr, amount, created_at, sig):
        return 0
    if not tx_id or tx_id in claimed:
        return 0
    if to_addr != player_address or amount <= 0:
        return 0
    claimed.add(tx_id)
    save_claimed_transfers(claimed)
    return amount


def transfer_signature(tx_id: str, from_addr: str, to_addr: str, amount: int, created_at: int) -> str:
    msg = f"{tx_id}|{from_addr}|{to_addr}|{int(amount)}|{int(created_at)}".encode("utf-8")
    return hmac.new(_signing_key(), msg, hashlib.sha256).hexdigest()


def verify_transfer_signature(
    tx_id: str, from_addr: str, to_addr: str, amount: int, created_at: int, sig: str
) -> bool:
    if not sig:
        return False
    expected = transfer_signature(tx_id, from_addr, to_addr, amount, created_at)
    return hmac.compare_digest(expected, sig)

# Signed payload:
# v1 = magic + uint32 coins + HMAC-SHA256 (legacy)
# v2 = magic + uint32 coins + uint32 wins + uint32 losses + HMAC-SHA256
# v3 = magic + uint32 coins + uint32 wins + uint32 losses + uint32 played_seconds + HMAC-SHA256
# v4 = magic + uint32 coins + uint32 cf_wins + uint32 cf_losses + uint32 bj_wins + uint32 bj_losses + uint32 played_seconds + HMAC-SHA256
# v5 = v4 + uint32 workers_owned + uint32 workers_running_flag + HMAC-SHA256
_SAVE_MAGIC_V1 = b"CCLK\x01"
_SAVE_MAGIC_V2 = b"CCLK\x02"
_SAVE_MAGIC_V3 = b"CCLK\x03"
_SAVE_MAGIC_V4 = b"CCLK\x04"
_SAVE_MAGIC_V5 = b"CCLK\x05"


def _signing_key() -> bytes:
    return hashlib.sha256(b"coin-clicker-save-key-v1").digest()


def _mac(body: bytes) -> bytes:
    return hmac.new(_signing_key(), body, hashlib.sha256).digest()


def _clamp_u32(n: int) -> int:
    return max(0, min(int(n), 0xFFFFFFFF))


def encode_save(
    coins: int,
    coinflip_wins: int,
    coinflip_losses: int,
    blackjack_wins: int,
    blackjack_losses: int,
    played_seconds: int,
    workers_owned: int,
    workers_running_flag: int,
) -> bytes:
    c = _clamp_u32(coins)
    cfw = _clamp_u32(coinflip_wins)
    cfl = _clamp_u32(coinflip_losses)
    bjw = _clamp_u32(blackjack_wins)
    bjl = _clamp_u32(blackjack_losses)
    t = _clamp_u32(played_seconds)
    wo = _clamp_u32(workers_owned)
    wr = 1 if int(workers_running_flag) else 0
    body = _SAVE_MAGIC_V5 + struct.pack(">IIIIIIII", c, cfw, cfl, bjw, bjl, t, wo, wr)
    return body + _mac(body)


def decode_save(data: bytes) -> tuple[int, int, int, int, int, int, int, int] | None:
    v1_len = len(_SAVE_MAGIC_V1) + 4 + 32
    v2_len = len(_SAVE_MAGIC_V2) + 12 + 32
    v3_len = len(_SAVE_MAGIC_V3) + 16 + 32
    v4_len = len(_SAVE_MAGIC_V4) + 24 + 32
    v5_len = len(_SAVE_MAGIC_V5) + 32 + 32
    if len(data) not in (v1_len, v2_len, v3_len, v4_len, v5_len):
        return None
    body, stored = data[:-32], data[-32:]
    if not hmac.compare_digest(_mac(body), stored):
        return None
    if body.startswith(_SAVE_MAGIC_V5):
        coins_u32, cfw_u32, cfl_u32, bjw_u32, bjl_u32, played_u32, workers_u32, running_u32 = struct.unpack(
            ">IIIIIIII", body[len(_SAVE_MAGIC_V5) :]
        )
        return (
            int(coins_u32),
            int(cfw_u32),
            int(cfl_u32),
            int(bjw_u32),
            int(bjl_u32),
            int(played_u32),
            int(workers_u32),
            1 if int(running_u32) else 0,
        )
    if body.startswith(_SAVE_MAGIC_V4):
        coins_u32, cfw_u32, cfl_u32, bjw_u32, bjl_u32, played_u32 = struct.unpack(
            ">IIIIII", body[len(_SAVE_MAGIC_V4) :]
        )
        return (
            int(coins_u32),
            int(cfw_u32),
            int(cfl_u32),
            int(bjw_u32),
            int(bjl_u32),
            int(played_u32),
            0,
            0,
        )
    if body.startswith(_SAVE_MAGIC_V3):
        coins_u32, wins_u32, losses_u32, played_u32 = struct.unpack(">IIII", body[len(_SAVE_MAGIC_V3) :])
        return int(coins_u32), int(wins_u32), int(losses_u32), 0, 0, int(played_u32), 0, 0
    if body.startswith(_SAVE_MAGIC_V2):
        coins_u32, wins_u32, losses_u32 = struct.unpack(">III", body[len(_SAVE_MAGIC_V2) :])
        return int(coins_u32), int(wins_u32), int(losses_u32), 0, 0, 0, 0, 0
    if body.startswith(_SAVE_MAGIC_V1):
        (coins_u32,) = struct.unpack(">I", body[len(_SAVE_MAGIC_V1) :])
        return int(coins_u32), 0, 0, 0, 0, 0, 0, 0
    return None


def load_state() -> tuple[int, int, int, int, int, int, int, int]:
    try:
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        raw = SAVE_PATH.read_bytes()
    except OSError:
        raw = b""
    if raw:
        state = decode_save(raw)
        return state if state is not None else (0, 0, 0, 0, 0, 0, 0, 0)
    try:
        local_raw = LOCAL_SAVE_PATH.read_bytes()
    except OSError:
        local_raw = b""
    if local_raw:
        state = decode_save(local_raw)
        if state is not None:
            return state
    try:
        old_raw = OLD_SAVE_DAT.read_bytes()
    except OSError:
        old_raw = b""
    if old_raw:
        state = decode_save(old_raw)
        if state is not None:
            return state
    try:
        local_old_raw = LOCAL_OLD_SAVE_DAT.read_bytes()
    except OSError:
        local_old_raw = b""
    if local_old_raw:
        state = decode_save(local_old_raw)
        if state is not None:
            return state
    try:
        if LEGACY_SAVE_PATH.is_file():
            legacy = json.loads(LEGACY_SAVE_PATH.read_text(encoding="utf-8"))
            return max(0, int(legacy.get("coins", 0))), 0, 0, 0, 0, 0, 0, 0
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    try:
        if LOCAL_LEGACY_SAVE_PATH.is_file():
            legacy = json.loads(LOCAL_LEGACY_SAVE_PATH.read_text(encoding="utf-8"))
            return max(0, int(legacy.get("coins", 0))), 0, 0, 0, 0, 0, 0, 0
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return 0, 0, 0, 0, 0, 0, 0, 0


def save_state(
    coins: int,
    coinflip_wins: int,
    coinflip_losses: int,
    blackjack_wins: int,
    blackjack_losses: int,
    played_seconds: int,
    workers_owned: int,
    workers_running_flag: int,
) -> None:
    try:
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
        SAVE_PATH.write_bytes(
            encode_save(
                coins,
                coinflip_wins,
                coinflip_losses,
                blackjack_wins,
                blackjack_losses,
                played_seconds,
                workers_owned,
                workers_running_flag,
            )
        )
        if OLD_SAVE_DAT.is_file():
            OLD_SAVE_DAT.unlink()
        if LEGACY_SAVE_PATH.is_file():
            LEGACY_SAVE_PATH.unlink()
        if LOCAL_SAVE_PATH.is_file():
            LOCAL_SAVE_PATH.unlink()
        if LOCAL_OLD_SAVE_DAT.is_file():
            LOCAL_OLD_SAVE_DAT.unlink()
        if LOCAL_LEGACY_SAVE_PATH.is_file():
            LOCAL_LEGACY_SAVE_PATH.unlink()
    except OSError:
        pass


WIDTH, HEIGHT = 760, 560
BG = "#0a0707"
PANEL = "#161010"
PANEL_BORDER = "#2a1515"
CIRCLE_FILL = "#c11717"
CIRCLE_GLOW = "#ff3b30"
TEXT = "#f5f5f5"
HINT = "#b68f8f"
ACCENT = "#e82127"

PAD_X = 80
PAD_Y = 120
PLAY_W = WIDTH - 2 * PAD_X
PLAY_H = HEIGHT - PAD_Y - 78
RADIUS = 80


def point_in_circle(px: float, py: float, cx: float, cy: float, r: float) -> bool:
    return (px - cx) ** 2 + (py - cy) ** 2 <= r * r


def draw_circle_button(canvas: tk.Canvas, cx: int, cy: int, radius: int) -> None:
    # Outer glow ring
    canvas.create_oval(
        cx - radius - 12,
        cy - radius - 12,
        cx + radius + 12,
        cy + radius + 12,
        fill="#2f0a0a",
        outline="",
    )
    # Main button
    canvas.create_oval(
        cx - radius,
        cy - radius,
        cx + radius,
        cy + radius,
        fill=CIRCLE_FILL,
        outline=CIRCLE_GLOW,
        width=3,
        tags=("coin_circle",),
    )
    # Inner highlight for premium look
    canvas.create_oval(
        cx - radius + 16,
        cy - radius + 10,
        cx + radius - 16,
        cy + radius - 22,
        fill="#d92a2a",
        outline="",
    )


def format_duration(total_seconds: int) -> str:
    secs = max(0, int(total_seconds))
    year = 365 * 24 * 60 * 60
    month = 30 * 24 * 60 * 60
    day = 24 * 60 * 60
    hour = 60 * 60
    minute = 60
    years, secs = divmod(secs, year)
    months, secs = divmod(secs, month)
    days, secs = divmod(secs, day)
    hours, secs = divmod(secs, hour)
    minutes, secs = divmod(secs, minute)
    return f"{years} years {months} months {days} days {hours} hours {minutes} minutes {secs} seconds"


def build_shoe(decks: int = 6) -> list[str]:
    cards = []
    ranks = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
    for _ in range(decks):
        for rank in ranks:
            cards.extend([rank] * 4)
    random.shuffle(cards)
    return cards


def card_value(rank: str) -> int:
    if rank == "A":
        return 11
    if rank in ("J", "Q", "K"):
        return 10
    return int(rank)


def hand_value(hand: list[str]) -> tuple[int, bool]:
    total = sum(card_value(c) for c in hand)
    aces = hand.count("A")
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    soft = "A" in hand and total <= 21 and sum(card_value(c) for c in hand) == total + 10
    return total, soft


def is_blackjack(hand: list[str]) -> bool:
    total, _ = hand_value(hand)
    return len(hand) == 2 and total == 21


def hand_text(hand: list[str], hide_hole: bool = False) -> str:
    if hide_hole and len(hand) > 1:
        show = [hand[0], "?"]
    else:
        show = hand
    return " ".join(show)


def main() -> None:
    root = tk.Tk()
    root.title("Kyrexie Casino")
    root.resizable(False, False)
    root.configure(bg=BG)

    (
        coins_saved,
        coinflip_wins_saved,
        coinflip_losses_saved,
        blackjack_wins_saved,
        blackjack_losses_saved,
        played_saved,
        workers_owned_saved,
        workers_running_saved,
    ) = load_state()
    player_address = load_or_create_player_address()
    claimed_transfers = load_claimed_transfers()
    incoming_added, incoming_count = process_incoming_transfers(player_address, claimed_transfers)
    coins = tk.IntVar(value=coins_saved)
    coinflip_wins = tk.IntVar(value=coinflip_wins_saved)
    coinflip_losses = tk.IntVar(value=coinflip_losses_saved)
    blackjack_wins = tk.IntVar(value=blackjack_wins_saved)
    blackjack_losses = tk.IntVar(value=blackjack_losses_saved)
    workers_owned = tk.IntVar(value=workers_owned_saved)
    workers_running = tk.BooleanVar(value=bool(workers_running_saved))
    played_saved_var = tk.IntVar(value=played_saved)
    session_start = time.time()
    if incoming_added > 0:
        coins.set(coins.get() + incoming_added)
    last_manual_click_at = 0.0

    title_font = tkfont.Font(family="Segoe UI", size=18, weight="bold")
    coin_font = tkfont.Font(family="Segoe UI", size=34, weight="bold")
    hint_font = tkfont.Font(family="Segoe UI", size=10)
    body_font = tkfont.Font(family="Segoe UI", size=12)
    button_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")

    tk.Frame(root, bg=ACCENT, height=4, width=WIDTH).pack(fill="x")

    toast_after_id: str | None = None
    toast_label = tk.Label(
        root,
        text="",
        font=button_font,
        fg=TEXT,
        bg="#2f1717",
        relief="flat",
        padx=12,
        pady=6,
    )

    def show_toast(message: str, bg_color: str) -> None:
        nonlocal toast_after_id
        toast_label.config(text=message, bg=bg_color)
        toast_label.place(relx=1.0, x=-14, y=14, anchor="ne")
        if toast_after_id is not None:
            root.after_cancel(toast_after_id)
        toast_after_id = root.after(1900, toast_label.place_forget)

    if incoming_count > 0:
        root.after(400, lambda: show_toast(f"Received +{incoming_added} coins from {incoming_count} transfer(s).", "#1f6b35"))

    page_clicker = tk.Frame(root, bg=BG)
    page_casino_menu = tk.Frame(root, bg=BG)
    page_hire = tk.Frame(root, bg=BG)
    page_send = tk.Frame(root, bg=BG)
    page_coin_flip = tk.Frame(root, bg=BG)
    page_blackjack = tk.Frame(root, bg=BG)
    page_stats = tk.Frame(root, bg=BG)
    page_clicker.pack(fill="both", expand=True)

    def show_page(page: tk.Frame) -> None:
        page_clicker.pack_forget()
        page_casino_menu.pack_forget()
        page_hire.pack_forget()
        page_send.pack_forget()
        page_coin_flip.pack_forget()
        page_blackjack.pack_forget()
        page_stats.pack_forget()
        page.pack(fill="both", expand=True)

    # Shared coin labels across all pages
    clicker_coin_label = tk.Label(page_clicker, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    casino_menu_coin_label = tk.Label(page_casino_menu, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    send_coin_label = tk.Label(page_send, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    coin_flip_coin_label = tk.Label(page_coin_flip, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    blackjack_coin_label = tk.Label(page_blackjack, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    stats_coin_label = tk.Label(page_stats, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)

    def fmt_coins(*_args: object) -> None:
        text = f"Coins: {coins.get()}"
        clicker_coin_label.config(text=text)
        casino_menu_coin_label.config(text=text)
        send_coin_label.config(text=text)
        coin_flip_coin_label.config(text=text)
        blackjack_coin_label.config(text=text)
        stats_coin_label.config(text=text)

    coins.trace_add("write", fmt_coins)

    # Clicker page
    tk.Label(
        page_clicker,
        text="Tap The Red Core",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(12, 2))

    clicker_coin_label.pack(pady=(0, 10))

    canvas = tk.Canvas(page_clicker, width=PLAY_W, height=PLAY_H, bg=PANEL, highlightthickness=0, bd=0)
    canvas.pack(pady=(12, 8), padx=PAD_X)
    canvas.create_rectangle(2, 2, PLAY_W - 2, PLAY_H - 2, outline=PANEL_BORDER, width=2)

    cx_c = PLAY_W // 2
    cy_c = PLAY_H // 2
    draw_circle_button(canvas, cx_c, cy_c, RADIUS)

    def on_click(event: tk.Event) -> None:
        nonlocal last_manual_click_at
        if point_in_circle(event.x, event.y, cx_c, cy_c, RADIUS):
            now = time.time()
            if now - last_manual_click_at < 0.5:
                return
            last_manual_click_at = now
            coins.set(coins.get() + 1)

    canvas.bind("<Button-1>", on_click)

    tk.Button(
        page_clicker,
        text="Casino",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=20,
        pady=8,
        command=lambda: show_page(page_casino_menu),
    ).pack(pady=(2, 4))

    tk.Button(
        page_clicker,
        text="Hire",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=28,
        pady=8,
        command=lambda: show_page(page_hire),
    ).pack(pady=(0, 4))

    tk.Button(
        page_clicker,
        text="Send Coins",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=14,
        pady=8,
        command=lambda: show_page(page_send),
    ).pack(pady=(0, 4))

    tk.Button(
        page_clicker,
        text="Stats",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=24,
        pady=8,
        command=lambda: show_page(page_stats),
    ).pack(pady=(0, 8))

    tk.Label(
        page_clicker,
        text="Each click on the red circle adds 1 coin",
        font=hint_font,
        fg=HINT,
        bg=BG,
    ).pack(pady=(0, 16))

    # Hire page
    tk.Label(
        page_hire,
        text="Hire Workers",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    hire_coin_label = tk.Label(page_hire, text="Coins: 0", font=coin_font, fg=TEXT, bg=BG)
    hire_coin_label.pack(pady=(0, 8))

    hire_card = tk.Frame(page_hire, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    hire_card.pack(padx=110, pady=(8, 10), fill="x")

    workers_label_var = tk.StringVar(value="")
    next_cost_var = tk.StringVar(value="")
    workers_state_var = tk.StringVar(value="")
    hire_message_var = tk.StringVar(value="")

    def next_worker_cost() -> int:
        return int(round(1000 * (1.5 ** workers_owned.get())))

    def refresh_hire_labels() -> None:
        workers_label_var.set(f"Workers hired: {workers_owned.get()}")
        next_cost_var.set(f"Next worker cost: {next_worker_cost()} coins")
        workers_state_var.set("Workers: RUNNING" if workers_running.get() else "Workers: STOPPED")
        hire_coin_label.config(text=f"Coins: {coins.get()}")
        toggle_workers_btn.config(text="Stop Workers" if workers_running.get() else "Start Workers")

    tk.Label(hire_card, textvariable=workers_label_var, font=body_font, fg=TEXT, bg=PANEL).pack(pady=(14, 6))
    tk.Label(hire_card, textvariable=next_cost_var, font=hint_font, fg=HINT, bg=PANEL).pack(pady=(0, 4))
    tk.Label(hire_card, textvariable=workers_state_var, font=hint_font, fg=HINT, bg=PANEL).pack(pady=(0, 10))

    def hire_worker() -> None:
        cost = next_worker_cost()
        if coins.get() < cost:
            hire_message_var.set(f"Need {cost} coins for next worker.")
            show_toast("Not enough coins to hire.", "#5a2222")
            return
        coins.set(coins.get() - cost)
        workers_owned.set(workers_owned.get() + 1)
        hire_message_var.set(f"Hired worker #{workers_owned.get()} for {cost} coins.")
        show_toast("Worker hired!", "#1f6b35")
        refresh_hire_labels()

    def toggle_workers() -> None:
        if workers_owned.get() <= 0:
            hire_message_var.set("Hire at least one worker first.")
            show_toast("No workers to start.", "#5a2222")
            return
        workers_running.set(not workers_running.get())
        hire_message_var.set("Workers started." if workers_running.get() else "Workers stopped.")
        show_toast("Workers running." if workers_running.get() else "Workers stopped.", "#5a4a22")
        refresh_hire_labels()

    btn_row = tk.Frame(hire_card, bg=PANEL)
    btn_row.pack(pady=(0, 8))

    tk.Button(
        btn_row,
        text="Hire Worker",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        padx=16,
        pady=8,
        command=hire_worker,
    ).pack(side="left", padx=5)

    toggle_workers_btn = tk.Button(
        btn_row,
        text="Start Workers",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=16,
        pady=8,
        command=toggle_workers,
    )
    toggle_workers_btn.pack(side="left", padx=5)

    tk.Label(hire_card, textvariable=hire_message_var, font=hint_font, fg=HINT, bg=PANEL).pack(pady=(0, 14))

    tk.Button(
        page_hire,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_clicker),
    ).pack(pady=(4, 16))

    workers_owned.trace_add("write", lambda *_: refresh_hire_labels())
    workers_running.trace_add("write", lambda *_: refresh_hire_labels())
    coins.trace_add("write", lambda *_: refresh_hire_labels())
    refresh_hire_labels()

    # Send coins page
    tk.Label(
        page_send,
        text="Send Coins",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    send_coin_label.pack(pady=(0, 8))

    send_card = tk.Frame(page_send, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    send_card.pack(padx=80, pady=(8, 10), fill="x")

    tk.Label(send_card, text="Your Address", font=body_font, fg=TEXT, bg=PANEL).pack(pady=(14, 4))
    addr_entry = tk.Entry(
        send_card,
        font=hint_font,
        justify="center",
        bg="#241414",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        width=34,
        readonlybackground="#241414",
        disabledforeground=TEXT,
    )
    addr_entry.insert(0, player_address)
    addr_entry.config(state="readonly")
    addr_entry.pack(pady=(0, 10))

    def copy_address() -> None:
        root.clipboard_clear()
        root.clipboard_append(player_address)
        send_status_var.set("Address copied to clipboard.")
        show_toast("Address copied.", "#1f6b35")

    tk.Button(
        send_card,
        text="Copy My Address",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=12,
        pady=6,
        command=copy_address,
    ).pack(pady=(0, 10))

    send_amount_var = tk.StringVar(value="0")
    send_target_var = tk.StringVar(value="")
    send_status_var = tk.StringVar(value=f"Outgoing transfer files are saved in: {OUTGOING_DIR}")

    tk.Label(send_card, text="Amount", font=body_font, fg=TEXT, bg=PANEL).pack(pady=(0, 4))
    tk.Entry(
        send_card,
        textvariable=send_amount_var,
        font=body_font,
        justify="center",
        bg="#241414",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        width=14,
    ).pack(pady=(0, 8))

    tk.Label(send_card, text="Recipient Address", font=body_font, fg=TEXT, bg=PANEL).pack(pady=(0, 4))
    tk.Entry(
        send_card,
        textvariable=send_target_var,
        font=hint_font,
        justify="center",
        bg="#241414",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        width=34,
    ).pack(pady=(0, 10))

    def create_transfer_file() -> None:
        try:
            amount = int(send_amount_var.get().strip() or "0")
        except ValueError:
            send_status_var.set("Amount must be a whole number.")
            show_toast("Invalid amount.", "#5a2222")
            return
        target = send_target_var.get().strip()
        if amount <= 0:
            send_status_var.set("Amount must be above 0.")
            show_toast("Invalid amount.", "#5a2222")
            return
        if amount > coins.get():
            send_status_var.set("You do not have enough coins.")
            show_toast("Not enough coins.", "#5a2222")
            return
        if not target.startswith("KYX-") or len(target) < 12:
            send_status_var.set("Recipient address is not valid.")
            show_toast("Invalid recipient address.", "#5a2222")
            return
        if target == player_address:
            send_status_var.set("You cannot send coins to yourself.")
            show_toast("Cannot send to yourself.", "#5a2222")
            return

        tx_id = uuid.uuid4().hex
        created_at = int(time.time())
        sig = transfer_signature(tx_id, player_address, target, amount, created_at)
        payload = {
            "tx_id": tx_id,
            "from": player_address,
            "to": target,
            "amount": amount,
            "created_at": created_at,
            "sig": sig,
        }
        try:
            OUTGOING_DIR.mkdir(parents=True, exist_ok=True)
            file_path = OUTGOING_DIR / f"transfer_{tx_id}.kyxcoin"
            file_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            send_status_var.set("Failed to create transfer file.")
            show_toast("Could not create transfer file.", "#7a1f1f")
            return

        coins.set(coins.get() - amount)
        send_status_var.set(
            f"Transfer file created: {file_path.name} (share this file with the recipient)."
        )
        show_toast(f"Sent {amount} coins to file.", "#1f6b35")

    def pick_transfer_file() -> None:
        selected = filedialog.askopenfilename(
            title="Select transfer file",
            filetypes=[("Kyrexie Coin Transfer", "*.kyxcoin"), ("All files", "*.*")],
            initialdir=str(get_desktop_dir()),
        )
        if not selected:
            return
        path = Path(selected)
        amount = claim_transfer_file(path, player_address, claimed_transfers)
        if amount <= 0:
            send_status_var.set("Invalid transfer, wrong address, or already used.")
            show_toast("Transfer rejected.", "#7a1f1f")
            return
        coins.set(coins.get() + amount)
        send_status_var.set(f"Transfer claimed from file: +{amount} coins.")
        show_toast(f"Received +{amount} coins!", "#1f6b35")
        try:
            path.unlink()
        except OSError:
            pass

    send_btn_row = tk.Frame(send_card, bg=PANEL)
    send_btn_row.pack(pady=(0, 8))

    tk.Button(
        send_btn_row,
        text="Create Transfer File",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        padx=14,
        pady=8,
        command=create_transfer_file,
    ).pack(side="left", padx=5)

    tk.Button(
        send_btn_row,
        text="Pick Transfer File",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=14,
        pady=8,
        command=pick_transfer_file,
    ).pack(side="left", padx=5)

    tk.Label(
        send_card,
        textvariable=send_status_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
        wraplength=560,
        justify="center",
    ).pack(pady=(0, 14))

    tk.Button(
        page_send,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_clicker),
    ).pack(pady=(4, 16))

    # Casino menu page
    tk.Label(
        page_casino_menu,
        text="Casino Games",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    casino_menu_coin_label.pack(pady=(0, 10))

    menu_card = tk.Frame(page_casino_menu, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    menu_card.pack(padx=150, pady=(12, 12), fill="x")

    tk.Label(
        menu_card,
        text="Choose a game",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(18, 10))

    tk.Button(
        menu_card,
        text="Coin Flip (50 / 50)",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        padx=16,
        pady=10,
        command=lambda: show_page(page_coin_flip),
    ).pack(pady=(0, 8))

    tk.Button(
        menu_card,
        text="American Blackjack",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        padx=16,
        pady=10,
        command=lambda: show_page(page_blackjack),
    ).pack(pady=(0, 8))

    tk.Label(
        menu_card,
        text="More games coming soon...",
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 12))

    tk.Button(
        page_casino_menu,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_clicker),
    ).pack(pady=(4, 16))

    # Stats page
    tk.Label(
        page_stats,
        text="Stats",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    stats_coin_label.pack(pady=(0, 8))

    stats_card = tk.Frame(page_stats, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    stats_card.pack(padx=100, pady=(10, 10), fill="x")

    coinflip_stats_var = tk.StringVar(value="")
    blackjack_stats_var = tk.StringVar(value="")
    total_stats_var = tk.StringVar(value="")
    play_time_var = tk.StringVar(value="")

    tk.Label(
        stats_card,
        text="Coin Flip Stats",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(14, 6))

    tk.Label(
        stats_card,
        textvariable=coinflip_stats_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 8))

    tk.Label(
        stats_card,
        text="Blackjack Stats",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(0, 6))

    tk.Label(
        stats_card,
        textvariable=blackjack_stats_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 8))

    tk.Label(
        stats_card,
        text="All Games Combined",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(0, 6))

    tk.Label(
        stats_card,
        textvariable=total_stats_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 8))

    tk.Label(
        stats_card,
        text="Total Time Played",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(0, 6))

    tk.Label(
        stats_card,
        textvariable=play_time_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 14))

    def refresh_stats() -> None:
        cfw = coinflip_wins.get()
        cfl = coinflip_losses.get()
        bjw = blackjack_wins.get()
        bjl = blackjack_losses.get()
        cf_games = cfw + cfl
        bj_games = bjw + bjl
        total_wins = cfw + bjw
        total_losses = cfl + bjl
        total_games = total_wins + total_losses

        if cf_games > 0:
            cf_win_pct = (cfw / cf_games) * 100
            cf_loss_pct = (cfl / cf_games) * 100
        else:
            cf_win_pct = 0.0
            cf_loss_pct = 0.0
        if bj_games > 0:
            bj_win_pct = (bjw / bj_games) * 100
            bj_loss_pct = (bjl / bj_games) * 100
        else:
            bj_win_pct = 0.0
            bj_loss_pct = 0.0
        if total_games > 0:
            total_win_pct = (total_wins / total_games) * 100
            total_loss_pct = (total_losses / total_games) * 100
        else:
            total_win_pct = 0.0
            total_loss_pct = 0.0
        coinflip_stats_var.set(
            f"Wins: {cfw} ({cf_win_pct:.1f}%)   Losses: {cfl} ({cf_loss_pct:.1f}%)"
        )
        blackjack_stats_var.set(
            f"Wins: {bjw} ({bj_win_pct:.1f}%)   Losses: {bjl} ({bj_loss_pct:.1f}%)"
        )
        total_stats_var.set(
            f"Total Wins: {total_wins} ({total_win_pct:.1f}%)   Total Losses: {total_losses} ({total_loss_pct:.1f}%)   Total Games: {total_games}"
        )
        elapsed_now = played_saved_var.get() + int(time.time() - session_start)
        play_time_var.set(format_duration(elapsed_now))

    def tick_stats_time() -> None:
        refresh_stats()
        root.after(1000, tick_stats_time)

    coinflip_wins.trace_add("write", lambda *_: refresh_stats())
    coinflip_losses.trace_add("write", lambda *_: refresh_stats())
    blackjack_wins.trace_add("write", lambda *_: refresh_stats())
    blackjack_losses.trace_add("write", lambda *_: refresh_stats())
    refresh_stats()
    tick_stats_time()

    tk.Button(
        page_stats,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_clicker),
    ).pack(pady=(4, 16))

    # Coin flip page
    tk.Label(
        page_coin_flip,
        text="Coin Flip (50 / 50)",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    coin_flip_coin_label.pack(pady=(0, 8))

    card = tk.Frame(page_coin_flip, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    card.pack(padx=110, pady=(8, 10), fill="x")

    tk.Label(
        card,
        text="Enter your bet:",
        font=body_font,
        fg=TEXT,
        bg=PANEL,
    ).pack(pady=(14, 6))

    bet_var = tk.StringVar(value="0")
    result_var = tk.StringVar(value="")
    entry = tk.Entry(
        card,
        textvariable=bet_var,
        font=body_font,
        justify="center",
        bg="#241414",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        width=12,
    )
    entry.pack(pady=(0, 10))

    quick_row = tk.Frame(card, bg=PANEL)
    quick_row.pack(pady=(0, 8))

    stats_label = tk.Label(
        card,
        text="Wins: 0   Losses: 0",
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    )
    stats_label.pack(pady=(0, 8))

    def fmt_stats(*_args: object) -> None:
        stats_label.config(text=f"Wins: {coinflip_wins.get()}   Losses: {coinflip_losses.get()}")

    coinflip_wins.trace_add("write", fmt_stats)
    coinflip_losses.trace_add("write", fmt_stats)
    fmt_stats()

    def read_bet() -> int:
        try:
            return max(0, int(bet_var.get().strip() or "0"))
        except ValueError:
            return 0

    def set_bet(value: int) -> None:
        bet_var.set(str(max(0, min(value, coins.get()))))

    def apply_quick(mode: str) -> None:
        current = read_bet()
        if mode == "all":
            set_bet(coins.get())
        elif mode == "half":
            set_bet(current // 2)
        elif mode == "2x":
            set_bet(current * 2)

    for label, mode in (("All", "all"), ("Half", "half"), ("2x", "2x")):
        tk.Button(
            quick_row,
            text=label,
            font=button_font,
            fg=TEXT,
            bg="#3a1111",
            activebackground="#5a1616",
            activeforeground=TEXT,
            relief="flat",
            width=8,
            command=lambda m=mode: apply_quick(m),
        ).pack(side="left", padx=5)

    def play_coin_flip() -> None:
        bet = read_bet()
        if bet <= 0:
            result_var.set("Enter a bet above 0.")
            show_toast("Invalid bet amount.", "#5a2222")
            return
        if bet > coins.get():
            result_var.set("Bet cannot be higher than your coins.")
            show_toast("Bet is higher than your coins.", "#5a2222")
            return
        if random.random() < 0.5:
            coins.set(coins.get() + bet)
            coinflip_wins.set(coinflip_wins.get() + 1)
            result_var.set(f"You won {bet} coins!")
            show_toast(f"You WON {bet} coins!", "#1f6b35")
        else:
            coins.set(coins.get() - bet)
            coinflip_losses.set(coinflip_losses.get() + 1)
            result_var.set(f"You lost {bet} coins.")
            show_toast(f"You LOST {bet} coins.", "#7a1f1f")

    tk.Button(
        card,
        text="Flip Coin",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        padx=16,
        pady=8,
        command=play_coin_flip,
    ).pack(pady=(4, 10))

    tk.Label(
        card,
        textvariable=result_var,
        font=body_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 14))

    bottom_row = tk.Frame(page_coin_flip, bg=BG)
    bottom_row.pack(pady=(4, 16))

    tk.Button(
        bottom_row,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_casino_menu),
    ).pack(side="left", padx=8)

    tk.Label(
        bottom_row,
        text="Win = +bet, Lose = -bet",
        font=hint_font,
        fg=HINT,
        bg=BG,
    ).pack(side="left", padx=8)

    # Blackjack page
    tk.Label(
        page_blackjack,
        text="American Blackjack",
        font=title_font,
        fg=TEXT,
        bg=BG,
    ).pack(pady=(14, 2))

    blackjack_coin_label.pack(pady=(0, 8))

    bj_card = tk.Frame(page_blackjack, bg=PANEL, highlightbackground=PANEL_BORDER, highlightthickness=2)
    bj_card.pack(padx=80, pady=(8, 8), fill="x")

    dealer_var = tk.StringVar(value="Dealer: -")
    player_var = tk.StringVar(value="Player: -")
    bj_status_var = tk.StringVar(value="Press Deal to start.")
    bj_bet_var = tk.StringVar(value="10")

    tk.Label(bj_card, textvariable=dealer_var, font=body_font, fg=TEXT, bg=PANEL, anchor="w").pack(
        fill="x", padx=14, pady=(14, 4)
    )
    tk.Label(bj_card, textvariable=player_var, font=body_font, fg=TEXT, bg=PANEL, anchor="w").pack(
        fill="x", padx=14, pady=(0, 10)
    )

    bet_row = tk.Frame(bj_card, bg=PANEL)
    bet_row.pack(pady=(0, 8))
    tk.Label(bet_row, text="Bet:", font=body_font, fg=TEXT, bg=PANEL).pack(side="left", padx=(0, 6))
    tk.Entry(
        bet_row,
        textvariable=bj_bet_var,
        font=body_font,
        justify="center",
        bg="#241414",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        width=10,
    ).pack(side="left")

    action_row = tk.Frame(bj_card, bg=PANEL)
    action_row.pack(pady=(0, 8))
    action_row2 = tk.Frame(bj_card, bg=PANEL)
    action_row2.pack(pady=(0, 8))

    tk.Label(
        bj_card,
        textvariable=bj_status_var,
        font=hint_font,
        fg=HINT,
        bg=PANEL,
    ).pack(pady=(0, 14))

    shoe = build_shoe()
    dealer_hand: list[str] = []
    player_hands: list[dict[str, object]] = []
    active_hand_idx = 0
    bj_round_live = False
    dealer_revealed = False

    def draw_card() -> str:
        nonlocal shoe
        if len(shoe) < 52:
            shoe = build_shoe()
        return shoe.pop()

    def same_rank_for_split(a: str, b: str) -> bool:
        ten_vals = {"10", "J", "Q", "K"}
        if a in ten_vals and b in ten_vals:
            return True
        return a == b

    def current_hand() -> dict[str, object] | None:
        if not player_hands or active_hand_idx >= len(player_hands):
            return None
        return player_hands[active_hand_idx]

    def update_blackjack_view() -> None:
        if dealer_hand:
            if dealer_revealed:
                d_total, _ = hand_value(dealer_hand)
                dealer_var.set(f"Dealer: {hand_text(dealer_hand)}   Total: {d_total}")
            else:
                d_up = card_value(dealer_hand[0]) if dealer_hand else 0
                dealer_var.set(f"Dealer: {hand_text(dealer_hand, hide_hole=True)}   Showing: {d_up}")
        else:
            dealer_var.set("Dealer: -")

        if player_hands:
            lines = []
            for i, hand in enumerate(player_hands, start=1):
                cards = hand["cards"]
                total, _ = hand_value(cards)
                marker = "-> " if (i - 1) == active_hand_idx and bj_round_live else "   "
                lines.append(f"{marker}Hand {i}: {hand_text(cards)}   Total: {total}   Bet: {hand['bet']}")
            player_var.set("Player:\n" + "\n".join(lines))
        else:
            player_var.set("Player: -")

        hand = current_hand()
        can_act = bj_round_live and hand is not None
        deal_btn.config(state="disabled" if bj_round_live else "normal")
        hit_btn.config(state="normal" if can_act else "disabled")
        stand_btn.config(state="normal" if can_act else "disabled")
        can_double = (
            can_act
            and len(hand["cards"]) == 2
            and coins.get() >= int(hand["bet"])
            and not bool(hand["doubled"])
        )
        double_btn.config(state="normal" if can_double else "disabled")
        can_split = (
            can_act
            and len(hand["cards"]) == 2
            and coins.get() >= int(hand["bet"])
            and same_rank_for_split(hand["cards"][0], hand["cards"][1])
            and len(player_hands) < 4
        )
        split_btn.config(state="normal" if can_split else "disabled")

    def finish_round() -> None:
        nonlocal bj_round_live, dealer_revealed
        bj_round_live = False
        dealer_revealed = True
        d_total, d_soft = hand_value(dealer_hand)
        while d_total < 17:
            dealer_hand.append(draw_card())
            d_total, d_soft = hand_value(dealer_hand)
        # Dealer stands on all 17s (including soft 17)

        wins_this = 0
        losses_this = 0
        pushes = 0
        for hand in player_hands:
            cards = hand["cards"]
            bet = int(hand["bet"])
            p_total, _ = hand_value(cards)
            if p_total > 21:
                losses_this += 1
            elif d_total > 21 or p_total > d_total:
                coins.set(coins.get() + bet * 2)
                wins_this += 1
            elif p_total == d_total:
                coins.set(coins.get() + bet)
                pushes += 1
            else:
                losses_this += 1

        if wins_this:
            blackjack_wins.set(blackjack_wins.get() + wins_this)
        if losses_this:
            blackjack_losses.set(blackjack_losses.get() + losses_this)
        bj_status_var.set(f"Round over - Wins: {wins_this}, Losses: {losses_this}, Pushes: {pushes}")
        if wins_this > losses_this:
            show_toast("Blackjack round won!", "#1f6b35")
        elif losses_this > wins_this:
            show_toast("Blackjack round lost.", "#7a1f1f")
        else:
            show_toast("Blackjack push round.", "#5a4a22")
        update_blackjack_view()

    def move_to_next_hand() -> None:
        nonlocal active_hand_idx
        while active_hand_idx < len(player_hands) and bool(player_hands[active_hand_idx]["done"]):
            active_hand_idx += 1
        if active_hand_idx >= len(player_hands):
            finish_round()
        else:
            update_blackjack_view()

    def start_blackjack_round() -> None:
        nonlocal dealer_hand, player_hands, active_hand_idx, bj_round_live, dealer_revealed
        try:
            base_bet = max(1, int(bj_bet_var.get().strip() or "0"))
        except ValueError:
            bj_status_var.set("Enter a valid bet number.")
            show_toast("Invalid blackjack bet.", "#5a2222")
            return
        if base_bet > coins.get():
            bj_status_var.set("Bet cannot be higher than your coins.")
            show_toast("Blackjack bet too high.", "#5a2222")
            return

        coins.set(coins.get() - base_bet)
        dealer_hand = [draw_card(), draw_card()]
        player_hands = [
            {"cards": [draw_card(), draw_card()], "bet": base_bet, "done": False, "doubled": False, "split_aces": False}
        ]
        active_hand_idx = 0
        bj_round_live = True
        dealer_revealed = False

        dealer_has_blackjack = is_blackjack(dealer_hand)
        player_has_blackjack = is_blackjack(player_hands[0]["cards"])
        if dealer_has_blackjack:
            dealer_revealed = True
            bj_round_live = False
            if player_has_blackjack:
                coins.set(coins.get() + base_bet)
                bj_status_var.set("Push: both have blackjack.")
                show_toast("Push on blackjack.", "#5a4a22")
            else:
                blackjack_losses.set(blackjack_losses.get() + 1)
                bj_status_var.set("Dealer blackjack. You lose.")
                show_toast("Dealer blackjack.", "#7a1f1f")
            update_blackjack_view()
            return
        if player_has_blackjack:
            bj_round_live = False
            dealer_revealed = True
            payout = base_bet + ((base_bet * 3) // 2)
            coins.set(coins.get() + payout)
            blackjack_wins.set(blackjack_wins.get() + 1)
            bj_status_var.set("Blackjack! Paid 3:2.")
            show_toast("BLACKJACK! Paid 3:2", "#1f6b35")
            update_blackjack_view()
            return

        bj_status_var.set("Round started. Choose Hit, Stand, Double, or Split.")
        update_blackjack_view()

    def bj_hit() -> None:
        hand = current_hand()
        if hand is None or not bj_round_live:
            return
        hand["cards"].append(draw_card())
        total, _ = hand_value(hand["cards"])
        if total >= 21 or bool(hand["split_aces"]):
            hand["done"] = True
            move_to_next_hand()
        else:
            update_blackjack_view()

    def bj_stand() -> None:
        hand = current_hand()
        if hand is None or not bj_round_live:
            return
        hand["done"] = True
        move_to_next_hand()

    def bj_double() -> None:
        hand = current_hand()
        if hand is None or not bj_round_live:
            return
        if len(hand["cards"]) != 2 or coins.get() < int(hand["bet"]):
            return
        coins.set(coins.get() - int(hand["bet"]))
        hand["bet"] = int(hand["bet"]) * 2
        hand["doubled"] = True
        hand["cards"].append(draw_card())
        hand["done"] = True
        move_to_next_hand()

    def bj_split() -> None:
        nonlocal active_hand_idx
        hand = current_hand()
        if hand is None or not bj_round_live:
            return
        cards = hand["cards"]
        if len(cards) != 2 or coins.get() < int(hand["bet"]) or not same_rank_for_split(cards[0], cards[1]):
            return
        if len(player_hands) >= 4:
            return
        base_bet = int(hand["bet"])
        coins.set(coins.get() - base_bet)
        c1, c2 = cards[0], cards[1]
        hand_a = {"cards": [c1, draw_card()], "bet": base_bet, "done": False, "doubled": False, "split_aces": c1 == "A"}
        hand_b = {"cards": [c2, draw_card()], "bet": base_bet, "done": False, "doubled": False, "split_aces": c2 == "A"}
        if hand_a["split_aces"]:
            hand_a["done"] = True
        if hand_b["split_aces"]:
            hand_b["done"] = True
        player_hands[active_hand_idx : active_hand_idx + 1] = [hand_a, hand_b]
        move_to_next_hand()
        update_blackjack_view()

    deal_btn = tk.Button(
        action_row,
        text="Deal",
        font=button_font,
        fg=TEXT,
        bg=ACCENT,
        activebackground="#ff2d34",
        activeforeground=TEXT,
        relief="flat",
        width=9,
        command=start_blackjack_round,
    )
    deal_btn.pack(side="left", padx=5)

    hit_btn = tk.Button(
        action_row, text="Hit", font=button_font, fg=TEXT, bg="#3a1111", activebackground="#5a1616", activeforeground=TEXT, relief="flat", width=9, command=bj_hit
    )
    hit_btn.pack(side="left", padx=5)

    stand_btn = tk.Button(
        action_row, text="Stand", font=button_font, fg=TEXT, bg="#3a1111", activebackground="#5a1616", activeforeground=TEXT, relief="flat", width=9, command=bj_stand
    )
    stand_btn.pack(side="left", padx=5)

    double_btn = tk.Button(
        action_row2, text="Double", font=button_font, fg=TEXT, bg="#3a1111", activebackground="#5a1616", activeforeground=TEXT, relief="flat", width=9, command=bj_double
    )
    double_btn.pack(side="left", padx=5)

    split_btn = tk.Button(
        action_row2, text="Split", font=button_font, fg=TEXT, bg="#3a1111", activebackground="#5a1616", activeforeground=TEXT, relief="flat", width=9, command=bj_split
    )
    split_btn.pack(side="left", padx=5)

    tk.Button(
        action_row2,
        text="Back",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        width=9,
        command=lambda: show_page(page_casino_menu),
    ).pack(side="left", padx=5)

    update_blackjack_view()

    tk.Button(
        page_blackjack,
        text="Back To Casino Menu",
        font=button_font,
        fg=TEXT,
        bg="#3a1111",
        activebackground="#5a1616",
        activeforeground=TEXT,
        relief="flat",
        padx=18,
        pady=7,
        command=lambda: show_page(page_casino_menu),
    ).pack(pady=(2, 16))

    def worker_tick() -> None:
        if workers_running.get() and workers_owned.get() > 0:
            coins.set(coins.get() + workers_owned.get())
        root.after(1000, worker_tick)

    def auto_scan_desktop_transfers() -> None:
        desktop = get_desktop_dir()
        claimed_any = 0
        claimed_total = 0
        for path in desktop.glob("transfer_*.kyxcoin"):
            amount = claim_transfer_file(path, player_address, claimed_transfers)
            if amount > 0:
                claimed_any += 1
                claimed_total += amount
                try:
                    path.unlink()
                except OSError:
                    pass
        if claimed_total > 0:
            coins.set(coins.get() + claimed_total)
            send_status_var.set(f"Auto-imported {claimed_any} transfer file(s): +{claimed_total} coins.")
            show_toast(f"Auto received +{claimed_total} coins!", "#1f6b35")
        root.after(3000, auto_scan_desktop_transfers)

    fmt_coins()
    worker_tick()
    auto_scan_desktop_transfers()

    def on_quit() -> None:
        total_played = played_saved_var.get() + int(time.time() - session_start)
        save_state(
            coins.get(),
            coinflip_wins.get(),
            coinflip_losses.get(),
            blackjack_wins.get(),
            blackjack_losses.get(),
            total_played,
            workers_owned.get(),
            1 if workers_running.get() else 0,
        )
        save_claimed_transfers(claimed_transfers)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_quit)

    root.mainloop()
    sys.exit(0)


if __name__ == "__main__":
    main()
