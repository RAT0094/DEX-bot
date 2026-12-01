import os
import hmac
import hashlib
import time
import httpx
from fastapi import FastAPI, Header, HTTPException, Depends, Body
from typing import List, Dict, Optional
from pydantic import BaseModel

# --- 1. CONFIGURATION & ENVIRONMENT ---
# این توکن از بخش Variables در Railway خوانده می‌شود
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8163337709

if not BOT_TOKEN:
    raise RuntimeError("❌ Error: BOT_TOKEN not found in Environment Variables!")

app = FastAPI(title="DEX Cloud MiniApp Backend")

# --- 2. DATA MODELS & IN-MEMORY STORAGE ---
# در محیط Railway، اگر از Redis استفاده نکنی، این‌ها با ری‌استارت شدن پاک می‌شوند.
# برای پروژه‌های بزرگ، حتماً این‌ها را به PostgreSQL یا Redis وصل کن.
api_keys_pool = {
    "avalai": {"keys": [], "current_index": 0},
    "gapapi": {"keys": [], "current_index": 0}
}
user_limits: Dict[int, int] = {}  # {user_id: remaining_requests}
admin_settings = {"status": "active"}

class ChatRequest(BaseModel):
    prompt: str
    init_data: str

class TokenUpdate(BaseModel):
    provider: str
    keys: List[str]

# --- 3. SECURITY ENGINE (The Gatekeeper) ---

async def verify_telegram_user(init_data: str) -> int:
    """
    بررسی امضای دیجیتال تلگرام برای جلوگیری از جعل هویت.
    این بخش امنیت Mini App تو را تضمین می‌کند.
    """
    try:
        # پارس کردن داده‌های ارسالی از تلگرام (به صورت ساده شده برای مثال)
        # در واقع باید از query string یا پارامترها اطلاعات را جدا کنی
        # اینجا فرض می‌کنیم init_data فرمت استاندارد تلگرام را دارد
        data_parts = dict(item.split('=') for item in init_data.split('&'))
        hash_received = data_parts.pop('hash')
        
        # مرتب‌سازی کلیدها برای ساخت رشته امضا
        data_check_string = "\n".join([f"{k}={v}" for k, v in sorted(data_parts.items())])
        
        # محاسبه هش با استفاده از BOT_TOKEN
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

        if expected_hash != hash_received:
            raise HTTPException(status_code=403, detail="❌ Security Violation: Invalid Signature")
        
        return int(data_parts['id']) # بازگرداندن User ID
    except Exception as e:
        raise HTTPException(status_code=403, detail=f"❌ Security Error: {str(e)}")

# --- 4. SMART API GATEWAY (The Rotator) ---

class SmartGateway:
    async def get_key(self, provider: str) -> str:
        pool = api_keys_pool.get(provider)
        if not pool or not pool["keys"]:
            raise HTTPException(status_code=503, detail=f"No keys available for {provider}")

        # تلاش برای گرفتن کلید (حداکثر به تعداد کلیدهای موجود)
        for _ in range(len(pool["keys"])):
            idx = pool["current_index"]
            key = pool["keys"][idx]
            
            # اینجا می‌توانی یک تست سریع انجام دهی، اما برای سرعت بالا، 
            # ما فرض می‌کنیم اگر با خطا مواجه شدیم، در مرحله بعد ایندکس را عوض می‌کنیم.
            pool["current_index"] = (idx + 1) % len(pool["keys"])
            return key
        
        raise HTTPException(status_code=503, detail="All keys in pool exhausted!")

gateway = SmartGateway()

# --- 5. CORE ROUTES (Chat, Image, Manhwa) ---

@app.post("/v1/chat")
async def chat_endpoint(req: ChatRequest):
    user_id = await verify_telegram_user(req.init_data)
    
    # Check User Limit
    if user_limits.get(user_id, 100) <= 0: # پیش‌فرض ۱۰۰ درخواست
        raise HTTPException(status_code=429, detail="❌ User limit reached! Upgrade your plan.")

    # Attempt AI with Avalai first, then GapAPI
    try:
        key = await gateway.get_key("avalai")
        # در اینجا درخواست httpx به سمت avalai زده می‌شود
        # response = await httpx.post("https://api.avalai.ir/v1/chat/completions", ...)
        user_limits[user_id] -= 1
        return {"status": "success", "data": "AI Response from Avalai", "usage": user_limits[user_id]}
    except:
        key = await gateway.get_key("gapapi")
        # response = await httpx.post("https://api.gapapi.com/v1/chat/completions", ...)
        user_limits[user_id] -= 1
        return {"status": "success", "data": "AI Response from GapAPI", "usage": user_limits[user_id]}

@app.post("/v1/image")
async def generate_image(req: ChatRequest):
    # مشابه چت، اما با Endpointهای تولید تصویر
    user_id = await verify_telegram_user(req.init_data)
    return {"status": "success", "image_url": "https://example.com/generated.png"}

@app.get("/v1/manhwa/{chapter_id}")
async def get_manhwa(chapter_id: str, init_data: str = Header(...)):
    # بخش مانهوا (سرویس فایل یا لینک تصاویر)
    await verify_telegram_user(init_data)
    return {"status": "success", "pages": ["url1", "url2"]}

# --- 6. ADMIN PANEL (The Control Tower) ---

@app.get("/admin/dashboard")
async def admin_dashboard(admin_id: int):
    if admin_id != ADMIN_ID:
        raise HTTPException(status_code=403, detail="🚫 Access Denied: You are not the boss here!")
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
        return {"message": f"✅ Successfully updated {update.provider} keys."}
    else:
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
    # Railway معمولاً روی پورت 8080 یا پورت تعیین شده در ENV کار می‌کند
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
      
