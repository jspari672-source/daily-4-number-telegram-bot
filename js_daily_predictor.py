import os
import sqlite3
import random
import logging
from collections import Counter, defaultdict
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

bot = telebot.TeleBot(TOKEN)
TZ = ZoneInfo("Asia/Kolkata")
DB = "algo_bot.db"
DAILY_COUNT = 5

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

OPEN_DIGITS = list(range(10))
CLOSE_DIGITS = list(range(10))
ALL_JODIS = [f"{o}{c}" for o in OPEN_DIGITS for c in CLOSE_DIGITS]

CHART_HISTORY = [
    "78", "92", "30", "92", "69", "65",
    "79", "39", "67", "71", "74", "80",
    "56", "63", "11", "45", "37", "82",
    "31", "67", "01", "77", "74", "66",
    "62", "50", "84", "62", "83", "99",
    "46", "92", "73", "60",
]

LAST_GIVEN_OPEN = [0, 1, 2, 4, 5]


# ==================================
# ADVANCED STATISTICAL ENGINE
# ==================================

def get_recent_history(history_list, lookback=24):
    return [r for r in history_list[-lookback:] if len(r) == 2 and r.isdigit()]


def calculate_markov_chain(recent_opens):
    """Markov Chain: pichhle digit ke baad kaunsa digit aata hai"""
    transition = defaultdict(lambda: defaultdict(int))
    for i in range(len(recent_opens) - 1):
        cur = recent_opens[i]
        nxt = recent_opens[i + 1]
        transition[cur][nxt] += 1
    return transition


def calculate_transition_matrix(history_list):
    """00-99 Transition Matrix"""
    matrix = defaultdict(int)
    for i in range(len(history_list) - 1):
        cur = history_list[i]
        nxt = history_list[i + 1]
        matrix[(cur, nxt)] += 1
    return matrix


def calculate_hot_cold_overdue(recent_opens):
    """Hot/Cold/Overdue analysis"""
    freq = Counter(recent_opens)
    hot = sorted(freq.items(), key=lambda x: -x[1])[:3]
    cold = sorted(freq.items(), key=lambda x: x[1])[:3]
    last_seen = {}
    for d in OPEN_DIGITS:
        gap = len(recent_opens)
        for i, val in enumerate(reversed(recent_opens)):
            if val == d:
                gap = i
                break
        last_seen[d] = gap
    overdue = sorted(last_seen.items(), key=lambda x: -x[1])[:3]
    return {"hot": hot, "cold": cold, "overdue": overdue, "freq": freq, "gap": last_seen}


def calculate_sum_balance(history_list):
    """Open+Close sum distribution"""
    sums = []
    for j in history_list:
        if len(j) == 2 and j.isdigit():
            sums.append(int(j[0]) + int(j[1]))
    return Counter(sums)


def calculate_odd_even_balance(history_list):
    """Odd/Even balance"""
    odd_open, even_open = 0, 0
    for j in history_list:
        if len(j) == 2 and j.isdigit():
            if int(j[0]) % 2 == 0:
                even_open += 1
            else:
                odd_open += 1
    return {"odd": odd_open, "even": even_open}


def backtest_algorithm(history_list, lookback=30):
    """Backtest: pichhle 30 din mein kitne Open pass hue"""
    if len(history_list) < 10:
        return {"tested": 0, "hits": 0, "accuracy": 0}
    hits = 0
    tested = 0
    for i in range(10, len(history_list)):
        past = history_list[:i]
        actual = history_list[i]
        if len(actual) != 2 or not actual.isdigit():
            continue
        actual_open = int(actual[0])
        recent_opens = [int(r[0]) for r in past[-lookback:] if len(r) == 2 and r.isdigit()]
        if not recent_opens:
            continue
        predicted = calculate_balanced_open(past, last_given_open=set(), lookback=lookback)
        tested += 1
        if actual_open in predicted:
            hits += 1
    accuracy = round((hits / tested) * 100, 1) if tested > 0 else 0
    return {"tested": tested, "hits": hits, "accuracy": accuracy}


def calculate_confidence_scores(recent_opens, markov, hot_cold, last_actual_open):
    """Har digit ka confidence score (0-100)"""
    scores = {}
    for d in OPEN_DIGITS:
        score = 0
        # 1. Frequency (kam aaya = zyada score)
        freq = hot_cold["freq"].get(d, 0)
        score += max(0, 20 - freq * 3)
        # 2. Gap (jitne din se miss, utna score)
        gap = hot_cold["gap"].get(d, 0)
        score += min(25, gap * 3)
        # 3. Markov chain (pichhle digit ke baad iska chance)
        if last_actual_open is not None:
            markov_prob = markov.get(last_actual_open, {}).get(d, 0)
            total_trans = sum(markov.get(last_actual_open, {}).values())
            if total_trans > 0:
                score += (markov_prob / total_trans) * 30
        # 4. Anti-repeat
        if last_actual_open is not None and d == last_actual_open:
            score -= 10
        scores[d] = round(max(0, min(100, score)), 1)
    return scores


def calculate_balanced_open(chart_history, last_given_open=None, lookback=24):
    ALL_DIGITS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]
    recent_history = get_recent_history(chart_history, lookback)
    recent_opens = [int(r[0]) for r in recent_history]
    hot_cold = calculate_hot_cold_overdue(recent_opens)
    markov = calculate_markov_chain(recent_opens)
    last_actual_open = recent_opens[-1] if recent_opens else None

    candidates = []
    for d in ALL_DIGITS:
        freq = hot_cold["freq"].get(d, 0)
        gap = hot_cold["gap"].get(d, 0)
        score = freq * 1.4 - gap * 0.6
        if last_given_open and d in last_given_open:
            score += 2.2
        if last_actual_open is not None and d == last_actual_open:
            score += 1.5
        # Markov bonus
        if last_actual_open is not None:
            markov_prob = markov.get(last_actual_open, {}).get(d, 0)
            total_trans = sum(markov.get(last_actual_open, {}).values())
            if total_trans > 0:
                score += (markov_prob / total_trans) * 3.0
        candidates.append((score, -gap, d))

    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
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
                jodis TEXT,
                confidence TEXT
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
        if "confidence" not in cols:
            con.execute("ALTER TABLE daily_numbers ADD COLUMN confidence TEXT")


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
        row = con.execute("SELECT day, jodi FROM real_results ORDER BY day DESC LIMIT 1").fetchone()
        if row:
            return row[0], row[1]
    return "24-12-2026", CHART_HISTORY[-1]


def get_numbers(day=None):
    day = day or today_key()
    with connect_db() as con:
        row = con.execute("SELECT numbers, closes, jodis, confidence FROM daily_numbers WHERE day=?", (day,)).fetchone()
        if row and row[0] and row[1] and row[2]:
            open_nums = [int(x) for x in row[0].split(",") if x.strip().isdigit()]
            close_nums = [int(x) for x in row[1].split(",") if x.strip().isdigit()]
            jodi_list = [x.strip() for x in row[2].split(",") if x.strip()]
            confidence = row[3] or ""
            return open_nums, close_nums, jodi_list, confidence

    exclude_open = set(LAST_GIVEN_OPEN)
    exclude_close = set()
    with connect_db() as con:
        prev_row = con.execute("SELECT numbers, closes FROM daily_numbers WHERE day=?", (yesterday_key(day),)).fetchone()
        if prev_row:
            if prev_row[0]:
                exclude_open.update(int(x) for x in prev_row[0].split(",") if x.strip().isdigit())
            if prev_row[1]:
                exclude_close.update(int(x) for x in prev_row[1].split(",") if x.strip().isdigit())

    _, last_jodi = get_last_real_jodi()
    if len(last_jodi) == 2 and last_jodi.isdigit():
        exclude_close.add(int(last_jodi[1]))

    history_list = get_full_history()
    recent = get_recent_history(history_list, 24)
    recent_opens = [int(r[0]) for r in recent]
    hot_cold = calculate_hot_cold_overdue(recent_opens)
    markov = calculate_markov_chain(recent_opens)
    last_actual_open = recent_opens[-1] if recent_opens else None
    confidence_scores = calculate_confidence_scores(recent_opens, markov, hot_cold, last_actual_open)

    open_nums = calculate_balanced_open(history_list, last_given_open=exclude_open, lookback=24)
    close_nums = list(open_nums)

    # Jodi with Markov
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

    conf_str = ",".join(f"{d}:{confidence_scores.get(d,0)}" for d in open_nums)
    with connect_db() as con:
        con.execute("""
            INSERT OR REPLACE INTO daily_numbers(day, numbers, closes, jodis, confidence)
            VALUES(?,?,?,?,?)
        """, (day, ",".join(map(str, open_nums)), ",".join(map(str, close_nums)),
              ",".join(jodi_list), conf_str))

    return open_nums, close_nums, jodi_list, conf_str


def format_open_close_jodi(open_nums, close_nums, jodi_list, conf_str):
    open_line = "  |  ".join(str(n) for n in open_nums)
    jodi_line = "  |  ".join(j for j in jodi_list)
    pair_lines = "\n".join(f"🔹 Open {o}  ➜  Jodi {j}" for o, j in zip(open_nums, jodi_list))
    return (
        f"🎯 Open (5):   {open_line}\n"
        f"🔒 Close Fallback: Same as Open\n"
        f"🔥 Jodi (5):   {jodi_line}\n"
        f"⭐ Confidence: {conf_str}\n\n"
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
            ON CONFLICT(chat_id) DO UPDATE SET active=1, chat_type=excluded.chat_type
        """, (chat.id, chat.type))


def remove_subscriber(chat_id):
    with connect_db() as con:
        con.execute("UPDATE subscribers SET active=0 WHERE chat_id=?", (chat_id,))


def get_subscribers():
    with connect_db() as con:
        return con.execute("SELECT chat_id FROM subscribers WHERE active=1").fetchall()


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
    open_nums, close_nums, jodi_list, conf_str = get_numbers()
    last_day, last_jodi = get_last_real_jodi()
    bt = backtest_algorithm(get_full_history())
    return (
        "🎯 DAILY 5 OPEN | JODI BOT (ADVANCE)\n\n"
        f"📅 Date: {datetime.now(TZ).strftime('%d-%m-%Y')}\n"
        f"📌 Last Result ({last_day}): {last_jodi}\n"
        f"📊 Backtest: {bt['hits']}/{bt['tested']} ({bt['accuracy']}%)\n\n"
        f"{format_open_close_jodi(open_nums, close_nums, jodi_list, conf_str)}\n\n"
        "✅ Open pass = STOP | Miss = Same 5 Close\n"
        "⏰ Time: Mon-Sat | 10:00 AM - 1:00 PM IST\n"
        "⚠️ Statistical analysis only — lottery is random.\n"
        "❤️ Good luck!"
    )


# ==================================
# USER COMMANDS
# ==================================

@bot.message_handler(commands=["start"])
def start(message):
    add_subscriber(message.chat)
    bot.reply_to(
        message,
        "🎉 Welcome to Daily 5 Open + Jodi Bot (ADVANCE)!\n\n"
        "Features: Markov Chain + Transition Matrix + Confidence Score + Backtest + Hot/Cold/Overdue\n\n"
        "Commands:\n"
        "/today - Today's numbers\n"
        "/history - Last 7 days\n"
        "/chartstats - 00-99 chart & frequency\n"
        "/markov - Markov chain analysis\n"
        "/backtest - Backtest accuracy\n"
        "/status - Bot status\n"
        "/stop - Stop daily messages"
    )


@bot.message_handler(commands=["today"])
def today(message):
    now = datetime.now(TZ)
    if now.weekday() == 6:
        bot.reply_to(message, "📅 Sunday ko bot off hai. Monday 10:00 AM IST par numbers milenge.")
        return
    if not is_available():
        bot.reply_to(message, "⏳ Numbers 10:00 AM - 1:00 PM IST ke beech available honge.")
        return
    bot.reply_to(message, daily_message())


@bot.message_handler(commands=["history"])
def history(message):
    with connect_db() as con:
        rows = con.execute("SELECT day, numbers, closes, jodis FROM daily_numbers ORDER BY day DESC LIMIT 7").fetchall()
    if not rows:
        bot.reply_to(message, "History available nahi hai.")
        return
    output = "📚 HISTORY (Last 7 Days)\n\n"
    for day, numbers, closes, jodis in rows:
        output += f"📅 {day}\n   Open: {numbers}\n   Close: Same as Open\n   Jodi: {jodis or '-'}\n\n"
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
        f"📁 Total tracked: {len(history_list)}\n"
        f"📌 Last ({last_day}): {last_jodi}\n\n"
        f"Open count (low➜high):\n{open_sorted}\n\n"
        f"Close count (low➜high):\n{close_sorted}"
    )


@bot.message_handler(commands=["markov"])
def markov_cmd(message):
    history_list = get_full_history()
    recent = get_recent_history(history_list, 24)
    recent_opens = [int(r[0]) for r in recent]
    markov = calculate_markov_chain(recent_opens)
    last_actual_open = recent_opens[-1] if recent_opens else None
    lines = ["🔗 MARKOV CHAIN (Open Digit Transitions)\n"]
    if last_actual_open is not None:
        trans = markov.get(last_actual_open, {})
        total = sum(trans.values()) or 1
        lines.append(f"Last Open: {last_actual_open}")
        for nxt, cnt in sorted(trans.items(), key=lambda x: -x[1])[:5]:
            lines.append(f"  ➜ {nxt}: {cnt}/{total} ({round(cnt/total*100,1)}%)")
    else:
        lines.append("No transition data.")
    hot_cold = calculate_hot_cold_overdue(recent_opens)
    lines.append("\n🔥 Hot: " + ", ".join(f"{k}({v})" for k, v in hot_cold["hot"]))
    lines.append("❄️ Cold: " + ", ".join(f"{k}({v})" for k, v in hot_cold["cold"]))
    lines.append("⏳ Overdue: " + ", ".join(f"{k}({v} days)" for k, v in hot_cold["overdue"]))
    bot.reply_to(message, "\n".join(lines))


@bot.message_handler(commands=["backtest"])
def backtest_cmd(message):
    bt = backtest_algorithm(get_full_history())
    bot.reply_to(
        message,
        f"🧪 BACKTEST RESULT\n\n"
        f"Tested: {bt['tested']} days\n"
        f"Hits: {bt['hits']}\n"
        f"Accuracy: {bt['accuracy']}%\n\n"
        f"⚠️ Yeh statistical backtest hai — future guarantee nahi."
    )


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 BOT STATUS: ONLINE (ADVANCE)\n"
        "⏰ Timezone: Asia/Kolkata\n"
        "📅 Days: Monday - Saturday\n"
        "🕙 Broadcast: 10:00 AM - 1:00 PM IST\n"
        "🧠 Engines: Markov + Transition + Confidence + Backtest"
    )


@bot.message_handler(commands=["stop"])
def stop(message):
    remove_subscriber(message.chat.id)
    bot.reply_to(message, "Daily messages stopped. /start se dobara chalu karein.")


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
        bot.reply_to(message, "Usage: /result 42")
        return
    jodi = parts[1]
    day = today_key()
    with connect_db() as con:
        con.execute("INSERT OR REPLACE INTO real_results(day, jodi) VALUES(?,?)", (day, jodi))
    bot.reply_to(message, f"✅ Result saved: {day} → {jodi}")


@bot.message_handler(commands=["sendnow"])
def sendnow(message):
    if not is_admin(message):
        return
    sent, failed = send_to_all(daily_message())
    bot.reply_to(message, f"📤 Broadcast\n✅ Sent: {sent}\n❌ Failed: {failed}")


# ==================================
# AUTOMATIC TASKS & START
# ==================================

def midnight_update():
    open_nums, close_nums, jodi_list, conf_str = get_numbers()
    log.info("Generated %s: Open=%s Close=%s Jodi=%s", today_key(), open_nums, close_nums, jodi_list)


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

if os.getenv("GITHUB_ACTIONS") == "true":
    morning_broadcast()
    print("Direct broadcast sent via GitHub Actions!")
    raise SystemExit(0)

scheduler = BackgroundScheduler(timezone=TZ)
scheduler.add_job(midnight_update, "cron", day_of_week="mon-sat", hour=0, minute=0,
                  id="midnight_update", replace_existing=True, misfire_grace_time=3600)
scheduler.add_job(morning_broadcast, "cron", day_of_week="mon-sat", hour=10, minute=0,
                  id="morning_broadcast", replace_existing=True, misfire_grace_time=10800, coalesce=True)
scheduler.start()

print("Advance Daily 5 Open | Jodi Bot is running!")
bot.infinity_polling(skip_pending=True)
