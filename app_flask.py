"""Точка входа: Flask + SocketIO, только HTTPS."""
import ssl

from werkzeug.serving import ThreadedWSGIServer, make_server

from app import create_app
from app.config import Config

app = create_app()

# Сколько секунд ждём завершения TLS-рукопожатия, прежде чем закрыть
# соединение. Защищает от «зависших» клиентов, которые подключаются,
# но не присылают данные.
TLS_HANDSHAKE_TIMEOUT = 10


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


class _TLSServer(ThreadedWSGIServer):
    """Werkzeug-сервер с TLS-рукопожатием в отдельном потоке.

    Штатный Werkzeug выполняет handshake в основном потоке accept-loop,
    поэтому одно зависшее подключение блокирует весь веб-сервер. Здесь
    «сырой» сокет принимается сразу, а TLS-рукопожатие с таймаутом
    выполняется в потоке обработки соединения.
    """

    def __init__(self, host, port, wsgi_app, ssl_context):
        self._tls_context = ssl_context
        super().__init__(host, port, wsgi_app, ssl_context=None)
        self.ssl_context = ssl_context

    def get_request(self):
        return self.socket.accept()

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(TLS_HANDSHAKE_TIMEOUT)
            tls_socket = self._tls_context.wrap_socket(request, server_side=True)
            tls_socket.settimeout(None)
        except Exception:
            self.shutdown_request(request)
            return
        try:
            self.finish_request(tls_socket, client_address)
        except Exception:
            self.handle_error(tls_socket, client_address)
        finally:
            self.shutdown_request(tls_socket)


def _make_server():
    context = _ssl_context()
    if context is None:
        return make_server("0.0.0.0", Config.BIND_PORT, app, threaded=True)
    return _TLSServer("0.0.0.0", Config.BIND_PORT, app, context)


if __name__ == "__main__":
    _make_server().serve_forever()
