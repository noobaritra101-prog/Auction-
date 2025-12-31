from telethon import TelegramClient, events, Button
import asyncio
import re
import os
import shelve
import json
from io import BytesIO 
import datetime 
import time
import zipfile
import logging
from pathlib import Path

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
os.makedirs(SESSION_DIR, exist_ok=True)
USER_STATES = {}
USER_CONFIGS = {} 
CONFIG_FILE = os.path.join(SESSION_DIR, 'configs.db')
USER_STATS = {}
STATS_FILE = os.path.join(SESSION_DIR, 'stats.db')

# NEW: Throttling constants
SAVE_INTERVAL_SECONDS = 30  # Save stats every 30 seconds max
last_save_time = 0

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler("bot.log", encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

LOG_FILE = "bot.log"
MAX_LOG_LINES = 20

# ==========================================================
# ===== Persistence and Utility Functions (Optimized) =====
# ==========================================================

def load_configs():
    """Loads user configurations and stats from persistent files."""
    global USER_CONFIGS, USER_STATS
    try:
        with shelve.open(CONFIG_FILE) as db:
            USER_CONFIGS = {k: v for k, v in db.items()} 
        with shelve.open(STATS_FILE) as db:
            USER_STATS = {k: v for k, v in db.items()} 
        logger.info(f"Loaded {len(USER_CONFIGS)} user configurations.")
        logger.info(f"Loaded {len(USER_STATS)} user stats.")
    except Exception as e:
        logger.warning(f"Warning: Could not load configurations/stats: {e}")

def save_configs(force=False):
    """
    Saves current user configurations and stats to persistent files.
    Only saves if 'force' is True or if the time interval has passed.
    """
    global last_save_time
    
    current_time = time.time()
    if not force and (current_time - last_save_time) < SAVE_INTERVAL_SECONDS:
        # Skip saving if throttling is active and not forced
        return 
        
    try:
        with shelve.open(CONFIG_FILE) as db:
            db.clear()
            db.update(USER_CONFIGS) 
        with shelve.open(STATS_FILE) as db:
            db.clear()
            db.update(USER_STATS)
        
        last_save_time = current_time # Update save time only on successful save
        # logger.info("Configs and stats saved to disk.")
    except Exception as e:
        logger.error(f"Error saving configurations/stats: {e}")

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
                logger.info(f"User {user_id_str} client is already connected.")
                return client_data['client']
            else:
                logger.info(f"User {user_id_str} client was disconnected. Reconnecting.")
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
                        logger.info(f"User {user_id_str} client re-initialized and connected on attempt {attempt}.")
                        return user_client
                
                logger.info(f"Connection failed on attempt {attempt}. Retrying in 2 seconds...")
                try:
                    await user_client.disconnect()
                except:
                    pass
                await asyncio.sleep(2) 
                
            except Exception as e:
                logger.error(f"Error initializing client for user {user_id_str} on attempt {attempt}: {e}")
                await asyncio.sleep(2)
        
        return None
        
    def register_game_handlers(self, user_client, user_id_str):
        """Registers the game bot message handlers for a specific user client."""

        player_name = get_user_config(user_id_str)['player_name']
        
        async def handle_game_message(event):
            await self._game_router(event, user_id_str, player_name)

        chat_id = get_user_config(user_id_str)['chat_id']
        
        user_client.add_event_handler(handle_game_message, events.NewMessage(from_users=GAME_BOT_ID, chats=chat_id))
        user_client.add_event_handler(handle_game_message, events.MessageEdited(from_users=GAME_BOT_ID, chats=chat_id))
        
        logger.info(f"Game handlers registered for user {user_id_str} in chat {chat_id}.")


    async def start_venture_loop(self, user_id):
        """Starts the automation loop for a given user."""
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['client'].is_connected():
            return False, "User session is not active. Please re-run /start_login."

        client = client_data['client']
        
        if not client_data['venture_active']:
            client_data['venture_active'] = True
            logger.info(f"User {user_id_str}: Starting venture loop.")
            
            await client.send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return True, "Venture automation started. Sent initial `/venture`."
        
        return False, "Venture automation is already active."

    def stop_venture_loop(self, user_id):
        """Stops the automation loop for a given user."""
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if client_data and client_data['venture_active']:
            client_data['venture_active'] = False
            return True, "Venture automation stopped."
        
        return False, "Venture automation is already inactive."
        
    def is_boss_encounter(self, text):
        """Checks if the encounter message indicates a boss monster."""
        return "Boss monster" in text or "Passive:" in text

    async def _parse_battle_report(self, user_id_str, text):
        """Parses the battle report and updates user stats."""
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
            
            logger.info(f"[{get_user_config(user_id_str)['player_name']}] STATS UPDATED: +{coins} Coins, +{gems} Gems. Result: {result.capitalize() if result else 'N/A'}")
        else:
             logger.warning(f"[{get_user_config(user_id_str)['player_name']}] WARNING: Could not find parsable Coins/Gems or Result in battle report.")


    async def _game_router(self, event, user_id_str, player_name):
        
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        text = event.raw_text
        lower_text = text.lower()
        
        logger.info(f"\n[{player_name}] ===== NEW BOT MESSAGE RECEIVED =====")
        
        config = get_user_config(user_id_str)
        boss_raid_only = config.get('boss_raid_only', False)

        # --- Security Check Logic ---
        if "click below to verify within 3 min" in lower_text:
            logger.info(f"[{player_name}] SECURITY ACTION: Verification request detected! Stopping loop.")
            client_data['venture_active'] = False
            await self.main_client.send_message(
                int(user_id_str), 
                f"🚨 **SECURITY ALERT for {player_name}:**\n"
                f"The MythArena bot sent a **Verification Request** (`Click below to verify within 3 min:`).\n"
                f"Automation has been **STOPPED** automatically. Please check your game chat immediately to avoid a timeout penalty."
            )
            return
        
        if "🎄 You found an" in text:
            logger.info(f"[{player_name}] EVENT: Christmas gift found. Sending /venture silently.")
            await asyncio.sleep(1)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            
            return
        
        if "timeover, battle terminated" in lower_text:
            logger.info(f"[{player_name}] ACTION: Timeout detected. Restarting venture...")
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

        # --- Action Logic ---
        
        if "encountered!" in lower_text:
            
            is_boss = self.is_boss_encounter(text)
            
            if boss_raid_only:
                if not is_boss:
                    logger.info(f"[{player_name}] ACTION: Encountered Normal Monster. **SKIPPING**.")
                    await asyncio.sleep(1) 
                    await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND) 
                    return
                else:
                    logger.info(f"[{player_name}] ACTION: Encountered Boss. Clicking '⚔️ Fight'.")
            else:
                logger.info(f"[{player_name}] ACTION: Encountered Monster. Clicking '⚔️ Fight'.")

            # Common logic for clicking 'Fight' (if not skipped)
            try:
                if event.buttons:
                    fight_button = next((b for row in event.buttons for b in row if b.text == '⚔️ Fight'), None)
                    if fight_button:
                        await event.click(text="⚔️ Fight")
                        await asyncio.sleep(2) 
                        logger.info(f"[{player_name}] Successfully clicked 'Fight'.")
                    else:
                        logger.warning(f"[{player_name}] WARNING: Encountered message received, but '⚔️ Fight' button was not found.")
                else:
                    logger.warning(f"[{player_name}] WARNING: Encountered message received, but no buttons were found.")

            except Exception as e:
                logger.error(f"[{player_name}] ERROR clicking 'Fight' button: {e}")
        
        elif "BATTLE ARENA" in text:
            logger.debug(f"[{player_name}] DEBUG: Battle Arena detected. Calling battle handler...")
            await self._handle_battle_turn(event, text, event.message.reply_markup, player_name)

        elif "result" in lower_text:
            logger.info(f"[{player_name}] ACTION: 'Result' detected. Parsing report and sending {VENTURE_COMMAND}.")
            await self._parse_battle_report(user_id_str, text)
            
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
        
        logger.info(f"[{player_name}] ====================================\n")


    async def _handle_battle_turn(self, event, text, buttons, player_name):
        
        turn_pattern = rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)"
        turn_match = re.search(turn_pattern, text)
        
        if not turn_match:
            return

        character_name = turn_match.group(1).strip()
        char_status_pattern = rf".*?{re.escape(character_name)} \((\d+) / (\d+)\)"
        status_match = re.search(char_status_pattern, text)
        
        if not status_match or not buttons:
            logger.warning(f"[{player_name}] WARNING: My turn with {character_name}, but couldn't parse cooldowns or buttons missing.")
            return

        skill_cd = int(status_match.group(1))
        ult_cd = int(status_match.group(2))
        logger.info(f"[{player_name}] ACTION: My turn with {character_name}. (Skill CD: {skill_cd}, Ult CD: {ult_cd})")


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
                    logger.info(f"[{player_name}] DECISION: Using Ultimate: {btn_ultimate.text}")
                    await event.click(text=btn_ultimate.text) 
                    action_clicked = True
                    
                elif btn_skill and skill_cd == 0:
                    logger.info(f"[{player_name}] DECISION: Using Skill: {btn_skill.text}")
                    await event.click(text=btn_skill.text)
                    action_clicked = True
                    
                elif btn_basic and not action_clicked:
                    logger.info(f"[{player_name}] DECISION: Using Basic Attack: {btn_basic.text}")
                    await event.click(text=btn_basic.text)
                    action_clicked = True
            
            else:
                # --- STAGE 2: TARGET SELECTION ---
                non_target_buttons = ['ℹ️ Info', '🏃 Run', '⬅️ Back']
                target_button = next((b for b in buttons_flat if b.text not in non_target_buttons), None)
                
                if target_button:
                    logger.info(f"[{player_name}] DECISION: Attacking target: {target_button.text}")
                    await event.click(text=target_button.text)
                else:
                    logger.debug(f"[{player_name}] DEBUG: Target Phase: No valid target button found. Waiting for next message.")

        except Exception as e:
            logger.error(f"[{player_name}] FATAL ERROR clicking battle button: {e}. Check button format.")


# ==========================================================
# ===== ZIP Session Export / Import =====
# ==========================================================

async def export_full_session(event):
    user_id_str = str(event.sender_id)
    config = get_user_config(user_id_str)

    if not is_fully_configured(config):
        await event.reply("❌ Cannot export. Need player name, chat id and active session file.")
        return

    session_path = config['session_path']
    if not os.path.exists(session_path):
        await event.reply("❌ Session file not found.")
        return

    zip_buffer = BytesIO()
    zip_buffer.name = f"mytharena_session_{user_id_str}.zip"

    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Session file
        zf.write(session_path, Path(session_path).name)

        # Config json
        config_data = {
            'player_name': config['player_name'],
            'chat_id': config['chat_id'],
            'boss_raid_only': config.get('boss_raid_only', False)
        }
        config_json = json.dumps(config_data, indent=2)
        zf.writestr("config.json", config_json)

    zip_buffer.seek(0)
    await event.reply(
        "🎁 **Full session export ready!**\n\n"
        "This ZIP contains:\n"
        "• Your .session file\n"
        "• Player name & chat configuration\n\n"
        "Use `/sessionimport` by **replying** to this message on another bot instance.",
        file=zip_buffer
    )

async def import_full_session(event):
    if not event.is_reply:
        await event.reply("❌ Please **reply** to the ZIP file with `/sessionimport`")
        return

    reply_msg = await event.get_reply_message()
    if not reply_msg.file or not reply_msg.file.name.lower().endswith('.zip'):
        await event.reply("❌ You must reply to a **.zip** file")
        return

    user_id_str = str(event.sender_id)
    config = get_user_config(user_id_str)

    try:
        zip_bytes = await reply_msg.download_media(bytes)
        zip_buffer = BytesIO(zip_bytes)

        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            # Extract config first
            if "config.json" not in zf.namelist():
                await event.reply("❌ Invalid session package: missing config.json")
                return

            config_data = json.loads(zf.read("config.json").decode('utf-8'))
            config['player_name'] = config_data.get('player_name')
            config['chat_id'] = config_data.get('chat_id')
            config['boss_raid_only'] = config_data.get('boss_raid_only', False)

            # Find .session file
            session_files = [f for f in zf.namelist() if f.endswith('.session')]
            if not session_files:
                await event.reply("❌ Invalid session package: no .session file found")
                return

            session_filename = session_files[0]
            new_session_path = os.path.join(SESSION_DIR, f"{user_id_str}.session")

            # Extract session file
            with zf.open(session_filename) as src, open(new_session_path, 'wb') as dst:
                dst.write(src.read())

            config['session_path'] = new_session_path

        save_configs(force=True)
        await event.reply(
            "🎉 **Session imported successfully!**\n\n"
            f"Player: `{config['player_name']}`\n"
            f"Chat ID: `{config['chat_id']}`\n"
            f"Boss-only mode: {'ON' if config.get('boss_raid_only') else 'OFF'}\n\n"
            "Now you can use **/start_venture_loop** (no need to login again!)"
        )

    except Exception as e:
        logger.error(f"Session import error: {e}", exc_info=True)
        await event.reply(f"❌ Error during import: {str(e)}")


# ==========================================================
# ===== LOG VIEWER =====
# ==========================================================

def get_recent_logs(lines_count=MAX_LOG_LINES):
    if not os.path.exists(LOG_FILE):
        return "No log file found yet."

    try:
        with open(LOG_FILE, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        recent = lines[-lines_count:]
        return ''.join(recent) or "(log is empty)"
    except Exception as e:
        return f"Error reading log: {e}"


# ==========================================================
# ===== MAIN BOT HANDLERS (The Console Interface) (Updated Save Calls) =====
# ==========================================================

async def main():
    if BOT_TOKEN == '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y':
        print("\n\n" + "="*50)
        print("WARNING: Using the default placeholder BOT_TOKEN.")
        print("This token must be replaced with your actual BotFather token to run in bot mode.")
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

    # Configuration commands must use save_configs(force=True) to ensure
    # immediate disk persistence for configuration changes.

    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_player_name(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        player_name = event.pattern_match.group(1).strip()
        
        config['player_name'] = player_name
        save_configs(force=True) # FORCED SAVE
        
        reply = f"✅ **Player Name Set:** `{player_name}`. "
        reply += "\n\n**IMPORTANT:** This name must exactly match your name in the game bot."
        reply += "\nUse `/status` to check your configuration."
        await event.reply(reply)

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat_id(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        try:
            chat_id = int(event.pattern_match.group(1)) 
        except ValueError:
            await event.reply("❌ Invalid Chat ID. Please provide a numeric ID (e.g., `-1001234567890`).")
            return
        
        config['chat_id'] = chat_id
        save_configs(force=True) # FORCED SAVE
        
        reply = f"✅ **Target Chat ID Set:** `{chat_id}`.\n"
        reply += "⚠️ **IMPORTANT:** This should be the Chat ID of the game bot itself (`7847266656`) or the group where you play."
        reply += "\n\nUse `/status` to check your configuration."
        await event.reply(reply)
        
    # ... (session export/import remain the same, just ensure import uses force=True) ...
    @bot_client.on(events.NewMessage(pattern='/sessionexport'))
    async def export_session(event):
        await export_full_session(event)

    @bot_client.on(events.NewMessage(pattern='/sessionimport', incoming=True))
    async def import_session(event):
        await import_full_session(event)

    # ... (start_login remains the same) ...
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
                await event.reply("🎉 **Login Successful!** You are now ready to start the venture loop.")
                USER_STATES.pop(user_id_str, None) 
            else:
                if os.path.exists(session_path):
                    os.remove(session_path)
                    print(f"Deleted corrupted session file for {user_id_str}.")
                
                USER_STATES[user_id_str] = {'state': 'waiting_phone'}
                await event.reply("❌ Session failed to connect. Please provide your **phone number** (e.g., `+14445556666`) to log in again.")
            return

        USER_STATES[user_id_str] = {'state': 'waiting_phone'}
        await event.reply("⚠️ **New Login:** Please provide your **phone number** (e.g., `+14445556666`).")

    # ... (status and delete_session remain the same, ensure delete_session uses force=True) ...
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
        
        await event.reply(status_text)
        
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
            save_configs(force=True) # FORCED SAVE
            await event.reply("🗑️ **Session Deleted.** Your account is now logged out. Use `/start_login` to log in again.")
        else:
            await event.reply("No active session file found to delete.")

    # ... (Boss raid mode toggle remains the same, but uses force=True) ...
    @bot_client.on(events.NewMessage(pattern='/boss_mode'))
    async def boss_mode_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        is_on = config.get('boss_raid_only', False)
        
        status_emoji = '✅ ON' if is_on else '❌ OFF'
        data_payload = b'toggle_boss_raid' 
        
        await event.reply(
            f"**Current Boss Raid Only Mode:** {status_emoji}\n\n"
            f"When **{status_emoji}**, the bot will ONLY engage monsters that appear to be bosses (containing 'Boss monster' or 'Passive:' in the encounter message). All normal encounters will be skipped, and the bot will immediately `/venture` again.",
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
        save_configs(force=True) # FORCED SAVE
        
        status_emoji = '✅ ON' if new_state else '❌ OFF'
        
        await event.edit(
            f"**Current Boss Raid Only Mode:** {status_emoji}\n\n"
            f"When **{status_emoji}**, the bot will ONLY engage monsters that appear to be bosses (containing 'Boss monster' or 'Passive:' in the encounter message). All normal encounters will be skipped, and the bot will immediately `/venture` again.",
            buttons=[
                Button.inline(f"Toggle to {'OFF' if new_state else 'ON'}", data=b'toggle_boss_raid')
            ]
        )
        await event.answer(f"Boss Raid Mode set to {status_emoji}")
    
    # ... (login_input_handler remains the same, but the successful sign-in uses force=True) ...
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
                await event.reply("Processing phone number...")
                session_path = get_user_config(user_id_str)['session_path']
                
                temp_client = TelegramClient(session_path, API_ID, API_HASH)
                await temp_client.connect()
                
                code_sent_obj = await temp_client.send_code_request(user_input)
                hash_string = code_sent_obj.phone_code_hash

                user_state['client_context'] = {'client': temp_client, 'phone': user_input, 'code_hash': hash_string}
                user_state['state'] = 'waiting_code'
                await event.reply("✅ Code sent! Please enter the **OTP code** you received in Telegram.")

            elif current_state == 'waiting_code':
                await event.reply("Processing OTP code...")
                context = user_state['client_context']
                clean_input = user_input.replace(' ', '')
                
                try:
                    await context['client'].sign_in(context['phone'], clean_input, phone_code_hash=context['code_hash'])
                    
                    config = get_user_config(user_id_str)
                    
                    config['session_path'] = context['client'].session.filename
                    save_configs(force=True) # CRITICAL: FORCED SAVE immediately after successful login
                    
                    await context['client'].disconnect()
                    await asyncio.sleep(2) 
                    
                    permanent_client = await manager.init_user_client(user_id_str, config)
                    
                    if permanent_client:
                        USER_STATES.pop(user_id_str) 
                        await event.reply("🎉 **Login Successful!** Your session is now saved and active. You can now use `/start_venture_loop`.")
                    else:
                        USER_STATES.pop(user_id_str) 
                        await event.reply("❌ **Login Partial Failure:** Credentials saved, but failed to establish continuous connection. Please try `/start_login` again.")

                except Exception as e:
                    if 'client' in context and context['client'].is_connected():
                         await context['client'].disconnect()
                    await event.reply(f"❌ **Login Error:** {e}\n\nIf you use **Two-Factor Authentication**, please **disable it** to log in with this script. Please restart the login with `/start_login`.")

        except Exception as e:
            await event.reply(f"An unexpected error occurred during login: {e}\nPlease try restarting the login with `/start_login`.")
            USER_STATES.pop(user_id_str, None) 
            
    # ... (Venture loop control commands remain the same) ...
    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_loop_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        
        if not is_fully_configured(config):
            await event.reply("❌ **Configuration Required.** Ensure your player name and chat ID are set, and you are logged in with `/start_login`.")
            return

        if user_id_str not in manager.active_clients or not manager.active_clients[user_id_str]['client'].is_connected():
            await event.reply("Attempting to connect your session...")
            client = await manager.init_user_client(user_id_str, config)
            if not client:
                 await event.reply("❌ Could not connect your session. Please try `/start_login` again.")
                 return

        started, message = await manager.start_venture_loop(user_id_str)
        await event.reply(message)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_loop_command(event):
        user_id_str = str(event.sender_id)
        stopped, message = manager.stop_venture_loop(user_id_str)
        await event.reply(message)
    
    # ... (Owner commands remain the same) ...
    @bot_client.on(events.NewMessage(pattern='/status_of_all', func=is_owner))
    async def status_of_all_command(event):
        if not USER_CONFIGS:
            await event.reply("❌ No users configured yet.")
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
            
        await event.reply(report)

    # ... (User loots command and reset handlers remain the same, reset uses force=True) ...
    async def get_loots_report_buttons(user_id_str):
        stats = get_user_stats(user_id_str)
        config = get_user_config(user_id_str)
        
        name = config['player_name'] or "Player"
        
        report = f"💰 {name}'s Accumulated Loot\n"
        report += "━━━━━━━━━━━━━━━━ \n"
        report += f"**Player Name:** `{name}`\n"
        report += f"**Victories:** `{stats['victories']}`\n"
        report += f"**Defeats:** `{stats['defeats']}`\n"
        report += f"**Total Coins:** `{stats['coins']}`\n"
        report += f"**Total Gems:** `{stats['gems']}`\n"
        report += "━━━━━━━━━━━━━━━━ \n"
        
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
        await event.reply(report, buttons=buttons)

    @bot_client.on(events.CallbackQuery(data=b'refresh_loots'))
    async def refresh_loots_callback(event):
        user_id_str = str(event.sender_id)
        report, buttons = await get_loots_report_buttons(user_id_str)
        await event.edit(report, buttons=buttons)
        await event.answer("Loot report refreshed.")


    @bot_client.on(events.CallbackQuery(data=b'reset_loots_confirm'))
    async def reset_loots_confirm_callback(event):
        await event.edit(
            "⚠️ **Are you sure you want to reset ALL accumulated loot stats (Coins, Gems, Victories, Defeats)?** This action cannot be undone.",
            buttons=[
                Button.inline("❌ Cancel", data=b'reset_loots_cancel'),
                Button.inline("✅ Confirm Reset", data=b'reset_loots_execute')
            ]
        )
        await event.answer("Confirmation required to reset stats.")

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_cancel'))
    async def reset_loots_cancel_callback(event):
        user_id_str = str(event.sender_id)
        report, buttons = await get_loots_report_buttons(user_id_str)

        await event.edit(report, buttons=buttons)
        await event.answer("Loot reset cancelled.")


    @bot_client.on(events.CallbackQuery(data=b'reset_loots_execute'))
    async def reset_loots_execute_callback(event):
        user_id_str = str(event.sender_id)
        
        USER_STATS[user_id_str] = {
            'coins': 0,
            'gems': 0,
            'victories': 0,
            'defeats': 0,
            'last_updated': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") 
        }
        save_configs(force=True) # FORCED SAVE
        
        stats = get_user_stats(user_id_str)
        config = get_user_config(user_id_str)
        name = config['player_name'] or "Player"

        reset_time = stats['last_updated']
        
        report = f"💰 {name}'s Accumulated Loot\n"
        report += "━━━━━━━━━━━━━━━━ \n"
        report += f"**Player Name:** `{name}`\n"
        report += "**Victories:** `0`\n"
        report += "**Defeats:** `0`\n"
        report += "**Total Coins:** `0`\n"
        report += "**Total Gems:** `0`\n"
        report += "━━━━━━━━━━━━━━━━ \n"
        report += f"**✅ Stats Reset!**\n"
        report += f"Reset time: {reset_time}"
            
        buttons = [
            [Button.inline("🌀 Refresh", data=b'refresh_loots')],
            [Button.inline("🔃 Reset Loot", data=b'reset_loots_confirm')]
        ]
            
        await event.edit(report, buttons=buttons)
        await event.answer("Loot statistics have been reset to zero.")

# ── NEW/UPDATED COMMANDS ─────────────────────────────────────────────

@bot_client.on(events.NewMessage(pattern='/log'))
async def cmd_log(event):
    logs = get_recent_logs(MAX_LOG_LINES * 2)  # get more lines so we can filter
    if len(logs) > 4000:
        logs = logs[-4000:]

    # Main message with buttons
    message = f"**Last {MAX_LOG_LINES} log lines** (showing recent ones):\n\n```\n{logs}\n```"

    buttons = [
        [
            Button.inline("Refresh 🌀", data=b"log_refresh"),
            Button.inline("Errors 📜", data=b"log_errors"),
        ],
        [
            Button.inline("Restart log 🪵", data=b"log_restart"),
            Button.inline("Download ⬇️", data=b"log_download"),
        ],
        [
            Button.inline("Delete 🗑️", data=b"log_delete_confirm"),
        ]
    ]

    await event.reply(message, buttons=buttons)


# ── LOG BUTTON HANDLERS ─────────────────────────────────────────────

@bot_client.on(events.CallbackQuery(data=b"log_refresh"))
async def log_refresh_handler(event):
    logs = get_recent_logs(MAX_LOG_LINES * 2)
    if len(logs) > 4000:
        logs = logs[-4000:]

    message = f"**Last {MAX_LOG_LINES} log lines** (refreshed):\n\n```\n{logs}\n```"

    buttons = event.message.buttons  # keep same buttons
    await event.edit(message, buttons=buttons)
    await event.answer("Logs refreshed")


@bot_client.on(events.CallbackQuery(data=b"log_errors"))
async def log_errors_handler(event):
    full_logs = get_recent_logs(100)  # more lines for filtering
    error_lines = [line for line in full_logs.splitlines() 
                   if any(level in line.upper() for level in ['ERROR', 'WARNING', 'CRITICAL', 'EXCEPTION'])]

    if not error_lines:
        display = "(No recent errors/warnings found in last 100 lines)"
    else:
        display = "\n".join(error_lines[-30:])  # show last 30 relevant lines max
        if len(error_lines) > 30:
            display = f"... (showing last 30 of {len(error_lines)} errors/warnings)\n\n{display}"

    message = f"**Recent Errors & Warnings 📜**\n\n```\n{display}\n```"

    buttons = event.message.buttons
    await event.edit(message, buttons=buttons)
    await event.answer("Showing error/warning lines")


@bot_client.on(events.CallbackQuery(data=b"log_restart"))
async def log_restart_handler(event):
    try:
        # Clear the log file
        open(LOG_FILE, 'w').close()
        await event.answer("Log file cleared successfully")
        
        message = "**Log file has been cleared**\nNo entries yet."
        buttons = event.message.buttons
        await event.edit(message, buttons=buttons)
    except Exception as ex:
        await event.answer(f"Failed to clear log: {str(ex)}", alert=True)


@bot_client.on(events.CallbackQuery(data=b"log_download"))
async def log_download_handler(event):
    if not os.path.exists(LOG_FILE) or os.path.getsize(LOG_FILE) == 0:
        await event.answer("Log file is empty or doesn't exist", alert=True)
        return

    try:
        await event.client.send_file(
            event.chat_id,
            LOG_FILE,
            caption="📄 Full bot.log file",
            force_document=True
        )
        await event.answer("Log file sent as document")
    except Exception as ex:
        await event.answer(f"Failed to send log: {str(ex)}", alert=True)


@bot_client.on(events.CallbackQuery(data=b"log_delete_confirm"))
async def log_delete_confirm_handler(event):
    await event.edit(
        "**Are you sure you want to DELETE the log file?**\nThis action cannot be undone.",
        buttons=[
            [Button.inline("❌ Cancel", data=b"log_delete_cancel")],
            [Button.inline("🗑️ Yes, Delete", data=b"log_delete_execute")]
        ]
    )
    await event.answer("Confirmation required")


@bot_client.on(events.CallbackQuery(data=b"log_delete_cancel"))
async def log_delete_cancel_handler(event):
    logs = get_recent_logs(MAX_LOG_LINES * 2)
    if len(logs) > 4000:
        logs = logs[-4000:]

    message = f"**Last {MAX_LOG_LINES} log lines** (operation cancelled):\n\n```\n{logs}\n```"
    buttons = [
        [Button.inline("Refresh 🌀", data=b"log_refresh"), Button.inline("Errors 📜", data=b"log_errors")],
        [Button.inline("Restart log 🪵", data=b"log_restart"), Button.inline("Download ⬇️", data=b"log_download")],
        [Button.inline("Delete 🗑️", data=b"log_delete_confirm")],
    ]
    await event.edit(message, buttons=buttons)
    await event.answer("Delete cancelled")


@bot_client.on(events.CallbackQuery(data=b"log_delete_execute"))
async def log_delete_execute_handler(event):
    try:
        if os.path.exists(LOG_FILE):
            os.remove(LOG_FILE)
            await event.answer("Log file deleted successfully")
        else:
            await event.answer("Log file didn't exist", alert=True)

        message = "**Log file has been deleted**\nNew log will be created on next entry."
        buttons = [
            [Button.inline("Refresh 🌀", data=b"log_refresh")],
        ]
        await event.edit(message, buttons=buttons)
    except Exception as ex:
        await event.answer(f"Failed to delete log: {str(ex)}", alert=True)


# Keep this at the end
logger.info("Client started. Use the commands in a private chat with the bot to begin.")
    
    await bot_client.run_until_disconnected()   # ← this is correct here


if __name__ == '__main__':
    asyncio.run(main())   # ← this is the correct way to start
