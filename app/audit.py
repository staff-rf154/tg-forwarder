"""Аудит действий главных администраторов (admin_audit_log)."""
import csv
import io
import json
from datetime import datetime

from . import database


def log_admin_action(
    admin_id: int,
    action: str,
    target_user_id: int = None,
    details: dict = None,
) -> int:
    payload = (
        json.dumps(details, ensure_ascii=False, default=str)
        if details is not None
        else None
    )
    return database.insert_returning_id_system(
        """
        INSERT INTO admin_audit_log (admin_id, action, target_user_id, details)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (admin_id, action, target_user_id, payload),
    )


def _filters(filters: dict):
    where = []
    params = []
    if filters.get("admin_id"):
        where.append("a.admin_id = %s")
        params.append(int(filters["admin_id"]))
    if filters.get("target_user_id"):
        where.append("a.target_user_id = %s")
        params.append(int(filters["target_user_id"]))
    if filters.get("action"):
        where.append("a.action = %s")
        params.append(filters["action"])
    if filters.get("date_from"):
        where.append("a.created_at >= %s::timestamptz")
        params.append(filters["date_from"])
    if filters.get("date_to"):
        where.append("a.created_at <= %s::timestamptz")
        params.append(filters["date_to"])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return clause, params


def query_audit(filters: dict = None, limit: int = 100, offset: int = 0) -> dict:
    filters = filters or {}
    clause, params = _filters(filters)
    total = database.fetch_val_system(
        f"SELECT count(*) FROM admin_audit_log a{clause}", params
    )
    rows = database.fetch_all_system(
        f"""
        SELECT a.id, a.admin_id, a.action, a.target_user_id, a.details,
               a.created_at,
               au.username AS admin_username,
               tu.username AS target_username
        FROM admin_audit_log a
        LEFT JOIN system_users au ON au.id = a.admin_id
        LEFT JOIN system_users tu ON tu.id = a.target_user_id
        {clause}
        ORDER BY a.id DESC LIMIT %s OFFSET %s
        """,
        [*params, limit, offset],
    )
    records = []
    for row in rows:
        item = dict(row)
        item["created_at"] = (
            item["created_at"].isoformat() if item.get("created_at") else None
        )
        records.append(item)
    return {"total": int(total or 0), "records": records}


def export_audit(fmt: str = "csv", filters: dict = None):
    """Возвращает (bytes, mimetype, filename) для скачивания."""
    data = query_audit(filters or {}, limit=100000, offset=0)
    records = data["records"]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    columns = [
        "id",
        "created_at",
        "admin_id",
        "admin_username",
        "action",
        "target_user_id",
        "target_username",
        "details",
    ]
    if fmt == "json":
        payload = json.dumps(
            {"total": data["total"], "records": records},
            ensure_ascii=False,
            indent=2,
            default=str,
        )
        return (
            payload.encode("utf-8"),
            "application/json",
            f"audit_{stamp}.json",
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for record in records:
        details = record.get("details")
        if isinstance(details, (dict, list)):
            details = json.dumps(details, ensure_ascii=False)
        writer.writerow([record.get(col) for col in columns[:-1]] + [details])
    return (
        buffer.getvalue().encode("utf-8-sig"),
        "text/csv",
        f"audit_{stamp}.csv",
    )
