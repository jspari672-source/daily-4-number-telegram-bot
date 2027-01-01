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
DB = "js_advance_bot.db"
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
    "46", "92", "73", "60", "62", "04",
    "56", "23", "11", "08", "18",
]

# Kal ke diye hue 5 Open (strict no-repeat ke liye)
LAST_GIVEN_OPEN = [1, 3, 5, 7, 9]


# ==================================
# LIFETIME TRICKS & CHARTS ENGINE
# ==================================

def rashi(d):
    return (d + 5) % 10
    
# Fix 6-Digit OTC Group (3 Main + 3 Cut)
FIX_OTC_GROUP = [1, 6, 3, 8, 0, 5]

DAYFIX_CHART = {
    0: ["89", "84", "82", "87", "34", "35"],  # Monday
    1: ["06", "07", "08", "09", "10"],        # Tuesday
    2: ["60", "61", "65", "66", "69"],        # Wednesday
    3: ["71", "73", "77", "79", "74"],        # Thursday
    4: ["21", "25", "24", "28", "27"],        # Friday
    5: ["94", "95", "98", "97"],              # Saturday
    6: ["51", "50", "54", "58", "57", "55"],  # Sunday
}

LIFETIME_MATRIX_CHART = {
    "76": [3, 1, 0, 9],
    "39": [4, 3, 6, 7],
    "48": [2, 1, 4, 5],
}

FINAL_ANK_CHART = {
    2: [3, 1, 6, 7],
    8: [5, 4, 1, 9],
}

FIXED_BAHAR_7 = [2, 3, 4, 6, 7, 8, 9]


def get_dayfix_jodis(dt=None):
    base = dt or datetime.now(TZ)
    jodis = DAYFIX_CHART.get(base.weekday(), [])
    with_palti = []
    for j in jodis:
        if j not in with_palti:
            with_palti.append(j)
        p = j[::-1]
        if p not in with_palti:
            with_palti.append(p)
    return with_palti


def get_datefix_haruf(dt=None):
    base = dt or datetime.now(TZ)
    d = base.day
    if 1 <= d <= 3:
        return "4"
    elif 4 <= d <= 6:
        return "1"
    elif 7 <= d <= 9:
        return "0"
    elif 10 <= d <= 12:
        return "8"
    elif 13 <= d <= 15:
        return "2"
    elif 16 <= d <= 18:
        return "7"
    elif 19 <= d <= 21:
        return "9"
    elif 22 <= d <= 24:
        return "7"
    elif 25 <= d <= 27:
        return "4"
    elif 28 <= d <= 30:
        return "8"
    return None


def get_jodi_total(jodi):
    return (int(jodi[0]) + int(jodi[1])) % 10


def get_jodi_difference(jodi):
    return (int(jodi[1]) - int(jodi[0])) % 10


def get_otc_plus4_trick(jodi):
    if len(jodi) != 2 or not jodi.isdigit():
        return []
    o, c = int(jodi[0]), int(jodi[1])
    total = (o + c + 4) % 10
    return [total, rashi(total)]


def get_andar_haruf_tricks(jodi):
    if len(jodi) != 2 or not jodi.isdigit():
        return {}
    o, c = int(jodi[0]), int(jodi[1])
    total = (o + c) % 10
    p1, m1, p2 = (c + 1) % 10, (c - 1) % 10, (c + 2) % 10
    g1, g2 = (total + 1) % 10, (total + 2) % 10
    return {
        "fixed": [3, 4, 8, 9],
        "bahar_pm1": [p1, rashi(p1), m1, rashi(m1)],
        "bahar_p1p2": [p1, rashi(p1), p2, rashi(p2)],
        "sum_p1p2": [g1, rashi(g1), g2, rashi(g2)],
    }


def get_bahar_haruf_tricks(jodi):
    if len(jodi) != 2 or not jodi.isdigit():
        return {}
    o, c = int(jodi[0]), int(jodi[1])
    a2, a3 = (o + 2) % 10, (o + 3) % 10
    b1, b2 = (c + 1) % 10, (c + 2) % 10
    return {
        "fixed": [0, 5, 2, 7],
        "andar_p2p3": [a2, rashi(a2), a3, rashi(a3)],
        "bahar_p1p2": [b1, rashi(b1), b2, rashi(b2)],
        "bahar_same_p1": [c, rashi(c), b1, rashi(b1)],
    }


def get_24_jodi_tricks(jodi, dt=None):
    if len(jodi) != 2 or not jodi.isdigit():
        return {}
    o, c = int(jodi[0]), int(jodi[1])
    base = dt or datetime.now(TZ)

    andar_fix = [3, 4, 8, 9]
    bahar_6 = [(c + i) % 10 for i in (1, 2, 3, -1, -2, -3)]
    trick1 = [f"{a}{b}" for a in andar_fix for b in bahar_6]

    andar_6 = [(o + i) % 10 for i in (-1, -2, -3, 1, 2, 3)]
    bahar_fix = [0, 5, 2, 7]
    trick2 = [f"{a}{b}" for a in andar_6 for b in bahar_fix]

    d_plus1 = (base.day + 1) % 10
    prev3 = [(d_plus1 - i) % 10 for i in (1, 2, 3)]
    trick3_base = [f"{d_plus1}{p}" for p in prev3]

    trick4_seedhi = [f"{c}{(c + i) % 10}" for i in range(1, 7)]
    return {
        "trick1_24": trick1,
        "trick2_24": trick2,
        "trick3_base": trick3_base,
        "trick4_seq": trick4_seedhi,
    }


def get_16_jodi_haruf_trick1(jodi):
    if len(jodi) != 2 or not jodi.isdigit():
        return {}
    main_digit = (int(jodi[1]) + 1) % 10
    return {
        "main_digit": main_digit,
        "jodis": [f"{main_digit}{i}" for i in range(10)],
        "support_haruf": rashi(main_digit),
    }


def get_fbad_gbad_6_haruf(jodi):
    if len(jodi) != 2 or not jodi.isdigit():
        return {}
    o = int(jodi[0])
    return {
        "backward_6": [(o - i) % 10 for i in range(6)],
        "forward_6": [(o + i) % 10 for i in range(6)],
        "fixed_bahar_7": FIXED_BAHAR_7,
    }


def format_tricks_summary(last_jodi, dt=None):
    base = dt or datetime.now(TZ)
    dayfix = get_dayfix_jodis(base)
    datefix = get_datefix_haruf(base)
    total = get_jodi_total(last_jodi)
    diff = get_jodi_difference(last_jodi)
    otc4 = get_otc_plus4_trick(last_jodi)
    andar = get_andar_haruf_tricks(last_jodi)
    bahar = get_bahar_haruf_tricks(last_jodi)
    t16 = get_16_jodi_haruf_trick1(last_jodi)
    fg = get_fbad_gbad_6_haruf(last_jodi)
    matrix = LIFETIME_MATRIX_CHART.get(last_jodi)

    lines = [
        f"📌 Dayfix (With Palti): {', '.join(dayfix)}",
    ]
    if datefix:
        lines.append(f"📌 Datefix Haruf (A/B): {datefix}{datefix}{datefix}")
    lines.extend([
        f"📌 Jodi Total: {total} | Diff: {diff}",
        f"📌 OTC (+4 Trick): {', '.join(map(str, otc4))}",
        f"📌 Andar Haruf (B±1): {', '.join(map(str, andar.get('bahar_pm1', [])))}",
        f"📌 Bahar Haruf (A+2/+3): {', '.join(map(str, bahar.get('andar_p2p3', [])))}",
        f"📌 16-Jodi Main ({t16.get('main_digit')}): {t16.get('main_digit')}0-{t16.get('main_digit')}9 (Supp: {t16.get('support_haruf')})",
        f"📌 6-Haruf Back/Fwd: {','.join(map(str, fg.get('backward_6', [])))} | {','.join(map(str, fg.get('forward_6', [])))}",
    ])
    if matrix:
        lines.append(f"📌 Matrix Chart ({last_jodi}): {', '.join(map(str, matrix))}")
    return "\n".join(lines)


# ==================================
# ADVANCED STATISTICAL ENGINE
# ==================================

def get_recent_history(history_list, lookback=24):
    return [r for r in history_list[-lookback:] if len(r) == 2 and r.isdigit()]


def calculate_markov_chain(recent_opens):
    transition = defaultdict(lambda: defaultdict(int))
    for i in range(len(recent_opens) - 1):
        transition[recent_opens[i]][recent_opens[i + 1]] += 1
    return transition


def calculate_hot_cold_overdue(recent_opens):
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


def backtest_algorithm(history_list, lookback=30):
    if len(history_list) < 10:
        return {"tested": 0, "hits": 0, "accuracy": 0}
    hits, tested = 0, 0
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
    scores = {}
    for d in OPEN_DIGITS:
        score = 0
        freq = hot_cold["freq"].get(d, 0)
        score += max(0, 20 - freq * 3)
        gap = hot_cold["gap"].get(d, 0)
        score += min(25, gap * 3)
        if last_actual_open is not None:
            mp = markov.get(last_actual_open, {}).get(d, 0)
            tt = sum(markov.get(last_actual_open, {}).values())
            if tt > 0:
                score += (mp / tt) * 30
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
            score += 100.0

        if last_actual_open is not None and d == last_actual_open:
            score += 1.5
        if last_actual_open is not None:
            mp = markov.get(last_actual_open, {}).get(d, 0)
            tt = sum(markov.get(last_actual_open, {}).values())
            if tt > 0:
                score -= (mp / tt) * 3.0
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
        con.execute("""CREATE TABLE IF NOT EXISTS subscribers (
            chat_id INTEGER PRIMARY KEY, chat_type TEXT, active INTEGER DEFAULT 1)""")
        con.execute("""CREATE TABLE IF NOT EXISTS daily_numbers (
            day TEXT PRIMARY KEY, numbers TEXT NOT NULL,
            closes TEXT, jodis TEXT, confidence TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS real_results (
            day TEXT PRIMARY KEY, jodi TEXT NOT NULL)""")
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
    return "01-01-2027", CHART_HISTORY[-1]


def get_last_given_open():
    prev_day = yesterday_key(today_key())
    with connect_db() as con:
        row = con.execute("SELECT numbers FROM daily_numbers WHERE day=?", (prev_day,)).fetchone()
        if row and row[0]:
            return [int(x) for x in row[0].split(",") if x.strip().isdigit()]
    return []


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

    exclude_open = set(LAST_GIVEN_OPEN) | set(get_last_given_open())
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
        con.execute("""INSERT OR REPLACE INTO daily_numbers(day, numbers, closes, jodis, confidence)
                       VALUES(?,?,?,?,?)""",
                    (day, ",".join(map(str, open_nums)), ",".join(map(str, close_nums)),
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
        con.execute("""INSERT INTO subscribers(chat_id, chat_type, active)
                       VALUES(?,?,1)
                       ON CONFLICT(chat_id) DO UPDATE SET active=1, chat_type=excluded.chat_type""",
                    (chat.id, chat.type))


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
    success, failed = 0, 0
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
    tricks_block = format_tricks_summary(last_jodi)
    return (
        "🎯 DAILY 5 OPEN | JODI BOT (ADVANCE)\n\n"
        f"📅 Date: {datetime.now(TZ).strftime('%d-%m-%Y')}\n"
        f"📌 Last Result ({last_day}): {last_jodi}\n"
        f"📊 Backtest: {bt['hits']}/{bt['tested']} ({bt['accuracy']}%)\n\n"
        f"{format_open_close_jodi(open_nums, close_nums, jodi_list, conf_str)}\n\n"
        f"🧮 LIFETIME TRICKS SUMMARY:\n{tricks_block}\n\n"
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
        "Features: Markov Chain + Confidence Score + Backtest + 11 Lifetime Tricks\n\n"
        "Commands:\n"
        "/today - Today's numbers\n"
        "/tricks - Full Lifetime Tricks report\n"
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


@bot.message_handler(commands=["tricks"])
def tricks_cmd(message):
    last_day, last_jodi = get_last_real_jodi()
    now = datetime.now(TZ)
    andar = get_andar_haruf_tricks(last_jodi)
    bahar = get_bahar_haruf_tricks(last_jodi)
    t24 = get_24_jodi_tricks(last_jodi, now)
    t16 = get_16_jodi_haruf_trick1(last_jodi)
    fg = get_fbad_gbad_6_haruf(last_jodi)
    dayfix = get_dayfix_jodis(now)
    datefix = get_datefix_haruf(now) or "-"
    otc4 = get_otc_plus4_trick(last_jodi)
    matrix = LIFETIME_MATRIX_CHART.get(last_jodi)

    msg = (
        f"🧮 LIFETIME TRICKS REPORT\n"
        f"📅 Date: {now.strftime('%d-%m-%Y')} | Based on ({last_day}): {last_jodi}\n\n"
        f"1️⃣ Dayfix (With Palti): {', '.join(dayfix)}\n"
        f"2️⃣ Datefix Haruf (A/B): {datefix}{datefix}{datefix}\n"
        f"3️⃣ Jodi Total: {get_jodi_total(last_jodi)} | Diff: {get_jodi_difference(last_jodi)}\n"
        f"4️⃣ OTC (+4 Trick): {', '.join(map(str, otc4))}\n\n"
        f"5️⃣ Andar Side Haruf:\n"
        f"   • Fixed: {', '.join(map(str, andar['fixed']))}\n"
        f"   • Bahar ±1: {', '.join(map(str, andar['bahar_pm1']))}\n"
        f"   • Bahar +1/+2: {', '.join(map(str, andar['bahar_p1p2']))}\n"
        f"   • Sum +1/+2: {', '.join(map(str, andar['sum_p1p2']))}\n\n"
        f"6️⃣ Bahar Side Haruf:\n"
        f"   • Fixed: {', '.join(map(str, bahar['fixed']))}\n"
        f"   • Andar +2/+3: {', '.join(map(str, bahar['andar_p2p3']))}\n"
        f"   • Bahar +1/+2: {', '.join(map(str, bahar['bahar_p1p2']))}\n"
        f"   • Bahar Same +1: {', '.join(map(str, bahar['bahar_same_p1']))}\n\n"
        f"7️⃣ 24-Jodi Base:\n"
        f"   • Date+1 Base: {', '.join(t24['trick3_base'])}\n"
        f"   • Bahar Seq (6): {', '.join(t24['trick4_seq'])}\n\n"
        f"8️⃣ 16-Jodi + Haruf:\n"
        f"   • Main: {', '.join(t16['jodis'])}\n"
        f"   • Support: {t16['support_haruf']}{t16['support_haruf']}{t16['support_haruf']}\n\n"
        f"9️⃣ Fbad-Gbad 6-Haruf:\n"
        f"   • Backward: {', '.join(map(str, fg['backward_6']))}\n"
        f"   • Forward: {', '.join(map(str, fg['forward_6']))}\n"
        f"   • Fixed Bahar (7): {', '.join(map(str, fg['fixed_bahar_7']))}\n"
    )
    if matrix:
        msg += f"\n🔟 Matrix Chart ({last_jodi}): {', '.join(map(str, matrix))}"
    bot.reply_to(message, msg)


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
        "🧠 Engines: Markov + Transition + Confidence + Backtest + 11 Lifetime Tricks"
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
    bot.reply_to(message, f"✅ Result saved: {day} → {jodi}\n\n"
                          f"📌 Open: {jodi[0]} | Close: {jodi[1]}\n"
                          f"🤖 Analysis automatically update ho gaya!")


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
