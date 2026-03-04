"""Generate a new Pyrogram session string."""
from pyrogram import Client
import os
from dotenv import load_dotenv

load_dotenv()

api_id = int(os.getenv("TELEGRAM_API_ID", "0"))
api_hash = os.getenv("TELEGRAM_API_HASH", "")

with Client("gen_session", api_id=api_id, api_hash=api_hash, in_memory=True) as app:
    print("\n\n=== SESSION STRING ===")
    print(app.export_session_string())
    print("=== COPY DÒNG TRÊN VÀO .env ===\n")
