"""Фабрика Flask-приложения и инициализация расширений."""
import logging
from logging.handlers import TimedRotatingFileHandler

from flask import Flask, jsonify, redirect, request, url_for
from flask_login import LoginManager, current_user
from flask_socketio import SocketIO

from . import database
from .config import Config
from .models.user import User, bcrypt
from .telegram_session import manager as telegram_manager

socketio = SocketIO()
login_manager = LoginManager()

log = logging.getLogger("app")


def _setup_logging() -> None:
    Config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, TimedRotatingFileHandler) for h in root.handlers):
        app_handler = TimedRotatingFileHandler(
            Config.LOGS_DIR / "app.log",
            when="midnight",
            interval=1,
            backupCount=10,
            encoding="utf-8",
        )
        app_handler.setFormatter(formatter)
        root.addHandler(app_handler)

        error_handler = TimedRotatingFileHandler(
            Config.LOGS_DIR / "errors.log",
            when="midnight",
            interval=1,
            backupCount=10,
            encoding="utf-8",
        )
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(formatter)
        root.addHandler(error_handler)

        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)

    bot_logger = logging.getLogger("bot")
    bot_logger.setLevel(logging.INFO)
    if not any(isinstance(h, TimedRotatingFileHandler) for h in bot_logger.handlers):
        bot_handler = TimedRotatingFileHandler(
            Config.LOGS_DIR / "bot.log",
            when="midnight",
            interval=1,
            backupCount=10,
            encoding="utf-8",
        )
        bot_handler.setFormatter(formatter)
        bot_logger.addHandler(bot_handler)


def _start_background() -> None:
    from .bot import sender
    from .scheduler import scheduler_manager

    telegram_manager.start()
    sender.set_socketio(socketio)
    try:
        scheduler_manager.start(telegram_manager)
        scheduler_manager.reload_all()
        scheduler_manager.reload_report()
    except Exception:
        log.exception("Не удалось запустить планировщик")


def create_app() -> Flask:
    _setup_logging()

    app = Flask(
        __name__,
        template_folder=str(Config.BASE_DIR / "templates"),
        static_folder=str(Config.BASE_DIR / "static"),
    )
    app.config.from_object(Config)
    app.config["MAX_CONTENT_LENGTH"] = Config.MAX_MEDIA_SIZE + 1024 * 1024
    app.config["SECRET_KEY"] = Config.SECRET_KEY

    bcrypt.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth_web.login"
    socketio.init_app(app, cors_allowed_origins="*", async_mode="threading")

    @login_manager.user_loader
    def load_user(user_id):
        return User.get(int(user_id))

    @app.before_request
    def _select_user_db():
        """Выбирает БД по текущему пользователю (изоляция данных)."""
        database.set_current_db(Config.SYSTEM_DB)
        try:
            if current_user.is_authenticated:
                database.set_current_db(current_user.db_name or Config.SYSTEM_DB)
        except Exception:
            database.set_current_db(Config.SYSTEM_DB)

    @app.teardown_request
    def _reset_user_db(exc=None):
        database.reset_current_db()

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/") or request.path.startswith("/media/"):
            return jsonify({"error": "Требуется авторизация", "details": "login_required"}), 401
        return redirect(url_for("auth_web.login", next=request.path))

    from .api import register_blueprints

    register_blueprints(app)
    _start_background()
    return app


__all__ = ["create_app", "socketio", "login_manager", "database"]
