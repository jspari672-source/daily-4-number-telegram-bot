
import os
import sqlite3
import random
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import telebot
from apscheduler.schedulers.background import BackgroundScheduler

# ==================================
# CONFIGURATION
# ==================================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

if not TOKEN:
    raise ValueError("BOT_TOKEN environment variable missing")

if not ADMIN_IDS:
    raise ValueError("ADMIN_IDS environment variable missing")

bot = telebot.TeleBot(TOKEN)
TZ = ZoneInfo("Asia/Kolkata")
DB = "algo_bot.db"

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
                numbers TEXT NOT NULL
            )
        """)


def today_key():
    return datetime.now(TZ).strftime("%Y-%m-%d")


def get_numbers(day=None):
    day = day or today_key()

    with connect_db() as con:
        row = con.execute(
            "SELECT numbers FROM daily_numbers WHERE day=?",
            (day,)
        ).fetchone()

        if row:
            return [int(x) for x in row[0].split(",")]

        numbers = random.sample(range(100), 4)
        numbers_text = ",".join(map(str, numbers))

        con.execute(
            "INSERT INTO daily_numbers(day,numbers) VALUES(?,?)",
            (day, numbers_text)
        )

        return numbers


def format_numbers(numbers):
    return "\n".join(f"🔹 {n:02d}" for n in numbers)


def is_available():
    return datetime.now(TZ).hour >= 10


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
    numbers = get_numbers()

    return (
        "🎯 DAILY 4 NUMBER ALGO BOT\n\n"
        f"📅 Date: {datetime.now(TZ).strftime('%d-%m-%Y')}\n\n"
        f"{format_numbers(numbers)}\n\n"
        "⏰ Valid: 10 AM - 12 AM IST\n"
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
        "🎉 Welcome to Daily 4 Number Algo Bot!\n\n"
        "Aap successfully subscribe ho gaye hain.\n"
        "Roz subah 10 baje numbers automatically milenge.\n\n"
        "/today - Today's numbers\n"
        "/history - Previous 7 days\n"
        "/status - Bot status\n"
        "/stop - Stop daily messages"
    )


@bot.message_handler(commands=["today"])
def today(message):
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
            SELECT day, numbers
            FROM daily_numbers
            ORDER BY day DESC
            LIMIT 7
        """).fetchall()

    if not rows:
        bot.reply_to(message, "Abhi history available nahi hai.")
        return

    output = "📚 NUMBER HISTORY\n\n"

    for day, numbers in rows:
        formatted = " | ".join(
            f"{int(n):02d}" for n in numbers.split(",")
        )
        output += f"📅 {day}: {formatted}\n"

    bot.reply_to(message, output)


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 BOT STATUS: ONLINE\n"
        "⏰ Timezone: Asia/Kolkata\n"
        "🕙 Daily availability: 10 AM - 12 AM\n"
        "🔄 New numbers: Every midnight"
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
        "/today - Today's numbers\n"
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
    numbers = get_numbers()

    log.info(
        "New numbers created for %s: %s",
        today_key(),
        numbers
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

# Prepare today's numbers, but show them only from 10 AM
midnight_update()

scheduler = BackgroundScheduler(timezone=TZ)

scheduler.add_job(
    midnight_update,
    "cron",
    hour=0,
    minute=0,
    id="midnight_update",
    replace_existing=True
)

scheduler.add_job(
    morning_broadcast,
    "cron",
    hour=10,
    minute=0,
    id="morning_broadcast",
    replace_existing=True
)

scheduler.start()

print("Daily 4 Number Algo Bot is running!")
print("Timezone: Asia/Kolkata")
print("Daily broadcast: 10:00 AM")

bot.infinity_polling(skip_pending=True)
