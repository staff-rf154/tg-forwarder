"""Регистрация API и веб-маршрутов."""
from .admin import admin_api_bp, admin_pages_bp
from .auth import auth_bp
from .auth_web import auth_web_bp
from .bot_control import bot_control_bp
from .channels import channels_bp
from .routes import main_bp


def register_blueprints(app) -> None:
    app.register_blueprint(auth_web_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(channels_bp)
    app.register_blueprint(bot_control_bp)
    app.register_blueprint(admin_api_bp)
    app.register_blueprint(admin_pages_bp)
