import os
import sqlite3
import random
import logging
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import telebot
from apscheduler.schedulers.background import BackgroundScheduler

# ==================================
# CONFIGURATION
# ==================================

TOKEN = os.getenv("BOT_TOKEN") or "9010444745:AAF3HBxhTNqaW-74Lk8Q-Z8gCyPvTCIYYHg"
ADMIN_IDS = {
    int(x.strip())
    for x in (os.getenv("ADMIN_IDS") or "8614440597").split(",")
    if x.strip().isdigit()
}

if not TOKEN:
    raise ValueError("BOT_TOKEN missing")

if not ADMIN_IDS:
    raise ValueError("ADMIN_IDS missing")

bot = telebot.TeleBot(TOKEN)
TZ = ZoneInfo("Asia/Kolkata")
DB = "algo_bot.db"
DAILY_COUNT = 5  # 5 Open + 5 Close Fallback + 5 Matching Jodi

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# Complete A-to-Z Knowledge: 0-9 Open, 0-9 Close, and 00-99 (100 Jodis)
OPEN_DIGITS = list(range(10))
CLOSE_DIGITS = list(range(10))
ALL_JODIS = [f"{o}{c}" for o in OPEN_DIGITS for c in CLOSE_DIGITS]

# Recent Chart History (latest result at the end: 23-12-2026 = "73")
CHART_HISTORY = [
    "78", "92", "30", "92", "69", "65",
    "79", "39", "67", "71", "74", "80",
    "56", "63", "11", "45", "37", "82",
    "31", "67", "01", "77", "74", "66",
    "62", "50", "84", "62", "83", "99",
    "46", "92", "73", "60", "62",
]

# Aaj (23-12-2026) ke diye hue 5 Open (no-repeat rotation ke liye)
LAST_GIVEN_OPEN = [5, 1, 2, 3, 0]


def calculate_balanced_open(chart_history, last_given_open=None, lookback=24):
    # Saare 10 digits: 1 se 9 aur 0
    ALL_DIGITS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]

    # Sirf pichle 4 week (24 results) ka fresh data
    recent_history = [r for r in chart_history[-lookback:] if len(r) == 2 and r.isdigit()]
    recent_opens = [int(r[0]) for r in recent_history]
    freq = Counter(recent_opens)

    # Har digit ka gap nikalo (kitne din se Open nahi aaya)
    last_seen_gap = {}
    for d in ALL_DIGITS:
        gap = len(recent_opens)
        for i, val in enumerate(reversed(recent_opens)):
            if val == d:
                gap = i
                break
        last_seen_gap[d] = gap

    last_actual_open = recent_opens[-1] if recent_opens else None

    candidates = []
    for d in ALL_DIGITS:
        # 1. Frequency score (kam aaya = better)
        score = freq.get(d, 0) * 1.4

        # 2. Gap bonus (jitne din se miss hai, utna strong chance)
        score -= last_seen_gap[d] * 0.6

        # 3. Flexible anti-repeat (normally alag 5 dega, par strong gap ho to wapas de sakta hai)
        if last_given_open and d in last_given_open:
            score += 2.2

        # 4. Kal ke actual result digit ko halka avoid
        if last_actual_open is not None and d == last_actual_open:
            score += 1.5

        candidates.append((score, last_seen_gap[d], d))

    # Best 5 digits select karo aur clean order mein return karo
    candidates.sort(key=lambda x: (x[0], -x[1], x[2]))
    return sorted([d for _, _, d in candidates[:DAILY_COUNT]])


# ==================================
# DATABASE
# ==================================

def connect_db():
    return sqlite3.connect(DB, timeout=30)


def init_db():
    with connect_db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS subscribers (
                chat_id INTEGER PRIMARY KEY,
                chat_type TEXT,
                active INTEGER DEFAULT 1
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS daily_numbers (
                day TEXT PRIMARY KEY,
                numbers TEXT NOT NULL,
                closes TEXT,
                jodis TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS real_results (
                day TEXT PRIMARY KEY,
                jodi TEXT NOT NULL
            )
        """)

        cols = [r[1] for r in con.execute("PRAGMA table_info(daily_numbers)").fetchall()]
        if "closes" not in cols:
            con.execute("ALTER TABLE daily_numbers ADD COLUMN closes TEXT")
        if "jodis" not in cols:
            con.execute("ALTER TABLE daily_numbers ADD COLUMN jodis TEXT")


def today_key():
    return datetime.now(TZ).strftime("%Y-%m-%d")


def yesterday_key(day_str=None):
    base = datetime.strptime(day_str, "%Y-%m-%d") if day_str else datetime.now(TZ)
    return (base - timedelta(days=1)).strftime("%Y-%m-%d")


def get_full_history():
    combined = list(CHART_HISTORY)
    with connect_db() as con:
        rows = con.execute("SELECT jodi FROM real_results ORDER BY day ASC").fetchall()
        for (jodi,) in rows:
            if jodi in ALL_JODIS:
                combined.append(jodi)
    return combined


def get_last_real_jodi():
    with connect_db() as con:
        row = con.execute(
            "SELECT day, jodi FROM real_results ORDER BY day DESC LIMIT 1"
        ).fetchone()
        if row:
            return row[0], row[1]
    return "25-12-2026", CHART_HISTORY[-1]


def get_numbers(day=None):
    day = day or today_key()

    with connect_db() as con:
        row = con.execute(
            "SELECT numbers, closes, jodis FROM daily_numbers WHERE day=?",
            (day,)
        ).fetchone()

        if row and row[0] and row[1] and row[2]:
            open_nums = [int(x) for x in row[0].split(",") if x.strip().isdigit()]
            close_nums = [int(x) for x in row[1].split(",") if x.strip().isdigit()]
            jodi_list = [x.strip() for x in row[2].split(",") if x.strip()]
            return open_nums, close_nums, jodi_list

    exclude_open = set(LAST_GIVEN_OPEN)
    exclude_close = set()

    with connect_db() as con:
        prev_day = yesterday_key(day)
        prev_row = con.execute(
            "SELECT numbers, closes FROM daily_numbers WHERE day=?",
            (prev_day,)
        ).fetchone()
        if prev_row:
            if prev_row[0]:
                exclude_open.update(int(x) for x in prev_row[0].split(",") if x.strip().isdigit())
            if prev_row[1]:
                exclude_close.update(int(x) for x in prev_row[1].split(",") if x.strip().isdigit())

    _, last_jodi = get_last_real_jodi()
    if len(last_jodi) == 2 and last_jodi.isdigit():
        exclude_close.add(int(last_jodi[1]))

    history_list = get_full_history()

    # 5 Unique Balanced, Gap-Aware & Flexible Non-Repeating Open Digits
    open_nums = calculate_balanced_open(history_list, last_given_open=exclude_open, lookback=24)

    # Close fallback = same 5 Open digits
    close_nums = list(open_nums)

    # 5 Matching Jodi (First digit = Open, Second digit = shuffled Close pool)
    close_freq = {n: 0 for n in CLOSE_DIGITS}
    for jodi in history_list[-24:]:
        if len(jodi) == 2 and jodi.isdigit():
            close_freq[int(jodi[1])] += 1

    close_pool = [n for n in CLOSE_DIGITS if n not in exclude_close]
    if len(close_pool) < DAILY_COUNT:
        close_pool = list(CLOSE_DIGITS)
    random.shuffle(close_pool)
    close_pool.sort(key=lambda n: close_freq[n])
    jodi_close = close_pool[:DAILY_COUNT]
    random.shuffle(jodi_close)
    jodi_list = [f"{o}{c}" for o, c in zip(open_nums, jodi_close)]

    with connect_db() as con:
        con.execute(
            """
            INSERT OR REPLACE INTO daily_numbers(day, numbers, closes, jodis)
            VALUES(?,?,?,?)
            """,
            (
                day,
                ",".join(map(str, open_nums)),
                ",".join(map(str, close_nums)),
                ",".join(jodi_list),
            )
        )

    return open_nums, close_nums, jodi_list


def format_open_close_jodi(open_nums, close_nums, jodi_list):
    open_line = "  |  ".join(str(n) for n in open_nums)
    jodi_line = "  |  ".join(j for j in jodi_list)
    pair_lines = "\n".join(f"🔹 Open {o}  ➜  Jodi {j}" for o, j in zip(open_nums, jodi_list))
    return (
        f"🎯 Open (5):   {open_line}\n"
        f"🔒 Close Fallback: Same as Open (sirf Open miss hone par)\n"
        f"🔥 Jodi (5):   {jodi_line}\n\n"
        f"{pair_lines}"
    )


def is_available():
    now = datetime.now(TZ)
    return now.weekday() <= 5 and 10 <= now.hour < 13


# ==================================
# SUBSCRIBERS
# ==================================

def add_subscriber(chat):
    with connect_db() as con:
        con.execute("""
            INSERT INTO subscribers(chat_id, chat_type, active)
            VALUES(?,?,1)
            ON CONFLICT(chat_id)
            DO UPDATE SET active=1, chat_type=excluded.chat_type
        """, (chat.id, chat.type))


def remove_subscriber(chat_id):
    with connect_db() as con:
        con.execute(
            "UPDATE subscribers SET active=0 WHERE chat_id=?",
            (chat_id,)
        )


def get_subscribers():
    with connect_db() as con:
        return con.execute(
            "SELECT chat_id FROM subscribers WHERE active=1"
        ).fetchall()


# ==================================
# MESSAGE SENDING
# ==================================

def send_to_all(message):
    subscribers = get_subscribers()
    success = 0
    failed = 0

    for (chat_id,) in subscribers:
        try:
            bot.send_message(chat_id, message)
            success += 1
        except Exception as error:
            log.warning("Send failed for %s: %s", chat_id, error)
            failed += 1

    return success, failed


def daily_message():
    open_nums, close_nums, jodi_list = get_numbers()
    last_day, last_jodi = get_last_real_jodi()

    return (
        "🎯 DAILY 5 OPEN | JODI BOT\n\n"
        f"📅 Date: {datetime.now(TZ).strftime('%d-%m-%Y')}\n"
        f"📌 Last Result ({last_day}): {last_jodi}\n\n"
        f"{format_open_close_jodi(open_nums, close_nums, jodi_list)}\n\n"
        "✅ Open pass = STOP | Miss = Same 5 Close\n"
        "⏰ Time: Mon-Sat | 10:00 AM - 1:00 PM IST\n"
        "❤️ Have a nice day!"
    )


# ==================================
# USER COMMANDS
# ==================================

@bot.message_handler(commands=["start"])
def start(message):
    add_subscriber(message.chat)
    bot.reply_to(
        message,
        "🎉 Welcome to Daily 5 Open + Jodi Bot!\n\n"
        "Monday se Saturday roz subah 10:00 AM - 1:00 PM IST ke beech 5 Open aur 5 Matching Jodi milenge.\n"
        "Open pass hone par rukna hai; miss hone par wahi 5 digits Close mein.\n\n"
        "/today - Today's numbers\n"
        "/history - Last 7 days\n"
        "/chartstats - 00-99 chart & frequency summary\n"
        "/status - Bot status\n"
        "/stop - Stop daily messages"
    )


@bot.message_handler(commands=["today"])
def today(message):
    now = datetime.now(TZ)
    if now.weekday() == 6:
        bot.reply_to(message, "📅 Sunday ko bot off rehta hai. Agle numbers Monday subah 10:00 AM IST par milenge.")
        return

    if not is_available():
        bot.reply_to(
            message,
            "⏳ Today's numbers subah 10:00 AM - 1:00 PM IST ke beech available honge."
        )
        return

    bot.reply_to(message, daily_message())


@bot.message_handler(commands=["history"])
def history(message):
    with connect_db() as con:
        rows = con.execute("""
            SELECT day, numbers, closes, jodis
            FROM daily_numbers
            ORDER BY day DESC
            LIMIT 7
        """).fetchall()

    if not rows:
        bot.reply_to(message, "Abhi history available nahi hai.")
        return

    output = "📚 HISTORY (Last 7 Days)\n\n"
    for day, numbers, closes, jodis in rows:
        output += f"📅 {day}\n   Open: {numbers}\n   Close Fallback: Same as Open\n   Jodi: {jodis or '-'}\n\n"
    bot.reply_to(message, output)


@bot.message_handler(commands=["chartstats"])
def chartstats(message):
    history_list = get_full_history()
    last_day, last_jodi = get_last_real_jodi()
    open_freq = {n: 0 for n in OPEN_DIGITS}
    close_freq = {n: 0 for n in CLOSE_DIGITS}
    for j in history_list:
        if len(j) == 2 and j.isdigit():
            open_freq[int(j[0])] += 1
            close_freq[int(j[1])] += 1

    open_sorted = " | ".join(f"{k}:{v}" for k, v in sorted(open_freq.items(), key=lambda x: x[1]))
    close_sorted = " | ".join(f"{k}:{v}" for k, v in sorted(close_freq.items(), key=lambda x: x[1]))

    bot.reply_to(
        message,
        f"📊 00-99 CHART STATS\n\n"
        f"📁 Total results tracked: {len(history_list)}\n"
        f"📌 Last result ({last_day}): {last_jodi}\n\n"
        f"Open count (low➜high):\n{open_sorted}\n\n"
        f"Close count (low➜high):\n{close_sorted}"
    )


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 BOT STATUS: ONLINE\n"
        "⏰ Timezone: Asia/Kolkata\n"
        "📅 Days: Monday - Saturday\n"
        "🕙 Broadcast: 10:00 AM - 1:00 PM IST"
    )


@bot.message_handler(commands=["stop"])
def stop(message):
    remove_subscriber(message.chat.id)
    bot.reply_to(message, "Daily messages stopped. Dobara chalu karne ke liye /start bhejein.")


# ==================================
# ADMIN COMMANDS
# ==================================

def is_admin(message):
    return message.from_user.id in ADMIN_IDS


@bot.message_handler(commands=["result"])
def save_result(message):
    if not is_admin(message):
        return

    parts = message.text.strip().split()
    if len(parts) < 2 or not (parts[1].isdigit() and len(parts[1]) == 2):
        bot.reply_to(message, "Usage: /result 42\n(00 se 99 tak koi 2-digit jodi likhein)")
        return

    jodi = parts[1]
    day = today_key()
    with connect_db() as con:
        con.execute(
            "INSERT OR REPLACE INTO real_results(day, jodi) VALUES(?,?)",
            (day, jodi)
        )

    bot.reply_to(
        message,
        f"✅ Asli result save ho gaya!\n"
        f"📅 Date: {day}\n"
        f"📌 Jodi: {jodi} (Open: {jodi[0]} | Close: {jodi[1]})\n\n"
        f"Kal ke signal mein bot ise yaad rakh kar balance karega."
    )


@bot.message_handler(commands=["sendnow"])
def sendnow(message):
    if not is_admin(message):
        return
    sent, failed = send_to_all(daily_message())
    bot.reply_to(message, f"📤 Broadcast complete\n✅ Sent: {sent}\n❌ Failed: {failed}")


# ==================================
# AUTOMATIC DAILY TASKS & START
# ==================================

def midnight_update():
    open_nums, close_nums, jodi_list = get_numbers()
    log.info("Generated for %s: Open=%s CloseFallback=%s Jodi=%s", today_key(), open_nums, close_nums, jodi_list)


def morning_broadcast():
    msg = daily_message()
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, msg)
        except Exception as e:
            log.warning("Admin send failed: %s", e)
    sent, failed = send_to_all(msg)
    log.info("Daily broadcast: sent=%s failed=%s", sent, failed)


init_db()
midnight_update()

# GitHub Actions par run hote hi seedha Telegram par bhej kar exit karo
if os.getenv("GITHUB_ACTIONS") == "true":
    morning_broadcast()
    print("Direct broadcast sent via GitHub Actions!")
    raise SystemExit(0)

scheduler = BackgroundScheduler(timezone=TZ)
scheduler.add_job(
    midnight_update, "cron", day_of_week="mon-sat", hour=0, minute=0,
    id="midnight_update", replace_existing=True, misfire_grace_time=3600
)
scheduler.add_job(
    morning_broadcast, "cron", day_of_week="mon-sat", hour=10, minute=0,
    id="morning_broadcast", replace_existing=True, misfire_grace_time=10800, coalesce=True
)
scheduler.start()

print("Daily 5 Open | Jodi Bot is running!")
bot.infinity_polling(skip_pending=True)
