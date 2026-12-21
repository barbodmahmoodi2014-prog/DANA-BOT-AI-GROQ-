
import os
import re
import json
import time
import logging
from io import BytesIO
from collections import OrderedDict

import requests
import telebot
from telebot import types

import services
import state


# =========================
# CONFIG
# =========================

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


# =========================
# MENU
# =========================

MODES = {
    "🎲 بازی و سرگرمی": "game",
    "🎲 Games": "game",
    "📝 کارهای روزمره": "tasks",
    "📝 Daily tasks": "tasks",
    "💡 ایده‌پردازی": "idea",
    "💡 Ideas": "idea",
    "🌍 اطلاعات عمومی": "info",
    "🌍 Knowledge": "info",
    "💬 گفت‌وگوی آزاد": "ai",
    "💬 AI chat": "ai",
    "🌐 ترجمه": "translate",
    "🌐 Translate": "translate",
    "🎵 موسیقی": "music",
    "🎵 Music": "music",
    "🎨 تولید تصویر": "image",
    "🎨 Create image": "image",
}

MODE_INSTRUCTIONS = {
    "game": "Host an interactive game, quiz or riddle. Ask one question at a time.",
    "tasks": "Help with writing, editing, summaries and planning.",
    "idea": "Brainstorm practical and creative ideas.",
    "info": "Explain facts clearly and accurately.",
    "ai": "Be a concise and practical assistant.",
    "translate": "Translate faithfully. Return only the translation.",
}


INTRO = (
    "دانابات | DANABOT AI\n\n"
    "برای شروع، زبان موردنظر خود را انتخاب کن.\n\n"
    "با انتخاب زبان، ذخیره شناسه عددی، زبان و میزان مصرف "
    "در ربات انجام می‌شود. اطلاعات حساس ارسال نکن."
)

HELP = """
راهنمای DANABOT AI

/start شروع ربات
/menu منوی اصلی
/language تغییر زبان
/help راهنما
/about درباره ربات

/ask گفت‌وگوی هوش مصنوعی
/web جست‌وجوی اینترنتی
/research تحقیق
/image تولید تصویر
/music جست‌وجوی موسیقی

/remember متن ذخیره‌شده
/memory نمایش حافظه
/forget پاک‌کردن حافظه
/erase حذف حساب

/remind 18:30 انجام تکالیف
/reminders نمایش یادآوری‌ها
/cancelreminder 1 لغو یادآوری

/clear پاک‌کردن گفت‌وگو

برای گفت‌وگوی صوتی، ویس ارسال کن.
سقف مصرف کاربران عادی: ۵۰ درخواست روزانه.
"""


# =========================
# GENERAL FUNCTIONS
# =========================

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
        state.track_message(uid, message.message_id)


def send(bot, uid, text):
    text = clean_text(text)

    if not text:
        text = "پاسخی برای نمایش وجود ندارد."

    for start in range(0, len(text), 3500):
        message = bot.send_message(
            uid,
            text[start:start + 3500],
            disable_web_page_preview=True
        )
        track(uid, message)


def send_file(bot, uid, file, caption=""):
    message = bot.send_document(
        uid,
        file,
        caption=caption
    )
    track(uid, message)


def menu(bot, uid, lang):
    keyboard = types.ReplyKeyboardMarkup(
        resize_keyboard=True
    )

    if lang == "en":
        labels = [
            "🎲 Games", "📝 Daily tasks",
            "💡 Ideas", "🌍 Knowledge",
            "💬 AI chat", "🌐 Translate",
            "🎵 Music", "🎨 Create image"
        ]
        title = "Choose a section."
    else:
        labels = [
            "🎲 بازی و سرگرمی", "📝 کارهای روزمره",
            "💡 ایده‌پردازی", "🌍 اطلاعات عمومی",
            "💬 گفت‌وگوی آزاد", "🌐 ترجمه",
            "🎵 موسیقی", "🎨 تولید تصویر"
        ]
        title = "یک بخش را انتخاب کن."

    for i in range(0, len(labels), 2):
        keyboard.row(*labels[i:i + 2])

    message = bot.send_message(
        uid,
        title,
        reply_markup=keyboard
    )
    track(uid, message)


def get_session(uid):
    now = time.monotonic()

    while sessions:
        first = next(iter(sessions.values()))
        if first["time"] >= now - 1800:
            break
        sessions.popitem(last=False)

    item = sessions.pop(
        uid,
        {"mode": "ai", "history": []}
    )

    item["time"] = now
    sessions[uid] = item

    if len(sessions) > 1000:
        sessions.popitem(last=False)

    return item


def get_profile(uid):
    return state.profile(uid)


def set_note(uid, note):
    with state.db() as conn:
        conn.execute(
            "UPDATE profiles SET note=? WHERE uid=?",
            (note, uid)
        )


def delete_profile(uid):
    with state.db() as conn:
        conn.execute("DELETE FROM profiles WHERE uid=?", (uid,))
        conn.execute("DELETE FROM usage WHERE uid=?", (uid,))
        conn.execute(
            "DELETE FROM tracked_messages WHERE uid=?",
            (uid,)
        )
        conn.execute("DELETE FROM reminders WHERE uid=?", (uid,))


def reserve(uid):
    return state.reserve(uid, state.today())


def language_index(lang):
    return 1 if lang == "en" else 0


# =========================
# REMINDERS
# =========================

DIGIT_MAP = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789"
)


def normalize_digits(value):
    return str(value or "").translate(DIGIT_MAP)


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
        r"^(\d{1,2}:\d{2})\s+(.+)$",
        argument
    )

    if not match:
        return send(
            bot,
            uid,
            "نمونه صحیح:\n/remind 18:30 انجام تکالیف"
        )

    hour, minute = map(int, match.group(1).split(":"))

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return send(bot, uid, "ساعت واردشده معتبر نیست.")

    remind_time = f"{hour:02d}:{minute:02d}"
    message = match.group(2).strip()

    if len(message) > 500:
        return send(bot, uid, "متن یادآوری بیش از حد طولانی است.")

    with state.db() as conn:
        cursor = conn.execute(
            "INSERT INTO reminders(uid, remind_time, message) "
            "VALUES(?,?,?)",
            (uid, remind_time, message)
        )
        reminder_id = cursor.lastrowid

    send(
        bot,
        uid,
        f"یادآوری ثبت شد.\nشماره: {reminder_id}\nساعت: {remind_time}"
    )


def show_reminders(bot, uid):
    with state.db() as conn:
        rows = conn.execute(
            "SELECT id, remind_time, message FROM reminders "
            "WHERE uid=? AND enabled=1 ORDER BY remind_time",
            (uid,)
        ).fetchall()

    if not rows:
        return send(bot, uid, "یادآوری فعالی نداری.")

    lines = [
        f"{row[0]}. {row[1]} — {row[2]}"
        for row in rows
    ]

    send(bot, uid, "یادآوری‌های فعال:\n" + "\n".join(lines))


def cancel_reminder(bot, uid, argument):
    argument = normalize_digits(argument).strip()

    with state.db() as conn:
        if argument in ("همه", "all"):
            cursor = conn.execute(
                "UPDATE reminders SET enabled=0 "
                "WHERE uid=? AND enabled=1",
                (uid,)
            )
        elif argument.isdigit():
            cursor = conn.execute(
                "UPDATE reminders SET enabled=0 "
                "WHERE uid=? AND id=? AND enabled=1",
                (uid, int(argument))
            )
        else:
            return send(
                bot,
                uid,
                "شماره یادآوری را وارد کن."
            )

    if cursor.rowcount:
        send(bot, uid, "یادآوری لغو شد.")
    else:
        send(bot, uid, "یادآوری فعالی پیدا نشد.")


def reminder_worker(bot):
    while True:
        try:
            now = state.datetime.now(state.ZONE)
            today = now.date().isoformat()
            current_time = now.strftime("%H:%M")

            with state.db() as conn:
                rows = conn.execute(
                    "SELECT id, uid, message FROM reminders "
                    "WHERE enabled=1 AND remind_time<=? "
                    "AND last_sent<>?",
                    (current_time, today)
                ).fetchall()

            for reminder_id, uid, message in rows:
                try:
                    send(
                        bot,
                        uid,
                        "⏰ یادآوری روزانه:\n" + message
                    )

                    with state.db() as conn:
                        conn.execute(
                            "UPDATE reminders SET last_sent=? "
                            "WHERE id=?",
                            (today, reminder_id)
                        )

                except Exception:
                    LOG.exception("Reminder delivery failed")

        except Exception:
            LOG.exception("Reminder worker failed")

        time.sleep(15)


# =========================
# OPENAI VOICE
# =========================

def transcribe_voice(audio_bytes, filename, mime):
    key = os.getenv("OPENAI_API_KEY")

    if not key:
        raise RuntimeError(
            "OPENAI_API_KEY در تنظیمات هاست ثبت نشده است."
        )

    response = requests.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers={
            "Authorization": f"Bearer {key}"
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
    key = os.getenv("OPENAI_API_KEY")

    if not key:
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
            "Authorization": f"Bearer {key}",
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
            INTRO + "\n\nابتدا /start را بزن."
        )

    lang, note = profile
    lang_index = language_index(lang)

    if not reserve(uid):
        return send(
            bot,
            uid,
            "سهمیه روزانه ۵۰ درخواست تمام شده است."
        )

    media = msg.voice or msg.audio

    if not media:
        return

    if media.file_size and media.file_size > 25 * 1024 * 1024:
        return send(
            bot,
            uid,
            "حجم فایل صوتی باید کمتر از ۲۵ مگابایت باشد."
        )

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

        filename = "voice.ogg" if msg.voice else "audio.mp3"
        mime = (
            "audio/ogg"
            if msg.voice
            else (media.mime_type or "audio/mpeg")
        )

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
        del history[:-8]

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
            "در پردازش ویس مشکلی پیش آمد. تنظیمات کلیدها و گزارش هاست را بررسی کن."
        )


# =========================
# IMAGE GENERATION
# =========================

def handle_image(bot, uid, prompt):
    if not prompt:
        return send(
            bot,
            uid,
            "توضیح تصویر را بعد از دستور بنویس:\n/image یک ماشین اسپرت"
        )

    try:
        send(bot, uid, "🎨 در حال ساخت تصویر...")

        image = services.picture(prompt)

        sent = bot.send_photo(
            uid,
            image,
            caption="ساخته‌شده با DANABOT AI"
        )
        track(uid, sent)

    except Exception:
        LOG.exception("Image generation failed")
        send(
            bot,
            uid,
            "تولید تصویر انجام نشد. کلید OpenAI و تنظیمات مدل تصویر را بررسی کن."
        )


# =========================
# MUSIC
# =========================

def handle_music(bot, uid, query):
    if not query:
        return send(
            bot,
            uid,
            "نام آهنگ یا خواننده را بنویس."
        )

    try:
        result = services.song(query)

        if not result:
            return send(
                bot,
                uid,
                "آهنگ موردنظر پیدا نشد."
            )

        title, artist, credit, audio = result

        sent = bot.send_audio(
            uid,
            audio,
            title=title,
            performer=artist,
            caption=credit or "🎵 موسیقی",
            timeout=180
        )
        track(uid, sent)

    except Exception:
        LOG.exception("Music search failed")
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
        return send(
            bot,
            uid,
            "موضوع جست‌وجو را بنویس."
        )

    try:
        send(bot, uid, "🔎 در حال جست‌وجو...")

        answer = services.research(
            query,
            lang,
            detailed=True,
            note=note
        )

        send(bot, uid, answer)

    except Exception:
        LOG.exception("Research failed")
        send(
            bot,
            uid,
            "جست‌وجوی اینترنتی انجام نشد. کلید TAVILY_API_KEY را بررسی کن."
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

    # LANGUAGE BUTTONS
    if raw in ("فارسی ✓", "English ✓"):
        lang = "fa" if raw == "فارسی ✓" else "en"

        state.consent(uid, lang)
        sessions.pop(uid, None)

        return menu(bot, uid, lang)

    # START / FIRST ENTRY
    if cmd == "start" or not profile:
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

    lang, note = profile

    # MAIN MENU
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

    # RESET CHAT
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

        with state.db() as conn:
            conn.execute(
                "UPDATE profiles SET note=? WHERE uid=?",
                (rest, uid)
            )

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
        with state.db() as conn:
            conn.execute(
                "UPDATE profiles SET note='' WHERE uid=?",
                (uid,)
            )

        return send(bot, uid, "حافظه پاک شد.")

    # DELETE PROFILE
    if cmd == "erase":
        with state.db() as conn:
            conn.execute(
                "DELETE FROM profiles WHERE uid=?",
                (uid,)
            )
            conn.execute(
                "DELETE FROM usage WHERE uid=?",
                (uid,)
            )
            conn.execute(
                "DELETE FROM tracked_messages WHERE uid=?",
                (uid,)
            )
            conn.execute(
                "DELETE FROM reminders WHERE uid=?",
                (uid,)
            )

        sessions.pop(uid, None)

        return send(
            bot,
            uid,
            "اطلاعات حساب حذف شد. برای شروع دوباره /start را بزن."
        )

    # ABOUT
    if cmd == "about":
        return send(
            bot,
            uid,
            "DANABOT AI\n"
            "سازنده: باربد محمودی\n"
            "هوش مصنوعی، فراتر از یک گفت‌وگو."
        )

    # HELP
    if cmd == "help":
        return send(bot, uid, HELP[1 if lang == "en" else 0])

    # MAIN MENU
    if cmd == "menu":
        return menu(bot, uid, int(lang == "en"))

    # RESET CHAT
    if cmd in ("clear", "reset"):
        sessions.pop(uid, None)
        return send(bot, uid, "گفت‌وگو پاک شد.")

    # CLEAR ALL MESSAGES
    if cmd == "clearall":
        return clear_all(bot, uid, lang)

    # REMINDERS
    if cmd == "remind":
        parsed = parse_reminder_request(rest)

        if parsed:
            remind_time, reminder_text = parsed
        else:
            parts = rest.split(maxsplit=1)

            if len(parts) != 2:
                return send(
                    bot,
                    uid,
                    "نمونه:\n/remind 18:30 انجام تکالیف"
                )

            remind_time, reminder_text = parts

        return add_reminder(
            bot,
            uid,
            lang,
            remind_time,
            reminder_text
        )

    if cmd == "reminders":
        return show_reminders(bot, uid, lang)

    if cmd == "cancelreminder":
        return cancel_reminder(bot, uid, lang, rest)

    # IMAGE GENERATION
    if cmd in ("image", "draw"):
        if not rest:
            return send(bot, uid, "توضیح تصویر را بنویس.")

        if not state.reserve(uid, state.today()):
            return send(bot, uid, "سهمیه روزانه ۵۰ درخواست تمام شده است.")

        try:
            image_file = services.picture(rest)
            sent = bot.send_photo(
                uid,
                image_file,
                caption="تصویر ساخته شد."
            )
            track_sent(uid, sent)
        except Exception:
            LOG.exception("Image generation failed")
            send(bot, uid, "در تولید تصویر مشکلی پیش آمد.")

        return

    # MUSIC
    if cmd in ("music", "musicsearch"):
        if not rest:
            return send(bot, uid, "نام آهنگ یا خواننده را بنویس.")

        if not state.reserve(uid, state.today()):
            return send(bot, uid, "سهمیه روزانه ۵۰ درخواست تمام شده است.")

        try:
            result = services.song(rest)

            if not result:
                return send(bot, uid, "آهنگ مناسبی پیدا نشد.")

            title, artist, credit, audio_file = result

            sent = bot.send_audio(
                uid,
                audio_file,
                title=title,
                performer=artist,
                caption=credit or "موسیقی"
            )
            track_sent(uid, sent)

        except Exception:
            LOG.exception("Music search failed")
            send(bot, uid, "در دریافت موسیقی مشکلی پیش آمد.")

        return

    # WEB SEARCH / RESEARCH
    if cmd in ("web", "research"):
        if not rest:
            return send(bot, uid, "موضوع جست‌وجو را بنویس.")

        if not state.reserve(uid, state.today()):
            return send(bot, uid, "سهمیه روزانه ۵۰ درخواست تمام شده است.")

        try:
            answer = services.research(
                rest,
                lang,
                detailed=(cmd == "research"),
                note=note,
                history=session(uid)["history"]
            )

            return send(bot, uid, answer)

        except Exception:
            LOG.exception("Research failed")
            return send(bot, uid, "در جست‌وجوی اینترنتی مشکلی پیش آمد.")

    # MODE SELECTION
    selected_mode = None

    for key, values in MODES.items():
        if raw in values[:2]:
            selected_mode = key
            break

    if selected_mode:
        current = session(uid)
        current["mode"] = selected_mode
        current["history"] = []

        message = MODES[selected_mode][2 if lang == "fa" else 3]
        return send(bot, uid, message)

    # DAILY LIMIT
    if not state.reserve(uid, state.today()):
        return send(
            bot,
            uid,
            "سهمیه روزانه ۵۰ درخواست تمام شده است. بعد از نیمه‌شب تهران دوباره تلاش کن."
        )

    # AI CHAT
    try:
        current = session(uid)
        history = current["history"]
        mode = current["mode"]

        saved_name = state.user_name(uid)

        mode_instruction = MODES.get(
            mode,
            MODES["ai"]
        )[4]

        system = (
            f"You are DANABOT AI. Reply in {lang}. "
            "Be accurate, useful and concise. "
            "Never include URLs or source lists. "
            "Use saved information only when relevant. "
            + mode_instruction
            + "\nSaved user name: "
            + json.dumps(saved_name, ensure_ascii=False)
            + "\nSaved user information: "
            + json.dumps(note, ensure_ascii=False)
        )

        if asks_name(raw) and saved_name:
            answer = saved_name
        else:
            detected_name = extract_name(raw)

            if detected_name:
                state.set_user_name(uid, detected_name)

            answer = services.chat(
                system,
                [*history, services.user(raw)]
            )

        answer = remove_links(answer)

        if not answer:
            raise RuntimeError("مدل پاسخ خالی برگرداند.")

        history.extend([
            services.user(raw),
            {"role": "assistant", "content": answer}
        ])

        del history[:-8]

        return send(bot, uid, answer)

    except Exception:
        LOG.exception(
            "Text message processing failed for uid=%s",
            uid
        )

        return send(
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

    threading.Thread(
        target=personal_reminder_worker,
        args=(bot,),
        daemon=True
    ).start()

    print("DANABOT AI is running...")

    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )


if __name__ == "__main__":
    main()