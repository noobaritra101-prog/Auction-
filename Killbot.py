from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError
import asyncio
import json
import os

# ================== CONFIG ==================
API_ID = 8447214
API_HASH = '9ec5782ddd935f7e2763e5e49a590c0d'
BOT_TOKEN = '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k'  # ← Your bot token

POKEMON_BOT_ID = 572621020
DATA_FILE = "users_data.json"
# ============================================

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, 'r') as f:
            return json.load(f)
    return {}

def save_data(data):
    with open(DATA_FILE, 'w') as f:
        json.dump(data, indent=4, f)

users = load_data()           # {user_id: {phone, string_session, logged_in}}
active_hunters = {}           # {user_id: task}

bot = TelegramClient('pokefarm_bot', API_ID, API_HASH).start(bot_token=BOT_TOKEN)

# ============== HUNTER (runs per user) ==============
async def run_hunter(client: TelegramClient, phone: str, controller_user_id: int):
    shiny_found = False
    await client.start()
    me = await client.get_me()
    print(f"[STARTED] {phone} - {me.first_name}")

    async def notify_user(message: str):
        try:
            await bot.send_message(controller_user_id, message, parse_mode='html')
        except: pass

    @client.on(events.NewMessage(from_users=POKEMON_BOT_ID))
    async def shiny_detector(event):
        nonlocal shiny_found
        if shiny_found: return
        text = event.raw_text.lower()
        if any(k in text for k in ["shiny ✨", "shiny found", "shiny!"]):
            shiny_found = True
            alert = f"""SHINY POKÉMON DETECTED!!!

<b>Account:</b> {phone}
<b>User:</b> <a href="tg://user?id={controller_user_id}">{me.first_name}</a>

BOT STOPPED — OPEN TELEGRAM AND CATCH IT NOW!!!
Time: {asyncio.get_event_loop().time():.0f}"""
            await notify_user(alert)
            print(f"SHINY on {phone} → Alert sent to user {controller_user_id}")
            await asyncio.sleep(4)
            await client.disconnect()

    # Normal auto hunting (stops if shiny found)
    @client.on(events.NewMessage(from_users=POKEMON_BOT_ID))
    async def auto_catch(event):
        if shiny_found: return
        if "appeared" in event.raw_text and event.buttons:
            await asyncio.sleep(0.6)
            try: await event.click(0)
            except: pass

    @client.on(events.NewMessage(from_users=POKEMON_BOT_ID))
    async def battle(event):
        if shiny_found: return
        if any(x in event.raw_text for x in ["Battle begins!", "challenged you"]):
            if event.buttons:
                await asyncio.sleep(0.6)
                await event.click(0, 0)
                await asyncio.sleep(0.6)
                await event.click(0, 0)

    @client.on(events.MessageEdited(from_users=POKEMON_BOT_ID))
    async def attack(event):
        if shiny_found: return
        if any(x in event.raw_text for x in ["used", "missed"]):
            try:
                await asyncio.sleep(0.5)
                await event.click(0, 0)
            except: pass

    @client.on(events.MessageEdited(from_users=POKEMON_BOT_ID))
    async def respawn(event):
        if shiny_found: return
        if any(x in event.raw_text for x in ["fainted", "fled"]):
            await asyncio.sleep(1.2)
            await client.send_message(POKEMON_BOT_ID, "/hunt")

    try:
        await client.run_until_disconnected()
    except asyncio.CancelledError:
        pass
    finally:
        await notify_user(f"Bot stopped for {phone}")
        print(f"[STOPPED] {phone}")

# ===================== CONTROLLER COMMANDS =====================
@bot.on(events.NewMessage(pattern="/login"))
async def login(event):
    user_id = str(event.sender_id)
    if user_id in users and users[user_id].get("logged_in"):
        await event.reply("Already logged in! Use /startkill")
        return

    msg = await event.reply("Enter your Phone Number Buddy !!")

    @bot.on(events.NewMessage(from_users=event.sender_id))
    async def get_phone(e):
        phone = e.raw_text.strip()
        if not phone.startswith('+'): phone = '+' + phone.lstrip('0')

        await msg.edit("Hold Tight !! Sending you the code...")

        temp = TelegramClient(StringSession(), API_ID, API_HASH)
        try:
            code = await temp.send_code_request(phone)
            users[user_id] = {"phone": phone, "hash": code.phone_code_hash, "temp": temp}
            save_data(users)
            await msg.edit("Enter the code buddy!!\nFormat: <code>1 2 3 4 5</code>", parse_mode='html')
        except Exception as ex:
            await msg.edit(f"Error: {ex}")
        bot.remove_event_handler(get_phone)

    @bot.on(events.NewMessage(from_users=event.sender_id, pattern=r"\d\s+\d\s+\d\s+\d\s+\d"))
    async def get_code(e):
        code = e.raw_text.replace(" ", "")
        data = users[user_id]
        try:
            await data["temp"].sign_in(data["phone"], code, phone_code_hash=data["hash"])
        except SessionPasswordNeededError:
            await e.reply("Send 2FA password:")
            @bot.on(events.NewMessage(from_users=event.sender_id))
            async def pwd(p):
                await data["temp"].sign_in(password=p.raw_text)
                await finalize(user_id, data["temp"], data["phone"], msg)
                bot.remove_event_handler(pwd)
            return
        except Exception as ex:
            await msg.edit(f"Login failed: {ex}")
            return

        await finalize(user_id, data["temp"], data["phone"], msg)
        bot.remove_event_handler(get_code)

async def finalize(uid, client_obj, phone, msg):
    session = StringSession.save(client_obj.session)
    users[uid] = {"phone": phone, "string_session": session, "logged_in": True}
    save_data(users)
    await msg.edit(f"""Login successful

Welcome <b>{phone}</b>  
• /startkill → Start hunting  
• /stopkill → Stop  
• /logout → Remove account""", parse_mode='html')

@bot.on(events.NewMessage(pattern="/startkill"))
async def start(event):
    uid = str(event.sender_id)
    if uid not in users or not users[uid].get("logged_in"):
        await event.reply("Use /login first")
        return
    if uid in active_hunters:
        await event.reply("Already running!")
        return

    phone = users[uid]["phone"]
    sess = users[uid]["string_session"]
    await event.reply(f"Starting hunter for {phone}...")

    client = TelegramClient(StringSession(sess), API_ID, API_HASH)
    task = asyncio.create_task(run_hunter(client, phone, event.sender_id))
    active_hunters[uid] = task
    await event.reply(f"Auto Kill STARTED for {phone}!")

@bot.on(events.NewMessage(pattern="/stopkill"))
async def stop(event):
    uid = str(event.sender_id)
    if uid not in active_hunters:
        await event.reply("Not running")
        return
    active_hunters[uid].cancel()
    del active_hunters[uid]
    await event.reply("Stopped successfully")

@bot.on(events.NewMessage(pattern="/logout"))
async def logout(event):
    uid = str(event.sender_id)
    if uid in active_hunters:
        active_hunters[uid].cancel()
        del active_hunters[uid]
    if uid in users:
        del users[uid]
        save_data(users)
    await event.reply("Logged out & data cleared")

print("Pokemon Auto Bot Running | Private Alerts Only")
bot.run_until_disconnected()
