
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
