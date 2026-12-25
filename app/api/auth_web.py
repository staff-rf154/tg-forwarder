"""Авторизация веб-интерфейса (Flask-Login)."""
import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .. import audit, database, password_reset
from ..models.user import User

auth_web_bp = Blueprint("auth_web", __name__)
log = logging.getLogger("auth_web")

RESET_REQUEST_MESSAGE = (
    "Если логин верный и к аккаунту привязан Telegram, код отправлен. "
    "Если код не приходит или Telegram не привязан — обратитесь к администратору."
)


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


@auth_web_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    username = (
        request.form.get("username") or request.args.get("username") or ""
    ).strip()
    if request.method == "POST":
        if not username:
            flash("Укажите логин", "error")
            return render_template(
                "password_reset.html", step="request", username=username
            )
        user = User.find_by_username(username)
        if user and user.is_active and password_reset.can_request_code(user.id):
            code = password_reset.create_code(user.id)
            if not password_reset.send_code_telegram(user, code):
                password_reset.invalidate_codes(user.id)
                log.warning(
                    "Код восстановления не отправлен пользователю %s", user.id
                )
        flash(RESET_REQUEST_MESSAGE, "info")
        return redirect(
            url_for("auth_web.reset_password", username=username)
        )
    return render_template(
        "password_reset.html", step="request", username=username
    )


@auth_web_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    username = (
        request.form.get("username") or request.args.get("username") or ""
    ).strip()
    if request.method == "POST":
        code = (request.form.get("code") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("password_confirm") or ""
        if not username or not code:
            flash("Укажите логин и код из Telegram", "error")
            return render_template(
                "password_reset.html", step="reset", username=username
            )
        if not password:
            flash("Укажите новый пароль", "error")
            return render_template(
                "password_reset.html", step="reset", username=username
            )
        if password != confirm:
            flash("Пароли не совпадают", "error")
            return render_template(
                "password_reset.html", step="reset", username=username
            )
        user = User.find_by_username(username) if username else None
        if (
            not user
            or not user.is_active
            or not password_reset.reset_password(user, code, password)
        ):
            flash("Неверный или истёкший код", "error")
            return render_template(
                "password_reset.html", step="reset", username=username
            )
        try:
            audit.log_admin_action(
                None,
                "password_reset",
                target_user_id=user.id,
                details={"username": username, "ip": request.remote_addr},
            )
            database.log_event(
                "INFO",
                f"Восстановлен пароль пользователя {username}",
                {"user": username, "audit": True, "ip": request.remote_addr},
                db_name=user.db_name,
            )
        except Exception:
            log.exception("Не удалось записать восстановление пароля в журнал")
        flash("Пароль изменён. Войдите с новым паролем.", "success")
        return redirect(url_for("auth_web.login"))
    return render_template("password_reset.html", step="reset", username=username)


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
