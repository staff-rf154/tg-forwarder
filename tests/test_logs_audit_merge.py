"""Тесты задания 026: «Журнал действий» объединён со страницей «Логи»."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestLogsAuditMerge(unittest.TestCase):
    def test_nav_has_no_separate_audit_item(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertNotIn("admin_pages.audit_page", base)
        self.assertNotIn(">Журнал действий</a>", base)
        self.assertIn("main.logs_page", base)

    def test_logs_page_has_admin_audit_tab_and_filters(self):
        html = (ROOT / "templates" / "logs.html").read_text(encoding="utf-8")
        self.assertIn("{% if current_user.role == 'main_admin' %}", html)
        for token in (
            'data-tab="audit"',
            "Журнал действий",
            'id="audit-filters"',
            'id="f-action"',
            'id="f-admin"',
            'id="f-target"',
            'id="f-from"',
            'id="f-to"',
            'id="btn-filter"',
            'id="btn-csv"',
            'id="btn-json"',
            "/api/admin/audit/export?format=csv",
        ):
            self.assertIn(token, html)

    def test_logs_script_loads_admin_audit(self):
        script = (ROOT / "static/js/logs.js").read_text(encoding="utf-8")
        for token in (
            "/api/admin/audit?",
            "/api/admin/audit/export?",
            "async function loadAdminAudit()",
            "function updateAuditExport()",
            "renderDetails(row.details)",
            "actionLabel(row.action)",
            "hasAdminAudit()",
            "new URLSearchParams(window.location.search).get('tab')",
        ):
            self.assertIn(token, script)
        self.assertIn("/api/logs?", script)
        self.assertIn("audit", script)

    def test_audit_route_redirects_to_logs(self):
        source = (ROOT / "app" / "api" / "admin.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            'redirect(url_for("main.logs_page") + "?tab=audit")', source
        )
        self.assertFalse(
            (ROOT / "templates" / "admin" / "audit.html").exists()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
