import os, json, asyncio, random, threading, sqlite3, time, subprocess, re
from http.server import SimpleHTTPRequestHandler
from socketserver import TCPServer
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from telethon import TelegramClient
from telethon.sessions import StringSession, MemorySession
from telethon.crypto import AuthKey
from telethon.errors import SessionPasswordNeededError, UserAlreadyParticipantError
from telethon.tl.functions.phone import EditGroupCallParticipantRequest
from telethon.tl.functions.channels import GetFullChannelRequest, JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest, CheckChatInviteRequest, SendVoteRequest
from pytgcalls import PyTgCalls
from pytgcalls.types import MediaStream, GroupCallConfig

def run_dummy_server():
    port = int(os.environ.get("PORT", 10000))
    class DummyHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Trader Rabby Pro Live & Vote Bot Running!")
    try:
        with TCPServer(("0.0.0.0", port), DummyHandler) as httpd:
            httpd.serve_forever()
    except Exception:
        pass

threading.Thread(target=run_dummy_server, daemon=True).start()

BOT_TOKEN = os.environ.get("BOT_TOKEN", "8275479682:AAEHPZL4dnyq-SDTGFL-bbSVETIDRYUKjHc")
SUPER_ADMIN = int(os.environ.get("SUPER_ADMIN", 9103804285))

API_ID = 39646061
API_HASH = 'f5710177559d8d2fe3c8003dc2d63836'

USERS_FILE = "allowed_users.json"
os.makedirs("user_dbs", exist_ok=True)
os.makedirs("sessions", exist_ok=True)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")
telethon_loop = asyncio.new_event_loop()

def start_bg_loop(loop):
    asyncio.set_event_loop(loop)
    loop.run_forever()

threading.Thread(target=start_bg_loop, args=(telethon_loop,), daemon=True).start()

def run_async(coro):
    return asyncio.run_coroutine_threadsafe(coro, telethon_loop).result(timeout=600)

user_clients, user_state, user_calls, active_live_jobs = {}, {}, {}, {}

def get_allowed_users():
    users = {SUPER_ADMIN}
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r") as f:
                users.update(json.load(f))
        except Exception:
            pass
    return users

def save_allowed_users(users_set):
    with open(USERS_FILE, "w") as f:
        json.dump(list(users_set), f)

def get_user_db_path(uid):
    return os.path.join("user_dbs", f"backup_{uid}.json")

def load_user_db(uid):
    path = get_user_db_path(uid)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_user_db(uid, data):
    with open(get_user_db_path(uid), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def sqlite_to_string_session(db_path):
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cursor = conn.cursor()
        cursor.execute("SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1")
        row = cursor.fetchone()
        conn.close()
        if row and row[3]:
            mem = MemorySession()
            mem.set_dc(row[0], row[1], row[2])
            mem.auth_key = AuthKey(row[3])
            return StringSession.save(mem)
    except Exception:
        pass
    return None

async def load_sessions_for_user(uid):
    user_clients.setdefault(uid, {})
    saved_data = load_user_db(uid)
    for label, str_sess in list(saved_data.items()):
        if label in user_clients[uid]:
            try:
                if not user_clients[uid][label].is_connected():
                    await user_clients[uid][label].connect()
            except Exception:
                pass
            continue
        client = TelegramClient(StringSession(str_sess), API_ID, API_HASH, device_model="Samsung Galaxy S24", system_version="Android 14")
        try:
            await client.connect()
            if await client.is_user_authorized():
                user_clients[uid][label] = client
        except Exception:
            pass

async def join_and_get_entity(client, raw_link):
    if not client.is_connected():
        await client.connect()
    clean_link = raw_link.strip().split("?")[0].rstrip("/")
    if "+" in clean_link or "joinchat/" in clean_link:
        inv_hash = clean_link.split("+")[-1].split("joinchat/")[-1].strip("/")
        try:
            res = await client(ImportChatInviteRequest(inv_hash))
            if hasattr(res, "chats") and res.chats:
                return res.chats[0]
        except UserAlreadyParticipantError:
            pass
        except Exception:
            pass
        chk = await client(CheckChatInviteRequest(inv_hash))
        if hasattr(chk, "chat"):
            return chk.chat
        return await client.get_entity(clean_link)
    else:
        target = clean_link.replace("https://t.me/", "").replace("http://t.me", "").replace("@", "").strip("/")
        try:
            await client(JoinChannelRequest(target))
        except Exception:
            pass
        return await client.get_entity(target)

def ensure_silence_file():
    if not os.path.exists("silence.mp3"):
        subprocess.run(
            ["ffmpeg", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "5", "-q:a", "9", "-acodec", "libmp3lame", "-y", "silence.mp3"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

async def single_account_join(client, link, peer_id, c_obj):
    await join_and_get_entity(client, link)
    call_py = PyTgCalls(client)
    await call_py.start()
    await call_py.play(
        peer_id,
        MediaStream("silence.mp3", video_flags=MediaStream.Flags.IGNORE),
        config=GroupCallConfig(auto_start=False)
    )
    await call_py.mute_stream(peer_id)

    try:
        me = await client.get_me()
        await client(EditGroupCallParticipantRequest(call=c_obj, participant=me, muted=True))
    except Exception:
        pass
    return call_py

async def keep_alive_worker():
    while True:
        await asyncio.sleep(12)
        for uid, job in list(active_live_jobs.items()):
            if not job.get("active"):
                continue
            link = job["link"]
            peer_id = job["peer_id"]
            c_obj = job["c_obj"]
            selected = job["selected"]
            joined_labels = {item[2] for item in user_calls.get(uid, [])}
            for lbl, client in selected:
                if not job.get("active"):
                    break
                if lbl not in joined_labels:
                    try:
                        call_py = await single_account_join(client, link, peer_id, c_obj)
                        user_calls.setdefault(uid, []).append((client, c_obj, lbl, call_py, peer_id))
                        await asyncio.sleep(1.0)
                    except Exception:
                        pass

asyncio.run_coroutine_threadsafe(keep_alive_worker(), telethon_loop)

def send_auto_backup(uid, chat_id):
    path = get_user_db_path(uid)
    if os.path.exists(path) and user_clients.get(uid):
        with open(path, "rb") as f:
            bot.send_document(chat_id, f, caption=f"📦 আপনার ব্যাকআপ ফাইল ({len(user_clients[uid])} টি অ্যাকাউন্ট)")

class ColoredKeyboardButton(KeyboardButton):
    def __init__(self, text, style=None):
        super().__init__(text)
        self.style = style
    def to_dict(self):
        d = super().to_dict()
        if self.style:
            d['style'] = self.style
        return d

def color_btn(text, style_name):
    return ColoredKeyboardButton(text, style=style_name)

def colored_keyboard(uid):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(color_btn("➕ Add Account", "success"), color_btn("📋 My Accounts", "primary"))
    kb.row(color_btn("📥 Import Accounts", "primary"), color_btn("📤 Export Accounts", "primary"))
    kb.row(color_btn("🚀 Join Live Now", "danger"), color_btn("🗳️ Auto Vote", "primary"))
    kb.row(color_btn("✋ Hand Raise All", "success"), color_btn("🔴 Leave Live", "danger"))
    if uid == SUPER_ADMIN:
        kb.row(color_btn("👑 Add Client", "success"), color_btn("🚫 Remove Client", "danger"))
    return kb

def send_dashboard(chat_id, uid):
    if uid not in get_allowed_users():
        kb_deny = InlineKeyboardMarkup()
        kb_deny.row(InlineKeyboardButton("💬 Contact / Buy @TrderRabby", url="https://t.me"))
        return bot.send_message(
            chat_id,
            f"🔒 **TRADER RABBY — LICENSE REQUIRED**\n\n"
            f"🆔 **Your User ID:** `{uid}`\n"
            f"👤 **Admin Support:** @TrderRabby\n\n"
            f"👇 *অ্যাক্সেস নিতে নিচের বাটনে ক্লিক করে @TrderRabby-কে আপনার ID দিন:*",
            reply_markup=kb_deny
        )
    user_state.pop(uid, None)
    run_async(load_sessions_for_user(uid))
    c_cnt = len(user_clients.get(uid, {}))
    l_cnt = len(user_calls.get(uid, []))
    role_badge = "Super Admin" if uid == SUPER_ADMIN else "VIP Client"
    panel_text = (
        f"⚡ **TRADER RABBY — LIVE PRO**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 **User ID:** `{uid}`\n"
        f"🏅 **Account:** `{role_badge}`\n"
        f"🗂 **Saved Sessions:** `{c_cnt} টি`\n"
        f"📡 **Active in Live:** `{l_cnt} টি`\n"
        f"🟢 **Server Status:** `Online (24/7)`\n"
        f"💬 **Support / SMS:** @TrderRabby\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👇 *নিচের রঙিন বাটন থেকে অপশন সিলেক্ট করুন:*"
    )
    bot.send_message(chat_id, panel_text, reply_markup=colored_keyboard(uid))

@bot.message_handler(commands=['start'])
def start_handler(message):
    send_dashboard(message.chat.id, message.from_user.id)

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    if uid not in get_allowed_users():
        return bot.answer_callback_query(call.id, "⛔ অনুমতি নেই!", show_alert=True)
    data = call.data
    if data.startswith("rmuser_") and uid == SUPER_ADMIN:
        target_u = int(data.replace("rmuser_", ""))
        users = get_allowed_users()
        users.discard(target_u)
        save_allowed_users(users)
        bot.edit_message_text(f"✅ ইউজার `{target_u}`-এর অনুমতি বাতিল করা হয়েছে!", call.message.chat.id, call.message.message_id)
    elif data.startswith("del_"):
        lbl = data.replace("del_", "")
        my_acc = user_clients.get(uid, {})
        if lbl in my_acc:
            try: run_async(my_acc[lbl].disconnect())
            except Exception: pass
            del my_acc[lbl]
        saved = load_user_db(uid)
        if lbl in saved:
            del saved[lbl]
            save_user_db(uid, saved)
        bot.edit_message_text(f"✅ `{lbl}` ডিলিট হয়েছে। বর্তমান অ্যাকাউন্ট: *{len(my_acc)} টি*", call.message.chat.id, call.message.message_id)

@bot.message_handler(content_types=['document'])
def document_handler(message):
    uid = message.from_user.id
    if uid not in get_allowed_users(): return
    fname = message.document.file_name
    downloaded = bot.download_file(bot.get_file(message.document.file_id).file_path)
    if fname.endswith('.session'):
        tpath = os.path.join("sessions", f"{uid}_{fname}")
        with open(tpath, "wb") as f: f.write(downloaded)
        s_str = sqlite_to_string_session(tpath)
        if s_str:
            saved = load_user_db(uid)
            saved[fname.replace('.session', '')] = s_str
            save_user_db(uid, saved)
            run_async(load_sessions_for_user(uid))
            bot.reply_to(message, f"✅ `{fname}` যুক্ত হয়েছে! মোট: *{len(user_clients[uid])} টি*", reply_markup=colored_keyboard(uid))
            send_auto_backup(uid, message.chat.id)
        else:
            bot.reply_to(message, "⚠️ এই `.session` ফাইলটি অকেজো!")
    elif fname.endswith('.json'):
        try:
            imp = json.loads(downloaded.decode('utf-8'))
            saved = load_user_db(uid)
            saved.update(imp)
            save_user_db(uid, saved)
            run_async(load_sessions_for_user(uid))
            bot.reply_to(message, f"🎉 *রিস্টোর সম্পন্ন!* মোট সচল অ্যাকাউন্ট: *{len(user_clients[uid])} টি*", reply_markup=colored_keyboard(uid))
        except Exception as e:
            bot.reply_to(message, f"❌ ব্যাকআপ এরর: {e}")

@bot.message_handler(func=lambda m: True)
def text_handler(message):
    uid = message.from_user.id
    if uid not in get_allowed_users(): return
    txt = message.text.strip()
    if txt.startswith('/'): return

    if txt == "➕ Add Account":
        user_state[uid] = {'step': 'waiting_phone'}
        return bot.reply_to(message, "📱 দেশের কোডসহ ফোন নম্বর দিন (যেমন: `+8801712345678`):")
    elif txt == "📥 Import Accounts":
        user_state[uid] = {'step': 'waiting_session_file'}
        return bot.reply_to(message, "📂 আপনার ফোনে থাকা `.session` ফাইল অথবা ব্যাকআপ `.json` ফাইলটি সরাসরি এখানে পাঠিয়ে দিন:")
    elif txt == "📤 Export Accounts":
        run_async(load_sessions_for_user(uid))
        if user_clients.get(uid): send_auto_backup(uid, message.chat.id)
        else: bot.reply_to(message, "❌ ব্যাকআপ করার মতো কোনো অ্যাকাউন্ট নেই!")
        return
    elif txt == "📋 My Accounts":
        run_async(load_sessions_for_user(uid))
        my_acc = user_clients.get(uid, {})
        if not my_acc: return bot.reply_to(message, "❌ কোনো অ্যাকাউন্ট সেভ নেই!")
        kb = InlineKeyboardMarkup()
        for i, lbl in enumerate(list(my_acc.keys())[:25], 1):
            kb.row(InlineKeyboardButton(f"🗑 {i}. {lbl} (ডিলিট)", callback_data=f"del_{lbl}"))
        return bot.reply_to(message, f"📋 *আপনার মোট অ্যাকাউন্ট: {len(my_acc)} টি*", reply_markup=kb)
    elif txt == "🚀 Join Live Now":
        run_async(load_sessions_for_user(uid))
        if not user_clients.get(uid): return bot.reply_to(message, "❌ আগে অ্যাকাউন্ট যোগ করুন!")
        user_state[uid] = {'step': 'waiting_group_link'}
        return bot.reply_to(message, "🔗 যে গ্রুপে লাইভ চলছে তার পাবলিক বা প্রাইভেট লিংক দিন:")
    elif txt == "🗳️ Auto Vote":
        run_async(load_sessions_for_user(uid))
        if not user_clients.get(uid): return bot.reply_to(message, "❌ আগে অ্যাকাউন্ট যোগ করুন!")
        user_state[uid] = {'step': 'waiting_poll_link'}
        return bot.reply_to(message, "🗳️ যে পোল (Poll)-এ ভোট দেবেন তার পোস্ট লিংকটি দিন:")
    elif txt == "✋ Hand Raise All":
        calls = user_calls.get(uid, [])
        if not calls: return bot.reply_to(message, "❌ কেউ লাইভে জয়েন নেই!")
        async def do_raise():
            raised = 0
            for item in calls:
                client, c_obj = item[0], item[1]
                try:
                    if not client.is_connected(): await client.connect()
                    me = await client.get_me()
                    await client(EditGroupCallParticipantRequest(call=c_obj, participant=me, raise_hand=True))
                    raised += 1
                    await asyncio.sleep(0.4)
                except Exception: pass
            return raised
        return bot.reply_to(message, f"✋ *{run_async(do_raise())} টি আইডি* দিয়ে হাত তোলা হয়েছে!")
    elif txt == "🔴 Leave Live":
        if uid in active_live_jobs:
            active_live_jobs[uid]["active"] = False
        calls = user_calls.get(uid, [])
        if not calls: return bot.reply_to(message, "❌ কেউ লাইভে নেই!")
        async def do_leave():
            left = 0
            for item in calls:
                call_py, chat_id = item[3], item[4]
                try:
                    await call_py.leave_call(chat_id)
                    left += 1
                    await asyncio.sleep(0.3)
                except Exception: pass
            user_calls[uid] = []
            return left
        return bot.reply_to(message, f"🚪 *{run_async(do_leave())} টি অ্যাকাউন্ট* লাইভ থেকে বের হয়েছে।")
    elif txt == "👑 Add Client" and uid == SUPER_ADMIN:
        user_state[uid] = {'step': 'waiting_new_user_id'}
        return bot.reply_to(message, "👤 যাকে বট চালাতে দেবেন তার সংখ্যার **Telegram User ID** লিখে পাঠান:")
    elif txt == "🚫 Remove Client" and uid == SUPER_ADMIN:
        users = [u for u in get_allowed_users() if u != SUPER_ADMIN]
        if not users: return bot.reply_to(message, "❌ অন্য কোনো ইউজার যোগ করা নেই!")
        kb = InlineKeyboardMarkup()
        for u in users:
            kb.row(InlineKeyboardButton(f"🗑 বাদ দিন: {u}", callback_data=f"rmuser_{u}"))
        return bot.reply_to(message, "📋 অনুমোদিত ইউজার লিস্ট:", reply_markup=kb)

    state = user_state.get(uid)
    if not state: return
    step = state.get('step')

    if step == 'waiting_new_user_id' and uid == SUPER_ADMIN:
        if txt.isdigit():
            new_u = int(txt)
            users = get_allowed_users()
            users.add(new_u)
            save_allowed_users(users)
            user_state.pop(uid, None)
            bot.reply_to(message, f"✅ ইউজার `{new_u}`-কে বট চালানোর অনুমতি দেওয়া হয়েছে!")
        else:
            bot.reply_to(message, "⚠️ শুধু সংখ্যার User ID দিন:")
    elif step == 'waiting_phone':
        phone = txt.replace(" ", "")
        async def send_otp():
            tc = TelegramClient(StringSession(), API_ID, API_HASH, device_model="Samsung Galaxy S24", system_version="Android 14")
            await tc.connect()
            sent = await tc.send_code_request(phone)
            return tc, sent.phone_code_hash
        try:
            tc, phash = run_async(send_otp())
            user_state[uid] = {'step': 'waiting_otp', 'phone': phone, 'hash': phash, 'temp_client': tc}
            bot.reply_to(message, f"📩 `{phone}` নম্বরে কোড পাঠানো হয়েছে, কোডটি লিখুন:")
        except Exception as e:
            user_state.pop(uid, None)
            bot.reply_to(message, f"❌ কোড পাঠাতে সমস্যা: `{e}`")
    elif step == 'waiting_otp':
        code, tc, phone = txt.replace(" ", ""), state['temp_client'], state['phone']
        async def verify_otp():
            await tc.sign_in(phone=phone, code=code, phone_code_hash=state['hash'])
            s = tc.session.save()
            await tc.disconnect()
            return s
        try:
            s_str = run_async(verify_otp())
            saved = load_user_db(uid)
            saved[phone.replace('+', '')] = s_str
            save_user_db(uid, saved)
            user_state.pop(uid, None)
            run_async(load_sessions_for_user(uid))
            bot.reply_to(message, f"✅ `{phone}` সেভ হয়েছে! মোট: *{len(user_clients[uid])} টি*")
            send_auto_backup(uid, message.chat.id)
        except SessionPasswordNeededError:
            state['step'] = 'waiting_2fa'
            bot.reply_to(message, "🔐 ২-স্টেপ পাসওয়ার্ডটি লিখুন:")
        except Exception as e:
            bot.reply_to(message, f"⚠️ ভুল কোড: `{e}`")
    elif step == 'waiting_2fa':
        tc, phone = state['temp_client'], state['phone']
        async def verify_2fa():
            await tc.sign_in(password=txt)
            s = tc.session.save()
            await tc.disconnect()
            return s
        try:
            s_str = run_async(verify_2fa())
            saved = load_user_db(uid)
            saved[phone.replace('+', '')] = s_str
            save_user_db(uid, saved)
            user_state.pop(uid, None)
            run_async(load_sessions_for_user(uid))
            bot.reply_to(message, f"✅ `{phone}` সেভ হয়েছে! মোট: *{len(user_clients[uid])} টি*")
            send_auto_backup(uid, message.chat.id)
        except Exception as e:
            bot.reply_to(message, f"❌ ভুল পাসওয়ার্ড: `{e}`")
    elif step == 'waiting_poll_link':
        user_state[uid] = {'step': 'waiting_poll_option', 'poll_link': txt}
        bot.reply_to(message, "🔢 কত নম্বর অপশনে ভোট দেবেন লিখুন (যেমন: `1` বা `2`):")
    elif step == 'waiting_poll_option':
        if txt.isdigit() and int(txt) >= 1:
            user_state[uid]['opt_idx'] = int(txt) - 1
            user_state[uid]['step'] = 'waiting_poll_count'
            bot.reply_to(message, f"👥 কয়টি আইডি দিয়ে ভোট দেবেন সংখ্যা লিখুন (আপনার আছে `{len(user_clients.get(uid, {}))}` টি):")
        else:
            bot.reply_to(message, "⚠️ সঠিক অপশন নম্বর দিন (যেমন: `1` বা `2`):")
    elif step == 'waiting_poll_count':
        if txt.isdigit():
            cnt, plink, opt_idx = int(txt), state['poll_link'], state['opt_idx']
            user_state.pop(uid, None)
            wait_msg = bot.reply_to(message, f"⏳ *{cnt} টি অ্যাকাউন্ট* দিয়ে পোল ভোট দেওয়া হচ্ছে...")
            async def cast_votes():
                m = re.search(r"t\.me/(?:c/(\d+)|([^/]+))/(\d+)", plink)
                if not m: return -1, "ভুল পোস্ট লিংক"
                chat_ref = int(f"-100{m.group(1)}") if m.group(1) else m.group(2)
                msg_id = int(m.group(3))
                selected = list(user_clients.get(uid, {}).items())[:cnt]
                voted, last_e = 0, ""
                for lbl, client in selected:
                    try:
                        if not client.is_connected(): await client.connect()
                        try: await client(JoinChannelRequest(chat_ref))
                        except Exception: pass
                        peer = await client.get_entity(chat_ref)
                        msg_obj = await client.get_messages(peer, ids=msg_id)
                        if not msg_obj or not getattr(msg_obj, 'poll', None):
                            return -1, "এই মেসেজে কোনো পোল (Poll) নেই"
                        answers = msg_obj.poll.poll.answers
                        if opt_idx >= len(answers):
                            return -1, f"এই পোলে মাত্র {len(answers)} টি অপশন আছে"
                        await client(SendVoteRequest(peer=peer, msg_id=msg_id, options=[answers[opt_idx].option]))
                        voted += 1
                        await asyncio.sleep(random.uniform(0.5, 1.1))
                    except Exception as e:
                        last_e = str(e)
                return voted, last_e
            v_cnt, v_err = run_async(cast_votes())
            if v_cnt == -1: bot.edit_message_text(f"❌ এরর: `{v_err}`", wait_msg.chat.id, wait_msg.message_id)
            elif v_cnt == 0: bot.edit_message_text(f"⚠️ ভোট দেওয়া যায়নি! কারণ: `{v_err}`", wait_msg.chat.id, wait_msg.message_id)
            else: bot.edit_message_text(f"✅ *অটো ভোট সম্পন্ন!*\n🗳️ সফলভাবে ভোট পড়েছে: *{v_cnt} টি*", wait_msg.chat.id, wait_msg.message_id)
        else:
            bot.reply_to(message, "⚠️ শুধু সংখ্যা লিখুন:")
    elif step == 'waiting_group_link':
        user_state[uid] = {'step': 'waiting_custom_count', 'link': txt}
        bot.reply_to(message, f"👥 কয়টি আইডি জয়েন করবে সংখ্যা লিখুন (আপনার আছে `{len(user_clients.get(uid, {}))}` টি):")
    elif step == 'waiting_custom_count':
        if txt.isdigit():
            cnt, link = int(txt), state['link']
            user_state.pop(uid, None)
            wait_msg = bot.reply_to(message, f"⏳ *{cnt} টি অ্যাকাউন্ট* নিয়ে লাইভে স্থায়ীভাবে জয়েন হচ্ছে...")
            async def join_calls():
                ensure_silence_file()
                selected = list(user_clients.get(uid, {}).items())[:cnt]
                user_calls[uid] = []
                if not selected:
                    return 0, "কোনো অ্যাকাউন্ট নেই"
                first_client = selected[0][1]
                try:
                    entity = await join_and_get_entity(first_client, link)
                    full = await first_client(GetFullChannelRequest(channel=entity))
                    c_obj = full.full_chat.call
                    if not c_obj:
                        return -1, "লাইভ চালু নেই"
                    peer_id = int(f"-100{entity.id}") if not str(entity.id).startswith("-100") else int(entity.id)
                except Exception as e:
                    return 0, str(e)

                active_live_jobs[uid] = {
                    "active": True,
                    "link": link,
                    "peer_id": peer_id,
                    "c_obj": c_obj,
                    "selected": selected
                }

                success = 0
                last_err = ""
                for lbl, client in selected:
                    try:
                        call_py = await single_account_join(client, link, peer_id, c_obj)
                        user_calls[uid].append((client, c_obj, lbl, call_py, peer_id))
                        success += 1
                        await asyncio.sleep(0.8)
                    except Exception as e:
                        last_err = str(e)
                return success, last_err

            res, err_msg = run_async(join_calls())
            if res == -1: bot.edit_message_text("❌ এই গ্রুপে কোনো লাইভ বা ভয়েস চ্যাট চালু নেই!", wait_msg.chat.id, wait_msg.message_id)
            elif res == 0: bot.edit_message_text(f"⚠️ একটি আইডিও ঢুকতে পারেনি!\nকারণ: `{err_msg}`", wait_msg.chat.id, wait_msg.message_id)
            else: bot.edit_message_text(f"✅ *স্থায়ীভাবে লাইভে জয়েন সম্পন্ন!*\n🔊 লাইভে আছে: *{res} টি অ্যাকাউন্ট*\n🛡️ *Auto-Keep-Alive চালু হয়েছে*", wait_msg.chat.id, wait_msg.message_id)

print("🚀 Trader Rabby Colored UI & Vote Bot চালু হচ্ছে...")
run_async(load_sessions_for_user(SUPER_ADMIN))
while True:
    try:
        bot.remove_webhook()
        bot.infinity_polling(skip_pending=True, timeout=60, long_polling_timeout=60)
    except Exception as e:
        print(f"Polling retry: {e}")
        time.sleep(5)
