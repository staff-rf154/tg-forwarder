"""Управление ботом: статус, старт/стоп, загрузка сообщений."""
import logging
import threading

from flask import Blueprint, jsonify
from flask_login import current_user, login_required

from .. import database, socketio
from ..bot import loader
from ..scheduler import scheduler_manager
from ..telegram_session import manager

log = logging.getLogger("api.bot")

bot_control_bp = Blueprint("bot_control", __name__, url_prefix="/api")


@bot_control_bp.route("/status")
@login_required
def status():
    running = str(database.get_setting("bot_running", "false")).lower() == "true"
    return jsonify({"running": running, "jobs": scheduler_manager.list_jobs()})


@bot_control_bp.route("/bot/start", methods=["POST"])
@login_required
def start_bot():
    database.set_setting("bot_running", "true")
    scheduler_manager.reload_all()
    database.log_event("INFO", "Бот запущен", {"user": current_user.username, "audit": True})
    return jsonify({"running": True})


@bot_control_bp.route("/bot/stop", methods=["POST"])
@login_required
def stop_bot():
    database.set_setting("bot_running", "false")
    database.log_event("INFO", "Бот остановлен", {"user": current_user.username, "audit": True})
    return jsonify({"running": False})


@bot_control_bp.route("/load/status")
@login_required
def load_status():
    return jsonify(loader.get_progress())


def _run_load(user_id: int, db_name: str):
    try:
        results = manager.run(
            loader.load_all(socketio=socketio, user_id=user_id, db_name=db_name),
            timeout=24 * 3600,
        )
        loaded = sum(item.get("loaded", 0) for item in results)
        errors = sum(item.get("errors", 0) for item in results)
        with database.use_db(db_name):
            database.log_event(
                "INFO", "Загрузка сообщений завершена", {"results": results}
            )
        loader.finish_load(socketio=socketio, loaded=loaded, errors=errors)
    except Exception as exc:
        log.exception("Ошибка загрузки сообщений")
        with database.use_db(db_name):
            database.log_event(
                "ERROR", "Ошибка загрузки сообщений", {"error": str(exc)}
            )
        loader.finish_load(socketio=socketio, error=str(exc))


@bot_control_bp.route("/load", methods=["POST"])
@login_required
def load_messages():
    if not loader.try_start_load():
        return jsonify({"started": False, "error": "Загрузка уже выполняется"}), 409
    thread = threading.Thread(
        target=_run_load,
        args=(current_user.id, current_user.db_name),
        name="loader",
        daemon=True,
    )
    thread.start()
    database.log_event("INFO", "Запущена загрузка сообщений", {"user": current_user.username, "audit": True})
    return jsonify({"started": True, "status": loader.get_progress()})
