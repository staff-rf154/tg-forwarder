"""Точка входа: Flask + SocketIO, только HTTPS."""
import ssl

from app import create_app, socketio
from app.config import Config

app = create_app()


def _ssl_context():
    if not Config.HTTPS_ENABLED:
        return None
    cert_path = Config.ssl_cert_path()
    key_path = Config.ssl_key_path()
    if not cert_path.exists() or not key_path.exists():
        raise SystemExit(
            f"HTTPS включён, но сертификат или ключ не найдены: "
            f"{cert_path}, {key_path}. Запустите install.sh."
        )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(str(cert_path), str(key_path))
    except Exception as exc:
        raise SystemExit(f"Не удалось загрузить сертификат HTTPS: {exc}") from exc
    return context


if __name__ == "__main__":
    socketio.run(
        app,
        host="0.0.0.0",
        port=Config.BIND_PORT,
        ssl_context=_ssl_context(),
        allow_unsafe_werkzeug=True,
    )
