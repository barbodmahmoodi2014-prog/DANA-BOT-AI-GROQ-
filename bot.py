
import os
import re
import json
import time
import logging
import threading
from io import BytesIO
from collections import OrderedDict
from datetime import datetime

import requests
import telebot
from telebot import types

import services
import state


# =========================================================
# CONFIGURATION
# =========================================================

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN در تنظیمات هاست ثبت نشده است.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

LOG = logging.getLogger("DANABOT")
telebot.logger.disabled = True

sessions = OrderedDict()
SESSION_TIMEOUT = 1800
MAX_SESSIONS = 1000
MAX_HISTORY_MESSAGES = 8

DIGIT_MAP = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789"
)


# =========================================================
# MENU AND MODES
# =========================================================

INTRO = (
    "دانابات | DANABOT AI\n\n"
    "برای شروع، زبان موردنظر خود را انتخاب کن.\n"
    "با انتخاب زبان، شناسه عددی و زبان حساب ذخیره می‌شود.\n"
    "اطلاعات حساس ارسال نکن."
)

HELP_FA = """
راهنمای DANABOT AI

/start شروع ربات
/menu منوی اصلی
/language تغییر زبان
/help راهنما
/about درباره ربات

/ask متن گفت‌وگو
/web موضوع جست‌وجو
/research موضوع تحقیق
/image توضیح تصویر
/music نام آهنگ یا خواننده

/remember متن ذخیره‌شده
/memory نمایش حافظه
/forget پاک‌کردن حافظه
/erase حذف اطلاعات حساب

/remind 18:30 انجام تکالیف
/reminders نمایش یادآوری‌ها
/cancelreminder 1 لغو یادآوری
/cancelreminder all لغو همه یادآوری‌ها

/clear پاک‌کردن تاریخچه گفت‌وگو

برای گفت‌وگوی صوتی، ویس ارسال کن.
سقف مصرف کاربران عادی: ۵۰ درخواست روزانه.
"""

HELP_EN = """
DANABOT AI Help

/start Start
/menu Main menu
/language Change language
/help Help
/about About

/ask Ask AI
/web Search the web
/research Research
/image Generate an image
/music Search music

/remember Save information
/memory Show saved information
/forget Delete saved information
/erase Delete account data

/remind 18:30 Do homework
/reminders Show reminders
/cancelreminder 1 Cancel a reminder
/cancelreminder all Cancel all reminders

/clear Clear conversation history

Send a voice message to talk with DANABOT AI.
Daily limit: 50 requests.
"""

MODES = {
    "game": {
        "fa": "🎲 بازی و سرگرمی",
        "en": "🎲 Games",
        "instruction": (
            "Host an interactive game, quiz or riddle. "
            "Ask one question at a time."
        ),
        "description_fa": "حالت بازی فعال شد. یک بازی یا معما شروع کن.",
        "description_en": "Game mode activated. Start a game or ask for a riddle."
    },
    "tasks": {
        "fa": "📝 کارهای روزمره",
        "en": "📝 Daily tasks",
        "instruction": "Help with writing, editing, summaries and planning.",
        "description_fa": "حالت کارهای روزمره فعال شد. چه کاری انجام دهیم؟",
        "description_en": "Daily tasks mode activated. What do you need?"
    },
    "idea": {
        "fa": "💡 ایده‌پردازی",
        "en": "💡 Ideas",
        "instruction": "Brainstorm practical and creative ideas.",
        "description_fa": "حالت ایده‌پردازی فعال شد. موضوع ایده را بگو.",
        "description_en": "Idea mode activated. Tell me your topic."
    },
    "info": {
        "fa": "🌍 اطلاعات عمومی",
        "en": "🌍 Knowledge",
        "instruction": "Explain facts clearly, accurately and simply.",
        "description_fa": "حالت اطلاعات عمومی فعال شد. سؤالت را بپرس.",
        "description_en": "Knowledge mode activated. Ask your question."
    },
    "ai": {
        "fa": "💬 گفت‌وگوی آزاد",
        "en": "💬 AI chat",
        "instruction": "Be a concise and practical assistant.",
        "description_fa": "گفت‌وگوی آزاد فعال شد.",
        "description_en": "AI chat mode activated."
    },
    "translate": {
        "fa": "🌐 ترجمه",
        "en": "🌐 Translate",
        "instruction": "Translate faithfully. Return only the translation.",
        "description_fa": "حالت ترجمه فعال شد. متن را ارسال کن.",
        "description_en": "Translation mode activated. Send your text."
    },
    "music": {
        "fa": "🎵 موسیقی",
        "en": "🎵 Music",
        "instruction": "Help the user with music-related questions.",
        "description_fa": "برای جست‌وجوی آهنگ از /music استفاده کن.",
        "description_en": "Use /music to search for music."
    },
    "image": {
        "fa": "🎨 تولید تصویر",
        "en": "🎨 Create image",
        "instruction": "Help the user create detailed image prompts.",
        "description_fa": "برای ساخت تصویر از /image استفاده کن.",
        "description_en": "Use /image to generate an image."
    }
}


# =========================================================
# GENERAL HELPERS
# =========================================================

def normalize_digits(value):
    return str(value or "").translate(DIGIT_MAP)


def clean_text(value):
    value = str(value or "")

    value = re.sub(
        r'\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)',
        r'\1',
        value,
        flags=re.I
    )

    value = re.sub(
        r'(?i)\b(?:https?://|www\.)[^\s<>()]+',
        '',
        value
    )

    lines = []

    for line in value.splitlines():
        if line.strip().lower().startswith(
            ("منابع:", "منبع:", "sources:", "source:")
        ):
            continue

        lines.append(line)

    value = "\n".join(lines)
    value = re.sub(r'[ \t]{2,}', ' ', value)
    value = re.sub(r'\n{3,}', '\n\n', value)

    return value.strip()


def track(uid, message):
    if message and getattr(message, "message_id", None):
        try:
            state.track_message(uid, message.message_id)
        except Exception:
            LOG.exception("Message tracking failed")


def send(bot, uid, message_text, reply_markup=None):
    message_text = clean_text(message_text)

    if not message_text:
        message_text = "پاسخی برای نمایش وجود ندارد."

    sent_messages = []

    for start in range(0, len(message_text), 3500):
        part = message_text[start:start + 3500]

        sent = bot.send_message(
            uid,
            part,
            reply_markup=reply_markup if start == 0 else None,
            disable_web_page_preview=True
        )

        track(uid, sent)
        sent_messages.append(sent)

    return sent_messages[-1] if sent_messages else None


def get_profile(uid):
    return state.profile(uid)


def get_language(uid):
    profile = get_profile(uid)

    if not profile:
        return None

    return profile[0]


def get_session(uid):
    now = time.monotonic()

    expired = []

    for user_id, item in sessions.items():
        if now - item["time"] > SESSION_TIMEOUT:
            expired.append(user_id)

    for user_id in expired:
        sessions.pop(user_id, None)

    item = sessions.pop(
        uid,
        {
            "mode": "ai",
            "history": []
        }
    )

    item["time"] = now
    sessions[uid] = item

    while len(sessions) > MAX_SESSIONS:
        sessions.popitem(last=False)

    return item


def reset_session(uid):
    sessions.pop(uid, None)


def reserve(uid):
    return state.reserve(uid, state.today())


def daily_limit_message(lang):
    if lang == "en":
        return "Your daily limit of 50 requests has been reached."

    return (
        "سهمیه روزانه ۵۰ درخواست تمام شده است. "
        "بعد از نیمه‌شب به وقت تهران دوباره تلاش کن."
    )


def language_keyboard():
    keyboard = types.ReplyKeyboardMarkup(
        resize_keyboard=True,
        one_time_keyboard=True
    )

    keyboard.row("فارسی ✓", "English ✓")

    return keyboard


def menu(bot, uid, lang):
    keyboard = types.ReplyKeyboardMarkup(
        resize_keyboard=True
    )

    if lang == "en":
        labels = [
            MODES["game"]["en"],
            MODES["tasks"]["en"],
            MODES["idea"]["en"],
            MODES["info"]["en"],
            MODES["ai"]["en"],
            MODES["translate"]["en"],
            MODES["music"]["en"],
            MODES["image"]["en"]
        ]

        title = "Choose a section."

    else:
        labels = [
            MODES["game"]["fa"],
            MODES["tasks"]["fa"],
            MODES["idea"]["fa"],
            MODES["info"]["fa"],
            MODES["ai"]["fa"],
            MODES["translate"]["fa"],
            MODES["music"]["fa"],
            MODES["image"]["fa"]
        ]

        title = "یک بخش را انتخاب کن."

    for index in range(0, len(labels), 2):
        keyboard.row(*labels[index:index + 2])

    sent = bot.send_message(
        uid,
        title,
        reply_markup=keyboard
    )

    track(uid, sent)


def get_selected_mode(raw):
    for mode_name, data in MODES.items():
        if raw in (data["fa"], data["en"]):
            return mode_name

    return None


# =========================================================
# MEMORY
# =========================================================

def save_memory(uid, note):
    with state.db() as conn:
        conn.execute(
            "UPDATE profiles SET note=? WHERE uid=?",
            (note, uid)
        )


def read_memory(uid):
    profile = get_profile(uid)

    if not profile:
        return ""

    return profile[1] or ""


def forget_memory(uid):
    save_memory(uid, "")


def erase_account(uid):
    with state.db() as conn:
        conn.execute("DELETE FROM profiles WHERE uid=?", (uid,))
        conn.execute("DELETE FROM usage WHERE uid=?", (uid,))
        conn.execute(
            "DELETE FROM tracked_messages WHERE uid=?",
            (uid,)
        )

        conn.execute(
            "DELETE FROM reminders WHERE uid=?",
            (uid,)
        )

    reset_session(uid)


# =========================================================
# REMINDERS
# =========================================================

def init_reminders():
    with state.db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uid INTEGER NOT NULL,
                remind_time TEXT NOT NULL,
                message TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_sent TEXT NOT NULL DEFAULT ''
            )
        """)


def add_reminder(bot, uid, lang, argument):
    argument = normalize_digits(argument).strip()

    match = re.match(
        r"^(\d{1,2}):(\d{2})\s+(.+)$",
        argument
    )

    if not match:
        return send(
            bot,
            uid,
            "نمونه صحیح:\n/remind 18:30 انجام تکالیف"
        )

    hour = int(match.group(1))
    minute = int(match.group(2))
    reminder_text = match.group(3).strip()

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return send(bot, uid, "ساعت واردشده معتبر نیست.")

    if len(reminder_text) > 500:
        return send(bot, uid, "متن یادآوری بیش از حد طولانی است.")

    remind_time = f"{hour:02d}:{minute:02d}"

    with state.db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO reminders(uid, remind_time, message)
            VALUES(?,?,?)
            """,
            (uid, remind_time, reminder_text)
        )

        reminder_id = cursor.lastrowid

    return send(
        bot,
        uid,
        f"یادآوری ثبت شد.\nشماره: {reminder_id}\nساعت: {remind_time}"
    )


def show_reminders(bot, uid, lang):
    with state.db() as conn:
        rows = conn.execute(
            """
            SELECT id, remind_time, message
            FROM reminders
            WHERE uid=? AND enabled=1
            ORDER BY remind_time
            """,
            (uid,)
        ).fetchall()

    if not rows:
        return send(bot, uid, "یادآوری فعالی نداری.")

    lines = [
        f"{row[0]}. {row[1]} — {row[2]}"
        for row in rows
    ]

    return send(
        bot,
        uid,
        "یادآوری‌های فعال:\n" + "\n".join(lines)
    )


def cancel_reminder(bot, uid, argument):
    argument = normalize_digits(argument).strip()

    with state.db() as conn:
        if argument.lower() in ("all", "همه"):
            cursor = conn.execute(
                """
                UPDATE reminders
                SET enabled=0
                WHERE uid=? AND enabled=1
                """,
                (uid,)
            )

        elif argument.isdigit():
            cursor = conn.execute(
                """
                UPDATE reminders
                SET enabled=0
                WHERE uid=? AND id=? AND enabled=1
                """,
                (uid, int(argument))
            )

        else:
            return send(
                bot,
                uid,
                "شماره یادآوری را وارد کن یا بنویس all."
            )

    if cursor.rowcount:
        return send(bot, uid, "یادآوری لغو شد.")

    return send(bot, uid, "یادآوری فعالی پیدا نشد.")


def reminder_worker(bot):
    while True:
        try:
            now = datetime.now(state.ZONE)

            today = now.date().isoformat()
            current_time = now.strftime("%H:%M")

            with state.db() as conn:
                rows = conn.execute(
                    """
                    SELECT id, uid, message
                    FROM reminders
                    WHERE enabled=1
                    AND remind_time<=?
                    AND last_sent<>?
                    """,
                    (current_time, today)
                ).fetchall()

            for reminder_id, uid, reminder_text in rows:
                try:
                    send(
                        bot,
                        uid,
                        "⏰ یادآوری:\n" + reminder_text
                    )

                    with state.db() as conn:
                        conn.execute(
                            """
                            UPDATE reminders
                            SET last_sent=?
                            WHERE id=?
                            """,
                            (today, reminder_id)
                        )

                except Exception:
                    LOG.exception(
                        "Reminder delivery failed: id=%s",
                        reminder_id
                    )

        except Exception:
            LOG.exception("Reminder worker failed")

        time.sleep(15)


# =========================================================
# OPENAI VOICE
# =========================================================

def transcribe_voice(audio_bytes, filename, mime):
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY در تنظیمات هاست ثبت نشده است."
        )

    response = requests.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers={
            "Authorization": f"Bearer {api_key}"
        },
        files={
            "file": (filename, audio_bytes, mime)
        },
        data={
            "model": "gpt-4o-mini-transcribe",
            "response_format": "json"
        },
        timeout=(15, 180)
    )

    response.raise_for_status()

    return response.json().get("text", "").strip()


def create_speech(text, lang):
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY در تنظیمات هاست ثبت نشده است."
        )

    instructions = (
        "Speak naturally and clearly in Persian."
        if lang == "fa"
        else "Speak naturally and clearly in English."
    )

    response = requests.post(
        "https://api.openai.com/v1/audio/speech",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        json={
            "model": "gpt-4o-mini-tts",
            "voice": "marin",
            "input": text[:4000],
            "instructions": instructions,
            "response_format": "mp3"
        },
        timeout=(15, 180)
    )

    response.raise_for_status()

    if not response.content:
        raise RuntimeError("صدای خروجی خالی است.")

    audio = BytesIO(response.content)
    audio.name = "danabot_reply.mp3"

    return audio


def handle_voice(bot, msg):
    if msg.chat.type != "private" or msg.from_user.is_bot:
        return

    uid = msg.from_user.id
    profile = get_profile(uid)

    if not profile:
        return send(
            bot,
            uid,
            "ابتدا /start را بزن و زبان را انتخاب کن."
        )

    lang, note = profile

    if not reserve(uid):
        return send(bot, uid, daily_limit_message(lang))

    media = msg.voice or msg.audio

    if not media:
        return

    if media.file_size and media.file_size > 25 * 1024 * 1024:
        return send(
            bot,
            uid,
            "حجم فایل صوتی باید کمتر از ۲۵ مگابایت باشد."
        )

    status = None

    try:
        status = bot.send_message(
            uid,
            "🎙️ در حال گوش‌دادن به ویس..."
        )
        track(uid, status)

        file_info = bot.get_file(media.file_id)
        audio_bytes = bot.download_file(file_info.file_path)

        if not audio_bytes:
            raise RuntimeError("فایل صوتی دریافت نشد.")

        if msg.voice:
            filename = "voice.ogg"
            mime = "audio/ogg"
        else:
            filename = "audio.mp3"
            mime = media.mime_type or "audio/mpeg"

        transcript = transcribe_voice(
            audio_bytes,
            filename,
            mime
        )

        if not transcript:
            return send(
                bot,
                uid,
                "صدای قابل تشخیصی در ویس پیدا نکردم."
            )

        current = get_session(uid)
        history = current["history"]

        system = (
            f"You are DANABOT AI. Reply in {lang}. "
            "Answer the transcribed voice message directly. "
            "Be accurate and concise. "
            "Never include URLs or source lists. "
            "Use saved information only when relevant.\n"
            "Saved information: "
            + json.dumps(note, ensure_ascii=False)
        )

        answer = services.chat(
            system,
            [*history, services.user(transcript)]
        )

        answer = clean_text(answer)

        if not answer:
            raise RuntimeError("مدل پاسخ خالی برگرداند.")

        history.extend([
            services.user(transcript),
            {"role": "assistant", "content": answer}
        ])

        del history[:-MAX_HISTORY_MESSAGES]

        send(
            bot,
            uid,
            "🎙️ متن ویس:\n"
            + transcript
            + "\n\n💬 پاسخ:\n"
            + answer
        )

        speech = create_speech(answer, lang)

        sent = bot.send_audio(
            uid,
            speech,
            title="DANABOT AI",
            performer="DANABOT AI",
            caption="🔊 پاسخ صوتی دانابات",
            timeout=180
        )

        track(uid, sent)

    except Exception:
        LOG.exception("Voice processing failed")

        send(
            bot,
            uid,
            "در پردازش ویس مشکلی پیش آمد. "
            "کلیدهای OpenAI و Groq و گزارش خطای هاست را بررسی کن."
        )


# =========================
# IMAGE GENERATION
# =========================

def handle_image(bot, uid, prompt):
    if not prompt:
        return send(
            bot,
            uid,
            "توضیح تصویر را بنویس:\n/image یک ماشین اسپرت"
        )

    try:
        send(bot, uid, "🎨 در حال ساخت تصویر...")

        image_file = services.picture(prompt)

        sent = bot.send_photo(
            uid,
            image_file,
            caption="ساخته‌شده با DANABOT AI"
        )

        track(uid, sent)

    except Exception:
        LOG.exception("Image generation failed")

        send(
            bot,
            uid,
            "تولید تصویر انجام نشد. "
            "کلید OpenAI و تنظیمات API را بررسی کنید."
        )


# =========================
# MUSIC
# =========================

def handle_music(bot, uid, query):
    if not query:
        return send(bot, uid, "نام آهنگ یا خواننده را بنویس.")

    try:
        result = services.song(query)

        if not result:
            return send(bot, uid, "آهنگ موردنظر پیدا نشد.")

        title, artist, credit, audio_file = result

        sent = bot.send_audio(
            uid,
            audio_file,
            title=title,
            performer=artist,
            caption=credit or "🎵 موسیقی",
            timeout=180
        )

        track(uid, sent)

    except Exception:
        LOG.exception("Music generation failed")
        send(bot, uid, "دریافت موسیقی با خطا مواجه شد.")


# =========================
# AI CHAT
# =========================

def chat_answer(uid, text, lang, note):
    current = get_session(uid)
    history = current["history"]

    mode = current.get("mode", "ai")
    instruction = MODE_INSTRUCTIONS.get(
        mode,
        MODE_INSTRUCTIONS["ai"]
    )

    saved_name = state.user_name(uid)

    system = (
        f"You are DANABOT AI. Reply in {lang}. "
        "Be accurate, useful and concise. "
        "Never include URLs or source lists. "
        "Use saved information only when relevant. "
        + instruction
        + "\nSaved user name: "
        + json.dumps(saved_name, ensure_ascii=False)
        + "\nSaved information: "
        + json.dumps(note, ensure_ascii=False)
    )

    answer = services.chat(
        system,
        [*history, services.user(text)]
    )

    answer = clean_text(answer)

    if not answer:
        raise RuntimeError("مدل پاسخ خالی برگرداند.")

    history.extend([
        services.user(text),
        {"role": "assistant", "content": answer}
    ])

    del history[:-8]

    return answer


# =========================
# WEB RESEARCH
# =========================

def handle_research(bot, uid, query, lang, note):
    if not query:
        return send(bot, uid, "موضوع جست‌وجو را بنویس.")

    try:
        send(bot, uid, "🔎 در حال جست‌وجو...")

        current = get_session(uid)

        answer = services.research(
            query,
            lang,
            detailed=True,
            note=note,
            history=current["history"]
        )

        send(bot, uid, answer)

    except Exception:
        LOG.exception("Research failed")

        send(
            bot,
            uid,
            "جست‌وجوی اینترنتی انجام نشد. "
            "کلید TAVILY_API_KEY را بررسی کنید."
        )


# =========================
# TEXT DISPATCH
# =========================

def dispatch(bot, msg):
    if msg.chat.type != "private" or msg.from_user.is_bot:
        return

    uid = msg.from_user.id
    raw = (msg.text or "").strip()

    if not raw:
        return

    cmd = ""
    rest = raw

    if raw.startswith("/"):
        parts = raw.split(maxsplit=1)
        cmd = parts[0][1:].split("@")[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

    profile = get_profile(uid)

    # LANGUAGE SELECTION
    if raw in ("فارسی ✓", "English ✓"):
        lang = "fa" if raw == "فارسی ✓" else "en"

        state.consent(uid, lang)
        sessions.pop(uid, None)

        return menu(bot, uid, lang)

    # START
    if cmd == "start":
        if profile:
            return menu(bot, uid, profile[0])

        keyboard = types.ReplyKeyboardMarkup(
            resize_keyboard=True,
            one_time_keyboard=True
        )
        keyboard.row("فارسی ✓", "English ✓")

        sent = bot.send_message(
            uid,
            INTRO,
            reply_markup=keyboard
        )
        track(uid, sent)
        return

    if not profile:
        return send(
            bot,
            uid,
            "برای شروع ابتدا دستور /start را بزن."
        )

    lang, note = profile

    # MENU
    if cmd == "menu":
        return menu(bot, uid, lang)

    # LANGUAGE
    if cmd == "language":
        keyboard = types.ReplyKeyboardMarkup(
            resize_keyboard=True,
            one_time_keyboard=True
        )
        keyboard.row("فارسی ✓", "English ✓")

        sent = bot.send_message(
            uid,
            "زبان را انتخاب کن:",
            reply_markup=keyboard
        )
        track(uid, sent)
        return

    # HELP
    if cmd == "help":
        return send(bot, uid, HELP)

    # ABOUT
    if cmd == "about":
        return send(
            bot,
            uid,
            "DANABOT AI\n"
            "سازنده: باربد محمودی\n"
            "هوش مصنوعی، فراتر از یک گفت‌وگو."
        )

    # CLEAR CHAT
    if cmd in ("clear", "reset"):
        sessions.pop(uid, None)
        return send(bot, uid, "گفت‌وگو پاک شد.")

    # SAVE MEMORY
    if cmd == "remember":
        if not rest:
            return send(
                bot,
                uid,
                "نمونه:\n/remember علاقه‌مند به فوتبال هستم"
            )

        if len(rest) > 300:
            return send(
                bot,
                uid,
                "یادداشت باید حداکثر ۳۰۰ نویسه باشد."
            )

        set_note(uid, rest)
        return send(bot, uid, "یادداشت ذخیره شد.")

    # SHOW MEMORY
    if cmd == "memory":
        return send(
            bot,
            uid,
            note or "حافظه‌ای ثبت نشده است."
        )

    # FORGET MEMORY
    if cmd == "forget":
        set_note(uid, "")
        return send(bot, uid, "حافظه پاک شد.")

    # DELETE ACCOUNT
    if cmd == "erase":
        delete_profile(uid)
        sessions.pop(uid, None)

        return send(
            bot,
            uid,
            "اطلاعات حساب حذف شد. برای شروع دوباره /start را بزن."
        )

    # REMINDERS
    if cmd == "remind":
        return add_reminder(bot, uid, lang, rest)

    if cmd == "reminders":
        return show_reminders(bot, uid)

    if cmd == "cancelreminder":
        return cancel_reminder(bot, uid, rest)

    # IMAGE
    if cmd in ("image", "draw"):
        if not reserve(uid):
            return send(
                bot,
                uid,
                "سهمیه روزانه ۵۰ درخواست تمام شده است."
            )

        return handle_image(bot, uid, rest)

    # MUSIC
    if cmd in ("music", "musicsearch"):
        if not reserve(uid):
            return send(
                bot,
                uid,
                "سهمیه روزانه ۵۰ درخواست تمام شده است."
            )

        return handle_music(bot, uid, rest)

    # WEB / RESEARCH
    if cmd in ("web", "research"):
        if not reserve(uid):
            return send(
                bot,
                uid,
                "سهمیه روزانه ۵۰ درخواست تمام شده است."
            )

        return handle_research(
            bot,
            uid,
            rest,
            lang,
            note
        )

    # MODE SELECTION
    if raw in MODES:
        current = get_session(uid)
        current["mode"] = MODES[raw]
        current["history"] = []

        return send(
            bot,
            uid,
            "حالت گفت‌وگو تغییر کرد. پیام خود را ارسال کن."
        )

    # DAILY LIMIT
    if not reserve(uid):
        return send(
            bot,
            uid,
            "سهمیه روزانه ۵۰ درخواست تمام شده است. "
            "بعد از نیمه‌شب تهران دوباره تلاش کن."
        )

    # AI CHAT
    try:
        answer = chat_answer(
            uid,
            raw,
            lang,
            note
        )

        send(bot, uid, answer)

    except Exception:
        LOG.exception(
            "Text message processing failed for uid=%s",
            uid
        )

        send(
            bot,
            uid,
            "در پردازش پیام مشکلی پیش آمد. لطفاً دوباره تلاش کن."
        )


# =========================
# MAIN
# =========================

def main():
    state.init()
    init_reminders()

    bot = telebot.TeleBot(
        BOT_TOKEN,
        parse_mode=None
    )

    @bot.message_handler(
        content_types=["voice", "audio"]
    )
    def voice_handler(message):
        try:
            handle_voice(bot, message)

        except Exception:
            LOG.exception("Voice processing failed")

            send(
                bot,
                message.chat.id,
                "در پردازش فایل صوتی مشکلی پیش آمد."
            )

    @bot.message_handler(
        content_types=["text"]
    )
    def text_handler(message):
        try:
            dispatch(bot, message)

        except Exception:
            LOG.exception("Text processing failed")

            send(
                bot,
                message.chat.id,
                "در پردازش پیام مشکلی پیش آمد."
            )

    import threading

    threading.Thread(
        target=reminder_worker,
        args=(bot,),
        daemon=True
    ).start()

    LOG.info("DANABOT AI is running...")

    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )


if __name__ == "__main__":
    main()