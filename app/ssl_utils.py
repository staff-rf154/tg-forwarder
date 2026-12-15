"""HTTPS: проверка, сохранение сертификата и перезапуск приложения."""
import hashlib
import os
import shutil
import ssl
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import Config

MAX_CERT_SIZE = 1024 * 1024
CERT_MARKER = "-----BEGIN CERTIFICATE-----"
KEY_MARKERS = ("-----BEGIN PRIVATE KEY-----", "-----BEGIN RSA PRIVATE KEY-----")


def _names(entries) -> dict:
    result = {}
    for group in entries or ():
        for key, value in group:
            result[key] = value
    return result


def _cert_time(value):
    if not value:
        return None
    try:
        stamp = ssl.cert_time_to_seconds(value)
        return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return str(value)


def _certificate_info(path: Path) -> dict:
    info = {"exists": path.exists(), "error": None}
    if not path.exists():
        return info
    try:
        decoded = ssl._ssl._test_decode_cert(str(path))
    except Exception as exc:  # повреждённый или неподдерживаемый сертификат
        info["error"] = str(exc)
        return info
    subject = _names(decoded.get("subject"))
    issuer = _names(decoded.get("issuer"))
    info.update(
        {
            "subject": subject.get("commonName") or "",
            "issuer": issuer.get("commonName") or issuer.get("organizationName") or "",
            "not_before": _cert_time(decoded.get("notBefore")),
            "not_after": _cert_time(decoded.get("notAfter")),
            "san": [f"{kind}:{value}" for kind, value in decoded.get("subjectAltName", ())],
        }
    )
    try:
        der = ssl.PEM_cert_to_DER_cert(path.read_text(encoding="utf-8"))
        info["fingerprint_sha256"] = hashlib.sha256(der).hexdigest()
    except Exception:
        info["fingerprint_sha256"] = ""
    return info


def _pair_valid(cert_path: Path, key_path: Path) -> tuple:
    if not cert_path.exists() or not key_path.exists():
        return False, "Файл сертификата или ключа не найден"
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert_path), str(key_path))
        return True, None
    except Exception as exc:
        return False, str(exc)


def status() -> dict:
    cert_path = Config.ssl_cert_path()
    key_path = Config.ssl_key_path()
    valid, error = _pair_valid(cert_path, key_path)
    return {
        "enabled": Config.HTTPS_ENABLED,
        "port": Config.HTTPS_PORT,
        "cert_file": str(cert_path),
        "key_file": str(key_path),
        "key_exists": key_path.exists(),
        "cert": _certificate_info(cert_path),
        "pair_valid": valid,
        "error": error,
        "restart_supported": Path("/.dockerenv").exists(),
    }


def _validate_upload(cert_bytes: bytes, key_bytes: bytes) -> tuple:
    if not cert_bytes or not key_bytes:
        raise ValueError("Нужно передать сертификат и закрытый ключ")
    if len(cert_bytes) > MAX_CERT_SIZE or len(key_bytes) > MAX_CERT_SIZE:
        raise ValueError("Файл сертификата или ключа слишком большой")
    try:
        cert_text = cert_bytes.decode("utf-8")
        key_text = key_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Файлы должны быть в PEM-формате") from exc
    if CERT_MARKER not in cert_text:
        raise ValueError("Сертификат должен быть в PEM-формате")
    if not any(marker in key_text for marker in KEY_MARKERS):
        raise ValueError("Закрытый ключ должен быть в PEM-формате")
    return cert_text, key_text


def save_certificate(cert_bytes: bytes, key_bytes: bytes) -> dict:
    cert_text, key_text = _validate_upload(cert_bytes, key_bytes)
    cert_path = Config.ssl_cert_path()
    key_path = Config.ssl_key_path()
    cert_path.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tmp_cert = cert_path.with_name(f".upload_{stamp}.crt")
    tmp_key = cert_path.with_name(f".upload_{stamp}.key")
    tmp_cert.write_text(cert_text, encoding="utf-8")
    tmp_key.write_text(key_text, encoding="utf-8")
    os.chmod(tmp_key, 0o600)
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(tmp_cert), str(tmp_key))
    except Exception as exc:
        tmp_cert.unlink(missing_ok=True)
        tmp_key.unlink(missing_ok=True)
        raise ValueError(f"Сертификат и ключ не подходят друг другу: {exc}") from exc

    backup_dir = Config.SSL_DIR / "backups" / stamp
    if cert_path.exists() or key_path.exists():
        backup_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(backup_dir, 0o700)
        if cert_path.exists():
            shutil.copy2(cert_path, backup_dir / cert_path.name)
        if key_path.exists():
            shutil.copy2(key_path, backup_dir / key_path.name)

    os.replace(tmp_cert, cert_path)
    os.replace(tmp_key, key_path)
    os.chmod(key_path, 0o600)
    return {"backup": str(backup_dir) if backup_dir.exists() else None}


def restart_supported() -> bool:
    return Path("/.dockerenv").exists()


def schedule_restart(delay: float = 0.8) -> bool:
    if not restart_supported():
        return False
    threading.Timer(delay, lambda: os._exit(0)).start()
    return True
