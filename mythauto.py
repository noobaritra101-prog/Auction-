from telethon import TelegramClient, events, Button, errors
import asyncio
import re
import os
import shelve
import json
import subprocess
from io import BytesIO 
import datetime 
import time
import sys
from collections import deque
import zipfile  
import shutil

# ==========================================================
# ===== CONFIGURATION =====
# ==========================================================
API_ID = 1747534
API_HASH = '5a2684512006853f2e48aca9652d83ea'
BOT_TOKEN = '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y'
OWNER_ID = 5716292610 
GAME_BOT_ID = 7847266656 
VENTURE_COMMAND = '/venture'
SESSION_DIR = 'user_sessions'
os.makedirs(SESSION_DIR, exist_ok=True)
USER_STATES = {}
USER_CONFIGS = {} 
CONFIG_FILE = os.path.join(SESSION_DIR, 'configs.db')
USER_STATS = {}
STATS_FILE = os.path.join(SESSION_DIR, 'stats.db')
LOG_FILE = 'bot_logs.txt'

# --- STICKER CONFIGURATION ---
STICKER_LOADING_1 = "CAADBQADCgADwSQxMQxd6ZP7f4SuAg"
STICKER_LOADING_2 = "CAADBQADBAADwSQxMYnlHW4Ls8gQAg" # Buffering
STICKER_WRONG     = "CAADAgADLwEAAjDUnREFlNjTn9E8VgI"
STICKER_GEMS      = "CAADAgADXwADwDZPExXCdY-iUFE7Ag"
STICKER_GAME_OVER = "CAADBQADCwADwSQxMbVS7yQw_inQAg"
STICKER_GOOD      = "CAADBQADNAADwSQxMeve5vyrOGkfAg"
STICKER_HACKER    = "CAADAgADuwIAAladvQoFB0r7FkTvRAI"

# Throttling constants
SAVE_INTERVAL_SECONDS = 30 
last_save_time = 0

# ==========================================================
# ===== LOGGING SYSTEM =====
# ==========================================================

class DualLogger:
    """Redirects print statements to both console and a file."""
    def __init__(self, filepath):
        self.terminal = sys.stdout
        self.filepath = filepath
        self.log_file = open(filepath, "a", encoding="utf-8")

    def write(self, message):
        self.terminal.write(message)
        try:
            self.log_file.write(message)
            self.log_file.flush() 
        except Exception:
            pass

    def flush(self):
        self.terminal.flush()
        self.log_file.flush()

    def clear(self):
        """Clears the log file content"""
        self.log_file.close()
        self.log_file = open(self.filepath, "w", encoding="utf-8")
        self.log_file.close()
        self.log_file = open(self.filepath, "a", encoding="utf-8")

# Initialize Logger (Redirects all print() calls)
if not isinstance(sys.stdout, DualLogger):
    sys.stdout = DualLogger(LOG_FILE)

# ==========================================================
# ===== UTILITY FUNCTIONS =====
# ==========================================================

async def safe_reply(event, text=None, file=None, buttons=None):
    """
    Attempts to send a message.
    - If LOADING sticker: Sends sticker, waits 2.5s, then sends text.
    - If NORMAL sticker: Sends text and sticker together.
    """
    try:
        # Check if the requested file is one of the loading stickers
        if file in [STICKER_LOADING_1, STICKER_LOADING_2]:
            # --- ANIMATION MODE ---
            try:
                # 1. Send just the sticker
                await event.reply(file=file)
            except Exception as e:
                print(f"⚠️ Sticker Error: {e}")
            
            # 2. Wait for 2.5 seconds
            await asyncio.sleep(2.5)
            
            # 3. Send the text/buttons
            await event.reply(text, buttons=buttons)
            
        else:
            # --- NORMAL MODE (Attached or Text Only) ---
            if file:
                await event.reply(text, file=file, buttons=buttons)
            else:
                await event.reply(text, buttons=buttons)

    except Exception as e:
        print(f"⚠️ Safe Reply Error: {e}")
        # Fallback: Make sure text gets sent even if sticker logic crashed
        if text or buttons:
            try:
                await event.reply(text, buttons=buttons)
            except:
                pass

def load_configs():
    global USER_CONFIGS, USER_STATS
    try:
        with shelve.open(CONFIG_FILE) as db:
            USER_CONFIGS = {k: v for k, v in db.items()} 
        with shelve.open(STATS_FILE) as db:
            USER_STATS = {k: v for k, v in db.items()} 
        print(f"Loaded {len(USER_CONFIGS)} user configurations.")
        print(f"Loaded {len(USER_STATS)} user stats.")
    except Exception as e:
        print(f"Warning: Could not load configurations/stats: {e}")

def save_configs(force=False):
    global last_save_time
    current_time = time.time()
    if not force and (current_time - last_save_time) < SAVE_INTERVAL_SECONDS:
        return 
    try:
        with shelve.open(CONFIG_FILE) as db:
            db.clear()
            db.update(USER_CONFIGS) 
        with shelve.open(STATS_FILE) as db:
            db.clear()
            db.update(USER_STATS)
        last_save_time = current_time 
    except Exception as e:
        print(f"Error saving configurations/stats: {e}")

def get_user_config(user_id):
    user_id_str = str(user_id)
    if user_id_str not in USER_CONFIGS:
        USER_CONFIGS[user_id_str] = {
            'player_name': None,
            'chat_id': None,
            'session_path': None,
            'boss_raid_only': False 
        }
    return USER_CONFIGS[user_id_str]

def get_user_stats(user_id):
    user_id_str = str(user_id)
    if user_id_str not in USER_STATS:
        USER_STATS[user_id_str] = {
            'coins': 0,
            'gems': 0,
            'victories': 0,
            'defeats': 0,
            'last_updated': None
        }
    return USER_STATS[user_id_str]

def is_fully_configured(config):
    return (config.get('player_name') and 
            config.get('chat_id') and 
            config.get('session_path') and 
            os.path.exists(config.get('session_path', '')))

# --- Log Helper Functions ---

def get_log_tail(lines=20, filter_term=None):
    """Reads the last N lines from the log file, optionally filtering."""
    if not os.path.exists(LOG_FILE):
        return "⚠️ No log file found."

    try:
        with open(LOG_FILE, 'r', encoding='utf-8') as f:
            if filter_term:
                all_lines = f.readlines()
                filtered = [line for line in all_lines if filter_term.lower() in line.lower()]
                last_lines = filtered[-lines:]
            else:
                last_lines = deque(f, maxlen=lines)
        
        if not last_lines:
            return "📭 Log file is empty or no matches found."

        return "".join(last_lines)
    except Exception as e:
        return f"Error reading logs: {e}"

def build_log_keyboard(is_error_view=False):
    """Creates the button layout for logs."""
    buttons = [
        [
            Button.inline("Refresh 🌀", data=b'log_refresh'),
            Button.inline("Error 📜" if not is_error_view else "🔙 Back", 
                          data=b'log_filter_error' if not is_error_view else b'log_refresh')
        ],
        [Button.inline("⬇️ Download Log", data=b'log_download')],
        [Button.inline("Clear Log 🗑️", data=b'log_clear_confirm')]
    ]
    return buttons

# ==========================================================
# ===== CORE BOT LOGIC =====
# ==========================================================

class UserSessionManager:
    def __init__(self, main_client):
        self.main_client = main_client
        self.active_clients = {} 
        self.COINS_PATTERN = re.compile(r'Coins\s*:\s*\+?(\d+)', re.IGNORECASE)
        self.GEMS_PATTERN = re.compile(r'Gems\s*:\s*\+?(\d+)', re.IGNORECASE)
        self.RESULT_PATTERN = re.compile(r'✧ Result\s*:\s*(Victory|Defeat)', re.IGNORECASE)

    async def init_user_client(self, user_id, config):
        user_id_str = str(user_id)
        session_path = config['session_path']

        if not session_path or not os.path.exists(session_path):
            print(f"User {user_id_str} session file missing at {session_path}")
            return None

        if user_id_str in self.active_clients:
            client_data = self.active_clients[user_id_str]
            if client_data['client'].is_connected():
                # print(f"User {user_id_str} client is already connected.")
                return client_data['client']
            else:
                print(f"User {user_id_str} client was disconnected. Reconnecting.")
                try:
                    await client_data['client'].disconnect()
                except:
                    pass
                del self.active_clients[user_id_str]

        for attempt in range(1, 4):
            try:
                user_client = TelegramClient(session_path, API_ID, API_HASH)
                await user_client.connect() 
                
                if user_client.is_connected():
                    # Verify it's actually authorized
                    if not await user_client.is_user_authorized():
                        print(f"User {user_id_str} session connected but not authorized (invalid/expired).")
                        await user_client.disconnect()
                        return None

                    await asyncio.sleep(2) 
                    if user_client.is_connected():
                        self.register_game_handlers(user_client, user_id_str)
                        
                        self.active_clients[user_id_str] = {
                            'client': user_client,
                            'active': True,
                            'venture_active': False 
                        }
                        print(f"User {user_id_str} client re-initialized and connected on attempt {attempt}.")
                        
                        # [FIX] Try to prime the cache with the game bot entity immediately
                        try:
                             await user_client.get_entity(GAME_BOT_ID)
                        except:
                             pass
                             
                        return user_client
                
                print(f"Connection failed on attempt {attempt}. Retrying in 2 seconds...")
                try:
                    await user_client.disconnect()
                except:
                    pass
                await asyncio.sleep(2) 
                
            except Exception as e:
                print(f"Error initializing client for user {user_id_str} on attempt {attempt}: {e}")
                await asyncio.sleep(2)
        
        return None

    def register_game_handlers(self, user_client, user_id_str):
        player_name = get_user_config(user_id_str)['player_name']
        
        async def handle_game_message(event):
            await self._game_router(event, user_id_str, player_name)

        chat_id = get_user_config(user_id_str)['chat_id']
        try:
            # Ensure chat_id is integer
            chat_id = int(chat_id)
            user_client.add_event_handler(handle_game_message, events.NewMessage(from_users=GAME_BOT_ID, chats=chat_id))
            user_client.add_event_handler(handle_game_message, events.MessageEdited(from_users=GAME_BOT_ID, chats=chat_id))
            print(f"Game handlers registered for user {user_id_str} in chat {chat_id}.")
        except Exception as e:
            print(f"Failed to register handlers for {user_id_str}: {e}")

    async def start_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['client'].is_connected():
            return False, "User session is not active. Please re-run /start_login."

        client = client_data['client']
        
        if not client_data['venture_active']:
            client_data['venture_active'] = True
            print(f"User {user_id_str}: Starting venture loop.")
            
            # [FIX] Resolve entity explicitly before sending
            try:
                # This fetches the entity (access hash) from the server if not in cache
                game_bot_entity = await client.get_entity(GAME_BOT_ID)
                await client.send_message(game_bot_entity, VENTURE_COMMAND)
                return True, "Venture automation started. Sent initial `/venture`."
            except ValueError:
                # This happens if the user has NEVER interacted with the bot and it's not in their contacts/dialogs
                client_data['venture_active'] = False
                return False, f"❌ **Error:** I cannot find the Game Bot (ID: {GAME_BOT_ID}).\n\nPlease **manually open the chat** with the game bot, type `/venture`, and then try `/start_loop` again."
            except Exception as e:
                client_data['venture_active'] = False
                return False, f"❌ Error starting loop: {e}"
        
        return False, "Venture automation is already active."

    def stop_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if client_data and client_data['venture_active']:
            client_data['venture_active'] = False
            return True, "Venture automation stopped."
        
        return False, "Venture automation is already inactive."
        
    def is_boss_encounter(self, text):
        return "Boss monster" in text or "Passive:" in text

    async def _parse_battle_report(self, user_id_str, text):
        stats = get_user_stats(user_id_str)
        
        result_match = self.RESULT_PATTERN.search(text)
        result = None
        if result_match:
            result = result_match.group(1).lower()
            if result == 'victory':
                stats['victories'] += 1
            elif result == 'defeat':
                stats['defeats'] += 1
            
        coins_match = self.COINS_PATTERN.search(text)
        gems_match = self.GEMS_PATTERN.search(text)
        
        coins = 0
        gems = 0
        
        if coins_match:
            try:
                coins = int(coins_match.group(1))
            except ValueError:
                pass
        
        if gems_match:
            try:
                gems = int(gems_match.group(1)) 
            except ValueError:
                pass
                
        if coins > 0 or gems > 0 or result:
            stats['coins'] += coins
            stats['gems'] += gems
            stats['last_updated'] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            save_configs() 
            print(f"[{get_user_config(user_id_str)['player_name']}] STATS UPDATED: +{coins} Coins, +{gems} Gems. Result: {result.capitalize() if result else 'N/A'}")
        else:
             print(f"[{get_user_config(user_id_str)['player_name']}] WARNING: Could not find parsable Coins/Gems or Result in battle report.")

    async def _game_router(self, event, user_id_str, player_name):
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        text = event.raw_text
        lower_text = text.lower()
        
        print(f"\n[{player_name}] 【📨】𝐍𝐞𝐰 𝐦𝐞𝐬𝐬𝐚𝐠𝐞")
        
        config = get_user_config(user_id_str)
        boss_raid_only = config.get('boss_raid_only', False)

        # --- Security Check Logic ---
        if "click below to verify within 3 min" in lower_text:
            print(f"[{player_name}] SECURITY ACTION: Verification request detected! Stopping loop.")
            client_data['venture_active'] = False
            await self.main_client.send_message(
                int(user_id_str), 
                f"🚨 **SECURITY ALERT for {player_name}:**\n"
                f"The MythArena bot sent a **Verification Request**.\n"
                f"Automation has been **STOPPED** automatically. Check game chat immediately."
            )
            return
        
        if "timeover, battle terminated" in lower_text:
            print(f"[{player_name}] ACTION: Timeout detected. Restarting venture...")
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

        # --- Action Logic ---
        if "encountered!" in lower_text:
            is_boss = self.is_boss_encounter(text)
            
            if boss_raid_only:
                if not is_boss:
                    print(f"[{player_name}] ACTION: Encountered Normal Monster. **SKIPPING**.")
                    await asyncio.sleep(1) 
                    await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND) 
                    return
                else:
                    print(f"[{player_name}] ACTION: Encountered Boss. Clicking '⚔️ Fight'.")
            else:
                print(f"[{player_name}] ACTION: Encountered Monster. Clicking '⚔️ Fight'.")

            try:
                if event.buttons:
                    fight_button = next((b for row in event.buttons for b in row if b.text == '⚔️ Fight'), None)
                    if fight_button:
                        await event.click(text="⚔️ Fight")
                        await asyncio.sleep(2) 
                        print(f"[{player_name}] Successfully clicked 'Fight'.")
                    else:
                        print(f"[{player_name}] WARNING: Encountered message received, but '⚔️ Fight' button was not found.")
                else:
                    print(f"[{player_name}] WARNING: Encountered message received, but no buttons were found.")

            except Exception as e:
                print(f"[{player_name}] ERROR clicking 'Fight' button: {e}")
        
        elif "BATTLE ARENA" in text:
            print(f"[{player_name}] DEBUG: Battle Arena detected. Calling battle handler...")
            await self._handle_battle_turn(event, text, event.message.reply_markup, player_name)

        elif "result" in lower_text:
            print(f"[{player_name}] ACTION: 'Result' detected. Parsing report and sending {VENTURE_COMMAND}.")
            await self._parse_battle_report(user_id_str, text)
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
        
        print(f"[{player_name}] ━━━━━━━━━━━━━━━━\n")

    async def _handle_battle_turn(self, event, text, buttons, player_name):
        turn_pattern = rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)"
        turn_match = re.search(turn_pattern, text)
        
        if not turn_match:
            return

        character_name = turn_match.group(1).strip()
        char_status_pattern = rf".*?{re.escape(character_name)} \((\d+) / (\d+)\)"
        status_match = re.search(char_status_pattern, text)
        
        if not status_match or not buttons:
            print(f"[{player_name}] WARNING: My turn with {character_name}, but couldn't parse cooldowns or buttons missing.")
            return

        skill_cd = int(status_match.group(1))
        ult_cd = int(status_match.group(2))
        print(f"[{player_name}] ACTION: My turn with {character_name}. (Skill CD: {skill_cd}, Ult CD: {ult_cd})")

        buttons_flat = [b for row in buttons.rows for b in row.buttons]
        
        btn_ultimate = next((b for b in buttons_flat if 'Ultimate' in b.text), None)
        btn_skill = next((b for b in buttons_flat if 'Skill' in b.text), None)
        btn_basic = next((b for b in buttons_flat if 'Basic' in b.text), None)
        
        has_action_buttons = btn_ultimate or btn_skill or btn_basic
        
        await asyncio.sleep(2) 
        
        try:
            if has_action_buttons:
                # --- STAGE 1: ACTION SELECTION ---
                action_clicked = False
                
                if btn_ultimate and ult_cd == 0:
                    print(f"[{player_name}] DECISION: Using Ultimate: {btn_ultimate.text}")
                    await event.click(text=btn_ultimate.text) 
                    action_clicked = True
                    
                elif btn_skill and skill_cd == 0:
                    print(f"[{player_name}] DECISION: Using Skill: {btn_skill.text}")
                    await event.click(text=btn_skill.text)
                    action_clicked = True
                    
                elif btn_basic and not action_clicked:
                    print(f"[{player_name}] DECISION: Using Basic Attack: {btn_basic.text}")
                    await event.click(text=btn_basic.text)
                    action_clicked = True
            
            else:
                # --- STAGE 2: TARGET SELECTION ---
                non_target_buttons = ['ℹ️ Info', '🏃 Run', '⬅️ Back']
                target_button = next((b for b in buttons_flat if b.text not in non_target_buttons), None)
                
                if target_button:
                    print(f"[{player_name}] DECISION: Attacking target: {target_button.text}")
                    await event.click(text=target_button.text)
                else:
                    print(f"[{player_name}] DEBUG: Target Phase: No valid target button found. Waiting for next message.")

        except Exception as e:
            print(f"[{player_name}] FATAL ERROR clicking battle button: {e}. Check button format.")

# ==========================================================
# ===== MAIN BOT HANDLERS =====
# ==========================================================

async def main():
    if BOT_TOKEN == '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y':
        print("\n\n" + "="*50)
        print("Starting Bot with Token...")
        print("="*50 + "\n")

    load_configs()

    print("Connecting to Telegram Bot (Console Mode)...")
    
    bot_client = TelegramClient('bot_console', API_ID, API_HASH)
    await bot_client.start(bot_token=BOT_TOKEN)

    manager = UserSessionManager(bot_client)
    
    for user_id_str, config in USER_CONFIGS.items():
        if config.get('session_path') and os.path.exists(config['session_path']):
            asyncio.create_task(manager.init_user_client(user_id_str, config))

    def is_owner(event):
        return event.sender_id == OWNER_ID

    # --- Config Commands ---

    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_player_name(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        player_name = event.pattern_match.group(1).strip()
        
        config['player_name'] = player_name
        save_configs(force=True)
        
        await safe_reply(event, file=STICKER_GOOD)
        reply = f"✅ **Player Name Set:** `{player_name}`. "
        reply += "\n\n**IMPORTANT:** This name must exactly match your name in the game bot."
        reply += "\nUse `/status` to check your configuration."
        await safe_reply(event, reply)

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat_id(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        try:
            chat_id = int(event.pattern_match.group(1)) 
        except ValueError:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "❌ Invalid Chat ID. Please provide a numeric ID (e.g., `-1001234567890`).")
            return
        
        config['chat_id'] = chat_id
        save_configs(force=True)
        
        await safe_reply(event, file=STICKER_GOOD)
        reply = f"✅ **Target Chat ID Set:** `{chat_id}`.\n"
        reply += "⚠️ **IMPORTANT:** This should be the Chat ID of the game bot itself (`7847266656`) or the group where you play."
        reply += "\n\nUse `/status` to check your configuration."
        await safe_reply(event, reply)

    # ==========================================
    # ===== UPDATE SYSTEM (TEXT ONLY) =====
    # ==========================================

    @bot_client.on(events.NewMessage(pattern='/update'))
    async def update_command(event):
        if not is_owner(event): return

        # 1. Notify user (Text only)
        await safe_reply(event, text="🔄 **Checking for updates from GitHub...**")

        try:
            # 2. Run 'git pull'
            process = subprocess.Popen(
                ['git', 'pull'], 
                stdout=subprocess.PIPE, 
                stderr=subprocess.PIPE
            )
            stdout, stderr = process.communicate()
            
            output = stdout.decode('utf-8').strip()
            error = stderr.decode('utf-8').strip()

            # 3. Analyze result
            if "Already up to date" in output:
                await safe_reply(event, text="✅ **Bot is already up to date.**")
                return
            
            if process.returncode != 0:
                 await safe_reply(event, text=f"❌ **Git Pull Failed:**\n\n`{error}`\n\n_Make sure this folder is a valid Git repository._")
                 return

            # 4. Success message (Text only, matching user format)
            success_msg = (
                f"✅ **Update Found & Pulled!**\n\n"
                f"`{output}`\n\n"
                f"🔄 **Restarting bot to apply changes...**"
            )
            
            await safe_reply(event, text=success_msg)
            
            save_configs(force=True)
            
            # 5. Restart
            await asyncio.sleep(1) 
            os.execl(sys.executable, sys.executable, *sys.argv)

        except Exception as e:
            await safe_reply(event, text=f"❌ **Update Error:** `{e}`")

    # --- ZIP EXPORT HANDLER ---
    @bot_client.on(events.NewMessage(pattern='/sessionexport'))
    async def export_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        if not config['player_name'] and not config['chat_id']:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "❌ Cannot export. Please set your Player Name and Target Chat ID first.")
            return

        # Prepare JSON data
        export_data = {
            'player_name': config.get('player_name'),
            'chat_id': config.get('chat_id')
        }
        json_content = json.dumps(export_data, indent=4)
        
        # Prepare Session File Path
        session_path = config.get('session_path')
        
        # Create ZIP in memory
        zip_buffer = BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            # Add Config JSON
            zip_file.writestr('config.json', json_content)
            
            # Add Session File if it exists
            include_session = False
            if session_path and os.path.exists(session_path):
                # We rename it to generic 'session.session' inside the zip or keep original name
                # Let's keep it generic inside zip for portability
                zip_file.write(session_path, arcname='user_session.session')
                include_session = True
            else:
                include_session = False
        
        zip_buffer.seek(0)
        zip_buffer.name = f"bot_backup_{user_id_str}.zip"
        
        await safe_reply(event, file=STICKER_HACKER)
        msg = "✅ **Full Backup Exported!**\n"
        msg += "📂 This ZIP contains your configuration"
        if include_session:
            msg += " **AND your active Login Session 📁**.\n"
            msg += "⚠️ **KEEP THIS SAFE!** Anyone with this file can access your Telegram account."
        else:
            msg += ", but **NO session file** was found (login required on import)."
            
        await safe_reply(event, msg, file=zip_buffer)

    # --- ZIP IMPORT HANDLER ---
    @bot_client.on(events.NewMessage(pattern='/sessionimport', incoming=True))
    async def import_session(event):
        if not event.is_reply:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "❌ Please **reply** to the exported `.zip` or `.json` file with `/sessionimport`.")
            return

        replied_message = await event.get_reply_message()
        if not replied_message or not replied_message.file:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "❌ The replied message must contain a file.")
            return

        file_ext = replied_message.file.ext
        user_id_str = str(event.sender_id)
        
        await safe_reply(event, text="🔄 **Restoring Backup...**", file=STICKER_LOADING_1)

        try:
            file_bytes = await replied_message.download_media(bytes)
            
            # Case 1: ZIP Import (Config + Session)
            if file_ext == '.zip':
                with zipfile.ZipFile(BytesIO(file_bytes)) as zf:
                    file_list = zf.namelist()
                    
                    # 1. Extract Config
                    if 'config.json' not in file_list:
                        await safe_reply(event, "❌ Invalid ZIP: `config.json` missing.")
                        return
                    
                    config_data = json.loads(zf.read('config.json').decode('utf-8'))
                    
                    # 2. Extract Session (if exists)
                    session_found = False
                    new_session_path = None
                    if 'user_session.session' in file_list:
                        new_session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
                        with open(new_session_path, 'wb') as f:
                            f.write(zf.read('user_session.session'))
                        session_found = True
                    
                    # 3. Apply Config
                    config = get_user_config(user_id_str)
                    config['player_name'] = config_data.get('player_name')
                    config['chat_id'] = config_data.get('chat_id')
                    if session_found:
                        config['session_path'] = new_session_path
                    
                    save_configs(force=True)
                    
                    await safe_reply(event, file=STICKER_GOOD)
                    msg = f"🎉 **Import Successful!**\nName: `{config['player_name']}`\nChat: `{config['chat_id']}`\n"
                    
                    if session_found:
                        # Attempt to connect immediately
                        client = await manager.init_user_client(user_id_str, config)
                        if client:
                            msg += "\n✅ **Session Restored & Connected!** No login needed. You can start the loop now."
                        else:
                            msg += "\n⚠️ Session file imported but failed to connect. You may need to `/start_login`."
                    else:
                        msg += "\n⚠️ No session file in ZIP. Please `/start_login`."
                        
                    await safe_reply(event, msg)

            # Case 2: Legacy JSON Import
            elif file_ext == '.json':
                import_data = json.loads(file_bytes.decode('utf-8'))
                config = get_user_config(user_id_str)
                config['player_name'] = import_data.get('player_name')
                config['chat_id'] = import_data.get('chat_id')
                save_configs(force=True)
                
                await safe_reply(event, file=STICKER_GOOD)
                await safe_reply(event, "✅ **Config Imported!** (No session file found). Please `/start_login`.")
            
            else:
                await safe_reply(event, file=STICKER_WRONG)
                await safe_reply(event, "❌ Unsupported file format. Please upload a `.zip` or `.json`.")

        except Exception as e:
            print(f"Error during import: {e}")
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, f"❌ Critical Error during import: {e}")

    @bot_client.on(events.NewMessage(pattern='/start_login'))
    async def start_login(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
        config['session_path'] = session_path
        
        if os.path.exists(session_path):
            await safe_reply(event, text="✅ **Session Found!** Attempting to connect...", file=STICKER_LOADING_1)
            
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await safe_reply(event, file=STICKER_GOOD)
                await safe_reply(event, "🎉 **Login Successful!** You are now ready to start the venture loop.")
                USER_STATES.pop(user_id_str, None) 
            else:
                if os.path.exists(session_path):
                    os.remove(session_path)
                    print(f"Deleted corrupted session file for {user_id_str}.")
                
                USER_STATES[user_id_str] = {'state': 'waiting_phone'}
                await safe_reply(event, file=STICKER_WRONG)
                await safe_reply(event, "❌ Session failed to connect. Please provide your **phone number** (e.g., `+14445556666`) to log in again.")
            return

        USER_STATES[user_id_str] = {'state': 'waiting_phone'}
        await safe_reply(event, text="⚠️ **New Login:** Please provide your **phone number** (e.g., `+14445556666`).", file=STICKER_LOADING_1)

    @bot_client.on(events.NewMessage(pattern='/status'))
    async def check_status(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        session_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['client'].is_connected()
        venture_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['venture_active']
        boss_raid_only = config.get('boss_raid_only', False)
        
        status_text = f"**User Configuration Status**\n"
        status_text += f"━━━━━━━━━━━━━━━━ \n"
        status_text += f"**Player Name:** `{config['player_name'] or '❌ Not Set'}`\n"
        status_text += f"**Target Chat ID:** `{config['chat_id'] or '❌ Not Set'}`\n"
        status_text += f"**Session File:** `{config['session_path'] or '❌ Not Logged In'}`\n"
        status_text += f"**Session Active:** {'✅ Yes' if session_active else '❌ No'}\n"
        status_text += f"**Venture Loop:** {'✅ Running' if venture_active else '❌ Stopped'}\n"
        status_text += f"**Boss Raid Mode:** {'✅ ON' if boss_raid_only else '❌ OFF'} (`/boss_mode`)\n" 
        
        if not is_fully_configured(config) or not session_active:
             status_text += "\n\n**Next Steps:**\n"
             if not config['player_name'] or not config['chat_id']:
                 status_text += "1. Use `/set_name <Your Player Name>` and `/set_chat <Chat ID>` to configure.\n"
             if not session_active:
                 status_text += "2. Use `/start_login` to log into your account."
        
        await safe_reply(event, status_text)
        
    @bot_client.on(events.NewMessage(pattern='/delete_session'))
    async def delete_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_path = config.get('session_path')
        
        if user_id_str in manager.active_clients:
            try:
                await manager.active_clients[user_id_str]['client'].disconnect()
            except:
                pass
            del manager.active_clients[user_id_str]
        
        if session_path and os.path.exists(session_path):
            os.remove(session_path)
            config['session_path'] = None
            save_configs(force=True)
            await safe_reply(event, file=STICKER_GAME_OVER)
            await safe_reply(event, "🗑️ **Session Deleted.** Your account is now logged out. Use `/start_login` to log in again.")
        else:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "No active session file found to delete.")

    @bot_client.on(events.NewMessage(pattern='/boss_mode'))
    async def boss_mode_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        is_on = config.get('boss_raid_only', False)
        
        status_emoji = '✅ ON' if is_on else '❌ OFF'
        data_payload = b'toggle_boss_raid' 
        
        await safe_reply(event, 
            f"**Current Boss Raid Only Mode:** {status_emoji}\n\n"
            f"When **{status_emoji}**, the bot will ONLY engage monsters that appear to be bosses. All normal encounters will be skipped.",
            buttons=[
                Button.inline(f"Toggle to {'OFF' if is_on else 'ON'}", data=data_payload)
            ]
        )

    @bot_client.on(events.CallbackQuery(data=b'toggle_boss_raid'))
    async def toggle_boss_raid_callback(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        new_state = not config.get('boss_raid_only', False)
        config['boss_raid_only'] = new_state
        save_configs(force=True) 
        
        status_emoji = '✅ ON' if new_state else '❌ OFF'
        
        try:
            await event.edit(
                f"**Current Boss Raid Only Mode:** {status_emoji}\n\n"
                f"When **{status_emoji}**, the bot will ONLY engage monsters that appear to be bosses.",
                buttons=[
                    Button.inline(f"Toggle to {'OFF' if new_state else 'ON'}", data=b'toggle_boss_raid')
                ]
            )
        except errors.MessageNotModifiedError:
            pass
        await event.answer(f"Boss Raid Mode set to {status_emoji}")
    
    # --- Login Handler ---

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and e.raw_text[0] != '/'))
    async def login_input_handler(event):
        user_id_str = str(event.sender_id)
        user_state = USER_STATES.get(user_id_str)
        if not user_state:
            return 

        current_state = user_state['state']
        user_input = event.raw_text.strip()
        
        try:
            if current_state == 'waiting_phone':
                await safe_reply(event, text="Processing phone number...", file=STICKER_LOADING_1)
                session_path = get_user_config(user_id_str)['session_path']
                
                temp_client = TelegramClient(session_path, API_ID, API_HASH)
                await temp_client.connect()
                
                code_sent_obj = await temp_client.send_code_request(user_input)
                hash_string = code_sent_obj.phone_code_hash

                user_state['client_context'] = {'client': temp_client, 'phone': user_input, 'code_hash': hash_string}
                user_state['state'] = 'waiting_code'
                await safe_reply(event, "✅ Code sent! Please enter the **OTP code** you received in Telegram.")

            elif current_state == 'waiting_code':
                await safe_reply(event, text="Processing OTP code...", file=STICKER_LOADING_2)
                context = user_state['client_context']
                clean_input = user_input.replace(' ', '')
                
                try:
                    await context['client'].sign_in(context['phone'], clean_input, phone_code_hash=context['code_hash'])
                    
                    config = get_user_config(user_id_str)
                    config['session_path'] = context['client'].session.filename
                    save_configs(force=True) 
                    
                    await context['client'].disconnect()
                    await asyncio.sleep(2) 
                    
                    permanent_client = await manager.init_user_client(user_id_str, config)
                    
                    if permanent_client:
                        USER_STATES.pop(user_id_str) 
                        await safe_reply(event, file=STICKER_GOOD)
                        await safe_reply(event, "🎉 **Login Successful!** Your session is now saved and active. You can now use `/start_venture_loop`.")
                    else:
                        USER_STATES.pop(user_id_str) 
                        await safe_reply(event, file=STICKER_WRONG)
                        await safe_reply(event, "❌ **Login Partial Failure:** Credentials saved, but failed to establish continuous connection. Please try `/start_login` again.")

                except Exception as e:
                    if 'client' in context and context['client'].is_connected():
                         await context['client'].disconnect()
                    await safe_reply(event, file=STICKER_WRONG)
                    await safe_reply(event, f"❌ **Login Error:** {e}\n\nIf you use **Two-Factor Authentication**, please **disable it** to log in with this script. Please restart the login with `/start_login`.")

        except Exception as e:
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, f"An unexpected error occurred during login: {e}\nPlease try restarting the login with `/start_login`.")
            USER_STATES.pop(user_id_str, None) 
            
    # --- Loop Control ---

    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_loop_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        if not is_fully_configured(config):
            await safe_reply(event, file=STICKER_WRONG)
            await safe_reply(event, "❌ **Configuration Required.** Ensure your player name and chat ID are set, and you are logged in with `/start_login`.")
            return

        if user_id_str not in manager.active_clients or not manager.active_clients[user_id_str]['client'].is_connected():
            await safe_reply(event, text="Attempting to connect your session...", file=STICKER_LOADING_1)
            client = await manager.init_user_client(user_id_str, config)
            if not client:
                 await safe_reply(event, file=STICKER_WRONG)
                 await safe_reply(event, "❌ Could not connect your session. Please try `/start_login` again.")
                 return

        started, message = await manager.start_venture_loop(user_id_str)
        if started:
            await safe_reply(event, file=STICKER_GOOD)
        await safe_reply(event, message)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_loop_command(event):
        user_id_str = str(event.sender_id)
        stopped, message = manager.stop_venture_loop(user_id_str)
        await safe_reply(event, file=STICKER_GAME_OVER)
        await safe_reply(event, message)
    
    @bot_client.on(events.NewMessage(pattern='/status_of_all', func=is_owner))
    async def status_of_all_command(event):
        if not USER_CONFIGS:
            await safe_reply(event, "❌ No users configured yet.")
            return

        report = " 📊 All User Status Report\n"
        
        for user_id_str, config in USER_CONFIGS.items():
            user_id = int(user_id_str)
            
            session_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['client'].is_connected()
            venture_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['venture_active']
            boss_raid_only = config.get('boss_raid_only', False)

            report += f"\n━━━━━ User ID: `{user_id}` ━━━━━\n"
            report += f"**Name:** `{config['player_name'] or 'N/A'}`\n"
            report += f"**Chat ID:** `{config['chat_id'] or 'N/A'}`\n"
            report += f"**Login Status:** {'✅ Logged In' if session_active else '❌ Logged Out'}\n"
            report += f"**Venture Loop:** {'🏃 Running' if venture_active else '🛑 Stopped'}\n"
            report += f"**Boss Mode:** {'⚔️ ON' if boss_raid_only else '😴 OFF'}\n"
            
        await safe_reply(event, report)

    # --- Loot Handlers ---

    async def get_loots_report_buttons(user_id_str):
        stats = get_user_stats(user_id_str)
        config = get_user_config(user_id_str)
        name = config['player_name'] or "Player"
        
        report = f"💰 {name}'s Accumulated Loot\n"
        report += "━━━━━━━━━━━━━━━━\n"
        report += f"**Player Name:** `{name}`\n"
        report += f"**Victories:** `{stats['victories']}`\n"
        report += f"**Defeats:** `{stats['defeats']}`\n"
        report += f"**Total Coins:** `{stats['coins']}`\n"
        report += f"**Total Gems:** `{stats['gems']}`\n"
        report += "━━━━━━━━━━━━━━━━\n"
        
        last_updated = stats['last_updated']
        if last_updated:
            report += f"Last update: {last_updated}"
        else:
            report += "No battle reports parsed yet. Start your loop!"
            
        buttons = [
            [Button.inline("🌀 Refresh", data=b'refresh_loots')],
            [Button.inline("🔃 Reset Loot", data=b'reset_loots_confirm')]
        ]
        return report, buttons

    @bot_client.on(events.NewMessage(pattern='/loots'))
    async def loots_command(event):
        user_id_str = str(event.sender_id)
        report, buttons = await get_loots_report_buttons(user_id_str)
        await safe_reply(event, file=STICKER_GEMS)
        await safe_reply(event, report, buttons=buttons)

    @bot_client.on(events.CallbackQuery(data=b'refresh_loots'))
    async def refresh_loots_callback(event):
        user_id_str = str(event.sender_id)
        report, buttons = await get_loots_report_buttons(user_id_str)
        try:
            await event.edit(report, buttons=buttons)
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Loot report refreshed.")

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_confirm'))
    async def reset_loots_confirm_callback(event):
        try:
            await event.edit(
                "⚠️ **Are you sure you want to reset ALL accumulated loot stats?** This cannot be undone.",
                buttons=[
                    Button.inline("❌ Cancel", data=b'reset_loots_cancel'),
                    Button.inline("✅ Confirm Reset", data=b'reset_loots_execute')
                ]
            )
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Confirmation required to reset stats.")

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_cancel'))
    async def reset_loots_cancel_callback(event):
        user_id_str = str(event.sender_id)
        report, buttons = await get_loots_report_buttons(user_id_str)
        try:
            await event.edit(report, buttons=buttons)
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Loot reset cancelled.")

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_execute'))
    async def reset_loots_execute_callback(event):
        user_id_str = str(event.sender_id)
        
        USER_STATS[user_id_str] = {
            'coins': 0, 'gems': 0, 'victories': 0, 'defeats': 0,
            'last_updated': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") 
        }
        save_configs(force=True) 
        
        report, buttons = await get_loots_report_buttons(user_id_str)
        try:
            await event.edit(report, buttons=buttons)
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Loot statistics have been reset to zero.")

    # ==========================================
    # ===== LOGGING COMMANDS =====
    # ==========================================
    # --- STICKER ID GRABBER ---
    @bot_client.on(events.NewMessage(func=lambda e: e.sticker))
    async def get_sticker_id(event):
        # Only allow the owner to use this
        if not is_owner(event): return

        file_id = event.file.id
        
        # Use a monospaced code block so it's easy to copy
        await safe_reply(event, f"🆔🪼 **Sticker ID:**\n`{file_id}`")
        
        # Print to console as well
        print(f"Sticker ID detected: {file_id}")
        
    @bot_client.on(events.NewMessage(pattern='/log'))
    async def log_command(event):
        if not is_owner(event): return 
        
        logs = get_log_tail(20)
        message = f"**📜 System Logs (Last 20 lines):**\n\n```{logs}```"
        
        if len(message) > 4000: message = message[:4000] + "...(truncated)"
        
        await safe_reply(event, file=STICKER_HACKER)
        await safe_reply(event, message, buttons=build_log_keyboard())

    @bot_client.on(events.CallbackQuery(data=b'log_refresh'))
    async def log_refresh_callback(event):
        logs = get_log_tail(20)
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        message = f"**📜 System Logs (Last 20 lines) - {timestamp}:**\n\n```{logs}```"
        
        if len(message) > 4000: message = message[:4000] + "..."
        
        try:
            await event.edit(message, buttons=build_log_keyboard(is_error_view=False))
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Logs refreshed.")

    @bot_client.on(events.CallbackQuery(data=b'log_filter_error'))
    async def log_error_callback(event):
        logs = get_log_tail(20, filter_term="error")
        if not logs or len(logs) < 5:
            logs = get_log_tail(20, filter_term="traceback")
            
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        message = f"**⚠️ Error/Traceback Logs (Last 20) - {timestamp}:**\n\n```{logs}```"
        
        if len(message) > 4000: message = message[:4000] + "..."
        
        try:
            await event.edit(message, buttons=build_log_keyboard(is_error_view=True))
        except errors.MessageNotModifiedError:
            pass
        await event.answer("Filtered for errors.")

    @bot_client.on(events.CallbackQuery(data=b'log_download'))
    async def log_download_callback(event):
        if not os.path.exists(LOG_FILE):
            await event.answer("Log file does not exist!", alert=True)
            return
            
        await event.answer("Uploading log file...")
        await event.client.send_file(
            event.chat_id, 
            LOG_FILE, 
            caption=f"🗂 **Full System Log**\n📅 {datetime.datetime.now()}",
            reply_to=event.message_id
        )

    @bot_client.on(events.CallbackQuery(data=b'log_clear_confirm'))
    async def log_clear_confirm(event):
        try:
            await event.edit(
                "⚠️ **Are you sure you want to delete the log file?**\nThis cannot be undone.",
                buttons=[
                    [Button.inline("❌ Cancel", data=b'log_refresh')],
                    [Button.inline("✅ Yes, Delete", data=b'log_clear_execute')]
                ]
            )
        except errors.MessageNotModifiedError:
            pass

    @bot_client.on(events.CallbackQuery(data=b'log_clear_execute'))
    async def log_clear_execute(event):
        try:
            if isinstance(sys.stdout, DualLogger):
                sys.stdout.clear()
            else:
                open(LOG_FILE, 'w').close()
            
            try:
                await event.edit(
                    "**🗑️ Logs have been cleared.**\nStarting fresh...",
                    buttons=build_log_keyboard()
                )
            except errors.MessageNotModifiedError:
                pass
        except Exception as e:
            try:
                await event.edit(f"❌ Error clearing logs: {e}", buttons=build_log_keyboard())
            except errors.MessageNotModifiedError:
                pass

    print("Client started. Use the commands in a private chat with the bot to begin.")
    
    await bot_client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
