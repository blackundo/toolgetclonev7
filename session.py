from telethon.sync import TelegramClient
from telethon.sessions import StringSession

# Nhập API ID và API HASH bạn lấy ở https://my.telegram.org/apps
API_ID = int(input("Nhập TG_API_ID: ").strip())
API_HASH = input("Nhập TG_API_HASH: ").strip()

with TelegramClient(StringSession(), API_ID, API_HASH) as client:
    print("Đang đăng nhập...")
    print(">> StringSession của bạn:")
    print(client.session.save())
    print("\nHãy copy chuỗi trên và dán vào TG_SESSION trong file .env")
