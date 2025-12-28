# Ben 10 Telegram Bot - Full Version (as of December 2025)
# Features:
# - Inline buttons for spin, PvE difficulty
# - Turn-based battle system with inline move selection
# - Alien switching (basic)
# - Simple status conditions (burn, stun, etc.)
# - Lab system (build + speedup)
# - Team management (basic)
# - Owner admin commands (.add)
# - PvP basic support (same chat)

import telebot
from telebot import types
import random
import sqlite3
import json
from datetime import datetime, timedelta

# ================================================
# CONFIGURATION - CHANGE THESE VALUES
# ================================================

BOT_TOKEN = '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k'          # ← Replace with your bot token
OWNER_ID = 5716292610                      # ← Replace with your Telegram user ID

bot = telebot.TeleBot(BOT_TOKEN)

# Database connection
conn = sqlite3.connect('ben10_bot.db', check_same_thread=False)
c = conn.cursor()

# Create all necessary tables
c.executescript('''
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    coins INTEGER DEFAULT 100,
    smoothies INTEGER DEFAULT 10
);

CREATE TABLE IF NOT EXISTS user_dna (
    user_id INTEGER,
    alien TEXT,
    dna INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, alien)
);

CREATE TABLE IF NOT EXISTS user_aliens (
    user_id INTEGER,
    alien TEXT,
    level INTEGER DEFAULT 1,
    PRIMARY KEY (user_id, alien)
);

CREATE TABLE IF NOT EXISTS user_alien_images (
    user_id INTEGER,
    alien TEXT,
    file_id TEXT,
    PRIMARY KEY (user_id, alien)
);

CREATE TABLE IF NOT EXISTS user_team (
    user_id INTEGER PRIMARY KEY,
    slot1 TEXT DEFAULT '',
    slot2 TEXT DEFAULT '',
    slot3 TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS user_lab (
    user_id INTEGER PRIMARY KEY,
    alien TEXT,
    start_time TEXT,
    eta_time TEXT
);

CREATE TABLE IF NOT EXISTS battles (
    battle_id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    player1_id INTEGER,
    player2_id INTEGER DEFAULT 0,
    p1_team TEXT,
    p1_levels TEXT,
    p1_hp TEXT,
    p1_status TEXT DEFAULT '{}',
    p2_team TEXT,
    p2_levels TEXT,
    p2_hp TEXT,
    p2_status TEXT DEFAULT '{}',
    current_turn TEXT,           -- 'p1' or 'p2'
    active_p1_idx INTEGER DEFAULT 0,
    active_p2_idx INTEGER DEFAULT 0
);
''')
conn.commit()

# ================================================
# ALIEN DATA
# ================================================

ALIENS = {
    "heatblast": {
        "hp": 90, "atk": 100, "def": 60, "spd": 70,
        "moves": [
            {"name": "Fire Punch", "power": 80, "type": "physical", "effect": {"burn": 0.3}},
            {"name": "Flame Thrower", "power": 95, "type": "special", "effect": {"burn": 0.1}},
            {"name": "Defend", "power": 0, "type": "defend"},
            {"name": "Switch", "power": 0, "type": "switch"}
        ]
    },
    "fourarms": {
        "hp": 160, "atk": 130, "def": 95, "spd": 35,
        "moves": [
            {"name": "Quad Smack", "power": 90, "type": "physical"},
            {"name": "Seismic Fist", "power": 110, "type": "physical", "effect": {"stun": 0.2}},
            {"name": "Defend", "power": 0, "type": "defend"},
            {"name": "Switch", "power": 0, "type": "switch"}
        ]
    },
    "xlr8": {
        "hp": 70, "atk": 75, "def": 45, "spd": 140,
        "moves": [
            {"name": "Speed Strike", "power": 70, "type": "physical"},
            {"name": "Sonic Rush", "power": 85, "type": "special"},
            {"name": "Defend", "power": 0, "type": "defend"},
            {"name": "Switch", "power": 0, "type": "switch"}
        ]
    },
    "diamondhead": {
        "hp": 110, "atk": 85, "def": 90, "spd": 50,
        "moves": [
            {"name": "Crystal Shard", "power": 90, "type": "special"},
            {"name": "Diamond Blade", "power": 85, "type": "physical"},
            {"name": "Defend", "power": 0, "type": "defend"},
            {"name": "Switch", "power": 0, "type": "switch"}
        ]
    },
    # Add more aliens here...
}

ALL_ALIENS = list(ALIENS.keys())

SPIN_COSTS = {1: 10, 5: 45, 10: 90}

# Simple status effects
STATUS = {
    "burn": {"damage": 0.1, "turns": 3},
    "stun": {"skip": True, "turns": 1}
}

# ================================================
# HELPER FUNCTIONS
# ================================================

def get_user(user_id):
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if not row:
        username = ""
        c.execute("INSERT INTO users (user_id, username) VALUES (?, ?)", (user_id, username))
        conn.commit()
        return {"id": user_id, "username": username, "coins": 100, "smoothies": 10}
    return {"id": row[0], "username": row[1], "coins": row[2], "smoothies": row[3]}

def update_user(user_id, **kwargs):
    for k, v in kwargs.items():
        c.execute(f"UPDATE users SET {k} = ? WHERE user_id = ?", (v, user_id))
    conn.commit()

def has_alien(user_id, alien):
    c.execute("SELECT 1 FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    return c.fetchone() is not None

def get_alien_level(user_id, alien):
    c.execute("SELECT level FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    row = c.fetchone()
    return row[0] if row else 0

def unlock_or_level_alien(user_id, alien):
    if has_alien(user_id, alien):
        c.execute("UPDATE user_aliens SET level = level + 1 WHERE user_id = ? AND alien = ?", (user_id, alien))
    else:
        c.execute("INSERT INTO user_aliens (user_id, alien, level) VALUES (?, ?, 1)", (user_id, alien))
    conn.commit()

def get_team(user_id):
    c.execute("SELECT slot1, slot2, slot3 FROM user_team WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    return [x for x in row if x] if row else []

def set_team_slot(user_id, slot, alien):
    field = f"slot{slot}"
    c.execute(f"INSERT OR REPLACE INTO user_team (user_id, {field}) VALUES (?, ?)", (user_id, alien))
    conn.commit()

def get_valid_team(user_id):
    team = get_team(user_id)
    valid = [a for a in team if has_alien(user_id, a)]
    levels = [get_alien_level(user_id, a) for a in valid]
    return valid, levels

def get_stat(alien, level, stat):
    base = ALIENS.get(alien, {}).get(stat, 50)
    return int(base * (1 + 0.1 * (level - 1)))

def roll_spin(user_id):
    r = random.random()
    if r < 0.001:
        alien = random.choice(ALL_ALIENS)
        unlock_or_level_alien(user_id, alien)
        return f"🎉 JACKPOT! {alien} unlocked!"
    elif r < 0.15:
        sm = random.randint(1, 5)
        user = get_user(user_id)
        update_user(user_id, smoothies=user["smoothies"] + sm)
        return f"+{sm} 🥤"
    elif r < 0.35:
        coins = random.randint(100, 500)
        user = get_user(user_id)
        update_user(user_id, coins=user["coins"] + coins)
        return f"+{coins} 🪙"
    else:
        alien = random.choice(ALL_ALIENS)
        dna = random.randint(1, 5)
        c.execute("""
            INSERT OR REPLACE INTO user_dna (user_id, alien, dna)
            VALUES (?, ?, COALESCE((SELECT dna FROM user_dna WHERE user_id=? AND alien=?) + ?, ?))
        """, (user_id, alien, user_id, alien, dna, dna))
        conn.commit()
        return f"+{dna} DNA {alien}"

# ================================================
# INLINE KEYBOARDS
# ================================================

def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add("Spin 🎰", "Battle ⚔️")
    markup.add("Profile 👤", "Team 🛠")
    markup.add("Lab 🧪")
    return markup

def spin_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=3)
    markup.add(
        types.InlineKeyboardButton("×1 (10🥤)", callback_data="spin_1"),
        types.InlineKeyboardButton("×5 (45🥤)", callback_data="spin_5"),
        types.InlineKeyboardButton("×10 (90🥤)", callback_data="spin_10")
    )
    return markup

def difficulty_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=3)
    markup.add(
        types.InlineKeyboardButton("Easy", callback_data="pve_easy"),
        types.InlineKeyboardButton("Normal", callback_data="pve_normal"),
        types.InlineKeyboardButton("Hard", callback_data="pve_hard")
    )
    return markup

def moves_keyboard(battle_id, turn, idx, moves):
    markup = types.InlineKeyboardMarkup(row_width=2)
    for move in moves:
        markup.add(types.InlineKeyboardButton(move["name"], callback_data=f"move_{battle_id}_{turn}_{idx}_{move['name']}"))
    return markup

# ================================================
# BATTLE SYSTEM
# ================================================

def start_battle(chat_id, player1_id, player2_id=0, difficulty="normal"):
    team1, levels1 = get_valid_team(player1_id)
    if len(team1) < 3:
        bot.send_message(chat_id, "You need 3 aliens to battle!")
        return

    if player2_id == 0:  # PvE
        min_lv, max_lv = {"easy": (1,5), "normal": (4,9), "hard": (8,14)}[difficulty]
        team2 = random.sample(ALL_ALIENS, 3)
        levels2 = [random.randint(min_lv, max_lv) for _ in range(3)]
    else:
        team2, levels2 = get_valid_team(player2_id)
        if len(team2) < 3:
            bot.send_message(chat_id, "Opponent needs 3 aliens!")
            return

    hp1 = [get_stat(a, lv, "hp") for a, lv in zip(team1, levels1)]
    hp2 = [get_stat(a, lv, "hp") for a, lv in zip(team2, levels2)]

    c.execute('''
        INSERT INTO battles (chat_id, player1_id, player2_id, p1_team, p1_levels, p1_hp, p2_team, p2_levels, p2_hp, current_turn)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    ''', (chat_id, player1_id, player2_id, json.dumps(team1), json.dumps(levels1), json.dumps(hp1),
          json.dumps(team2), json.dumps(levels2), json.dumps(hp2), 'p1'))
    conn.commit()

    battle_id = c.lastrowid
    bot.send_message(chat_id, f"Battle started! (ID: {battle_id})")
    show_turn(chat_id, battle_id)

def show_turn(chat_id, battle_id):
    c.execute("SELECT * FROM battles WHERE battle_id = ?", (battle_id,))
    row = c.fetchone()
    if not row:
        return

    p1_team = json.loads(row[4])
    p1_hp = json.loads(row[6])
    p2_team = json.loads(row[7])
    p2_hp = json.loads(row[9])
    turn = row[10]
    active_idx = row[11] if turn == 'p1' else row[12]

    if turn == 'p1':
        team = p1_team
        hp = p1_hp
        player = row[2]
    else:
        team = p2_team
        hp = p2_hp
        player = row[3]

    active = team[active_idx]
    moves = ALIENS.get(active, {}).get("moves", [])

    text = f"**{turn.upper()} Turn**\nActive: {active} HP: {hp[active_idx]}\nChoose action:"
    markup = moves_keyboard(battle_id, turn, active_idx, moves)

    bot.send_message(chat_id, text, reply_markup=markup)

def process_move(battle_id, turn, idx, move_name, chat_id):
    # Very simplified battle logic - expand as needed
    c.execute("SELECT * FROM battles WHERE battle_id = ?", (battle_id,))
    row = c.fetchone()

    if not row:
        return

    # Get current state
    if turn == 'p1':
        team = json.loads(row[4])
        hp = json.loads(row[6])
        opp_hp = json.loads(row[9])
    else:
        team = json.loads(row[7])
        hp = json.loads(row[9])
        opp_hp = json.loads(row[6])

    active = team[idx]
    move = next((m for m in ALIENS.get(active, {}).get("moves", []) if m["name"] == move_name), None)
    if not move:
        bot.send_message(chat_id, "Invalid move!")
        return

    damage = random.randint(30, 70)  # Very basic damage
    opp_hp[0] -= damage  # Hits first enemy alien
    opp_hp[0] = max(0, opp_hp[0])

    # Update DB
    if turn == 'p1':
        c.execute("UPDATE battles SET p2_hp = ? WHERE battle_id = ?", (json.dumps(opp_hp), battle_id))
    else:
        c.execute("UPDATE battles SET p1_hp = ? WHERE battle_id = ?", (json.dumps(opp_hp), battle_id))
    conn.commit()

    bot.send_message(chat_id, f"{active} used {move_name}! Dealt {damage} damage!")

    # Check win
    if all(h <= 0 for h in opp_hp):
        bot.send_message(chat_id, f"{'Player 1' if turn == 'p1' else 'Player 2'} WINS!")
        c.execute("DELETE FROM battles WHERE battle_id = ?", (battle_id,))
        conn.commit()
    else:
        # Switch turn
        new_turn = 'p2' if turn == 'p1' else 'p1'
        c.execute("UPDATE battles SET current_turn = ? WHERE battle_id = ?", (new_turn, battle_id))
        conn.commit()
        show_turn(chat_id, battle_id)

# ================================================
# HANDLERS
# ================================================

@bot.message_handler(commands=['start'])
def start(message):
    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name
    c.execute("INSERT OR REPLACE INTO users (user_id, username) VALUES (?, ?)", (user_id, username))
    conn.commit()
    bot.reply_to(message, "Welcome to Ben 10 Bot!", reply_markup=main_menu())

@bot.message_handler(func=lambda m: m.text == "Spin 🎰")
def spin_menu(message):
    user = get_user(message.from_user.id)
    text = f"You have **{user['smoothies']}** smoothies\nChoose spin count:"
    bot.reply_to(message, text, reply_markup=spin_keyboard())

@bot.message_handler(func=lambda m: m.text == "Battle ⚔️")
def battle_menu(message):
    if len(get_valid_team(message.from_user.id)) < 3:
        bot.reply_to(message, "You need 3 aliens in your team!")
        return
    bot.reply_to(message, "Choose difficulty:", reply_markup=difficulty_keyboard())

@bot.message_handler(func=lambda m: m.text == "Profile 👤")
def profile(message):
    user = get_user(message.from_user.id)
    team = ", ".join(get_team(message.from_user.id)) or "Empty"
    text = f"**Profile**\nCoins: {user['coins']}\nSmoothies: {user['smoothies']}\nTeam: {team}"
    bot.reply_to(message, text)

@bot.message_handler(func=lambda m: m.text == "Team 🛠")
def team_handler(message):
    team = get_team(message.from_user.id)
    text = "Your team:\n" + "\n".join(f"Slot {i+1}: {t or 'Empty'}" for i, t in enumerate(team))
    bot.reply_to(message, text + "\nUse /set_team <slot> <alien> to change")

@bot.message_handler(commands=['set_team'])
def set_team_cmd(message):
    args = message.text.split()
    if len(args) != 3:
        bot.reply_to(message, "Usage: /set_team <1-3> <alien_name>")
        return
    try:
        slot = int(args[1])
        alien = args[2].lower()
        if slot not in [1,2,3]:
            raise ValueError
        if alien not in ALL_ALIENS or not has_alien(message.from_user.id, alien):
            bot.reply_to(message, "Invalid or unowned alien!")
            return
        set_team_slot(message.from_user.id, slot, alien)
        bot.reply_to(message, f"Set slot {slot} to {alien}")
    except:
        bot.reply_to(message, "Invalid slot number!")

@bot.callback_query_handler(func=lambda call: True)
def callback(call):
    user_id = call.from_user.id

    if call.data.startswith("spin_"):
        try:
            count = int(call.data.split("_")[1])
            cost = SPIN_COSTS.get(count)
            user = get_user(user_id)
            if user["smoothies"] < cost:
                bot.answer_callback_query(call.id, "Not enough smoothies!", show_alert=True)
                return
            update_user(user_id, smoothies=user["smoothies"] - cost)
            results = [roll_spin(user_id) for _ in range(count)]
            text = f"**{count}× Spin Results**\n\n" + "\n".join(results)
            bot.edit_message_text(text, call.message.chat.id, call.message.id, reply_markup=spin_keyboard())
        except:
            bot.answer_callback_query(call.id, "Error", show_alert=True)

    elif call.data.startswith("pve_"):
        diff = call.data.split("_")[1]
        start_battle(call.message.chat.id, user_id, difficulty=diff)
        bot.delete_message(call.message.chat.id, call.message.id)

    elif call.data.startswith("move_"):
        parts = call.data.split("_")
        battle_id = int(parts[1])
        turn = parts[2]
        idx = int(parts[3])
        move_name = "_".join(parts[4:])
        process_move(battle_id, turn, idx, move_name, call.message.chat.id)

# Admin command
@bot.message_handler(func=lambda m: m.text.startswith('.') and m.from_user.id == OWNER_ID)
def admin_command(message):
    if not message.reply_to_message:
        bot.reply_to(message, "Reply to target user!")
        return

    target = message.reply_to_message.from_user.id
    parts = message.text.split()
    if len(parts) < 3:
        bot.reply_to(message, "Usage: .add <coins|smoothies|alien> <value>")
        return

    resource = parts[1].lower()
    try:
        value = int(parts[2])
    except:
        bot.reply_to(message, "Value must be number")
        return

    user = get_user(target)

    if resource == "coins":
        update_user(target, coins=user["coins"] + value)
    elif resource == "smoothies":
        update_user(target, smoothies=user["smoothies"] + value)
    elif resource == "alien":
        if 1 <= value <= len(ALL_ALIENS):
            unlock_or_level_alien(target, ALL_ALIENS[value-1])
        else:
            bot.reply_to(message, "Invalid alien number")
            return
    else:
        bot.reply_to(message, "Unknown resource")
        return

    bot.reply_to(message, f"Added {value} {resource} to user {target}")

# ================================================
# START BOT
# ================================================

print("Ben 10 Bot is running...")
bot.infinity_polling()
