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

# ==========================================================
# ===== CONFIG - MUST BE EDITED BEFORE RUNNING! =====
# ==========================================================
API_ID = 1747534
API_HASH = '5a2684512006853f2e48aca9652d83ea'
BOT_TOKEN = '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y'  # ← CHANGE THIS!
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

SAVE_INTERVAL_SECONDS = 30
last_save_time = 0

# ==========================================================
# ===== Persistence and Utility Functions =====
# ==========================================================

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
                        print(f"User {user_id_str} client re-initialized on attempt {attempt}.")
                        return user_client

                print(f"Connection failed on attempt {attempt}. Retrying...")
                try:
                    await user_client.disconnect()
                except:
                    pass
                await asyncio.sleep(2)

            except Exception as e:
                print(f"Error initializing client for user {user_id_str} attempt {attempt}: {e}")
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

        if not client_data['venture_active']:
            client_data['venture_active'] = True
            print(f"User {user_id_str}: Starting venture loop.")
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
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

        coins = int(coins_match.group(1)) if coins_match else 0
        gems = int(gems_match.group(1)) if gems_match else 0

        if coins > 0 or gems > 0 or result:
            stats['coins'] += coins
            stats['gems'] += gems
            stats['last_updated'] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            save_configs()
            print(f"[{get_user_config(user_id_str)['player_name']}] STATS UPDATED: +{coins} Coins, +{gems} Gems")
        else:
            print(f"[{get_user_config(user_id_str)['player_name']}] WARNING: No parsable data in battle report")

    async def _game_router(self, event, user_id_str, player_name):
        client_data = self.active_clients.get(user_id_str)
        if not client_data or not client_data['venture_active']:
            return

        text = event.raw_text
        lower_text = text.lower()
        config = get_user_config(user_id_str)
        boss_raid_only = config.get('boss_raid_only', False)

        if "click below to verify within 3 min" in lower_text:
            client_data['venture_active'] = False
            await self.main_client.send_message(
                int(user_id_str),
                f"🚨 **SECURITY ALERT for {player_name}:**\nVerification required. Automation stopped."
            )
            return

        if "🎄 You found an" in text:
            await asyncio.sleep(1)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return

        if "timeover, battle terminated" in lower_text:
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
            return

        if "encountered!" in lower_text:
            is_boss = self.is_boss_encounter(text)

            if boss_raid_only and not is_boss:
                await asyncio.sleep(1)
                await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)
                return

            try:
                if event.buttons:
                    fight_button = next((b for row in event.buttons for b in row if b.text == '⚔️ Fight'), None)
                    if fight_button:
                        await event.click(text="⚔️ Fight")
                        await asyncio.sleep(2)
            except Exception as e:
                print(f"Error clicking Fight: {e}")

        elif "BATTLE ARENA" in text:
            await self._handle_battle_turn(event, text, event.message.reply_markup, player_name)

        elif "result" in lower_text:
            await self._parse_battle_report(user_id_str, text)
            await asyncio.sleep(2)
            await client_data['client'].send_message(GAME_BOT_ID, VENTURE_COMMAND)

    async def _handle_battle_turn(self, event, text, buttons, player_name):
        turn_pattern = rf"🌀 Turn: {re.escape(player_name)} \((.*?)\)"
        turn_match = re.search(turn_pattern, text)

        if not turn_match:
            return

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

        await asyncio.sleep(2)

        try:
            if btn_ultimate and ult_cd == 0:
                await event.click(text=btn_ultimate.text)
            elif btn_skill and skill_cd == 0:
                await event.click(text=btn_skill.text)
            elif btn_basic:
                await event.click(text=btn_basic.text)
            else:
                # Target selection phase
                non_target = ['ℹ️ Info', '🏃 Run', '⬅️ Back']
                target_btn = next((b for b in buttons_flat if b.text not in non_target), None)
                if target_btn:
                    await event.click(text=target_btn.text)
        except Exception as e:
            print(f"Battle button error: {e}")

# ==========================================================
# ===== MAIN BOT =====
# ==========================================================

async def main():
    if BOT_TOKEN == '8112631728:AAGOvY8znSmfG3-opbo6AWyEdC7Jdish2_Y':
        print("\n" + "="*50)
        print("WARNING: Using placeholder BOT_TOKEN - CHANGE IT!")
        print("="*50 + "\n")

    load_configs()

    bot_client = TelegramClient('bot_console', API_ID, API_HASH)
    await bot_client.start(bot_token=BOT_TOKEN)

    manager = UserSessionManager(bot_client)

    for uid_str, cfg in USER_CONFIGS.items():
        if cfg.get('session_path') and os.path.exists(cfg['session_path']):
            asyncio.create_task(manager.init_user_client(int(uid_str), cfg))

    def is_owner(event):
        return event.sender_id == OWNER_ID

    # --------------------- SESSION EXPORT / IMPORT (ZIP) ---------------------

    @bot_client.on(events.NewMessage(pattern='/sessionexport'))
    async def export_session(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        if not is_fully_configured(config):
            await event.reply("Cannot export. Complete setup first (/set_name, /set_chat, /start_login)")
            return

        session_path = config['session_path']
        if not os.path.exists(session_path):
            await event.reply("Session file not found.")
            return

        zip_buffer = BytesIO()
        zip_buffer.name = f"venture_session_{user_id_str}_{int(time.time())}.zip"

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.write(session_path, arcname=os.path.basename(session_path))

            config_data = {
                'player_name': config.get('player_name'),
                'chat_id': config.get('chat_id'),
                'boss_raid_only': config.get('boss_raid_only', False),
                'exported_at': datetime.datetime.utcnow().isoformat()
            }
            zf.writestr('config.json', json.dumps(config_data, indent=2))

        zip_buffer.seek(0)

        await event.reply(
            "📦 **Full session backup created**\n\n"
            "Contains:\n• Telegram session\n• Settings (name, chat, boss mode)\n\n"
            "**To restore:** Send ZIP → reply → /sessionimport\n"
            "Then usually just run /start_login",
            file=zip_buffer
        )

    @bot_client.on(events.NewMessage(pattern='/sessionimport'))
    async def import_session(event):
        if not event.is_reply:
            await event.reply("Reply to ZIP file with /sessionimport")
            return

        msg = await event.get_reply_message()
        if not msg.file or not msg.file.name.lower().endswith('.zip'):
            await event.reply("Please reply to a .zip file")
            return

        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        try:
            zip_bytes = await msg.download_media(bytes)
            with zipfile.ZipFile(BytesIO(zip_bytes), 'r') as zf:
                if 'config.json' not in zf.namelist():
                    await event.reply("Missing config.json in ZIP")
                    return

                config_data = json.loads(zf.read('config.json').decode('utf-8'))
                config['player_name'] = config_data.get('player_name')
                config['chat_id'] = config_data.get('chat_id')
                config['boss_raid_only'] = config_data.get('boss_raid_only', False)

                session_name = next((n for n in zf.namelist() if n.endswith('.session')), None)
                if not session_name:
                    await event.reply("No .session file found in ZIP")
                    return

                new_path = os.path.join(SESSION_DIR, f"{user_id_str}_imported.session")
                zf.extract(session_name, SESSION_DIR)
                os.replace(os.path.join(SESSION_DIR, session_name), new_path)
                config['session_path'] = new_path

            save_configs(force=True)

            await event.reply("Trying to connect session...")
            client = await manager.init_user_client(user_id_str, config)

            if client:
                msg = "Session restored and connected ✓"
            else:
                msg = "Session files restored, but connection failed.\nRun /start_login"

            await event.reply(
                f"**Import successful!**\n\n"
                f"Player: {config['player_name']}\n"
                f"Chat: {config['chat_id']}\n"
                f"Boss mode: {'ON' if config['boss_raid_only'] else 'OFF'}\n\n"
                f"{msg}"
            )

        except Exception as e:
            await event.reply(f"Import failed: {str(e)}")

    # ====================== Other existing handlers ======================

    @bot_client.on(events.NewMessage(pattern='/set_name (.*)'))
    async def set_player_name(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        player_name = event.pattern_match.group(1).strip()
        config['player_name'] = player_name
        save_configs(force=True)
        await event.reply(f"✅ **Player Name Set:** `{player_name}`")

    @bot_client.on(events.NewMessage(pattern=r'/set_chat (-?\d+)'))
    async def set_chat_id(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)
        try:
            chat_id = int(event.pattern_match.group(1))
            config['chat_id'] = chat_id
            save_configs(force=True)
            await event.reply(f"✅ **Chat ID Set:** `{chat_id}`")
        except ValueError:
            await event.reply("❌ Invalid Chat ID format")

    @bot_client.on(events.NewMessage(pattern='/start_login'))
    async def start_login(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        session_path = os.path.join(SESSION_DIR, f'{user_id_str}.session')
        config['session_path'] = session_path

        if os.path.exists(session_path):
            await event.reply("Session file found. Trying to connect...")
            client = await manager.init_user_client(user_id_str, config)
            if client:
                await event.reply("Login successful! Ready to go.")
                USER_STATES.pop(user_id_str, None)
            else:
                os.remove(session_path)
                USER_STATES[user_id_str] = {'state': 'waiting_phone'}
                await event.reply("Session corrupted. Please send phone number (+xxxxxxxxxx)")
            return

        USER_STATES[user_id_str] = {'state': 'waiting_phone'}
        await event.reply("New login. Please send your phone number (+xxxxxxxxxx)")

    @bot_client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and e.raw_text[0] != '/'))
    async def login_input_handler(event):
        user_id_str = str(event.sender_id)
        state = USER_STATES.get(user_id_str)
        if not state:
            return

        current = state['state']
        text = event.raw_text.strip()

        if current == 'waiting_phone':
            session_path = get_user_config(user_id_str)['session_path']
            temp_client = TelegramClient(session_path, API_ID, API_HASH)
            await temp_client.connect()

            try:
                code_req = await temp_client.send_code_request(text)
                state.update({
                    'client': temp_client,
                    'phone': text,
                    'code_hash': code_req.phone_code_hash,
                    'state': 'waiting_code'
                })
                await event.reply("Code sent! Enter the code you received:")
            except Exception as e:
                await event.reply(f"Phone error: {e}")
                await temp_client.disconnect()
                USER_STATES.pop(user_id_str, None)

        elif current == 'waiting_code':
            context = state
            try:
                await context['client'].sign_in(context['phone'], text, phone_code_hash=context['code_hash'])

                config = get_user_config(user_id_str)
                config['session_path'] = context['client'].session.filename
                save_configs(force=True)

                await context['client'].disconnect()
                await asyncio.sleep(2)

                client = await manager.init_user_client(user_id_str, config)

                if client:
                    USER_STATES.pop(user_id_str)
                    await event.reply("Login successful! Use /start_venture_loop")
                else:
                    await event.reply("Connection failed after login. Try /start_login again.")

            except Exception as e:
                await event.reply(f"Login failed: {e}")
                USER_STATES.pop(user_id_str, None)

    @bot_client.on(events.NewMessage(pattern='/status'))
    async def check_status(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        session_active = (
            user_id_str in manager.active_clients and
            manager.active_clients[user_id_str]['client'].is_connected()
        )
        venture_active = session_active and manager.active_clients[user_id_str]['venture_active']

        text = "**Status**\n\n"
        text += f"Player: `{config['player_name'] or 'Not set'}`\n"
        text += f"Chat ID: `{config['chat_id'] or 'Not set'}`\n"
        text += f"Session: {'Active' if session_active else 'Inactive'}\n"
        text += f"Venture: {'Running' if venture_active else 'Stopped'}\n"
        text += f"Boss only: {'ON' if config.get('boss_raid_only') else 'OFF'}\n"

        await event.reply(text)

    @bot_client.on(events.NewMessage(pattern='/start_venture_loop'))
    async def start_venture(event):
        user_id_str = str(event.sender_id)
        config = get_user_config(user_id_str)

        if not is_fully_configured(config):
            await event.reply("Incomplete setup. Check with /status")
            return

        if user_id_str not in manager.active_clients:
            client = await manager.init_user_client(user_id_str, config)
            if not client:
                await event.reply("Cannot connect session. Try /start_login")
                return

        success, msg = await manager.start_venture_loop(user_id_str)
        await event.reply(msg)

    @bot_client.on(events.NewMessage(pattern='/stop_venture_loop'))
    async def stop_venture(event):
        success, msg = manager.stop_venture_loop(event.sender_id)
        await event.reply(msg)

    @bot_client.on(events.NewMessage(pattern='/boss_mode'))
    async def boss_mode_toggle(event):
        config = get_user_config(event.sender_id)
        new_value = not config.get('boss_raid_only', False)
        config['boss_raid_only'] = new_value
        save_configs(force=True)
        status = "ON" if new_value else "OFF"
        await event.reply(f"Boss-only mode is now **{status}**")

    print("Bot started!")
    await bot_client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
