"""API авторизации Telegram."""
import logging

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from .. import database
from ..telegram_session import manager

log = logging.getLogger("api.auth")

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _payload():
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _error(message: str, status: int = 400, details: str = None):
    body = {"error": message}
    if details:
        body["details"] = details
    return jsonify(body), status


@auth_bp.route("/status")
@login_required
def status():
    try:
        return jsonify(manager.status())
    except Exception as exc:
        return _error("Не удалось получить статус авторизации", 500, str(exc))


@auth_bp.route("/send-code", methods=["POST"])
@login_required
def send_code():
    phone = (_payload().get("phone") or "").strip()
    if not phone:
        return _error("Не указан номер телефона")
    try:
        result = manager.send_code(phone)
        database.log_event(
            "INFO",
            "Запрошен код авторизации Telegram",
            {"user": current_user.username, "audit": True, "phone": phone},
        )
        return jsonify(result)
    except Exception as exc:
        log.exception("Ошибка send-code")
        return _error("Не удалось отправить код", 400, str(exc))


@auth_bp.route("/verify-code", methods=["POST"])
@login_required
def verify_code():
    code = (_payload().get("code") or "").strip()
    if not code:
        return _error("Не указан код")
    try:
        result = manager.verify_code(code)
        database.log_event(
            "INFO",
            "Проверен код авторизации Telegram",
            {"user": current_user.username, "audit": True, "success": bool(result.get("success"))},
        )
        return jsonify(result)
    except Exception as exc:
        log.exception("Ошибка verify-code")
        return _error("Не удалось проверить код", 400, str(exc))


@auth_bp.route("/verify-2fa", methods=["POST"])
@login_required
def verify_2fa():
    password = _payload().get("password") or ""
    if not password:
        return _error("Не указан пароль 2FA")
    try:
        result = manager.verify_2fa(password)
        database.log_event(
            "INFO",
            "Проверен 2FA Telegram",
            {"user": current_user.username, "audit": True, "success": bool(result.get("success"))},
        )
        return jsonify(result)
    except Exception as exc:
        log.exception("Ошибка verify-2fa")
        return _error("Не удалось проверить 2FA", 400, str(exc))


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    try:
        result = manager.logout()
        database.log_event(
            "INFO",
            "Выход из Telegram",
            {"user": current_user.username, "audit": True},
        )
        return jsonify(result)
    except Exception as exc:
        log.exception("Ошибка logout")
        return _error("Не удалось выйти", 500, str(exc))


@auth_bp.route("/clear", methods=["POST"])
@login_required
def clear():
    try:
        result = manager.clear()
        database.log_event(
            "WARNING",
            "Очищены данные авторизации Telegram",
            {"user": current_user.username, "audit": True},
        )
        return jsonify(result)
    except Exception as exc:
        log.exception("Ошибка clear")
        return _error("Не удалось очистить данные авторизации", 500, str(exc))
