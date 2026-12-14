"""Менеджер Telethon: отдельный клиент и сессия для каждого пользователя.

Сессия хранится в BYTEA в персональной БД пользователя. Все асинхронные
операции принимают db_name явно, поэтому безопасны вне Flask-контекста.
"""
import asyncio
import logging
import threading

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

from . import database
from .config import Config

log = logging.getLogger("telegram")


class TelegramManager:
    """Выполняет корутины Telethon в отдельном asyncio-потоке."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop, name="telegram-loop", daemon=True
        )
        self._clients = {}
        self._pending = {}
        self._client_lock = threading.Lock()
        self._started = False

    @property
    def loop(self):
        return self._loop

    def start(self):
        if not self._started:
            self._thread.start()
            self._started = True

    def _run_loop(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def run(self, coro, timeout: int = 120):
        self.start()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # -- сессия -------------------------------------------------------------

    @staticmethod
    def _credentials():
        api_id = database.get_system_setting("telegram_api_id", "") or Config.API_ID
        api_hash = (
            database.get_system_setting("telegram_api_hash", "") or Config.API_HASH
        )
        try:
            api_id = int(api_id)
        except (TypeError, ValueError):
            api_id = Config.API_ID
        return api_id, api_hash

    @staticmethod
    def _load_session_data(db_name: str):
        try:
            row = database.fetch_one(
                "SELECT session_data FROM telegram_sessions "
                "WHERE is_active = TRUE ORDER BY id DESC LIMIT 1",
                db_name=db_name,
            )
        except Exception:
            return None
        if row and row["session_data"] is not None:
            return bytes(row["session_data"])
        return None

    async def get_client(self, db_name: str = None, connect: bool = True) -> TelegramClient:
        key = db_name or database.get_current_db()
        with self._client_lock:
            client = self._clients.get(key)
            if client is None:
                api_id, api_hash = self._credentials()
                if not api_id or not api_hash:
                    raise RuntimeError("API_ID/API_HASH не заданы")
                data = self._load_session_data(key)
                session = (
                    StringSession(data.decode("utf-8")) if data else StringSession()
                )
                client = TelegramClient(session, api_id, api_hash)
                self._clients[key] = client
        if connect and not client.is_connected():
            await client.connect()
        return client

    def _save_session(self, db_name: str, client: TelegramClient, phone: str = None) -> None:
        data = client.session.save()
        if not data:
            return
        existing = database.fetch_one(
            "SELECT id FROM telegram_sessions ORDER BY id LIMIT 1",
            db_name=db_name,
        )
        blob = database.to_bytea(data.encode("utf-8"))
        if existing:
            database.execute(
                "UPDATE telegram_sessions SET phone = %s, session_data = %s, "
                "is_active = TRUE, updated_at = NOW() WHERE id = %s",
                (phone, blob, existing["id"]),
                db_name=db_name,
            )
        else:
            database.execute(
                "INSERT INTO telegram_sessions (session_name, phone, session_data) "
                "VALUES (%s, %s, %s)",
                (Config.DEFAULT_SESSION_NAME, phone, blob),
                db_name=db_name,
            )

    def _pending_state(self, db_name: str) -> dict:
        return self._pending.setdefault(db_name, {"phone": None, "hash": None})

    # -- авторизация --------------------------------------------------------

    async def _send_code(self, db_name: str, phone: str):
        client = await self.get_client(db_name)
        sent = await client.send_code_request(phone)
        state = self._pending_state(db_name)
        state["phone"] = phone
        state["hash"] = sent.phone_code_hash
        return {"success": True, "phone": phone, "code_type": str(sent.type)}

    async def _verify_code(self, db_name: str, code: str):
        client = await self.get_client(db_name)
        state = self._pending_state(db_name)
        phone = state["phone"]
        if not phone:
            raise RuntimeError("Сначала запросите код на номер телефона")
        try:
            await client.sign_in(
                phone=phone, code=code, phone_code_hash=state["hash"]
            )
        except SessionPasswordNeededError:
            return {"success": False, "need_2fa": True}
        me = await client.get_me()
        self._save_session(db_name, client, phone)
        return {
            "success": True,
            "phone": me.phone,
            "username": me.username,
            "first_name": me.first_name,
        }

    async def _verify_2fa(self, db_name: str, password: str):
        client = await self.get_client(db_name)
        await client.sign_in(password=password)
        me = await client.get_me()
        self._save_session(db_name, client, self._pending_state(db_name)["phone"])
        return {
            "success": True,
            "phone": me.phone,
            "username": me.username,
            "first_name": me.first_name,
        }

    async def _status(self, db_name: str):
        if self._load_session_data(db_name) is None:
            return {"authorized": False, "phone": None}
        try:
            client = await self.get_client(db_name)
            if not await client.is_user_authorized():
                return {"authorized": False, "phone": None}
            me = await client.get_me()
            return {
                "authorized": True,
                "phone": me.phone,
                "username": me.username,
                "first_name": me.first_name,
                "user_id": me.id,
            }
        except Exception as exc:
            log.warning("Не удалось получить статус авторизации: %s", exc)
            return {"authorized": False, "phone": None, "error": str(exc)}

    async def _logout(self, db_name: str):
        client = await self.get_client(db_name)
        try:
            if await client.is_user_authorized():
                await client.log_out()
        except Exception as exc:  # выход должен очищать локальные данные при любой ошибке
            log.warning("Ошибка log_out: %s", exc)
        try:
            await client.disconnect()
        except Exception:
            pass
        with self._client_lock:
            self._clients.pop(db_name, None)
        self._pending.pop(db_name, None)
        database.execute("DELETE FROM telegram_sessions", db_name=db_name)
        return {"success": True}

    async def _clear(self, db_name: str):
        with self._client_lock:
            client = self._clients.pop(db_name, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass
        self._pending.pop(db_name, None)
        database.execute("DELETE FROM telegram_sessions", db_name=db_name)
        return {"success": True}

    # -- публичные обёртки --------------------------------------------------

    @staticmethod
    def _db(db_name: str = None) -> str:
        return db_name or database.get_current_db()

    def send_code(self, phone: str, db_name: str = None):
        return self.run(self._send_code(self._db(db_name), phone))

    def verify_code(self, code: str, db_name: str = None):
        return self.run(self._verify_code(self._db(db_name), code))

    def verify_2fa(self, password: str, db_name: str = None):
        return self.run(self._verify_2fa(self._db(db_name), password))

    def status(self, db_name: str = None):
        return self.run(self._status(self._db(db_name)), timeout=60)

    def logout(self, db_name: str = None):
        return self.run(self._logout(self._db(db_name)), timeout=60)

    def clear(self, db_name: str = None):
        return self.run(self._clear(self._db(db_name)), timeout=60)

    # -- утилиты ------------------------------------------------------------

    async def _check_rights(self, db_name: str, channel: str):
        client = await self.get_client(db_name)
        entity = await client.get_entity(channel)
        me = await client.get_me()
        try:
            perms = await client.get_permissions(entity, me)
            is_admin = bool(getattr(perms, "is_admin", False))
            can_post = is_admin or bool(getattr(perms, "post_messages", False))
        except Exception:
            can_post = False
        return {
            "ok": True,
            "can_post": can_post,
            "title": getattr(entity, "title", channel),
        }

    def check_rights(self, channel: str, db_name: str = None):
        return self.run(self._check_rights(self._db(db_name), channel), timeout=60)

    async def _resolve(self, db_name: str, channel: str):
        client = await self.get_client(db_name)
        entity = await client.get_entity(channel)
        return {
            "id": entity.id,
            "title": getattr(entity, "title", channel),
            "username": getattr(entity, "username", None),
        }

    def resolve(self, channel: str, db_name: str = None):
        return self.run(self._resolve(self._db(db_name), channel), timeout=60)


manager = TelegramManager()
