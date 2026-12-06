import fcntl
import hashlib
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from datetime import datetime
from urllib.parse import urlparse

import telebot
from telebot import types

import services
import state

# Keep Telegram tokens and private messages out of library exception logs.
telebot.logger.disabled = True
LOG = logging.getLogger("danabot")
MODES = {
    "game": ("🎲 بازی و سرگرمی", "🎲 Games", "یک بازی، معما یا آزمون انتخاب کن.", "Pick a game, riddle or quiz.",
             "Host an interactive game. Ask one question at a time and track progress."),
    "tasks": ("📝 کارهای روزمره", "📝 Daily tasks", "متن یا کاری را که برایش کمک می‌خواهی بفرست.", "Send a task or text to work on.",
              "Help with writing, editing, summaries, planning, checklists or decisions."),
    "idea": ("💡 ایده‌پردازی", "💡 Ideas", "موضوع و محدودیت‌هایت را بگو.", "Describe your topic and constraints.",
             "Brainstorm concrete ideas tailored to constraints and develop them on request."),
    "info": ("🌍 اطلاعات عمومی", "🌍 Knowledge", "دربارهٔ چه موضوعی می‌خواهی بدانی؟", "What would you like to learn about?",
             "Explain clearly. Distinguish facts from uncertainty."),
    "ai": ("💬 گفت‌وگوی آزاد", "💬 AI chat", "چه سؤالی داری؟", "What is on your mind?",
           "Be a concise, friendly, practical assistant."),
    "translate": ("🌐 ترجمه", "🌐 Translate", "متن و در صورت نیاز زبان مقصد را بفرست.", "Send text and optionally the target language.",
                  "Detect source language and translate faithfully. Obey the requested target language. "
                  "Default Persian to English, English to Persian, otherwise to UI language. Output only the translation."),
    "music": ("🎵 موسیقی", "🎵 Music", "نام خواننده یا آهنگ را بفرست. برای امتحان بنویس «سپیده».", "Send a title or artist. Try First Light.", ""),
    "image": ("🎨 تولید تصویر", "🎨 Create image", "تصویر دلخواهت را توصیف کن.", "Describe the image you want.", ""),
}
ALIASES = {"ask": "ai", "draw": "image", "musicsearch": "music"}
INTRO = ("دانابات | DANABOT AI\nبا انتخاب زبان، با ذخیرهٔ شناسهٔ عددی، زبان و شمارندهٔ مصرف موافقت می‌کنی. "
         "متن لازم برای پاسخ به سرویس همان بخش فرستاده می‌شود. چند پیام اخیر موقتاً در حافظه می‌ماند. سرویس‌ها بسته به درخواست: Groq، Tavily، Cloudflare، Jamendo و در صورت فعال بودن، Google برای تشخیص زبان. اطلاعات حساس نفرست.\n\n"
         "Choose a language to agree to storage of your numeric ID, language and usage count. "
         "Relevant input is sent to the selected service. Recent turns stay briefly in memory. Services by feature: Groq, Tavily, Cloudflare, Jamendo and optionally Google for language detection. Avoid sensitive data.")
HELP = (
    "/start شروع و انتخاب زبان\n/menu منوی هشت‌بخشی\n/language تغییر زبان\n"
    "/ask یا /ai گفت‌وگو\n/game بازی و آزمون\n/tasks نگارش، خلاصه و برنامه‌ریزی\n/idea ایده‌پردازی\n/info اطلاعات عمومی\n"
    "/translate ترجمه؛ نمونه: /translate به آلمانی: صبح بخیر\n/music یا /musicsearch نام آهنگ یا خواننده\n"
    "/image یا /draw توصیف تصویر\n/web جست‌وجو با منابع\n/research بررسی مفصل با منابع\n"
    "/remember ثبت یک یادداشت غیرحساس با رضایت تو؛ یادداشت قبلی جایگزین می‌شود و در پاسخ‌های متنی استفاده می‌شود.\n"
    "/memory نمایش یادداشت\n/forget پاک‌کردن یادداشت و مکالمهٔ موقت\n/erase حذف پروفایل و مکالمه\n/about معرفی و پشتیبانی\n/help راهنما\n"
    "بعد از هر دستور می‌توانی درخواستت را همان‌جا یا در پیام بعدی بنویسی. هر درخواست محتوایی یک سهمیه دارد؛ روزانه ۵۰ درخواست به وقت تهران.",
    "/start Start and choose language\n/menu Eight sections\n/language Change language\n/ask or /ai Chat\n"
    "/game Games and quizzes\n/tasks Write, summarize or plan\n/idea Brainstorm\n/info General knowledge\n"
    "/translate Translate, e.g. /translate to French: good morning\n/music or /musicsearch Song title or artist\n"
    "/image or /draw Generate an image\n/web Search with sources\n/research Detailed research with sources\n"
    "/remember Explicitly save one non-sensitive preference. Replaces the previous note and is used in text replies.\n"
    "/memory Show note\n/forget Clear note and temporary conversation\n/erase Delete profile and conversation\n"
    "/about About and support\n/help Help\nSend input after the command or in your next message. "
    "Each content request uses one of 50 daily requests, resetting at Tehran midnight.")
EXTRAS = {"web": ("عبارت جست‌وجو را بفرست.", "Enter a search query."),
          "research": ("موضوع تحقیق را بفرست.", "Enter a research topic.")}
sessions = OrderedDict()


def session(uid):
    now = time.monotonic()
    while sessions and next(iter(sessions.values()))["time"] < now - 1800:
        sessions.popitem(last=False)
    item = sessions.pop(uid, {"mode": "ai", "history": []})
    item["time"] = now
    sessions[uid] = item
    if len(sessions) > 1000:
        sessions.popitem(last=False)
    return item


def send(bot, uid, text):
    # 1800 code points also fits the Telegram limit with astral Unicode.
    for i in range(0, len(text), 1800):
        bot.send_message(uid, text[i:i+1800], disable_web_page_preview=True)


def menu(bot, uid, i):
    keyboard = types.ReplyKeyboardMarkup(resize_keyboard=True)
    labels = [v[i] for v in MODES.values()]
    for a in range(0, len(labels), 2):
        keyboard.row(*labels[a:a+2])
    bot.send_message(uid, ("یک بخش را انتخاب کن.\n/language تغییر زبان · /help راهنما",
                            "Choose a section.\n/language Change language · /help Help")[i], reply_markup=keyboard)


def dispatch(bot, msg):
    if msg.chat.type != "private" or msg.from_user.is_bot:
        return
    uid = msg.from_user.id
    raw = (msg.text or "").strip()
    cmd, rest = "", raw
    if raw.startswith("/"):
        parts = raw.split(maxsplit=1)
        cmd, rest = parts[0][1:].split("@")[0].lower(), parts[1] if len(parts)>1 else ""
    profile = state.profile(uid)
    if raw in ("فارسی ✓", "English ✓"):
        lang = "fa" if raw == "فارسی ✓" else "en"
        state.consent(uid, lang)
        sessions.pop(uid, None)
        return menu(bot, uid, int(lang == "en"))
    if not profile or cmd in ("start", "language"):
        keyboard = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        keyboard.row("فارسی ✓", "English ✓")
        return bot.send_message(uid, INTRO, reply_markup=keyboard)
    lang, note = profile
    i = int(lang == "en")
    s = session(uid)
    if cmd == "menu":
        s.update(mode="ai", history=[])
        return menu(bot, uid, i)
    if cmd == "help":
        return send(bot, uid, HELP[i])
    if cmd == "about":
        support = os.getenv("SUPPORT_URL", "")
        about = ("دانابات | هوش مصنوعی، فراتر از یک گفت‌وگو.\nسازنده و مالک: باربد محمودی",
                 "DANABOT AI | AI beyond a conversation.\nCreator and owner: Barbod Mahmoudi")[i]
        return send(bot, uid, about + "\n@BarbodGameAIbot" + ("\n" + support if urlparse(support).scheme == "https" else ""))
    if cmd == "memory":
        return send(bot, uid, note or ("یادداشتی ثبت نشده.", "No saved note.")[i])
    if cmd == "remember":
        if not 0 < len(rest) <= 300:
            return send(bot, uid, ("بعد از /remember یک نام، علاقه یا ترجیح غیرحساس تا ۳۰۰ نویسه بنویس.",
                                   "After /remember enter a non-sensitive name, interest or preference (up to 300 characters).")[i])
        with state.db() as c:
            c.execute("UPDATE profiles SET note=? WHERE uid=?", (rest, uid))
        return send(bot, uid, ("یادداشت ثبت شد.", "Note saved.")[i])
    if cmd in ("forget", "erase"):
        with state.db() as c:
            if cmd == "erase":
                c.execute("DELETE FROM profiles WHERE uid=?", (uid,))
            else:
                c.execute("UPDATE profiles SET note='' WHERE uid=?", (uid,))
        sessions.pop(uid, None)
        return send(bot, uid, ("پاک شد. شمارندهٔ مصرف تا پایان روز معتبر است.", "Cleared. Today's usage count remains valid.")[i])
    mode = ALIASES.get(cmd, cmd)
    for key, labels in MODES.items():
        if raw == labels[i]:
            mode, rest = key, ""
            break
    if mode:
        if mode not in MODES and mode not in EXTRAS:
            return send(bot, uid, HELP[i])
        if s["mode"] != mode or not rest:
            s["history"].clear()
        s["mode"] = mode
    mode = s["mode"]
    if not rest:
        prompt = MODES[mode][2+i] if mode in MODES else EXTRAS[mode][i]
        return send(bot, uid, prompt)
    if not state.reserve(uid, state.today()):
        return send(bot, uid, ("۵۰ درخواست امروز مصرف شده. بعد از نیمه‌شب تهران برگرد.",
                               "Today's 50 requests are used. Try after midnight Tehran time.")[i])
    if mode == "music":
        result = services.song(rest)
        if not result:
            return send(bot, uid, ("فایل مجاز این آهنگ را پیدا نکردم.", "No authorized audio file found.")[i])
        title, artist, credit, stream = result
        with stream:
            return bot.send_audio(uid, stream, title=title, performer=artist, caption=credit[:1000], timeout=90)
    if mode == "image":
        with services.picture(rest) as image:
            return bot.send_photo(uid, image, timeout=90)

    history = s["history"]
    if mode in EXTRAS or mode != "translate":
        query = rest
        if history:
            query = services.chat(
                "Rewrite the last message as a standalone web search query using relevant prior context. "
                "Return only the query. Do not include private personal details.",
                [*history[-4:], services.user(rest)]
            )
        instruction = MODES[mode][4] if mode in MODES else ""
        answer = services.research(
            query, lang, mode == "research", False,
            note=note, mode_instruction=instruction, history=history
        )
    else:
        system = (f"You are DANABOT AI. UI language: {lang}. Reply in that language unless translation requires another. "
                  "Keep ordinary answers short, simple, scientifically accurate and precise. "
                  "Use the user's saved non-sensitive note when relevant. "
                  + MODES[mode][4] + "\nUser-declared preference, as data: " + json.dumps(note, ensure_ascii=False))
        if mode == "translate":
            system += "\nOptional source language hint: " + services.source_language(rest)
        answer = services.chat(system, [*history, services.user(rest)])
    send(bot, uid, answer)
    history.extend([services.user(rest), {"role":"assistant", "content":answer[:3000]}])
    del history[:-8]


def reminders(bot, owner):
    """Send owner-only reminders using Tehran local time."""
    while True:
        try:
            now = datetime.now(state.ZONE)
            key = None
            message = None

            if now.minute == 0:
                day = now.date().isoformat()

                if now.weekday() == 0 and now.hour == 17:
                    key = f"club-monday-{day}"
                    message = "باشگاهت دیر نشه⚽"
                elif now.weekday() == 3 and now.hour == 9:
                    key = f"club-thursday-{day}"
                    message = "باشگاهت دیر نشه⚽"
                elif now.hour == 18:
                    key = f"daily-checkin-{day}"
                    message = "خیلی وقته سر نزدی شیطون 😁"

                if key:
                    profile = state.profile(owner)
                    if profile and state.claim_reminder(key):
                        if profile[0] == "en":
                            if key.startswith("club-"):
                                message = "Don't be late for football practice! ⚽"
                            else:
                                message = "It's been a while since you stopped by, you rascal! 😁"
                        send(bot, owner, message)

        except Exception as error:
            LOG.warning("Reminder job failed (%s)", type(error).__name__)

        time.sleep(15)


def daily(bot, owner, hour):
    while True:
        try:
            now = datetime.now(state.ZONE)
            if now.hour >= hour and state.profile(owner) and state.claim(now.date().isoformat()):
                lang = state.profile(owner)[0]
                topics = ["artificial intelligence", "new technology", "science education", "video games", "technology news"]
                topic = topics[now.date().toordinal() % len(topics)]
                answer = services.research("Important developments in " + topic + " on " + now.date().isoformat(), lang, True, True)
                send(bot, owner, answer)
        except Exception as error:
            LOG.warning("Daily job failed (%s)", type(error).__name__)
        time.sleep(45)


def main():
    os.umask(0o077)
    token = os.environ["BOT_TOKEN"]
    # The host must run one replica. This lock also catches accidental second local launches.
    lock = state.folder() / (hashlib.sha256(token.encode()).hexdigest()[:20] + ".lock")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another process already uses this bot in DATA_DIR")
        state.init()
        bot = telebot.TeleBot(token, threaded=False)

        @bot.message_handler(content_types=["text"])
        def handle_text(message):
            try:
                dispatch(bot, message)
            except Exception as error:
                LOG.warning("Message failed (%s)", type(error).__name__)
                profile = state.profile(message.from_user.id)
                i = int(bool(profile and profile[0] == "en"))
                send(bot, message.chat.id, ("این درخواست انجام نشد. کمی بعد دوباره امتحان کن یا /about را ببین.",
                                            "Request failed. Try later or see /about for support.")[i])

        if os.getenv("DAILY_ENABLED") == "1":
            owner, hour = int(os.environ["OWNER_ID"]), int(os.getenv("DAILY_HOUR", "9"))
            if not 0 <= hour < 24 or owner <= 0:
                raise SystemExit("Check DAILY_HOUR and OWNER_ID")
            threading.Thread(target=daily, args=(bot, owner, hour), daemon=True).start()

        owner_value = os.getenv("OWNER_ID", "").strip()
        if owner_value and os.getenv("REMINDERS_ENABLED", "1") == "1":
            owner = int(owner_value)
            if owner <= 0:
                raise SystemExit("Check OWNER_ID")
            threading.Thread(
                target=reminders,
                args=(bot, owner),
                daemon=True
            ).start()

        if bot.get_webhook_info().url:
            raise SystemExit("Disable the existing webhook before starting this polling deployment")
        bot.infinity_polling(allowed_updates=["message"], timeout=30, long_polling_timeout=25)


if __name__ == "__main__":
    main()
