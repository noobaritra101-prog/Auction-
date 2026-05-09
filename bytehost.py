import os
import sys
import shutil
import asyncio
import zipfile
import re
import time
import json 
import psutil
import platform
import ast
import uuid
from pyrogram import Client, filters, idle, StopPropagation
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BotCommand
import db

# RAM Limiter logic (Only works on Linux/Unix VPS environments)
try:
    import resource
    HAS_RESOURCE = True
except ImportError:
    HAS_RESOURCE = False

# --- CONFIGURATION & STATE ---
API_ID = "26759620"        
API_HASH = "e5c2cfff7011b7fee949ed8293bafde8"    
BOT_TOKEN = "8711300190:AAFJDUtVRfFK6kLeJ6pLA820Oz_1Oa4XuQw" 
ADMIN_IDS = [5716292610]        

# 🚨 CLOUD BACKUP CHANNEL 🚨
BACKUP_CHANNEL_ID = "@main_group_for_backup"

# Initialize Client
app = Client(
    "ByteHostBot", 
    api_id=API_ID, 
    api_hash=API_HASH, 
    bot_token=BOT_TOKEN, 
    in_memory=True
)

# SYSTEM & RUN STATE TRACKING
BOT_START_TIME = time.time()
ACTIVE_PROCESSES = {} 
RUNNING_SCRIPTS = {} 
EDIT_STATES = {} 
RENAME_STATES = {} 
VIEW_STATES = {}
PENDING_INVITES = {}
USER_CWD = {} # Tracks the current working directory for file uploads
BASE_DIR = "./projects"
MAINTENANCE_MODE = False

psutil.cpu_percent(interval=None) # Start async CPU monitoring

# --- BACKUP CONFIGURATION ---
BACKUP_INTERVAL_MINS = 40
LAST_BACKUP_TIME = time.time()

if os.path.exists("backup_config.json"):
    try:
        with open("backup_config.json", "r") as f: BACKUP_INTERVAL_MINS = json.load(f).get("interval", 40)
    except Exception: pass

# ==========================================
# 0. FAST COLLABORATION & STATE MANAGERS
# ==========================================
def get_collabs():
    if os.path.exists("collabs.json"):
        try:
            with open("collabs.json", "r") as f: return json.load(f)
        except Exception: pass
    return {}

def save_collabs(data):
    with open("collabs.json", "w") as f: json.dump(data, f)

def resolve_project_owner(user_id, active_proj_string):
    if active_proj_string and "@" in active_proj_string:
        owner_id, proj = active_proj_string.split("@", 1)
        return int(owner_id), proj
    return user_id, active_proj_string

def get_user_dir(user_id): return os.path.join(BASE_DIR, f"user_{user_id}")
def get_project_dir(owner_id, project_name): return os.path.join(get_user_dir(owner_id), project_name)

def log_collab_event(owner_id, proj_name, action_user, action_desc):
    log_path = os.path.join(get_project_dir(owner_id, proj_name), "collab_audit.log")
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        role = "Owner" if int(owner_id) == int(action_user) else "Collaborator"
        with open(log_path, "a", encoding="utf-8") as f: 
            f.write(f"[{timestamp}] {role} {action_user}: {action_desc}\n")
    except Exception: pass

def save_running_state():
    state = {str(k): v for k, v in RUNNING_SCRIPTS.items()}
    try:
        with open("active_runs.json", "w") as f: json.dump(state, f)
    except Exception: pass

def load_running_state():
    if os.path.exists("active_runs.json"):
        try:
            with open("active_runs.json", "r") as f: return json.load(f)
        except Exception: pass
    return {}

# ==========================================
# 1. MIDDLEWARE (MAINTENANCE & TEXT EDITOR)
# ==========================================
@app.on_message(group=-2)
async def maintenance_check_msg(client: Client, message: Message):
    global MAINTENANCE_MODE
    if MAINTENANCE_MODE and message.from_user and message.from_user.id not in ADMIN_IDS:
        if (message.text and message.text.startswith("/")) or message.document:
            await message.reply_text("⚠️ **Mᴀɪɴᴛᴇɴᴀɴᴄᴇ Mᴏᴅᴇ ɪs ᴀᴄᴛɪᴠᴇ.**\nBʏᴛᴇ Hᴏsᴛ ɪs ᴄᴜʀʀᴇɴᴛʟʏ ᴜɴᴅᴇʀɢᴏɪɴɢ ᴜᴘᴅᴀᴛᴇs.")
        raise StopPropagation

@app.on_message(filters.text & filters.private, group=-1)
async def handle_text_states(client: Client, message: Message):
    user_id = message.from_user.id
    if user_id in EDIT_STATES:
        if message.text.startswith("/"):
            if message.text.strip().lower() == "/cancel":
                del EDIT_STATES[user_id]
                await message.reply_text("🚫 **Eᴅɪᴛ Cᴀɴᴄᴇʟᴇᴅ.**")
                raise StopPropagation
            else:
                del EDIT_STATES[user_id]
                await message.reply_text("🚫 **Eᴅɪᴛ ᴀʙᴏʀᴛᴇᴅ ᴅᴜᴇ ᴛᴏ ᴄᴏᴍᴍᴀɴᴅ ᴇxᴇᴄᴜᴛɪᴏɴ.**")
                return
        state = EDIT_STATES[user_id]
        try:
            with open(state["path"], "w", encoding="utf-8") as f: f.write(message.text)
            log_collab_event(state["owner_id"], state["proj_name"], user_id, f"Edited code in: {state['rel_path']}")
            await message.reply_text(f"✅ **Fɪʟᴇ `{state['rel_path']}` sᴀᴠᴇᴅ!**")
        except Exception as e: await message.reply_text(f"❌ **Eʀʀᴏʀ:**\n`{e}`")
        del EDIT_STATES[user_id]
        raise StopPropagation

    elif user_id in RENAME_STATES:
        if message.text.startswith("/"):
            if message.text.strip().lower() == "/cancel":
                del RENAME_STATES[user_id]
                await message.reply_text("🚫 **Rᴇɴᴀᴍᴇ Cᴀɴᴄᴇʟᴇᴅ.**")
                raise StopPropagation
            else:
                del RENAME_STATES[user_id]
                await message.reply_text("🚫 **Rᴇɴᴀᴍᴇ ᴀʙᴏʀᴛᴇᴅ ᴅᴜᴇ ᴛᴏ ᴄᴏᴍᴍᴀɴᴅ ᴇxᴇᴄᴜᴛɪᴏɴ.**")
                return
        state = RENAME_STATES.pop(user_id)
        old_path = state["path"]
        new_name = message.text.strip()
        if "/" in new_name or "\\" in new_name or ".." in new_name:
            await message.reply_text("❌ **Iɴᴠᴀʟɪᴅ ғɪʟᴇ ɴᴀᴍᴇ.**")
            raise StopPropagation
        new_path = os.path.join(os.path.dirname(old_path), new_name)
        if os.path.exists(new_path):
            await message.reply_text("❌ **Fɪʟᴇ ᴀʟʀᴇᴀᴅʏ ᴇxɪsᴛs!**")
            raise StopPropagation
        try:
            os.rename(old_path, new_path)
            log_collab_event(state["owner_id"], state["proj_name"], user_id, f"Renamed {state['rel_path']} to {new_name}")
            await message.reply_text(f"✅ **Rᴇɴᴀᴍᴇᴅ ᴛᴏ `{new_name}` sᴜᴄssᴇssғᴜʟʟʏ!**")
        except Exception as e: await message.reply_text(f"❌ **Eʀʀᴏʀ:**\n`{e}`")
        raise StopPropagation

@app.on_callback_query(group=-1)
async def maintenance_check_cb(client: Client, callback: CallbackQuery):
    global MAINTENANCE_MODE
    if MAINTENANCE_MODE and callback.from_user.id not in ADMIN_IDS:
        await callback.answer("⚠️ Maintenance Mode is active.", show_alert=True)
        raise StopPropagation

# ==========================================
# 2. HELPER FUNCTIONS
# ==========================================
def safe_text(text):
    if text is None: return ""
    try: return str(text).encode('utf-8', 'replace').decode('utf-8')
    except Exception: return str(text)

def get_running_scripts(owner_id):
    return [RUNNING_SCRIPTS[k] for k, p in ACTIVE_PROCESSES.items() if k.startswith(f"{owner_id}:") and p.returncode is None]

def generate_tree(dir_path, prefix=""):
    tree_str = ""
    try: items = os.listdir(dir_path)
    except PermissionError: return ""
    items = [i for i in items if i not in ['venv', '__pycache__', '.git'] and not i.startswith('.')]
    items.sort()
    for i, item in enumerate(items):
        path = os.path.join(dir_path, item)
        is_last = (i == len(items) - 1)
        connector = "└── " if is_last else "├── "
        tree_str += f"{prefix}{connector}{item}\n"
        if os.path.isdir(path): tree_str += generate_tree(path, prefix + ("    " if is_last else "│   "))
    return tree_str

def get_progress_bar(percentage, length=10):
    filled = int((percentage / 100) * length)
    return "▰" * filled + "▱" * (length - filled)

def format_uptime(seconds):
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"

def get_file_icon(filename):
    ext = filename.lower().split('.')[-1] if '.' in filename else ""
    icons = {'py': '🐍', 'txt': '📄', 'log': '📜', 'env': '🔑', 'json': '⚙️', 'yaml': '⚙️', 'yml': '⚙️', 'zip': '🗜️'}
    return icons.get(ext, '📄')

def get_maintenance_text():
    status_icon = "🟢 Eɴᴀʙʟᴇᴅ" if MAINTENANCE_MODE else "🔴 Dɪsᴀʙʟᴇᴅ"
    return (f"ι Mᴏɴᴀʀᴄʜ 🪼:\n━━━━━━━━━━━━━━━━━━━━\n🔧 Mᴀɪɴᴛᴇɴᴀɴᴄᴇ Sʏsᴛᴇᴍ\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📡 Sᴛᴀᴛᴜs   • {status_icon}\n🔒 Aᴄᴄᴇss   • Aᴅᴍɪɴ Oɴʟʏ\n⚙️ Sᴄʀɪᴘᴛs   • Rᴜɴɴɪɴɢ\n━━━━━━━━━━━━━━━━━━━━")

def get_maintenance_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 Eɴᴀʙʟᴇ", callback_data="maint_enable"), InlineKeyboardButton("🔴 Dɪsᴀʙʟᴇ", callback_data="maint_disable")],
        [InlineKeyboardButton("❌ Cʟᴏsᴇ", callback_data="maint_close")]
    ])

async def generate_dashboard_text(client: Client, view="system"):
    header = "━━━━━━━━━━━━━━━━━━━━\n🌐 **Bʏᴛᴇ Hᴏsᴛ Cʟᴏᴜᴅ OS • v4.0**\n━━━━━━━━━━━━━━━━━━━━\n\n"
    content = ""
    
    if view == "files":
        def _get_files_content():
            text = "📂 **Nᴇᴛᴡᴏʀᴋ Fɪʟᴇ Aʀᴄʜɪᴛᴇᴄᴛᴜʀᴇ**\n━━━━━━━━━━━━━━━━━━\n"
            users = db.get_all_users()
            if not users: return text + "*(No active projects)*\n\n"
            for u_id in users:
                user_dir = get_user_dir(u_id)
                if not os.path.exists(user_dir): continue
                projects = [f for f in os.listdir(user_dir) if os.path.isdir(os.path.join(user_dir, f))]
                if not projects: continue
                text += f"👤 [User {u_id}](tg://user?id={u_id})\n"
                for proj in projects:
                    text += f" ├── 📂 {proj}/\n"
                    files = [f for f in os.listdir(os.path.join(user_dir, proj)) if f.endswith('.py')]
                    for file in files:
                        status = "🟢" if f"{u_id}:{proj}:{file}" in ACTIVE_PROCESSES else "⚪"
                        text += f" │   └── {status} {file}\n"
            return text + "\n"
        
        content = await asyncio.to_thread(_get_files_content)

    elif view == "system":
        active_deployments = len([k for k, p in ACTIVE_PROCESSES.items() if p.returncode is None])
        cpu_percent = psutil.cpu_percent(interval=None) 
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        content += (
            "📊 **Sʏsᴛᴇᴍ Vɪᴛᴀʟs**\n━━━━━━━━━━━━━━━━━━\n"
            f"⚡ **Cᴘᴜ**  {get_progress_bar(cpu_percent)} {cpu_percent}%\n"
            f"📟 **Rᴀᴍ**  {get_progress_bar(ram.percent)} {ram.percent}%\n"
            f"💾 **Dɪꜱᴋ** {get_progress_bar(disk.percent)} {disk.percent}%\n\n"
            "⚙️ **Rᴜɴᴛɪᴍᴇ & Nᴇᴛᴡᴏʀᴋ**\n━━━━━━━━━━━━━━━━━━\n"
            f"⏱️ **Uᴘᴛɪᴍᴇ** → {format_uptime(time.time() - BOT_START_TIME)}\n"
            f"📦 **Aᴄᴛɪᴠᴇ Dᴇᴘʟᴏʏᴍᴇɴᴛꜱ** → {active_deployments:02d}\n"
            f"☁️ **Aᴜᴛᴏ-Bᴀᴄᴋᴜᴘ** → Eᴠᴇʀʏ {BACKUP_INTERVAL_MINS} Mɪɴs\n"
        )
    return safe_text(header + content)

async def render_view_page(msg_or_cb, user_id):
    state = VIEW_STATES.get(user_id)
    if not state: 
        if isinstance(msg_or_cb, CallbackQuery): await msg_or_cb.answer("Session expired.", show_alert=True)
        return
        
    page = state["page"]
    chunks = state["chunks"]
    rel_path = state["rel_path"]
    
    header_text = f"📖 **{rel_path}** (Page {page+1}/{len(chunks)}){chr(10)}"
    code_text = safe_text(chunks[page])
    final_text = header_text + "```python" + chr(10) + code_text + chr(10) + "```"
    
    kb = []
    nav_row = []
    if page > 0: nav_row.append(InlineKeyboardButton("⬅️ Prev", callback_data="view_prev"))
    if page < len(chunks) - 1: nav_row.append(InlineKeyboardButton("Next ➡️", callback_data="view_next"))
    if nav_row: kb.append(nav_row)
    kb.append([InlineKeyboardButton("❌ Close Viewer", callback_data="view_close")])
    
    if isinstance(msg_or_cb, CallbackQuery):
        if msg_or_cb.message.text:
            await msg_or_cb.message.edit_text(final_text, reply_markup=InlineKeyboardMarkup(kb))
        else:
            await msg_or_cb.message.reply_text(final_text, reply_markup=InlineKeyboardMarkup(kb))
    else:
        await msg_or_cb.reply_text(final_text, reply_markup=InlineKeyboardMarkup(kb))

# ==========================================
# 3. ☁️ TELEGRAM CLOUD RESTORE & BACKUP
# ==========================================
async def restore_system(client):
    try: msg = await client.send_message(ADMIN_IDS[0], "☁️ **Cʜᴇᴄᴋɪɴɢ ʙᴀᴄᴋᴜᴘs...**")
    except: msg = None

    try:
        chat = await client.get_chat(BACKUP_CHANNEL_ID)
        if chat.pinned_message:
            full_msg = await client.get_messages(BACKUP_CHANNEL_ID, chat.pinned_message.id)
            if full_msg.document and full_msg.document.file_name == "system_backup.zip":
                if msg: await msg.edit_text("📥 **Rᴇsᴛᴏʀɪɴɢ Bʏᴛᴇ Hᴏsᴛ Sʏsᴛᴇᴍ...**")
                file_path = await client.download_media(full_msg.document)
                
                def _extract():
                    with zipfile.ZipFile(file_path, 'r') as zip_ref: zip_ref.extractall(".")
                    os.remove(file_path)
                await asyncio.to_thread(_extract)
                
                if msg: await msg.edit_text("✅ **Rᴇsᴛᴏʀᴇ Cᴏᴍᴘʟᴇᴛᴇ!**")
                return
        if msg: await msg.edit_text("ℹ️ Nᴏ ʙᴀᴄᴋᴜᴘ ғᴏᴜɴᴅ. Sᴛᴀʀᴛɪɴɢ ғʀᴇsʜ.")
    except Exception as e:
        if msg: await msg.edit_text(f"⚠️ **Rᴇsᴛᴏʀᴇ Fᴀɪʟᴇᴅ:**\n`{e}`")

async def perform_backup(client, status_msg=None):
    global LAST_BACKUP_TIME
    LAST_BACKUP_TIME = time.time()
    zip_path = "system_backup.zip"
    try:
        def _zip_files():
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for db_file in ["runner_panel.db", "active_runs.json", "collabs.json", "backup_config.json"]:
                    if os.path.exists(db_file): zipf.write(db_file)
                for file in os.listdir("."):
                    if file.endswith((".session", ".session-journal")): zipf.write(file)
                if os.path.exists("projects"):
                    for root, _, files in os.walk("projects"):
                        if 'venv' in root or '__pycache__' in root or '.git' in root: continue
                        for file in files: zipf.write(os.path.join(root, file))
        await asyncio.to_thread(_zip_files)
        
        chat = await client.get_chat(BACKUP_CHANNEL_ID)
        if chat.pinned_message: await client.delete_messages(BACKUP_CHANNEL_ID, chat.pinned_message.id)
        
        sent_msg = await client.send_document(BACKUP_CHANNEL_ID, document=zip_path, caption=f"☁️ **Bʏᴛᴇ Hᴏsᴛ Bᴀᴄᴋᴜᴘ**\n📅 {time.strftime('%Y-%m-%d %H:%M:%S')}")
        os.remove(zip_path)
        await sent_msg.pin(disable_notification=True)
        if status_msg: await status_msg.edit_text("✅ **Bᴀᴄᴋᴜᴘ sᴀᴠᴇᴅ ᴛᴏ Cʟᴏᴜᴅ!**")
    except Exception as e:
        if status_msg: await status_msg.edit_text(f"❌ **Bᴀᴄᴋᴜᴘ Fᴀɪʟᴇᴅ:**\n`{e}`")

async def auto_backup_loop(client):
    global LAST_BACKUP_TIME
    while True:
        await asyncio.sleep(60) 
        if time.time() - LAST_BACKUP_TIME >= BACKUP_INTERVAL_MINS * 60:
            await perform_backup(client)

# ==========================================
# 4. 🚨 ANIMATED DEPLOYMENT & AUTO-HEAL
# ==========================================
async def read_stdout(process, client, chat_id, project_dir, owner_id, rel_path, attempted_modules):
    process_key = f"{owner_id}:{os.path.basename(project_dir)}:{rel_path}"
    log_file_path = os.path.join(project_dir, "run.log")
    pip_bin = os.path.join(os.path.abspath(project_dir), "venv", "bin", "pip")

    while True:
        try:
            line = await asyncio.wait_for(process.stdout.readline(), timeout=1.5)
            if not line: break 
            decoded = line.decode('utf-8', errors='ignore').strip()
            if decoded:
                with open(log_file_path, "a", encoding="utf-8") as f: f.write(decoded + "\n")
                
                match = re.search(r"No module named '([^']+)'", decoded)
                if match:
                    module = match.group(1)
                    if module in attempted_modules: continue
                    attempted_modules.add(module)
                    
                    pkg_map = {"dotenv": "python-dotenv", "bs4": "beautifulsoup4", "cv2": "opencv-python", "yaml": "pyyaml", "PIL": "Pillow", "telebot": "pyTelegramBotAPI"}
                    pkg = pkg_map.get(module, module)
                    
                    msg = await client.send_message(chat_id, f"📡 𝗔𝗨𝗧𝗢-𝗛𝗘𝗔𝗟 𝗜𝗡𝗜𝗧𝗜𝗔𝗧𝗘𝗗...\n└─ missing module detected: `{pkg}`\n└─ installing dependencies...")
                    proc = await asyncio.create_subprocess_shell(f"{pip_bin} install {pkg}")
                    await proc.wait()
                    
                    await msg.edit_text(f"📡 𝗔𝗨𝗧𝗢-𝗛𝗘𝗔𝗟 𝗜𝗡𝗜𝗧𝗜𝗔𝗧𝗘𝗗...\n└─ missing module detected: `{pkg}`\n└─ resolving packages ✓\n\n🔁 Restarting script...")
                    if process.returncode is None:
                        process.terminate()
                        await process.wait() 
                    
                    await asyncio.sleep(0.5)
                    await msg.delete()
                    asyncio.create_task(start_process(client, chat_id, chat_id, rel_path, attempted_modules, action="autoheal"))
                    return 
        except asyncio.TimeoutError:
            if process.returncode is not None: break 
                
    await process.wait()
    if ACTIVE_PROCESSES.get(process_key) == process:
        RUNNING_SCRIPTS.pop(process_key, None)
        ACTIVE_PROCESSES.pop(process_key, None)
        save_running_state() 

async def start_process(client, chat_id, initiator_id, rel_path, attempted_modules=None, action="deploy"):
    if attempted_modules is None: attempted_modules = set()
    
    active_proj_str = db.get_active_project(initiator_id)
    if not active_proj_str: return await client.send_message(chat_id, "❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    
    owner_id, proj_name = resolve_project_owner(initiator_id, active_proj_str)
    process_key = f"{owner_id}:{proj_name}:{rel_path}"
    abs_project_dir = os.path.abspath(get_project_dir(owner_id, proj_name))
    
    if not os.path.exists(os.path.join(abs_project_dir, rel_path)): 
        return await client.send_message(chat_id, f"❌ `{rel_path}` ɴᴏᴛ ғᴏᴜɴᴅ.")
    
    if process_key in ACTIVE_PROCESSES and ACTIVE_PROCESSES[process_key].returncode is None:
        return await client.send_message(chat_id, f"⚠️ `{rel_path}` ɪs ᴀʟʀᴇᴀᴅʏ ʀᴜɴɴɪɴɢ!")

    log_collab_event(owner_id, proj_name, initiator_id, f"Started code execution: {rel_path}")

    # --- DEPLOYMENT ANIMATION SEQUENCE ---
    if action == "deploy": header = "⚙️ 𝗦𝗧𝗔𝗥𝗧𝗜𝗡𝗚 𝗗𝗘𝗣𝗟𝗢𝗬𝗠𝗘𝗡𝗧..."
    elif action == "restart": header = "🔁 𝗥𝗘𝗦𝗧𝗔𝗥𝗧𝗜𝗡𝗚 𝗗𝗘𝗣𝗟𝗢𝗬𝗠𝗘𝗡𝗧..."
    else: header = "🔧 𝗔𝗨𝗧𝗢-𝗛𝗘𝗔𝗟 𝗥𝗘𝗦𝗧𝗔𝗥𝗧..."
        
    anim = f"{header}\n\n📦 𝗖𝗥𝗘𝗔𝗧𝗜𝗡𝗚 𝗩𝗜𝗥𝗧𝗨𝗔𝗟 𝗘𝗡𝗩𝗜𝗥𝗢𝗡𝗠𝗘𝗡𝗧...\n"
    msg = await client.send_message(chat_id, anim)
    
    venv_dir = os.path.join(abs_project_dir, "venv")
    pip_bin = os.path.join(venv_dir, "bin", "pip")
    
    try:
        if not os.path.exists(venv_dir):
            await (await asyncio.create_subprocess_shell(f"python3 -m venv {venv_dir}")).wait()
            
        anim += "└─ venv initialized ✓\n\n"
        await msg.edit_text(anim)
        await asyncio.sleep(0.3)
        
        # Checking Requirements - Immensely speeds up deployment 
        req_path = os.path.join(abs_project_dir, "requirements.txt")
        if os.path.exists(req_path) and action != "autoheal":
            anim += "📡 𝗙𝗘𝗧𝗖𝗛𝗜𝗡𝗚 𝗥𝗘𝗤𝗨𝗜𝗥𝗘𝗠𝗘𝗡𝗧𝗦...\n└─ installing dependencies...\n"
            await msg.edit_text(anim)
            
            req_proc = await asyncio.create_subprocess_shell(f"{pip_bin} install -r {req_path}")
            await req_proc.wait()
            
            anim += "└─ resolving packages ✓\n\n"
            await msg.edit_text(anim)
            await asyncio.sleep(0.3)

        anim += "🛠️ 𝗖𝗥𝗘𝗔𝗧𝗜𝗡𝗚 𝗖𝗢𝗡𝗧𝗔𝗜𝗡𝗘𝗥...\n"
        await msg.edit_text(anim)
        await asyncio.sleep(0.3)

        # --- RAM LIMITER (LINUX ONLY) ---
        def enforce_ram_limit():
            if HAS_RESOURCE:
                try:
                    max_bytes = int(1.2 * 1024 * 1024 * 1024)
                    resource.setrlimit(resource.RLIMIT_AS, (max_bytes, max_bytes))
                except Exception: pass

        process = await asyncio.create_subprocess_exec(
            os.path.join(venv_dir, "bin", "python"), "-u", rel_path,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            cwd=abs_project_dir,
            preexec_fn=enforce_ram_limit if HAS_RESOURCE else None 
        )
        
        anim += "└─ container boot sequence started ✓\n\n"
        await msg.edit_text(anim)
        
        # Verify if process died instantly (e.g., Syntax Error)
        await asyncio.sleep(1.0) 
        if process.returncode is not None:
            anim += f"❌ 𝗗𝗘𝗣𝗟𝗢𝗬𝗠𝗘𝗡𝗧 𝗨𝗡𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟\n└─ Process crashed instantly (Code: {process.returncode}). View logs to debug."
            return await msg.edit_text(anim)

        ACTIVE_PROCESSES[process_key] = process
        RUNNING_SCRIPTS[process_key] = f"{proj_name}/{rel_path}"
        save_running_state() 
        asyncio.create_task(read_stdout(process, client, chat_id, abs_project_dir, owner_id, rel_path, attempted_modules))

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Refresh Logs", callback_data="refresh_log_run.log"), InlineKeyboardButton("🔁 Restart", callback_data=f"rst_{owner_id}@{proj_name}:{rel_path}"[:64])],
            [InlineKeyboardButton("🛑 Stop Process", callback_data=f"kill_{owner_id}@{proj_name}:{rel_path}"[:64])]
        ])
        collab_tag = "🤝 (Collab Workspace)" if owner_id != initiator_id else ""
        
        anim += f"🚀 𝗗𝗘𝗣𝗟𝗢𝗬𝗠𝗘𝗡𝗧 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟 ✓\n\n▶️ **Running:** `{proj_name}/{rel_path}` {collab_tag}\n*Silent Mode Active. View logs to monitor.*"
        await msg.edit_text(anim, reply_markup=keyboard)

    except Exception as e:
        anim += f"\n❌ 𝗗𝗘𝗣𝗟𝗢𝗬𝗠𝗘𝗡𝗧 𝗨𝗡𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟\n└─ Error: `{e}`"
        await msg.edit_text(anim)

async def restart_process(client, chat_id, initiator_id, active_proj_str, rel_path):
    owner_id, proj_name = resolve_project_owner(initiator_id, active_proj_str)
    process_key = f"{owner_id}:{proj_name}:{rel_path}"
    
    if process_key in ACTIVE_PROCESSES and ACTIVE_PROCESSES[process_key].returncode is None:
        ACTIVE_PROCESSES[process_key].terminate()
        ACTIVE_PROCESSES.pop(process_key, None)
        RUNNING_SCRIPTS.pop(process_key, None)
    
    log_collab_event(owner_id, proj_name, initiator_id, f"Restarted code execution: {rel_path}")
    
    prev_active = db.get_active_project(initiator_id)
    db.set_active_project(initiator_id, active_proj_str)
    await start_process(client, chat_id, initiator_id, rel_path, action="restart")
    db.set_active_project(initiator_id, prev_active)

# ==========================================
# 6. AUTO START PROCESSES ON BOOT
# ==========================================
async def resume_active_processes(client):
    saved_states = load_running_state()
    if not saved_states: return
    print(f"🔄 Found {len(saved_states)} previously active scripts. Resuming...")
    for process_key, script_path in list(saved_states.items()):
        try:
            owner_id_str, proj_name, rel_path = process_key.split(":", 2)
            owner_id = int(owner_id_str)
            prev_active = db.get_active_project(owner_id)
            db.set_active_project(owner_id, proj_name) 
            
            try: await client.send_message(owner_id, f"🔄 **Sʏsᴛᴇᴍ Rᴇʙᴏᴏᴛᴇᴅ:** Aᴜᴛᴏ-ʀᴇsᴜᴍɪɴɢ `{proj_name}/{rel_path}`...")
            except Exception: pass
            
            await start_process(client, owner_id, owner_id, rel_path)
            db.set_active_project(owner_id, prev_active)
            await asyncio.sleep(0.5) 
        except Exception as e:
            print(f"⚠️ Failed to resume {script_path}: {e}")

# ==========================================
# 7. UI MENUS / CALLBACK HANDLERS
# ==========================================
async def send_main_menu(msg_or_cb):
    user_id = msg_or_cb.from_user.id
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📁 Mʏ Pʀᴏᴊᴇᴄᴛs", callback_data="menu_projects"), InlineKeyboardButton("➕ Nᴇᴡ Pʀᴏᴊᴇᴄᴛ", callback_data="menu_new")],
        [InlineKeyboardButton("📂 Fɪʟᴇ Mᴀɴᴀɢᴇʀ", callback_data="fm_.")],
        [InlineKeyboardButton("🛑 Sᴛᴏᴘ Pʀᴏᴄᴇss", callback_data="menu_stop"), InlineKeyboardButton("📜 Vɪᴇᴡ Lᴏɢs", callback_data="menu_logs")],
        [InlineKeyboardButton("📊 Sʏsᴛᴇᴍ Vɪᴛᴀʟs", callback_data="dash_sys"), InlineKeyboardButton("🆘 Hᴇʟᴘ", callback_data="menu_help")]
    ])
    
    active = db.get_active_project(user_id)
    if active and "@" in active: active_display = f"🤝 {active.split('@')[1]} (Collab)"
    else: active_display = active if active else "Nᴏɴᴇ"
        
    running = get_running_scripts(user_id)
    status = f"📊 Aᴄᴛɪᴠᴇ: `{active_display}`"
    if running: status += "\n▶️ **Rᴜɴɴɪɴɢ Lᴏᴄᴀʟʟʏ:**\n" + "".join([f"   ├─ `{s}`\n" for s in running])
                
    text = f"🪼 **Bʏᴛᴇ Hᴏsᴛ Cʟᴏᴜᴅ OS**\n\n{status}\n\nSᴇʟᴇᴄᴛ ᴀɴ ᴏᴘᴛɪᴏɴ ʙᴇʟᴏᴡ:"
    if isinstance(msg_or_cb, Message): await msg_or_cb.reply_text(text, reply_markup=keyboard)
    else: await msg_or_cb.message.edit_text(text, reply_markup=keyboard)

async def render_projects(client, message, user_id, is_cb=True):
    user_dir = get_user_dir(user_id)
    projects = [f for f in os.listdir(user_dir) if os.path.isdir(os.path.join(user_dir, f))] if os.path.exists(user_dir) else []
    
    collabs = get_collabs()
    shared_with_me = []
    for key, users in collabs.items():
        if user_id in users: shared_with_me.append(key)
            
    if not projects and not shared_with_me:
        return await (message.edit_text if is_cb else message.reply_text)("❌ Nᴏ ᴘʀᴏᴊᴇᴄᴛs ᴏʀ ᴄᴏʟʟᴀʙs ғᴏᴜɴᴅ.")

    keyboard, row = [], []
    running = get_running_scripts(user_id)
    
    for proj in projects:
        icon = "🟢 📁" if any(rs.startswith(f"{proj}/") for rs in running) else "📁"
        row.append(InlineKeyboardButton(f"{icon} {proj}", callback_data=f"set_proj_{proj}"[:64]))
        if len(row) == 2: keyboard.append(row); row = []
    if row: keyboard.append(row); row = []
    
    for shared in shared_with_me:
        owner_str, proj = shared.split(":")
        row.append(InlineKeyboardButton(f"🤝 {proj}", callback_data=f"set_proj_{owner_str}@{proj}"[:64]))
        if len(row) == 2: keyboard.append(row); row = []
    if row: keyboard.append(row)
        
    keyboard.append([InlineKeyboardButton("🔙 Bᴀᴄᴋ ᴛᴏ Mᴇɴᴜ", callback_data="menu_main")])
    active = db.get_active_project(user_id)
    text = f"🗂 **Wᴏʀᴋsᴘᴀᴄᴇ Sᴇʟᴇᴄᴛɪᴏɴ**\n🌟 Aᴄᴛɪᴠᴇ: `{active}`"
    await (message.edit_text if is_cb else message.reply_text)(text, reply_markup=InlineKeyboardMarkup(keyboard))

@app.on_callback_query()
async def handle_callbacks(client: Client, callback: CallbackQuery):
    user_id, data = callback.from_user.id, callback.data

    # MAINTENANCE
    if data == "maint_enable" and user_id in ADMIN_IDS:
        global MAINTENANCE_MODE; MAINTENANCE_MODE = True
        await callback.message.edit_text(get_maintenance_text(), reply_markup=get_maintenance_keyboard())
    elif data == "maint_disable" and user_id in ADMIN_IDS:
        MAINTENANCE_MODE = False
        await callback.message.edit_text(get_maintenance_text(), reply_markup=get_maintenance_keyboard())
    elif data == "maint_close" and user_id in ADMIN_IDS:
        await callback.message.delete()

    # COLLAB INVITES
    elif data.startswith("collab_acc_") or data.startswith("collab_rej_"):
        invite_id = data.split("_")[2]
        if invite_id not in PENDING_INVITES:
            return await callback.answer("❌ Invite expired or invalid.", show_alert=True)
            
        invite = PENDING_INVITES[invite_id]
        if invite["collab_id"] != user_id:
            return await callback.answer("❌ This invite is not for you.", show_alert=True)
            
        owner_id = invite["owner_id"]
        proj_name = invite["proj_name"]
        
        if data.startswith("collab_acc_"):
            collabs = get_collabs()
            key = f"{owner_id}:{proj_name}"
            if key not in collabs: collabs[key] = []
            if user_id not in collabs[key]: collabs[key].append(user_id)
            save_collabs(collabs)
            await callback.message.edit_text(f"✅ You accepted the invite! You are now a collaborator on `{proj_name}`.")
            try: await client.send_message(owner_id, f"✅ User `{user_id}` accepted your invite to `{proj_name}`.")
            except: pass
        else:
            await callback.message.edit_text(f"❌ You rejected the invite for `{proj_name}`.")
            try: await client.send_message(owner_id, f"❌ User `{user_id}` rejected your invite to `{proj_name}`.")
            except: pass
        del PENDING_INVITES[invite_id]

    elif data == "collab_info":
        active_proj_str = db.get_active_project(user_id)
        if not active_proj_str: return await callback.answer("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.", show_alert=True)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        collabs = get_collabs()
        collab_users = collabs.get(f"{owner_id}:{proj_name}", [])
        
        text = f"👥 **Cᴏʟʟᴀʙ Iɴғᴏ:** `{proj_name}`\n👑 **Oᴡɴᴇʀ:** `{owner_id}`\n\n**Cᴏʟʟᴀʙᴏʀᴀᴛᴏʀs:**\n"
        if collab_users:
            for cu in collab_users: text += f" ├─ `{cu}`\n"
        else: text += "*(None)*"
        
        await callback.message.reply_text(text)
        await callback.answer()

    # MENUS
    elif data == "menu_main": await send_main_menu(callback)
    elif data == "menu_projects": await render_projects(client, callback.message, user_id, True)
    elif data == "menu_new": await callback.message.edit_text("➕ Sᴇɴᴅ `/newproject [name]` ᴏʀ `/clone [URL]`")

    # FILE EXPLORER
    elif data.startswith("fm_") and "mkdir" not in data:
        rel_path = data[3:]
        active_proj_str = db.get_active_project(user_id)
        if not active_proj_str: return await callback.answer("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ!", show_alert=True)
        
        USER_CWD[user_id] = rel_path 
            
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        target_dir = os.path.join(get_project_dir(owner_id, proj_name), rel_path) if rel_path != "." else get_project_dir(owner_id, proj_name)
        if not os.path.exists(target_dir): return await callback.answer("❌ Iɴᴠᴀʟɪᴅ ᴘᴀᴛʜ.", show_alert=True)

        items = sorted(os.listdir(target_dir))
        keyboard = []
        for item in items:
            if item in ['venv', '__pycache__', '.git'] or (item.startswith('.') and not item.endswith('.session')): continue
            item_rel = os.path.join(rel_path, item).replace("\\", "/") if rel_path != "." else item
            is_dir = os.path.isdir(os.path.join(target_dir, item))
            
            icon = "📁" if is_dir else get_file_icon(item)
            if not is_dir and f"{owner_id}:{proj_name}:{item_rel}" in ACTIVE_PROCESSES: icon = "🟢 " + icon
            keyboard.append([InlineKeyboardButton(f"{icon} {item}", callback_data=f"{'fm' if is_dir else 'fl'}_{item_rel}"[:64])])
                
        if rel_path == ".": 
            keyboard.append([InlineKeyboardButton("➕ Nᴇᴡ Fᴏʟᴅᴇʀ", callback_data="fm_mkdir_."), InlineKeyboardButton("👥 Cᴏʟʟᴀʙ Iɴғᴏ", callback_data="collab_info")])
        else: 
            keyboard.append([InlineKeyboardButton("➕ Nᴇᴡ Fᴏʟᴅᴇʀ", callback_data=f"fm_mkdir_{rel_path}"[:64])])
            
        if rel_path != ".":
            parent = os.path.dirname(rel_path) or "."
            keyboard.append([InlineKeyboardButton("🔙 Bᴀᴄᴋ", callback_data=f"fm_{parent}"[:64]), InlineKeyboardButton("🗑 Dᴇʟᴇᴛᴇ Fᴏʟᴅᴇʀ", callback_data=f"deldir_{rel_path}"[:64])])
        keyboard.append([InlineKeyboardButton("🏠 Mᴀɪɴ Mᴇɴᴜ", callback_data="menu_main")])
        
        collab_tag = "🤝 Collab" if owner_id != user_id else "Personal"
        await callback.message.edit_text(f"📂 **Bʏᴛᴇ Hᴏsᴛ Exᴘʟᴏʀᴇʀ:** `{proj_name}/{rel_path}` ({collab_tag})", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("fm_mkdir_"):
        rel_path = data.split("fm_mkdir_")[1]
        await callback.message.edit_text(f"📁 **Cʀᴇᴀᴛᴇ Dɪʀᴇᴄᴛᴏʀʏ:**\n\nSᴇɴᴅ: `/mkdir {rel_path if rel_path != '.' else ''}/FolderName`")

    elif data.startswith("fl_"):
        rel_path = data[3:]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        process_key = f"{owner_id}:{proj_name}:{rel_path}"
        
        keyboard = []
        if process_key in ACTIVE_PROCESSES:
            keyboard.append([InlineKeyboardButton("🛑 Sᴛᴏᴘ Fɪʟᴇ", callback_data=f"kill_{owner_id}@{proj_name}:{rel_path}"[:64]), InlineKeyboardButton("🔁 Rᴇsᴛᴀʀᴛ", callback_data=f"rst_{owner_id}@{proj_name}:{rel_path}"[:64])])
        else:
            keyboard.append([InlineKeyboardButton("▶️ Rᴜɴ Fɪʟᴇ", callback_data=f"run_file_{rel_path}"[:64])])
            
        if rel_path.endswith("requirements.txt"):
            keyboard.insert(0, [InlineKeyboardButton("📦 Install Deps", callback_data=f"req_inst_{rel_path}"[:64])])

        if rel_path == "collab_audit.log" and owner_id != user_id:
            keyboard.extend([
                [InlineKeyboardButton("📖 View", callback_data=f"viewfl_{rel_path}"[:64]), InlineKeyboardButton("📥 Download", callback_data=f"dlfl_{rel_path}"[:64])],
                [InlineKeyboardButton("🔙 Bᴀᴄᴋ", callback_data=f"fm_{os.path.dirname(rel_path) or '.'}"[:64])]
            ])
        else:
            keyboard.extend([
                [InlineKeyboardButton("📖 View", callback_data=f"viewfl_{rel_path}"[:64]), InlineKeyboardButton("✏️ Edit", callback_data=f"editfl_{rel_path}"[:64])],
                [InlineKeyboardButton("🏷 Rename", callback_data=f"rnfl_{rel_path}"[:64]), InlineKeyboardButton("🗑 Dᴇʟᴇᴛᴇ", callback_data=f"delfl_{rel_path}"[:64])], 
                [InlineKeyboardButton("📥 Download", callback_data=f"dlfl_{rel_path}"[:64]), InlineKeyboardButton("🔙 Bᴀᴄᴋ", callback_data=f"fm_{os.path.dirname(rel_path) or '.'}"[:64])]
            ])
        await callback.message.edit_text(f"📄 **Fɪʟᴇ:** `{rel_path}`\n\nCʜᴏᴏsᴇ ᴀɴ ᴀᴄᴛɪᴏɴ ʙᴇʟᴏᴡ:", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("req_inst_"):
        rel_path = data.split("req_inst_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        req_path = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        venv_pip = os.path.join(get_project_dir(owner_id, proj_name), "venv", "bin", "pip")
        
        await callback.answer("⏳ Installing dependencies...", show_alert=False)
        msg = await callback.message.reply_text("⏳ Installing...")
        await (await asyncio.create_subprocess_shell(f"{venv_pip} install -r {req_path}")).wait()
        await msg.edit_text("✅ Dependencies installed!")

    # FILE VIEWER & EDITOR 
    elif data.startswith("viewfl_"):
        rel_path = data.split("viewfl_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        
        if not os.path.exists(filepath): return await callback.answer("File not found.", show_alert=True)
        with open(filepath, "r", encoding="utf-8") as f: content = f.read()
        
        if not content.strip(): content = "(Empty File)"
        
        chunks = [content[i:i+3500] for i in range(0, len(content), 3500)]
        VIEW_STATES[user_id] = {
            "rel_path": rel_path,
            "chunks": chunks,
            "page": 0
        }
        await render_view_page(callback, user_id)
        await callback.answer()

    elif data in ["view_prev", "view_next", "view_close"]:
        state = VIEW_STATES.get(user_id)
        if not state: return await callback.answer("Session expired.", show_alert=True)
        if data == "view_close":
            del VIEW_STATES[user_id]
            return await callback.message.delete()
        
        if data == "view_prev" and state["page"] > 0: state["page"] -= 1
        elif data == "view_next" and state["page"] < len(state["chunks"]) - 1: state["page"] += 1
            
        await render_view_page(callback, user_id)

    elif data.startswith("editfl_"):
        rel_path = data.split("editfl_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        
        if rel_path == "collab_audit.log" and owner_id != user_id: return await callback.answer("❌ Cᴀɴɴᴏᴛ ᴇᴅɪᴛ ᴀᴜᴅɪᴛ ʟᴏɢ.", show_alert=True)
            
        filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        if not os.path.exists(filepath): return await callback.answer("File not found.", show_alert=True)
            
        EDIT_STATES[user_id] = {"path": filepath, "rel_path": rel_path, "owner_id": owner_id, "proj_name": proj_name}
        
        await callback.message.reply_text(
            f"✏️ **Eᴅɪᴛɪɴɢ:** `{rel_path}`\n\n"
            "Sᴇɴᴅ ᴛʜᴇ **ɴᴇᴡ ᴄᴏᴅᴇ/ᴄᴏɴᴛᴇɴᴛ** ғᴏʀ ᴛʜɪs ғɪʟᴇ ʜᴇʀᴇ ɪɴ ᴛʜᴇ ᴄʜᴀᴛ.\n"
            "*(Nᴏᴛᴇ: Tʜɪs ᴡɪʟʟ ᴏᴠᴇʀᴡʀɪᴛᴇ ᴛʜᴇ ᴇɴᴛɪʀᴇ ғɪʟᴇ)*\n\n"
            "Sᴇɴᴅ `/cancel` ᴛᴏ ᴀʙᴏʀᴛ ᴇᴅɪᴛɪɴɢ."
        )
        await callback.answer()

    elif data.startswith("rnfl_"):
        rel_path = data.split("rnfl_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        
        if rel_path == "collab_audit.log" and owner_id != user_id: return await callback.answer("❌ Cᴀɴɴᴏᴛ ʀᴇɴᴀᴍᴇ ᴀᴜᴅɪᴛ ʟᴏɢ.", show_alert=True)
            
        filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        RENAME_STATES[user_id] = {"path": filepath, "rel_path": rel_path, "owner_id": owner_id, "proj_name": proj_name}
        
        await callback.message.reply_text(
            f"🏷 **Rᴇɴᴀᴍɪɴɢ:** `{rel_path}`\n\n"
            "Sᴇɴᴅ ᴛʜᴇ **ɴᴇᴡ ɴᴀᴍᴇ** ғᴏʀ ᴛʜɪs ғɪʟᴇ ʜᴇʀᴇ ɪɴ ᴛʜᴇ ᴄʜᴀᴛ.\n"
            "Sᴇɴᴅ `/cancel` ᴛᴏ ᴀʙᴏʀᴛ."
        )
        await callback.answer()

    # STANDARD FILE ACTIONS
    elif data.startswith("run_file_"):
        await callback.message.delete()
        await start_process(client, callback.message.chat.id, user_id, data.split("run_file_")[1], action="deploy")
        
    elif data.startswith("rst_"):
        parts = data.split("rst_")[1].split(":")
        await callback.message.delete()
        await restart_process(client, callback.message.chat.id, user_id, parts[0], parts[1])

    elif data == "menu_stop":
        active_proj_str = db.get_active_project(user_id)
        if not active_proj_str: return await callback.answer("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.", show_alert=True)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        
        running_keys = [k for k, p in ACTIVE_PROCESSES.items() if k.startswith(f"{owner_id}:{proj_name}:") and p.returncode is None]
        if not running_keys: return await callback.answer("⚠️ Nᴏ ᴘʀᴏᴄᴇssᴇs ᴀʀᴇ ʀᴜɴɴɪɴɢ ɪɴ ᴛʜɪs ᴡᴏʀᴋsᴘᴀᴄᴇ.", show_alert=True)
            
        keyboard = []
        for k in running_keys:
            path = k.split(":", 2)[2]
            keyboard.append([InlineKeyboardButton(f"🛑 Stop {path}", callback_data=f"kill_{owner_id}@{proj_name}:{path}"[:64])])
        keyboard.append([InlineKeyboardButton("🔙 Bᴀᴄᴋ ᴛᴏ Mᴇɴᴜ", callback_data="menu_main")])
        await callback.message.edit_text("🛑 **Sᴇʟᴇᴄᴛ ᴀ ᴘʀᴏᴄᴇss ᴛᴏ sᴛᴏᴘ:**", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("kill_"):
        parts = data.split("_", 1)[1].split(":")
        owner_id, proj_name = resolve_project_owner(user_id, parts[0])
        process_key = f"{owner_id}:{proj_name}:{parts[1]}"
        
        if process_key in ACTIVE_PROCESSES:
            # STOP ANIMATION
            anim = "🛑 𝗦𝗧𝗢𝗣𝗣𝗜𝗡𝗚 𝗖𝗢𝗡𝗧𝗔𝗜𝗡𝗘𝗥...\n"
            await callback.message.edit_text(anim)
            await asyncio.sleep(0.3)
            anim += "└─ sending termination signals...\n"
            await callback.message.edit_text(anim)
            
            ACTIVE_PROCESSES[process_key].terminate()
            ACTIVE_PROCESSES.pop(process_key, None)
            RUNNING_SCRIPTS.pop(process_key, None)
            save_running_state()
            log_collab_event(owner_id, proj_name, user_id, f"Stopped execution: {parts[1]}")
            
            await asyncio.sleep(0.3)
            anim += "└─ process killed ✓\n\n📴 𝗦𝗧𝗢𝗣𝗣𝗘𝗗 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟𝗟𝗬 ✓"
            await callback.message.edit_text(anim)
            await asyncio.sleep(1.5)
            
            callback.data = "menu_main"
            await handle_callbacks(client, callback)
        else: await callback.answer("⚠️ Nᴏᴛ ʀᴜɴɴɪɴɢ.", show_alert=True)

    elif data.startswith("delfl_"):
        rel_path = data.split("delfl_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        
        if rel_path == "collab_audit.log" and owner_id != user_id: return await callback.answer("❌ Oɴʟʏ ᴛʜᴇ ᴏᴡɴᴇʀ ᴄᴀɴ ᴅᴇʟᴇᴛᴇ ᴛʜɪs.", show_alert=True)
            
        filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        if os.path.exists(filepath):
            os.remove(filepath)
            log_collab_event(owner_id, proj_name, user_id, f"Deleted file: {rel_path}")
            await callback.answer("✅ Dᴇʟᴇᴛᴇᴅ!", show_alert=True)
        else: await callback.answer("❌ Nᴏᴛ ғᴏᴜɴᴅ.", show_alert=True)
        callback.data = f"fm_{os.path.dirname(rel_path) or '.'}"
        await handle_callbacks(client, callback)

    elif data.startswith("dlfl_"):
        rel_path = data.split("dlfl_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        if os.path.exists(filepath):
            await callback.message.reply_document(document=filepath)
            await callback.answer()
        else: await callback.answer("❌ Fɪʟᴇ ɴᴏᴛ ғᴏᴜɴᴅ.", show_alert=True)
        
    elif data.startswith("deldir_"):
        rel_path = data.split("deldir_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        dirpath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
        if os.path.exists(dirpath):
            shutil.rmtree(dirpath)
            log_collab_event(owner_id, proj_name, user_id, f"Deleted folder: {rel_path}")
            await callback.answer("✅ Fᴏʟᴅᴇʀ ᴅᴇʟᴇᴛᴇᴅ!", show_alert=True)
        else: await callback.answer("❌ Nᴏᴛ ғᴏᴜɴᴅ.", show_alert=True)
        callback.data = f"fm_{os.path.dirname(rel_path) or '.'}"
        await handle_callbacks(client, callback)

    # DASHBOARD
    elif data.startswith("dash_"):
        if user_id not in ADMIN_IDS: return await callback.answer("❌ Admin Only", show_alert=True)
        view = "system" if "sys" in data else "files"
        try: await callback.message.edit_text(await generate_dashboard_text(client, view=view), reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⚙️ Sʏsᴛᴇᴍ", callback_data="dash_sys"), InlineKeyboardButton("📂 Fɪʟᴇ Mᴀɴᴀɢᴇʀ", callback_data="dash_files")],
            [InlineKeyboardButton("🔄 Rᴇғʀᴇsʜ", callback_data=f"dash_refresh_{view}")], [InlineKeyboardButton("🔙 Mᴀɪɴ Mᴇɴᴜ", callback_data="menu_main")]
        ]))
        except: pass

    elif data == "menu_logs":
        active_proj_str = db.get_active_project(user_id)
        if not active_proj_str: return await callback.answer("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ!", show_alert=True)
        await callback.message.edit_text("📜 **Sᴇʟᴇᴄᴛ Lᴏɢ Tʏᴘᴇ:**", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📜 System Log (run.log)", callback_data="refresh_log_run.log")],
            [InlineKeyboardButton("🤝 Collab Audit Logs", callback_data="refresh_log_collab_audit.log")],
            [InlineKeyboardButton("🔙 Menu", callback_data="menu_main")]
        ]))

    elif data.startswith("refresh_log_"):
        log_filename = data.split("refresh_log_")[1]
        active_proj_str = db.get_active_project(user_id)
        owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
        log_file = os.path.join(get_project_dir(owner_id, proj_name), log_filename)
        
        if not os.path.exists(log_file): return await callback.answer("❌ Lᴏɢ ғɪʟᴇ ᴇᴍᴘᴛʏ ᴏʀ ᴍɪssɪɴɢ.", show_alert=True)
        with open(log_file, "r", encoding="utf-8") as f: lines = f.readlines()
        tail = "".join(lines[-25:]) or "(Eᴍᴘᴛʏ)"
        
        try:
            header_text = f"📜 **Lᴏɢs:** `{log_filename}`{chr(10)}"
            log_body = safe_text(tail[-3800:])
            final_text = header_text + "```log" + chr(10) + log_body + chr(10) + "```"
            
            await callback.message.edit_text(final_text, reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Rᴇғʀᴇsʜ", callback_data=f"refresh_log_{log_filename}"), InlineKeyboardButton("🔙 Bᴀᴄᴋ", callback_data="menu_logs")]
            ]))
            await callback.answer("✅ Rᴇғʀᴇsʜᴇᴅ!")
        except: await callback.answer("⚠️ Nᴏ ɴᴇᴡ ʟᴏɢs.", show_alert=False)

    elif data == "menu_help":
        txt = (
            "🆘 **Hᴇʟᴘ Mᴇssᴀɢᴇ & Gᴜɪᴅᴇ**\n\n"
            "1️⃣ `/newproject [name]` : Cʀᴇᴀᴛᴇ ғᴏʟᴅᴇʀ.\n"
            "2️⃣ `/deleteproject [name]` : Wɪᴘᴇ ᴘʀᴏᴊᴇᴄᴛ.\n"
            "3️⃣ `/run [file.py]` : Exᴇᴄᴜᴛᴇ ғɪʟᴇ.\n"
            "4️⃣ `/input [text]` : Sᴇɴᴅ ᴅᴀᴛᴀ ᴛᴏ ᴄᴏɴsᴏʟᴇ.\n"
            "5️⃣ `/rename [old] [new]` : Rᴇɴᴀᴍᴇ ғɪʟᴇ.\n"
            "6️⃣ `/clone [URL]` : Cʟᴏɴᴇ GɪᴛHᴜʙ Rᴇᴘᴏ.\n"
            "7️⃣ `/backup_proj` : Dᴏᴡɴʟᴏᴀᴅ Wᴏʀᴋsᴘᴀᴄᴇ ZIP.\n"
            "8️⃣ `/addcollab [proj] [uid]` : Iɴᴠɪᴛᴇ Usᴇʀ.\n"
            "9️⃣ `/collabs` : Vɪᴇᴡ Cᴏʟʟᴀʙ Iɴғᴏ.\n"
            "🔟 `/myfiles` : Gʀᴀᴘʜɪᴄᴀʟ Fɪʟᴇ Mᴀɴᴀɢᴇʀ.\n"
            "📂 `/deletefile [path]` : Dᴇʟᴇᴛᴇ sᴘᴇᴄɪғɪᴄ ғɪʟᴇ."
        )
        if user_id in ADMIN_IDS:
            txt += (
                "\n\n👑 **Aᴅᴍɪɴ Cᴏᴍᴍᴀɴᴅs:**\n"
                "🛠 `/maintenance` : Tᴏɢɢʟᴇ ᴍᴀɪɴᴛᴇɴᴀɴᴄᴇ\n"
                "🛡 `/backup` : Mᴀɴᴜᴀʟ Cʟᴏᴜᴅ Bᴀᴄᴋᴜᴘ\n"
                "⏱ `/setbackup [mins]` : Aᴜᴛᴏ-Bᴀᴄᴋᴜᴘ Iɴᴛᴇʀᴠᴀʟ\n"
                "📢 `/broadcast [msg]` : Aɴɴᴏᴜɴᴄᴇᴍᴇɴᴛ\n"
                "📊 `/dashboard` : Sʏsᴛᴇᴍ Vɪᴛᴀʟs\n"
                "🛑 `/admin_stop [uid] [proj] [file]`\n"
                "🗑 `/admin_deleteproj [uid] [proj]`"
            )
        await callback.message.edit_text(txt, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Bᴀᴄᴋ", callback_data="menu_main")]]))

    elif data.startswith("set_proj_"):
        db.set_active_project(user_id, data.split("set_proj_")[1])
        await callback.message.edit_text(f"✅ **Wᴏʀᴋsᴘᴀᴄᴇ Sᴇᴛ:** `{data.split('set_proj_')[1]}`")

# ==========================================
# 8. ALL BOT COMMANDS
# ==========================================
@app.on_message(filters.command("start"))
async def start_cmd(client: Client, message: Message): await send_main_menu(message)

# -- ADMIN COMMANDS --
@app.on_message(filters.command("maintenance") & filters.user(ADMIN_IDS))
async def cmd_maintenance(client: Client, message: Message): await message.reply_text(get_maintenance_text(), reply_markup=get_maintenance_keyboard())

@app.on_message(filters.command("backup") & filters.user(ADMIN_IDS))
async def manual_backup_cmd(client: Client, message: Message):
    msg = await message.reply_text("⏳ Gᴇɴᴇʀᴀᴛɪɴɢ Cʟᴏᴜᴅ Bᴀᴄᴋᴜᴘ...")
    await perform_backup(client, msg)

@app.on_message(filters.command("setbackup") & filters.user(ADMIN_IDS))
async def set_backup_cmd(client: Client, message: Message):
    global BACKUP_INTERVAL_MINS
    if len(message.command) < 2 or not message.command[1].isdigit(): return await message.reply_text("Usaɢᴇ: `/setbackup [minutes]`")
    BACKUP_INTERVAL_MINS = int(message.command[1])
    with open("backup_config.json", "w") as f: json.dump({"interval": BACKUP_INTERVAL_MINS}, f)
    await message.reply_text(f"✅ Aᴜᴛᴏ-Bᴀᴄᴋᴜᴘ ɪɴᴛᴇʀᴠᴀʟ sᴇᴛ ᴛᴏ **{BACKUP_INTERVAL_MINS} ᴍɪɴᴜᴛᴇs**.")

@app.on_message(filters.command(["dashboard", "stats"]) & filters.user(ADMIN_IDS))
async def cloud_os_dashboard(client: Client, message: Message):
    msg = await message.reply_text("🔄 Fetching System Vitals...")
    await msg.edit_text(await generate_dashboard_text(client, "system"), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚙️ Sʏsᴛᴇᴍ", callback_data="dash_sys"), InlineKeyboardButton("📂 Fɪʟᴇ Mᴀɴᴀɢᴇʀ", callback_data="dash_files")], [InlineKeyboardButton("🔄 Rᴇғʀᴇsʜ", callback_data="dash_refresh_system")]]))

@app.on_message(filters.command("broadcast") & filters.user(ADMIN_IDS))
async def admin_broadcast(client: Client, message: Message):
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/broadcast [msg]`")
    text = message.text.split(None, 1)[1]
    for u in db.get_all_users():
        try: await client.send_message(u, f"📢 **Bʏᴛᴇ Hᴏsᴛ Bʀᴏᴀᴅᴄᴀsᴛ**\n\n{text}")
        except Exception: pass
    await message.reply_text("✅ Bʀᴏᴀᴅᴄᴀsᴛ sᴇɴᴛ.")

@app.on_message(filters.command("admin_active") & filters.user(ADMIN_IDS))
async def admin_active_cmd(client: Client, message: Message):
    running = [k for k, p in ACTIVE_PROCESSES.items() if p.returncode is None]
    if not running: return await message.reply_text("⚠️ Nᴏ ᴘʀᴏᴄᴇssᴇs ᴀʀᴇ ʀᴜɴɴɪɴɢ ɢʟᴏʙᴀʟʟʏ.")
    text = "🌐 **Gʟᴏʙᴀʟ Rᴜɴɴɪɴɢ Pʀᴏᴄᴇssᴇs:**\n\n"
    for i, k in enumerate(running):
        uid, proj, path = k.split(":", 2)
        text += f"{i+1}. 👤 `{uid}` | 📁 `{proj}` | 📄 `{path}`\n   🛑 `/admin_stop {uid} {proj} {path}`\n\n"
    await message.reply_text(text)

@app.on_message(filters.command("admin_stop") & filters.user(ADMIN_IDS))
async def admin_stop_cmd(client: Client, message: Message):
    if len(message.command) < 4: return await message.reply_text("Usaɢᴇ: `/admin_stop [uid] [project] [file]`")
    process_key = f"{message.command[1]}:{message.command[2]}:{message.command[3]}"
    if process_key in ACTIVE_PROCESSES and ACTIVE_PROCESSES[process_key].returncode is None:
        ACTIVE_PROCESSES[process_key].terminate()
        ACTIVE_PROCESSES.pop(process_key, None)
        RUNNING_SCRIPTS.pop(process_key, None)
        save_running_state()
        await message.reply_text(f"✅ 🛑 Sᴛᴏᴘᴘᴇᴅ `{message.command[3]}` ғᴏʀ Usᴇʀ `{message.command[1]}`.")
    else: await message.reply_text("❌ Pʀᴏᴄᴇss ɴᴏᴛ ғᴏᴜɴᴅ.")

@app.on_message(filters.command("admin_projects") & filters.user(ADMIN_IDS))
async def admin_projects_cmd(client: Client, message: Message):
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/admin_projects [user_id]`")
    target_uid = message.command[1]
    user_dir = get_user_dir(target_uid)
    projects = [f for f in os.listdir(user_dir) if os.path.isdir(os.path.join(user_dir, f))] if os.path.exists(user_dir) else []
    if not projects: return await message.reply_text("❌ Usᴇʀ ʜᴀs ɴᴏ ᴘʀᴏᴊᴇᴄᴛs.")
    text = f"🗂 **Pʀᴏᴊᴇᴄᴛs ғᴏʀ Usᴇʀ `{target_uid}`:**\n\n"
    for p in projects: text += f"📁 `{p}`\n   🗑 `/admin_deleteproj {target_uid} {p}`\n\n"
    await message.reply_text(text)

@app.on_message(filters.command("admin_deleteproj") & filters.user(ADMIN_IDS))
async def admin_deleteproj_cmd(client: Client, message: Message):
    if len(message.command) < 3: return await message.reply_text("Usaɢᴇ: `/admin_deleteproj [user_id] [project]`")
    target_uid, target_proj = message.command[1], message.command[2]
    project_dir = get_project_dir(target_uid, target_proj)
    if os.path.exists(project_dir):
        shutil.rmtree(project_dir)
        await message.reply_text(f"✅ Pʀᴏᴊᴇᴄᴛ `{target_proj}` ᴏғ Usᴇʀ `{target_uid}` ᴅᴇʟᴇᴛᴇᴅ.")
    else: await message.reply_text("❌ Pʀᴏᴊᴇᴄᴛ ɴᴏᴛ ғᴏᴜɴᴅ.")

# -- USER COMMANDS --

@app.on_message(filters.command("collabs"))
async def view_collabs(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    
    collabs = get_collabs()
    key = f"{owner_id}:{proj_name}"
    collab_users = collabs.get(key, [])
    
    text = f"👥 **Cᴏʟʟᴀʙᴏʀᴀᴛɪᴏɴ Iɴғᴏ:** `{proj_name}`\n━━━━━━━━━━━━━━━━━━━━\n👑 **Oᴡɴᴇʀ:** `{owner_id}`\n\n"
    if collab_users:
        text += "🤝 **Cᴏʟʟᴀʙᴏʀᴀᴛᴏʀs:**\n"
        for cu in collab_users: text += f" ├─ `{cu}`\n"
    else: text += "*(No collaborators added)*\n"
    await message.reply_text(text)

@app.on_message(filters.command("addcollab"))
async def add_collab(client: Client, message: Message):
    if len(message.command) < 3: return await message.reply_text("Usaɢᴇ: `/addcollab [project_name] [user_id]`")
    proj_name = message.command[1]
    user_id = message.from_user.id
    
    try: collab_id = int(message.command[2])
    except ValueError: return await message.reply_text("❌ Iɴᴠᴀʟɪᴅ Usᴇʀ ID.")
        
    if not os.path.exists(get_project_dir(user_id, proj_name)): return await message.reply_text("❌ Pʀᴏᴊᴇᴄᴛ ɴᴏᴛ ғᴏᴜɴᴅ.")
        
    invite_id = uuid.uuid4().hex[:8]
    PENDING_INVITES[invite_id] = {"collab_id": collab_id, "owner_id": user_id, "proj_name": proj_name}
    
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Accept", callback_data=f"collab_acc_{invite_id}"),
         InlineKeyboardButton("❌ Reject", callback_data=f"collab_rej_{invite_id}")]
    ])
    try:
        await client.send_message(collab_id, f"🤝 **Cᴏʟʟᴀʙᴏʀᴀᴛɪᴏɴ Iɴᴠɪᴛᴇ!**\n\nUsᴇʀ `{user_id}` ʜᴀs ɪɴᴠɪᴛᴇᴅ ʏᴏᴜ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇɪʀ ᴡᴏʀᴋsᴘᴀᴄᴇ: `{proj_name}`.", reply_markup=kb)
        await message.reply_text(f"⏳ Iɴᴠɪᴛᴀᴛɪᴏɴ sᴇɴᴛ ᴛᴏ `{collab_id}` ᴘᴇɴᴅɪɴɢ ᴀᴄᴄᴇᴘᴛᴀɴᴄᴇ.")
    except Exception as e:
        await message.reply_text(f"❌ Cᴏᴜʟᴅ ɴᴏᴛ sᴇɴᴅ ɪɴᴠɪᴛᴇ:\n`{e}`")

@app.on_message(filters.command("remcollab"))
async def rem_collab(client: Client, message: Message):
    if len(message.command) < 3: return await message.reply_text("Usaɢᴇ: `/remcollab [project_name] [user_id]`")
    collabs = get_collabs()
    key = f"{message.from_user.id}:{message.command[1]}"
    if key in collabs and int(message.command[2]) in collabs[key]:
        collabs[key].remove(int(message.command[2]))
        save_collabs(collabs)
        await message.reply_text(f"🚫 Usᴇʀ `{message.command[2]}` ʀᴇᴍᴏᴠᴇᴅ ғʀᴏᴍ `{message.command[1]}`.")
    else: await message.reply_text("❌ Usᴇʀ ɪs ɴᴏᴛ ᴀ ᴄᴏʟʟᴀʙᴏʀᴀᴛᴏʀ.")

@app.on_message(filters.command("newproject"))
async def create_project(client: Client, message: Message):
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/newproject [name]`")
    proj = message.command[1]
    dir_path = get_project_dir(message.from_user.id, proj)
    if os.path.exists(dir_path): return await message.reply_text("⚠️ Pʀᴏᴊᴇᴄᴛ ᴇxɪsᴛs!")
    os.makedirs(dir_path, exist_ok=True)
    await (await asyncio.create_subprocess_shell(f"python3 -m venv {os.path.join(dir_path, 'venv')}")).wait()
    db.set_active_project(message.from_user.id, proj)
    await message.reply_text(f"✅ Bʏᴛᴇ Hᴏsᴛ Pʀᴏᴊᴇᴄᴛ `{proj}` ᴄʀᴇᴀᴛᴇᴅ!")

@app.on_message(filters.command(["deleteproject", "rmproject"]))
async def cmd_delete_project(client: Client, message: Message):
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/deleteproject [name]`")
    project_name = message.command[1]
    user_id = message.from_user.id
    project_dir = get_project_dir(user_id, project_name)
    if os.path.exists(project_dir) and os.path.isdir(project_dir):
        to_kill = [k for k in ACTIVE_PROCESSES.keys() if k.startswith(f"{user_id}:{project_name}:")]
        for k in to_kill:
            if ACTIVE_PROCESSES[k].returncode is None: ACTIVE_PROCESSES[k].terminate()
            ACTIVE_PROCESSES.pop(k, None)
            RUNNING_SCRIPTS.pop(k, None)
        if to_kill: save_running_state()
        shutil.rmtree(project_dir)
        collabs = get_collabs()
        if f"{user_id}:{project_name}" in collabs:
            del collabs[f"{user_id}:{project_name}"]
            save_collabs(collabs)
        if db.get_active_project(user_id) == project_name: db.set_active_project(user_id, None)
        await message.reply_text(f"✅ Pʀᴏᴊᴇᴄᴛ `{project_name}` ᴅᴇʟᴇᴛᴇᴅ.")
    else: await message.reply_text("❌ Pʀᴏᴊᴇᴄᴛ ɴᴏᴛ ғᴏᴜɴᴅ.")

@app.on_message(filters.command(["deletefile", "rmfile"]))
async def delete_file_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/deletefile [path/to/file]`")
    
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    rel_path = message.command[1]
    
    if rel_path == "collab_audit.log" and user_id != owner_id: return await message.reply_text("❌ Oɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ᴅᴇʟᴇᴛᴇ ᴀᴜᴅɪᴛ ʟᴏɢ.")
        
    filepath = os.path.join(get_project_dir(owner_id, proj_name), rel_path)
    if os.path.exists(filepath):
        os.remove(filepath)
        log_collab_event(owner_id, proj_name, user_id, f"Deleted file via command: {rel_path}")
        await message.reply_text(f"✅ Dᴇʟᴇᴛᴇᴅ `{rel_path}`.")
    else:
        await message.reply_text("❌ Fɪʟᴇ ɴᴏᴛ ғᴏᴜɴᴅ.")

@app.on_message(filters.command("myprojects"))
async def my_projects_cmd(client: Client, message: Message):
    await render_projects(client, message, message.from_user.id, is_cb=False)

@app.on_message(filters.command("clone"))
async def clone_repo(client: Client, message: Message):
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/clone [url]`")
    url = message.command[1].split("/tree/")[0]
    name = re.sub(r'[^a-zA-Z0-9\-]', '-', url.rstrip("/").split("/")[-1].replace(".git", ""))
    project_dir = get_project_dir(message.from_user.id, name)
    if os.path.exists(project_dir): return await message.reply_text(f"⚠️ Pʀᴏᴊᴇᴄᴛ `{name}` ᴇxɪsᴛs!")
    msg = await message.reply_text(f"⏳ Cʟᴏɴɪɴɢ `{name}`...")
    proc = await asyncio.create_subprocess_shell(f"git clone {url} {project_dir}", stderr=asyncio.subprocess.PIPE)
    _, stderr = await proc.communicate()
    if proc.returncode != 0: return await msg.edit_text(f"❌ Fᴀɪʟᴇᴅ.\n`{stderr.decode('utf-8').strip()}`")
    await msg.edit_text(f"⏳ Cʀᴇᴀᴛɪɴɢ ᴠɪʀᴛᴜᴀʟ ᴇɴᴠɪʀᴏɴᴍᴇɴᴛ...")
    await (await asyncio.create_subprocess_shell(f"python3 -m venv {os.path.join(project_dir, 'venv')}")).wait()
    db.set_active_project(message.from_user.id, name)
    await msg.edit_text(f"✅ Cʟᴏɴᴇᴅ `{name}`!")

@app.on_message(filters.command("run"))
async def run_project(client: Client, message: Message):
    await start_process(client, message.chat.id, message.from_user.id, message.command[1] if len(message.command) > 1 else "main.py", action="deploy")

@app.on_message(filters.command("restart"))
async def restart_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/restart [filename.py]`")
    await restart_process(client, message.chat.id, user_id, active_proj_str, message.command[1])

@app.on_message(filters.command("stop"))
async def stop_process_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    
    running_keys = [k for k, p in ACTIVE_PROCESSES.items() if k.startswith(f"{owner_id}:{proj_name}:") and p.returncode is None]
    if not running_keys: return await message.reply_text("⚠️ Nᴏ ᴘʀᴏᴄᴇssᴇs ᴀʀᴇ ʀᴜɴɴɪɴɢ ɪɴ ᴛʜɪs ᴡᴏʀᴋsᴘᴀᴄᴇ.")
        
    if len(message.command) > 1:
        target = message.command[1]
        matches = [k for k in running_keys if k.endswith(f":{target}")]
        if not matches: return await message.reply_text(f"❌ Nᴏ ʀᴜɴɴɪɴɢ ᴘʀᴏᴄᴇss ғᴏᴜɴᴅ ᴍᴀᴛᴄʜɪɴɢ `{target}`.")
        
        # STOP ANIMATION
        msg = await message.reply_text("🛑 𝗦𝗧𝗢𝗣𝗣𝗜𝗡𝗚 𝗖𝗢𝗡𝗧𝗔𝗜𝗡𝗘𝗥...\n")
        await asyncio.sleep(0.3)
        anim = "🛑 𝗦𝗧𝗢𝗣𝗣𝗜𝗡𝗚 𝗖𝗢𝗡𝗧𝗔𝗜𝗡𝗘𝗥...\n└─ sending termination signals...\n"
        await msg.edit_text(anim)
        
        for m in matches:
            ACTIVE_PROCESSES[m].terminate()
            ACTIVE_PROCESSES.pop(m, None)
            RUNNING_SCRIPTS.pop(m, None)
        save_running_state()
        log_collab_event(owner_id, proj_name, user_id, f"Stopped execution: {target}")
        
        await asyncio.sleep(0.3)
        anim += "└─ process killed ✓\n\n📴 𝗦𝗧𝗢𝗣𝗣𝗘𝗗 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟𝗟𝗬 ✓"
        return await msg.edit_text(anim)
        
    keyboard = []
    for k in running_keys:
        path = k.split(":", 2)[2]
        keyboard.append([InlineKeyboardButton(f"🛑 Stop {path}", callback_data=f"kill_{owner_id}@{proj_name}:{path}"[:64])])
    keyboard.append([InlineKeyboardButton("🔙 Cᴀɴᴄᴇʟ", callback_data="menu_main")])
    await message.reply_text("🛑 **Sᴇʟᴇᴄᴛ ᴘʀᴏᴄᴇss ᴛᴏ sᴛᴏᴘ:**", reply_markup=InlineKeyboardMarkup(keyboard))

@app.on_message(filters.command("input"))
async def send_input(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    
    running = [k for k, p in ACTIVE_PROCESSES.items() if k.startswith(f"{owner_id}:{proj_name}:") and p.returncode is None]
    if not running: return await message.reply_text("❌ Nᴏ ᴘʀᴏᴄᴇssᴇs ᴀʀᴇ ʀᴜɴɴɪɴɢ ɪɴ ᴛʜɪs ᴡᴏʀᴋsᴘᴀᴄᴇ.")
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/input [text]` ᴏʀ `/input [filename.py] [text]`")
    
    target_process = None
    if len(running) == 1:
        target_process = ACTIVE_PROCESSES[running[0]]
        input_text = message.text.split(None, 1)[1]
    else:
        arg1 = message.command[1]
        matches = [k for k in running if k.endswith(f":{arg1}")]
        if matches and len(message.command) > 2:
            target_process = ACTIVE_PROCESSES[matches[0]]
            input_text = message.text.split(None, 2)[2]
        else:
            return await message.reply_text("⚠️ Mᴜʟᴛɪᴘʟᴇ ᴘʀᴏᴄᴇssᴇs ʀᴜɴɴɪɴɢ. Pʟᴇᴀsᴇ sᴘᴇᴄɪғʏ: `/input [filename.py] [text]`")
    
    target_process.stdin.write((input_text + "\n").encode('utf-8'))
    await target_process.stdin.drain()
    await message.reply_text(f"⌨️ Sᴇɴᴛ ɪɴᴘᴜᴛ sᴜᴄᴄᴇssғᴜʟʟʏ.")

@app.on_message(filters.command("logs"))
async def check_logs(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ sᴇʟᴇᴄᴛᴇᴅ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)

    log_filename = message.command[1] if len(message.command) > 1 else "run.log"
    log_file = os.path.join(get_project_dir(owner_id, proj_name), log_filename)

    if not os.path.exists(log_file): return await message.reply_text(f"❌ Nᴏ ʟᴏɢs ғᴏᴜɴᴅ ɪɴ `{log_filename}`.")

    with open(log_file, "r", encoding="utf-8") as f: lines = f.readlines()
    tail = "".join(lines[-25:]) or "(Eᴍᴘᴛʏ)"
    
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Rᴇғʀᴇsʜ Lᴏɢs", callback_data=f"refresh_log_{log_filename}")]])
    header_text = f"📜 **Lᴏɢs ғᴏʀ** `{log_filename}`:{chr(10)}"
    log_body = safe_text(tail[-3800:])
    final_text = header_text + "```log" + chr(10) + log_body + chr(10) + "```"
    await message.reply_text(final_text, reply_markup=kb)

@app.on_message(filters.command(["export", "backup_proj", "download"]))
async def export_project(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ sᴇʟᴇᴄᴛᴇᴅ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    
    project_dir = get_project_dir(owner_id, proj_name)
    zip_path = f"{proj_name}.zip"
    msg = await message.reply_text("⏳ Cʀᴇᴀᴛɪɴɢ ZIP...")
    
    def _export_zip():
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, _, files in os.walk(project_dir):
                if 'venv' in root or '__pycache__' in root or '.git' in root: continue
                for file in files: zipf.write(os.path.join(root, file), os.path.relpath(os.path.join(root, file), project_dir))
    await asyncio.to_thread(_export_zip)
            
    await msg.edit_text("📤 Uᴘʟᴏᴀᴅɪɴɢ...")
    await message.reply_document(document=zip_path, caption=f"📦 **Wᴏʀᴋsᴘᴀᴄᴇ Bᴀᴄᴋᴜᴘ:** `{proj_name}`")
    os.remove(zip_path)

@app.on_message(filters.command("import"))
async def import_project(client: Client, message: Message):
    await message.reply_text("📥 **Hᴏᴡ ᴛᴏ Iᴍᴘᴏʀᴛ:**\n1️⃣ Usᴇ `/newproject [name]`\n2️⃣ Sᴇɴᴅ ᴍᴇ ᴛʜᴇ `.zip` ғɪʟᴇ ᴅɪʀᴇᴄᴛʟʏ ɪɴ ᴄʜᴀᴛ.")

@app.on_message(filters.command("rename"))
async def rename_item(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    if len(message.command) < 3: return await message.reply_text("Usaɢᴇ: `/rename [old] [new]`")
    
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    old_name, new_name = message.command[1], message.command[2]
    
    if old_name == "collab_audit.log" and owner_id != user_id: return await message.reply_text("❌ Oɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ʀᴇɴᴀᴍᴇ ᴀᴜᴅɪᴛ ʟᴏɢ.")
    if ".." in old_name or ".." in new_name: return await message.reply_text("❌ Iɴᴠᴀʟɪᴅ ᴘᴀᴛʜ.")
    
    project_dir = get_project_dir(owner_id, proj_name)
    old_path = os.path.join(project_dir, old_name)
    
    if not os.path.exists(old_path): return await message.reply_text("❌ Nᴏᴛ ғᴏᴜɴᴅ.")
    os.rename(old_path, os.path.join(project_dir, new_name))
    log_collab_event(owner_id, proj_name, user_id, f"Renamed {old_name} to {new_name}")
    await message.reply_text(f"✅ Rᴇɴᴀᴍᴇᴅ `{old_name}` ᴛᴏ `{new_name}`.")

@app.on_message(filters.command("mkdir"))
async def mkdir_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/mkdir [folder_name]`")
    
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    os.makedirs(os.path.join(get_project_dir(owner_id, proj_name), message.command[1].lstrip("/")), exist_ok=True)
    log_collab_event(owner_id, proj_name, user_id, f"Created directory: {message.command[1]}")
    await message.reply_text(f"✅ Sᴜᴄᴄᴇssғᴜʟʟʏ ᴄʀᴇᴀᴛᴇᴅ `{message.command[1]}`")

@app.on_message(filters.command("rmdir"))
async def remove_dir(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    if len(message.command) < 2: return await message.reply_text("Usaɢᴇ: `/rmdir [folder_name]`")
    
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    dir_name = message.command[1]
    if dir_name in ["venv", ".git"] or ".." in dir_name: return await message.reply_text("❌ Dᴇɴɪᴇᴅ.")
    
    dir_path = os.path.join(get_project_dir(owner_id, proj_name), dir_name)
    if os.path.exists(dir_path) and os.path.isdir(dir_path):
        shutil.rmtree(dir_path)
        log_collab_event(owner_id, proj_name, user_id, f"Deleted directory: {dir_name}")
        await message.reply_text(f"✅ `{dir_name}` ᴅᴇʟᴇᴛᴇᴅ.")
    else: await message.reply_text("❌ Nᴏᴛ ғᴏᴜɴᴅ.")

@app.on_message(filters.command("installreqs"))
async def install_requirements(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    
    req_path = os.path.join(get_project_dir(owner_id, proj_name), "requirements.txt")
    if not os.path.exists(req_path): return await message.reply_text("❌ `requirements.txt` ɴᴏᴛ ғᴏᴜɴᴅ.")
    
    msg = await message.reply_text("⏳ Iɴsᴛᴀʟʟɪɴɢ...")
    await (await asyncio.create_subprocess_shell(f"{os.path.join(get_project_dir(owner_id, proj_name), 'venv', 'bin', 'pip')} install -r {req_path}")).wait()
    log_collab_event(owner_id, proj_name, user_id, f"Manually installed requirements.txt")
    await msg.edit_text("✅ Dᴇᴘᴇɴᴅᴇɴᴄɪᴇs ɪɴsᴛᴀʟʟᴇᴅ!")

@app.on_message(filters.command("myfiles"))
async def myfiles_cmd(client: Client, message: Message):
    active_proj_str = db.get_active_project(message.from_user.id)
    if not active_proj_str: return await message.reply_text("❌ Pʟᴇᴀsᴇ sᴇʟᴇᴄᴛ ᴀ ᴘʀᴏᴊᴇᴄᴛ ғɪʀsᴛ.")
    
    bot_msg = await message.reply_text("⏳ Lᴏᴀᴅɪɴɢ Exᴘʟᴏʀᴇʀ...")
    class MockCallback:
        def __init__(self, msg, usr):
            self.message = msg
            self.data = "fm_."
            self.from_user = usr
        async def answer(self, *args, **kwargs): pass
    await handle_callbacks(client, MockCallback(bot_msg, message.from_user))

@app.on_message(filters.command("tree"))
async def tree_cmd(client: Client, message: Message):
    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Nᴏ ᴀᴄᴛɪᴠᴇ ᴘʀᴏᴊᴇᴄᴛ.")
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    tree = await asyncio.to_thread(generate_tree, get_project_dir(owner_id, proj_name))
    
    header_text = f"🌳 **{proj_name}**{chr(10)}"
    tree_body = tree or "(Eᴍᴘᴛʏ)"
    final_text = header_text + "```text" + chr(10) + tree_body + chr(10) + "```"
    await message.reply_text(final_text)

# ==========================================
# 9. COLLAB-AWARE FILE UPLOADS
# ==========================================
@app.on_message(filters.document & filters.private)
async def handle_file_upload(client: Client, message: Message):
    MAX_FILE_SIZE = 500 * 1024 * 1024 
    if message.document.file_size > MAX_FILE_SIZE: return await message.reply_text("❌ **Upload Denied:** File exceeds the 500 MB limit.")

    user_id = message.from_user.id
    active_proj_str = db.get_active_project(user_id)
    if not active_proj_str: return await message.reply_text("❌ Sᴇʟᴇᴄᴛ ᴀ ᴘʀᴏᴊᴇᴄᴛ ᴏʀ ᴡᴏʀᴋsᴘᴀᴄᴇ ғɪʀsᴛ!")
    
    owner_id, proj_name = resolve_project_owner(user_id, active_proj_str)
    cwd = USER_CWD.get(user_id, ".") 
    target_dir = os.path.join(get_project_dir(owner_id, proj_name), cwd)
    os.makedirs(target_dir, exist_ok=True)
    
    path = os.path.join(target_dir, message.document.file_name)
    msg = await message.reply_text("📥 Dᴏᴡɴʟᴏᴀᴅɪɴɢ...")
    await message.download(path)
    if path.endswith(".zip"):
        def _extract():
            with zipfile.ZipFile(path, 'r') as z: z.extractall(os.path.dirname(path))
            os.remove(path)
        await asyncio.to_thread(_extract)
        
    log_collab_event(owner_id, proj_name, user_id, f"Uploaded file: {message.document.file_name} to {cwd}")
    
    if cwd == ".": await msg.edit_text(f"✅ Sᴀᴠᴇᴅ ᴛᴏ ᴡᴏʀᴋsᴘᴀᴄᴇ ʀᴏᴏᴛ: `{proj_name}`")
    else: await msg.edit_text(f"✅ Sᴀᴠᴇᴅ ᴛᴏ ғᴏʟᴅᴇʀ: `{proj_name}/{cwd}`")

# ==========================================
# 10. STARTUP
# ==========================================
async def main_startup():
    await restore_system(app)
    await app.set_bot_commands([
        BotCommand("start", "Bʏᴛᴇ Hᴏsᴛ Mᴀɪɴ"), 
        BotCommand("myfiles", "Exᴘʟᴏʀᴇʀ/Eᴅɪᴛᴏʀ"),
        BotCommand("myprojects", "Wᴏʀᴋsᴘᴀᴄᴇs"),
        BotCommand("newproject", "Cʀᴇᴀᴛᴇ Pʀᴏᴊᴇᴄᴛ"), 
        BotCommand("addcollab", "Aᴅᴅ Pᴀʀᴛɴᴇʀ"), 
        BotCommand("collabs", "Cᴏʟʟᴀʙ Iɴғᴏ"),
        BotCommand("run", "Rᴜɴ Sᴄʀɪᴘᴛ"), 
        BotCommand("restart", "Rᴇsᴛᴀʀᴛ Fɪʟᴇ"),
        BotCommand("stop", "Sᴛᴏᴘ Sᴄʀɪᴘᴛ"),
        BotCommand("logs", "Vɪᴇᴡ Tᴇʀᴍɪɴᴀʟ Lᴏɢs"),
        BotCommand("backup_proj", "Bᴀᴄᴋᴜᴘ/Dᴏᴡɴʟᴏᴀᴅ"),
        BotCommand("deletefile", "Dᴇʟᴇᴛᴇ Fɪʟᴇ"),
    ])
    print("✅ Byte Host Cloud OS Active! Editor, Collab, & Auto-Heal Engine Running.")
    asyncio.create_task(auto_backup_loop(app))
    await resume_active_processes(app)

if __name__ == "__main__":
    app.start()
    asyncio.get_event_loop().run_until_complete(main_startup())
    idle()
    app.stop()
