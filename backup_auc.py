from telethon import TelegramClient, events, Button
import asyncio
import re
import os
import shelve
import json
import zipfile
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
os.makedirs(SESSION_DIR, exist_ok=True)

USER_STATES = {}
USER_CONFIGS = {} 
CONFIG_FILE = os.path.join(SESSION_DIR, 'configs.db')
USER_STATS = {}
STATS_FILE = os.path.join(SESSION_DIR, 'stats.db')

# NEW: In-Memory Logs Storage (Stores last 15 logs per user)
USER_LOGS = {} 

SAVE_INTERVAL_SECONDS = 30  
last_save_time = 0

# ==========================================================
# ===== Persistence and Utility Functions =====
# ==========================================================

def log_action(user_id, message):
    """Logs action to console and appends to user's in-memory log list."""
    user_id_str = str(user_id)
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    formatted_msg = f"[{timestamp}] {message}"
    
    # Print to Console
    print(f"[{user_id_str}] {formatted_msg}")
    
    # Save to Memory (Max 15)
    if user_id_str not in USER_LOGS:
        USER_LOGS[user_id_str] = deque(maxlen=15)
    
    USER_LOGS[user_id_str].append(formatted_msg)

def load_configs():
    """Loads user configurations and stats from persistent files."""
    global USER_CONFIGS, USER_STATS
    try:
        with shelve.open(CONFIG_FILE) as db:
            USER_CONFIGS = {k: v for k, v in db.items()} 
        with shelve.open(STATS_FILE) as db:
            USER_STATS = {k: v for k, v in db.items()} 
        print(f"Loaded {len(USER_CONFIGS)} user configurations.")
    except Exception as e:
        print(f"Warning: Could not load configurations/stats: {e}")

def save_configs(force=False):
    """Saves current user configurations and stats."""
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
            'coins': 0, 'gems': 0, 'victories': 0, 'defeats': 0, 'last_updated': None
        }
    return USER_STATS[user_id_str]

def is_fully_configured(config):
    return (config.get('player_name') and config.get('chat_id') and 
            config.get('session_path') and os.path.exists(config.get('session_path', '')))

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

        # Cleanup existing connection if exists
        if user_id_str in self.active_clients:
            try:
                await self.active_clients[user_id_str]['client'].disconnect()
            except:
                pass
            del self.active_clients[user_id_str]

        log_action(user_id, "Initializing client connection...")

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
                        log_action(user_id, f"Client Connected (Attempt {attempt}).")
                        return user_client
                
                log_action(user_id, f"Connection failed (Attempt {attempt}). Retrying...")
                try:
                    await user_client.disconnect()
                except:
                    pass
                await asyncio.sleep(2) 
                
            except Exception as e:
                log_action(user_id, f"Error initializing client: {e}")
                await asyncio.sleep(2)
        
        return None

    def register_game_handlers(self, user_client, user_id_str):
        player_name = get_user_config(user_id_str)['player_name']
        async def handle_game_message(event):
            await self._game_router(event, user_id_str, player_name)
        chat_id = get_user_config(user_id_str)['chat_id']
        user_client.add_event_handler(handle_game_message, events.NewMessage(from_users=GAME_BOT_ID, chats=chat_id))
        user_client.add_event_handler(handle_game_message, events.MessageEdited(from_users=GAME_BOT_ID, chats=chat_id))

    async def start_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['client'].is_connected():
            return False, "User session is not active. Please re-run /start_login."

        client = client_data['client']
        if not client_data['venture_active']:
            client_data['venture_active'] = True
            log_action(user_id, "Starting Venture Loop.")
            await client.send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return True, "Venture automation started."
        return False, "Venture automation is already active."

    def stop_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if client_data and client_data['venture_active']:
            client_data['venture_active'] = False
            log_action(user_id, "Stopping Venture Loop.")
            return True, "Venture automation stopped."
        return False, "Venture automation is already inactive."
        
    def is_boss_encounter(self, text):
        return "Boss monster" in text or "Passive:" in text

    async def _parse_battle_report(self, user_id_str, text):
        stats = get_user_stats(user_id_str)
        result_match = self.RESULT_PATTERN.search(text)
        result = result_match.group(1).lower() if result_match else None
        
        if result == 'victory': stats['victories'] += 1
        elif result == 'defeat': stats['defeats'] += 1
            
        coins = int(self.COINS_PATTERN.search(text).group(1)) if self.COINS_PATTERN.search(text) else 0
        gems = int(self.GEMS_PATTERN.search(text).group(1)) if self.GEMS_PATTERN.search(text) else 0
        
        if coins > 0 or gems > 0 or result:
            stats['coins'] += coins
            stats['gems'] += gems
            stats['last_updated'] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            save_configs() 
            log_action(user_id_str, f"Battle End: {result.upper() if result else 'N/A'} (+{coins} Coins, +{gems} Gems)")

    async def _game_router(self, event, user_id_str, player_name):
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        text = event.raw_text
        lower_text = text.lower()
        config = get_user_config(user_id_str)
        
        # Security
        if "click below to verify within 3 min" in lower_text:
            log_action(user_id_str, "SECURITY: Verification requested! Stopping loop.")
            client_data['venture_active'] = False
            await self.main_client.send_message(int(user_id_str), f"🚨 **VERIFICATION REQUIRED!** Bot stopped.")
            return
        
        if "🎄 You found an" in text:
            log_action(user_id_str, "Event item found. Continuing...")
            await asyncio.sleep(1)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return
        
        if "timeover, battle terminated" in lower_text:
            log_action(user_id_str, "Timeout detected. Restarting...")
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

        # Logic
        if "encountered!" in lower_text:
            is_boss = self.is_boss_encounter(text)
            if config.get('boss_raid_only', False):
                if not is_boss:
                    log_action(user_id_str, "Skipping Normal Monster (Boss Mode ON).")
                    await asyncio.sleep(1) 
                    await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND) 
                    return
                else:
                    log_action(user_id_str, "Boss Encountered! Fighting.")
            else:
                log_action(user_id_str, f"Monster Encountered ({'Boss' if is_boss else 'Normal'}). Fighting.")

            try:
                if event.buttons:
                    await event.click(text="⚔️ Fight")
                    await asyncio.sleep(2) 
            except Exception as e:
                log_action(user_id_str, f"Error clicking Fight: {e}")
        
        elif "BATTLE ARENA" in text:
            await self._handle_battle_turn(event, text, event.message.reply_markup, user_id_str, player_name)

        elif "result" in lower_text:
            await self._parse_battle_report(user_id_str, text)
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

    async def _handle_battle_turn(self, event, text, buttons, user_id_str, player_name):
        turn_pattern = rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)"
        turn_match = re.search(turn_pattern, text)
        if not turn_match: return

        character_name = turn_match.group(1).strip()
        buttons_flat = [b for row in buttons.rows for b in row.buttons]
        
        btn_ultimate = next((b for b in buttons_flat if 'Ultimate' in b.text), None)
        btn_skill = next((b for b in buttons_flat if 'Skill' in b.text), None)
        btn_basic = next((b for b in buttons_flat if 'Basic' in b.text), None)
        
        has_action = btn_ultimate or btn_skill or btn_basic
        await asyncio.sleep(2) 
        
        try:
            if has_action:
                if btn_ultimate:
                    log_action(user_id_str, f"Battle: {character_name} used Ultimate.")
                    await event.click(text=btn_ultimate.text) 
                elif btn_skill:
                    log_action(user_id_str, f"Battle: {character_name} used Skill.")
                    await event.click(text=btn_skill.text)
                elif btn_basic:
                    log_action(user_id_str, f"Battle: {character_name} used Basic.")
                    await event.click(text=btn_basic.text)
            else:
                # Target selection
                non_target = ['ℹ️ Info', '🏃 Run', '⬅️ Back']
                target = next((b for b in buttons_flat if b.text not in non_target), None)
                if target:
                    log_action(user_id_str, f"Battle: Target selected {target.text}.")
                    await event.click(text=target.text)
        except Exception as e:
            log_action(user_id_str, f"Battle Error: {e}")

# ==========================================================
# ===== MAIN BOT HANDLERS =====
# ==========================================================

async def main():
    if BOT_TOKEN == 'YOUR_BOT_TOKEN':
        print("Please set your BOT_TOKEN in the config section.")
        return

    load_configs()
    print("Starting Controller Bot...")
    bot_client = TelegramClient('bot_console', API_ID, API_HASH)
    await bot_client.start(bot_token=BOT_TOKEN)

    manager = UserSessionManager(bot_client)
    
    # Auto-connect saved sessions
    for user_id_str, config in USER_CONFIGS.items():
        if config.get('session_path') and os.path.exists(config['session_path']):
            asyncio.create_task(manager.init_user_client(user_id_str, config))

    # ==========================
    # LOGGING COMMANDS
    # ==========================
    
    @bot_client.on(events.NewMessage(pattern='/log'))
    async def view_logs(event):
        user_id_str = str(event.sender_id)
        logs = USER_LOGS.get(user_id_str, deque())
        
        if not logs:
            msg_text = "📋 **Activity Log**\n\n_No logs recorded yet._"
        else:
            msg_text = f"📋 **Activity Log (Last {len(logs)})**\n\n" + "\n".join(logs)
            
        await event.reply(
            msg_text, 
            buttons=[Button.inline("Refresh 🌀", data=b'refresh_logs')]
        )

    @bot_client.on(events.CallbackQuery(data=b'refresh_logs'))
    async def refresh_logs_callback(event):
        user_id_str = str(event.sender_id)
        logs = USER_LOGS.get(user_id_str, deque())
        
        if not logs:
            msg_text = "📋 **Activity Log**\n\n_No logs recorded yet._"
        else:
            msg_text = f"📋 **Activity Log (Last {len(logs)})**\n\n" + "\n".join(logs)
        
        try:
            await event.edit(msg_text, buttons=[Button.inline("Refresh 🌀", data=b'refresh_logs')])
            await event.answer("Logs refreshed")
        except:
            await event.answer("No new logs")

    # ==========================
    # EXPORT / IMPORT (ZIP)
    # ==========================

    @bot_client.on(events.NewMessage(pattern='/sessionexport'))
    async def export_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        if not is_fully_configured(config):
            await event.reply("❌ **Export Failed:** No active configuration or session found.")
            return

        session_file_path = config['session_path']
        
        # Create ZIP in memory
        zip_buffer = BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            # 1. Add Config JSON
            export_data = {
                'player_name': config.get('player_name'),
                'chat_id': config.get('chat_id')
            }
            zip_file.writestr('config.json', json.dumps(export_data, indent=4))
            
            # 2. Add Session File
            try:
                zip_file.write(session_file_path, arcname=os.path.basename(session_file_path))
            except Exception as e:
                await event.reply(f"❌ Error packing session file: {e}")
                return

        zip_buffer.seek(0)
        zip_buffer.name = f"backup_{user_id_str}.zip"
        
        await event.reply(
            '✅ **Full Backup Created!**\n\n'
            'This ZIP contains your Session file and Configuration.\n'
            'You can Reply to this file with `/sessionimport` on another bot instance to restore everything instantly (no login required).', 
            file=zip_buffer
        )

    @bot_client.on(events.NewMessage(pattern='/sessionimport', incoming=True))
    async def import_session(event):
        if not event.is_reply:
            await event.reply("❌ Please **reply** to the `.zip` backup file.")
            return

        replied_message = await event.get_reply_message()
        if not replied_message.file or replied_message.file.ext != '.zip':
            await event.reply("❌ The file must be a `.zip` file generated by `/sessionexport`.")
            return

        user_id_str = str(event.sender_id)
        status_msg = await event.reply("⏳ **Importing Session...**")

        try:
            # Download to memory
            file_bytes = await replied_message.download_media(bytes)
            zip_buffer = BytesIO(file_bytes)
            
            # Stop existing client if running
            if user_id_str in manager.active_clients:
                await manager.active_clients[user_id_str]['client'].disconnect()
                del manager.active_clients[user_id_str]

            with zipfile.ZipFile(zip_buffer, 'r') as zip_file:
                # 1. Check/Read Config
                if 'config.json' not in zip_file.namelist():
                    await status_msg.edit("❌ Invalid Backup: `config.json` missing.")
                    return
                    
                config_data = json.loads(zip_file.read('config.json').decode('utf-8'))
                
                # 2. Extract Session File
                # We look for any .session file in the zip
                session_filename = next((f for f in zip_file.namelist() if f.endswith('.session')), None)
                
                if not session_filename:
                    await status_msg.edit("❌ Invalid Backup: No `.session` file found inside zip.")
                    return
                
                # We save it specifically as {user_id}.session to match this bot's logic
                target_session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
                
                with open(target_session_path, 'wb') as f:
                    f.write(zip_file.read(session_filename))

            # 3. Update Configs
            config = get_user_config(user_id_str)
            config['player_name'] = config_data.get('player_name')
            config['chat_id'] = int(config_data.get('chat_id'))
            config['session_path'] = target_session_path
            
            save_configs(force=True)

            # 4. Auto-Connect
            await status_msg.edit("✅ Files extracted. connecting client...")
            
            client = await manager.init_user_client(user_id_str, config)
            
            if client:
                await status_msg.edit(f"🎉 **Import Successful!**\nLogged in as: `{config['player_name']}`\n\nYou can use `/start_venture_loop` immediately.")
            else:
                await status_msg.edit("⚠️ Import finished, but connection failed. Please try `/start_login` manually.")

        except Exception as e:
            print(f"Import Error: {e}")
            await status_msg.edit(f"❌ **Import Fatal Error:** {e}")

    # ==========================
    # STANDARD COMMANDS
    # ==========================
    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_player_name(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        config['player_name'] = event.pattern_match.group(1).strip()
        save_configs(force=True)
        await event.reply(f"✅ Player Name Set: `{config['player_name']}`")

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat_id(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        try:
            config['chat_id'] = int(event.pattern_match.group(1))
            save_configs(force=True)
            await event.reply(f"✅ Chat ID Set: `{config['chat_id']}`")
        except:
            await event.reply("❌ Invalid Chat ID.")

    @bot_client.on(events.NewMessage(pattern='/start_login'))
    async def start_login(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
        config['session_path'] = session_path
        
        if os.path.exists(session_path):
            await event.reply("✅ Found existing session. Connecting...")
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await event.reply("🎉 Login Successful!")
            else:
                os.remove(session_path)
                USER_STATES[user_id_str] = {'state': 'waiting_phone'}
                await event.reply("❌ Connection failed. Enter phone number:")
        else:
            USER_STATES[user_id_str] = {'state': 'waiting_phone'}
            await event.reply("⚠️ Enter phone number (e.g. `+1234567890`):")

    @bot_client.on(events.NewMessage(pattern='/status'))
    async def check_status(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        client_data = manager.active_clients.get(user_id_str, {})
        
        status = f"**User Status**\n"
        status += f"Name: `{config['player_name']}`\n"
        status += f"Connected: {'✅' if client_data.get('active') else '❌'}\n"
        status += f"Running: {'🏃' if client_data.get('venture_active') else '🛑'}\n"
        status += f"Boss Mode: {'⚔️ ON' if config.get('boss_raid_only') else '❌ OFF'}\n"
        await event.reply(status)

    @bot_client.on(events.NewMessage(pattern='/boss_mode'))
    async def boss_mode_command(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        is_on = config.get('boss_raid_only', False)
        await event.reply(f"Boss Only Mode: {'✅ ON' if is_on else '❌ OFF'}", 
                          buttons=[Button.inline("Toggle", data=b'toggle_boss_raid')])

    @bot_client.on(events.CallbackQuery(data=b'toggle_boss_raid'))
    async def toggle_boss_raid(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        config['boss_raid_only'] = not config.get('boss_raid_only', False)
        save_configs(force=True)
        await event.edit(f"Boss Only Mode: {'✅ ON' if config['boss_raid_only'] else '❌ OFF'}",
                         buttons=[Button.inline("Toggle", data=b'toggle_boss_raid')])

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith('/')))
    async def login_input(event):
        user_id_str = str(event.sender_id)
        state = USER_STATES.get(user_id_str)
        if not state: return

        try:
            if state['state'] == 'waiting_phone':
                session_path = get_user_config(user_id_str)['session_path']
                temp_client = TelegramClient(session_path, API_ID, API_HASH)
                await temp_client.connect()
                send_code = await temp_client.send_code_request(event.raw_text.strip())
                state.update({'state': 'waiting_code', 'context': {'client': temp_client, 'phone': event.raw_text.strip(), 'hash': send_code.phone_code_hash}})
                await event.reply("✅ Code sent! Enter OTP:")
            
            elif state['state'] == 'waiting_code':
                ctx = state['context']
                await ctx['client'].sign_in(ctx['phone'], event.raw_text.strip(), phone_code_hash=ctx['hash'])
                save_configs(force=True)
                await ctx['client'].disconnect()
                await asyncio.sleep(1)
                await manager.init_user_client(user_id_str, get_user_config(user_id_str))
                del USER_STATES[user_id_str]
                await event.reply("🎉 Login Successful! Use `/start_venture_loop`.")
        except Exception as e:
            await event.reply(f"❌ Error: {e}. Try `/start_login` again.")
            del USER_STATES[user_id_str]

    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_loop(event):
        ok, msg = await manager.start_venture_loop(event.sender_id)
        await event.reply(msg)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_loop(event):
        ok, msg = manager.stop_venture_loop(event.sender_id)
        await event.reply(msg)

    @bot_client.on(events.NewMessage(pattern='/loots'))
    async def loots_command(event):
        stats = get_user_stats(event.sender_id)
        msg = f"💰 **Loot Stats**\nWins: {stats['victories']} | Loss: {stats['defeats']}\nCoins: {stats['coins']} | Gems: {stats['gems']}"
        await event.reply(msg, buttons=[[Button.inline("Refresh", b'refresh_loots')], [Button.inline("Reset", b'reset_loots_confirm')]])

    @bot_client.on(events.CallbackQuery(data=b'refresh_loots'))
    async def refresh_loots(event):
        stats = get_user_stats(event.sender_id)
        msg = f"💰 **Loot Stats**\nWins: {stats['victories']} | Loss: {stats['defeats']}\nCoins: {stats['coins']} | Gems: {stats['gems']}"
        await event.edit(msg, buttons=[[Button.inline("Refresh", b'refresh_loots')], [Button.inline("Reset", b'reset_loots_confirm')]])

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_confirm'))
    async def reset_loots_confirm(event):
        await event.edit("Confirm Reset?", buttons=[[Button.inline("Yes", b'reset_loots_yes'), Button.inline("No", b'refresh_loots')]])

    @bot_client.on(events.CallbackQuery(data=b'reset_loots_yes'))
    async def reset_loots_yes(event):
        USER_STATS[str(event.sender_id)] = {'coins': 0, 'gems': 0, 'victories': 0, 'defeats': 0, 'last_updated': None}
        save_configs(force=True)
        await event.edit("Stats Reset.", buttons=[[Button.inline("Refresh", b'refresh_loots')], [Button.inline("Reset", b'reset_loots_confirm')]])

    print("Bot is running...")
    await bot_client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
