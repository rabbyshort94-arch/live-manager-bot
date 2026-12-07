
import os, json, asyncio, random, threading, sqlite3
from http.server import SimpleHTTPRequestHandler
from socketserver import TCPServer
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from telethon import TelegramClient
from telethon.sessions import StringSession, MemorySession
from telethon.crypto import AuthKey
from telethon.errors import SessionPasswordNeededError
from telethon.tl.functions.phone import JoinGroupCallRequest, LeaveGroupCallRequest, EditGroupCallParticipantRequest
from telethon.tl.functions.channels import GetFullChannelRequest, JoinChannelRequest
from telethon.tl.types import DataJSON

def run_dummy_server():
    port = int(os.environ.get("PORT", 10000))
    class DummyHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Live Controller Bot is Running!")
    try:
        with TCPServer(("0.0.0.0", port), DummyHandler) as httpd:
            httpd.serve_forever()
    except Exception:
        pass

threading.Thread(target=run_dummy_server, daemon=True).start()

BOT_TOKEN = "9275479682:AAEHPZE4jnyq-5DTGFE-bbSVET1DRY0KjHc"
ADMIN_ID = 9103804285
API_ID = 39646061
API_HASH = 'f5710177559d8d2fe3c8003dc2d63836'
DB_FILE = "master_sessions.json"
os.makedirs("sessions", exist_ok=True)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")
telethon_loop = asyncio.new_event_loop()

def start_bg_loop(loop):
    asyncio.set_event_loop(loop)
    loop.run_forever()

threading.Thread(target=start_bg_loop, args=(telethon_loop,), daemon=True).start()

def run_async(coro):
    return asyncio.run_coroutine_threadsafe(coro, telethon_loop).result(timeout=60)

active_clients, user_state, joined_calls = {}, {}, []

def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_db(data):
    with open(DB_FILE, "w", encoding="utf-8") as f:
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

async def load_all_sessions_async():
    saved_data = load_db()
    updated = False
    for root, dirs, files in os.walk('.'):
        for file in sorted(files):
            if file.endswith('.session'):
                path = os.path.join(root, file)
                label = file.replace('.session', '')
                if label not in saved_data:
                    str_sess = sqlite_to_string_session(path)
                    if str_sess:
                        saved_data[label] = str_sess
                        updated = True
    if updated:
        save_db(saved_data)
    for label, str_sess in list(saved_data.items()):
        if label in active_clients:
            continue
        client = TelegramClient(StringSession(str_sess), API_ID, API_HASH, device_model="Samsung Galaxy S24", system_version="Android 14")
        try:
            await client.connect()
            if await client.is_user_authorized():
                active_clients[label] = client
        except Exception:
            pass

def send_auto_backup(chat_id):
    if os.path.exists(DB_FILE) and active_clients:
        with open(DB_FILE, "rb") as f:
            bot.send_document(chat_id, f, caption=f"📦 Auto Master Backup ({len(active_clients)} টি অ্যাকাউন্ট)")

def main_menu():
    kb = InlineKeyboardMarkup()
    kb.row(InlineKeyboardButton("🔴 Join Live Stream (লাইভে জয়েন)", callback_data="join_live"))
    kb.row(InlineKeyboardButton("✋ Raise Hand (হাত তুলুন)", callback_data="raise_hand"), InlineKeyboardButton("🚪 Leave Live (বের হন)", callback_data="leave_live"))
    kb.row(InlineKeyboardButton("📂 Add Session / Backup", callback_data="add_file"), InlineKeyboardButton("📱 Add Phone (নম্বর দিন)", callback_data="add_phone"))
    kb.row(InlineKeyboardButton("📋 Saved Accounts (লিস্ট)", callback_data="list_acc"), InlineKeyboardButton("💾 Get Master File", callback_data="backup_all"))
    kb.row(InlineKeyboardButton("❌ Cancel / Reset", callback_data="cancel_action"))
    return kb

@bot.message_handler(commands=['start'])
def start_handler(message):
    if message.from_user.id != ADMIN_ID:
        return bot.reply_to(message, f"⛔ আপনি এডমিন নন! ID: `{message.from_user.id}`")
    user_state.pop(message.from_user.id, None)
    run_async(load_all_sessions_async())
    bot.reply_to(message, f"🎛 *Rabby Live Controller Panel*\n\n✅ মোট অ্যাকাউন্ট: *{len(active_clients)} টি*\n🔊 লাইভে আছে: *{len(joined_calls)} টি*", reply_markup=main_menu())

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    if call.from_user.id != ADMIN_ID:
        return bot.answer_callback_query(call.id, "⛔ অনুমতি নেই!", show_alert=True)
    data, uid = call.data, call.from_user.id
    if data == "cancel_action":
        state = user_state.pop(uid, None)
        if state and 'temp_client' in state:
            try: run_async(state['temp_client'].disconnect())
            except Exception: pass
        bot.edit_message_text("✅ মূল মেনু:", call.message.chat.id, call.message.message_id, reply_markup=main_menu())
    elif data == "add_file":
        user_state[uid] = {'step': 'waiting_session_file'}
        kb = InlineKeyboardMarkup()
        kb.row(InlineKeyboardButton("✅ Done / মূল মেনু", callback_data="cancel_action"))
        bot.edit_message_text("📂 আপনার ফোনে থাকা `.session` ফাইল অথবা `master_sessions.json` ফাইলটি এখানে পাঠিয়ে দিন:", call.message.chat.id, call.message.message_id, reply_markup=kb)
    elif data == "add_phone":
        user_state[uid] = {'step': 'waiting_phone'}
        kb = InlineKeyboardMarkup()
        kb.row(InlineKeyboardButton("❌ Cancel", callback_data="cancel_action"))
        bot.edit_message_text("📱 দেশের কোডসহ ফোন নম্বর দিন (যেমন: `+8801712345678`):", call.message.chat.id, call.message.message_id, reply_markup=kb)
    elif data == "backup_all":
        run_async(load_all_sessions_async())
        if os.path.exists(DB_FILE) and active_clients: send_auto_backup(call.message.chat.id)
        else: bot.answer_callback_query(call.id, "❌ ব্যাকআপ করার মতো অ্যাকাউন্ট নেই!", show_alert=True)
    elif data == "list_acc":
        run_async(load_all_sessions_async())
        if not active_clients:
            return bot.edit_message_text("❌ কোনো অ্যাকাউন্ট সেভ নেই!", call.message.chat.id, call.message.message_id, reply_markup=main_menu())
        kb = InlineKeyboardMarkup()
        for i, lbl in enumerate(list(active_clients.keys())[:25], 1):
            kb.row(InlineKeyboardButton(f"🗑 {i}. {lbl} (ডিলিট)", callback_data=f"del_{lbl}"))
        kb.row(InlineKeyboardButton("🔙 মূল মেনু", callback_data="cancel_action"))
        bot.edit_message_text(f"📋 *মোট অ্যাকাউন্ট: {len(active_clients)} টি*", call.message.chat.id, call.message.message_id, reply_markup=kb)
    elif data.startswith("del_"):
        lbl = data.replace("del_", "")
        if lbl in active_clients:
            try: run_async(active_clients[lbl].disconnect())
            except Exception: pass
            del active_clients[lbl]
        saved = load_db()
        if lbl in saved:
            del saved[lbl]
            save_db(saved)
        bot.edit_message_text(f"✅ `{lbl}` ডিলিট হয়েছে। বর্তমান অ্যাকাউন্ট: *{len(active_clients)} টি*", call.message.chat.id, call.message.message_id, reply_markup=main_menu())
    elif data == "join_live":
        run_async(load_all_sessions_async())
        if not active_clients:
            return bot.answer_callback_query(call.id, "❌ আগে অ্যাকাউন্ট যোগ করুন!", show_alert=True)
        user_state[uid] = {'step': 'waiting_group_link'}
        kb = InlineKeyboardMarkup()
        kb.row(InlineKeyboardButton("❌ Cancel", callback_data="cancel_action"))
        bot.edit_message_text("🔗 যে গ্রুপে লাইভ চলছে তার লিংক বা ইউজারনেম দিন (যেমন: `@YourGroup`):", call.message.chat.id, call.message.message_id, reply_markup=kb)
    elif data == "raise_hand":
        if not joined_calls:
            return bot.answer_callback_query(call.id, "❌ কেউ লাইভে জয়েন নেই!", show_alert=True)
        async def do_raise():
            raised = 0
            for client, c_obj, lbl in joined_calls:
                try:
                    me = await client.get_me()
                    await client(EditGroupCallParticipantRequest(call=c_obj, participant=me, raise_hand=True))
                    raised += 1
                    await asyncio.sleep(0.4)
                except Exception: pass
            return raised
        bot.answer_callback_query(call.id, f"✋ {run_async(do_raise())} টি আইডি দিয়ে হাত তোলা হয়েছে!", show_alert=True)
    elif data == "leave_live":
        if not joined_calls:
            return bot.answer_callback_query(call.id, "❌ কেউ লাইভে নেই!", show_alert=True)
        async def do_leave():
            left = 0
            for client, c_obj, lbl in joined_calls:
                try:
                    await client(LeaveGroupCallRequest(call=c_obj, source=random.randint(1000, 9999)))
                    left += 1
                    await asyncio.sleep(0.3)
                except Exception: pass
            joined_calls.clear()
            return left
        bot.edit_message_text(f"🚪 *{run_async(do_leave())} টি অ্যাকাউন্ট* লাইভ থেকে বের হয়েছে।", call.message.chat.id, call.message.message_id, reply_markup=main_menu())

@bot.message_handler(content_types=['document'])
def document_handler(message):
    if message.from_user.id != ADMIN_ID: return
    fname = message.document.file_name
    downloaded = bot.download_file(bot.get_file(message.document.file_id).file_path)
    if fname.endswith('.session'):
        tpath = os.path.join("sessions", fname)
        with open(tpath, "wb") as f: f.write(downloaded)
        s_str = sqlite_to_string_session(tpath)
        if s_str:
            saved = load_db()
            saved[fname.replace('.session', '')] = s_str
            save_db(saved)
            run_async(load_all_sessions_async())
            bot.reply_to(message, f"✅ `{fname}` যুক্ত হয়েছে! মোট: *{len(active_clients)} টি*", reply_markup=main_menu())
            send_auto_backup(message.chat.id)
        else:
            bot.reply_to(message, "⚠️ এই `.session` ফাইলটি অকেজো!")
    elif fname.endswith('.json'):
        try:
            imp = json.loads(downloaded.decode('utf-8'))
            saved = load_db()
            saved.update(imp)
            save_db(saved)
            run_async(load_all_sessions_async())
            bot.reply_to(message, f"🎉 *রিস্টোর সম্পন্ন!* মোট সচল অ্যাকাউন্ট: *{len(active_clients)} টি*", reply_markup=main_menu())
        except Exception as e:
            bot.reply_to(message, f"❌ ব্যাকআপ এরর: {e}")

@bot.message_handler(func=lambda m: True)
def text_handler(message):
    if message.from_user.id != ADMIN_ID or message.text.startswith('/'): return
    uid = message.from_user.id
    state = user_state.get(uid)
    if not state: return
    step = state.get('step')
    if step == 'waiting_phone':
        phone = message.text.strip().replace(" ", "")
        async def send_otp():
            tc = TelegramClient(StringSession(), API_ID, API_HASH, device_model="Samsung Galaxy S24", system_version="Android 14")
            await tc.connect()
            sent = await tc.send_code_request(phone)
            return tc, sent.phone_code_hash
        try:
            tc, phash = run_async(send_otp())
            user_state[uid] = {'step': 'waiting_otp', 'phone': phone, 'hash': phash, 'temp_client': tc}
            kb = InlineKeyboardMarkup()
            kb.row(InlineKeyboardButton("❌ Cancel", callback_data="cancel_action"))
            bot.reply_to(message, f"📩 `{phone}` নম্বরে কোড পাঠানো হয়েছে, কোডটি লিখুন:", reply_markup=kb)
        except Exception as e:
            user_state.pop(uid, None)
            bot.reply_to(message, f"❌ কোড পাঠাতে সমস্যা: `{e}`", reply_markup=main_menu())
    elif step == 'waiting_otp':
        code, tc, phone = message.text.strip().replace(" ", ""), state['temp_client'], state['phone']
        async def verify_otp():
            await tc.sign_in(phone=phone, code=code, phone_code_hash=state['hash'])
            s = tc.session.save()
            await tc.disconnect()
            return s
        try:
            s_str = run_async(verify_otp())
            saved = load_db()
            saved[phone.replace('+', '')] = s_str
            save_db(saved)
            user_state.pop(uid, None)
            run_async(load_all_sessions_async())
            bot.reply_to(message, f"✅ `{phone}` সেভ হয়েছে! মোট: *{len(active_clients)} টি*", reply_markup=main_menu())
            send_auto_backup(message.chat.id)
        except SessionPasswordNeededError:
            state['step'] = 'waiting_2fa'
            bot.reply_to(message, "🔐 ২-স্টেপ পাসওয়ার্ডটি লিখুন:")
        except Exception as e:
            bot.reply_to(message, f"⚠️ ভুল কোড: `{e}`")
    elif step == 'waiting_2fa':
        tc, phone = state['temp_client'], state['phone']
        async def verify_2fa():
            await tc.sign_in(password=message.text.strip())
            s = tc.session.save()
            await tc.disconnect()
            return s
        try:
            s_str = run_async(verify_2fa())
            saved = load_db()
            saved[phone.replace('+', '')] = s_str
            save_db(saved)
            user_state.pop(uid, None)
            run_async(load_all_sessions_async())
            bot.reply_to(message, f"✅ `{phone}` সেভ হয়েছে! মোট: *{len(active_clients)} টি*", reply_markup=main_menu())
            send_auto_backup(message.chat.id)
        except Exception as e:
            bot.reply_to(message, f"❌ ভুল পাসওয়ার্ড: `{e}`")
    elif step == 'waiting_group_link':
        link = message.text.strip()
        user_state[uid] = {'step': 'waiting_custom_count', 'link': link}
        kb = InlineKeyboardMarkup()
        kb.row(InlineKeyboardButton("❌ Cancel", callback_data="cancel_action"))
        bot.reply_to(message, f"👥 কয়টি আইডি জয়েন করবে সংখ্যা লিখুন (মোট আছে `{len(active_clients)}` টি):", reply_markup=kb)
    elif step == 'waiting_custom_count':
        if message.text.strip().isdigit():
            cnt, link = int(message.text.strip()), state['link']
            user_state.pop(uid, None)
            wait_msg = bot.reply_to(message, f"⏳ *{cnt} টি অ্যাকাউন্ট* নিয়ে `{link}`-এর লাইভে জয়েন হচ্ছে...")
            async def join_calls():
                selected = list(active_clients.items())[:cnt]
                success = 0
                joined_calls.clear()
                for lbl, client in selected:
                    try:
                        try: await client(JoinChannelRequest(link))
                        except Exception: pass
                        entity = await client.get_entity(link)
                        full = await client(GetFullChannelRequest(channel=entity))
                        c_obj = full.full_chat.call
                        if not c_obj: return -1
                        me = await client.get_me()
                        dummy = DataJSON(data='{"ufrag":"test","pwd":"test","fingerprints":[],"ssrc":' + str(random.randint(100000, 999999)) + '}')
                        await client(JoinGroupCallRequest(call=c_obj, join_as=me, params=dummy, muted=True, video_stopped=True))
                        joined_calls.append((client, c_obj, lbl))
                        success += 1
                        await asyncio.sleep(random.uniform(0.5, 1.2))
                    except Exception: pass
                return success
            res = run_async(join_calls())
            if res == -1:
                bot.edit_message_text("❌ এই গ্রুপে কোনো লাইভ বা ভয়েস চ্যাট চালু নেই!", wait_msg.chat.id, wait_msg.message_id, reply_markup=main_menu())
            else:
                bot.edit_message_text(f"✅ *লাইভে জয়েন সম্পন্ন!*\n🔊 সফলভাবে ঢুকেছে: *{res} টি অ্যাকাউন্ট*", wait_msg.chat.id, wait_msg.message_id, reply_markup=main_menu())
        else:
            bot.reply_to(message, "⚠️ শুধু সংখ্যা লিখুন (যেমন: `10`):")

print("🚀 Live Controller Bot (HTTP API) চালু হচ্ছে...")
run_async(load_all_sessions_async())
while True:
    try:
        bot.remove_webhook()
        bot.infinity_polling(skip_pending=True, timeout=60, long_polling_timeout=60)
    except Exception as e:
        print(f"Polling retry: {e}")
        import time
        time.sleep(5)
