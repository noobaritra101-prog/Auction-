from telethon import TelegramClient, events, Button
from telethon.errors import MessageNotModifiedError
import asyncio
import re
import os
import sys
import shelve
import json
from io import BytesIO 
import datetime 
import time 
from collections import deque

# ==========================================================
# ===== CONFIG - MUST BE EDITED BEFORE RUNNING! =====
# ==========================================================
API_ID = 1747534
API_HASH = '5a2684512006853f2e48aca9652d83ea'
BOT_TOKEN = '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y'
OWNER_ID = 5716292610 
GAME_BOT_ID = 7847266656 
VENTURE_COMMAND = '/venture'
SESSION_DIR = 'user_sessions'

# Ensure session directory exists
os.makedirs(SESSION_DIR, exist_ok=True)

# File Paths
CONFIG_FILE = os.path.join(SESSION_DIR, 'configs.db')
STATS_FILE = os.path.join(SESSION_DIR, 'stats.db')
LOG_FILE = 'bot_logs.txt'

# In-Memory Storage
USER_STATES = {}
USER_CONFIGS = {} 
USER_STATS = {}

# Persistence Throttling
SAVE_INTERVAL_SECONDS = 30  
last_save_time = 0

# ===== GLOBAL STATE =====
GLOBAL_STATE = {
    'paused': False,
    'last_response_time': 0.0, # Seconds
    'start_time': time.time()
}

# ========================================
# ===== LOGGING SYSTEM =====
# ========================================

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
# ===== Persistence and Utility Functions =====
# ==========================================================

def load_configs():
    """Loads user configurations and stats from persistent files."""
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
    """
    Saves current user configurations and stats to persistent files.
    Only saves if 'force' is True or if the time interval has passed.
    """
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
    """Retrieves config, or initializes a new entry if none exists."""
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
    """Retrieves stats, or initializes a new entry."""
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
    """Checks if a user has all required settings and a session."""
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
# ===== CORE BOT LOGIC (Handles Game State per User) =====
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

        if user_id_str in self.active_clients:
            client_data = self.active_clients[user_id_str]
            if client_data['client'].is_connected():
                print(f"User {user_id_str} client is already connected.")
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
                    await asyncio.sleep(2) 
                    if user_client.is_connected():
                        self.register_game_handlers(user_client, user_id_str)
                        
                        self.active_clients[user_id_str] = {
                            'client': user_client,
                            'active': True,
                            'venture_active': False 
                        }
                        print(f"User {user_id_str} client re-initialized and connected on attempt {attempt}.")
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
        chat_id = get_user_config(user_id_str)['chat_id']
        
        async def handle_game_message(event):
            await self._game_router(event, user_id_str, player_name)

        user_client.add_event_handler(handle_game_message, events.NewMessage(from_users=GAME_BOT_ID, chats=chat_id))
        user_client.add_event_handler(handle_game_message, events.MessageEdited(from_users=GAME_BOT_ID, chats=chat_id))
        
        print(f"Game handlers registered for user {user_id_str} in chat {chat_id}.")

    async def start_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['client'].is_connected():
            return False, "User session is not active. Please re-run /start_login."

        client = client_data['client']
        
        if not client_data['venture_active']:
            client_data['venture_active'] = True
            print(f"User {user_id_str}: Starting venture loop.")
            
            await client.send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return True, "Venture automation started. Sent initial `/venture`."
        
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
            try: coins = int(coins_match.group(1))
            except: pass
        
        if gems_match:
            try: gems = int(gems_match.group(1)) 
            except: pass
                
        if coins > 0 or gems > 0 or result:
            stats['coins'] += coins
            stats['gems'] += gems
            stats['last_updated'] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            save_configs() 
            print(f"[{get_user_config(user_id_str)['player_name']}] STATS UPDATED: +{coins} Coins, +{gems} Gems. Result: {result}")

    # ===== ROUTER WITH PAUSE CHECK & RESPONSE TIMING =====
    async def _game_router(self, event, user_id_str, player_name):
        # 1. Check Global Pause
        if GLOBAL_STATE['paused']:
            return

        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        # 2. Start Timer
        process_start = time.time()

        text = event.raw_text
        lower_text = text.lower()
        
        print(f"\n[{player_name}] ===== NEW BOT MESSAGE RECEIVED =====")
        
        config = get_user_config(user_id_str)
        boss_raid_only = config.get('boss_raid_only', False)

        # --- Security Check ---
        if "click below to verify within 3 min" in lower_text:
            print(f"[{player_name}] SECURITY ACTION: Verification request detected! Stopping loop.")
            client_data['venture_active'] = False
            await self.main_client.send_message(
                int(user_id_str), 
                f"🚨 **SECURITY ALERT for {player_name}:**\nVerification detected. Automation STOPPED."
            )
            return
        
        if "🎄 You found an" in text:
            print(f"[{player_name}] EVENT: Christmas gift found. Sending /venture silently.")
            await asyncio.sleep(1)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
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
        
        print(f"[{player_name}] ====================================\n")
        
        # 3. End Timer
        GLOBAL_STATE['last_response_time'] = round(time.time() - process_start, 3)

    async def _handle_battle_turn(self, event, text, buttons, player_name):
        turn_pattern = rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)"
        turn_match = re.search(turn_pattern, text)
        
        if not turn_match: return

        character_name = turn_match.group(1).strip()
        char_status_pattern = rf".*?{re.escape(character_name)} \((\d+) / (\d+)\)"
        status_match = re.search(char_status_pattern, text)
        
        if not status_match or not buttons:
            return

        skill_cd = int(status_match.group(1))
        ult_cd = int(status_match.group(2))
        
        buttons_flat = [b for row in buttons.rows for b in row.buttons]
        
        btn_ultimate = next((b for b in buttons_flat if 'Ultimate' in b.text), None)
        btn_skill = next((b for b in buttons_flat if 'Skill' in b.text), None)
        btn_basic = next((b for b in buttons_flat if 'Basic' in b.text), None)
        
        has_action_buttons = btn_ultimate or btn_skill or btn_basic
        
        await asyncio.sleep(2) 
        
        try:
            if has_action_buttons:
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
            else:
                non_target_buttons = ['ℹ️ Info', '🏃 Run', '⬅️ Back']
                target_button = next((b for b in buttons_flat if b.text not in non_target_buttons), None)
                if target_button:
                    print(f"[{player_name}] DECISION: Attacking target: {target_button.text}")
                    await event.click(text=target_button.text)
        except Exception as e:
            print(f"[{player_name}] FATAL ERROR clicking battle button: {e}")

# ==========================================================
# ===== MAIN BOT HANDLERS =====
# ==========================================================

async def main():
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

    # ==========================================================
    # ===== NEW ADMIN PANEL & POWER COMMANDS =====
    # ==========================================================

    def get_uptime():
        delta = datetime.timedelta(seconds=int(time.time() - GLOBAL_STATE['start_time']))
        return str(delta)

    async def get_telegram_ping(client):
        """
        FIXED: Uses get_me() instead of send_message to avoid UserIsBotError.
        """
        start = time.time()
        await client.get_me() 
        end = time.time()
        return round((end - start) * 1000, 2) 

    @bot_client.on(events.NewMessage(pattern='/panel', func=is_owner))
    async def admin_panel(event):
        await show_panel_home(event)

    async def show_panel_home(event, edit=False):
        ping = await get_telegram_ping(event.client)
        uptime = get_uptime()
        active_count = sum(1 for c in manager.active_clients.values() if c['client'].is_connected())
        total_users = len(USER_CONFIGS)
        resp_time = GLOBAL_STATE['last_response_time']
        
        status_icon = "🔴 PAUSED" if GLOBAL_STATE['paused'] else "🟢 ACTIVE"
        
        text = (
            f"🎛 **MYTHARENA CONTROL PANEL**\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"**Status:** {status_icon}\n"
            f"**Uptime:** `{uptime}`\n"
            f"**API Latency:** `{ping} ms`\n"
            f"**Response Latency:** `{resp_time}s`\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"**Active Sessions:** `{active_count} / {total_users}`\n"
        )

        buttons = [
            [
                Button.inline("👥 Manage Users", data=b'panel_users'),
                Button.inline("⚡ Power Options", data=b'panel_power')
            ],
            [
                Button.inline("🔄 Refresh Stats", data=b'panel_refresh'),
                Button.inline("❌ Close", data=b'panel_close')
            ]
        ]

        if edit:
            try:
                await event.edit(text, buttons=buttons)
            except MessageNotModifiedError:
                await event.answer("Stats are up to date.", alert=False)
        else:
            await event.reply(text, buttons=buttons)

    # --- Callbacks for Panel Navigation ---

    @bot_client.on(events.CallbackQuery(pattern=b'panel_refresh'))
    async def panel_refresh_cb(event):
        await show_panel_home(event, edit=True)

    @bot_client.on(events.CallbackQuery(pattern=b'panel_close'))
    async def panel_close_cb(event):
        await event.delete()

    # --- Power Options ---

    @bot_client.on(events.CallbackQuery(pattern=b'panel_power'))
    async def panel_power_cb(event):
        pause_text = "▶️ Resume Bot" if GLOBAL_STATE['paused'] else "⏸ Pause Bot"
        
        text = "⚡ **Power & Maintenance**\nChoose an action:"
        
        buttons = [
            [Button.inline(pause_text, data=b'panel_toggle_pause')],
            [Button.inline("🔁 Restart Process", data=b'panel_restart')],
            [Button.inline("💀 Shutdown", data=b'panel_shutdown')],
            [Button.inline("🔙 Back", data=b'panel_refresh')]
        ]
        await event.edit(text, buttons=buttons)

    @bot_client.on(events.CallbackQuery(pattern=b'panel_toggle_pause'))
    async def panel_toggle_pause_cb(event):
        GLOBAL_STATE['paused'] = not GLOBAL_STATE['paused']
        state_text = "PAUSED" if GLOBAL_STATE['paused'] else "RESUMED"
        await event.answer(f"Bot operations {state_text}!", alert=True)
        await panel_power_cb(event)

    @bot_client.on(events.CallbackQuery(pattern=b'panel_restart'))
    async def panel_restart_cb(event):
        await event.edit("🔄 **Restarting...**\nPlease wait 5-10 seconds.")
        save_configs(force=True)
        os.execl(sys.executable, sys.executable, *sys.argv)

    @bot_client.on(events.CallbackQuery(pattern=b'panel_shutdown'))
    async def panel_shutdown_cb(event):
        await event.edit("💀 **Shutting down...**\nGoodbye.")
        save_configs(force=True)
        sys.exit()

    # --- User Management (Loot & Forceout) ---

    @bot_client.on(events.CallbackQuery(pattern=b'panel_users'))
    async def panel_users_cb(event):
        if not USER_CONFIGS:
            await event.answer("No users configured.", alert=True)
            return

        buttons = []
        for uid_str, config in USER_CONFIGS.items():
            name = config.get('player_name', 'Unknown')
            is_active = uid_str in manager.active_clients
            icon = "🟢" if is_active else "⚪️"
            buttons.append([Button.inline(f"{icon} {name}", data=f'p_user_{uid_str}'.encode())])
        
        buttons.append([Button.inline("🔙 Back", data=b'panel_refresh')])
        await event.edit("👥 **User Management**\nSelect a user to view details:", buttons=buttons)

    @bot_client.on(events.CallbackQuery(pattern=r'p_user_(\d+)'))
    async def panel_user_details_cb(event):
        target_id = event.pattern_match.group(1).decode()
        config = get_user_config(target_id)
        stats = get_user_stats(target_id)
        name = config.get('player_name', 'Unknown')
        
        text = (
            f"👤 **User: {name}** (`{target_id}`)\n"
            f"━━━━━━━━━━━━━━\n"
            f"💰 **Coins:** {stats['coins']}\n"
            f"💎 **Gems:** {stats['gems']}\n"
            f"⚔️ **W/L:** {stats['victories']} / {stats['defeats']}\n"
            f"🔄 **Last Update:** {stats['last_updated'] or 'Never'}\n"
        )
        
        buttons = [
            [Button.inline("🚪 Force Logout (Kick)", data=f'p_kick_{target_id}'.encode())],
            [Button.inline("🔙 Back to Users", data=b'panel_users')]
        ]
        await event.edit(text, buttons=buttons)

    @bot_client.on(events.CallbackQuery(pattern=r'p_kick_(\d+)'))
    async def panel_kick_cb(event):
        target_id = event.pattern_match.group(1).decode()
        config = get_user_config(target_id)
        name = config.get('player_name', 'Unknown')
        
        buttons = [
            [Button.inline("✅ Yes, Delete Session", data=f'p_kick_confirm_{target_id}'.encode())],
            [Button.inline("❌ Cancel", data=f'p_user_{target_id}'.encode())]
        ]
        await event.edit(f"⚠️ **Confirm Forceout?**\n\nAre you sure you want to kick **{name}**?\nThis will stop their loop and delete their session file.", buttons=buttons)

    @bot_client.on(events.CallbackQuery(pattern=r'p_kick_confirm_(\d+)'))
    async def panel_kick_confirm_cb(event):
        target_id = event.pattern_match.group(1).decode()
        
        if target_id in manager.active_clients:
            try:
                await manager.active_clients[target_id]['client'].disconnect()
            except: pass
            del manager.active_clients[target_id]
        
        config = get_user_config(target_id)
        session_path = config.get('session_path')
        if session_path and os.path.exists(session_path):
            os.remove(session_path)
            
        config['session_path'] = None
        save_configs(force=True)
        
        await event.answer(f"User {target_id} has been forced out.", alert=True)
        await panel_users_cb(event)

    # ==========================================================
    # ===== STANDARD CONFIG COMMANDS =====
    # ==========================================================

    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_player_name(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        player_name = event.pattern_match.group(1).strip()
        config['player_name'] = player_name
        save_configs(force=True) 
        await event.reply(f"✅ **Player Name Set:** `{player_name}`.")

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat_id(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        try:
            chat_id = int(event.pattern_match.group(1)) 
            config['chat_id'] = chat_id
            save_configs(force=True)
            await event.reply(f"✅ **Target Chat ID Set:** `{chat_id}`.")
        except ValueError:
            await event.reply("❌ Invalid Chat ID.")

    @bot_client.on(events.NewMessage(pattern='/start_login'))
    async def start_login(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
        config['session_path'] = session_path
        
        if os.path.exists(session_path):
            await event.reply("✅ **Session Found!** Attempting to connect...")
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await event.reply("🎉 **Login Successful!** Ready for loop.")
                USER_STATES.pop(user_id_str, None) 
            else:
                os.remove(session_path)
                USER_STATES[user_id_str] = {'state': 'waiting_phone'}
                await event.reply("❌ Session failed. Enter phone number (e.g. `+12223334444`):")
            return

        USER_STATES[user_id_str] = {'state': 'waiting_phone'}
        await event.reply("⚠️ **New Login:** Enter phone number (e.g. `+12223334444`):")

    @bot_client.on(events.NewMessage(pattern='/status'))
    async def check_status(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['client'].is_connected()
        venture_active = user_id_str in manager.active_clients and manager.active_clients[user_id_str]['venture_active']
        boss_raid_only = config.get('boss_raid_only', False)
        
        status_text = (
            f"**User Configuration Status**\n━━━━━━━━━━━━━━━━ \n"
            f"**Player Name:** `{config['player_name'] or '❌ Not Set'}`\n"
            f"**Target Chat:** `{config['chat_id'] or '❌ Not Set'}`\n"
            f"**Session:** {'✅ Active' if session_active else '❌ Inactive'}\n"
            f"**Venture Loop:** {'✅ Running' if venture_active else '❌ Stopped'}\n"
            f"**Boss Mode:** {'✅ ON' if boss_raid_only else '❌ OFF'}\n"
        )
        await event.reply(status_text)
        
    @bot_client.on(events.NewMessage(pattern='/delete_session'))
    async def delete_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_path = config.get('session_path')
        
        if user_id_str in manager.active_clients:
            try: await manager.active_clients[user_id_str]['client'].disconnect()
            except: pass
            del manager.active_clients[user_id_str]
        
        if session_path and os.path.exists(session_path):
            os.remove(session_path)
            config['session_path'] = None
            save_configs(force=True)
            await event.reply("🗑️ **Session Deleted.**")
        else:
            await event.reply("No session file found.")

    @bot_client.on(events.NewMessage(pattern='/boss_mode'))
    async def boss_mode_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        is_on = config.get('boss_raid_only', False)
        status = '✅ ON' if is_on else '❌ OFF'
        
        await event.reply(
            f"**Boss Raid Only:** {status}\nIf ON, skips normal monsters.",
            buttons=[Button.inline(f"Toggle to {'OFF' if is_on else 'ON'}", data=b'toggle_boss_raid')]
        )

    @bot_client.on(events.CallbackQuery(data=b'toggle_boss_raid'))
    async def toggle_boss_raid_callback(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        new_state = not config.get('boss_raid_only', False)
        config['boss_raid_only'] = new_state
        save_configs(force=True)
        status = '✅ ON' if new_state else '❌ OFF'
        await event.edit(
            f"**Boss Raid Only:** {status}\nIf ON, skips normal monsters.",
            buttons=[Button.inline(f"Toggle to {'OFF' if new_state else 'ON'}", data=b'toggle_boss_raid')]
        )

    # --- Login Interaction ---
    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and e.raw_text[0] != '/'))
    async def login_input_handler(event):
        user_id_str = str(event.sender_id)
        user_state = USER_STATES.get(user_id_str)
        if not user_state: return 

        current_state = user_state['state']
        user_input = event.raw_text.strip()
        
        try:
            if current_state == 'waiting_phone':
                await event.reply("Processing phone number...")
                session_path = get_user_config(user_id_str)['session_path']
                temp_client = TelegramClient(session_path, API_ID, API_HASH)
                await temp_client.connect()
                
                code_sent_obj = await temp_client.send_code_request(user_input)
                user_state['client_context'] = {
                    'client': temp_client, 'phone': user_input, 'code_hash': code_sent_obj.phone_code_hash
                }
                user_state['state'] = 'waiting_code'
                await event.reply("✅ Code sent! Enter the OTP code:")

            elif current_state == 'waiting_code':
                await event.reply("Processing OTP...")
                context = user_state['client_context']
                try:
                    await context['client'].sign_in(context['phone'], user_input.replace(' ', ''), phone_code_hash=context['code_hash'])
                    config = get_user_config(user_id_str)
                    config['session_path'] = context['client'].session.filename
                    save_configs(force=True) 
                    await context['client'].disconnect()
                    await asyncio.sleep(2) 
                    
                    if await manager.init_user_client(user_id_str, config):
                        USER_STATES.pop(user_id_str) 
                        await event.reply("🎉 **Login Successful!**")
                    else:
                        USER_STATES.pop(user_id_str) 
                        await event.reply("❌ Saved credentials but failed to connect.")
                except Exception as e:
                    if 'client' in context: await context['client'].disconnect()
                    await event.reply(f"❌ **Login Error:** {e}\nRestart with `/start_login`.")

        except Exception as e:
            await event.reply(f"Error: {e}")
            USER_STATES.pop(user_id_str, None) 
            
    # --- Loop Controls ---
    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_loop_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        if not is_fully_configured(config):
            await event.reply("❌ Config missing. Set Name, Chat ID & Login first.")
            return

        if user_id_str not in manager.active_clients:
            await event.reply("Connecting session...")
            if not await manager.init_user_client(user_id_str, config):
                 await event.reply("❌ Could not connect session.")
                 return

        started, message = await manager.start_venture_loop(user_id_str)
        await event.reply(message)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_loop_command(event):
        user_id_str = str(event.sender_id)
        stopped, message = manager.stop_venture_loop(user_id_str)
        await event.reply(message)
    
    # --- Loot Reports ---
    async def get_loots_report_buttons(user_id_str):
        stats = get_user_stats(user_id_str)
        config = get_user_config(user_id_str)
        name = config['player_name'] or "Player"
        
        report = (
            f"💰 {name}'s Loot\n━━━━━━━━━━━━━━━━ \n"
            f"**Victories:** `{stats['victories']}` | **Defeats:** `{stats['defeats']}`\n"
            f"**Coins:** `{stats['coins']}`\n**Gems:** `{stats['gems']}`\n"
        )
        buttons = [
            [Button.inline("🌀 Refresh", data=b'refresh_loots')],
            [Button.inline("🔃 Reset", data=b'reset_loots_confirm')]
        ]
        return report, buttons

    @bot_client.on(events.NewMessage(pattern='/loots'))
    async def loots_command(event):
        report, buttons = await get_loots_report_buttons(str(event.sender_id))
        await event.reply(report, buttons=buttons)

    @bot_client.on(events.CallbackQuery(data=b'refresh_loots'))
    async def refresh_loots_callback(event):
        report, buttons = await get_loots_report_buttons(str(event.sender_id))
        try:
            await event.edit(report, buttons=buttons)
        except MessageNotModifiedError:
            await event.answer("Stats are up to date.", alert=False)

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_confirm'))
    async def reset_loots_confirm_callback(event):
        await event.edit("⚠️ **Reset ALL stats?**", buttons=[
            [Button.inline("❌ Cancel", data=b'refresh_loots')],
            [Button.inline("✅ Confirm", data=b'reset_loots_execute')]
        ])

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_execute'))
    async def reset_loots_execute_callback(event):
        user_id_str = str(event.sender_id)
        USER_STATS[user_id_str] = {'coins': 0, 'gems': 0, 'victories': 0, 'defeats': 0, 'last_updated': None}
        save_configs(force=True)
        report, buttons = await get_loots_report_buttons(user_id_str)
        await event.edit(report, buttons=buttons)

    # --- Logs ---
    @bot_client.on(events.NewMessage(pattern='/log', func=is_owner))
    async def log_command(event):
        logs = get_log_tail(20)
        await event.reply(f"**📜 Logs:**\n\n```{logs[:4000]}```", buttons=build_log_keyboard())

    @bot_client.on(events.CallbackQuery(data=b'log_refresh'))
    async def log_refresh_callback(event):
        logs = get_log_tail(20)
        try:
            await event.edit(f"**📜 Logs:**\n\n```{logs[:4000]}```", buttons=build_log_keyboard())
        except MessageNotModifiedError:
            await event.answer("Logs are already up to date!", alert=False)

    @bot_client.on(events.CallbackQuery(data=b'log_filter_error'))
    async def log_error_callback(event):
        logs = get_log_tail(20, filter_term="error")
        try:
            await event.edit(f"**⚠️ Errors:**\n\n```{logs[:4000]}```", buttons=build_log_keyboard(is_error_view=True))
        except MessageNotModifiedError:
            await event.answer("No new errors found.", alert=False)

    @bot_client.on(events.CallbackQuery(data=b'log_download'))
    async def log_download_callback(event):
        if os.path.exists(LOG_FILE):
            await event.client.send_file(event.chat_id, LOG_FILE, caption="🗂 **Full Log**")

    @bot_client.on(events.CallbackQuery(data=b'log_clear_confirm'))
    async def log_clear_confirm(event):
        await event.edit("⚠️ Delete log file?", buttons=[[Button.inline("❌ No", data=b'log_refresh'), Button.inline("✅ Yes", data=b'log_clear_execute')]])

    @bot_client.on(events.CallbackQuery(data=b'log_clear_execute'))
    async def log_clear_execute(event):
        if isinstance(sys.stdout, DualLogger): sys.stdout.clear()
        else: open(LOG_FILE, 'w').close()
        await event.edit("🗑️ Logs cleared.", buttons=build_log_keyboard())

    print("Client started. Use commands in private chat.")
    await bot_client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
