import telebot
import random
import sqlite3
import re
from datetime import datetime, timedelta
from telebot import types

# Replace with your bot token from BotFather
BOT_TOKEN = '8203274887:AAH3lKGktPSPiEyvzhsvJ0w-3eB_r0Rv_3k'
bot = telebot.TeleBot(BOT_TOKEN)

# Replace with your real Telegram user ID
OWNER_ID = 5716292610  # ← YOUR USER ID HERE

# Database
conn = sqlite3.connect('ben10bot.db', check_same_thread=False)
c = conn.cursor()

# Create tables
c.execute('''CREATE TABLE IF NOT EXISTS users
             (user_id INTEGER PRIMARY KEY, username TEXT, coins INTEGER DEFAULT 100, smoothies INTEGER DEFAULT 10)''')
c.execute('''CREATE TABLE IF NOT EXISTS user_dna
             (user_id INTEGER, alien TEXT, dna INTEGER, PRIMARY KEY(user_id, alien))''')
c.execute('''CREATE TABLE IF NOT EXISTS user_aliens
             (user_id INTEGER, alien TEXT, level INTEGER DEFAULT 1, PRIMARY KEY(user_id, alien))''')
c.execute('''CREATE TABLE IF NOT EXISTS user_alien_images
             (user_id INTEGER, alien TEXT, file_id TEXT, PRIMARY KEY(user_id, alien))''')
c.execute('''CREATE TABLE IF NOT EXISTS user_team
             (user_id INTEGER PRIMARY KEY, slot1 TEXT DEFAULT '', slot2 TEXT DEFAULT '', slot3 TEXT DEFAULT '')''')
c.execute('''CREATE TABLE IF NOT EXISTS user_lab
             (user_id INTEGER PRIMARY KEY, alien TEXT, start_time TEXT, eta_time TEXT)''')
conn.commit()

# Alien data: base stats
alien_data = {
    'heatblast': {'hp': 90, 'atk': 100, 'def': 60, 'spd': 70},
    'wildmutt': {'hp': 100, 'atk': 80, 'def': 70, 'spd': 60},
    'diamondhead': {'hp': 110, 'atk': 85, 'def': 90, 'spd': 50},
    'xlr8': {'hp': 70, 'atk': 75, 'def': 45, 'spd': 140},
    'grey_matter': {'hp': 40, 'atk': 35, 'def': 35, 'spd': 110},
    'four_arms': {'hp': 160, 'atk': 130, 'def': 95, 'spd': 35},
    'stinkfly': {'hp': 80, 'atk': 70, 'def': 50, 'spd': 105},
    'ripjaws': {'hp': 120, 'atk': 95, 'def': 75, 'spd': 65},
    'upgrade': {'hp': 85, 'atk': 90, 'def': 65, 'spd': 80},
    'ghostfreak': {'hp': 75, 'atk': 85, 'def': 50, 'spd': 95},
    'cannonbolt': {'hp': 140, 'atk': 80, 'def': 110, 'spd': 45},
    'wildvine': {'hp': 110, 'atk': 75, 'def': 85, 'spd': 40},
    'upchuck': {'hp': 60, 'atk': 110, 'def': 50, 'spd': 55},
    'way_big': {'hp': 200, 'atk': 150, 'def': 120, 'spd': 25},
    'swampfire': {'hp': 130, 'atk': 105, 'def': 85, 'spd': 45},
    'big_chill': {'hp': 95, 'atk': 90, 'def': 70, 'spd': 85},
    'jetray': {'hp': 85, 'atk': 95, 'def': 55, 'spd': 125},
    'humungousaur': {'hp': 170, 'atk': 140, 'def': 105, 'spd': 30},
    'spidermonkey': {'hp': 90, 'atk': 80, 'def': 60, 'spd': 90},
    'goop': {'hp': 70, 'atk': 85, 'def': 45, 'spd': 75},
    'alien_x': {'hp': 1000, 'atk': 1000, 'def': 1000, 'spd': 100},
    'rath': {'hp': 120, 'atk': 115, 'def': 70, 'spd': 60},
    'clockwork': {'hp': 100, 'atk': 70, 'def': 80, 'spd': 50},
    # Add more aliens here if desired
}

all_aliens = list(alien_data.keys())

SPIN_COSTS = {1: 10, 5: 45, 10: 90}

def update_user_name(user_id, username):
    c.execute("UPDATE users SET username = ? WHERE user_id = ?", (username, user_id))
    conn.commit()

def get_user(user_id):
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if not row:
        username = ''  # Will be updated later
        c.execute("INSERT INTO users (user_id, username, coins, smoothies) VALUES (?, ?, 100, 10)", (user_id, username))
        conn.commit()
        row = (user_id, username, 100, 10)
    return {'id': row[0], 'username': row[1], 'coins': row[2], 'smoothies': row[3]}

def update_coins(user_id, coins):
    c.execute("UPDATE users SET coins = ? WHERE user_id = ?", (coins, user_id))
    conn.commit()

def update_smoothies(user_id, smoothies):
    c.execute("UPDATE users SET smoothies = ? WHERE user_id = ?", (smoothies, user_id))
    conn.commit()

def add_dna(user_id, alien, amount):
    c.execute("SELECT dna FROM user_dna WHERE user_id = ? AND alien = ?", (user_id, alien))
    row = c.fetchone()
    if row:
        new_dna = row[0] + amount
        c.execute("UPDATE user_dna SET dna = ? WHERE user_id = ? AND alien = ?", (new_dna, user_id, alien))
    else:
        c.execute("INSERT INTO user_dna (user_id, alien, dna) VALUES (?, ?, ?)", (user_id, alien, amount))
    conn.commit()

def has_alien(user_id, alien):
    c.execute("SELECT 1 FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    return c.fetchone() is not None

def get_alien_level(user_id, alien):
    c.execute("SELECT level FROM user_aliens WHERE user_id = ? AND alien = ?", (user_id, alien))
    row = c.fetchone()
    return row[0] if row else 0

def add_or_level_alien(user_id, alien):
    level = get_alien_level(user_id, alien)
    if level == 0:
        c.execute("INSERT INTO user_aliens (user_id, alien, level) VALUES (?, ?, 1)", (user_id, alien))
    else:
        new_level = level + 1
        c.execute("UPDATE user_aliens SET level = ? WHERE user_id = ? AND alien = ?", (new_level, user_id, alien))
    conn.commit()

def get_alien_image(user_id, alien):
    c.execute("SELECT file_id FROM user_alien_images WHERE user_id = ? AND alien = ?", (user_id, alien))
    row = c.fetchone()
    return row[0] if row else None

def set_alien_image(user_id, alien, file_id):
    c.execute("INSERT OR REPLACE INTO user_alien_images (user_id, alien, file_id) VALUES (?, ?, ?)", (user_id, alien, file_id))
    conn.commit()

def get_team(user_id):
    c.execute("SELECT slot1, slot2, slot3 FROM user_team WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if not row:
        row = ('', '', '')
    return list(row)

def set_team_slot(user_id, slot, alien):
    slots = get_team(user_id)
    if slot == 1:
        slots[0] = alien
    elif slot == 2:
        slots[1] = alien
    elif slot == 3:
        slots[2] = alien
    c.execute("INSERT OR REPLACE INTO user_team (user_id, slot1, slot2, slot3) VALUES (?, ?, ?, ?)",
              (user_id, slots[0], slots[1], slots[2]))
    conn.commit()

def clear_team_slot(user_id, slot):
    set_team_slot(user_id, slot, '')

def get_valid_team(user_id):
    team = get_team(user_id)
    valid = []
    levels = {}
    for alien in team:
        if alien and has_alien(user_id, alien):
            valid.append(alien)
            levels[alien] = get_alien_level(user_id, alien)
    return valid, levels

def get_stat(alien, level, stat):
    base = alien_data[alien][stat]
    return int(base * (1 + 0.1 * (level - 1)))

def roll_spin(user_id):
    r = random.random()
    if r < 0.001:  # 0.1% full alien
        alien = random.choice(all_aliens)
        add_or_level_alien(user_id, alien)
        return f"🎉 JACKPOT! Full **{alien}** unlocked! 🚀"
    elif r < 0.151:  # 15% smoothies
        sm = random.randint(1, 5)
        user = get_user(user_id)
        user['smoothies'] += sm
        update_smoothies(user_id, user['smoothies'])
        return f"🥤 **{sm} Smoothies**"
    elif r < 0.351:  # 20% coins
        coins_amt = random.randint(100, 500)
        user = get_user(user_id)
        user['coins'] += coins_amt
        update_coins(user_id, user['coins'])
        return f"🪙 **{coins_amt} Coins**"
    else:  # 64.9% DNA
        alien = random.choice(all_aliens)
        dna_amt = random.randint(1, 5)
        add_dna(user_id, alien, dna_amt)
        return f"🧬 **{dna_amt} {alien} DNA**"

def check_lab(user_id, chat_id):
    c.execute("SELECT alien, start_time, eta_time FROM user_lab WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if row:
        eta = datetime.fromisoformat(row[2])
        now = datetime.now()
        if now >= eta:
            add_or_level_alien(user_id, row[0])
            c.execute("DELETE FROM user_lab WHERE user_id = ?", (user_id,))
            conn.commit()
            bot.send_message(chat_id, f"🏭 **Lab complete!** Gained **{row[0]}** alien! 🎉")
            return "Lab idle"
        else:
            remain = eta - now
            hours = max(0, remain.total_seconds() / 3600)
            mins = max(0, (remain.total_seconds() % 3600) / 60)
            return f"Building **{row[0]}**: {int(hours)}h {int(mins)}m left"
    return "Lab idle"

def start_lab_build(user_id, alien, chat_id):
    c.execute("SELECT dna FROM user_dna WHERE user_id = ? AND alien = ?", (user_id, alien))
    row = c.fetchone()
    if row and row[0] >= 100:
        new_dna = row[0] - 100
        c.execute("UPDATE user_dna SET dna = ? WHERE user_id = ? AND alien = ?", (new_dna, user_id, alien))
        start_time = datetime.now().isoformat()
        eta_time = (datetime.now() + timedelta(hours=24)).isoformat()
        c.execute("INSERT OR REPLACE INTO user_lab (user_id, alien, start_time, eta_time) VALUES (?, ?, ?, ?)",
                  (user_id, alien, start_time, eta_time))
        conn.commit()
        bot.send_message(chat_id, f"🏭 Started building **{alien}** in lab! ETA: 24 hours.")
        return True
    else:
        bot.send_message(chat_id, f"❌ Not enough DNA for **{alien}** (need 100)")
        return False

def speedup_lab(user_id, chat_id):
    c.execute("SELECT eta_time FROM user_lab WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if not row:
        bot.send_message(chat_id, "❌ No active lab build.")
        return
    eta = datetime.fromisoformat(row[0])
    now = datetime.now()
    if now >= eta:
        bot.send_message(chat_id, "✅ Lab already complete!")
        return
    remain_sec = (eta - now).total_seconds()
    hours = remain_sec / 3600
    cost = int(hours * 50)
    user = get_user(user_id)
    if user['coins'] < cost:
        bot.send_message(chat_id, f"❌ Need {cost} 🪙 (have {user['coins']})")
        return
    update_coins(user_id, user['coins'] - cost)
    c.execute("UPDATE user_lab SET eta_time = ? WHERE user_id = ?", (now.isoformat(), user_id))
    conn.commit()
    bot.send_message(chat_id, f"⚡ Lab speeded up! Cost: **{cost} 🪙**")

def calc_dmg(atk, df):
    return max(1, int(atk * random.uniform(0.85, 1.15) - df * 0.4))

def simulate_battle(p_team, p_levels, e_team, e_levels, is_pvp=False):
    p_hp = [get_stat(alien, lv, 'hp') for alien, lv in zip(p_team, p_levels.values())]
    e_hp = [get_stat(alien, lv, 'hp') for alien, lv in zip(e_team, e_levels)]
    log = []
    p_alive = [True] * 3
    e_alive = [True] * 3
    turn = 0
    max_turns = 200

    while any(p_alive) and any(e_alive) and turn < max_turns:
        turn += 1
        # Collect actors
        actors = []
        for i in range(3):
            if p_alive[i]:
                spd = get_stat(p_team[i], list(p_levels.values())[i], 'spd')
                actors.append(('p', i, spd))
        for i in range(3):
            if e_alive[i]:
                spd = get_stat(e_team[i], e_levels[i], 'spd')
                actors.append(('e', i, spd))
        actors.sort(key=lambda x: -x[2])  # Fastest first

        for act_type, act_idx, _ in actors:
            if not any(p_alive) or not any(e_alive):
                break
            if act_type == 'p':
                tgt_idx = random.choice([j for j in range(3) if e_alive[j]])
                atk = get_stat(p_team[act_idx], list(p_levels.values())[act_idx], 'atk')
                df = get_stat(e_team[tgt_idx], e_levels[tgt_idx], 'def')
                dmg = calc_dmg(atk, df)
                e_hp[tgt_idx] -= dmg
                log.append(f"💥 **{p_team[act_idx]}** deals {dmg} to **{e_team[tgt_idx]}** (HP: {max(0, e_hp[tgt_idx])})")
                if e_hp[tgt_idx] <= 0:
                    e_alive[tgt_idx] = False
            else:
                tgt_idx = random.choice([j for j in range(3) if p_alive[j]])
                atk = get_stat(e_team[act_idx], e_levels[act_idx], 'atk')
                df = get_stat(p_team[tgt_idx], list(p_levels.values())[tgt_idx], 'def')
                dmg = calc_dmg(atk, df)
                p_hp[tgt_idx] -= dmg
                log.append(f"⚔️ Enemy **{e_team[act_idx]}** deals {dmg} to **{p_team[tgt_idx]}** (HP: {max(0, p_hp[tgt_idx])})")
                if p_hp[tgt_idx] <= 0:
                    p_alive[tgt_idx] = False

    win = any(p_alive)
    log = log[-15:]  # Last 15 lines
    avg_e_lv = sum(e_levels) / 3
    reward_coins = int(avg_e_lv * 15) if win else 0
    reward_smoothies = random.randint(1, 3) if win else 0
    return win, reward_coins, reward_smoothies, '\n'.join(log)

def generate_pve_team(diff='normal'):
    lv_ranges = {'easy': (1, 4), 'normal': (3, 7), 'hard': (5, 12)}
    lmin, lmax = lv_ranges.get(diff, (3, 7))
    team = [random.choice(all_aliens) for _ in range(3)]
    levels = [random.randint(lmin, lmax) for _ in range(3)]
    return team, levels

@bot.message_handler(commands=['start'])
def start(message):
    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name
    update_user_name(user_id, username)
    bot.reply_to(message, "🛸 **Ben 10 Bot!** 🛸\n\n"
                          "Collect DNA, build aliens in lab, form team and battle!\n\n"
                          "**Commands:**\n"
                          "/profile - Balance & team\n"
                          "/spin [1/5/10] - Luck Royale\n"
                          "/dna - Your DNA\n"
                          "/aliens - Your aliens\n"
                          "/lab - Lab status\n"
                          "/lab build <alien> - Start build\n"
                          "/speedup - Speedup lab\n"
                          "/stats <alien> - Stats\n"
                          "/add_image <alien> - Reply to image\n"
                          "/team - Show team\n"
                          "/team set <1-3> <alien> - Set\n"
                          "/team clear <1-3>\n"
                          "/pve [easy|normal|hard] - PvE\n"
                          "/challenge - Reply to player for PvP\n"
                          "/levelup <alien> - Level up")

@bot.message_handler(commands=['profile'])
def profile(message):
    user_id = message.from_user.id
    user = get_user(user_id)
    lab_status = check_lab(user_id, message.chat.id)
    team = get_team(user_id)
    team_str = []
    for i, alien in enumerate(team, 1):
        if alien and has_alien(user_id, alien):
            lv = get_alien_level(user_id, alien)
            team_str.append(f"Slot{i}: **{alien}** Lv{lv}")
        else:
            team_str.append(f"Slot{i}: Empty")
    team_text = '\n'.join(team_str)
    text = f"👤 **{user['username']}**\n\n" \
           f"🪙 **{user['coins']} Coins**\n" \
           f"🥤 **{user['smoothies']} Smoothies**\n\n" \
           f"🏭 **Lab:** {lab_status}\n\n" \
           f"**Team:**\n{team_text}"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['spin'])
def spin(message):
    user_id = message.from_user.id
    user = get_user(user_id)
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, "Usage: /spin 1|5|10")
        return
    try:
        num_spins = int(args[1])
        cost = SPIN_COSTS.get(num_spins, 0)
        if cost == 0:
            raise ValueError
        if user['smoothies'] < cost:
            bot.reply_to(message, f"❌ Need {cost} 🥤 (have {user['smoothies']})")
            return
        update_smoothies(user_id, user['smoothies'] - cost)
        results = [roll_spin(user_id) for _ in range(num_spins)]
        text = f"**{num_spins} Spins!** Cost: {cost} 🥤\n\n" + '\n'.join(results)
        bot.reply_to(message, text, parse_mode='Markdown')
    except:
        bot.reply_to(message, "❌ Invalid: /spin 1|5|10")

@bot.message_handler(commands=['dna'])
def dna(message):
    user_id = message.from_user.id
    c.execute("SELECT alien, dna FROM user_dna WHERE user_id = ? AND dna > 0", (user_id,))
    rows = c.fetchall()
    if not rows:
        bot.reply_to(message, "No DNA collected.")
        return
    text = "**Your DNA:**\n"
    for alien, amt in rows:
        text += f"🧬 **{alien}**: {amt}\n"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['aliens'])
def aliens(message):
    user_id = message.from_user.id
    c.execute("SELECT alien, level FROM user_aliens WHERE user_id = ?", (user_id,))
    rows = c.fetchall()
    if not rows:
        bot.reply_to(message, "No aliens unlocked.")
        return
    text = "**Your Aliens:**\n"
    for alien, lv in rows:
        text += f"**{alien}** Lv{lv}\n"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['lab'])
def lab(message):
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) > 1 and args[1] == 'build':
        if len(args) < 3:
            bot.reply_to(message, "Usage: /lab build <alien>")
            return
        alien = args[2].lower().replace(' ', '_')
        if alien not in all_aliens:
            bot.reply_to(message, "❌ Unknown alien.")
            return
        start_lab_build(user_id, alien, message.chat.id)
    else:
        status = check_lab(user_id, message.chat.id)
        text = f"**Lab:** {status}"
        bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['speedup'])
def speedup(message):
    user_id = message.from_user.id
    speedup_lab(user_id, message.chat.id)

@bot.message_handler(commands=['stats'])
def stats(message):
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, "Usage: /stats <alien>")
        return
    alien = args[1].lower().replace(' ', '_')
    if alien not in all_aliens:
        bot.reply_to(message, "❌ Unknown alien.")
        return
    lv = get_alien_level(user_id, alien)
    is_owned = lv > 0
    if is_owned:
        hp = get_stat(alien, lv, 'hp')
        atk = get_stat(alien, lv, 'atk')
        df = get_stat(alien, lv, 'def')
        spd = get_stat(alien, lv, 'spd')
        caption = f"**{alien.title()}** Lv{lv}\n\nHP: **{hp}**\nATK: **{atk}**\nDEF: **{df}**\nSPD: **{spd}**"
    else:
        base = alien_data[alien]
        caption = f"**{alien.title()}** (Base)\n\nHP: **{base['hp']}**\nATK: **{base['atk']}**\nDEF: **{base['def']}**\nSPD: **{base['spd']}**"
    file_id = get_alien_image(user_id, alien) if is_owned else None
    if file_id:
        bot.send_photo(message.chat.id, file_id, caption=caption, parse_mode='Markdown')
    else:
        bot.reply_to(message, caption, parse_mode='Markdown')

@bot.message_handler(commands=['add_image'])
def add_image(message):
    if not message.reply_to_message or not message.reply_to_message.photo:
        bot.reply_to(message, "❌ Reply to a photo!")
        return
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, "Usage: /add_image <alien>")
        return
    alien = args[1].lower().replace(' ', '_')
    if not has_alien(user_id, alien):
        bot.reply_to(message, "❌ You don't own this alien!")
        return
    file_id = message.reply_to_message.photo[-1].file_id
    set_alien_image(user_id, alien, file_id)
    bot.reply_to(message, f"✅ Image set for **{alien}**!")

@bot.message_handler(commands=['team'])
def team_cmd(message):
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) > 1:
        if args[1] == 'set':
            if len(args) < 4:
                bot.reply_to(message, "Usage: /team set <1-3> <alien>")
                return
            try:
                slot = int(args[2])
                if slot not in [1,2,3]:
                    raise ValueError
                alien = args[3].lower().replace(' ', '_')
                if alien not in all_aliens:
                    bot.reply_to(message, "❌ Unknown alien.")
                    return
                if not has_alien(user_id, alien):
                    bot.reply_to(message, "❌ You don't own this alien!")
                    return
                set_team_slot(user_id, slot, alien)
                bot.reply_to(message, f"✅ **{alien}** set to slot {slot}")
            except:
                bot.reply_to(message, "❌ Invalid slot 1-3")
        elif args[1] == 'clear':
            if len(args) < 3:
                bot.reply_to(message, "Usage: /team clear <1-3>")
                return
            try:
                slot = int(args[2])
                if slot in [1,2,3]:
                    clear_team_slot(user_id, slot)
                    bot.reply_to(message, f"✅ Slot {slot} cleared")
                else:
                    raise ValueError
            except:
                bot.reply_to(message, "❌ Invalid slot 1-3")
        return
    # Show team
    team = get_team(user_id)
    text = "**Your Team:**\n"
    for i, alien in enumerate(team, 1):
        if alien and has_alien(user_id, alien):
            lv = get_alien_level(user_id, alien)
            text += f"**Slot {i}:** {alien} **Lv{lv}**\n"
        else:
            text += f"**Slot {i}:** Empty\n"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['pve'])
def pve(message):
    user_id = message.from_user.id
    args = message.text.split()
    diff = args[1].lower() if len(args) > 1 else 'normal'
    valid_team, levels = get_valid_team(user_id)
    if len(valid_team) < 3:
        bot.reply_to(message, "❌ Need 3 aliens in team! Use /team")
        return
    e_team, e_levels = generate_pve_team(diff)
    win, r_coins, r_sm, log = simulate_battle(valid_team, levels, e_team, e_levels)
    user = get_user(user_id)
    if win:
        user['coins'] += r_coins
        user['smoothies'] += r_sm
        update_coins(user_id, user['coins'])
        update_smoothies(user_id, user['smoothies'])
        result = f"🏆 **VICTORY!** +{r_coins} 🪙 +{r_sm} 🥤"
    else:
        result = "💀 **DEFEAT!**"
    text = f"**PvE {diff.upper()}**\n\n{result}\n\n**Battle Log:**\n{log}"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['challenge'])
def challenge(message):
    if not message.reply_to_message:
        bot.reply_to(message, "❌ Reply to a player's message!")
        return
    user_id = message.from_user.id
    opp_id = message.reply_to_message.from_user.id
    if user_id == opp_id:
        bot.reply_to(message, "❌ Can't challenge yourself!")
        return
    p_valid, p_levels = get_valid_team(user_id)
    if len(p_valid) < 3:
        bot.reply_to(message, "❌ You need 3 aliens in team!")
        return
    c.execute("SELECT 1 FROM user_team WHERE user_id = ?", (opp_id,))
    if not c.fetchone():
        bot.reply_to(message, "❌ Opponent has no team!")
        return
    o_valid, o_levels = get_valid_team(opp_id)
    if len(o_valid) < 3:
        bot.reply_to(message, "❌ Opponent needs 3 aliens!")
        return
    win, r_coins, r_sm, log = simulate_battle(p_valid, p_levels, o_valid, list(o_levels.values()))
    opp_name = message.reply_to_message.from_user.first_name
    if win:
        user = get_user(user_id)
        user['coins'] += r_coins
        update_coins(user_id, user['coins'])
        result = f"🏆 **You win vs {opp_name}!** +{r_coins} 🪙"
    else:
        result = f"💀 **You lose to {opp_name}!**"
    text = f"**PvP Battle**\n\n{result}\n\n**Log:**\n{log}"
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['levelup'])
def levelup(message):
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, "Usage: /levelup <alien>")
        return
    alien = args[1].lower().replace(' ', '_')
    if not has_alien(user_id, alien):
        bot.reply_to(message, "❌ You don't own this alien!")
        return
    lv = get_alien_level(user_id, alien)
    cost = lv * 100
    user = get_user(user_id)
    if user['coins'] < cost:
        bot.reply_to(message, f"❌ Need {cost} 🪙 (have {user['coins']})")
        return
    update_coins(user_id, user['coins'] - cost)
    new_lv = lv + 1
    c.execute("UPDATE user_aliens SET level = ? WHERE user_id = ? AND alien = ?", (new_lv, user_id, alien))
    conn.commit()
    bot.reply_to(message, f"✅ **{alien}** leveled up to Lv{new_lv}! Cost: {cost} 🪙")

@bot.message_handler(func=lambda m: m.text.startswith('.') and m.from_user.id == OWNER_ID)
def owner_add_command(message):
    user_id = message.from_user.id
    if user_id != OWNER_ID:
        return  # Safety double-check

    # Must be a reply to someone's message
    if not message.reply_to_message:
        bot.reply_to(message, "❌ Reply to the target player's message!")
        return

    target_id = message.reply_to_message.from_user.id
    target_username = message.reply_to_message.from_user.username or message.reply_to_message.from_user.first_name

    # Parse command
    parts = message.text.split()
    if len(parts) < 3:
        bot.reply_to(message, "Usage: `.add <resource> <amount>`\n\nResources: smoothies, coins, alien")
        return

    resource = parts[1].lower()
    try:
        amount = int(parts[2])
        if amount <= 0:
            raise ValueError
    except:
        bot.reply_to(message, "❌ Amount must be a positive number!")
        return

    target_user = get_user(target_id)  # creates user if not exists

    reply_text = f"✅ Added to **{target_username}** (ID: {target_id}): "

    if resource == "smoothies":
        new_sm = target_user['smoothies'] + amount
        update_smoothies(target_id, new_sm)
        reply_text += f"**+{amount} 🥤 Smoothies** (now {new_sm})"

    elif resource == "coins":
        new_coins = target_user['coins'] + amount
        update_coins(target_id, new_coins)
        reply_text += f"**+{amount} 🪙 Coins** (now {new_coins})"

    elif resource == "alien":
        # Treat amount as alien index (1-based)
        if 1 <= amount <= len(all_aliens):
            alien = all_aliens[amount - 1]
        else:
            bot.reply_to(message, f"❌ Invalid alien index (1-{len(all_aliens)})")
            return

        if has_alien(target_id, alien):
            current_lv = get_alien_level(target_id, alien)
            new_lv = current_lv + 1
            c.execute("UPDATE user_aliens SET level = ? WHERE user_id = ? AND alien = ?",
                      (new_lv, target_id, alien))
            conn.commit()
            reply_text += f"**+1 level** for **{alien}** (now Lv{new_lv})"
        else:
            c.execute("INSERT INTO user_aliens (user_id, alien, level) VALUES (?, ?, 1)",
                      (target_id, alien))
            conn.commit()
            reply_text += f"**Unlocked {alien}** at Lv1! 🎉"

    else:
        bot.reply_to(message, "❌ Unknown resource! Use: smoothies / coins / alien")
        return

    bot.reply_to(message, reply_text, parse_mode='Markdown')

    # Optional: notify the target player
    try:
        bot.send_message(target_id,
                         f"🎁 Admin gift received!\n\n{reply_text}",
                         parse_mode='Markdown')
    except:
        pass  # user might have blocked the bot

# Run the bot
if __name__ == '__main__':
    print("Ben 10 Bot starting...")
    bot.infinity_polling()
