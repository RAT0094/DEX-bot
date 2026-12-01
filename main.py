import os
import hmac
import hashlib
import httpx
import asyncio
from fastapi import FastAPI, Header, HTTPException, Body
from typing import List, Dict, Optional
from pydantic import BaseModel

# --- 1. CONFIGURATION & ENVIRONMENT ---
# مقدار BOT_TOKEN باید حتماً در بخش Variables در Railway ست شده باشد
BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("❌ Error: BOT_TOKEN not found in Environment Variables! Please add it in Railway.")

ADMIN_ID = 8163337709
PORT = 8080  # طبق درخواست تو روی 8080 ست شد

app = FastAPI(title="DEX Cloud MiniApp Backend")

# --- 2. DATA MODELS & IN-MEMORY STORAGE ---
api_keys_pool = {
    "avalai": {"keys": [], "current_index": 0},
    "gapapi": {"keys": [], "current_index": 0}
}
user_limits: Dict[int, int] = {} 
admin_settings = {"status": "active"}

class ChatRequest(BaseModel):
    prompt: str
    init_data: str

class TokenUpdate(BaseModel):
    provider: str
    keys: List[str]

# --- 3. SECURITY ENGINE ---

async def verify_telegram_user(init_data: str) -> int:
    """
    بررسی امضای دیجیتال تلگرام برای جلوگیری از جعل هویت.
    """
    try:
        # جدا کردن پارامترها از رشته init_data
        data_parts = dict(item.split('=') for item in init_data.split('&') if '=' in item)
        if 'hash' not in data_parts:
            raise ValueError("No hash found in init_data")
            
        hash_received = data_parts.pop('hash')
        
        # ساخت رشته برای تایید امضا
        data_check_string = "\n".join([f"{k}={v}" for k, v in sorted(data_parts.items())])
        
        # محاسبه هش با استفاده از BOT_TOKEN
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

        if expected_hash != hash_received:
            raise HTTPException(status_code=403, detail="❌ Security Violation: Invalid Signature")
        
        return int(data_parts['id'])
    except Exception as e:
        raise HTTPException(status_code=403, detail=f"❌ Security Error: {str(e)}")

# --- 4. SMART API GATEWAY ---

class SmartGateway:
    async def get_key(self, provider: str) -> str:
        pool = api_keys_pool.get(provider)
        if not pool or not pool["keys"]:
            raise HTTPException(status_code=503, detail=f"No keys available for {provider}")

        for _ in range(len(pool["keys"])):
            idx = pool["current_index"]
            key = pool["keys"][idx]
            pool["current_index"] = (idx + 1) % len(pool["keys"])
            return key
        
        raise HTTPException(status_code=503, detail="All keys in pool exhausted!")

gateway = SmartGateway()

# --- 5. CORE ROUTES ---

@app.post("/v1/chat")
async def chat_endpoint(req: ChatRequest):
    user_id = await verify_telegram_user(req.init_data)
    
    # مدیریت لیمیت کاربر
    if user_limits.get(user_id, 100) <= 0:
        raise HTTPException(status_code=429, detail="❌ User limit reached!")

    try:
        # تلاش اول با Avalai
        key = await gateway.get_key("avalai")
        # در اینجا درخواست واقعی به API ارسال می‌شود (مثال شده)
        user_limits[user_id] -= 1
        return {"status": "success", "data": f"AI Response from Avalai using {key}", "usage": user_limits[user_id]}
    except:
        # اگر اولی شکست خورد، سراغ GapAPI می‌رود
        key = await gateway.get_key("gapapi")
        user_limits[user_id] -= 1
        return {"status": "success", "data": f"AI Response from GapAPI using {key}", "usage": user_limits[user_id]}

@app.post("/v1/image")
async def generate_image(req: ChatRequest):
    user_id = await verify_telegram_user(req.init_data)
    return {"status": "success", "image_url": "https://example.com/generated.png"}

@app.get("/v1/manhwa/{chapter_id}")
async def get_manhwa(chapter_id: str, init_data: str = Header(...)):
    await verify_telegram_user(init_data)
    return {"status": "success", "pages": ["url_page_1", "url_page_2"]}

# --- 6. ADMIN PANEL ---

@app.get("/admin/dashboard")
async def admin_dashboard(admin_id: int):
    if admin_id != ADMIN_ID:
        raise HTTPException(status_code=403, detail="🚫 Access Denied!")
    return {
        "system_status": admin_settings,
        "api_pool_status": api_keys_pool,
        "active_users_count": len(user_limits)
    }

@app.post("/admin/set-tokens")
async def set_tokens(admin_id: int, update: TokenUpdate):
    if admin_id != ADMIN_ID:
        raise HTTPException(status_code=403, detail="🚫 Access Denied!")
    
    if update.provider in api_keys_pool:
        api_keys_pool[update.provider]["keys"] = update.keys
        api_keys_pool[update.provider]["current_index"] = 0
        return {"message": f"✅ Updated {update.provider} keys."}
    raise HTTPException(status_code=404, detail="Provider not found")

@app.post("/admin/set-user-limit")
async def set_user_limit(admin_id: int, user_id: int, limit: int):
    if admin_id != ADMIN_ID:
        raise HTTPException(status_code=403, detail="🚫 Access Denied!")
    user_limits[user_id] = limit
    return {"message": f"✅ User {user_id} limit set to {limit}"}

# --- 7. RUN SERVER ---

if __name__ == "__main__":
    import uvicorn
    print(f"🚀 DEX Cloud Server starting on port {PORT}...")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
    
