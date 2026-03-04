#!/usr/bin/env python3
"""Multi-account manager for Tele-Name."""

import json, time, asyncio, logging, random, re, shutil
from pathlib import Path
from pyrogram import Client, errors, filters
from pyrogram.handlers import MessageHandler

# Late-imported from telename to avoid circular imports
_tele = None

def _import_tele():
    global _tele
    if _tele is None:
        import telename as _t
        _tele = _t
    return _tele


DEFAULT_ACC_SETTINGS = {
    "base_name": "User",
    "weather_enabled": True,
    "weather_lat": "",
    "weather_lon": "",
    "countdown_enabled": False,
    "countdown_start": "2024-02-26 00:00:00",
    "countdown_target": "2026-01-30 00:00:00",
}


class AccountRunner:
    """Runs a single sub-account with its own client, settings, updater."""

    def __init__(self, acc_id, api_id, api_hash, session_string, base_dir):
        self.acc_id = acc_id
        self.api_id = api_id
        self.api_hash = api_hash
        self.session_string = session_string
        self.base_dir = Path(base_dir)

        self.settings_dir = self.base_dir / "accounts" / str(acc_id)
        self.settings_file = self.settings_dir / "settings.json"
        self.settings = self._load_settings()

        self.client: Client | None = None
        self.last_set = None
        self.start_time = time.time()
        self.running = False
        self.username = "?"
        self.user_id = 0
        self._updater_task = None
        self._menu_msg: dict = {}
        self._expire_task: dict = {}

    # ── Settings ──────────────────────────────────────────────
    def _load_settings(self):
        self.settings_dir.mkdir(parents=True, exist_ok=True)
        if self.settings_file.exists():
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    return {**DEFAULT_ACC_SETTINGS, **json.load(f)}
            except Exception:
                pass
        return dict(DEFAULT_ACC_SETTINGS)

    def _save(self):
        try:
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logging.error(f"[Acc#{self.acc_id}] save error: {e}")

    # ── Name building ─────────────────────────────────────────
    def _get_weather(self, now_l):
        t = _import_tele()
        lat = self.settings.get("weather_lat", "")
        lon = self.settings.get("weather_lon", "")
        return (
            t.get_weather_openweather(now_l, lat, lon)
            or t.get_weather_openmeteo(now_l, lat, lon)
            or t.get_weather_wttr(now_l, lat, lon)
        )

    def build_name(self):
        t = _import_tele()
        s = self.settings
        now_l = t.now_local()
        parts = [s.get("base_name", "User")]

        if s.get("weather_enabled", True):
            w = self._get_weather(now_l)
            if w:
                temp_c, emoji = w
                parts.append(f"{round(temp_c)}°C {emoji}" if temp_c is not None else emoji)

        if s.get("countdown_enabled", False):
            try:
                start_utc = t.local_to_utc(s.get("countdown_start", ""))
                target_utc = t.local_to_utc(s.get("countdown_target", ""))
                d = t.days_remaining(now_l, target_utc)
                pct = t.progress_percent(now_l, start_utc, target_utc)
                if d >= 0:
                    parts.append(f"Còn {d}d · {t.fmt_pct(pct)}")
            except Exception:
                pass
        return " | ".join(parts)

    # ── Menu builders ─────────────────────────────────────────
    def build_main_menu(self):
        t = _import_tele()
        s = self.settings
        w_st = "✅" if s.get("weather_enabled") else "❌"
        c_st = "✅" if s.get("countdown_enabled") else "❌"
        lat = s.get("weather_lat", ""); lon = s.get("weather_lon", "")
        loc = f"({t.get_location_name(lat, lon)})" if lat and lon else "(chưa đặt)"
        cs = s.get("countdown_start", "?")[:10]
        ct = s.get("countdown_target", "?")[:10]
        current = self.last_set or self.build_name()
        cs_d = t.fmt_date(cs + " 00:00:00") if len(cs) == 10 else t.fmt_date(s.get("countdown_start", "?"))
        ct_d = t.fmt_date(ct + " 00:00:00") if len(ct) == 10 else t.fmt_date(s.get("countdown_target", "?"))
        return (
            f"Tên >> **{current}**\n━━━━━━━━━━━━━━━━━━━\n"
            f"**1.** 📝 Tên: `{s.get('base_name','User')}`\n"
            f"**2.** 🌤️ Thời tiết: {w_st} {loc}\n"
            f"**3.** ⏳ Đếm: {c_st} ({cs_d} → {ct_d})\n"
            f"━━━━━━━━━━━━━━━━━━━\nGõ `.1` `.2` `.3` để chỉnh | `.done` để đóng"
        )

    def build_name_menu(self):
        return (
            f"📝 **Đổi tên**\n━━━━━━━━━━━━━━━━━━━\n"
            f"Tên hiện tại: `{self.settings.get('base_name','User')}`\n\n"
            f"👉 `.name <tên mới>`\nVD: `.name Takeshi`\n"
            f"━━━━━━━━━━━━━━━━━━━\nGõ `.0` để quay lại"
        )

    def build_weather_menu(self):
        t = _import_tele()
        s = self.settings
        en = s.get("weather_enabled", True)
        lat = s.get("weather_lat", ""); lon = s.get("weather_lon", "")
        loc = t.get_location_name(lat, lon)
        tog = "`.2 off`" if en else "`.2 on`"
        return (
            f"🌤️ **Thời tiết**\n━━━━━━━━━━━━━━━━━━━\n"
            f"Trạng thái: {'✅ BẬT' if en else '❌ TẮT'}\nVị trí: {loc}\n\n"
            f"👉 {tog} — {'Tắt' if en else 'Bật'} thời tiết\n"
            f"👉 `.2 loc <lat>, <lon>` — Đổi vị trí\nVD: `.2 loc 18.989, 105.286`\n"
            f"━━━━━━━━━━━━━━━━━━━\nGõ `.0` để quay lại"
        )

    def build_countdown_menu(self):
        t = _import_tele()
        s = self.settings
        en = s.get("countdown_enabled", True)
        cs = t.fmt_date(s.get("countdown_start", "?"))
        ct = t.fmt_date(s.get("countdown_target", "?"))
        tog = "`.3 off`" if en else "`.3 on`"
        return (
            f"⏳ **Đếm thời gian**\n━━━━━━━━━━━━━━━━━━━\n"
            f"Trạng thái: {'✅ BẬT' if en else '❌ TẮT'}\n"
            f"Từ: `{cs}`\nĐến: `{ct}`\n\n"
            f"👉 {tog} — {'Tắt' if en else 'Bật'} đếm\n"
            f"👉 `.3 set <start>, <end>` — Đặt thời gian\n"
            f"VD: `.3 set 26-02-2024, 30-01-2026`\n"
            f"━━━━━━━━━━━━━━━━━━━\nGõ `.0` để quay lại"
        )

    # ── Menu session (same .ping pattern) ─────────────────────
    def _schedule_delete(self, chat_id):
        t = _import_tele()
        old = self._expire_task.pop(chat_id, None)
        if old and not old.done():
            old.cancel()
        msg = self._menu_msg.get(chat_id)
        if not msg:
            return
        async def _auto_del():
            await asyncio.sleep(t.SESSION_TIMEOUT)
            try: await msg.delete()
            except Exception: pass
            self._menu_msg.pop(chat_id, None)
            self._expire_task.pop(chat_id, None)
        self._expire_task[chat_id] = asyncio.create_task(_auto_del())

    async def _delete_menu_now(self, chat_id):
        old = self._expire_task.pop(chat_id, None)
        if old and not old.done():
            old.cancel()
        msg = self._menu_msg.pop(chat_id, None)
        if msg:
            try: await msg.delete()
            except Exception: pass

    async def _reply(self, client, message, text):
        chat_id = message.chat.id
        try: await message.delete()
        except Exception: pass
        msg = self._menu_msg.get(chat_id)
        if msg:
            try:
                await msg.edit_text(text)
                self._schedule_delete(chat_id)
                return
            except Exception: pass
        try:
            sent = await client.send_message(chat_id, text)
            self._menu_msg[chat_id] = sent
            self._schedule_delete(chat_id)
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] reply fail: {e}")

    # ── Force update ──────────────────────────────────────────
    async def force_update(self):
        if not self.client:
            return
        name = self.build_name()
        if name != self.last_set:
            try:
                await self.client.update_profile(first_name=name, last_name="")
                self.last_set = name
            except Exception as e:
                logging.warning(f"[Acc#{self.acc_id}] update error: {e}")

    # ── Command handlers (all wrapped for network safety) ─────
    async def _cmd_jy(self, client, message):
        try:
            cid = message.chat.id
            await self._delete_menu_now(cid)
            try: await message.delete()
            except Exception: pass
            sent = await client.send_message(cid, self.build_main_menu())
            self._menu_msg[cid] = sent
            self._schedule_delete(cid)
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] cmd_jy fail: {e}")

    async def _cmd_back(self, client, message):
        await self._reply(client, message, self.build_main_menu())

    async def _cmd_name_menu(self, client, message):
        await self._reply(client, message, self.build_name_menu())

    async def _cmd_name_set(self, client, message):
        try:
            parts = message.text.split(maxsplit=1)
            name = parts[1].strip() if len(parts) > 1 else ""
            if not name:
                await self._reply(client, message, "⚠️ Thiếu tên.\nGõ: `.name <tên>`")
                return
            self.settings["base_name"] = name
            self._save()
            await self.force_update()
            await self._reply(client, message, f"✅ Đã đổi tên: `{name}`\n\n" + self.build_main_menu())
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] name_set fail: {e}")

    async def _cmd_weather(self, client, message):
        try:
            t = _import_tele()
            parts = message.text.strip().split(maxsplit=2)
            if len(parts) == 1:
                await self._reply(client, message, self.build_weather_menu())
                return
            sub = parts[1].lower()
            if sub in ("on", "off"):
                self.settings["weather_enabled"] = sub == "on"
                self._save(); await self.force_update()
                await self._reply(client, message, f"✅ Đã **{'bật' if sub == 'on' else 'tắt'}** thời tiết\n\n" + self.build_weather_menu())
            elif sub == "loc" and len(parts) >= 3:
                coords = re.split(r"[,\s]+", parts[2].strip())
                if len(coords) < 2:
                    await self._reply(client, message, "⚠️ Sai format.\nGõ: `.2 loc 18.989, 105.286`")
                    return
                try:
                    lat = float(coords[0]); lon = float(coords[1])
                except ValueError:
                    await self._reply(client, message, "⚠️ Tọa độ không hợp lệ.")
                    return
                self.settings["weather_lat"] = str(lat)
                self.settings["weather_lon"] = str(lon)
                self._save()
                t.get_location_name.cache_clear()
                await self.force_update()
                await self._reply(client, message, f"✅ Đổi vị trí: `{lat}, {lon}`\n\n" + self.build_weather_menu())
            else:
                await self._reply(client, message, self.build_weather_menu())
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] weather fail: {e}")

    async def _cmd_countdown(self, client, message):
        try:
            t = _import_tele()
            parts = message.text.strip().split(maxsplit=2)
            if len(parts) == 1:
                await self._reply(client, message, self.build_countdown_menu())
                return
            sub = parts[1].lower()
            if sub in ("on", "off"):
                self.settings["countdown_enabled"] = sub == "on"
                self._save(); await self.force_update()
                await self._reply(client, message, f"✅ Đã **{'bật' if sub == 'on' else 'tắt'}** đếm\n\n" + self.build_countdown_menu())
            elif sub == "set" and len(parts) >= 3:
                dates = [d.strip() for d in parts[2].split(",")]
                if len(dates) < 2:
                    await self._reply(client, message, "⚠️ Cần 2 ngày.\nVD: `.3 set 26-02-2024, 30-01-2026`")
                    return
                try:
                    self.settings["countdown_start"] = t.parse_date_input(dates[0])
                    self.settings["countdown_target"] = t.parse_date_input(dates[1])
                except Exception:
                    await self._reply(client, message, "⚠️ Sai format ngày.\nDùng DD-MM-YYYY")
                    return
                self._save(); await self.force_update()
                await self._reply(client, message, "✅ Đã cập nhật\n\n" + self.build_countdown_menu())
            else:
                await self._reply(client, message, self.build_countdown_menu())
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] countdown fail: {e}")

    async def _cmd_done(self, client, message):
        try: await message.delete()
        except Exception: pass
        await self._delete_menu_now(message.chat.id)

    async def _cmd_update(self, client, message):
        await self.force_update()
        await self._reply(client, message, "✅ Cập nhật ngay!\n\n" + self.build_main_menu())

    async def _cmd_ping(self, client, message):
        try:
            t = _import_tele()
            try: await message.delete()
            except Exception: pass
            current = self.last_set or self.build_name()
            up = t.format_uptime(int(time.time() - self.start_time))
            sent = await client.send_message(
                message.chat.id,
                f"🏓 **Pong!** (#{self.acc_id})\n📛 `{current}`\n⏱️ Uptime: `{up}`"
            )
            async def _del():
                await asyncio.sleep(t.SESSION_TIMEOUT)
                try: await sent.delete()
                except Exception: pass
            asyncio.create_task(_del())
        except Exception as e:
            logging.warning(f"[Acc#{self.acc_id}] ping fail: {e}")

    # ── Updater loop ──────────────────────────────────────────
    async def _updater(self):
        t = _import_tele()
        while self.running:
            if not t.in_quiet_hours(t.now_local()):
                name = self.build_name()
                if name != self.last_set:
                    try:
                        await self.client.update_profile(first_name=name, last_name="")
                        self.last_set = name
                        logging.info(f"[Acc#{self.acc_id}] Tên: {name}")
                    except errors.FloodWait as e:
                        await asyncio.sleep(e.value + 5)
                    except Exception as e:
                        logging.error(f"[Acc#{self.acc_id}] update: {e}")
            sleep = (t.INTERVAL_MIN + max(0, random.randint(0, t.JITTER_MIN))) * 60
            await asyncio.sleep(sleep)

    # ── Start / Stop ──────────────────────────────────────────
    async def start(self):
        if self.running:
            return
        self.client = Client(
            f"acc_{self.acc_id}", api_id=self.api_id, api_hash=self.api_hash,
            session_string=self.session_string, in_memory=True,
        )
        await self.client.start()
        me = await self.client.get_me()
        self.username = me.username or str(me.id)
        self.user_id = me.id
        self.running = True

        own = filters.me
        handlers = [
            (self._cmd_jy,    r"^\.(?:jinyan|jy)$"),
            (self._cmd_ping,  r"^\.ping$"),
            (self._cmd_back,  r"^\.0$"),
            (self._cmd_name_menu, r"^\.1$"),
            (self._cmd_name_set,  r"^\.name\s"),
            (self._cmd_weather,   r"^\.2(?:\s|$)"),
            (self._cmd_countdown, r"^\.3(?:\s|$)"),
            (self._cmd_update,    r"^\.update$"),
            (self._cmd_done,      r"^\.done$"),
        ]
        
        async def _log_any(client, msg):
            if msg.text and msg.text.startswith("."):
                logging.warning(f"====> [Acc#{self.acc_id}] NHẬN LỆNH: {msg.text}")
        self.client.add_handler(MessageHandler(_log_any, own & filters.text), group=-1)

        for fn, pat in handlers:
            self.client.add_handler(MessageHandler(fn, own & filters.regex(re.compile(pat, re.I))))

        self._updater_task = asyncio.create_task(self._updater())
        logging.info(f"[Acc#{self.acc_id}] Started: @{self.username}")
        self._save()

    async def stop(self):
        if not self.running:
            return
        self.running = False
        # Cancel updater
        if self._updater_task:
            self._updater_task.cancel()
        # Cancel all pending menu delete tasks
        for task in self._expire_task.values():
            if task and not task.done():
                task.cancel()
        self._expire_task.clear()
        self._menu_msg.clear()
        # Disconnect client
        if self.client:
            try:
                restore = self.settings.get("base_name", "")
                if restore:
                    await self.client.update_profile(first_name=restore, last_name="")
            except Exception: pass
            try:
                await self.client.stop()
            except Exception: pass
        logging.info(f"[Acc#{self.acc_id}] Stopped: @{self.username}")


# ══════════════════════════════════════════════════════════════
class AccountManager:
    """Manages multiple sub-accounts."""

    def __init__(self, api_id, api_hash, base_dir):
        self.api_id = api_id
        self.api_hash = api_hash
        self.base_dir = Path(base_dir)
        self.accounts_file = self.base_dir / "accounts.json"
        self.runners: dict[int, AccountRunner] = {}
        self.accounts_data: list[dict] = []
        self._add_state: dict = {}  # chat_id → add flow state
        self._load()

    def _load(self):
        if self.accounts_file.exists():
            try:
                with open(self.accounts_file, "r", encoding="utf-8") as f:
                    self.accounts_data = json.load(f)
            except Exception:
                self.accounts_data = []

    def _save(self):
        try:
            with open(self.accounts_file, "w", encoding="utf-8") as f:
                json.dump(self.accounts_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logging.error(f"Accounts save: {e}")

    def _next_id(self):
        return max((a["id"] for a in self.accounts_data), default=0) + 1

    # ── Lifecycle ─────────────────────────────────────────────
    async def start_all(self):
        for acc in self.accounts_data:
            if acc.get("enabled", True):
                try:
                    r = AccountRunner(acc["id"], self.api_id, self.api_hash,
                                      acc["session_string"], self.base_dir)
                    await r.start()
                    self.runners[acc["id"]] = r
                except Exception as e:
                    logging.error(f"Start acc#{acc['id']} fail: {e}")

    async def stop_all(self):
        for r in self.runners.values():
            await r.stop()
        self.runners.clear()

    async def toggle(self, acc_id, enabled: bool):
        for a in self.accounts_data:
            if a["id"] == acc_id:
                a["enabled"] = enabled
                break
        self._save()
        if enabled and acc_id not in self.runners:
            acc = next((a for a in self.accounts_data if a["id"] == acc_id), None)
            if acc:
                r = AccountRunner(acc_id, self.api_id, self.api_hash,
                                  acc["session_string"], self.base_dir)
                await r.start()
                self.runners[acc_id] = r
        elif not enabled:
            r = self.runners.pop(acc_id, None)
            if r:
                await r.stop()

    async def remove(self, acc_id):
        r = self.runners.pop(acc_id, None)
        if r:
            await r.stop()
        self.accounts_data = [a for a in self.accounts_data if a["id"] != acc_id]
        self._save()
        d = self.base_dir / "accounts" / str(acc_id)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    # ── Add flow (phone → OTP → 2FA) — single message ────────
    def start_add(self, chat_id):
        self._add_state[chat_id] = {"step": "phone", "msg": None}

    def cancel_add(self, chat_id):
        st = self._add_state.pop(chat_id, None)
        if st and st.get("temp"):
            asyncio.create_task(self._disconnect_temp(st["temp"]))

    async def _disconnect_temp(self, c):
        try: await c.disconnect()
        except Exception: pass

    def is_adding(self, chat_id) -> bool:
        return chat_id in self._add_state

    async def _edit_add_msg(self, st, main_client, chat_id, text):
        """Edit the single add-flow message, or send new if first time."""
        msg = st.get("msg")
        if msg:
            try:
                await msg.edit_text(text)
                return
            except Exception:
                pass
        sent = await main_client.send_message(chat_id, text)
        st["msg"] = sent

    async def _finish_add_msg(self, st, main_client, chat_id, text):
        """Final message: edit, then auto-delete after 10s."""
        await self._edit_add_msg(st, main_client, chat_id, text)
        msg = st.get("msg")
        if msg:
            async def _del():
                await asyncio.sleep(10)
                try: await msg.delete()
                except Exception: pass
            asyncio.create_task(_del())

    async def handle_add_input(self, main_client, message) -> bool:
        """Process user input during add flow. Returns True if handled."""
        chat_id = message.chat.id
        st = self._add_state.get(chat_id)
        if not st:
            return False

        text = message.text.strip()
        try: await message.delete()
        except Exception: pass

        # Bỏ qua tất cả lệnh bắt đầu bằng "." trừ ".cancel"
        if text.startswith(".") and text.lower() != ".cancel":
            return False

        if text.lower() == ".cancel":
            await self._finish_add_msg(st, main_client, chat_id, "❌ Đã hủy quá trình thêm tài khoản.")
            self.cancel_add(chat_id)
            try:
                sent = await main_client.send_message(chat_id, self.get_list())
                # Tự xoá menu sau 60s
                async def _del():
                    t = _import_tele()
                    await asyncio.sleep(t.SESSION_TIMEOUT)
                    try: await sent.delete()
                    except Exception: pass
                asyncio.create_task(_del())
            except Exception: pass
            return True

        step = st["step"]

        if step == "phone":
            phone = text.replace(" ", "")
            if not phone.startswith("+"):
                phone = "+" + phone
            await self._edit_add_msg(st, main_client, chat_id,
                f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                f"📞 SĐT: `{phone}`\n⏳ Đang gửi mã OTP...")
            try:
                temp = Client(f"temp_{chat_id}", api_id=self.api_id,
                              api_hash=self.api_hash, in_memory=True)
                await temp.connect()
                sent = await temp.send_code(phone)
                st.update({"step": "otp", "phone": phone,
                           "hash": sent.phone_code_hash, "temp": temp})
                await self._edit_add_msg(st, main_client, chat_id,
                    f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                    f"📞 SĐT: `{phone}` ✅\n\n"
                    f"📩 Nhập mã OTP (cách ra VD: `1 2 3 4 5`):\n"
                    f"Gõ `.cancel` để hủy")
            except Exception as e:
                # Keep state alive — let user retry with correct phone
                st["step"] = "phone"
                await self._edit_add_msg(st, main_client, chat_id,
                    f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                    f"❌ SĐT không hợp lệ: `{e}`\n\n"
                    f"Nhập lại số điện thoại:\nGõ `.cancel` để hủy")
            return True

        elif step == "otp":
            code = text.replace(" ", "")
            temp = st["temp"]
            phone = st["phone"]
            await self._edit_add_msg(st, main_client, chat_id,
                f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                f"📞 SĐT: `{phone}` ✅\n"
                f"🔑 OTP: ✅\n⏳ Đang xác thực...")
            try:
                await temp.sign_in(st["phone"], st["hash"], code)
            except errors.SessionPasswordNeeded:
                st["step"] = "2fa"
                await self._edit_add_msg(st, main_client, chat_id,
                    f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                    f"📞 SĐT: `{phone}` ✅\n"
                    f"🔑 OTP: ✅\n\n"
                    f"🔐 Tài khoản có mật khẩu 2 lớp.\nNhập mật khẩu:\nGõ `.cancel` để hủy")
                return True
            except Exception as e:
                # Keep state alive — let user retry with correct OTP
                await self._edit_add_msg(st, main_client, chat_id,
                    f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                    f"📞 SĐT: `{phone}` ✅\n\n"
                    f"❌ Sai mã OTP: `{e}`\n"
                    f"Nhập lại mã OTP:\nGõ `.cancel` để hủy")
                return True
            return await self._finalize_add(main_client, chat_id, temp)

        elif step == "2fa":
            temp = st["temp"]
            phone = st["phone"]
            await self._edit_add_msg(st, main_client, chat_id,
                f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                f"📞 SĐT: `{phone}` ✅\n"
                f"🔑 OTP: ✅\n🔐 2FA: ⏳ Đang xác thực...")
            try:
                await temp.check_password(text)
            except Exception as e:
                # Keep state alive — let user retry with correct password
                await self._edit_add_msg(st, main_client, chat_id,
                    f"📱 **Thêm tài khoản**\n━━━━━━━━━━━━━━━━━━━\n"
                    f"📞 SĐT: `{phone}` ✅\n"
                    f"🔑 OTP: ✅\n\n"
                    f"❌ Sai mật khẩu 2FA: `{e}`\n"
                    f"Nhập lại mật khẩu:\nGõ `.cancel` để hủy")
                return True
            return await self._finalize_add(main_client, chat_id, temp)

        return False

    async def _finalize_add(self, main_client, chat_id, temp):
        st = self._add_state.get(chat_id, {})
        session_string = await temp.export_session_string()
        
        # Get the actual name
        try:
            me = await temp.get_me()
            first = me.first_name or ""
            last = me.last_name or ""
            full_name = f"{first} {last}".strip() or "User"
        except Exception:
            full_name = "User"

        await temp.disconnect()

        acc_id = self._next_id()
        runner = AccountRunner(acc_id, self.api_id, self.api_hash,
                               session_string, self.base_dir)
                               
        # Preserve original name, disable features until turned on manually
        runner.settings["base_name"] = full_name
        runner.settings["weather_enabled"] = False
        runner.settings["countdown_enabled"] = False
        runner._save()
        
        await runner.start()

        self.accounts_data.append({
            "id": acc_id,
            "label": f"@{runner.username}",
            "session_string": session_string,
            "enabled": True,
        })
        self._save()
        self.runners[acc_id] = runner

        await self._finish_add_msg(st, main_client, chat_id,
            f"✅ Đã thêm tài khoản **#{acc_id}**: @{runner.username}\n"
            f"Đang cập nhật tên tự động...")
        self._add_state.pop(chat_id, None)
        return True

    # ── Display ───────────────────────────────────────────────
    def get_list(self) -> str:
        total = len(self.accounts_data)
        if total == 0:
            return (
                "📱 **Tài khoản phụ** (0)\n━━━━━━━━━━━━━━━━━━━\n"
                "_Chưa có tài khoản phụ nào_\n\n👉 `.acc add` — Thêm tài khoản"
            )
        lines = [f"📱 **Tài khoản phụ** ({total})\n━━━━━━━━━━━━━━━━━━━"]
        for a in self.accounts_data:
            aid = a["id"]
            r = self.runners.get(aid)
            if r and r.running:
                st = "✅"
                info = f"   {r.last_set or r.build_name()}"
            elif a.get("enabled"):
                st = "⚠️"
                info = "   _lỗi kết nối_"
            else:
                st = "⏸️"
                info = "   _(tắt)_"
            lines.append(f"#{aid} {st} {a.get('label', f'Acc#{aid}')}")
            lines.append(info)
        lines.append("━━━━━━━━━━━━━━━━━━━")
        lines.append("`.acc add` | `.acc on/off/del <số>`")
        return "\n".join(lines)

    def find_account(self, acc_id: int) -> dict | None:
        return next((a for a in self.accounts_data if a["id"] == acc_id), None)
