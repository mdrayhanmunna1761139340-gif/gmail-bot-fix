import logging
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    ConversationHandler
)
import imapclient
import pyzmail
import re
from datetime import datetime, timedelta
import random
import sqlite3

# ==========================
# Logging
# ==========================
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

# ==========================
# Conversation States
# ==========================
LOGIN, WAITING_FOR_ACTION = range(2)

# ==========================
# Database Setup
# ==========================
def init_database():
    conn = sqlite3.connect('users.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            email TEXT,
            password TEXT,
            original_email TEXT,
            login_time TEXT,
            used_variations TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_database()

# ==========================
# Bot Core
# ==========================
class MultiUserGmailBot:
    def __init__(self):
        self.used_variations = {}
        self.user_passwords = {}

    # Gmail normalize
    def normalize_gmail(self, email):
        if '@gmail.com' not in email.lower():
            return email
        local_part, domain = email.split('@')
        local_part = local_part.replace('.', '').split('+')[0]
        domain = domain.lower()
        return f"{local_part}@{domain}"

    # Gmail variations
    def generate_all_gmail_variations(self, email):
        local_part, domain = email.split('@')
        variations = []

        base_variations = [
            email.lower(), email.upper(),
            local_part.capitalize() + '@' + domain.lower(),
            local_part.upper() + '@' + domain.upper(),
            local_part.lower() + '@' + domain.upper(),
        ]

        for _ in range(15):
            random_local = ''.join(random.choice([c.upper(), c.lower()]) for c in local_part)
            random_domain = ''.join(random.choice([c.upper(), c.lower()]) for c in domain)
            variations.append(f"{random_local}@{random_domain}")

        all_variations = list(set(base_variations + variations))
        random.shuffle(all_variations)
        return all_variations

    # Start Command
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        keyboard = [
            ['📧 Login', '📩 Get Gmail'],
            ['🔑 Get Code', '🚪 Logout'],
            ['ℹ️ কিভাবে login করবেন']
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        await update.message.reply_text(
            "🚀 **Gmail Bot এ স্বাগতম!**\n\n"
            "মেনু থেকে অপশন সিলেক্ট করুন।",
            reply_markup=reply_markup
        )
        return WAITING_FOR_ACTION

    # Show login guide
    async def show_login_guide(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        guide_text = """
🔐 **Gmail লগইন (App Password প্রয়োজন)**

1. https://myaccount.google.com/security
2. '2-Step Verification' ON করুন
3. 'App passwords' এ যান
4. App: 'Telegram Bot', Password নিন
5. Format: `email@gmail.com xxxx xxxx xxxx xxxx`
        """
        await update.message.reply_text(guide_text, parse_mode='Markdown')
        return WAITING_FOR_ACTION

    # Handle login button
    async def handle_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(
            "🔐 **আপনার Gmail লগইন করুন**\n"
            "ফরম্যাট: `email@gmail.com xxxx xxxx xxxx xxxx`"
        )
        return LOGIN

    # Process login
    async def process_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        text = update.message.text.strip()
        try:
            parts = text.split(' ')
            if len(parts) < 2:
                await update.message.reply_text("❌ ভুল ফরম্যাট! আবার চেষ্টা করুন:")
                return LOGIN
            email = parts[0]
            app_password = ''.join(parts[1:]).replace(' ', '')
            if len(app_password) != 16 or not app_password.isalnum():
                await update.message.reply_text("❌ ভুল App Password! আবার চেষ্টা করুন:")
                return LOGIN

            normalized_email = self.normalize_gmail(email)
            if not re.match(r'^[a-zA-Z0-9._%+-]+@gmail\.com$', normalized_email):
                await update.message.reply_text("❌ ভুল Gmail ফরম্যাট! আবার চেষ্টা করুন:")
                return LOGIN

            # IMAP check
            imap_obj = imapclient.IMAPClient('imap.gmail.com', ssl=True)
            imap_obj.login(normalized_email, app_password)
            imap_obj.select_folder('INBOX')
            imap_obj.logout()

            # Save in DB
            conn = sqlite3.connect('users.db')
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO users
                (user_id, email, password, original_email, login_time, used_variations)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (user_id, normalized_email, app_password, email,
                  datetime.now().isoformat(), '[]'))
            conn.commit()
            conn.close()

            self.user_passwords[user_id] = app_password
            self.used_variations[user_id] = []

            await update.message.reply_text(f"✅ লগইন সফল: `{normalized_email}`", parse_mode='Markdown')
            return WAITING_FOR_ACTION

        except Exception as e:
            await update.message.reply_text(f"❌ লগইন ব্যর্থ: {e}")
            return LOGIN

    # Get Gmail variations
    async def get_gmail(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        conn = sqlite3.connect('users.db')
        cursor = conn.cursor()
        cursor.execute('SELECT original_email FROM users WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        conn.close()

        if not result:
            await update.message.reply_text("❌ প্রথমে লগইন করুন!")
            return WAITING_FOR_ACTION

        original_email = result[0]
        if user_id not in self.used_variations:
            self.used_variations[user_id] = []

        all_variations = self.generate_all_gmail_variations(original_email)
        available_variations = [v for v in all_variations if v not in self.used_variations[user_id]]
        if not available_variations:
            self.used_variations[user_id] = []
            available_variations = all_variations

        selected_variation = random.choice(available_variations)
        self.used_variations[user_id].append(selected_variation)
        await update.message.reply_text(f"📧 **আপনার Gmail:** `{selected_variation}`", parse_mode='Markdown')
        return WAITING_FOR_ACTION

    # Get latest code
    async def get_code(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        if user_id not in self.user_passwords:
            conn = sqlite3.connect('users.db')
            cursor = conn.cursor()
            cursor.execute('SELECT email, password FROM users WHERE user_id = ?', (user_id,))
            result = cursor.fetchone()
            conn.close()
            if not result:
                await update.message.reply_text("❌ প্রথমে লগইন করুন!")
                return WAITING_FOR_ACTION
            email, password = result
            self.user_passwords[user_id] = password
        else:
            conn = sqlite3.connect('users.db')
            cursor = conn.cursor()
            cursor.execute('SELECT email FROM users WHERE user_id = ?', (user_id,))
            email = cursor.fetchone()[0]
            conn.close()
            password = self.user_passwords[user_id]

        await update.message.reply_text("🔍 ইমেইল চেক করা হচ্ছে...")
        try:
            imap_obj = imapclient.IMAPClient('imap.gmail.com', ssl=True)
            imap_obj.login(email, password)
            imap_obj.select_folder('INBOX')
            since_time = datetime.now() - timedelta(hours=1)
            messages = imap_obj.search(['SINCE', since_time])

            codes_found = []
            for msg_id in messages[-10:]:  # সর্বশেষ ১০টি মেসেজ
                msg_data = imap_obj.fetch([msg_id], ['BODY[]', 'INTERNALDATE'])
                raw_msg = pyzmail.PyzMessage.factory(msg_data[msg_id][b'BODY[]'])
                text_content = raw_msg.text_part.get_payload().decode('utf-8', errors='ignore') if raw_msg.text_part else ""
                codes = re.findall(r'\b\d{4,6}\b', text_content)
                codes_found.extend(codes)

            imap_obj.logout()

            if codes_found:
                await update.message.reply_text(f"✅ সর্বশেষ কোড: `{codes_found[-1]}`", parse_mode='Markdown')
            else:
                await update.message.reply_text("❌ শেষ ১ ঘন্টায় কোনো কোড পাওয়া যায়নি।")
        except Exception as e:
            await update.message.reply_text(f"❌ ইমেইল চেক করতে সমস্যা: {e}")
        return WAITING_FOR_ACTION

    # Logout
    async def logout(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        conn = sqlite3.connect('users.db')
        cursor = conn.cursor()
        cursor.execute('SELECT email FROM users WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        if result:
            cursor.execute('DELETE FROM users WHERE user_id = ?', (user_id,))
            conn.commit()
            await update.message.reply_text(f"✅ লগআউট সফল: {result[0]}")
        else:
            await update.message.reply_text("❌ আপনি লগইন অবস্থায় নেই।")
        conn.close()

        if user_id in self.user_passwords:
            del self.user_passwords[user_id]
        if user_id in self.used_variations:
            del self.used_variations[user_id]

        return await self.start(update, context)

    # Handle generic message
    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = update.message.text
        if text == '📧 Login':
            return await self.handle_login(update, context)
        elif text == '📩 Get Gmail':
            return await self.get_gmail(update, context)
        elif text == '🔑 Get Code':
            return await self.get_code(update, context)
        elif text == '🚪 Logout':
            return await self.logout(update, context)
        elif text == 'ℹ️ কিভাবে login করবেন':
            return await self.show_login_guide(update, context)
        else:
            await update.message.reply_text("❌ অজানা কমান্ড। মেনু থেকে নির্বাচন করুন।")
            return WAITING_FOR_ACTION

# ==========================
# Main Function
# ==========================
def main():
    BOT_TOKEN = "8458633057:AAFh2rff4Ykk3O_fyRDG5i2BKgORNRyKzYg"

    application = ApplicationBuilder().token(BOT_TOKEN).build()
    bot = MultiUserGmailBot()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('start', bot.start)],
        states={
            LOGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.process_login)],
            WAITING_FOR_ACTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.handle_message)]
        },
        fallbacks=[CommandHandler('start', bot.start)]
    )

    application.add_handler(conv_handler)
    print("🤖 Bot running...")
    application.run_polling()

# ==========================
if __name__ == '__main__':
    main()
