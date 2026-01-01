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
USER_STATS = {}
USER_LOGS = {} # New: Stores logs in memory for display

CONFIG_FILE = os.path.join(SESSION_DIR, 'configs.db')
STATS_FILE = os.path.join(SESSION_DIR, 'stats.db')

SAVE_INTERVAL_SECONDS = 30
last_save_time = 0

# ==========================================================
# ===== Logging System =====
# ==========================================================

def add_log(user_id, message, type="INFO"):
    """Adds a log entry to the user's memory buffer."""
    user_id_str = str(user_id)
    if user_id_str not in USER_LOGS:
        USER_LOGS[user_id_str] = deque(maxlen=50) # Keep last 50 lines in memory
    
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    icon = "❌" if type == "ERROR" else "ℹ️"
    entry = f"[{timestamp}] {icon} {message}"
    
    USER_LOGS[user_id_str].append(entry)
    print(f"[{user_id_str}] {message}") # Still print to console

def get_logs_text(user_id, filter_error=False):
    """Retrieves logs as a string."""
    user_id_str = str(user_id)
    if user_id_str not in USER_LOGS or not USER_LOGS[user_id_str]:
        return "📭 No logs recorded yet."
    
    logs = list(USER_LOGS[user_id_str])
    if filter_error:
        logs = [l for l in logs if "❌" in l]
        if not logs:
            return "✅ No errors found in recent logs."
            
    return "\n".join(logs)

def clear_logs(user_id):
    user_id_str = str(user_id)
    if user_id_str in USER_LOGS:
        USER_LOGS[user_id_str].clear()

# ==========================================================
# ===== Persistence =====
# ==========================================================

def load_configs():
    global USER_CONFIGS, USER_STATS
    try:
        with shelve.open(CONFIG_FILE) as db:
            USER_CONFIGS = {k: v for k, v in db.items()} 
        with shelve.open(STATS_FILE) as db:
            USER_STATS = {k: v for k, v in db.items()} 
        print(f"Loaded {len(USER_CONFIGS)} configs and {len(USER_STATS)} stats.")
    except Exception as e:
        print(f"Warning: Could not load DB: {e}")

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
        print(f"Error saving DB: {e}")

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
        USER_STATS[user_id_str] = {'coins': 0, 'gems': 0, 'victories': 0, 'defeats': 0, 'last_updated': None}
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

        # Clean up existing connection if present
        if user_id_str in self.active_clients:
            if self.active_clients[user_id_str]['client'].is_connected():
                return self.active_clients[user_id_str]['client']
            else:
                try:
                    await self.active_clients[user_id_str]['client'].disconnect()
                except:
                    pass
                del self.active_clients[user_id_str]

        for attempt in range(1, 3):
            try:
                user_client = TelegramClient(session_path, API_ID, API_HASH)
                await user_client.connect() 
                
                if await user_client.is_user_authorized():
                    await asyncio.sleep(1) 
                    self.register_game_handlers(user_client, user_id_str)
                    
                    self.active_clients[user_id_str] = {
                        'client': user_client,
                        'active': True,
                        'venture_active': False 
                    }
                    add_log(user_id_str, "Client Connected Successfully.")
                    return user_client
                else:
                    add_log(user_id_str, "Session file exists but is not authorized.", "ERROR")
                    return None
                
            except Exception as e:
                add_log(user_id_str, f"Connection attempt {attempt} failed: {e}", "ERROR")
                await asyncio.sleep(2)
        
        return None
        
    def register_game_handlers(self, user_client, user_id_str):
        player_name = get_user_config(user_id_str)['player_name']
        chat_id = get_user_config(user_id_str)['chat_id']
        
        async def handle_game_message(event):
            await self._game_router(event, user_id_str, player_name)
        
        if chat_id:
            user_client.add_event_handler(handle_game_message, events.NewMessage(from_users=GAME_BOT_ID, chats=chat_id))
            user_client.add_event_handler(handle_game_message, events.MessageEdited(from_users=GAME_BOT_ID, chats=chat_id))

    async def start_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['client'].is_connected():
            return False, "User session is not active."

        if not client_data['venture_active']:
            client_data['venture_active'] = True
            add_log(user_id_str, "Starting Venture Loop.")
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return True, "Venture automation started."
        return False, "Automation already active."

    def stop_venture_loop(self, user_id):
        user_id_str = str(user_id)
        client_data = self.active_clients.get(user_id_str)
        if client_data and client_data['venture_active']:
            client_data['venture_active'] = False
            add_log(user_id_str, "Stopping Venture Loop.")
            return True, "Venture automation stopped."
        return False, "Automation already inactive."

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
            add_log(user_id_str, f"Battle End: {result.capitalize() if result else '?'} | +{coins} Coins, +{gems} Gems")

    async def _game_router(self, event, user_id_str, player_name):
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        text = event.raw_text
        lower_text = text.lower()
        config = get_user_config(user_id_str)

        # Security Check
        if "click below to verify within 3 min" in lower_text:
            add_log(user_id_str, "SECURITY CHECK DETECTED! Stopping loop.", "ERROR")
            client_data['venture_active'] = False
            await self.main_client.send_message(int(user_id_str), f"🚨 **VERIFICATION REQUIRED FOR {player_name}** 🚨\nLoop stopped.")
            return
        
        if "🎄 You found an" in text:
            add_log(user_id_str, "Event item found. Continuing.")
            await asyncio.sleep(1)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return

        if "timeover, battle terminated" in lower_text:
            add_log(user_id_str, "Battle timeout. Restarting venture.")
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

        # Encounters
        if "encountered!" in lower_text:
            is_boss = "Boss monster" in text or "Passive:" in text
            
            if config.get('boss_raid_only', False) and not is_boss:
                add_log(user_id_str, "Skipping Normal Monster (Boss Mode On).")
                await asyncio.sleep(1) 
                await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND) 
                return
            
            add_log(user_id_str, f"Encountered {'BOSS' if is_boss else 'Monster'}. Fighting.")
            if event.buttons:
                await event.click(text="⚔️ Fight")
                await asyncio.sleep(2) 
        
        elif "BATTLE ARENA" in text:
            await self._handle_battle_turn(event, text, event.message.reply_markup, player_name, user_id_str)

        elif "result" in lower_text:
            await self._parse_battle_report(user_id_str, text)
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

    async def _handle_battle_turn(self, event, text, buttons, player_name, user_id_str):
        turn_match = re.search(rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)", text)
        if not turn_match or not buttons: return

        char_name = turn_match.group(1).strip()
        add_log(user_id_str, f"Turn: {char_name}")

        buttons_flat = [b for row in buttons.rows for b in row.buttons]
        btn_ult = next((b for b in buttons_flat if 'Ultimate' in b.text), None)
        btn_skill = next((b for b in buttons_flat if 'Skill' in b.text), None)
        btn_basic = next((b for b in buttons_flat if 'Basic' in b.text), None)
        
        await asyncio.sleep(2) 
        
        try:
            if btn_ult or btn_skill or btn_basic:
                # Attack Logic
                status_match = re.search(rf".*?{re.escape(char_name)} \((\d+) / (\d+)\)", text)
                if status_match:
                    skill_cd, ult_cd = int(status_match.group(1)), int(status_match.group(2))
                    
                    if btn_ult and ult_cd == 0:
                        await event.click(text=btn_ult.text)
                    elif btn_skill and skill_cd == 0:
                        await event.click(text=btn_skill.text)
                    elif btn_basic:
                        await event.click(text=btn_basic.text)
            else:
                # Target Logic
                target = next((b for b in buttons_flat if b.text not in ['ℹ️ Info', '🏃 Run', '⬅️ Back']), None)
                if target:
                    await event.click(text=target.text)
        except Exception as e:
            add_log(user_id_str, f"Error clicking button: {e}", "ERROR")

# ==========================================================
# ===== MAIN BOT INTERFACE =====
# ==========================================================

async def main():
    load_configs()
    print("Starting Controller Bot...")
    bot_client = TelegramClient('bot_console', API_ID, API_HASH)
    await bot_client.start(bot_token=BOT_TOKEN)
    manager = UserSessionManager(bot_client)
    
    # Auto-connect existing sessions
    for user_id_str, config in USER_CONFIGS.items():
        if is_fully_configured(config):
            asyncio.create_task(manager.init_user_client(user_id_str, config))

    # --- Session Management (ZIP Support) ---

    @bot_client.on(events.NewMessage(pattern='/sessionexport'))
    async def export_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        if not is_fully_configured(config):
            await event.reply("❌ **Error:** No active session or config to export.")
            return

        await event.reply("📦 **Archiving Session...**")
        
        try:
            # Create ZIP in memory
            mem_zip = BytesIO()
            with zipfile.ZipFile(mem_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                # 1. Add Config JSON
                json_data = json.dumps({
                    'player_name': config['player_name'],
                    'chat_id': config['chat_id']
                }, indent=4)
                zf.writestr('config.json', json_data)
                
                # 2. Add Session File
                if os.path.exists(config['session_path']):
                    zf.write(config['session_path'], arcname='user_session.session')
            
            mem_zip.seek(0)
            mem_zip.name = f"backup_{config['player_name']}.zip"
            
            await event.reply(
                "✅ **Session Exported!**\nThis ZIP contains your Session File and Config.\n"
                "Reply to this file with `/sessionimport` on any bot to restore **without logging in again**.",
                file=mem_zip
            )
        except Exception as e:
            await event.reply(f"❌ Export Failed: {e}")

    @bot_client.on(events.NewMessage(pattern='/sessionimport', incoming=True))
    async def import_session(event):
        if not event.is_reply:
            await event.reply("❌ Reply to the `.zip` file with `/sessionimport`.")
            return
        
        reply_msg = await event.get_reply_message()
        if not reply_msg.file or not reply_msg.file.name.endswith('.zip'):
            await event.reply("❌ Please reply to a Valid ZIP file.")
            return

        user_id_str = str(event.sender_id)
        await event.reply("🔄 **Processing Import...**")

        try:
            # Download to memory
            zip_bytes = await reply_msg.download_media(bytes)
            with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
                # Check contents
                file_names = zf.namelist()
                if 'config.json' not in file_names or 'user_session.session' not in file_names:
                    await event.reply("❌ Invalid ZIP: Must contain `config.json` and `user_session.session`.")
                    return

                # 1. Read Config
                with zf.open('config.json') as f:
                    data = json.loads(f.read().decode('utf-8'))
                
                # 2. Extract and Save Session
                new_session_path = os.path.join(SESSION_DIR, f"{user_id_str}.session")
                with zf.open('user_session.session') as source, open(new_session_path, "wb") as target:
                    target.write(source.read())

            # 3. Update internal config
            config = get_user_config(user_id_str)
            config['player_name'] = data.get('player_name')
            config['chat_id'] = int(data.get('chat_id'))
            config['session_path'] = new_session_path
            save_configs(force=True)

            # 4. Connect immediately
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await event.reply(f"🎉 **Import Successful!**\nLogged in as: `{config['player_name']}`\nSession is active. Start loop with `/start_venture_loop`.")
            else:
                await event.reply("⚠️ Import processed, but connection failed. The session file might be revoked or invalid.")

        except Exception as e:
            await event.reply(f"❌ Import Error: {e}")

    # --- Log Management with Grid Buttons ---

    async def get_log_panel(user_id_str):
        name = get_user_config(user_id_str)['player_name'] or "Unknown"
        logs_txt = get_logs_text(user_id_str)
        
        text = f"📜 **Activity Log for {name}**\n"
        text += "━━━━━━━━━━━━━━━━━━━━━━\n"
        text += logs_txt + "\n"
        text += "━━━━━━━━━━━━━━━━━━━━━━\n"
        text += f"Last Check: {datetime.datetime.now().strftime('%H:%M:%S')}"
        
        buttons = [
            [Button.inline("Refresh 🌀", data=b'log_refresh'), Button.inline("Errors 📜", data=b'log_errors')],
            [Button.inline("Restart log 🪵", data=b'log_clear')],
            [Button.inline("Download log ⬇️", data=b'log_download')],
            [Button.inline("Delete 🗑️", data=b'log_delete')]
        ]
        return text, buttons

    @bot_client.on(events.NewMessage(pattern='/logs'))
    async def view_logs(event):
        user_id_str = str(event.sender_id)
        text, buttons = await get_log_panel(user_id_str)
        await event.reply(text, buttons=buttons)

    @bot_client.on(events.CallbackQuery(pattern=b'log_.*'))
    async def log_callback(event):
        user_id_str = str(event.sender_id)
        data = event.data.decode('utf-8')
        
        if data == 'log_delete':
            await event.delete()
            return
        
        if data == 'log_clear':
            clear_logs(user_id_str)
            text, buttons = await get_log_panel(user_id_str)
            await event.edit(text, buttons=buttons)
            await event.answer("Logs cleared.")
            return

        if data == 'log_download':
            logs = list(USER_LOGS.get(user_id_str, []))
            if not logs:
                await event.answer("No logs to download.", alert=True)
                return
            
            file_content = "\n".join(logs).encode('utf-8')
            f = BytesIO(file_content)
            f.name = f"logs_{user_id_str}.txt"
            await event.reply("⬇️ **Full Log History**", file=f)
            await event.answer("Sending file...")
            return

        # Refresh or Errors
        if data == 'log_errors':
            logs_txt = get_logs_text(user_id_str, filter_error=True)
            header = "📜 **Error Log Report**\n━━━━━━━━━━━━━━━━\n"
        else:
            logs_txt = get_logs_text(user_id_str, filter_error=False)
            header = f"📜 **Activity Log**\n━━━━━━━━━━━━━━━━\n"
            
        text = header + logs_txt + f"\n━━━━━━━━━━━━━━━━\nUpdated: {datetime.datetime.now().strftime('%H:%M:%S')}"
        
        buttons = [
            [Button.inline("Refresh 🌀", data=b'log_refresh'), Button.inline("Errors 📜", data=b'log_errors')],
            [Button.inline("Restart log 🪵", data=b'log_clear')],
            [Button.inline("Download log ⬇️", data=b'log_download')],
            [Button.inline("Delete 🗑️", data=b'log_delete')]
        ]
        
        try:
            await event.edit(text, buttons=buttons)
        except Exception:
            pass # Ignore if text hasn't changed
        await event.answer("Refreshed")

    # --- Standard Commands (Setup & Control) ---

    @bot_client.on(events.NewMessage(pattern='/start_login'))
    async def start_login(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
        config['session_path'] = session_path
        
        if os.path.exists(session_path):
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await event.reply("✅ **Session Valid!** Logged in.")
                return
            else:
                os.remove(session_path)

        USER_STATES[user_id_str] = {'state': 'waiting_phone'}
        await event.reply("⚠️ **New Login:** Enter phone number (e.g., `+123456789`).")

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith('/')))
    async def login_input(event):
        user_id_str = str(event.sender_id)
        state = USER_STATES.get(user_id_str)
        if not state: return

        try:
            if state['state'] == 'waiting_phone':
                path = get_user_config(user_id_str)['session_path']
                tc = TelegramClient(path, API_ID, API_HASH)
                await tc.connect()
                res = await tc.send_code_request(event.raw_text)
                state.update({'client': tc, 'phone': event.raw_text, 'hash': res.phone_code_hash, 'state': 'waiting_code'})
                await event.reply("✅ Code sent! Enter OTP.")

            elif state['state'] == 'waiting_code':
                tc = state['client']
                await tc.sign_in(state['phone'], event.raw_text, phone_code_hash=state['hash'])
                config = get_user_config(user_id_str)
                config['session_path'] = tc.session.filename
                save_configs(force=True)
                await tc.disconnect()
                await asyncio.sleep(1)
                
                if await manager.init_user_client(user_id_str, config):
                    del USER_STATES[user_id_str]
                    await event.reply("🎉 **Login Success!**")
                else:
                    await event.reply("❌ Login failed after code.")
        except Exception as e:
            await event.reply(f"❌ Error: {e}. Try `/start_login` again.")
            if user_id_str in USER_STATES: del USER_STATES[user_id_str]

    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_name(event):
        get_user_config(str(event.sender_id))['player_name'] = event.pattern_match.group(1).strip()
        save_configs(force=True)
        await event.reply("✅ Name updated.")

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat(event):
        get_user_config(str(event.sender_id))['chat_id'] = int(event.pattern_match.group(1))
        save_configs(force=True)
        await event.reply("✅ Chat ID updated.")

    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_loop(event):
        res, msg = await manager.start_venture_loop(str(event.sender_id))
        await event.reply(msg)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_loop(event):
        res, msg = manager.stop_venture_loop(str(event.sender_id))
        await event.reply(msg)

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

    print("Bot Running. Use /start_login or /sessionimport to begin.")
    await bot_client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
