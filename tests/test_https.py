"""Тесты HTTPS, SSL-настроек и установки (задание 013)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestHttpsConfig(unittest.TestCase):
    def test_config_has_https_settings(self):
        source = (ROOT / "app/config.py").read_text(encoding="utf-8")
        for marker in (
            "HTTPS_ENABLED",
            "HTTPS_PORT",
            "BIND_PORT",
            "SSL_CERT_FILE",
            "SSL_KEY_FILE",
            "ssl_cert_path",
            "ssl_key_path",
            "SESSION_COOKIE_SECURE",
            "REMEMBER_COOKIE_SECURE",
            "PREFERRED_URL_SCHEME",
        ):
            self.assertIn(marker, source)

    def test_entrypoint_uses_tls(self):
        source = (ROOT / "app_flask.py").read_text(encoding="utf-8")
        self.assertIn("ssl.SSLContext", source)
        self.assertIn("load_cert_chain", source)
        self.assertIn("ssl_context=", source)
        self.assertIn("HTTPS включён", source)

    def test_only_https_port_is_published(self):
        source = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("${HTTPS_PORT:-8443}:8000", source)
        self.assertIn("./ssl:/app/ssl", source)
        self.assertNotIn("APP_PORT", source)


class TestSslUtils(unittest.TestCase):
    def test_utils_validate_and_backup(self):
        source = (ROOT / "app/ssl_utils.py").read_text(encoding="utf-8")
        for marker in (
            "load_cert_chain",
            "BEGIN CERTIFICATE",
            "BEGIN PRIVATE KEY",
            "backup",
            "MAX_CERT_SIZE",
            "fingerprint_sha256",
            "schedule_restart",
        ):
            self.assertIn(marker, source)

    def test_admin_api_is_protected(self):
        source = (ROOT / "app/api/admin.py").read_text(encoding="utf-8")
        self.assertIn('@admin_api_bp.route("/ssl")', source)
        self.assertIn('@admin_api_bp.route("/ssl", methods=["POST"])', source)
        self.assertIn('@admin_api_bp.route("/ssl/restart", methods=["POST"])', source)
        self.assertIn("save_certificate", source)
        self.assertIn("main_admin_required", source)

    def test_admin_page_has_upload_form(self):
        source = (ROOT / "templates/admin/system_settings.html").read_text(
            encoding="utf-8"
        )
        for marker in (
            'id="ssl-form"',
            'id="ssl-cert"',
            'id="ssl-key"',
            'id="ssl-restart"',
            "/api/admin/ssl",
            "HTTPS и сертификат",
        ):
            self.assertIn(marker, source)


class TestInstallScript(unittest.TestCase):
    def test_install_asks_https_and_certificate(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        for marker in (
            "Порт HTTPS",
            "самоподписанный",
            "указать файлы",
            "SSL_MODE",
            "SSL_CERT_PATH",
            "SSL_KEY_PATH",
            "generate_self_signed",
            "install_cert_files",
            "openssl req -x509",
            "ssl_pair_valid",
        ):
            self.assertIn(marker, source)
        self.assertNotIn("APP_PORT=", source)

    def test_gitignore_excludes_ssl(self):
        source = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("ssl/", source)

    def test_readme_documents_https(self):
        source = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://localhost:8443", source)
        self.assertIn("HTTPS и сертификат", source)
        self.assertIn("SSL_MODE=files", source)


if __name__ == "__main__":
    unittest.main()
