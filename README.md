# 🌤️ Tele-Name — Tự động cập nhật tên Telegram

Tele-Name là một **Telegram userbot** viết bằng Python (Pyrogram), tự động cập nhật **first name** trên Telegram với thông tin **thời tiết** và **đếm ngược** theo thời gian thực.

```
JinYan | 23°C 🌤️ | Còn 18d · 3,93%
```

## ✨ Tính năng

- 🌤️ **Thời tiết tự động** — OpenWeather / Open-Meteo / wttr.in (tự fallback khi API lỗi)
- ⏳ **Đếm ngược %** — giữa 2 mốc thời gian, bật/tắt linh hoạt
- 💬 **Điều khiển qua Telegram** — gõ lệnh text để đổi tên, bật/tắt tính năng, đổi vị trí
- 📱 **Multi-account** — quản lý nhiều tài khoản phụ từ tài khoản chính (`.acc`)
- 🕐 **Giờ yên lặng** — tự tắt cập nhật trong khoảng thời gian quy định
- 🔄 **Tự khởi động lại** — dùng `systemd` trên VPS, tự restart khi crash

## 📋 Bảng lệnh

| Lệnh | Chức năng |
|---|---|
| `.jy` | Mở bảng điều khiển (menu chính) |
| `.1` | Sub-menu đổi tên |
| `.name <tên>` | Đổi tên nhanh |
| `.2` | Sub-menu thời tiết |
| `.2 on/off` | Bật/tắt thời tiết |
| `.2 loc <lat>, <lon>` | Đổi vị trí thời tiết |
| `.3` | Sub-menu đếm thời gian |
| `.3 on/off` | Bật/tắt đếm |
| `.3 set <start>, <end>` | Đặt mốc (DD-MM-YYYY) |
| `.0` | Quay lại menu chính |
| `.done` | Đóng menu + xóa tin nhắn |
| `.ping` | Kiểm tra trạng thái bot |
| `.update` | Cập nhật tên ngay lập tức |
| `.acc` | Quản lý tài khoản phụ |
| `.acc add` | Thêm tài khoản phụ |
| `.acc on/off/del <số>` | Bật/tắt/xóa tài khoản phụ |

---

## 🔧 Yêu cầu

- **Python** 3.10+
- **Telegram API credentials** — lấy tại [https://my.telegram.org](https://my.telegram.org)
- **Session string** — tạo bằng `gen_session.py` (hướng dẫn bên dưới)

---

## 🖥️ Cài đặt trên máy tính (Windows / macOS / Linux)

### Bước 1 — Clone repo

```bash
git clone https://github.com/<username>/tele-name.git
cd tele-name
```

### Bước 2 — Cài dependencies

```bash
# (Khuyến nghị) Tạo virtual environment
python -m venv .venv

# Kích hoạt venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# Cài packages
pip install -r requirements.txt
```

### Bước 3 — Cấu hình .env

```bash
# Copy file mẫu
cp .env.example .env
```

Mở file `.env` và điền thông tin:

| Biến | Bắt buộc | Mô tả |
|---|---|---|
| `TELEGRAM_API_ID` | ✅ | API ID từ [my.telegram.org](https://my.telegram.org) |
| `TELEGRAM_API_HASH` | ✅ | API Hash từ [my.telegram.org](https://my.telegram.org) |
| `TELEGRAM_SESSION_STRING` | ✅ | Session string (xem Bước 4) |
| `OWM_API_KEY` | ❌ | API key OpenWeather (không có → dùng Open-Meteo miễn phí) |
| `BASE_NAME` | ❌ | Tên mặc định ban đầu |
| `CITY_LAT` / `CITY_LON` | ❌ | Toạ độ vị trí thời tiết |
| `INTERVAL_MIN` | ❌ | Chu kỳ cập nhật (phút, mặc định `20`) |
| `QUIET_HOURS` | ❌ | Giờ nghỉ (VD: `02:00-05:00`) |
| `OWNER_ID` | ❌ | Telegram user ID để giới hạn quyền (0 = chủ TK) |

### Bước 4 — Tạo Session String

> **Chỉ cần làm 1 lần.** Session string giúp bot đăng nhập mà không cần nhập OTP mỗi lần.

```bash
python gen_session.py
```

Chương trình sẽ hỏi **số điện thoại** → **mã OTP** → in ra session string.
Copy dòng session string và dán vào `TELEGRAM_SESSION_STRING` trong file `.env`.

### Bước 5 — Chạy bot

```bash
python telename.py
```

Bot sẽ chạy và tự động cập nhật tên Telegram theo chu kỳ. Gõ `.jy` trong **Saved Messages** để mở bảng điều khiển.

> **Lưu ý:** Nếu đóng terminal thì bot sẽ dừng. Muốn chạy nền trên máy cá nhân, dùng VPS (xem bên dưới).

---

## 🌐 Cài đặt trên VPS Ubuntu

### Bước 1 — Cập nhật hệ thống & cài Python

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install python3 python3-pip python3-venv git -y
```

### Bước 2 — Clone repo

```bash
cd ~
git clone https://github.com/<username>/tele-name.git telename
cd telename
```

### Bước 3 — Cài dependencies

```bash
pip3 install -r requirements.txt
```

Hoặc nếu muốn dùng **virtual environment** (khuyến nghị):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

> ⚠️ Nếu dùng venv, cần sửa `ExecStart` trong `telename.service` (xem Bước 5).

### Bước 4 — Cấu hình .env

```bash
cp .env.example .env
nano .env
```

Điền đầy đủ `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION_STRING` (đã tạo ở máy cá nhân hoặc chạy `python3 gen_session.py` trên VPS).

### Bước 5 — Cài đặt systemd service (chạy nền 24/7)

File `telename.service` đã có sẵn trong repo. Kiểm tra và chỉnh sửa nếu cần:

```bash
nano telename.service
```

Nội dung mặc định:

```ini
[Unit]
Description=Telename - Telegram Weather Name Updater
After=network.target

[Service]
User=root
WorkingDirectory=/root/telename
Environment=PYTHONUNBUFFERED=1

# Không dùng venv:
ExecStart=/usr/bin/python3 /root/telename/telename.py

# Nếu dùng venv, đổi thành:
# ExecStart=/root/telename/.venv/bin/python /root/telename/telename.py

Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

> ⚠️ Nếu clone vào thư mục khác (không phải `/root/telename`), sửa `WorkingDirectory` và `ExecStart` cho đúng đường dẫn.

**Deploy bằng script nhanh:**

```bash
chmod +x build.sh
./build.sh
```

**Hoặc deploy thủ công:**

```bash
# Copy service file
sudo cp telename.service /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload

# Bật service + tự khởi động khi reboot
sudo systemctl enable --now telename

# Xem log realtime
journalctl -u telename -f
```

### Các lệnh quản lý service hữu ích

```bash
# Xem trạng thái
sudo systemctl status telename

# Restart bot
sudo systemctl restart telename

# Dừng bot
sudo systemctl stop telename

# Xem log (50 dòng cuối)
journalctl -u telename -n 50

# Xem log realtime
journalctl -u telename -f
```

---

## 📁 Cấu trúc dự án

```
tele-name/
├── telename.py          # Code chính — updater + command handler
├── account_manager.py   # Quản lý multi-account (tài khoản phụ)
├── gen_session.py       # Tạo session string Pyrogram
├── .env.example         # File mẫu cấu hình (copy → .env)
├── .env                 # Credentials + cấu hình (KHÔNG push lên git)
├── settings.json        # Runtime settings (tự tạo, quản lý qua lệnh)
├── accounts.json        # Danh sách tài khoản phụ
├── accounts/            # Thư mục settings riêng từng tài khoản phụ
├── requirements.txt     # Python dependencies
├── telename.service     # Systemd service file cho VPS
├── build.sh             # Script deploy nhanh cho VPS
└── README.md            # Hướng dẫn này
```

---

## ⚠️ Lưu ý bảo mật

- **KHÔNG** commit file `.env` lên GitHub (đã có trong `.gitignore`)
- File `.env.example` là **file mẫu** không chứa thông tin nhạy cảm
- `TELEGRAM_SESSION_STRING` tương đương mật khẩu — **giữ bí mật tuyệt đối**
- Nếu lộ session string, vào [my.telegram.org](https://my.telegram.org) → **Terminate all sessions** ngay

---

## 📄 License

MIT © You
