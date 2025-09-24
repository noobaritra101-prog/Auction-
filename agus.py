import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, Message
import json
import os
import random
import time
from datetime import datetime, timedelta
import telebot.apihelper
import logging
import re
import schedule
from threading import Thread

# Bot configuration
BOT_TOKEN = "7537914919:AAElZFH2YRPLq5PIEFxj3Zk2jXJ3HSV5N08"  # Replace with your bot token
OWNER_ID = 5716292610  # Replace with owner-sama's Telegram user ID
APPROVAL_GROUP_ID = -1002052969603  # Replace with approval group ID
AUCTION_CHANNEL_ID = -1002682488634  # Replace with auction channel ID
AUCTION_GROUP_ID = -1002527168387 # Replace with auction group ID (for notifications)

bot = telebot.TeleBot(BOT_TOKEN)

# Logging setup
logging.basicConfig(filename='bot.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Data storage
DATA_DIR = "data"
SUBMISSIONS_FILE = os.path.join(DATA_DIR, "submissions.json")
USERS_FILE = os.path.join(DATA_DIR, "users.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
BIDS_FILE = os.path.join(DATA_DIR, "bids.json")

def to_bold(text):
    return f"<b>{escape_text(str(text))}</b>"

# Helper functions
def save_json(file, data):
    try:
        with open(file, 'w') as f:
            json.dump(data, f, indent=2)
        logging.info(f"Saved data to {file}: {data}")
    except Exception as e:
        logging.error(f"Failed to save JSON to {file}: {str(e)}")
        raise

def load_json(file):
    try:
        with open(file, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        logging.warning(f"File {file} not found, creating empty file")
        with open(file, 'w') as f:
            json.dump({}, f)
        return {}
    except json.JSONDecodeError:
        logging.error(f"Invalid JSON in {file}")
        return {}

def is_owner(user_id):
    return user_id == OWNER_ID

def is_admin_or_owner(user_id):
    config = load_json(CONFIG_FILE)
    return str(user_id) in config.get("admins", []) or user_id == OWNER_ID

def is_banned(user_id):
    config = load_json(CONFIG_FILE)
    return str(user_id) in config.get("banned_users", [])

def is_verified(user_id):
    config = load_json(CONFIG_FILE)
    return str(user_id) in config.get("verified_users", [])

def save_config(key, value):
    config = load_json(CONFIG_FILE)
    config[key] = value
    save_json(CONFIG_FILE, config)

def get_config(key):
    config = load_json(CONFIG_FILE)
    return config.get(key)

def generate_item_id():
    return ''.join(random.choices('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789', k=5))

def escape_text(text):
    """Escape basic Telegram special characters for plain text or HTML."""
    return re.sub(r'([<>&])', r'\\\g<1>', str(text))

def pokemon_loading_effect(chat_id):
    msg = bot.send_message(chat_id, f"Loading {to_bold('Pokémon Auction')} ⚡", parse_mode="HTML")
    time.sleep(0.5)
    return msg

def greninja_loading_effect(chat_id, context="Auction"):
    msg = bot.send_message(chat_id, f"Greninja is preparing {to_bold(context)}! 🌀", parse_mode="HTML")
    time.sleep(0.5)
    return msg

def ban_animation_effect(chat_id, user_id):
    """Send a lengthy ban animation in the specified chat."""
    try:
        msg = bot.send_message(chat_id, f"{to_bold('Attention')}! A {to_bold('judgment')} is being cast on user {user_id}... ⚡", parse_mode="HTML")
        time.sleep(0.5)
        bot.edit_message_text(f"{to_bold('Gathering evidence')} in the Pokémon realm... 🕵️", chat_id, msg.message_id, parse_mode="HTML")
        time.sleep(0.5)
        bot.edit_message_text(f"{to_bold('Arceus has spoken')}! User {user_id}'s actions are under scrutiny... 🌌", chat_id, msg.message_id, parse_mode="HTML")
        time.sleep(0.5)
        bot.edit_message_text(f"{to_bold('Verdict delivered')}! User {user_id} has been {to_bold('banned')} from the Pokémon Auction. 🚫", chat_id, msg.message_id, parse_mode="HTML")
        time.sleep(0.5)
        bot.edit_message_text(f"User {user_id} has been {to_bold('banned')}. Contact an {to_bold('administrator')} or the {to_bold('owner-sama')} to appeal. 🙏", chat_id, msg.message_id, parse_mode="HTML")
        logging.info(f"Sent ban animation for user {user_id} in chat {chat_id}")
    except Exception as e:
        logging.error(f"Failed to send ban animation in chat {chat_id}: {str(e)}")

def retry_on_429(func):
    def wrapper(*args, **kwargs):
        max_retries = 3
        for attempt in range(max_retries):
            try:
                return func(*args, **kwargs)
            except telebot.apihelper.ApiTelegramException as e:
                if e.error_code == 429:
                    retry_after = int(e.result_json.get('parameters', {}).get('retry_after', 1))
                    logging.warning(f"429 Too Many Requests: Retrying after {retry_after} seconds")
                    time.sleep(retry_after)
                    if attempt == max_retries - 1:
                        logging.error(f"Max retries reached for {func.__name__}")
                        raise
                elif e.error_code == 400 and "message is not modified" in str(e):
                    logging.info(f"Message not modified in {func.__name__}, skipping edit")
                    return None
                else:
                    logging.error(f"API error in {func.__name__}: {str(e)}")
                    raise
    return wrapper

def is_message_changed(chat_id, message_id, new_text, new_reply_markup=None):
    key = f"{chat_id}_{message_id}"
    last_content = last_message_content.get(key, {"text": "", "markup": None})
    new_markup_json = json.dumps(new_reply_markup.to_dict() if new_reply_markup else None)
    last_markup_json = json.dumps(last_content["markup"])
    return new_text != last_content["text"] or new_markup_json != last_markup_json

def update_message_content(chat_id, message_id, text, reply_markup=None):
    key = f"{chat_id}_{message_id}"
    last_message_content[key] = {
        "text": text,
        "markup": reply_markup.to_dict() if reply_markup else None
    }

# Ensure data directory exists
if not os.path.exists(DATA_DIR):
    os.makedirs(DATA_DIR)

# Initialize JSON files if they don't exist
for file in [SUBMISSIONS_FILE, USERS_FILE, CONFIG_FILE, BIDS_FILE]:
    if not os.path.exists(file):
        with open(file, 'w') as f:
            json.dump({}, f)

# Initialize admin list, banned users, verified users, and welcome photo in config if not present
logging.info(f"Loading config from {CONFIG_FILE}")
config = load_json(CONFIG_FILE)
if "admins" not in config:
    config["admins"] = [str(OWNER_ID)]
if "banned_users" not in config:
    config["banned_users"] = []
if "verified_users" not in config:
    config["verified_users"] = []
if "welcome_photo_id" not in config:
    config["welcome_photo_id"] = None
save_json(CONFIG_FILE, config)
logging.info(f"Config loaded: {config}")

# Auction state
auction_status = {"submission": "off", "auction": "off"}
submission_data = {}
items_message_id = None
clear_confirmations = {}
last_message_content = {}

@bot.message_handler(commands=['start'])
def start(message: Message):
    user_id = str(message.from_user.id)
    username = message.from_user.username or "User"
    users = load_json(USERS_FILE)
    if user_id not in users:
        users[user_id] = {
            "submissions": {
                "total": 0,
                "approved": 0,
                "rejected": 0,
                "pending": 0,
                "revoked": 0
            }
        }
        save_json(USERS_FILE, users)
        logging.info(f"User {user_id} registered via /start")
    
    welcome_text = f"(っ◔◡◔)っ \n𝐃𝐞𝐚𝐫 @{escape_text(username)},\n𝐖𝐞𝐥𝐜𝐨𝐦𝐞 𝐭𝐨 𝐢𝐨𝐭𝐚 𝐀𝐮𝐜𝐭𝐢𝐨𝐧 𝐁𝐨𝐭.\n𝐔𝐬𝐞 /𝐚𝐝𝐝 𝐭𝐨 𝐚𝐝𝐝 𝐲𝐨𝐮𝐫 𝐢𝐭𝐞𝐦𝐬.\n \n<blockquote>𝐌𝐮𝐬𝐭 𝐉𝐨𝐢𝐧 👉</blockquote>"
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("𝐀𝐮𝐜𝐭𝐢𝐨𝐧 𝐠𝐫𝐨𝐮𝐩", url="https://t.me/iotatown"),
        InlineKeyboardButton("𝐀𝐮𝐜𝐭𝐢𝐨𝐧 𝐜𝐡𝐚𝐧𝐧𝐞𝐥", url="https://t.me/monarchxt")
    )
    config = load_json(CONFIG_FILE)
    welcome_photo_id = config.get("welcome_photo_id")
    if welcome_photo_id:
        bot.send_photo(message.chat.id, welcome_photo_id, caption=welcome_text, reply_markup=markup, parse_mode="HTML")
    else:
        bot.send_message(message.chat.id, welcome_text, reply_markup=markup, parse_mode="HTML")
    logging.info(f"User {message.from_user.id} used /start")

@bot.message_handler(commands=['auction'])
@retry_on_429
def auction(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    users = load_json(USERS_FILE)
    users_count = len(users)
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton(f"Submission: {auction_status['submission']} 📥", callback_data="toggle_submission"),
        InlineKeyboardButton(f"Auction: {auction_status['auction']} 📢", callback_data="toggle_auction")
    )
    text = f"{to_bold('Auction Status')} 🏆\nRegistered Users: {users_count} 👥\nSubmission Status: {auction_status['submission']} 📥\nAuction Status: {auction_status['auction']} 📢"
    msg = pokemon_loading_effect(message.chat.id)
    if is_message_changed(message.chat.id, msg.message_id, text, markup):
        bot.edit_message_text(text, message.chat.id, msg.message_id, reply_markup=markup, parse_mode="HTML")
        update_message_content(message.chat.id, msg.message_id, text, markup)
    logging.info(f"User {message.from_user.id} used /auction")

@bot.message_handler(commands=['add'])
@retry_on_429
def add(message: Message):
    user_id = str(message.from_user.id)
    if not is_verified(user_id) and not is_admin_or_owner(user_id):
        bot.reply_to(message, f"You must be {to_bold('verified')} ✅ to use this command. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if is_banned(user_id):
        bot.reply_to(message, f"You are {to_bold('banned')} 🚫 from submitting items. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if message.chat.type != "private":
        bot.reply_to(message, f"The {to_bold('/add')} command is restricted to {to_bold('private messages')} 💬. Kindly use it in the bot’s DMs.", parse_mode="HTML")
        return
    if auction_status["submission"] == "off":
        bot.reply_to(message, f"We regret to inform you that {to_bold('submissions')} 📥 are currently closed.", parse_mode="HTML")
        return
    if user_id in submission_data:
        bot.reply_to(message, f"You have an ongoing {to_bold('submission')} 📝. Kindly complete it or use {to_bold('/cancel')} to begin anew.", parse_mode="HTML")
        return
    submission_data[user_id] = {"step": "category", "timestamp": datetime.now(), "chat_id": message.chat.id}
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("0Ls", callback_data="category_0ls"),
        InlineKeyboardButton("6Ls", callback_data="category_6ls"),
        InlineKeyboardButton("Shiny", callback_data="category_shiny"),
        InlineKeyboardButton("TMs", callback_data="category_tms")
    )
    msg = greninja_loading_effect(message.chat.id, "Submission")
    bot.edit_message_text(f"Kindly select the {to_bold('category')} 📚:", message.chat.id, msg.message_id, reply_markup=markup, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, f"Kindly select the {to_bold('category')} 📚:", markup)
    logging.info(f"User {user_id} started /add")

@bot.message_handler(commands=['cancel'])
def cancel(message: Message):
    user_id = str(message.from_user.id)
    if user_id in submission_data:
        del submission_data[user_id]
        bot.reply_to(message, f"Your ongoing {to_bold('submission')} 📝 has been successfully {to_bold('canceled')} ❌.", parse_mode="HTML")
        logging.info(f"User {user_id} canceled submission")
    else:
        bot.reply_to(message, f"No ongoing {to_bold('submission')} 📝 exists to {to_bold('cancel')} ❌.", parse_mode="HTML")

@bot.message_handler(commands=['bid'])
@retry_on_429
def bid(message: Message):
    user_id = str(message.from_user.id)
    if not is_verified(user_id) and not is_admin_or_owner(user_id):
        bot.reply_to(message, f"You must be {to_bold('verified')} ✅ to use this command. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if is_banned(user_id):
        bot.reply_to(message, f"You are {to_bold('banned')} 🚫 from {to_bold('bidding')}. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if auction_status["auction"] == "off":
        bot.reply_to(message, f"We regret to inform you that the {to_bold('auction')} 📢 is currently closed.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, f"Kindly use the format: {to_bold('/bid')} <amount>", parse_mode="HTML")
        return
    # Parse bid amount (supporting 'k' format)
    amount_str = args[1].lower().replace(',', '')  # Remove commas and convert to lowercase
    try:
        if amount_str.endswith('k'):
            amount = int(float(amount_str[:-1]) * 1000)  # Convert 'k' to thousands
        else:
            amount = int(amount_str)  # Direct integer
    except ValueError:
        bot.reply_to(message, f"Kindly use a valid number for the {to_bold('bid')} 💸 (e.g., 100000 or 100k).", parse_mode="HTML")
        return
    if not message.reply_to_message:
        bot.reply_to(message, f"Kindly reply to a valid {to_bold('auction item')} 🛒 to place your {to_bold('bid')} 💸.", parse_mode="HTML")
        return

    # Get the replied-to message's ID and content
    replied_message_id = message.reply_to_message.message_id
    message_content = message.reply_to_message.caption or message.reply_to_message.text
    logging.info(f"Replied message content: {message_content}")

    # Try to find item_id by matching message_id in SUBMISSIONS_FILE
    submissions = load_json(SUBMISSIONS_FILE)
    item_id = None
    for sid, item in submissions.items():
        if item.get("auction_message_id") == replied_message_id and item.get("status") == "approved":
            item_id = sid
            break

    # Fallback to parsing Item ID from content
    if not item_id and message_content and "Item ID" in message_content:
        try:
            item_id = message_content.split("Item ID: ")[-1].strip()
        except Exception as e:
            logging.error(f"Failed to parse Item ID from content: {str(e)}")

    if not item_id or item_id not in submissions or submissions[item_id]["status"] != "approved":
        bot.reply_to(message, f"The specified {to_bold('item')} 🛒 is invalid or not {to_bold('approved')} ✅.", parse_mode="HTML")
        return

    # Check if user is the item owner
    if str(submissions[item_id]["user_id"]) == user_id:
        bot.reply_to(message, f"You cannot bid on your own {to_bold('Pokémon')} 🛒!", parse_mode="HTML")
        return

    # Validate bid amount
    bids = load_json(BIDS_FILE)
    current_bid = bids.get(item_id, {"current": {"amount": submissions[item_id]["base_price"], "bidder_id": None, "bidder_name": None}, "history": []})
    if amount <= current_bid["current"]["amount"]:
        bot.reply_to(message, f"<blockquote>⛔ Invalid Bid!</blockquote>\nThe current highest bid is 💸 {current_bid['current']['amount']:,}. \n<blockquote>Place a bigger one to stay in the race 🚀.</blockquote>", parse_mode="HTML")
        return

    # Notify previous bidder
    if current_bid["current"]["bidder_id"]:
        prev_bidder_id = current_bid["current"]["bidder_id"]
        prev_bidder_name = current_bid["current"]["bidder_name"] or "Unknown"
        try:
            bot.send_message(
                AUCTION_GROUP_ID,
                f"Hey @{escape_text(prev_bidder_name)} 👋 … @{escape_text(message.from_user.username or 'Unknown')} just turned your bid into history 📜. Wanna try again, or just watch?",
                parse_mode="HTML")
            logging.info(f"Sent outbid notification to {prev_bidder_id} for item {item_id}")
        except Exception as e:
            logging.error(f"Failed to send outbid notification to {prev_bidder_id} for item {item_id}: {str(e)}")

    # Update bid data
    bids[item_id] = bids.get(item_id, {"current": {}, "history": []})
    bids[item_id]["history"].append({
        "amount": amount,
        "username": message.from_user.username or "Unknown",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    bids[item_id]["current"] = {
        "amount": amount,
        "bidder_id": str(user_id),
        "bidder_name": message.from_user.username or "Unknown"
    }
    save_json(BIDS_FILE, bids)

    # Update auction message
    item = submissions[item_id]
    caption = item["caption"] + f"\n\nHighest Bid: {amount} 💸\nBidder: @{escape_text(message.from_user.username or 'Unknown')} \nItem ID: {item_id}"
    if len(caption) > 1024:
        caption = caption[:1020] + "..."

    try:
        if item["category"] == "tms":
            bot.edit_message_text(
                text=caption,
                chat_id=AUCTION_CHANNEL_ID,
                message_id=item["auction_message_id"],
                reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                parse_mode="HTML")
        else:
            bot.edit_message_caption(
                caption=caption,
                chat_id=AUCTION_CHANNEL_ID,
                message_id=item["auction_message_id"],
                reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                parse_mode="HTML")
        bot.reply_to(message, f"<blockquote>🌀 Success !</blockquote>\nYour bid 💸 of {amount:,} has entered the battlefield.\n \n<blockquote>May victory be yours 🏆</blockquote>", parse_mode="HTML")
        logging.info(f"User {user_id} placed bid of {amount} on item {item_id}")
    except Exception as e:
        bot.reply_to(message, f"Failed to update bid: {str(e)}. Please try again.", parse_mode="HTML")
        logging.error(f"Failed to update bid for item {item_id}: {str(e)}")

@bot.message_handler(commands=['mybids'])
@retry_on_429
def mybids(message: Message):
    user_id = str(message.from_user.id)
    if not is_verified(user_id) and not is_admin_or_owner(user_id):
        bot.reply_to(message, f"You must be {to_bold('verified')} ✅ to use this command. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if is_banned(user_id):
        bot.reply_to(message, f"You are {to_bold('banned')} 🚫 from viewing {to_bold('bids')} 💸. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    bids = load_json(BIDS_FILE)
    submissions = load_json(SUBMISSIONS_FILE)
    user_bids = []
    for item_id, bid in bids.items():
        if (
            str(bid["current"].get("bidder_id")) == user_id
            and item_id in submissions
            and submissions[item_id].get("status") == "approved"
            and submissions[item_id].get("auction_message_id")
        ):
            channel_id_str = str(AUCTION_CHANNEL_ID)[4:] if str(AUCTION_CHANNEL_ID).startswith("-100") else str(AUCTION_CHANNEL_ID)
            safe_name = escape_text(submissions[item_id]['name'])
            user_bids.append(
                f"🔸 <a href='https://t.me/c/{channel_id_str}/{submissions[item_id]['auction_message_id']}'>{safe_name}</a> - Bid: {bid['current']['amount']} 💸"
            )
    if user_bids:
        text = f"{to_bold('Your Bids')} 💸:\n" + "\n".join(user_bids)
    else:
        text = f"No {to_bold('bids')} 💸 found."
    msg = greninja_loading_effect(message.chat.id, "My Bids")
    bot.edit_message_text(text, message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text)
    logging.info(f"User {user_id} used /mybids")

@bot.message_handler(commands=['items'])
@retry_on_429
def items(message: Message):
    global items_message_id
    user_id = str(message.from_user.id)
    if not is_verified(user_id) and not is_admin_or_owner(user_id):
        bot.reply_to(message, f"You must be {to_bold('verified')} ✅ to use this command. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    if is_banned(user_id):
        bot.reply_to(message, f"You are {to_bold('banned')} 🚫 from viewing {to_bold('items')} 🛒. Contact an {to_bold('administrator')} for assistance.", parse_mode="HTML")
        return
    submissions = load_json(SUBMISSIONS_FILE)
    markup = InlineKeyboardMarkup()
    markup.row(
        InlineKeyboardButton("0Ls", callback_data="items_0ls"),
        InlineKeyboardButton("6Ls", callback_data="items_6ls")
    )
    markup.row(
        InlineKeyboardButton("Shiny", callback_data="items_shiny"),
        InlineKeyboardButton("TMs", callback_data="items_tms")
    )
    items_links = []
    for sid, item in submissions.items():
        if item.get("status") == "approved" and item.get("auction_message_id"):
            channel_id_str = str(AUCTION_CHANNEL_ID)[4:] if str(AUCTION_CHANNEL_ID).startswith("-100") else str(AUCTION_CHANNEL_ID)
            safe_name = escape_text(item['name'])
            items_links.append(
                f"🔸 <a href='https://t.me/c/{channel_id_str}/{item['auction_message_id']}'>{safe_name}</a>"
            )
    if items_links:
        text = f"{to_bold('All Items')} 🛒:\n" + "\n".join(items_links)
    else:
        text = "No items available."
    msg = greninja_loading_effect(message.chat.id, "Items")
    items_message_id = msg.message_id
    bot.edit_message_text(text, message.chat.id, msg.message_id, reply_markup=markup, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text, markup)
    logging.info(f"User {user_id} used /items")
    
@bot.message_handler(commands=['alist'])
@retry_on_429
def alist(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    banned_users = config.get("banned_users", [])
    text = f"{to_bold('Banned Users')} 🚫:\n" + "\n".join(str(uid) for uid in banned_users) if banned_users else f"No {to_bold('banned users')} 🚫 found."
    msg = greninja_loading_effect(message.chat.id, "Banned Users List")
    bot.edit_message_text(text, message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text)
    logging.info(f"User {message.from_user.id} used /alist")

@bot.message_handler(commands=['vlist'])
@retry_on_429
def vlist(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    verified_users = config.get("verified_users", [])
    text = f"{to_bold('Verified Users')} ✅:\n" + "\n".join(str(uid) for uid in verified_users) if verified_users else f"No {to_bold('verified users')} ✅ found."
    msg = greninja_loading_effect(message.chat.id, "Verified Users List")
    bot.edit_message_text(text, message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text)
    logging.info(f"User {message.from_user.id} used /vlist")

@bot.message_handler(commands=['users'])
@retry_on_429
def users(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    users = load_json(USERS_FILE)
    user_ids = list(users.keys())
    text = f"{to_bold('Registered Users')} 👥:\n" + "\n".join(user_ids) if user_ids else "No registered users found."
    msg = greninja_loading_effect(message.chat.id, "Users List")
    bot.edit_message_text(text, message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text)
    logging.info(f"User {message.from_user.id} used /users")

@bot.message_handler(commands=['adduser'])
@retry_on_429
def adduser(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        bot.reply_to(message, f"Kindly use the format: {to_bold('/adduser')} <user_id>", parse_mode="HTML")
        return
    user_id = str(args[1])
    users = load_json(USERS_FILE)
    if user_id in users:
        bot.reply_to(message, f"User {user_id} is already {to_bold('registered')} 👥.", parse_mode="HTML")
        return
    users[user_id] = {
        "submissions": {
            "total": 0,
            "approved": 0,
            "rejected": 0,
            "pending": 0,
            "revoked": 0
        }
    }
    save_json(USERS_FILE, users)
    msg = greninja_loading_effect(message.chat.id, "Add User")
    bot.edit_message_text(f"User {user_id} has been successfully added to the {to_bold('user list')} 👥.", message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, f"User {user_id} has been successfully added to the {to_bold('user list')} 👥.")
    logging.info(f"User {message.from_user.id} added user {user_id} via /adduser")

@bot.message_handler(commands=['aucban'])
@retry_on_429
def aucban(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        bot.reply_to(message, f"Kindly use the format: {to_bold('/aucban')} <user_id>", parse_mode="HTML")
        return
    user_id = str(args[1])
    if user_id == str(OWNER_ID):
        bot.reply_to(message, f"The {to_bold('owner-sama')} cannot be {to_bold('banned')} 🚫.", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    banned_users = config.get("banned_users", [])
    if user_id not in banned_users:
        banned_users.append(user_id)
        save_config("banned_users", banned_users)
        ban_animation_effect(message.chat.id, user_id)
        try:
            bot.send_message(user_id, f"You have been {to_bold('banned')} 🚫 from the {to_bold('Pokémon Auction')}. Contact an {to_bold('administrator')} or the {to_bold('owner-sama')} to appeal.", parse_mode="HTML")
        except Exception as e:
            logging.error(f"Failed to send ban notification to {user_id}: {str(e)}")
        logging.info(f"User {message.from_user.id} banned user {user_id} via /aucban")
    else:
        bot.reply_to(message, f"User {user_id} is already {to_bold('banned')} 🚫.", parse_mode="HTML")

@bot.message_handler(commands=['aucunban'])
@retry_on_429
def aucunban(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        bot.reply_to(message, f"Kindly use the format: {to_bold('/aucunban')} <user_id>", parse_mode="HTML")
        return
    user_id = str(args[1])
    config = load_json(CONFIG_FILE)
    banned_users = config.get("banned_users", [])
    if user_id in banned_users:
        banned_users.remove(user_id)
        save_config("banned_users", banned_users)
        msg = greninja_loading_effect(message.chat.id, "Unban")
        bot.edit_message_text(f"User {user_id} has been successfully {to_bold('unbanned')} ✅.", message.chat.id, msg.message_id, parse_mode="HTML")
        update_message_content(message.chat.id, msg.message_id, f"User {user_id} has been successfully {to_bold('unbanned')} ✅.")
        try:
            bot.send_message(user_id, f"Esteemed User, you have been {to_bold('unbanned')} ✅ from the {to_bold('Pokémon Auction')}. You may now participate in {to_bold('submissions')} 📝 and {to_bold('bidding')} 💸.", parse_mode="HTML")
        except Exception as e:
            logging.error(f"Failed to notify user {user_id} of unban: {str(e)}")
        logging.info(f"User {message.from_user.id} unbanned user {user_id} via /aucunban")
    else:
        bot.reply_to(message, f"User {user_id} is not {to_bold('banned')} 🚫.", parse_mode="HTML")

@bot.message_handler(commands=['revoke'])
@retry_on_429
def revoke(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, f"Kindly use the format: {to_bold('/revoke')} <item_id>", parse_mode="HTML")
        return
    item_id = args[1]
    submissions = load_json(SUBMISSIONS_FILE)
    if item_id not in submissions or submissions[item_id]["status"] != "approved":
        bot.reply_to(message, f"The specified {to_bold('item')} 🛒 is invalid or not {to_bold('approved')} ✅.", parse_mode="HTML")
        return
    user_id = submissions[item_id]["user_id"]
    users = load_json(USERS_FILE)
    users[user_id] = users.get(user_id, {"submissions": {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}})
    users[user_id]["submissions"]["approved"] = max(0, users[user_id]["submissions"].get("approved", 0) - 1)
    users[user_id]["submissions"]["revoked"] = users[user_id]["submissions"].get("revoked", 0) + 1
    submissions[item_id]["status"] = "revoked"
    save_json(SUBMISSIONS_FILE, submissions)
    save_json(USERS_FILE, users)
    try:
        bot.delete_message(AUCTION_CHANNEL_ID, submissions[item_id]["auction_message_id"])
        bot.send_message(submissions[item_id]["user_id"], f"Your {submissions[item_id]['name']} {to_bold('submission')} 📝 (Item ID: {item_id}) has been {to_bold('revoked')} ❌ by an {to_bold('administrator')}.", parse_mode="HTML")
    except Exception as e:
        logging.error(f"Failed to revoke item {item_id}: {str(e)}")
    msg = greninja_loading_effect(message.chat.id, "Revoke")
    bot.edit_message_text(f"Item {item_id} has been successfully {to_bold('revoked')} ❌.", message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, f"Item {item_id} has been successfully {to_bold('revoked')} ❌.")
    logging.info(f"User {message.from_user.id} revoked item {item_id} via /revoke")

@bot.message_handler(commands=['forcebid'])
@retry_on_429
def forcebid(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 4 or not args[2].isdigit() or not args[3].isdigit():
        bot.reply_to(message, f"Kindly use the format: {to_bold('/forcebid')} <item_id> <amount> <user_id>", parse_mode="HTML")
        return
    item_id, amount, target_user_id = args[1], int(args[2]), str(args[3])
    if is_banned(target_user_id):
        bot.reply_to(message, f"User {target_user_id} is {to_bold('banned')} 🚫 and cannot have {to_bold('bids')} 💸 placed on their behalf.", parse_mode="HTML")
        return
    submissions = load_json(SUBMISSIONS_FILE)
    if item_id not in submissions or submissions[item_id]["status"] != "approved":
        bot.reply_to(message, f"The specified {to_bold('item')} 🛒 is invalid or not {to_bold('approved')} ✅.", parse_mode="HTML")
        return
    try:
        user = bot.get_chat_member(message.chat.id, int(target_user_id)).user
        username = user.username or "Unknown"
    except Exception:
        bot.reply_to(message, f"The specified {to_bold('user ID')} 👤 is invalid.", parse_mode="HTML")
        return
    bids = load_json(BIDS_FILE)
    current_bid = bids.get(item_id, {"current": {"amount": submissions[item_id]["base_price"], "bidder_id": None, "bidder_name": None}, "history": []})
    if current_bid["current"]["bidder_id"]:
        try:
            bot.send_message(
                AUCTION_GROUP_ID,
                f"Esteemed @{current_bid['current']['bidder_name']}, your {to_bold('bid')} 💸 on {submissions[item_id]['name']} has been overridden by an {to_bold('administrative bid')} for @{username}.", parse_mode="HTML")
        except Exception as e:
            logging.error(f"Failed to send outbid notification to {current_bid['current']['bidder_id']}: {str(e)}")
    bids[item_id] = bids.get(item_id, {"current": {}, "history": []})
    bids[item_id]["history"].append({
        "amount": amount,
        "username": username,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    bids[item_id]["current"] = {
        "amount": amount,
        "bidder_id": str(target_user_id),
        "bidder_name": username
    }
    save_json(BIDS_FILE, bids)
    item = submissions[item_id]
    caption = item["caption"] + f"\n\nHighest Bid: {amount} 💸\n👤Bidder: @{escape_text(username)} \nItem ID: {item_id} "
    caption = caption[:1000] + "..." if len(caption) > 1000 else caption
    try:
        if item["category"] == "tms":
            bot.edit_message_text(
                text=caption,
                chat_id=AUCTION_CHANNEL_ID,
                message_id=item["auction_message_id"],
                reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                parse_mode="HTML")
        else:
            bot.edit_message_caption(
                caption=caption,
                chat_id=AUCTION_CHANNEL_ID,
                message_id=item["auction_message_id"],
                reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                parse_mode="HTML")
        msg = greninja_loading_effect(message.chat.id, "Force Bid")
        bot.edit_message_text(f"The {to_bold('bid')} 💸 of {amount} for user {target_user_id} on item {item_id} has been successfully placed.", message.chat.id, msg.message_id, parse_mode="HTML")
        update_message_content(message.chat.id, msg.message_id, f"The {to_bold('bid')} 💸 of {amount} for user {target_user_id} on item {item_id} has been successfully placed.")
        logging.info(f"User {message.from_user.id} forced bid of {amount} for user {target_user_id} on item {item_id} via /forcebid")
    except Exception as e:
        bot.reply_to(message, f"Failed to update bid: {str(e)}. Please try again.", parse_mode="HTML")
        logging.error(f"Failed to update bid for item {item_id}: {str(e)}")

@bot.message_handler(commands=['profile'])
@retry_on_429
def profile(message: Message):
    user_id = str(message.from_user.id)
    config = load_json(CONFIG_FILE)
    users = load_json(USERS_FILE)
    username = message.from_user.username or "Unknown"
    name = message.from_user.first_name + (f" {message.from_user.last_name}" if message.from_user.last_name else "")
    status = "Owner" if str(user_id) == str(OWNER_ID) else "Admin" if str(user_id) in config.get("admins", []) else "Member"
    verified = "👍" if is_verified(user_id) else "👎"
    banned = "Yes" if is_banned(user_id) else "No"
    
    # Get submission statistics
    user_data = users.get(user_id, {"submissions": {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}})
    submissions_stats = user_data.get("submissions", {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0})
    
    profile_text = (
        f"═══════ User Profile ═══════\n"
        f"➤ 👤Name: {escape_text(name)} \n"
        f"➤ User: @{escape_text(username)} ️\n"
        f"➤ User ID: {user_id} \n"
        f"➤ Status: {status} 🌟\n"
        f"➤ Verified?: {verified} \n"
        f"➤ Ban: {banned} \n"
        f"➤ Total 𝐒𝐮𝐛𝐦𝐢𝐬𝐬𝐢𝐨𝐧𝐬: {submissions_stats['total']} \n"
        f"➤ 𝐀𝐩𝐩𝐫𝐨𝐯𝐞𝐝: {submissions_stats['approved']} \n"
        f"➤ 𝐑𝐞𝐣𝐞𝐜𝐭𝐞𝐝: {submissions_stats['rejected']} \n"
        f"➤ 𝐏𝐞𝐧𝐝𝐢𝐧𝐠: {submissions_stats['pending']} \n"
        f"➤ 𝐑𝐞𝐯𝐨𝐤𝐞𝐝: {submissions_stats['revoked']} "
    )
    try:
        profile_photos = bot.get_user_profile_photos(user_id, limit=1)
        if profile_photos.photos:
            photo_id = profile_photos.photos[0][-1].file_id
            bot.send_photo(message.chat.id, photo_id, caption=profile_text, parse_mode="HTML")
        else:
            bot.send_message(message.chat.id, profile_text, parse_mode="HTML")
        logging.info(f"User {user_id} viewedtheir profile")
    except Exception as e:
        bot.send_message(message.chat.id, profile_text, parse_mode="HTML")
        logging.error(f"Error fetching profile photo for user {user_id}: {str(e)}")

@bot.message_handler(commands=['bidhistory'])
@retry_on_429
def bidhistory(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split()
    if len(args) < 2:
        bot.reply_to(message, f"Kindly use the format: {to_bold('/bidhistory')} <item_id>", parse_mode="HTML")
        return
    item_id = args[1]
    submissions = load_json(SUBMISSIONS_FILE)
    if item_id not in submissions:
        bot.reply_to(message, f"The specified {to_bold('item')} 🛒 is invalid.", parse_mode="HTML")
        return
    bids = load_json(BIDS_FILE)
    bid_history = bids.get(item_id, {"history": []})["history"]
    if not bid_history:
        text = f"No {to_bold('bid history')} 💸 found for item {item_id}."
    else:
        history_lines = [f"@{escape_text(bid['username'])} bid {bid['amount']} 💸 at {bid['timestamp']}" for bid in bid_history]
        text = f"{to_bold('Bid History')} 💸 for Item {item_id}:\n" + "\n".join(history_lines)
    msg = greninja_loading_effect(message.chat.id, "Bid History")
    bot.edit_message_text(text, message.chat.id, msg.message_id, parse_mode="HTML")
    update_message_content(message.chat.id, msg.message_id, text)
    logging.info(f"User {message.from_user.id} used /bidhistory for item {item_id}")

@bot.message_handler(commands=['promo'])
@retry_on_429
def promote(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    target_user_id = None
    if message.reply_to_message:
        target_user_id = str(message.reply_to_message.from_user.id)
    if not target_user_id:
        bot.reply_to(message, f"Kindly reply to a user to appoint them as an {to_bold('administrator')} 🌟, or use the format: {to_bold('/promo')} <user_id>", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    admins = config.get("admins", [])
    if target_user_id not in admins:
        admins.append(target_user_id)
        save_config("admins", admins)
        bot.reply_to(message, f"User {target_user_id} has been successfully appointed as an {to_bold('administrator')} 🌟.", parse_mode="HTML")
        logging.info(f"User {message.from_user.id} added admin {target_user_id} via /promo")
    else:
        bot.reply_to(message, f"User {target_user_id} is already an {to_bold('administrator')} 🌟.", parse_mode="HTML")

@bot.message_handler(commands=['demo'])
@retry_on_429
def demote(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    target_user_id = None
    if message.reply_to_message:
        target_user_id = str(message.reply_to_message.from_user.id)
    if not target_user_id:
        bot.reply_to(message, f"Kindly reply to a user to remove them from {to_bold('administrator')} 🌟 status, or use the format: {to_bold('/demo')} <user_id>", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    admins = config.get("admins", [])
    if target_user_id == str(OWNER_ID):
        bot.reply_to(message, f"The {to_bold('owner-sama')} cannot be removed from {to_bold('administrator')} 🌟 status.", parse_mode="HTML")
        return
    if target_user_id in admins:
        admins.remove(target_user_id)
        save_config("admins", admins)
        bot.reply_to(message, f"User {target_user_id} has been successfully removed from {to_bold('administrator')} 🌟 status.", parse_mode="HTML")
        logging.info(f"User {message.from_user.id} removed admin {target_user_id} via /demo")
    else:
        bot.reply_to(message, f"User {target_user_id} is not an {to_bold('administrator')} 🌟.", parse_mode="HTML")

@bot.message_handler(commands=['plist'])
@retry_on_429
def promoted_list(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    admins = config.get("admins", [])
    if not admins:
        bot.reply_to(message, f"No {to_bold('administrators')} 🌟 are currently assigned.", parse_mode="HTML")
        return
    bot.reply_to(message, f"List of {to_bold('Administrators')} 🌟:\n" + "\n".join(str(uid) for uid in admins), parse_mode="HTML")
    logging.info(f"User {message.from_user.id} used /plist")

@bot.message_handler(commands=['verify'])
@retry_on_429
def verify(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    
    args = message.text.split()
    users = load_json(USERS_FILE)
    config = load_json(CONFIG_FILE)
    verified_users = config.get("verified_users", [])
    
    # Determine target user
    target_user_id = None
    target_username = "Unknown"
    if message.reply_to_message:
        target_user_id = str(message.reply_to_message.from_user.id)
        target_username = message.reply_to_message.from_user.username or "Unknown"
    elif len(args) >= 2 and args[1].isdigit():
        target_user_id = str(args[1])
        try:
            user = bot.get_chat_member(message.chat.id, int(target_user_id)).user
            target_username = user.username or "Unknown"
        except Exception:
            target_username = "Unknown"
    
    if not target_user_id:
        bot.reply_to(message, f"Kindly reply to a user or use the format: {to_bold('/verify')} <user_id>", parse_mode="HTML")
        return
    
    # Check if user is registered (has used /start)
    if target_user_id not in users:
        bot.reply_to(message, f"User {target_user_id} has not used {to_bold('/start')} 🚀 to register and cannot be verified.", parse_mode="HTML")
        return
    
    # Verify the user
    if target_user_id not in verified_users:
        verified_users.append(target_user_id)
        save_config("verified_users", verified_users)
        try:
            bot.send_message(
                target_user_id,
                "<blockquote>🔔 Trainer Verified! ✅</blockquote>\n"
                "You now hold access to the Pokémon Auction 🌀.\n"
                "<blockquote>Submissions 📝 and bidding 💸 await you—may fortune favor your bids!</blockquote>",
                parse_mode="HTML"
            )
            bot.reply_to(message, f"Verification ✅ successful for @{escape_text(target_username)}", parse_mode="HTML")
            logging.info(f"User {message.from_user.id} verified user {target_user_id} (@{target_username}) via /verify")
        except Exception as e:
            bot.reply_to(message, f"Verification ✅ successful for @{escape_text(target_username)}, but failed to send notification: {str(e)}", parse_mode="HTML")
            logging.error(f"Failed to send verification notification to {target_user_id}: {str(e)}")
    else:
        bot.reply_to(message, f"User @{escape_text(target_username)} is already {to_bold('verified')} ✅.", parse_mode="HTML")

@bot.message_handler(commands=['unverify'])
@retry_on_429
def unverify(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    target_user_id = None
    if message.reply_to_message:
        target_user_id = str(message.reply_to_message.from_user.id)
    if not target_user_id:
        bot.reply_to(message, f"Kindly reply to a user to {to_bold('unverify')} ❌ them, or use the format: {to_bold('/unverify')} <user_id>", parse_mode="HTML")
        return
    config = load_json(CONFIG_FILE)
    verified_users = config.get("verified_users", [])
    if target_user_id in verified_users:
        verified_users.remove(target_user_id)
        save_config("verified_users", verified_users)
        bot.reply_to(message, f"User {target_user_id} has been successfully {to_bold('unverified')} ❌.", parse_mode="HTML")
        try:
            bot.send_message(target_user_id, f"You have been {to_bold('unverified')} ❌ from the {to_bold('Pokémon Auction')}. Contact an {to_bold('administrator')} to regain access.", parse_mode="HTML")
        except Exception as e:
            logging.error(f"Failed to send unverification notification to {target_user_id}: {str(e)}")
        logging.info(f"User {message.from_user.id} unverified user {target_user_id} via /unverify")
    else:
        bot.reply_to(message, f"User {target_user_id} is not {to_bold('verified')} ✅.", parse_mode="HTML")

@bot.message_handler(commands=['broadcast'])
@retry_on_429
def broadcast(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    if not message.reply_to_message:
        bot.reply_to(message, f"Kindly reply to a message to {to_bold('broadcast')} 📢.", parse_mode="HTML")
        return
    users = load_json(USERS_FILE)
    success_count = 0
    failed_count = 0
    failed_users = []
    for i, user_id in enumerate(users):
        try:
            bot.forward_message(user_id, message.chat.id, message.reply_to_message.message_id)
            success_count += 1
            if i % 20 == 0:
                time.sleep(1)
        except Exception as e:
            failed_count += 1
            failed_users.append(user_id)
            logging.error(f"Broadcast failed for user {user_id}: {str(e)}")
    text = f"{to_bold('Broadcast')} 📢 sent to {len(users)} users. Success: {success_count}, Failed: {failed_count}."
    if failed_count > 0:
        text += f"\nFailed User IDs: {', '.join(str(uid) for uid in failed_users)}"
    bot.reply_to(message, text, parse_mode="HTML")
    logging.info(f"User {message.from_user.id} used /broadcast: Success {success_count}, Failed {failed_count}")

@bot.message_handler(commands=['backup'])
@retry_on_429
def backup(message: Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    backup_file = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    data = {
        "submissions": load_json(SUBMISSIONS_FILE),
        "users": load_json(USERS_FILE),
        "bids": load_json(BIDS_FILE),
        "config": load_json(CONFIG_FILE)
    }
    with open(backup_file, 'w') as f:
        json.dump(data, f, indent=2)
    with open(backup_file, 'rb') as f:
        bot.send_document(OWNER_ID, f)
    os.remove(backup_file)
    bot.reply_to(message, f"The {to_bold('backup')} 💾 has been successfully sent to your direct messages.", parse_mode="HTML")
    logging.info(f"User {message.from_user.id} used /backup")

@bot.message_handler(commands=['restore'])
@retry_on_429
def restore(message: Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    if not message.reply_to_message or not message.reply_to_message.document:
        bot.reply_to(message, f"Kindly reply to a .json {to_bold('backup')} 💾 file.", parse_mode="HTML")
        return
    file_info = bot.get_file(message.reply_to_message.document.file_id)
    downloaded_file = bot.download_file(file_info.file_path)
    backup_file = "temp_restore.json"
    with open(backup_file, 'wb') as f:
        f.write(downloaded_file)
    with open(backup_file, 'r') as f:
        data = json.load(f)
    required_keys = ["submissions", "users", "bids", "config"]
    if not all(key in data for key in required_keys):
        bot.reply_to(message, f"The {to_bold('backup')} 💾 file is invalid: missing required keys.", parse_mode="HTML")
        os.remove(backup_file)
        return
    # Validate users.json structure
    for user_id, user_data in data.get("users", {}).items():
        if "submissions" not in user_data:
            user_data["submissions"] = {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}
    save_json(SUBMISSIONS_FILE, data.get("submissions", {}))
    save_json(USERS_FILE, data.get("users", {}))
    save_json(BIDS_FILE, data.get("bids", {}))
    save_json(CONFIG_FILE, data.get("config", {}))
    os.remove(backup_file)
    bot.reply_to(message, f"The {to_bold('database')} 💾 has been successfully {to_bold('restored')} ✅.", parse_mode="HTML")
    logging.info(f"User {message.from_user.id} used /restore")

@bot.message_handler(commands=['setwelpic'])
@retry_on_429
def setwelpic(message: Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    if not message.reply_to_message or not message.reply_to_message.photo:
        bot.reply_to(message, f"Kindly reply to a photo to set as the {to_bold('welcome picture')} 🖼️.", parse_mode="HTML")
        return
    photo_id = message.reply_to_message.photo[-1].file_id
    save_config("welcome_photo_id", photo_id)
    bot.reply_to(message, f"The {to_bold('welcome picture')} 🖼️ has been successfully set.", parse_mode="HTML")
    logging.info(f"User {message.from_user.id} set welcome picture via /setwelpic")

@bot.message_handler(commands=['msg'])
@retry_on_429
def msg(message: Message):
    if not is_admin_or_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    args = message.text.split(maxsplit=2)
    if len(args) < 3 or not args[1].isdigit():
        bot.reply_to(message, f"Kindly use the format: {to_bold('/msg')} <user_id> <message>", parse_mode="HTML")
        return
    target_user_id = args[1]
    message_text = args[2]
    try:
        bot.send_message(target_user_id, f"Message from {to_bold('Admin')}: {escape_text(message_text)} 📩", parse_mode="HTML")
        bot.reply_to(message, f"Message sent to user {target_user_id} successfully.", parse_mode="HTML")
        logging.info(f"User {message.from_user.id} sent message to {target_user_id}: {message_text}")
    except Exception as e:
        bot.reply_to(message, f"Failed to send message to user {target_user_id}: {str(e)}", parse_mode="HTML")
        logging.error(f"Failed to send message to {target_user_id}: {str(e)}")

@bot.message_handler(commands=['clear'])
@retry_on_429
def clear(message: Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"We regret to inform you that only the {to_bold('owner-sama')} may utilize this command.", parse_mode="HTML")
        return
    user_id = str(message.from_user.id)
    clear_confirmations[user_id] = True
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("Confirm", callback_data="confirm_clear"),
        InlineKeyboardButton("Cancel", callback_data="cancel_clear")
    )
    bot.reply_to(message, f"Are you certain you wish to {to_bold('clear')} 🗑️ all {to_bold('auction items')} 🛒, {to_bold('bids')} 💸, and non-essential {to_bold('user data')} 👥? Submission statistics will be preserved. This action cannot be undone.", reply_markup=markup, parse_mode="HTML")
    logging.info(f"User {user_id} initiated /clear")

# Callback query handlers
@bot.callback_query_handler(func=lambda call: True)
@retry_on_429
def callback_query(call):
    global items_message_id
    user_id = str(call.from_user.id)

    if call.data == "toggle_submission":
        if not is_admin_or_owner(call.from_user.id):
            bot.answer_callback_query(call.id, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may toggle this setting.")
            return
        auction_status["submission"] = "on" if auction_status["submission"] == "off" else "off"
        users = load_json(USERS_FILE)
        users_count = len(users)
        markup = InlineKeyboardMarkup()
        markup.add(
            InlineKeyboardButton(f"Submission: {auction_status['submission']} 📥", callback_data="toggle_submission"),
            InlineKeyboardButton(f"Auction: {auction_status['auction']} 📢", callback_data="toggle_auction")
        )
        text = f"{to_bold('Auction Status')} 🏆\nRegistered Users: {users_count} 👥\nSubmission Status: {auction_status['submission']} 📥\nAuction Status: {auction_status['auction']} 📢"
        if is_message_changed(call.message.chat.id, call.message.message_id, text, markup):
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
            update_message_content(call.message.chat.id, call.message.message_id, text, markup)
        if auction_status["submission"] == "on":
            bot.send_message(AUCTION_CHANNEL_ID, f"The {to_bold('submission')} 📥 phase has started!", parse_mode="HTML")
        else:
            bot.send_message(AUCTION_CHANNEL_ID, f"The {to_bold('submission')} 📥 phase has ended.", parse_mode="HTML")
        logging.info(f"User {user_id} toggled submission to {auction_status['submission']}")

    elif call.data == "toggle_auction":
        if not is_admin_or_owner(call.from_user.id):
            bot.answer_callback_query(call.id, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may toggle this setting.")
            return
        auction_status["auction"] = "on" if auction_status["auction"] == "off" else "off"
        users = load_json(USERS_FILE)
        users_count = len(users)
        markup = InlineKeyboardMarkup()
        markup.add(
            InlineKeyboardButton(f"Submission: {auction_status['submission']} 📥", callback_data="toggle_submission"),
            InlineKeyboardButton(f"Auction: {auction_status['auction']} 📢", callback_data="toggle_auction")
        )
        text = f"{to_bold('Auction Status')} 🏆\nRegistered Users: {users_count} 👥\nSubmission Status: {auction_status['submission']} 📥\nAuction Status: {auction_status['auction']} 📢"
        if is_message_changed(call.message.chat.id, call.message.message_id, text, markup):
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
            update_message_content(call.message.chat.id, call.message.message_id, text, markup)
        if auction_status["auction"] == "on":
            bot.send_message(AUCTION_CHANNEL_ID, f"The {to_bold('auction')} 📢 has started! Place your bids now.", parse_mode="HTML")
        else:
            bot.send_message(AUCTION_CHANNEL_ID, f"The {to_bold('auction')} 📢 has ended. Thank you for participating.", parse_mode="HTML")
            # Process and send won items to users
            bids = load_json(BIDS_FILE)
            submissions = load_json(SUBMISSIONS_FILE)
            won_items = {}
            channel_id_str = str(AUCTION_CHANNEL_ID)[4:] if str(AUCTION_CHANNEL_ID).startswith("-100") else str(AUCTION_CHANNEL_ID)
            for item_id, bid_data in bids.items():
                if item_id in submissions and submissions[item_id]["status"] == "approved":
                    current = bid_data["current"]
                    if current["bidder_id"]:
                        bidder_id = current["bidder_id"]
                        if bidder_id not in won_items:
                            won_items[bidder_id] = []
                        won_items[bidder_id].append({
                            "name": submissions[item_id]["name"],
                            "item_id": item_id,
                            "amount": current["amount"],
                            "auction_message_id": submissions[item_id]["auction_message_id"]
                        })
            for bidder_id, items in won_items.items():
                total_pd = sum(item["amount"] for item in items)
                text = f"{to_bold('Auction Ended - Your Won Items')} 🏆:\n"
                for item in items:
                    text += f"<a href='https://t.me/c/{channel_id_str}/{item['auction_message_id']}'>{escape_text(item['name'])}</a> (ID: {item['item_id']}) for {item['amount']} PD 💸\n"
                text += f"\n{to_bold('Total PD')} 💸: {total_pd}"
                try:
                    bot.send_message(bidder_id, text, parse_mode="HTML")
                except Exception as e:
                    logging.error(f"Failed to send won items to {bidder_id}: {str(e)}")
            # Clear bids for next auction
            save_json(BIDS_FILE, {})
        logging.info(f"User {user_id} toggled auction to {auction_status['auction']}")

    elif call.data.startswith("category_"):
        if call.message.chat.type != "private" or call.message.chat.id != submission_data.get(user_id, {}).get("chat_id"):
            bot.answer_callback_query(call.id, f"The {to_bold('submission process')} 📝 is restricted to {to_bold('private messages')} 💬. Please continue in the bot’s DMs or use /cancel.")
            return
        category = call.data.split("_")[1]
        submission_data[user_id] = {"step": "name", "category": category, "timestamp": datetime.now(), "chat_id": call.message.chat.id}
        if category in ["0ls", "6ls", "shiny"]:
            bot.send_message(call.message.chat.id, f"Kindly enter the {to_bold('Pokémon name')} 🐾:", parse_mode="HTML")
        else:
            submission_data[user_id]["step"] = "tm_name"
            bot.send_message(call.message.chat.id, f"Kindly enter the {to_bold('TM name')} 💿:", parse_mode="HTML")
        bot.delete_message(call.message.chat.id, call.message.message_id)
        logging.info(f"User {user_id} selected category {category} in private chat {call.message.chat.id}")

    elif call.data.startswith("approve_") or call.data.startswith("reject_"):
        if not is_admin_or_owner(call.from_user.id):
            bot.answer_callback_query(call.id, f"We regret to inform you that only {to_bold('administrators')} or the {to_bold('owner-sama')} may {to_bold('approve')} ✅ or {to_bold('reject')} ❌ submissions.")
            return
        item_id = call.data.split("_")[1]
        submissions = load_json(SUBMISSIONS_FILE)
        if item_id not in submissions:
            bot.answer_callback_query(call.id, f"The specified {to_bold('item')} 🛒 was not found.")
            return
        item = submissions[item_id]
        users = load_json(USERS_FILE)
        user_id = item["user_id"]
        users[user_id] = users.get(user_id, {"submissions": {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}})
        if call.data.startswith("approve_"):
            submissions[item_id]["status"] = "approved"
            users[user_id]["submissions"]["pending"] = max(0, users[user_id]["submissions"].get("pending", 0) - 1)
            users[user_id]["submissions"]["approved"] = users[user_id]["submissions"].get("approved", 0) + 1
            try:
                caption = item["caption"] + f"\n\nHighest Bid: {item['base_price']} 💸\nBidder: None \nItem ID: {item_id} "
                if item["category"] == "tms":
                    msg = bot.send_message(
                        AUCTION_CHANNEL_ID,
                        caption,
                        reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                        parse_mode="HTML")
                else:
                    msg = bot.send_photo(
                        AUCTION_CHANNEL_ID,
                        item["photo_id"],
                        caption=caption,
                        reply_markup=InlineKeyboardMarkup().add(InlineKeyboardButton("Bid", callback_data=f"bid_{item_id}")),
                        parse_mode="HTML")
                submissions[item_id]["auction_message_id"] = msg.message_id
                logging.info(f"Assigned auction_message_id {msg.message_id} to item {item_id}")
                save_json(SUBMISSIONS_FILE, submissions)
                save_json(USERS_FILE, users)
                bot.send_message(item["user_id"], f"Your {item['name']} {to_bold('submission')} 📝 has been {to_bold('approved')} ✅ and is now available in the {to_bold('auction')} 🛒.", parse_mode="HTML")
                logging.info(f"User {user_id} approved item {item_id}")
            except Exception as e:
                logging.error(f"Failed to approve item {item_id}: {str(e)}")
                bot.send_message(item["user_id"], f"Error approving your {item['name']} {to_bold('submission')} 📝: {str(e)}. Please contact an administrator.", parse_mode="HTML")
        else:
            submissions[item_id]["status"] = "rejected"
            users[user_id]["submissions"]["pending"] = max(0, users[user_id]["submissions"].get("pending", 0) - 1)
            users[user_id]["submissions"]["rejected"] = users[user_id]["submissions"].get("rejected", 0) + 1
            save_json(SUBMISSIONS_FILE, submissions)
            save_json(USERS_FILE, users)
            bot.send_message(item["user_id"], f"Your {item['name']} {to_bold('submission')} 📝 was {to_bold('rejected')} ❌. Kindly contact an {to_bold('administrator')} for further details.", parse_mode="HTML")
            bot.send_message(OWNER_ID, f"Kindly reply with the reason for {to_bold('rejecting')} ❌ {item['name']} (Item ID: {item_id}).", parse_mode="HTML")
            logging.info(f"User {user_id} rejected item {item_id}")
        bot.delete_message(APPROVAL_GROUP_ID, call.message.message_id)

    elif call.data == "confirm_clear":
        if not is_owner(call.from_user.id):
            bot.answer_callback_query(call.id, f"We regret to inform you that only the {to_bold('owner-sama')} may {to_bold('clear')} 🗑️ data.")
            return
        if user_id in clear_confirmations:
            # Create backup before clearing
            backup_file = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            data = {
                "submissions": load_json(SUBMISSIONS_FILE),
                "users": load_json(USERS_FILE),
                "bids": load_json(BIDS_FILE),
                "config": load_json(CONFIG_FILE)
            }
            with open(backup_file, 'w') as f:
                json.dump(data, f, indent=2)
            with open(backup_file, 'rb') as f:
                bot.send_document(OWNER_ID, f)
            os.remove(backup_file)
            logging.info(f"Automatic backup created before clearing data")
            # Clear data but preserve submission statistics
            users = load_json(USERS_FILE)
            preserved_users = {}
            for uid, data in users.items():
                preserved_users[uid] = {
                    "submissions": data.get("submissions", {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0})
                }
            save_json(SUBMISSIONS_FILE, {})
            save_json(BIDS_FILE, {})
            save_json(USERS_FILE, preserved_users)
            bot.edit_message_text(f"{to_bold('Auction items')} 🛒, {to_bold('bids')} 💸, and non-essential {to_bold('user data')} 👥 have been successfully {to_bold('cleared')} 🗑️. Submission statistics preserved.", call.message.chat.id, call.message.message_id, parse_mode="HTML")
            update_message_content(call.message.chat.id, call.message.message_id, f"{to_bold('Auction items')} 🛒, {to_bold('bids')} 💸, and non-essential {to_bold('user data')} 👥 have been successfully {to_bold('cleared')} 🗑️. Submission statistics preserved.")
            del clear_confirmations[user_id]
            logging.info(f"User {user_id} cleared auction items, bids, and non-essential user data")
        else:
            bot.answer_callback_query(call.id, f"The {to_bold('clear')} 🗑️ request has expired. Kindly use {to_bold('/clear')} again.")

    elif call.data == "cancel_clear":
        if user_id in clear_confirmations:
            bot.edit_message_text(f"The {to_bold('clear')} 🗑️ action has been {to_bold('canceled')} ❌.", call.message.chat.id, call.message.message_id, parse_mode="HTML")
            update_message_content(call.message.chat.id, call.message.message_id, f"The {to_bold('clear')} 🗑️ action has been {to_bold('canceled')} ❌.")
            del clear_confirmations[user_id]
            logging.info(f"User {user_id} canceled clear action")
        else:
            bot.answer_callback_query(call.id, f"No {to_bold('clear')} 🗑️ request exists to {to_bold('cancel')} ❌.")

    elif call.data.startswith("items_"):
        if is_banned(user_id):
            bot.answer_callback_query(call.id, f"You are {to_bold('banned')} 🚫 from viewing {to_bold('items')} 🛒.")
            return
        category = call.data.split("_")[1]
        submissions = load_json(SUBMISSIONS_FILE)
        markup = InlineKeyboardMarkup()
        markup.row(
            InlineKeyboardButton("0Ls", callback_data="items_0ls"),
            InlineKeyboardButton("6Ls", callback_data="items_6ls")
        )
        markup.row(
            InlineKeyboardButton("Shiny", callback_data="items_shiny"),
            InlineKeyboardButton("TMs", callback_data="items_tms")
        )
        items = []
        for sid, item in submissions.items():
            if item.get("status") == "approved" and item.get("category") == category and item.get("auction_message_id"):
                channel_id_str = str(AUCTION_CHANNEL_ID)[4:] if str(AUCTION_CHANNEL_ID).startswith("-100") else str(AUCTION_CHANNEL_ID)
                items.append(f"🔸 <a href='https://t.me/c/{channel_id_str}/{item['auction_message_id']}'>{escape_text(item['name'])}</a>")
        text = f"{to_bold(category.upper() + ' Items')} 🛒:\n" + "\n".join(items) if items else f"No {to_bold(category.upper())} items available."
        if is_message_changed(call.message.chat.id, call.message.message_id, text, markup):
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
            update_message_content(call.message.chat.id, call.message.message_id, text, markup)
        logging.info(f"User {user_id} viewed {category} items")

# Message handlers for submission steps
@bot.message_handler(content_types=['text'])
@retry_on_429
def handle_text(message: Message):
    user_id = str(message.from_user.id)
    if user_id not in submission_data:
        return
    if message.chat.type != "private" or message.chat.id != submission_data[user_id]["chat_id"]:
        bot.send_message(message.chat.id, f"The {to_bold('submission process')} 📝 is restricted to {to_bold('private messages')} 💬. Please continue in the bot’s DMs or use /cancel.", parse_mode="HTML")
        return
    step = submission_data[user_id]["step"]
    chat_id = submission_data[user_id]["chat_id"]

    if step == "name":
        submission_data[user_id]["name"] = message.text.strip()
        submission_data[user_id]["step"] = "info_photo"
        bot.reply_to(message, """<blockquote>🌀 𝐏𝐥𝐞𝐚𝐬𝐞 𝐟𝐨𝐫𝐰𝐚𝐫𝐝 𝐭𝐡𝐞 𝐏𝐨𝐤é𝐦𝐨𝐧 𝐢𝐧𝐟𝐨 𝐩𝐚𝐠𝐞 (𝐢𝐧𝐜𝐥𝐮𝐝𝐢𝐧𝐠 𝐢𝐦𝐚𝐠𝐞) 𝐟𝐫𝐨𝐦</blockquote>
👉@HeXamonbot""", parse_mode="HTML")
        logging.info(f"User {user_id} submitted Pokémon name: {message.text}")

    elif step == "tm_name":
        submission_data[user_id]["name"] = message.text.strip()
        submission_data[user_id]["step"] = "tm_details"
        bot.reply_to(message, """<blockquote>🌀 𝐏𝐥𝐞𝐚𝐬𝐞 𝐩𝐫𝐨𝐯𝐢𝐝𝐞 𝐭𝐡𝐞 𝐓𝐌 𝐝𝐞𝐭𝐚𝐢𝐥𝐬</blockquote>
👉@HeXamonbot.""", parse_mode="HTML")
        logging.info(f"User {user_id} submitted TM name: {message.text}")

    elif step == "tm_details":
        submission_data[user_id]["tm_details"] = message.text.strip()
        submission_data[user_id]["step"] = "tm_base_price"
        bot.reply_to(message, f"Kindly enter the {to_bold('base price')} 💰 for the TM:", parse_mode="HTML")
        logging.info(f"User {user_id} submitted TM details: {message.text}")

    elif step == "boosted":
        if message.text.lower() not in ["yes", "no"]:
            bot.reply_to(message, f"Kindly answer with {to_bold('Yes')} or {to_bold('No')} for whether the Pokémon is {to_bold('boosted')} 🔮.", parse_mode="HTML")
            return
        submission_data[user_id]["boosted"] = message.text.strip().lower()
        submission_data[user_id]["step"] = "base_price"
        bot.reply_to(message, f"Kindly enter the {to_bold('base price')} 💰 for the Pokémon:", parse_mode="HTML")
        logging.info(f"User {user_id} submitted boosted status: {message.text}")

    elif step == "base_price":
        if not message.text.isdigit():
            bot.reply_to(message, f"Kindly enter a valid number for the {to_bold('base price')} 💰.", parse_mode="HTML")
            return
        submission_data[user_id]["base_price"] = int(message.text)
        item_id = generate_item_id()
        caption = (
            f"<blockquote>Name: {escape_text(submission_data[user_id]['name'])} 🐾\n"
            f"Category: {submission_data[user_id]['category'].upper()} 📚</blockquote>\n\n"
            f"Nᴀᴛᴜʀᴇ:\n<blockquote>{escape_text(submission_data[user_id]['info_caption'])}</blockquote>\n\n"
            f"<blockquote>ɪᴠs/ᴇᴠs:</blockquote>\n{escape_text(submission_data[user_id]['iv_ev_caption'])}\n\n"
            f"<blockquote>ᴍᴏᴠᴇsᴇᴛ:\n{escape_text(submission_data[user_id]['moveset_caption'])}</blockquote>\n\n"
            f"<blockquote>👤 User ID: {user_id}\n"
            f"🖋️ Username: @{escape_text(message.from_user.username)}\n"
            f"🔮 Boosted: {escape_text(submission_data[user_id]['boosted'])}\n"
            f"💰 Base Price: {submission_data[user_id]['base_price']}\n"
            f"🆔 Item ID: {item_id}</blockquote>"
        )
        if len(caption) > 1000:
            bot.reply_to(message, f"The {to_bold('caption')} 📝 is too long. Kindly shorten the details and try again.", parse_mode="HTML")
            return
        markup = InlineKeyboardMarkup()
        markup.add(
            InlineKeyboardButton("Accept", callback_data=f"approve_{item_id}"),
            InlineKeyboardButton("Reject", callback_data=f"reject_{item_id}")
        )
        try:
            msg = bot.send_photo(
                APPROVAL_GROUP_ID,
                submission_data[user_id]["info_photo"],
                caption=caption,
                reply_markup=markup,
                parse_mode="HTML")
            submissions = load_json(SUBMISSIONS_FILE)
            submissions[item_id] = {
                "name": submission_data[user_id]["name"],
                "category": submission_data[user_id]["category"],
                "photo_id": submission_data[user_id]["info_photo"],
                "iv_ev_photo": submission_data[user_id]["iv_ev_photo"],
                "moveset_photo": submission_data[user_id]["moveset_photo"],
                "caption": caption,
                "status": "pending",
                "user_id": user_id,
                "username": message.from_user.username,
                "base_price": submission_data[user_id]["base_price"],
                "approval_message_id": msg.message_id
            }
            save_json(SUBMISSIONS_FILE, submissions)
            users = load_json(USERS_FILE)
            users[user_id] = users.get(user_id, {"submissions": {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}})
            users[user_id]["submissions"]["total"] = users[user_id]["submissions"].get("total", 0) + 1
            users[user_id]["submissions"]["pending"] = users[user_id]["submissions"].get("pending", 0) + 1
            save_json(USERS_FILE, users)
            bot.reply_to(message, f"Your {to_bold('submission')} 📝 has been sent for {to_bold('approval')} ✅.", parse_mode="HTML")
            logging.info(f"User {user_id} submitted item {item_id} for approval")
            del submission_data[user_id]
        except Exception as e:
            bot.reply_to(message, f"An error occurred while submitting to the {to_bold('approval group')} 🛠️: {str(e)}. Kindly try again.", parse_mode="HTML")
            logging.error(f"User {user_id} failed to submit item {item_id}: {str(e)}")

    elif step == "tm_base_price":
        if not message.text.isdigit():
            bot.reply_to(message, f"Kindly enter a valid number for the {to_bold('base price')} 💰.", parse_mode="HTML")
            return
        submission_data[user_id]["base_price"] = int(message.text)
        item_id = generate_item_id()
        caption = (
            f"<blockquote>Name: {escape_text(submission_data[user_id]['name'])} 💿\n"
            f"Category: TMs 📚</blockquote>\n\n"
            f" TM Details:\n<blockquote>{escape_text(submission_data[user_id]['tm_details'])}</blockquote>\n\n"
            f"<blockquote>👤 User ID: {user_id}\n"
            f"🖋️ Username: @{escape_text(message.from_user.username)}\n"
            f"💰 Base Price: {submission_data[user_id]['base_price']}\n"
            f"🆔 Item ID: {item_id}</blockquote>"
        )
        if len(caption) > 1000:
            bot.reply_to(message, f"The {to_bold('caption')} 📝 is too long. Kindly shorten the details and try again.", parse_mode="HTML")
            return
        markup = InlineKeyboardMarkup()
        markup.add(
            InlineKeyboardButton("Accept", callback_data=f"approve_{item_id}"),
            InlineKeyboardButton("Reject", callback_data=f"reject_{item_id}")
        )
        try:
            msg = bot.send_message(
                APPROVAL_GROUP_ID,
                caption,
                reply_markup=markup,
                parse_mode="HTML")
            submissions = load_json(SUBMISSIONS_FILE)
            submissions[item_id] = {
                "name": submission_data[user_id]["name"],
                "category": "tms",
                "caption": caption,
                "status": "pending",
                "user_id": user_id,
                "username": message.from_user.username,
                "base_price": submission_data[user_id]["base_price"],
                "approval_message_id": msg.message_id
            }
            save_json(SUBMISSIONS_FILE, submissions)
            users = load_json(USERS_FILE)
            users[user_id] = users.get(user_id, {"submissions": {"total": 0, "approved": 0, "rejected": 0, "pending": 0, "revoked": 0}})
            users[user_id]["submissions"]["total"] = users[user_id]["submissions"].get("total", 0) + 1
            users[user_id]["submissions"]["pending"] = users[user_id]["submissions"].get("pending", 0) + 1
            save_json(USERS_FILE, users)
            bot.reply_to(message, f"Your TM {to_bold('submission')} 📝 has been sent for {to_bold('approval')} ✅.", parse_mode="HTML")
            logging.info(f"User {user_id} submitted TM {item_id} for approval")
            del submission_data[user_id]
        except Exception as e:
            bot.reply_to(message, f"An error occurred while submitting to the {to_bold('approval group')} 🛠️: {str(e)}. Kindly try again.", parse_mode="HTML")
            logging.error(f"User {user_id} failed to submit TM {item_id}: {str(e)}")

@bot.message_handler(content_types=['photo'])
@retry_on_429
def handle_photo(message: Message):
    user_id = str(message.from_user.id)
    if user_id not in submission_data:
        return
    if message.chat.type != "private" or message.chat.id != submission_data[user_id]["chat_id"]:
        bot.send_message(message.chat.id, f"The {to_bold('submission process')} 📝 is restricted to {to_bold('private messages')} 💬. Please continue in the bot’s DMs or use /cancel.", parse_mode="HTML")
        return
    step = submission_data[user_id]["step"]
    chat_id = submission_data[user_id]["chat_id"]

    if step in ["info_photo", "iv_ev_photo", "moveset_photo"]:
        if not message.caption:
            bot.reply_to(message, f"Please provide a {to_bold('caption')} 📝 with the required details for the photo.", parse_mode="HTML")
            return
        photo_id = message.photo[-1].file_id
        if step == "info_photo":
            submission_data[user_id]["info_photo"] = photo_id
            submission_data[user_id]["info_caption"] = message.caption
            submission_data[user_id]["step"] = "iv_ev_photo"
            bot.reply_to(message, """<blockquote>🌀 𝐏𝐥𝐞𝐚𝐬𝐞 𝐟𝐨𝐫𝐰𝐚𝐫𝐝 𝐭𝐡𝐞 𝐈𝐕𝐬/𝐄𝐕𝐬 𝐩𝐚𝐠𝐞 𝐟𝐫𝐨𝐦</blockquote>
👉@HeXamonbot.""", parse_mode="HTML")
            logging.info(f"User {user_id} submitted info photo")
        elif step == "iv_ev_photo":
            submission_data[user_id]["iv_ev_photo"] = photo_id
            submission_data[user_id]["iv_ev_caption"] = message.caption
            submission_data[user_id]["step"] = "moveset_photo"
            bot.reply_to(message, """<blockquote>🌀 𝐏𝐥𝐞𝐚𝐬𝐞 𝐟𝐨𝐫𝐰𝐚𝐫𝐝 𝐭𝐡𝐞 𝐦𝐨𝐯𝐞𝐬𝐞𝐭 𝐩𝐚𝐠𝐞 𝐟𝐫𝐨𝐦</blockquote>
👉@HeXamonbot.""", parse_mode="HTML")
            logging.info(f"User {user_id} submitted IVs/EVs photo")
        elif step == "moveset_photo":
            submission_data[user_id]["moveset_photo"] = photo_id
            submission_data[user_id]["moveset_caption"] = message.caption
            submission_data[user_id]["step"] = "boosted"
            bot.reply_to(message, """<blockquote>🌀 𝐈𝐬 𝐭𝐡𝐞 𝐏𝐨𝐤é𝐦𝐨𝐧 𝐛𝐨𝐨𝐬𝐭𝐞𝐝?</blockquote>
𝐀𝐧𝐬𝐰𝐞𝐫 𝐰𝐢𝐭𝐡 𝐲𝐞𝐬 / 𝐧𝐨 🔮""", parse_mode="HTML")
            logging.info(f"User {user_id} submitted moveset photo")

# Background task to clean up old submission data
def cleanup_submission_data():
    while True:
        current_time = datetime.now()
        expired = []
        for user_id, data in submission_data.items():
            submission_time = data["timestamp"]
            if current_time - submission_time > timedelta(hours=1):
                expired.append(user_id)
        for user_id in expired:
            del submission_data[user_id]
            logging.info(f"Cleaned up expired submission data for user {user_id}")
        time.sleep(3600)  # Check every hour

# Start background task
Thread(target=cleanup_submission_data, daemon=True).start()

# Start the bot
try:
    bot.polling(none_stop=True, timeout=60, long_polling_timeout=60)
except Exception as e:
    logging.error(f"Bot polling error: {str(e)}")
    time.sleep(5)  # Wait before restarting
