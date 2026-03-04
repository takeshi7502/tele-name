#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jinyan Tele-Name — Update Telegram user first_name with live weather + countdown percent.
Interactive text-command controls via .info / .1 / .2 / .3. Pyrogram v2+ userbot.

Author: You (with ❤️)
License: MIT
"""

import os
import json
import time
import random
import logging
import requests
import asyncio
import re
import functools
from datetime import datetime, timezone, timedelta
from pathlib import Path

from pyrogram import Client, errors, filters, idle
from pyrogram.handlers import MessageHandler
from dotenv import load_dotenv

load_dotenv()

# ========= ENV (defaults — overridden by settings.json at runtime) =========
API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
SESSION_STRING = os.getenv("TELEGRAM_SESSION_STRING", "")

OWM_API_KEY = os.getenv("OWM_API_KEY", "").strip()
UNITS = os.getenv("UNITS", "metric").strip()
WEATHER_LANG = os.getenv("WEATHER_LANG", "vi").strip()

TZ_OFFSET_HOURS = int(os.getenv("TZ_OFFSET_HOURS", "7"))
INTERVAL_MIN = int(os.getenv("INTERVAL_MIN", "20"))
JITTER_MIN = int(os.getenv("JITTER_MIN", "5"))
QUIET_HOURS = os.getenv("QUIET_HOURS", "02:00-05:00")
DEFAULT_NAME = os.getenv("DEFAULT_NAME", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

# ========= Fix Pyrogram "Peer id invalid" bug (triệt để) =========
# Monkey-patch: Pyrogram's get_peer_type crashes on certain channel IDs.
# Return "channel" for any large negative ID instead of crashing.
import pyrogram.utils as _pyro_utils
_orig_get_peer_type = _pyro_utils.get_peer_type
def _safe_get_peer_type(peer_id):
    try:
        return _orig_get_peer_type(peer_id)
    except ValueError:
        return "channel"  # fallback — harmless
_pyro_utils.get_peer_type = _safe_get_peer_type

# Suppress any leftover asyncio "Task exception was never retrieved" from Pyrogram
def _asyncio_exception_handler(loop, context):
    exc = context.get("exception")
    if exc and ("Peer id invalid" in str(exc) or "ID not found" in str(exc)):
        return  # swallow silently
    loop.default_exception_handler(context)
asyncio.get_event_loop().set_exception_handler(_asyncio_exception_handler)

# ========= Settings Persistence =========
SETTINGS_FILE = Path(__file__).parent / "settings.json"

DEFAULT_SETTINGS = {
    "base_name": os.getenv("BASE_NAME", "Jinyan"),
    "weather_enabled": True,
    "weather_lat": os.getenv("CITY_LAT", "").strip(),
    "weather_lon": os.getenv("CITY_LON", "").strip(),
    "countdown_enabled": True,
    "countdown_start": os.getenv("PROGRESS_START_LOCAL", "2024-02-26 00:00:00"),
    "countdown_target": os.getenv("PROGRESS_TARGET_LOCAL", "2026-01-30 00:00:00"),
}


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            return {**DEFAULT_SETTINGS, **saved}
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)


def save_settings(s: dict):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Lỗi ghi settings: {e}")


SETTINGS = load_settings()
save_settings(SETTINGS)

# ========= State =========
LAST_SET = None
START_TIME = time.time()
APP: Client | None = None  # global ref for force_update

SESSION_TIMEOUT = 60  # seconds


async def force_update():
    """Immediately update Telegram name with current settings."""
    global LAST_SET
    if not APP:
        return
    try:
        target_name = build_name()
        await APP.update_profile(first_name=target_name, last_name="")
        LAST_SET = target_name
        logging.info(f"Force update tên: {target_name}")
    except errors.FloodWait as e:
        logging.warning(f"FloodWait {e.value}s")
    except Exception as e:
        logging.error(f"Lỗi force update: {e}")


# ========= Helpers =========
def now_local() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=TZ_OFFSET_HOURS)


def is_night(now_l: datetime) -> bool:
    return now_l.hour >= 19 or now_l.hour <= 5


def local_to_utc(dt_local_str: str) -> datetime:
    local_naive = datetime.strptime(dt_local_str, "%Y-%m-%d %H:%M:%S")
    return (local_naive - timedelta(hours=TZ_OFFSET_HOURS)).replace(tzinfo=timezone.utc)


def fmt_date(iso_str: str) -> str:
    """Convert stored 'YYYY-MM-DD HH:MM:SS' → display 'DD-MM-YYYY'"""
    try:
        return datetime.strptime(iso_str[:10], "%Y-%m-%d").strftime("%d-%m-%Y")
    except Exception:
        return iso_str[:10]


def parse_date_input(s: str) -> str:
    """Accept 'DD-MM-YYYY' or 'YYYY-MM-DD', return stored 'YYYY-MM-DD 00:00:00'."""
    s = s.strip()
    # Try DD-MM-YYYY
    try:
        return datetime.strptime(s, "%d-%m-%Y").strftime("%Y-%m-%d") + " 00:00:00"
    except ValueError:
        pass
    # Try YYYY-MM-DD
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d") + " 00:00:00"
    except ValueError:
        raise ValueError(f"Ngày không hợp lệ: {s}")


def in_quiet_hours(now_l: datetime) -> bool:
    if not QUIET_HOURS or "-" not in QUIET_HOURS:
        return False
    s, e = QUIET_HOURS.split("-", 1)
    try:
        sh, sm = map(int, s.split(":")); eh, em = map(int, e.split(":"))
    except Exception:
        return False
    start = now_l.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now_l.replace(hour=eh, minute=em, second=0, microsecond=0)
    if start <= end:
        return start <= now_l <= end
    return (now_l >= start) or (now_l <= end)


# ========= Emoji mapping =========
def emoji_from_owm_code(code: int, main: str, night: bool) -> str:
    if 200 <= code <= 232: return "⛈️"
    if 300 <= code <= 321: return "🌦️"
    if 500 <= code <= 504: return "🌧️"
    if code == 511:        return "🌨️"
    if 520 <= code <= 531: return "🌧️"
    if 600 <= code <= 602: return "🌨️"
    if 611 <= code <= 616: return "🌨️"
    if 620 <= code <= 622: return "🌨️"
    if 701 <= code <= 781: return "🌥️"
    if code == 800:        return "🌙" if night else "☀️"
    if code == 801:        return "🌙☁️" if night else "🌤️"
    if code == 802:        return "⛅"
    if code == 803:        return "🌥️"
    if code == 804:        return "☁️"
    fallback = {
        "Thunderstorm": "⛈️", "Drizzle": "🌦️", "Rain": "🌧️", "Snow": "🌨️",
        "Mist": "🌥️", "Smoke": "🌥️", "Haze": "🌥️", "Dust": "🌥️", "Fog": "🌥️",
        "Sand": "🌥️", "Ash": "🌥️", "Squall": "🌬️", "Tornado": "🌪️",
        "Clear": ("🌙" if night else "☀️"), "Clouds": "☁️",
    }
    return fallback.get(main, "🌡️")


WMO_EMOJI = {
    0: lambda n: "🌙" if n else "☀️",
    1: lambda n: "🌙" if n else "🌤️",
    2: lambda _: "⛅", 3: lambda _: "☁️",
    45: lambda _: "🌥️", 48: lambda _: "🌥️",
    51: lambda _: "🌦️", 53: lambda _: "🌦️", 55: lambda _: "🌧️",
    56: lambda _: "🌨️", 57: lambda _: "🌨️",
    61: lambda _: "🌦️", 63: lambda _: "🌧️", 65: lambda _: "🌧️",
    66: lambda _: "🌨️", 67: lambda _: "🌨️",
    71: lambda _: "🌨️", 73: lambda _: "🌨️", 75: lambda _: "🌨️", 77: lambda _: "🌨️",
    80: lambda _: "🌦️", 81: lambda _: "🌧️", 82: lambda _: "🌧️",
    85: lambda _: "🌨️", 86: lambda _: "🌨️",
    95: lambda _: "⛈️", 96: lambda _: "⛈️", 99: lambda _: "⛈️",
}


def emoji_from_wttr_code(code: int, night: bool) -> str:
    if code in (113,):         return "🌙" if night else "☀️"
    if code in (116,):         return "🌥️" if night else "🌤️"
    if code in (119, 122):     return "☁️"
    if code in (143, 248, 260): return "🌥️"
    if code in (176, 263, 266, 293, 296, 353, 356): return "🌦️"
    if code in (299, 302, 305, 308, 359): return "🌧️"
    if code in (179, 182, 185, 227, 230, 320, 323, 326, 329, 332, 335, 338, 368, 371, 374, 377): return "🌨️"
    if code in (200, 386, 389): return "⛈️"
    return "🌡️"


# ========= Weather fetch =========
def get_weather_openweather(now_l: datetime, lat: str, lon: str):
    if not OWM_API_KEY:
        return None
    try:
        url = "https://api.openweathermap.org/data/2.5/weather"
        params = {"appid": OWM_API_KEY, "units": UNITS, "lang": WEATHER_LANG[:2].lower()}
        if lat and lon:
            params.update({"lat": lat, "lon": lon})
        else:
            params.update({"q": os.getenv("CITY_QUERY", "Do Luong, Nghe An, VN")})
        r = requests.get(url, params=params, timeout=12)
        r.raise_for_status()
        j = r.json()
        weather = j.get("weather", [{}])[0]
        main = weather.get("main", "")
        code = weather.get("id", 0) or 0
        temp = j.get("main", {}).get("temp")
        temp_c = temp if UNITS == "metric" else (temp - 32) * 5 / 9 if temp is not None else None
        emoji = emoji_from_owm_code(int(code), main, night=is_night(now_l))
        return (float(temp_c) if temp_c is not None else None, emoji)
    except Exception as e:
        logging.warning(f"OpenWeather fail: {e}")
        return None


def get_weather_openmeteo(now_l: datetime, lat: str, lon: str):
    if not lat or not lon:
        return None
    try:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {"latitude": lat, "longitude": lon, "current_weather": "true"}
        r = requests.get(url, params=params, timeout=12)
        r.raise_for_status()
        cw = r.json().get("current_weather", {})
        temp_c = cw.get("temperature")
        wmo_code = int(cw.get("weathercode", 0))
        night = is_night(now_l)
        emoji_fn = WMO_EMOJI.get(wmo_code, lambda _: "🌡️")
        emoji = emoji_fn(night)
        return (float(temp_c) if temp_c is not None else None, emoji)
    except Exception as e:
        logging.warning(f"Open-Meteo fail: {e}")
        return None


def get_weather_wttr(now_l: datetime, lat: str, lon: str):
    try:
        place = f"{lat},{lon}" if (lat and lon) else os.getenv("CITY_QUERY", "Do Luong, Nghe An, VN")
        url = f"https://wttr.in/{place}"
        r = requests.get(url, params={"format": "j1"}, timeout=12, headers={"User-Agent": "curl"})
        r.raise_for_status()
        cur = r.json()["current_condition"][0]
        temp_c = float(cur["temp_C"])
        code = int(cur["weatherCode"])
        return temp_c, emoji_from_wttr_code(code, night=is_night(now_l))
    except Exception as e:
        logging.warning(f"wttr.in fail: {e}")
        return None


def get_weather(now_l: datetime):
    lat = SETTINGS.get("weather_lat", "")
    lon = SETTINGS.get("weather_lon", "")
    return (
        get_weather_openweather(now_l, lat, lon)
        or get_weather_openmeteo(now_l, lat, lon)
        or get_weather_wttr(now_l, lat, lon)
    )


# ========= Name formatting =========
def days_remaining(now_l: datetime, target_utc: datetime) -> int:
    target_l = target_utc + timedelta(hours=TZ_OFFSET_HOURS)
    return max(0, int((target_l - now_l).total_seconds() // 86400))


def progress_percent(now_l: datetime, start_utc: datetime, target_utc: datetime) -> float:
    start_l = start_utc + timedelta(hours=TZ_OFFSET_HOURS)
    target_l = target_utc + timedelta(hours=TZ_OFFSET_HOURS)
    total = (target_l - start_l).total_seconds()
    if total <= 0:
        return 100.0
    pct = 100.0 * (now_l - start_l).total_seconds() / total
    return max(0.0, min(100.0, pct))


def fmt_pct(pct: float) -> str:
    return f"{pct:.2f}".replace(".", ",")


def build_name() -> str:
    base = SETTINGS.get("base_name", "Jinyan")
    parts = [base]
    now_l = now_local()

    if SETTINGS.get("weather_enabled"):
        w = get_weather(now_l)
        if w:
            temp_c, emoji = w
            t_str = f"{int(round(temp_c))}°C" if temp_c is not None else "?"
            parts.append(f"{t_str} {emoji}")

    if SETTINGS.get("countdown_enabled"):
        try:
            s_utc = local_to_utc(SETTINGS["countdown_start"])
            t_utc = local_to_utc(SETTINGS["countdown_target"])
            d = days_remaining(now_l, t_utc)
            p = progress_percent(now_l, s_utc, t_utc)
            parts.append(f"Còn {d}d · {fmt_pct(p)}%")
        except Exception as e:
            logging.warning(f"Countdown error: {e}")

    name = " | ".join(parts)
    return name[:64] if len(name) > 64 else name


# ========= Menu text builders =========
def build_main_menu() -> str:
    s = SETTINGS
    w_status = "✅ BẬT" if s.get("weather_enabled") else "❌ TẮT"
    c_status = "✅ BẬT" if s.get("countdown_enabled") else "❌ TẮT"
    lat = s.get("weather_lat", ""); lon = s.get("weather_lon", "")
    loc = f"({get_location_name(lat, lon)})" if lat and lon else "(chưa đặt)"
    cs = s.get("countdown_start", "?")[:10]
    ct = s.get("countdown_target", "?")[:10]

    current = LAST_SET or build_name()
    cs_d = fmt_date(cs + "-01") if len(cs) == 7 else fmt_date(cs + " 00:00:00") if len(cs) == 10 else fmt_date(s.get("countdown_start", "?"))
    ct_d = fmt_date(ct + "-01") if len(ct) == 7 else fmt_date(ct + " 00:00:00") if len(ct) == 10 else fmt_date(s.get("countdown_target", "?"))
    return (
        f"Tên >> **{current}**\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"**1.** 📝 Tên: `{s.get('base_name', 'JinYan')}`\n"
        f"**2.** 🌤️ Thời tiết: {w_status} {loc}\n"
        f"**3.** ⏳ Đếm: {c_status} ({cs_d} → {ct_d})\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Gõ `.1` `.2` `.3` để chỉnh | `.done` để đóng"
    )


def build_name_menu() -> str:
    return (
        f"📝 **Đổi tên**\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Tên hiện tại: `{SETTINGS.get('base_name', 'Jinyan')}`\n\n"
        f"👉 Gõ: `.name <tên mới>`\n"
        f"VD: `.name Takeshi`\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Gõ `.0` để quay lại"
    )

@functools.lru_cache(maxsize=10)
def get_location_name(lat: str, lon: str) -> str:
    if not lat or not lon:
        return "_chưa đặt_"
    try:
        url = f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat={lat}&lon={lon}&zoom=10"
        r = requests.get(url, headers={"User-Agent": "TelenameBot/1.0"}, timeout=5)
        if r.status_code == 200:
            name = r.json().get("name") or r.json().get("display_name")
            if name:
                return f"{name} (`{lat}, {lon}`)"
    except Exception as e:
        logging.warning(f"Reverse geocode fail: {e}")
    return f"`{lat}, {lon}`"


def build_weather_menu() -> str:
    s = SETTINGS
    enabled = s.get("weather_enabled", True)
    status = "✅ BẬT" if enabled else "❌ TẮT"
    lat = s.get("weather_lat", ""); lon = s.get("weather_lon", "")
    loc = get_location_name(lat, lon)
    toggle = "`.2 off`" if enabled else "`.2 on`"

    return (
        f"🌤️ **Thời tiết**\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Trạng thái: {status}\n"
        f"Vị trí: {loc}\n\n"
        f"👉 {toggle} — {'Tắt' if enabled else 'Bật'} thời tiết\n"
        f"👉 `.2 loc <lat>, <lon>` — Đổi vị trí\n"
        f"VD: `.2 loc 18.989, 105.286`\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Gõ `.0` để quay lại"
    )


def build_countdown_menu() -> str:
    s = SETTINGS
    enabled = s.get("countdown_enabled", True)
    status = "✅ BẬT" if enabled else "❌ TẮT"
    cs = fmt_date(s.get("countdown_start", "?"))
    ct = fmt_date(s.get("countdown_target", "?"))
    toggle = "`.3 off`" if enabled else "`.3 on`"

    return (
        f"⏳ **Đếm thời gian**\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Trạng thái: {status}\n"
        f"Từ: `{cs}`\n"
        f"Đến: `{ct}`\n\n"
        f"👉 {toggle} — {'Tắt' if enabled else 'Bật'} đếm\n"
        f"👉 `.3 set <start>, <end>` — Đặt thời gian\n"
        f"VD: `.3 set 26-02-2024, 30-01-2026`\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"Gõ `.0` để quay lại"
    )


# ========= Session (same pattern as .ping) =========
_menu_msg: dict[int, object] = {}   # chat_id → Message
_expire_task: dict[int, object] = {}  # chat_id → Task


def _schedule_delete(chat_id: int):
    """Schedule menu auto-delete after SESSION_TIMEOUT. Same pattern as .ping."""
    # Cancel old timer
    old = _expire_task.pop(chat_id, None)
    if old and not old.done():
        old.cancel()

    msg = _menu_msg.get(chat_id)
    if not msg:
        return

    async def _auto_del():
        await asyncio.sleep(SESSION_TIMEOUT)
        try:
            await msg.delete()
        except Exception:
            pass
        _menu_msg.pop(chat_id, None)
        _expire_task.pop(chat_id, None)

    _expire_task[chat_id] = asyncio.create_task(_auto_del())


async def _delete_menu_now(chat_id: int):
    """Delete menu immediately (.done). Same as .ping's sent.delete()."""
    # Cancel timer
    old = _expire_task.pop(chat_id, None)
    if old and not old.done():
        old.cancel()
    # Delete msg
    msg = _menu_msg.pop(chat_id, None)
    if msg:
        try:
            await msg.delete()
        except Exception:
            pass


# ========= Smart reply =========
async def smart_reply(client: Client, message, text: str):
    """Edit the menu message (or send new). Delete user command. Reset timer."""
    chat_id = message.chat.id

    try:
        await message.delete()
    except Exception:
        pass

    msg = _menu_msg.get(chat_id)
    if msg:
        try:
            await msg.edit_text(text)
            _schedule_delete(chat_id)
            return
        except Exception:
            pass  # message gone, send new

    sent = await client.send_message(chat_id, text)
    _menu_msg[chat_id] = sent
    _schedule_delete(chat_id)


# ========= Command helpers =========
def is_authorized(uid: int) -> bool:
    return uid == OWNER_ID if OWNER_ID > 0 else True


# ========= Command handlers =========

async def cmd_info(client: Client, message):
    """  .jy / .jinyan — open main menu  """
    if not is_authorized(message.from_user.id):
        return
    chat_id = message.chat.id

    # Delete old menu first
    await _delete_menu_now(chat_id)

    try:
        await message.delete()
    except Exception:
        pass

    sent = await client.send_message(chat_id, build_main_menu())
    _menu_msg[chat_id] = sent
    _schedule_delete(chat_id)


def format_uptime(seconds: int) -> str:
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    mins = (seconds % 3600) // 60
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


async def cmd_ping(client: Client, message):
    """  .ping — quick status check, auto-delete after 30s  """
    if not is_authorized(message.from_user.id):
        return
    try:
        await message.delete()
    except Exception:
        pass

    current = LAST_SET or build_name()
    up = format_uptime(int(time.time() - START_TIME))
    sent = await client.send_message(
        message.chat.id,
        f"🏓 **Pong!**\n"
        f"📛 `{current}`\n"
        f"⏱️ Uptime: `{up}`"
    )

    # Auto-delete after 30s
    async def _del():
        await asyncio.sleep(30)
        try:
            await sent.delete()
        except Exception:
            pass
    asyncio.create_task(_del())


async def cmd_back(client: Client, message):
    """  .0 — back to main menu  """
    if not is_authorized(message.from_user.id):
        return
    await smart_reply(client, message, build_main_menu())


async def cmd_name_menu(client: Client, message):
    """  .1 — name sub-menu  """
    if not is_authorized(message.from_user.id):
        return
    await smart_reply(client, message, build_name_menu())


async def cmd_name_set(client: Client, message):
    """  .name <new_name> — change name  """
    if not is_authorized(message.from_user.id):
        return

    new_name = message.text.split(maxsplit=1)
    if len(new_name) < 2 or not new_name[1].strip():
        await smart_reply(client, message, "⚠️ Thiếu tên.\nGõ: `.name <tên mới>`")
        return

    name = new_name[1].strip()
    if len(name) > 30:
        await smart_reply(client, message, "⚠️ Tên quá dài (tối đa 30 ký tự).")
        return

    SETTINGS["base_name"] = name
    save_settings(SETTINGS)
    await force_update()

    await smart_reply(client, message,
        f"✅ Đã đổi tên: `{name}`\n\n"
        + build_main_menu()
    )


async def cmd_weather_menu(client: Client, message):
    """  .2 — weather sub-menu  |  .2 on/off  |  .2 loc lat,lon  """
    if not is_authorized(message.from_user.id):
        return

    parts = message.text.strip().split(maxsplit=2)
    # just ".2" → show sub-menu
    if len(parts) == 1:
        await smart_reply(client, message, build_weather_menu())
        return

    sub = parts[1].lower()

    if sub == "on":
        SETTINGS["weather_enabled"] = True
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã **bật** thời tiết\n\n" + build_weather_menu()
        )

    elif sub == "off":
        SETTINGS["weather_enabled"] = False
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã **tắt** thời tiết\n\n" + build_weather_menu()
        )

    elif sub == "loc":
        if len(parts) < 3:
            await smart_reply(client, message, "⚠️ Thiếu tọa độ.\nGõ: `.2 loc <lat>, <lon>`")
            return
        coords = re.split(r"[,\s]+", parts[2].strip())
        if len(coords) < 2:
            await smart_reply(client, message, "⚠️ Sai format.\nGõ: `.2 loc 18.989, 105.286`")
            return
        try:
            lat = float(coords[0]); lon = float(coords[1])
        except ValueError:
            await smart_reply(client, message, "⚠️ Tọa độ không hợp lệ.")
            return

        SETTINGS["weather_lat"] = str(lat)
        SETTINGS["weather_lon"] = str(lon)
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã đổi vị trí: `{lat}, {lon}`\n\n" + build_weather_menu()
        )
    else:
        await smart_reply(client, message, build_weather_menu())


async def cmd_countdown_menu(client: Client, message):
    """  .3 — countdown sub-menu  |  .3 on/off  |  .3 set start, end  """
    if not is_authorized(message.from_user.id):
        return

    parts = message.text.strip().split(maxsplit=2)
    if len(parts) == 1:
        await smart_reply(client, message, build_countdown_menu())
        return

    sub = parts[1].lower()

    if sub == "on":
        SETTINGS["countdown_enabled"] = True
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã **bật** đếm thời gian\n\n" + build_countdown_menu()
        )

    elif sub == "off":
        SETTINGS["countdown_enabled"] = False
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã **tắt** đếm thời gian\n\n" + build_countdown_menu()
        )

    elif sub == "set":
        if len(parts) < 3:
            await smart_reply(client, message, "⚠️ Thiếu ngày.\nGõ: `.3 set 2024-02-26, 2026-01-30`")
            return
        dates = re.split(r"[,]\s*", parts[2].strip())
        if len(dates) < 2:
            await smart_reply(client, message, "⚠️ Sai format.\nGõ: `.3 set 2024-02-26, 2026-01-30`")
            return

        try:
            start_str = parse_date_input(dates[0])
            end_str = parse_date_input(dates[1])
        except ValueError as ex:
            await smart_reply(client, message, f"⚠️ {ex}\nFormat: `DD-MM-YYYY`\nVD: `.3 set 26-02-2024, 30-01-2026`")
            return

        SETTINGS["countdown_start"] = start_str
        SETTINGS["countdown_target"] = end_str
        save_settings(SETTINGS)
        await force_update()
        await smart_reply(client, message,
            f"✅ Đã đặt: `{fmt_date(start_str)}` → `{fmt_date(end_str)}`\n\n"
            + build_countdown_menu()
        )
    else:
        await smart_reply(client, message, build_countdown_menu())


# ========= .done command =========
async def cmd_done(client: Client, message):
    """  .done — close session and delete menu message  """
    if not is_authorized(message.from_user.id):
        return
    chat_id = message.chat.id
    try:
        await message.delete()
    except Exception:
        pass
    await _delete_menu_now(chat_id)


# ========= Updater task =========
async def updater(app: Client):
    global LAST_SET
    while True:
        now_l = now_local()
        if in_quiet_hours(now_l):
            logging.info("Trong khung giờ yên lặng – bỏ qua.")
        else:
            target_name = build_name()
            if target_name != LAST_SET:
                try:
                    await app.update_profile(first_name=target_name, last_name="")
                    LAST_SET = target_name
                    logging.info(f"Đã cập nhật tên: {target_name}")
                except errors.FloodWait as e:
                    logging.warning(f"FloodWait {e.value}s")
                    await asyncio.sleep(e.value + 5)
                except Exception as e:
                    logging.error(f"Lỗi update_profile: {e}")

        sleep_min = INTERVAL_MIN + max(0, random.randint(0, JITTER_MIN))
        await asyncio.sleep(sleep_min * 60)


async def restore_name(app: Client):
    restore = DEFAULT_NAME or SETTINGS.get("base_name", "")
    if restore:
        try:
            await app.update_profile(first_name=restore, last_name="")
        except Exception:
            pass


# ========= .update command =========
async def cmd_update(client: Client, message):
    """  .update — force update name immediately  """
    if not is_authorized(message.from_user.id):
        return
    await force_update()
    await smart_reply(client, message,
        f"✅ Đã cập nhật tên ngay!\n\n" + build_main_menu()
    )


# ========= Multi-account commands (owner only) =========
MANAGER = None  # set in main()


async def cmd_acc(client: Client, message):
    """  .acc — show / manage sub-accounts  """
    if not is_authorized(message.from_user.id):
        return
    parts = message.text.strip().split()

    # .acc (no args) — show list
    if len(parts) == 1:
        try: await message.delete()
        except Exception: pass
        sent = await client.send_message(message.chat.id, MANAGER.get_list())
        async def _del():
            await asyncio.sleep(SESSION_TIMEOUT)
            try: await sent.delete()
            except Exception: pass
        asyncio.create_task(_del())
        return

    sub = parts[1].lower()

    # .acc add — start interactive add flow
    if sub == "add":
        try: await message.delete()
        except Exception: pass
        MANAGER.start_add(message.chat.id)
        sent = await client.send_message(message.chat.id,
            "📱 **Thêm tài khoản mới**\n━━━━━━━━━━━━━━━━━━━\n"
            "Nhập số điện thoại (VD: `+84912345678`):\n\n"
            "Gõ `.cancel` để hủy")
        # Store msg ref so add flow can edit it
        st = MANAGER._add_state.get(message.chat.id)
        if st:
            st["msg"] = sent
        return

    # .acc del/off/on <id>
    if len(parts) < 3:
        await smart_reply(client, message, "⚠️ Thiếu số.\nVD: `.acc del 1`")
        return
    try:
        acc_id = int(parts[2])
    except ValueError:
        await smart_reply(client, message, "⚠️ Số không hợp lệ.")
        return
    if not MANAGER.find_account(acc_id):
        await smart_reply(client, message, f"⚠️ Không tìm thấy acc #{acc_id}")
        return

    if sub == "del":
        await MANAGER.remove(acc_id)
        await smart_reply(client, message, f"✅ Đã xóa acc #{acc_id}")
    elif sub == "off":
        await MANAGER.toggle(acc_id, False)
        await smart_reply(client, message, f"⏸️ Đã tắt acc #{acc_id}")
    elif sub == "on":
        await MANAGER.toggle(acc_id, True)
        await smart_reply(client, message, f"✅ Đã bật acc #{acc_id}")
    else:
        await smart_reply(client, message, "❓ Lệnh: `.acc add/del/off/on`")


async def cmd_acc_input(client: Client, message):
    """Catch-all handler for add-account interactive flow."""
    if not is_authorized(message.from_user.id):
        return
    if MANAGER and MANAGER.is_adding(message.chat.id):
        await MANAGER.handle_add_input(client, message)


# ========= Main =========
async def main():
    global APP, MANAGER
    if not (API_ID and API_HASH and SESSION_STRING):
        raise SystemExit("Thiếu TELEGRAM_API_ID/TELEGRAM_API_HASH/TELEGRAM_SESSION_STRING")

    # Late import to avoid circular dependency
    from account_manager import AccountManager

    app = Client("weather", api_id=API_ID, api_hash=API_HASH, session_string=SESSION_STRING)
    APP = app
    await app.start()
    me = await app.get_me()
    logging.info(f"Đăng nhập: @{me.username or me.id}")

    # Determine ownership filter
    if OWNER_ID > 0:
        own = filters.user(OWNER_ID)
    else:
        own = filters.me

    # Register handlers (order matters — most specific first)
    app.add_handler(MessageHandler(cmd_acc,
        own & filters.regex(re.compile(r"^\.acc(?:\s|$)", re.I))))
    app.add_handler(MessageHandler(cmd_info,
        own & filters.regex(re.compile(r"^\.(?:jinyan|jy)$", re.I))))
    app.add_handler(MessageHandler(cmd_ping,
        own & filters.regex(re.compile(r"^\.ping$", re.I))))
    app.add_handler(MessageHandler(cmd_back,
        own & filters.regex(re.compile(r"^\.0$", re.I))))
    app.add_handler(MessageHandler(cmd_name_menu,
        own & filters.regex(re.compile(r"^\.1$", re.I))))
    app.add_handler(MessageHandler(cmd_name_set,
        own & filters.regex(re.compile(r"^\.name\s", re.I))))
    app.add_handler(MessageHandler(cmd_weather_menu,
        own & filters.regex(re.compile(r"^\.2(?:\s|$)", re.I))))
    app.add_handler(MessageHandler(cmd_countdown_menu,
        own & filters.regex(re.compile(r"^\.3(?:\s|$)", re.I))))
    app.add_handler(MessageHandler(cmd_update,
        own & filters.regex(re.compile(r"^\.update$", re.I))))
    app.add_handler(MessageHandler(cmd_done,
        own & filters.regex(re.compile(r"^\.done$", re.I))))

    # .cancel handler — chặn riêng vì catch-all filter lọc bỏ dấu chấm
    async def cmd_cancel(client, message):
        if MANAGER and MANAGER.is_adding(message.chat.id):
            await MANAGER.handle_add_input(client, message)
    app.add_handler(MessageHandler(cmd_cancel,
        own & filters.regex(re.compile(r"^\.cancel$", re.I))))

    # Catch-all for add-account flow (must be LAST — group=1 so it doesn't block others)
    app.add_handler(MessageHandler(cmd_acc_input,
        own & filters.text & ~filters.regex(re.compile(r"^\.", re.I))), group=1)

    # Start multi-account manager
    base_dir = Path(__file__).parent
    MANAGER = AccountManager(API_ID, API_HASH, base_dir)
    await MANAGER.start_all()

    asyncio.create_task(updater(app))
    n_sub = len(MANAGER.runners)
    logging.info(f"Bot sẵn sàng! Gõ .jy để mở bảng điều khiển. ({n_sub} sub-acc)")

    await idle()
    await MANAGER.stop_all()
    await restore_name(app)
    await app.stop()


if __name__ == "__main__":
    asyncio.run(main())
