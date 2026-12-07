import os
import json
import asyncio
import random
import threading
import sqlite3
from http.server import SimpleHTTPRequestHandler
from socketserver import TCPServer
from telethon import TelegramClient, events, Button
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

BOT_TOKEN = "9253325443:AAF7XdkZmx7FH2AEAzLqp2KaquqWaEIRaUA"
ADMIN_ID = 9103804285
API_ID = 39646061
API_HASH = 'f5710177559d8d2fe3c8003dc2d63836'

DB_FILE = "master_sessions.json"
os.makedirs("sessions", exist_ok=True)
bot = TelegramClient('controller_bot', API_ID, API_HASH).start(bot_token=BOT_TOKEN)

active_clients = {}
user_state = {}
joined_calls = []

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

async def load_all_sessions():
    saved_data = load_db()
    updated = False
    for root, dirs, files in os.walk('.'):
        for file in sorted(files):
            if file.endswith('.session') and file != 'controller_bot.session':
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

async def send_auto_backup(chat_id):
    if os.path.exists(DB_FILE) and active_clients:
        await bot.send_file(chat_id, DB_FILE, caption=f"📦 Auto Master Backup ({len(active_clients)} টি অ্যাকাউন্ট)")

def main_menu():
    return [
        [Button.inline("🔴 Join Live Stream (লাইভে জয়েন)", b"join_live")],
        [Button.inline("✋ Raise Hand (হাত তুলুন)", b"raise_hand"), Button.inline("🚪 Leave Live (বের হন)", b"leave_live")],
        [Button.inline("📂 Add Session / Restore Backup", b"add_file"), Button.inline("📱 Add Phone (নম্বর দিয়ে লগইন)", b"add_phone")],
        [Button.inline("📋 Saved Accounts (লিস্ট ও ডিলিট)", b"list_acc"), Button.inline("💾 Get Master File (ব্যাকআপ নিন)", b"backup_all")],
        [Button.inline("❌ Cancel / Reset", b"cancel_action")]
    ]

@bot.on(events.NewMessage(pattern='/start'))
async def start_handler(event):
    if event.sender_id != ADMIN_ID:
        return await event.reply("⛔ আপনি এই বটের এডমিন নন!")
    user_state.pop(event.sender_id, None)
    await load_all_sessions()
    await event.reply(f"🎛 **Rabby Live Controller Panel**\n\n✅ মোট অ্যাকাউন্ট: **{len(active_clients)} টি**\n🔊 লাইভে আছে: **{len(joined_calls)} টি**", buttons=main_menu())

@bot.on(events.CallbackQuery)
async def callback_handler(event):
    if event.sender_id != ADMIN_ID:
        return await event.answer("⛔ অনুমতি নেই!", alert=True)
    data = event.data.decode('utf-8')
    if data == "cancel_action":
        state = user_state.pop(event.sender_id, None)
        if state and 'temp_client' in state:
            try:
                await state['temp_client'].disconnect()
            except Exception:
                pass
        await event.edit("✅ মূল মেনু:", buttons=main_menu())
    elif data == "add_file":
        user_state[event.sender_id] = {'step': 'waiting_session_file'}
        await event.edit("📂 আপনার ফোনে থাকা `.session` ফাইল অথবা `master_sessions.json` ফাইলটি সরাসরি এখানে পাঠিয়ে দিন:", buttons=[[Button.inline("✅ Done", b"cancel_action")]])
    elif data == "add_phone":
        user_state[event.sender_id] = {'step': 'waiting_phone'}
        await event.edit("📱 দেশের কোডসহ ফোন নম্বর দিন (যেমন: `+8801712345678`):", buttons=[[Button.inline("❌ Cancel", b"cancel_action")]])
    elif data == "backup_all":
        await load_all_sessions()
        if os.path.exists(DB_FILE) and active_clients:
            await send_auto_backup(event.chat_id)
        else:
            await event.answer("❌ ব্যাকআপ করার মতো অ্যাকাউন্ট নেই!", alert=True)
    elif data == "list_acc":
        await load_all_sessions()
        if not active_clients:
            return await event.edit("❌ কোনো অ্যাকাউন্ট সেভ নেই!", buttons=main_menu())
        btns = [[Button.inline(f"🗑 {i}. {lbl} (ডিলিট)", f"del_{lbl}".encode())] for i, lbl in enumerate(list(active_clients.keys())[:25], 1)]
        btns.append([Button.inline("🔙 মূল মেনু", b"cancel_action")])
        await event.edit(f"📋 **মোট অ্যাকাউন্ট: {len(active_clients)} টি**", buttons=btns)
    elif data.startswith("del_"):
        lbl = data.replace("del_", "")
        if lbl in active_clients:
            try:
                await active_clients[lbl].disconnect()
            except Exception:
                pass
            del active_clients[lbl]
        saved = load_db()
        if lbl in saved:
            del saved[lbl]
            save_db(saved)
        await event.edit(f"✅ `{lbl}` ডিলিট হয়েছে। বর্তমান অ্যাকাউন্ট: **{len(active_clients)} টি**", buttons=main_menu())
    elif data == "join_live":
        await load_all_sessions()
        if not active_clients:
            return await event.answer("❌ আগে অ্যাকাউন্ট যোগ করুন!", alert=True)
        user_state[event.sender_id] = {'step': 'waiting_group_link'}
        await event.edit("🔗 যে গ্রুপে লাইভ চলছে তার লিংক বা ইউজারনেম দিন (যেমন: `@YourGroup`):", buttons=[[Button.inline("❌ Cancel", b"cancel_action")]])
    elif data == "raise_hand":
        if not joined_calls:
            return await event.answer("❌ কেউ লাইভে জয়েন নেই!", alert=True)
        raised = 0
        for client, call, lbl in joined_calls:
            try:
                me = await client.get_me()
                await client(EditGroupCallParticipantRequest(call=call, participant=me, raise_hand=True))
                raised += 1
                await asyncio.sleep(0.4)
            except Exception:
                pass
        await event.answer(f"✋ {raised} টি আইডি দিয়ে হাত তোলা হয়েছে!", alert=True)
    elif data == "leave_live":
        if not joined_calls:
            return await event.answer("❌ কেউ লাইভে নেই!", alert=True)
        left = 0
        for client, call, lbl in joined_calls:
            try:
                await client(LeaveGroupCallRequest(call=call, source=random.randint(1000, 9999)))
                left += 1
                await asyncio.sleep(0.3)
            except Exception:
                pass
        joined_calls.clear()
        await event.edit(f"🚪 **{left} টি অ্যাকাউন্ট** লাইভ থেকে বের হয়েছে।", buttons=main_menu())

async def start_live_join(event, group_link, count_num):
    selected = list(active_clients.items())[:count_num]
    msg = await event.reply(f"⏳ **{len(selected)} টি অ্যাকাউন্ট** নিয়ে `{group_link}`-এর লাইভে জয়েন হচ্ছে...")
    success = 0
    joined_calls.clear()
    for lbl, client in selected:
        try:
            try:
                await client(JoinChannelRequest(group_link))
            except Exception:
                pass
            entity = await client.get_entity(group_link)
            full = await client(GetFullChannelRequest(channel=entity))
            call = full.full_chat.call
            if not call:
                return await msg.edit("❌ এই গ্রুপে কোনো লাইভ চালু নেই!", buttons=main_menu())
            me = await client.get_me()
            dummy = DataJSON(data='{"ufrag":"test","pwd":"test","fingerprints":[],"ssrc":' + str(random.randint(100000, 999999)) + '}')
            await client(JoinGroupCallRequest(call=call, join_as=me, params=dummy, muted=True, video_stopped=True))
            joined_calls.append((client, call, lbl))
            success += 1
            await asyncio.sleep(random.uniform(0.5, 1.2))
        except Exception:
            pass
    await msg.edit(f"✅ **লাইভে জয়েন সম্পন্ন!**\n🔊 সফলভাবে ঢুকেছে: **{success} টি অ্যাকাউন্ট**", buttons=main_menu())

@bot.on(events.NewMessage)
async def message_handler(event):
    if event.sender_id != ADMIN_ID or (event.text and event.text.startswith('/')):
        return
    if event.document:
        fname = event.file.name
        if fname.endswith('.session'):
            tpath = os.path.join("sessions", fname)
