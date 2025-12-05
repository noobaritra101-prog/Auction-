from telethon import TelegramClient, events, errors
from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
from asyncio import sleep as zzz, create_task
from random import randint
from re import match
import asyncio
import os
from pathlib import Path

# =================================================================
#                         CONFIGURATION
# =================================================================

# --- MAIN CONFIG (CHANGE THESE) ---
API_ID       = 1747534
API_HASH     = "5a2684512006853f2e48aca9652d83ea"
BOT_TOKEN = '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k'        # ← Put your @BotFather token
ADMIN_ID = 5716292610                     # ← Your Telegram ID (main owner)

# Chat where Hexamonbot is
TARGET_CHAT_ID = 572621020

# Folders
Path("sessions").mkdir(exist_ok=True)

# =================================================================
#                         GLOBAL DATA
# =================================================================

# Stores all users: {user_id: {client, pokemon_list, ball_type, hunting, task, in_catch_sequence, ...}}
users = {}

# =================================================================
#                     CONTROLLER BOT (Receives Commands)
# =================================================================

controller = TelegramClient('controller', API_ID, API_HASH)

# Only allow login/start for authorized users (you can add more IDs)
ALLOWED_USERS = {5716292610,8471758206,7015989857}  # Add more: {123, 456, 789}

# =================================================================
#                       LOGIN COMMAND
# =================================================================

@controller.on(events.NewMessage(pattern='/login'))
async def login(event):
    user_id = event.sender_id
    if user_id not in ALLOWED_USERS:
        return await event.reply("You are not authorized to use this bot.")

    if user_id in users and users[user_id].get("client"):
        return await event.reply("You are already logged in! Use /starthunt")

    await event.reply("Send your phone number in international format:\nExample: `+919876543210`")

    @controller.on(events.NewMessage(from_users=user_id))
    async def get_phone(e):
        phone = e.text.strip()
        if not phone.startswith('+'):
            return await e.reply("Invalid format. Send like: +919876543210")

        client = TelegramClient(f"sessions/{user_id}", API_ID, API_HASH)
        await client.connect()

        try:
            sent = await client.send_code_request(phone)
            users[user_id] = {
                "client": client,
                "phone": phone,
                "hash": sent.phone_code_hash,
                "pokemon_list": ["Tauros"],
                "ball_type": "Great", # <--- UPDATED: Store just the name
                "hunting": False,
                "in_catch_sequence": False, # <--- NEW: Flag for active catching
                "task": None
            }
            await e.reply(f"Code sent to {phone}\nNow send the code you received:")
            controller.remove_event_handler(get_phone)  # cleanup
        except Exception as err:
            await e.reply(f"Error: {err}")
            await client.disconnect()

    @controller.on(events.NewMessage(from_users=user_id))
    async def get_code(e):
        code = e.text.strip().replace(" ", "")
        if user_id not in users:
            return

        client = users[user_id]["client"]
        try:
            await client.sign_in(phone=users[user_id]["phone"], code=code)
        except errors.SessionPasswordNeededError:
            await e.reply("2FA enabled. Send your password:")
            @controller.on(events.NewMessage(from_users=user_id))
            async def get_pass(p):
                try:
                    await client.sign_in(password=p.text)
                    await finalize_login(user_id, p)
                except Exception as err:
                    await p.reply(f"Wrong password: {err}")
            return
        except Exception as err:
            return await e.reply(f"Wrong code: {err}")

        await finalize_login(user_id, e)

async def finalize_login(user_id, event):
    await event.reply("Login successful!\n\n"
                      "Commands:\n"
                      "/add Charizard\n"
                      "/list\n"
                      "/ball Ultra\n"
                      "/starthunt\n"
                      "/stophunt\n"
                      "/status")
    # Start listening to Hexamonbot messages for this user
    client = users[user_id]["client"]
    # Check if event handlers are already added before adding them again
    # In Telethon, adding handlers repeatedly may not cause issues, but checking is safer.
    client.add_event_handler(incoming_handler, events.NewMessage(chats=TARGET_CHAT_ID, incoming=True))
    client.add_event_handler(catcher_handler, events.MessageEdited(chats=TARGET_CHAT_ID))

# =================================================================
#                     PER-USER COMMANDS
# =================================================================

def for_logged_in(func):
    async def wrapper(event):
        user_id = event.sender_id
        if user_id not in users or not users[user_id].get("client"):
            return await event.reply("Use /login first!")
        return await func(event, user_id)
    return wrapper

@controller.on(events.NewMessage(pattern='/starthunt'))
@for_logged_in
async def starthunt(event, user_id):
    if users[user_id]["hunting"]:
        return await event.reply("Already hunting!")

    users[user_id]["hunting"] = True
    users[user_id]["task"] = create_task(hunt_loop(user_id))
    await event.reply("Hunting started! Sending /hunt every 3–5s")

@controller.on(events.NewMessage(pattern='/stophunt'))
@for_logged_in
async def stophunt(event, user_id):
    if not users[user_id]["hunting"]:
        return await event.reply("Not hunting.")

    users[user_id]["hunting"] = False
    if users[user_id]["task"]:
        # Cancel the hunting task gracefully
        users[user_id]["task"].cancel()
        users[user_id]["task"] = None
    
    # Do NOT reset in_catch_sequence here, allow it to finish if active
    await event.reply("Hunting stopped.")

@controller.on(events.NewMessage(pattern='/add (.+)'))
@for_logged_in
async def add_poke(event, user_id):
    name = event.pattern_match.group(1).strip().title()
    if name not in users[user_id]["pokemon_list"]:
        users[user_id]["pokemon_list"].append(name)
        await event.reply(f"**{name}** added!")
    else:
        await event.reply(f"**{name}** already in list.")

@controller.on(events.NewMessage(pattern='/remove (.+)'))
@for_logged_in
async def remove_poke(event, user_id):
    name = event.pattern_match.group(1).strip().title()
    if name in users[user_id]["pokemon_list"]:
        users[user_id]["pokemon_list"].remove(name)
        await event.reply(f"**{name}** removed.")
    else:
        await event.reply("Not in list.")

@controller.on(events.NewMessage(pattern='/list'))
@for_logged_in
async def list_poke(event, user_id):
    lst = users[user_id]["pokemon_list"]
    text = "\n".join(lst) if lst else "Empty"
    await event.reply(f"Your list:\n{text}")

@controller.on(events.NewMessage(pattern=r'/ball (Great|Ultra|Repeat|Poke)'))
@for_logged_in
async def set_ball(event, user_id):
    ball = event.pattern_match.group(1)
    # UPDATED: Store just the name (e.g., 'Ultra', 'Poke') for reliable button clicking
    users[user_id]["ball_type"] = ball
    
    # For display purposes only
    display_name = ball + " Ball" if ball != "Poke" else "Poké Ball"
    await event.reply(f"Ball set to **{display_name}**")

@controller.on(events.NewMessage(pattern='/status'))
@for_logged_in
async def status(event, user_id):
    u = users[user_id]
    status = "RUNNING" if u["hunting"] else "STOPPED"
    catch_status = "ACTIVE" if u["in_catch_sequence"] else "IDLE"
    
    # For display purposes only
    ball_display = u['ball_type'] + " Ball" if u['ball_type'] != "Poke" else "Poké Ball"
    
    await event.reply(f"Status: **{status}**\n"
                     f"Catch Sequence: **{catch_status}**\n"
                     f"Ball: **{ball_display}**\n"
                     f"List: **{len(u['pokemon_list'])}** Pokémon")

# =================================================================
#                       HUNTING LOOP (Per User)
# =================================================================

async def hunt_loop(user_id):
    client = users[user_id]["client"]
    try:
        while users[user_id]["hunting"]:
            # Only send /hunt if we are not in an active catch sequence
            if not users[user_id]["in_catch_sequence"]:
                await zzz(randint(3, 5))
                if not users[user_id]["hunting"]:
                    break
                try:
                    await client.send_message(TARGET_CHAT_ID, "/hunt")
                except Exception as e:
                    print(f"Error sending /hunt for {user_id}: {e}")
            else:
                # If in a catch sequence, wait briefly and check status again
                await zzz(1)
                
    except asyncio.CancelledError:
        print(f"Hunt loop cancelled for {user_id}")
    except Exception as e:
        print(f"Unexpected error in hunt loop for {user_id}: {e}")
        users[user_id]["hunting"] = False
        users[user_id]["task"] = None


# =================================================================
#                  MESSAGE HANDLERS (Hexamonbot Responses)
# =================================================================

async def incoming_handler(event):
    # Using client._self_id as a proxy for the user's ID tied to this client instance
    user_id = event.client._self_id
    # We only care if the user is logging hunts
    if user_id not in users:
        return

    text = (event.message.text or "").lower()
    msg = event.message

    if "shiny" in text:
        # Alert admin and user, but allow the catch logic to finish if possible
        await event.client.send_message(ADMIN_ID, f"SHINY FOUND by {user_id}!")
        await event.client.send_message(user_id, "SHINY DETECTED! Check now!")
        users[user_id]["in_catch_sequence"] = True # Ensure the catcher acts

    elif any(p.lower() in text for p in users[user_id]["pokemon_list"]):
        print(f"User {user_id}: Found target Pokémon. Initiating battle.")
        users[user_id]["in_catch_sequence"] = True # <--- NEW: Set flag
        await msg.click(text="Battle")
        await zzz(1)
        await msg.click(text="Poke Balls")

    elif "battle begins" in text:
        print(f"User {user_id}: Battle begins. Selecting Poke Balls.")
        users[user_id]["in_catch_sequence"] = True # <--- NEW: Set flag
        await zzz(2)
        await msg.click(text="Poke Balls")

async def catcher_handler(event):
    user_id = event.client._self_id
    
    # Only run if user exists AND is either actively hunting OR in a catch sequence
    if user_id not in users or (not users[user_id]["hunting"] and not users[user_id].get("in_catch_sequence")):
        return

    text = (event.message.text or "").lower()
    msg = event.message

    if "wild" in text:
        ball = users[user_id]["ball_type"] # e.g., "Ultra"
        print(f"User {user_id}: Ball menu active. Attempting to click: {ball}")
        
        # Try clicking the ball button multiple times
        for _ in range(6):
            try:
                # Click using the stored name (Ultra/Great/Poke/Repeat)
                await msg.click(text=ball)
                await zzz(0.4)
                break # Success! Break the loop after the first successful click
            except errors.FloodWaitError as e:
                print(f"User {user_id}: Flood wait, sleeping for {e.seconds}s.")
                await zzz(e.seconds)
            except errors.ButtonDataInvalidError:
                # Button might not be clickable anymore (e.g., used up)
                break
            except Exception:
                # General exception, usually means the button isn't available/there
                await zzz(0.5)

    if any(x in text for x in ["caught", "fled", "fainted"]):
        print(f"User {user_id}: Catch sequence complete ({text}).")
        
        # Reset the catch flag
        users[user_id]["in_catch_sequence"] = False 
        
        # Only send /hunt if the user is currently set to hunt
        if users[user_id]["hunting"]:
            await zzz(randint(2, 5))
            try:
                await event.client.send_message(TARGET_CHAT_ID, "/hunt")
            except Exception as e:
                print(f"Error resuming /hunt after catch for {user_id}: {e}")

# =================================================================
#                            START BOT
# =================================================================

async def main():
    await controller.start(bot_token=BOT_TOKEN)
    print("Controller Bot is online!")
    print("Send /login to users you want to allow.")
    await controller.run_until_disconnected()

if __name__ == '__main__':
    if '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k' in BOT_TOKEN:
        print("NOTE: Using default/example BOT_TOKEN. Ensure you have replaced it for production.")
        # Proceed with run, but alert the user if they didn't change the example token
    elif 'YOUR_BOT_TOKEN_HERE' in BOT_TOKEN:
        print("ERROR: Set your BOT_TOKEN first!")
        exit(1)
        
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped by user.")
    except Exception as e:
        print(f"A critical error occurred: {e}")
