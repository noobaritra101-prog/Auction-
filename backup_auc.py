import telebot
import random
import sqlite3
import os
import sys
import requests
from telebot import types
from datetime import datetime

# --- CONFIGURATION ---
BOT_TOKEN = '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k'
OWNER_ID =  5716292610 # Your Telegram ID
GITHUB_URL = "https://raw.githubusercontent.com/USER/REPO/main/bot.py"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode='HTML')
alien_registry = {}
active_battles = {}

# --- DATABASE SETUP ---
conn = sqlite3.connect('ben10bot.db', check_same_thread=False)
c = conn.cursor()

def init_db():
    c.execute('''CREATE TABLE IF NOT EXISTS users 
                 (user_id INTEGER PRIMARY KEY, coins INTEGER DEFAULT 100, smoothies INTEGER DEFAULT 10)''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_dna 
                 (user_id INTEGER, alien TEXT, dna INTEGER DEFAULT 0, PRIMARY KEY(user_id, alien))''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_aliens 
                 (user_id INTEGER, alien TEXT, level INTEGER DEFAULT 1, PRIMARY KEY(user_id, alien))''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_alien_images 
                 (user_id INTEGER, alien TEXT, file_id TEXT, PRIMARY KEY(user_id, alien))''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_team 
                 (user_id INTEGER PRIMARY KEY, s1 TEXT, s2 TEXT, s3 TEXT)''')
    conn.commit()

init_db()

# --- HELPER FUNCTIONS ---
def get_user_data(user_id):
    c.execute("SELECT coins, smoothies FROM users WHERE user_id = ?", (user_id,))
    res = c.fetchone()
    if not res:
        c.execute("INSERT INTO users (user_id) VALUES (?)", (user_id,))
        conn.commit()
        return 100, 10
    return res

def scale_stat(base, level):
    # Stats increase by 10% per level up to level 15
    return int(base * (1 + (min(level, 15) - 1) * 0.1))

# --- DATA LOADER ---
@bot.message_handler(commands=['dataload'])
def load_data(message):
    global alien_registry
    try:
        with open('aliens.txt', 'r') as f:
            for line in f:
                name, moves_raw, stats_raw = line.strip().split('|')
                moves = []
                for m in moves_raw.split(','):
                    m_parts = m.split(':')
                    moves.append({'name': m_parts[0], 'pwr': int(m_parts[1]), 'lvl': int(m_parts[2])})
                stats = [int(s) for s in stats_raw.split(',')]
                alien_registry[name.lower()] = {
                    'moves': moves, 'hp': stats[0], 'atk': stats[1], 'def': stats[2], 'spd': stats[3]
                }
        bot.reply_to(message, f"🧬 <b>Database Loaded!</b> {len(alien_registry)} aliens found.")
    except Exception as e:
        bot.reply_to(message, f"❌ Error loading aliens.txt: {e}")

# --- OWNER COMMANDS ---
@bot.message_handler(regexp=r"^\.add (\w+) (\d+)")
def owner_add(message):
    if message.from_user.id != OWNER_ID: return
    try:
        resource = message.text.split()[1].lower()
        amount = int(message.text.split()[2])
        if resource == "coins":
            c.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (amount, message.from_user.id))
        elif resource == "smoothies":
            c.execute("UPDATE users SET smoothies = smoothies + ? WHERE user_id = ?", (amount, message.from_user.id))
        conn.commit()
        bot.reply_to(message, f"✅ Added {amount} {resource}!")
    except: pass

# --- PROFILE & LAB ---
@bot.message_handler(commands=['profile'])
def profile(message):
    coins, smoothies = get_user_data(message.from_user.id)
    text = f"👤 <b>OMNITRIX CARRIER</b>\n\n🪙 Coins: <code>{coins}</code>\n🥤 Smoothies: <code>{smoothies}</code>"
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🧪 DNA Lab", callback_data="view_lab"))
    bot.send_message(message.chat.id, text, reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == "view_lab")
def view_lab(call):
    user_id = call.from_user.id
    c.execute("SELECT alien, dna FROM user_dna WHERE user_id = ? AND dna > 0", (user_id,))
    rows = c.fetchall()
    text = "🧪 <b>DNA REPOSITORY</b>\n\n"
    markup = types.InlineKeyboardMarkup()
    if not rows: text += "No DNA collected yet."
    for alien, amt in rows:
        text += f"🧬 {alien.title()}: {amt}/100\n"
        if amt >= 100:
            markup.add(types.InlineKeyboardButton(f"Unlock {alien.title()}", callback_data=f"unlock_{alien}"))
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("unlock_"))
def unlock_alien(call):
    alien = call.data.split("_")[1]
    user_id = call.from_user.id
    c.execute("SELECT dna FROM user_dna WHERE user_id = ? AND alien = ?", (user_id, alien))
    dna = c.fetchone()[0]
    if dna >= 100:
        c.execute("UPDATE user_dna SET dna = dna - 100 WHERE user_id = ? AND alien = ?", (user_id, alien))
        c.execute("INSERT OR IGNORE INTO user_aliens (user_id, alien) VALUES (?, ?)", (user_id, alien))
        conn.commit()
        bot.answer_callback_query(call.id, f"🎉 {alien.title()} Unlocked!")
        view_lab(call)

# --- STATS & IMAGE ---
@bot.message_handler(commands=['set_image'])
def set_image(message):
    if not message.reply_to_message or not message.reply_to_message.photo:
        return bot.reply_to(message, "Reply to a photo with <code>/set_image alien_name</code>")
    args = message.text.split()
    if len(args) < 2: return
    alien = args[1].lower()
    file_id = message.reply_to_message.photo[-1].file_id
    c.execute("INSERT OR REPLACE INTO user_alien_images VALUES (?, ?, ?)", (message.from_user.id, alien, file_id))
    conn.commit()
    bot.reply_to(message, f"✅ Image set for {alien}!")

@bot.message_handler(commands=['stats'])
def show_stats(message):
    args = message.text.split()
    if len(args) < 2: return
    alien = args[1].lower()
    user_id = message.from_user.id
    
    c.execute("SELECT level FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    res = c.fetchone()
    if not res: return bot.reply_to(message, "You don't own this alien.")
    
    lvl = res[0]
    data = alien_registry.get(alien, {'hp': 100, 'atk': 10, 'def': 10, 'moves': []})
    hp = scale_stat(data['hp'], lvl)
    atk = scale_stat(data['atk'], lvl)
    
    text = f"👽 <b>{alien.upper()}</b>\n⭐ Level: {lvl}/15\n❤️ HP: {hp}\n⚔️ ATK: {atk}\n\n<b>MOVES:</b>\n"
    for m in data['moves']:
        text += f"{'✅' if lvl >= m['lvl'] else '🔒'} {m['name']} (Lv.{m['lvl']})\n"

    markup = types.InlineKeyboardMarkup()
    if lvl < 15:
        markup.add(types.InlineKeyboardButton(f"Level Up ({lvl*200} 🪙)", callback_data=f"lvlup_{alien}"))
    
    c.execute("SELECT file_id FROM user_alien_images WHERE user_id = ? AND alien = ?", (user_id, alien))
    img = c.fetchone()
    if img: bot.send_photo(message.chat.id, img[0], caption=text, reply_markup=markup)
    else: bot.send_message(message.chat.id, text, reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("lvlup_"))
def level_up_callback(call):
    alien = call.data.split("_")[1]
    user_id = call.from_user.id
    c.execute("SELECT level FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    lvl = c.fetchone()[0]
    cost = lvl * 200
    coins, _ = get_user_data(user_id)
    
    if coins >= cost:
        c.execute("UPDATE users SET coins = coins - ? WHERE user_id = ?", (cost, user_id))
        c.execute("UPDATE user_aliens SET level = level + 1 WHERE user_id = ? AND alien = ?", (user_id, alien))
        conn.commit()
        bot.answer_callback_query(call.id, f"Level Up! Now Lv.{lvl+1}")
        # Refresh stats view (requires re-sending or editing)
    else:
        bot.answer_callback_query(call.id, "Not enough coins!", show_alert=True)

# --- BATTLE BOARD & LOGIC ---
@bot.message_handler(commands=['pve'])
def start_pve(message):
    user_id = message.from_user.id
    c.execute("SELECT alien, level FROM user_aliens WHERE user_id = ? LIMIT 1", (user_id,))
    p_alien = c.fetchone()
    if not p_alien: return bot.reply_to(message, "You need at least one alien!")
    
    e_name = random.choice(list(alien_registry.keys()))
    e_data = alien_registry[e_name]
    
    active_battles[user_id] = {
        'p_name': p_alien[0], 'p_lvl': p_alien[1], 'p_hp': scale_stat(alien_registry[p_alien[0]]['hp'], p_alien[1]),
        'e_name': e_name, 'e_hp': e_data['hp'], 'turn': 'player'
    }
    send_battle_screen(message.chat.id, user_id)

def send_battle_screen(chat_id, user_id, message_id=None):
    b = active_battles[user_id]
    text = (f"<b>BATTLE FIELD</b>\n━━━━━━━━━━━━━━━\n"
            f"👿 <b>{b['e_name'].upper()}</b>\nHP: {'❤️' * (b['e_hp']//20)} ({b['e_hp']})\n"
            f"━━━━━━━━━━━━━━━\n"
            f"👤 <b>{b['p_name'].upper()}</b>\nHP: {'💚' * (b['p_hp']//20)} ({b['p_hp']})\n"
            f"━━━━━━━━━━━━━━━")
    
    markup = types.InlineKeyboardMarkup()
    moves = [m for m in alien_registry[b['p_name']]['moves'] if b['p_lvl'] >= m['lvl']]
    row = [types.InlineKeyboardButton(m['name'], callback_data=f"atk_{m['name']}") for m in moves[:3]]
    markup.row(*row)
    markup.add(types.InlineKeyboardButton("🏃 Run", callback_data="run_battle"))
    
    if message_id: bot.edit_message_text(text, chat_id, message_id, reply_markup=markup)
    else: bot.send_message(chat_id, text, reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("atk_"))
def handle_battle_attack(call):
    user_id = call.from_user.id
    if user_id not in active_battles: return
    
    b = active_battles[user_id]
    move_name = call.data.split("_")[1]
    
    # Player Move
    move_data = next(m for m in alien_registry[b['p_name']]['moves'] if m['name'] == move_name)
    dmg = move_data['pwr'] + (b['p_lvl'] * 2)
    b['e_hp'] -= dmg
    
    if b['e_hp'] <= 0:
        bot.edit_message_text("🏆 <b>VICTORY!</b>\nYou won 50 coins and 5 DNA!", call.message.chat.id, call.message.message_id)
        c.execute("UPDATE users SET coins = coins + 50 WHERE user_id = ?", (user_id,))
        c.execute("INSERT OR REPLACE INTO user_dna (user_id, alien, dna) VALUES (?, ?, (SELECT dna FROM user_dna WHERE user_id=? AND alien=?)+5)", (user_id, b['e_name'], user_id, b['e_name']))
        conn.commit()
        del active_battles[user_id]
        return

    # Enemy Move
    e_move = random.choice(alien_registry[b['e_name']]['moves'])
    b['p_hp'] -= e_move['pwr']
    
    if b['p_hp'] <= 0:
        bot.edit_message_text("💀 <b>DEFEATED!</b>\nYou retreated to the lab.", call.message.chat.id, call.message.message_id)
        del active_battles[user_id]
        return

    send_battle_screen(call.message.chat.id, user_id, call.message.message_id)

# --- LUCK ROYALE ---
@bot.message_handler(commands=['luckroyale'])
def luck_royale(message):
    text = "✨ <b>LUCK ROYALE</b> ✨\n\n1 Spin: 10 🥤\n10 Spins: 90 🥤"
    markup = types.InlineKeyboardMarkup()
    markup.row(types.InlineKeyboardButton("Spin 1x", callback_data="spin_1"),
               types.InlineKeyboardButton("Spin 10x", callback_data="spin_10"))
    bot.send_message(message.chat.id, text, reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("spin_"))
def spin_logic(call):
    count = int(call.data.split("_")[1])
    user_id = call.from_user.id
    cost = 10 if count == 1 else 90
    _, smoothies = get_user_data(user_id)
    
    if smoothies < cost:
        return bot.answer_callback_query(call.id, "Need more smoothies!", show_alert=True)
    
    c.execute("UPDATE users SET smoothies = smoothies - ? WHERE user_id = ?", (cost, user_id))
    results = []
    for _ in range(count):
        loot = random.choices(["coins", "dna", "smoothie"], weights=[50, 40, 10])[0]
        if loot == "coins":
            amt = random.randint(50, 200)
            c.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (amt, user_id))
            results.append(f"🪙 {amt} Coins")
        elif loot == "dna":
            alien = random.choice(list(alien_registry.keys()))
            amt = random.randint(5, 15)
            c.execute("INSERT OR REPLACE INTO user_dna (user_id, alien, dna) VALUES (?, ?, (SELECT COALESCE((SELECT dna FROM user_dna WHERE user_id=? AND alien=?),0))+?)", (user_id, alien, user_id, alien, amt))
            results.append(f"🧬 {amt} {alien.title()} DNA")
    
    conn.commit()
    bot.edit_message_text(f"🎰 <b>RESULTS</b>\n\n" + "\n".join(results), call.message.chat.id, call.message.message_id)

# --- SYSTEM ---
@bot.message_handler(commands=['update'])
def update_bot(message):
    if message.from_user.id != OWNER_ID: return
    bot.reply_to(message, "🚀 <b>Downloading Update...</b>")
    r = requests.get(GITHUB_URL)
    with open(__file__, 'wb') as f: f.write(r.content)
    os.execv(sys.executable, ['python'] + sys.argv)

if __name__ == '__main__':
    print("Bot is alive...")
    bot.infinity_polling()
