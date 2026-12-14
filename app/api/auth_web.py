"""Авторизация веб-интерфейса (Flask-Login)."""
import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .. import audit, database
from ..models.user import User

auth_web_bp = Blueprint("auth_web", __name__)
log = logging.getLogger("auth_web")


@auth_web_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = User.find_by_username(username) if username else None
        if user and user.check_password(password):
            if not user.is_active:
                database.log_event(
                    "WARNING",
                    f"Вход заблокирован (пользователь отключён): {username}",
                    {"audit": True, "ip": request.remote_addr},
                    db_name=user.db_name,
                )
                flash("Учётная запись отключена", "error")
                return render_template("login.html")
            login_user(user, remember=bool(request.form.get("remember")))
            database.register_login(
                user.id, request.remote_addr, request.headers.get("User-Agent")
            )
            database.log_event(
                "INFO",
                f"Вход пользователя {username}",
                {"user": username, "audit": True, "ip": request.remote_addr},
                db_name=user.db_name,
            )
            next_url = request.args.get("next")
            return redirect(next_url or url_for("main.index"))
        log.warning("Неудачный вход: %s (ip=%s)", username or "—", request.remote_addr)
        try:
            audit.log_admin_action(
                None,
                "login_failed",
                None,
                {"username": username or "", "ip": request.remote_addr},
            )
        except Exception:
            log.exception("Не удалось записать неудачный вход в аудит")
        flash("Неверный логин или пароль", "error")

    return render_template("login.html")


@auth_web_bp.route("/logout")
@login_required
def logout():
    username = current_user.username
    db_name = current_user.db_name
    logout_user()
    database.log_event(
        "INFO",
        f"Выход пользователя {username}",
        {"user": username, "audit": True, "ip": request.remote_addr},
        db_name=db_name,
    )
    return redirect(url_for("auth_web.login"))
