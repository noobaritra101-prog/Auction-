# -*- coding: utf-8 -*-
import os
import asyncio
import time
import json
import re
import zipfile
import shutil
import logging
import sys
from datetime import datetime, timedelta
from telethon import TelegramClient, events, Button, functions
from telethon.tl.types import PhotoStrippedSize
from telethon.errors import MessageNotModifiedError
import pytz

# ============================================= #
#                CONFIGURATION                  #
# ============================================= #
API_ID       = 1747534
API_HASH     = "5a2684512006853f2e48aca9652d83ea"
BOT_TOKEN    = "8222490794:AAGr92hdwgp5tLbGTAbd0HuTvv4TWYzqdFM"
OWNER_ID     = 5716292610
POKEMON_BOT_ID = 572621020
POKEMON_BOT_USERNAME = "HeXamonbot"

# --- TIMEZONE ---
IST = pytz.timezone('Asia/Kolkata')

# --- DIRECTORIES & FILES ---
SESSION_DIR = "sessions"
CACHE_DIR   = "cache"
SAITAMA_DIR = "saitama"
TEMP_DIR    = "temp_cache"
LOG_FILE    = "bot.log"
ADMIN_FILE  = "admins.json"
CACHE_INFO  = os.path.join(CACHE_DIR, "cache_info.json")
PHONES_FILE = os.path.join(SESSION_DIR, "phones.json")
METADATA_FILE = "metadata.json"  # Used inside export/import zip

for d in [SESSION_DIR, CACHE_DIR, SAITAMA_DIR, TEMP_DIR]:
    os.makedirs(d, exist_ok=True)

# ============================================= #
#                LOGGING SETUP                  #
# ============================================= #
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

def log_msg(message, level="info"):
    print(message)
    if level == "error":
        logger.error(message)
    else:
        logger.info(message)

# ============================================= #
#              DATA MANAGEMENT                  #
# ============================================= #
CACHED_POKEMON = {}
if os.path.exists(CACHE_INFO):
    with open(CACHE_INFO, "r") as f:
        try:
            CACHED_POKEMON = json.load(f)
        except:
            CACHED_POKEMON = {}

ADMINS = set()
if os.path.exists(ADMIN_FILE):
    with open(ADMIN_FILE, "r") as f:
        try:
            ADMINS = set(json.load(f))
        except:
            ADMINS = set()

def save_admins():
    with open(ADMIN_FILE, "w") as f:
        json.dump(list(ADMINS), f)

def is_admin(uid):
    return uid == OWNER_ID or uid in ADMINS

def is_owner(uid):
    return uid == OWNER_ID

USER_DATA = {}
OWNER_SCHEDULE = {
    "enabled": False,
    "start_time": None,
    "stop_time": None,
    "last_action_date": None
}

# ============================================= #
#           IMPROVED SESSION LOADING            #
# ============================================= #

async def load_and_connect_all_sessions():
    """Load all existing sessions and try to connect them at startup"""
    loaded = 0
    failed = 0
    
    # Load phones from phones.json
    phones_db = {}
    if os.path.exists(PHONES_FILE):
        try:
            with open(PHONES_FILE, "r") as f:
                phones_db = json.load(f)
        except:
            phones_db = {}
    
    for filename in os.listdir(SESSION_DIR):
        if not filename.endswith(".session"):
            continue
            
        try:
            uid_str = filename[:-8]  # remove .session
            uid = int(uid_str)
            
            session_path = os.path.join(SESSION_DIR, uid_str)
            client = TelegramClient(session_path, API_ID, API_HASH)
            
            await client.connect()
            
            if not await client.is_user_authorized():
                log_msg(f"Session {uid} exists but is NOT authorized → needs login")
                await client.disconnect()
                continue
                
            USER_DATA[uid] = {
                "client": client,
                "phone": phones_db.get(str(uid), "Unknown (Loaded)"),
                "chatid": None,  # Will be loaded from metadata or set manually
                "guessing": False,
                "handlers_registered": False,
                "stats": {
                    "status": "Ready (reconnected)",
                    "guesses_today": 0,
                    "correct_today": 0,
                    "last_guess": None
                },
                "task": None,
                "last_guess_time": 0
            }
            
            log_msg(f"✓ Reconnected session for user {uid}")
            loaded += 1
            
        except Exception as e:
            log_msg(f"Failed to load/reconnect session {filename}: {str(e)}", "error")
            failed += 1
            
    log_msg(f"Startup: Loaded & connected {loaded} sessions | Failed: {failed}")

def save_phones():
    phones = {str(uid): data.get("phone") for uid, data in USER_DATA.items() if data.get("phone")}
    with open(PHONES_FILE, "w") as f:
        json.dump(phones, f, indent=2)

def save_cache():
    with open(CACHE_INFO, "w") as f:
        json.dump(CACHED_POKEMON, f, indent=2)

# ============================================= #
#                  BOT CLIENT                   #
# ============================================= #
bot = TelegramClient('pokemon_bot', API_ID, API_HASH).start(bot_token=BOT_TOKEN)

# ============================================= #
#                 HELPER FUNCTIONS              #
# ============================================= #
async def get_user_info(uid):
    try:
        user = await bot.get_entity(uid)
        return user.first_name or f"User {uid}"
    except Exception:
        return f"User {uid}"

async def send_guess(client, chatid, uid):
    try:
        await client.send_message(chatid, "/guess")
        if uid in USER_DATA:
            USER_DATA[uid]["stats"]["guesses_today"] += 1
            USER_DATA[uid]["stats"]["last_guess"] = datetime.now(IST).strftime("%H:%M:%S")
            USER_DATA[uid]["last_guess_time"] = time.time()
        return True
    except Exception as e:
        if "flood" in str(e).lower():
            log_msg(f"[{uid}] ⚠️ Flood wait.", "error")
            await asyncio.sleep(10)
        elif "disconnected" in str(e).lower():
            log_msg(f"[{uid}] ❌ Disconnected.", "error")
            if uid in USER_DATA:
                USER_DATA[uid]["guessing"] = False
                USER_DATA[uid]["stats"]["status"] = "Disconnected"
        else:
            log_msg(f"[{uid}] ⚠️ Guess error: {e}", "error")
        return False

# ============================================= #
#                   /LOGIN                      #
# ============================================= #
@bot.on(events.NewMessage(pattern="/login"))
async def login_start(event):
    uid = event.sender_id

    if uid in USER_DATA and USER_DATA[uid].get("client"):
        try:
            if await USER_DATA[uid]["client"].is_connected() and USER_DATA[uid].get("phone"):
                await event.reply("✅ **You are already logged in!**\nUse `/status` to check.")
                return
        except:
            pass

    if uid not in USER_DATA:
        USER_DATA[uid] = {
            "chatid": None,
            "phone": None,
            "guessing": False,
            "handlers_registered": False,
            "stats": {"status": "New", "guesses_today": 0, "correct_today": 0, "last_guess": None},
            "task": None,
            "last_guess_time": 0
        }

    if USER_DATA[uid].get('login_in_progress'):
        await event.reply("⏳ **Login in progress.** Please complete it.")
        return

    await event.reply("📱 **Send your phone number** (with country code)\nExample: `+919876543210`")
    USER_DATA[uid]['login_in_progress'] = True

    @bot.on(events.NewMessage(from_users=uid))
    async def get_phone(ev):
        if not USER_DATA[uid].get('login_in_progress'):
            return
        phone = ev.raw_text.strip()
        if not phone.startswith('+') or not phone[1:].isdigit():
            await ev.reply("❌ **Invalid format.**")
            return
        bot.remove_event_handler(get_phone)

        client = TelegramClient(os.path.join(SESSION_DIR, str(uid)), API_ID, API_HASH)
        try:
            await client.connect()
            if await client.is_user_authorized():
                await finish_login(client, phone, uid, ev)
                return
            await client.send_code_request(phone)
            await ev.reply("🔢 **Send the 5-digit OTP**")
            USER_DATA[uid]["temp_client"] = client
            USER_DATA[uid]["phone"] = phone
            bot.add_event_handler(get_otp, events.NewMessage(from_users=uid))
        except Exception as e:
            await ev.reply(f"❌ **Error:** `{e}`")
            log_msg(f"Login error [{uid}]: {e}", "error")
            USER_DATA[uid].pop('login_in_progress', None)

    @bot.on(events.NewMessage(from_users=uid))
    async def get_otp(ev):
        if "temp_client" not in USER_DATA[uid]:
            return
        bot.remove_event_handler(get_otp)
        code = ''.join(re.findall(r'\d', ev.raw_text))
        if len(code) != 5:
            await ev.reply("❌ **Send exactly 5 digits.**")
            bot.add_event_handler(get_otp, events.NewMessage(from_users=uid))
            return
        client = USER_DATA[uid]["temp_client"]
        phone = USER_DATA[uid]["phone"]
        try:
            await client.sign_in(phone, code)
            await finish_login(client, phone, uid, ev)
        except Exception as e:
            await ev.reply(f"❌ **Wrong code:** `{e}`")
            log_msg(f"OTP error [{uid}]: {e}", "error")
            USER_DATA[uid].pop('login_in_progress', None)
        finally:
            USER_DATA[uid].pop("temp_client", None)

    bot.add_event_handler(get_phone, events.NewMessage(from_users=uid))

async def finish_login(client, phone, uid, msg):
    user_name = await get_user_info(uid)

    if USER_DATA[uid].get("task"):
        USER_DATA[uid]["task"].cancel()
    if USER_DATA[uid].get("client"):
        try:
            await USER_DATA[uid]["client"].disconnect()
        except:
            pass

    USER_DATA[uid].update({
        "client": client,
        "phone": phone,
        "guessing": False,
        "handlers_registered": False,
        "stats": {"status": "Ready", "guesses_today": 0, "correct_today": 0, "last_guess": None},
        "task": None,
        "last_guess_time": 0
    })
    USER_DATA[uid].pop('login_in_progress', None)

    save_phones()

    await bot.send_message(OWNER_ID, f"🔔 **NEW LOGIN**\n━━━━━━━━━━━━━━━━\n**User:** {user_name} (`{uid}`)\n**Phone:** `{phone}`")

    group = USER_DATA[uid].get("chatid")
    if group:
        await msg.reply(
            f"✅ **Login Successful!**\n━━━━━━━━━━━━━━━━\n📱 **Phone:** `{phone}`\n👥 **Group:** `{group}`\n━━━━━━━━━━━━━━━━\nUse **/start**",
            buttons=[[Button.inline("🚀 Start Guessing", data=b"start")]]
        )
    else:
        await msg.reply(
            f"✅ **Login Successful!**\n━━━━━━━━━━━━━━━━\n📱 **Phone:** `{phone}`\n👥 **Group:** **Not set**\n━━━━━━━━━━━━━━━━\nUse **/cgc** to set group",
            buttons=[[Button.inline("⚙️ Set Group (/cgc)", data=b"cgc_menu")]]
        )

# ============================================= #
#                   /CGC MENU                   #
# ============================================= #
@bot.on(events.NewMessage(pattern="/cgc"))
async def cgc_menu(event):
    uid = event.sender_id
    if uid not in USER_DATA or "client" not in USER_DATA[uid] or not USER_DATA[uid].get("phone"):
        await event.reply("❌ **You must login first with `/login`.**")
        return

    current = USER_DATA[uid].get("chatid", "Not set")
    current_text = f"📍 **Current Group:** `{current}`\n━━━━━━━━━━━━━━━━\n" if current != "Not set" else ""

    await event.reply(
        f"⚙️ **Set Guessing Group**\n\n{current_text}Choose an option:",
        buttons=[
            [Button.inline("🤖 Automatic Create", data=b"cgc_auto")],
            [Button.inline("✍️ Manual ID", data=b"cgc_manual")],
            [Button.inline("❌ Cancel", data=b"cgc_cancel")]
        ]
    )

@bot.on(events.CallbackQuery(data=b"cgc_menu"))
async def open_cgc_menu(event):
    await cgc_menu(event)

@bot.on(events.CallbackQuery(data=b"cgc_auto"))
async def cgc_auto(event):
    uid = event.sender_id
    client = USER_DATA[uid]["client"]
    await event.edit("⏳ **Creating supergroup and adding @HeXamonbot...**")

    try:
        result = await client(functions.channels.CreateChannelRequest(
            title="Pokémon Guessing Group",
            about="Auto-created for guessing with HeXamonbot",
            megagroup=True
        ))
        chat = result.chats[0]
        full_id = -1000000000000 - chat.id

        await client(functions.channels.InviteToChannelRequest(
            channel=chat,
            users=[POKEMON_BOT_USERNAME]
        ))

        invite = await client(functions.messages.ExportChatInviteRequest(peer=chat))
        invite_link = invite.link

        USER_DATA[uid]["chatid"] = full_id

        await event.edit(
            f"✅ **Group Created Successfully!**\n"
            f"━━━━━━━━━━━━━━━━\n"
            f"🏷 **Title:** `{chat.title}`\n"
            f"🆔 **Group ID:** `{full_id}`\n"
            f"━━━━━━━━━━━━━━━━\n"
            f"🤖 @HeXamonbot added.\nReady to guess!",
            buttons=[
                [Button.url("🌐 Open Group", url=invite_link)],
                [Button.inline("🚀 Start Guessing", data=b"start")]
            ]
        )
        log_msg(f"Auto group created for user {uid}: {full_id}")
    except Exception as e:
        await event.edit(f"❌ **Failed to create group:**\n`{str(e)}`")
        log_msg(f"Auto group error [{uid}]: {e}", "error")

@bot.on(events.CallbackQuery(data=b"cgc_manual"))
async def cgc_manual_prompt(event):
    uid = event.sender_id
    await event.edit(
        "✍️ **Manual Group Setup**\n\n"
        "Send the group ID (e.g., `-1001234567890`)\n\n"
        "**Tip:** Forward a message from the group to @userinfobot",
        buttons=[[Button.inline("🔙 Back", data=b"cgc_menu")]]
    )

    USER_DATA[uid]["awaiting_cgc"] = True

    @bot.on(events.NewMessage(from_users=uid))
    async def manual_input(ev):
        if not USER_DATA[uid].get("awaiting_cgc"):
            return
        bot.remove_event_handler(manual_input)
        USER_DATA[uid].pop("awaiting_cgc", None)
        try:
            chatid = int(ev.raw_text.strip())
            USER_DATA[uid]["chatid"] = chatid
            await ev.reply(
                f"✅ **Group Set!**\n━━━━━━━━━━━━━━━━\n🆔 **ID:** `{chatid}`\nUse /start",
                buttons=[[Button.inline("🚀 Start Guessing", data=b"start")]]
            )
        except:
            await ev.reply("❌ **Invalid group ID format.**")

@bot.on(events.CallbackQuery(data=b"cgc_cancel"))
async def cgc_cancel(event):
    await event.edit("❌ **Group setup cancelled.**")

# ============================================= #
#               GUESSING LOGIC                  #
# ============================================= #
async def guessing_loop(ud, uid):
    client = ud["client"]
    chatid = ud["chatid"]
    await send_guess(client, chatid, uid)
    while ud["guessing"]:
        await asyncio.sleep(2.5)
        if time.time() - ud.get("last_guess_time", 0) > 8:
            await send_guess(client, chatid, uid)

# ============================================= #
#              SESSION EXPORT / IMPORT          #
# ============================================= #

@bot.on(events.NewMessage(pattern="/sessionexport"))
async def session_export(event):
    if not is_owner(event.sender_id):
        await event.reply("❌ **Owner only.**")
        return

    session_files = [f for f in os.listdir(SESSION_DIR) if f.endswith(".session")]
    if not session_files:
        await event.reply("⚠️ **No sessions to export.**")
        return

    zip_path = os.path.join(TEMP_DIR, "sessions_export.zip")
    try:
        metadata = {"users": {}}
        for uid_str in [f[:-8] for f in session_files]:
            uid = int(uid_str)
            if uid in USER_DATA:
                data = USER_DATA[uid]
                metadata["users"][str(uid)] = {
                    "phone": data.get("phone"),
                    "chatid": data.get("chatid")
                }

        temp_meta = os.path.join(TEMP_DIR, METADATA_FILE)
        with open(temp_meta, "w") as f:
            json.dump(metadata, f, indent=2)

        with zipfile.ZipFile(zip_path, 'w') as z:
            for f in session_files:
                z.write(os.path.join(SESSION_DIR, f), f)
            z.write(temp_meta, METADATA_FILE)

        await bot.send_file(
            event.sender_id,
            zip_path,
            caption=f"📦 **Full Export**\n"
                    f"• {len(session_files)} sessions\n"
                    f"• Phones & groups included\n"
                    f"Ready for import + reboot"
        )
        await event.reply("📩 **Export sent to your DM!**")
        log_msg(f"Full export created: {len(session_files)} users")

    except Exception as e:
        await event.reply(f"❌ **Export failed:** {str(e)}")
        log_msg(f"Export error: {e}", "error")
    finally:
        for path in [zip_path, temp_meta]:
            if os.path.exists(path):
                os.remove(path)

@bot.on(events.NewMessage(pattern="/sessionimport"))
async def session_import(event):
    if not is_owner(event.sender_id):
        await event.reply("❌ **Owner only.**")
        return

    if not event.is_reply:
        await event.reply("⚠️ **Reply to sessions_export.zip**")
        return

    reply = await event.get_reply_message()
    if not reply.document or not reply.file.name.lower().endswith(".zip"):
        await event.reply("⚠️ **Must be a .zip file**")
        return

    zip_path = await reply.download_media(TEMP_DIR)
    
    try:
        with zipfile.ZipFile(zip_path, 'r') as z:
            # 1. Extract all .session files
            for member in z.namelist():
                if member.endswith(".session"):
                    z.extract(member, path=SESSION_DIR)

            # 2. Extract and merge metadata into phones.json
            if METADATA_FILE in z.namelist():
                with z.open(METADATA_FILE) as mf:
                    metadata = json.load(mf)
                    if "users" in metadata:
                        # Update the physical phones.json file so load_and_connect sees them
                        phones_db = {}
                        if os.path.exists(PHONES_FILE):
                            with open(PHONES_FILE, "r") as f:
                                phones_db = json.load(f)
                        
                        for uid_str, info in metadata["users"].items():
                            phones_db[uid_str] = info.get("phone", "Unknown")
                        
                        with open(PHONES_FILE, "w") as f:
                            json.dump(phones_db, f)

        # 3. CRITICAL: Re-run the connection loader to initialize USER_DATA
        await event.reply("🔄 **Importing and connecting sessions...**")
        await load_and_connect_all_sessions()
        
        # 4. Restore group IDs to USER_DATA (since they aren't in phones.json)
        with zipfile.ZipFile(zip_path, 'r') as z:
             if METADATA_FILE in z.namelist():
                with z.open(METADATA_FILE) as mf:
                    metadata = json.load(mf)
                    for uid_str, info in metadata["users"].items():
                        uid = int(uid_str)
                        if uid in USER_DATA:
                            USER_DATA[uid]["chatid"] = info.get("chatid")

        await event.reply(f"✅ **Import Complete!**\nSessions are now connected and Group IDs are restored.")

    except Exception as e:
        await event.reply(f"❌ **Import failed:** {str(e)}")
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)


# ============================================= #
#               /START & /STOP                   #
# ============================================= #

@bot.on(events.NewMessage(pattern="/start"))
@bot.on(events.CallbackQuery(data=b"start"))
async def start_guessing(real_event=None, scheduler_uid=None):
    """
    Unified start function:
    - If called with real_event → normal user command (reply with buttons)
    - If called with scheduler_uid → silent start from scheduler
    """
    # Determine if this is a real user event or scheduler call
    if real_event is not None:
        uid = real_event.sender_id
        is_callback = isinstance(real_event, events.CallbackQuery.Event)
    else:
        uid = scheduler_uid
        is_callback = False

    if uid not in USER_DATA or "client" not in USER_DATA[uid] or not USER_DATA[uid].get("chatid"):
        if real_event:
            msg = "⚠️ **Please complete setup:**\n1. `/login`\n2. `/cgc` (set group)\n3. `/start`"
            if is_callback:
                await real_event.answer(msg, alert=True)
            else:
                await real_event.reply(msg)
        return

    ud = USER_DATA[uid]
    client = ud["client"]

    # Connect if needed
    try:
        if not client.is_connected():
            await client.connect()
    except Exception as e:
        if real_event:
            await real_event.reply("❌ **Connection failed.** Try `/logout` then `/login` again.")
        log_msg(f"[{uid}] Connection failed: {e}", "error")
        return

    if ud["guessing"]:
        if real_event:
            if is_callback:
                await real_event.answer("⚠️ Already guessing!", alert=True)
            else:
                await real_event.reply("⚠️ Already guessing!")
        return

    # Register event handlers once
    if not ud.get("handlers_registered"):
        chatid = ud["chatid"]

        @client.on(events.NewMessage(from_users=POKEMON_BOT_ID, pattern="Who's that pokemon?", chats=chatid))
        async def guess_pokemon(e):
            try:
                if not e.message.photo:
                    return
                stripped = None
                for size in e.message.photo.sizes:
                    if isinstance(size, PhotoStrippedSize):
                        stripped = str(size)
                        break
                if not stripped:
                    return

                # Check global cache
                for f in os.listdir(CACHE_DIR):
                    if f.endswith(".txt"):
                        name = f.rsplit(".", 1)[0]
                        with open(os.path.join(CACHE_DIR, f), "r") as fp:
                            if fp.read().strip() == stripped:
                                # Removed sleep(1) → faster response!
                                await client.send_message(chatid, name)
                                ud["last_guess_time"] = time.time()
                                return

                # Save for learning
                os.makedirs(os.path.join(SAITAMA_DIR, str(uid)), exist_ok=True)
                with open(os.path.join(SAITAMA_DIR, str(uid), "cache.txt"), "w") as fp:
                    fp.write(stripped)

            except Exception as ex:
                log_msg(f"Guess error [{uid}]: {ex}", "error")

        @client.on(events.NewMessage(from_users=POKEMON_BOT_ID, pattern="The pokemon was ", chats=chatid))
        async def save_and_count(e):
            try:
                match = re.search(r"The pokemon was \*\*([^\*]+)\*\*", e.message.text)
                if not match:
                    return
                name = match.group(1).lower().strip()
                cache_path = os.path.join(SAITAMA_DIR, str(uid), "cache.txt")
                if os.path.exists(cache_path):
                    with open(cache_path) as src:
                        data = src.read()
                    with open(os.path.join(CACHE_DIR, f"{name}.txt"), "w") as f:
                        f.write(data)
                    os.remove(cache_path)
                    CACHED_POKEMON[name] = datetime.now().isoformat()
                    save_cache()
                    ud["stats"]["correct_today"] += 1
                # Immediate next guess
                await send_guess(client, chatid, uid)
            except Exception as ex:
                log_msg(f"Save error [{uid}]: {ex}", "error")

        # Removed long sleep — main loop will retry fast
        # You can delete this handler entirely if you want
        @client.on(events.NewMessage(from_users=POKEMON_BOT_ID, pattern="There is already a guessing game being played", chats=chatid))
        async def retry_game(e):
            await asyncio.sleep(5)  # Reduced from 15s
            await send_guess(client, chatid, uid)

        ud["handlers_registered"] = True

    # Start guessing loop
    ud["guessing"] = True
    ud["stats"]["status"] = "Guessing"
    if ud.get("task"):
        ud["task"].cancel()
    ud["task"] = asyncio.create_task(guessing_loop(ud, uid))

    # Only respond if real user triggered it
    if real_event:
        try:
            if is_callback:
                await real_event.answer("🚀 Guessing started!")
                await real_event.edit("⚡ **Guessing Started!**", buttons=[[Button.inline("🛑 Stop", data=b"stop")]])
            else:
                await real_event.reply("⚡ **Started!** Use /stop", buttons=[[Button.inline("🛑 Stop", data=b"stop")]])
        except MessageNotModifiedError:
            pass

    log_msg(f"User {uid} started guessing ({'scheduler' if not real_event else 'command'}).")


@bot.on(events.NewMessage(pattern="/stop"))
@bot.on(events.CallbackQuery(data=b"stop"))
async def stop_guessing(event):
    uid = event.sender_id
    is_callback = isinstance(event, events.CallbackQuery.Event)

    if uid not in USER_DATA or not USER_DATA[uid].get("guessing"):
        if is_callback:
            await event.answer("⚠️ Not guessing.", alert=True)
        else:
            await event.reply("⚠️ Not guessing.")
        return

    ud = USER_DATA[uid]
    ud["guessing"] = False
    ud["stats"]["status"] = "Stopped"
    if ud["task"]:
        ud["task"].cancel()

    try:
        if is_callback:
            await event.answer("🛑 Guessing stopped.")
            await event.edit("🛑 **Stopped**", buttons=[[Button.inline("🚀 Start", data=b"start")]])
        else:
            await event.reply("🛑 **Stopped.** Use /start to resume.", buttons=[[Button.inline("🚀 Start", data=b"start")]])
    except MessageNotModifiedError:
        pass

    log_msg(f"User {uid} stopped guessing.")

# ============================================= #
#               ALL ORIGINAL COMMANDS           #
# ============================================= #
@bot.on(events.NewMessage(pattern="/reboot"))
async def reboot_bot(event):
    if not is_admin(event.sender_id):
        await event.reply("❌ **Admins only.**")
        return
    admin_name = await get_user_info(event.sender_id)
    msg = await event.reply("♻️ **Rebooting...**\n━━━━━━━━━━━━━━━━\n• Stats reset.\n• Sessions preserved.\n• Bot restarting.")
    log_msg(f"Reboot initiated by {admin_name} ({event.sender_id})")
    for uid, data in USER_DATA.items():
        if data.get("task"):
            data["task"].cancel()
        if data.get("client"):
            try:
                if data["client"].is_connected():
                    await data["client"].disconnect()
            except:
                pass
    os.execl(sys.executable, sys.executable, *sys.argv)

@bot.on(events.NewMessage(pattern=r"/admin(?:\s+(.+))?"))
async def add_admin(event):
    if not is_owner(event.sender_id):
        return
    user_id = None
    if event.is_reply:
        reply = await event.get_reply_message()
        user_id = reply.sender_id
    elif event.pattern_match.group(1):
        try:
            user_id = int(event.pattern_match.group(1).strip())
        except:
            await event.reply("❌ **Invalid ID format.**")
            return
    if not user_id:
        await event.reply("✍️ **Reply to a user or provide an ID.** Usage: `/admin 12345`")
        return
    admin_name = await get_user_info(event.sender_id)
    if user_id in ADMINS:
        await event.reply("⚠️ **Already an admin.**")
    else:
        ADMINS.add(user_id)
        save_admins()
        await event.reply(f"⭐ **User `{user_id}` promoted to Admin.**")
        log_msg(f"Admin added: {user_id} by {admin_name} ({event.sender_id})")

@bot.on(events.NewMessage(pattern=r"/deadmin(?:\s+(.+))?"))
async def remove_admin(event):
    if not is_owner(event.sender_id):
        return
    user_id = None
    if event.is_reply:
        reply = await event.get_reply_message()
        user_id = reply.sender_id
    elif event.pattern_match.group(1):
        try:
            user_id = int(event.pattern_match.group(1).strip())
        except:
            await event.reply("❌ **Invalid ID format.**")
            return
    if not user_id:
        await event.reply("✍️ **Reply to a user or provide an ID.**")
        return
    if user_id == OWNER_ID:
        await event.reply("❌ **Cannot demote the bot owner.**")
        return
    admin_name = await get_user_info(event.sender_id)
    if user_id in ADMINS:
        ADMINS.remove(user_id)
        save_admins()
        await event.reply(f"🗑 **User `{user_id}` demoted.**")
        log_msg(f"Admin removed: {user_id} by {admin_name} ({event.sender_id})")
    else:
        await event.reply("⚠️ **User is not an admin.**")

@bot.on(events.NewMessage(pattern="/adminlist"))
async def list_admins(event):
    if not is_admin(event.sender_id):
        return
    owner_name = await get_user_info(OWNER_ID)
    admin_list_text = []
    admin_uids = list(ADMINS)
    if admin_uids:
        for uid in admin_uids:
            name = await get_user_info(uid)
            admin_list_text.append(f"• `{name}` (`{uid}`)")
    msg = f"👑 **Owner:** `{owner_name}` (`{OWNER_ID}`)\n━━━━━━━━━━━━━━━━\n"
    if admin_list_text:
        msg += "**Admins:**\n" + "\n".join(admin_list_text)
    else:
        msg += "No other admins."
    await event.reply(msg)

def get_logs(mode="full", lines=15):
    if not os.path.exists(LOG_FILE):
        return "No logs found."
    logs = []
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            if mode == "error":
                all_lines = f.readlines()
                logs = [line for line in all_lines if "ERROR" in line or "Exception" in line]
            else:
                logs = f.readlines()
        last_n = logs[-lines:] if logs else ["Log file is empty."]
        return "".join(last_n)
    except Exception as e:
        return f"Error reading logs: {e}"

@bot.on(events.NewMessage(pattern=r"/log(?:\s+(.+))?"))
async def view_log(event):
    if not is_admin(event.sender_id):
        return
    mode = "full"
    arg = event.pattern_match.group(1)
    if arg and "error" in arg.lower():
        mode = "error"
    log_text = get_logs(mode)
    text = f"📄 **LOGS ({mode.upper()})**\n━━━━━━━━━━━━━━━━\n```{log_text}```"
    if len(text) > 4000:
        text = text[-4000:]
    await event.reply(text, buttons=[[Button.inline("🔄 Refresh", data=f"refresh_log_{mode}".encode())]])

@bot.on(events.CallbackQuery(pattern=b"refresh_log_"))
async def refresh_log_callback(event):
    if not is_admin(event.sender_id):
        await event.answer("⚠️ Admins only!", alert=True)
        return
    mode = "error" if b"error" in event.data else "full"
    log_text = get_logs(mode)
    text = f"📄 **LOGS ({mode.upper()})**\n━━━━━━━━━━━━━━━━\n```{log_text}```"
    if len(text) > 4000:
        text = text[-4000:]
    try:
        await event.edit(text, buttons=[[Button.inline("🔄 Refresh", data=event.data)]])
    except MessageNotModifiedError:
        await event.answer("No new logs.", alert=True)

@bot.on(events.NewMessage(pattern="/help"))
async def help_menu(event):
    buttons = [[Button.inline("👤 User Commands", data="help_user")]]
    if is_admin(event.sender_id):
        buttons.append([Button.inline("🛠 Admin Commands", data="help_admin")])
    await event.reply("📚 **Pokémon Bot Help Menu**\n━━━━━━━━━━━━━━━━\nChoose a category below:", buttons=buttons)

@bot.on(events.CallbackQuery(pattern=b"help_user"))
async def help_user_cb(event):
    text = (
        "**👤 User Commands:**\n\n"
        "━━━━━━━━━━━━━━━━\n"
        "• `/cgc <group_id>` - Set the target group ID.\n"
        "• `/login` - Start the login process.\n"
        "• `/start` / `/stop` - Start/Stop guessing.\n"
        "• `/status` - Check account stats.\n"
        "• `/logout` - Logout and delete session file.\n"
        "• `/cache` - View cache count.\n"
        "• `/id` - Get your User ID and Chat ID.\n"
        "━━━━━━━━━━━━━━━━"
    )
    await event.edit(text, buttons=[[Button.inline("🔙 Back", data="help_back")]])

@bot.on(events.CallbackQuery(pattern=b"help_admin"))
async def help_admin_cb(event):
    if not is_admin(event.sender_id):
        await event.answer("Not authorized!", alert=True)
        return
    text = (
        "**👑 Admin & Owner Commands:**\n\n"
        "━━━━━━━━━━━━━━━━\n"
        "**Admins:**\n"
        "• `/adminlist` - List all admins.\n"
        "• `/log <error/full>` - View logs (Refreshes).\n"
        "• `/forceout <id>` - Force logout specific user.\n"
        "• `/forcelogout <phone>` - Force logout by phone.\n"
        "• `/stats` - View global stats.\n"
        "• `/reboot` - Restart bot (Reset Stats).\n\n"
        "**Owner Only:**\n"
        "• `/admin <id/reply>` - Promote to admin.\n"
        "• `/deadmin <id/reply>` - Demote admin.\n"
        "• `/begin all` / `/finish all` - Control all bots.\n"
        "• `/sessionexport` / `/sessionimport` - Manage sessions.\n"
        "• `/schedule <on/off/status>` - Control Scheduler.\n"
        "• `/schedule_start/stop <HH:MM AM/PM>` - Set times.\n"
        "━━━━━━━━━━━━━━━━"
    )
    await event.edit(text, buttons=[[Button.inline("🔙 Back", data="help_back")]])

@bot.on(events.CallbackQuery(pattern=b"help_back"))
async def help_back_cb(event):
    buttons = [[Button.inline("👤 User Commands", data="help_user")]]
    if is_admin(event.sender_id):
        buttons.append([Button.inline("🛠 Admin Commands", data="help_admin")])
    await event.edit("📚 **Pokémon Bot Help Menu**\n━━━━━━━━━━━━━━━━\nChoose a category below:", buttons=buttons)

@bot.on(events.NewMessage(pattern="/id"))
async def get_ids(event):
    await event.reply(
        "🪪 **Identity Card**\n"
        "━━━━━━━━━━━━━━━━\n"
        f"🌐 **Chat ID:** `{event.chat_id}`\n"
        f"👤 **Your ID:** `{event.sender_id}`\n"
        "━━━━━━━━━━━━━━━━"
    )

async def begin_all_manual():
    started = 0
    for uid, ud in USER_DATA.items():
        if (
            ud.get("client") is not None and
            not ud.get("guessing", False) and
            ud.get("chatid") is not None
        ):
            await start_guessing(scheduler_uid=uid)
            started += 1
    return started


async def finish_all_manual():   # ← you should have this one too
    stopped = 0
    for uid, ud in USER_DATA.items():
        if ud.get("guessing", False):
            ud["guessing"] = False
            ud["stats"]["status"] = "Stopped"
            if ud.get("task"):
                ud["task"].cancel()
            stopped += 1
    return stopped


@bot.on(events.NewMessage(pattern="/begin all"))
async def begin_all(event):
    if not is_owner(event.sender_id):
        return
    started = await begin_all_manual()
    await event.reply(f"🚀 Started {started} accounts!")


@bot.on(events.NewMessage(pattern="/finish all"))
async def finish_all(event):
    if not is_owner(event.sender_id):
        return
    stopped = await finish_all_manual()
    await event.reply(f"🛑 Stopped {stopped} accounts!")

@bot.on(events.NewMessage(pattern="/logout"))
async def logout(event):
    uid = event.sender_id
    if uid not in USER_DATA:
        await event.reply("⚠️ **Not logged in.**")
        return
    ud = USER_DATA[uid]
    if ud.get("guessing"):
        ud["guessing"] = False
        if ud["task"]:
            ud["task"].cancel()
    if ud.get("client"):
        try:
            await ud["client"].log_out()
        except: pass
        try:
            await ud["client"].disconnect()
        except: pass
    session_file = os.path.join(SESSION_DIR, f"{uid}.session")
    if os.path.exists(session_file):
        os.remove(session_file)
    del USER_DATA[uid]
    save_phones()  # Update phones after removal
    await event.reply("🗑 **Logged out and session deleted!**")

@bot.on(events.NewMessage(pattern="/status"))
async def status(event):
    uid = event.sender_id
    if uid not in USER_DATA:
        await event.reply("❌ **Use `/login` first.**")
        return
    ud = USER_DATA[uid]
    s = ud["stats"]
    is_connected = ud.get("client") and ud["client"].is_connected()
    status_emoji = "🔥 Guessing" if s["status"] == "Guessing" else ("🟢 Ready" if is_connected else "🔴 Disconnected")
    await event.reply(
        f"📊 **User Status**\n━━━━━━━━━━━━━━━━\n"
        f"📱 **Phone:** `{ud.get('phone', 'N/A')}`\n"
        f"👥 **Group:** `{ud.get('chatid', 'Not set')}`\n"
        f"⚡ **State:** {status_emoji}\n"
        f"🔄 **Connected:** {'Yes' if is_connected else 'No'}\n"
        f"🎯 **Guesses:** {s['guesses_today']}\n"
        f"✅ **Correct:** {s['correct_today']}\n"
        f"🕒 **Last:** {s['last_guess'] or '—'}\n"
        f"📦 **Cache:** {len(CACHED_POKEMON)}\n"
        "━━━━━━━━━━━━━━━━"
    )

# /STATS – ADMIN/OWNER
@bot.on(events.NewMessage(pattern="/stats"))
async def owner_stats(event):
    if not is_admin(event.sender_id):
        await event.reply("Admins only.")
        return

    total_users = len(USER_DATA)
    active = 0
    connected = 0
    total_guesses = 0
    total_correct = 0

    user_lines = []

    for uid, u in USER_DATA.items():
        if u.get("guessing"):
            active += 1

        client = u.get("client")
        if client and client.is_connected():
            connected += 1

        total_guesses += u["stats"]["guesses_today"]
        total_correct += u["stats"]["correct_today"]

        name = await get_user_info(uid)
        status = '🟢 RUNNING' if u.get('guessing') else '🔴 STOPPED'
        user_lines.append(f"• `{name}` (`{uid}`) — {u['stats']['correct_today']} ✅ — {status}")

    user_list = "\n".join(user_lines) if user_lines else "No users."

    await event.reply(
        f"🌍 **GLOBAL STATS**\n"
        "━━━━━━━━━━━━━━━━\n"
        f"👥 **Total Users:** `{total_users}`\n"
        f"🔄 **Connected:** `{connected}`\n"
        f"🔥 **Active Bots:** `{active}`\n"
        f"🎯 **Total Guesses:** `{total_guesses}`\n"
        f"✅ **Total Correct:** `{total_correct}`\n"
        f"📦 **Global Cache:** `{len(CACHED_POKEMON)}`\n\n"
        f"**User Breakdown:**\n{user_list}\n"
        "━━━━━━━━━━━━━━━━"
    )

# ============================================= #
#             FORCE LOGOUT FUNCTION             #
# ============================================= #
async def force_logout_user(uid, event, phone=None):
    if uid not in USER_DATA:
        await event.reply("⚠️ **User not found in active sessions.**")
        return

    admin_name = await get_user_info(event.sender_id)
    user_name = await get_user_info(uid)
    ud = USER_DATA[uid]

    # Stop guessing if running
    if ud.get("guessing"):
        ud["guessing"] = False
        if ud.get("task"):
            ud["task"].cancel()

    # Log out from Telegram
    if ud.get("client"):
        try:
            await ud["client"].log_out()
        except:
            pass
        try:
            await ud["client"].disconnect()
        except:
            pass

    # Delete session file
    session_file = os.path.join(SESSION_DIR, f"{uid}.session")
    if os.path.exists(session_file):
        os.remove(session_file)

    # Remove from memory
    del USER_DATA[uid]
    save_phones()  # Update after removal

    # Success message
    msg = (
        f"🔨 **Force Logout Successful**\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"👤 **User:** `{user_name}` (`{uid}`)\n"
    )
    if phone:
        msg += f"📱 **Phone:** `{phone}`\n"
    msg += f"🛠 **Removed by:** `{admin_name}`"

    await event.reply(msg)
    log_msg(f"Force logout: User {uid} ({user_name}) by {admin_name}" + (f" | Phone: {phone}" if phone else ""))

# ============================================= #
#             /FORCEOUT & /FORCELOGOUT          #
# ============================================= #
@bot.on(events.NewMessage(pattern=("/forceout (.+)")))
async def force_logout_by_id(event):
    if not is_admin(event.sender_id):
        await event.reply("❌ **Admins only.**")
        return

    try:
        target_id = int(event.pattern_match.group(1).strip())
    except ValueError:
        await event.reply("❌ **Invalid User ID.**\nPlease provide a valid numeric ID.")
        return

    if target_id not in USER_DATA:
        await event.reply("⚠️ **User not found in active sessions.**")
        return

    await force_logout_user(target_id, event)


@bot.on(events.NewMessage(pattern=("/forcelogout (.+)")))
async def force_logout_by_phone(event):
    if not is_admin(event.sender_id):
        await event.reply("❌ **Admins only.**")
        return

    phone = event.pattern_match.group(1).strip()

    if not phone.startswith('+') or not phone[1:].isdigit():
        await event.reply("❌ **Invalid phone format.**\nExample: `+919876543210`")
        return

    target_uid = next((uid for uid, d in USER_DATA.items() if d.get("phone") == phone), None)

    if not target_uid:
        await event.reply("⚠️ **No active user found with this phone number.**")
        return

    await force_logout_user(target_uid, event, phone=phone)

@bot.on(events.NewMessage(pattern="/cache"))
async def cache_handler(event):
    uid = event.sender_id
    if event.is_reply and uid == OWNER_ID:
        reply = await event.get_reply_message()
        if reply.document and reply.file.name.endswith(".zip"):
            zip_path = await reply.download_media(TEMP_DIR)
            added = 0
            try:
                with zipfile.ZipFile(zip_path, 'r') as z:
                    for name in z.namelist():
                        if name.lower().endswith(".txt"):
                            data = z.read(name)
                            poke_name = os.path.basename(name).rsplit(".", 1)[0].lower()
                            if poke_name:
                                with open(os.path.join(CACHE_DIR, f"{poke_name}.txt"), "wb") as f:
                                    f.write(data)
                                CACHED_POKEMON[poke_name] = datetime.now().isoformat()
                                added += 1
                save_cache()
                await event.reply(f"✅ **Cache Updated!** `{added}` added.")
            except Exception as e:
                await event.reply(f"❌ **Error:** {e}")
            finally:
                if os.path.exists(zip_path):
                    os.remove(zip_path)
            return
    if uid not in USER_DATA:
        await event.reply("❌ **Use `/login` first.**")
        return
    total = len(CACHED_POKEMON)
    sample = ", ".join(sorted(CACHED_POKEMON.keys())[:10])
    more = f" + {total-10} more..." if total > 10 else ""
    await event.reply(f"📦 **Cache Status**\n━━━━━━━━━━━━━━━━\n**Total:** {total} Pokémon\n\n**Sample:** {sample}{more}")

def parse_schedule_time(time_str):
    try:
        dt_object = datetime.strptime(time_str.upper().strip(), '%I:%M %p')
        return dt_object.time()
    except ValueError:
        return None

@bot.on(events.NewMessage(pattern="/schedule_start (.+)"))
async def set_schedule_start(event):
    if not is_owner(event.sender_id):
        await event.reply("❌ **Owner only.**")
        return
    parsed = parse_schedule_time(event.pattern_match.group(1))
    if parsed:
        OWNER_SCHEDULE["start_time"] = parsed
        await event.reply(f"🕒 **Start Time Set:** `{parsed.strftime('%I:%M %p')}`")
    else:
        await event.reply("❌ **Invalid format.** Use `09:30 AM`")

@bot.on(events.NewMessage(pattern="/schedule_stop (.+)"))
async def set_schedule_stop(event):
    if not is_owner(event.sender_id):
        await event.reply("❌ **Owner only.**")
        return
    parsed = parse_schedule_time(event.pattern_match.group(1))
    if parsed:
        OWNER_SCHEDULE["stop_time"] = parsed
        await event.reply(f"🕒 **Stop Time Set:** `{parsed.strftime('%I:%M %p')}`")
    else:
        await event.reply("❌ **Invalid format.**")

@bot.on(events.NewMessage(pattern="/schedule( status| on| off| )?"))
async def toggle_schedule(event):
    if not is_owner(event.sender_id):
        await event.reply("❌ **Owner only.**")
        return
    action = (event.pattern_match.group(1) or "").strip().lower()
    if action == "on":
        if not OWNER_SCHEDULE["start_time"] or not OWNER_SCHEDULE["stop_time"]:
            await event.reply("⚠️ **Set start and stop times first.**")
            return
        OWNER_SCHEDULE["enabled"] = True
        await event.reply("📅 **Scheduler ON**")
    elif action == "off":
        OWNER_SCHEDULE["enabled"] = False
        stopped = await finish_all_manual()
        OWNER_SCHEDULE["last_action_date"] = None
        await event.reply(f"📅 **Scheduler OFF**. Stopped {stopped} bots.")
    else:
        s = OWNER_SCHEDULE
        status = "🟢 ON" if s["enabled"] else "🔴 OFF"
        start = s["start_time"].strftime('%I:%M %p') if s["start_time"] else "Not Set"
        stop = s["stop_time"].strftime('%I:%M %p') if s["stop_time"] else "Not Set"
        await event.reply(f"📅 **Scheduler Status**\n━━━━━━━━━━━━━━━━\n**Status:** {status}\n**Start:** {start}\n**Stop:** {stop}")

async def schedule_loop_task():
    await asyncio.sleep(10)
    log_msg("Scheduler active.")
    while True:
        await asyncio.sleep(60)
        if not OWNER_SCHEDULE["enabled"]:
            continue
        now = datetime.now(IST)
        current_date = now.date()
        start_t = OWNER_SCHEDULE["start_time"]
        stop_t = OWNER_SCHEDULE["stop_time"]
        last_action = OWNER_SCHEDULE["last_action_date"]
        if not start_t or not stop_t:
            continue
        start_dt = IST.localize(datetime.combine(current_date, start_t))
        stop_date = current_date if stop_t > start_t else current_date + timedelta(days=1)
        stop_dt = IST.localize(datetime.combine(stop_date, stop_t))
        if now >= start_dt and now < stop_dt and last_action != current_date:
            await bot.send_message(OWNER_ID, "⏰ **SCHEDULED START**")
            await begin_all_manual()
            OWNER_SCHEDULE["last_action_date"] = current_date
        if now >= stop_dt and last_action == current_date:
            await bot.send_message(OWNER_ID, "⏰ **SCHEDULED STOP**")
            await finish_all_manual()
            OWNER_SCHEDULE["last_action_date"] = None

# ============================================= #
#                   STARTUP                     #
# ============================================= #

async def main_startup():
    print("Starting Pokémon Bot...")
    await load_and_connect_all_sessions()
    bot.loop.create_task(schedule_loop_task())
    print(f"Bot ready! {len(USER_DATA)} active sessions loaded.")

if __name__ == '__main__':
    with bot:
        bot.loop.run_until_complete(main_startup())
        bot.run_until_disconnected()