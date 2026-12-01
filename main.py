import os
import hmac
import hashlib
import time
import json
import sqlite3
import asyncio
from typing import List, Dict, Optional
from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, ContextTypes

# --- CONFIGURATION ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_ID = 8163337709
DATABASE = "bot_data.db"

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect(DATABASE)
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, api_keys TEXT, limits TEXT)")
    cur.execute("CREATE TABLE IF NOT EXISTS chats (user_id INTEGER, role TEXT, content TEXT, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)")
    cur.execute("CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    conn.close()

init_db()

# --- SECURITY: TELEGRAM INITDATA VALIDATION ---
def verify_telegram_data(init_data: str) -> bool:
    try:
        query_id = None
        params = {}
        for pair in init_data.split('\n'):
            k, v = pair.split('=')
            if k == 'hash':
                query_id = v
            else:
                params[k] = v
        
        if not query_id: return False
        
        # Sort params alphabetically
        data_check_string = "\n".join([f"{k}={params[k]}" for k in sorted(params.keys())])
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        hash_check = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        
        return hmac.compare_digest(hash_check, query_id)
    except:
        return False

# --- API ROTATOR & LLM LOGIC ---
class LLMService:
    def __init__(self):
        self.providers = [
            {"name": "avalai", "url": "https://api.avalai.ir/v1/chat/completions", "key": "YOUR_AVALAI_KEY"},
            {"name": "gapapi", "url": "https://api.gapapi.ir/v1/chat/completions", "key": "YOUR_GAPAPI_KEY"}
        ]

    async def chat(self, messages: List[Dict]):
        async with httpx.AsyncClient() as client:
            for p in self.providers:
                try:
                    response = await client.post(
                        p["url"],
                        json={"model": "gpt-4o", "messages": messages},
                        headers={"Authorization": f"Bearer {p['key']}"},
                        timeout=15.0
                    )
                    if response.status_code == 200:
                        return response.json()['choices'][0]['message']['content']
                except Exception:
                    continue
        return "Error: All providers failed."

llm = LLMService()

# --- FASTAPI & MINI APP ---
app = FastAPI()

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <script src="https://telegram.org/js/telegram-web-app.js"></script>
    <style>
        body { font-family: sans-serif; background: #1a1a1a; color: white; margin: 0; display: flex; flex-direction: column; height: 100vh; }
        #chat { flex: 1; overflow-y: auto; padding: 15px; }
        .msg { margin-bottom: 10px; padding: 10px; border-radius: 8px; max-width: 80%; }
        .user { background: #007bff; align-self: flex-end; margin-left: auto; }
        .ai { background: #333; align-self: flex-start; }
        #input-area { padding: 10px; background: #222; display: flex; }
        input { flex: 1; padding: 10px; border: none; border-radius: 5px; outline: none; }
        button { margin-left: 5px; padding: 10px; background: #007bff; border: none; color: white; border-radius: 5px; }
        #admin-btn { background: #dc3545; display: none; }
    </style>
</head>
<body>
    <div id="chat"></div>
    <div id="input-area">
        <input type="text" id="msg-input" placeholder="Type a message...">
        <button onclick="send()">Send</button>
    </div>
    <button id="admin-btn" onclick="openAdmin()">Admin Panel</button>

    <script>
        const tg = window.Telegram.WebApp;
        tg.expand();
        const initData = tg.initData;
        const userId = tg.initDataUnsafe.user.id;

        if (userId === {ADMIN_ID}) document.getElementById('admin-btn').style.display = 'block';

        async function send() {
            const input = document.getElementById('msg-input');
            const text = input.value;
            if (!text) return;
            appendMsg(text, 'user');
            input.value = '';
            
            const res = await fetch('/chat', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({init_data: initData, message: text})
            });
            const data = await res.json();
            appendMsg(data.reply, 'ai');
        }

        function appendMsg(text, role) {
            const div = document.createElement('div');
            div.className = `msg ${role}`;
            div.innerText = text;
            document.getElementById('chat').appendChild(div);
        }

        function openAdmin() { /* Admin Logic */ }
    </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML_TEMPLATE

@app.post("/chat")
async def chat_endpoint(request: Request):
    data = await request.json()
    if not verify_telegram_data(data['init_data']):
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    user_id = data['user_id'] # Parsed from init_data
    user_msg = data['message']
    
    # 1. Save to DB
    # 2. Call LLM
    reply = await llm.chat([{"role": "user", "content": user_msg}])
    
    return {"reply": reply}

# --- TELEGRAM BOT ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton("🚀 Open App", web_app=WebAppInfo(url="YOUR_RAILWAY_URL"))]]
    if update.effective_user.id == ADMIN_ID:
        keyboard.append([InlineKeyboardButton("⚙️ Admin Panel", web_app=WebAppInfo(url="YOUR_RAILWAY_URL"))])
    
    await update.message.reply_text("Welcome DEX! Select an option:", reply_markup=InlineKeyboardMarkup(keyboard))

async def main():
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    
    # Run FastAPI in background or separately
    import uvicorn
    config = uvicorn.Config(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
    server = uvicorn.Server(config)
    
    await asyncio.gather(
        application.initialize(),
        application.start(),
        application.updater.start_polling(),
        server.serve()
    )

if __name__ == "__main__":
    asyncio.run(main())
    
