import os
import sqlite3
import random
import logging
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
DAILY_COUNT = 5  # Roz 5 alag-alag single open numbers (0-9) + 5 Jodi numbers

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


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
                jodis TEXT
            )
        """)

        # Purane database mein agar 'jodis' column na ho toh safe tarike se add karo
        cols = [r[1] for r in con.execute("PRAGMA table_info(daily_numbers)").fetchall()]
        if "jodis" not in cols:
            con.execute("ALTER TABLE daily_numbers ADD COLUMN jodis TEXT")


def today_key():
    return datetime.now(TZ).strftime("%Y-%m-%d")


def yesterday_key(day_str=None):
    base = datetime.strptime(day_str, "%Y-%m-%d") if day_str else datetime.now(TZ)
    return (base - timedelta(days=1)).strftime("%Y-%m-%d")


def generate_jodis(open_digits):
    """Har open single digit ke saath ek random close digit (0-9) jod kar 2-digit Jodi banata hai."""
    jodis = []
    for d in open_digits:
        close_d = random.randint(0, 9)
        jodis.append(f"{d}{close_d}")
    return jodis


def get_numbers(day=None):
    day = day or today_key()

    with connect_db() as con:
        row = con.execute(
            "SELECT numbers, jodis FROM daily_numbers WHERE day=?",
            (day,)
        ).fetchone()

        if row and row[0]:
            open_nums = [int(x) for x in row[0].split(",") if x.strip().isdigit()]
            if row[1]:
                jodi_list = [x.strip() for x in row[1].split(",") if x.strip()]
            else:
                jodi_list = generate_jodis(open_nums)
                con.execute(
                    "UPDATE daily_numbers SET jodis=? WHERE day=?",
                    (",".join(jodi_list), day)
                )
            return open_nums, jodi_list

        # 1. Kal (pichle din) ke 5 open numbers exclude karo
        prev_day = yesterday_key(day)
        prev_row = con.execute(
            "SELECT numbers FROM daily_numbers WHERE day=?",
            (prev_day,)
        ).fetchone()

        exclude = set()
        if prev_row and prev_row[0]:
            exclude = {int(x) for x in prev_row[0].split(",") if x.strip().isdigit()}

        # 2. Pichle 7 din ki frequency count (kam aaye hue digits ko thodi priority)
        freq = {n: 0 for n in range(10)}
        recent_rows = con.execute("""
            SELECT numbers FROM daily_numbers
            ORDER BY day DESC
            LIMIT 7
        """).fetchall()
        for (nums_str,) in recent_rows:
            for x in nums_str.split(","):
                if x.strip().isdigit():
                    val = int(x)
                    if 0 <= val <= 9:
                        freq[val] += 1

        # 3. Kal ke numbers hata kar bache hue 0-9 digits ka pool
        pool = [n for n in range(10) if n not in exclude]
        if len(pool) < DAILY_COUNT:
            pool = list(range(10))

        # Random shuffle + least-used sorting for balanced daily rotation
        random.shuffle(pool)
        pool.sort(key=lambda n: freq.get(n, 0))
        open_nums = sorted(pool[:DAILY_COUNT])

        # Har open digit se matching Jodi banao (e.g. 5 -> 53)
        jodi_list = generate_jodis(open_nums)

        numbers_text = ",".join(map(str, open_nums))
        jodis_text = ",".join(jodi_list)
        con.execute(
            "INSERT INTO daily_numbers(day, numbers, jodis) VALUES(?,?,?)",
            (day, numbers_text, jodis_text)
        )

        return open_nums, jodi_list


def format_open_and_jodi(open_nums, jodi_list):
    open_line = "  |  ".join(str(n) for n in open_nums)
    jodi_line = "  |  ".join(j for j in jodi_list)
    pair_lines = "\n".join(f"🔹 {o}  ➜  {j}" for o, j in zip(open_nums, jodi_list))
    return (
        f"🎯 Single Open:  {open_line}\n"
        f"🔥 Jodi Numbers:  {jodi_line}\n\n"
        f"{pair_lines}"
    )


def is_available():
    now = datetime.now(TZ)
    # weekday(): Monday=0 ... Saturday=5, Sunday=6
    return now.weekday() <= 5 and 10 <= now.hour < 24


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
    open_nums, jodi_list = get_numbers()

    return (
        "🎯 DAILY 5 OPEN + JODI ALGO BOT\n\n"
        f"📅 Date: {datetime.now(TZ).strftime('%d-%m-%Y')}\n\n"
        f"{format_open_and_jodi(open_nums, jodi_list)}\n\n"
        "✅ Unique open digits (non-repeating from yesterday)\n"
        "⏰ Valid: Mon-Sat | 10 AM - 12 AM IST\n"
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
        "🎉 Welcome to Daily 5 Open + Jodi Algo Bot!\n\n"
        "Aap successfully subscribe ho gaye hain.\n"
        "Monday se Saturday roz subah 10:00-11:00 AM IST ke beech 5 single open numbers aur 5 matching Jodi numbers automatically milenge.\n\n"
        "/today - Today's Open + Jodi numbers\n"
        "/history - Previous 7 days\n"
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
            "⏳ Today's numbers subah 10:00 AM se available honge.\n"
            "Time: India Standard Time (IST)"
        )
        return

    bot.reply_to(message, daily_message())


@bot.message_handler(commands=["history"])
def history(message):
    with connect_db() as con:
        rows = con.execute("""
            SELECT day, numbers, jodis
            FROM daily_numbers
            ORDER BY day DESC
            LIMIT 7
        """).fetchall()

    if not rows:
        bot.reply_to(message, "Abhi history available nahi hai.")
        return

    output = "📚 OPEN + JODI HISTORY (Last 7 Days)\n\n"

    for day, numbers, jodis in rows:
        open_fmt = " | ".join(f"{int(n)}" for n in numbers.split(",") if n.strip().isdigit())
        jodi_fmt = " | ".join(j.strip() for j in jodis.split(",") if j.strip()) if jodis else "-"
        output += f"📅 {day}\n   Open: {open_fmt}\n   Jodi: {jodi_fmt}\n\n"

    bot.reply_to(message, output)


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 BOT STATUS: ONLINE\n"
        "⏰ Timezone: Asia/Kolkata\n"
        "📅 Days: Monday - Saturday\n"
        "🕙 Daily broadcast: 10:00 AM - 11:00 AM IST\n"
        "🔄 New 5 Open + 5 Jodi: Every midnight"
    )


@bot.message_handler(commands=["stop"])
def stop(message):
    remove_subscriber(message.chat.id)

    bot.reply_to(
        message,
        "Daily messages stopped.\n"
        "Dobara subscribe karne ke liye /start bhejein."
    )


@bot.message_handler(commands=["help"])
def help_command(message):
    bot.reply_to(
        message,
        "/start - Subscribe\n"
        "/today - Today's 5 Open + 5 Jodi numbers\n"
        "/history - Previous 7 days\n"
        "/status - Bot status\n"
        "/stop - Unsubscribe"
    )


# ==================================
# ADMIN COMMANDS
# ==================================

def is_admin(message):
    return message.from_user.id in ADMIN_IDS


@bot.message_handler(commands=["stats"])
def stats(message):
    if not is_admin(message):
        return

    with connect_db() as con:
        count = con.execute(
            "SELECT COUNT(*) FROM subscribers WHERE active=1"
        ).fetchone()[0]

    bot.reply_to(
        message,
        f"👑 ADMIN PANEL\n\n"
        f"👥 Active subscribers: {count}\n"
        f"📅 Date: {today_key()}\n"
        f"🟢 Bot is running"
    )


@bot.message_handler(commands=["sendnow"])
def sendnow(message):
    if not is_admin(message):
        return

    sent, failed = send_to_all(daily_message())

    bot.reply_to(
        message,
        f"📤 Broadcast complete\n"
        f"✅ Sent: {sent}\n"
        f"❌ Failed: {failed}"
    )


@bot.message_handler(commands=["broadcast"])
def broadcast(message):
    if not is_admin(message):
        return

    parts = message.text.split(" ", 1)

    if len(parts) < 2 or not parts[1].strip():
        bot.reply_to(
            message,
            "Usage:\n/broadcast Your message here"
        )
        return

    sent, failed = send_to_all(parts[1])

    bot.reply_to(
        message,
        f"📢 Broadcast complete\n"
        f"✅ Sent: {sent}\n"
        f"❌ Failed: {failed}"
    )


# ==================================
# AUTOMATIC DAILY TASKS
# ==================================

def midnight_update():
    open_nums, jodi_list = get_numbers()

    log.info(
        "New 5 Open + 5 Jodi created for %s: Open=%s Jodi=%s",
        today_key(),
        open_nums,
        jodi_list
    )


def morning_broadcast():
    message = daily_message()
    sent, failed = send_to_all(message)

    log.info(
        "Daily broadcast: sent=%s failed=%s",
        sent,
        failed
    )


# ==================================
# START BOT
# ==================================

init_db()
midnight_update()

scheduler = BackgroundScheduler(timezone=TZ)

scheduler.add_job(
    midnight_update,
    "cron",
    day_of_week="mon-sat",
    hour=0,
    minute=0,
    id="midnight_update",
    replace_existing=True,
    misfire_grace_time=3600
)

scheduler.add_job(
    morning_broadcast,
    "cron",
    day_of_week="mon-sat",
    hour=10,
    minute=0,
    id="morning_broadcast",
    replace_existing=True,
    misfire_grace_time=3600,
    coalesce=True
)

scheduler.start()

print("Daily 5 Open + Jodi Algo Bot is running!")
print("Timezone: Asia/Kolkata")
print("Schedule: Mon-Sat | Broadcast: 10:00 AM - 11:00 AM IST")

bot.infinity_polling(skip_pending=True)
