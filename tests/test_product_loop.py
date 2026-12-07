"""Local tests for merchant submit, reviewer approve, and operator select.

Every API test talks to a real server process and a real SQLite file.
Nothing here calls a network service other than 127.0.0.1.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.auth import TEST_TOKENS  # noqa: E402
from backend.db import apply_migration, connect, init_db  # noqa: E402

MERCHANT = "local-test-merchant"
MERCHANT_2 = "local-test-merchant-2"
REVIEWER = "local-test-reviewer"
OPERATOR = "local-test-operator"

PRODUCT_COLUMNS = [
    "id",
    "merchant_id",
    "name",
    "brand",
    "quantity",
    "specification",
    "price",
    "features",
    "source_statement",
    "material",
    "dimensions",
    "weight",
    "fabric",
    "wet_thickness",
    "standard",
    "review_status",
    "created_at",
    "updated_at",
]


def sample_product(**overrides) -> dict:
    payload = {
        "name": "超细纤维清洁布",
        "brand": "示意品牌甲",
        "quantity": "5片/袋",
        "specification": "30 × 30 cm",
        "price": "24.80",
        "features": "吸水快，可重复使用",
        "source_statement": "示意商家所述，未经核验",
        "material": "超细纤维",
        "dimensions": "30 × 30 cm",
        "weight": "约 150 g/袋（5片）",
        "fabric": "超细纤维绒面，无复合层",
        "wet_thickness": "约 0.3 cm",
        "standard": "GB/T ××××",
    }
    payload.update(overrides)
    return payload


class ApiServer:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.proc: subprocess.Popen | None = None
        self.port: int | None = None
        self.stderr_lines: list[str] = []
        self._closed = False
        self._stderr_thread: threading.Thread | None = None
        self._stdout_thread: threading.Thread | None = None
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "backend.server",
                "--db",
                str(db_path),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
            ],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()
        try:
            self.port = self._read_port()
        except Exception:
            self.close()
            raise
        assert self.proc.stdout is not None
        self._stdout_thread = threading.Thread(target=self.proc.stdout.read, daemon=True)
        self._stdout_thread.start()

    def _drain_stderr(self) -> None:
        if self.proc is None or self.proc.stderr is None:
            return
        for line in self.proc.stderr:
            self.stderr_lines.append(line)

    def _read_port(self) -> int:
        assert self.proc is not None and self.proc.stdout is not None
        deadline = time.time() + 10
        while time.time() < deadline:
            if self.proc.poll() is not None:
                time.sleep(0.05)
                raise RuntimeError(
                    f"server exited {self.proc.returncode}: {''.join(self.stderr_lines)}"
                )
            line = self.proc.stdout.readline()
            if line.startswith("LISTENING "):
                return int(line.split()[1])
            if line == "":
                break
        time.sleep(0.05)
        raise RuntimeError(
            f"server did not listen: {''.join(self.stderr_lines)}"
        )

    def request(self, method: str, path: str, token: str | None = None, body=None):
        assert self.port is not None
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        last_error: Exception | None = None
        for _ in range(20):
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    raw = response.read().decode("utf-8")
                    payload = json.loads(raw) if raw else None
                    return response.status, payload
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8")
                payload = json.loads(raw) if raw else None
                return exc.code, payload
            except urllib.error.URLError as exc:
                last_error = exc
                time.sleep(0.05)
        raise AssertionError(
            f"request failed: {last_error}; stderr={''.join(self.stderr_lines)}"
        )

    def request_text(self, method: str, path: str, token: str | None = None) -> tuple[int, str]:
        assert self.port is not None
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if self._stdout_thread is not None:
            self._stdout_thread.join(timeout=1)
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=1)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()


def open_db(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


class ProductLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "app.sqlite"
        self.server = ApiServer(self.db_path)
        self.addCleanup(self.server.close)

    def assert_error(self, status, payload, expected_status: int, code: str) -> None:
        self.assertEqual(status, expected_status, payload)
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["error"]["code"], code)
        self.assertIsInstance(payload["error"]["message"], str)
        self.assertTrue(payload["error"]["message"].strip())

    def create(self, token: str = MERCHANT, **overrides):
        status, payload = self.server.request(
            "POST",
            "/api/merchant/products",
            token,
            sample_product(**overrides),
        )
        self.assertEqual(status, 201, payload)
        return payload["product"]

    def test_01_submit_persists_pending_row(self) -> None:
        body = sample_product(review_status="approved", merchant_id="attacker")
        status, payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, body
        )
        self.assertEqual(status, 201, payload)
        product = payload["product"]
        self.assertEqual(product["review_status"], "pending")
        self.assertEqual(product["merchant_id"], "merchant-test-1")
        self.assertEqual(product["name"], body["name"])
        self.assertEqual(product["price"], "24.80")
        self.assertRegex(product["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

        connection = open_db(self.db_path)
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertTrue(
                {"products", "product_reviews", "selections"} <= tables
            )
            columns = [
                row[1] for row in connection.execute("PRAGMA table_info(products)")
            ]
            self.assertEqual(columns, PRODUCT_COLUMNS)
            row = connection.execute(
                "SELECT * FROM products WHERE id = ?",
                (product["id"],),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["review_status"], "pending")
            self.assertEqual(row["merchant_id"], "merchant-test-1")
            self.assertEqual(row["brand"], "示意品牌甲")
            review_count = connection.execute(
                "SELECT COUNT(*) FROM product_reviews"
            ).fetchone()[0]
            self.assertEqual(review_count, 0)
        finally:
            connection.close()

    def test_02_unreviewed_product_absent_from_selection(self) -> None:
        product = self.create()
        status, payload = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["products"], [])
        self.assertNotIn(product["id"], [item["id"] for item in payload["products"]])

        pending_status, pending = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending)
        self.assertEqual([item["id"] for item in pending["products"]], [product["id"]])

    def test_03_approve_persists_approved_status(self) -> None:
        product = self.create()
        status, payload = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/approve",
            REVIEWER,
            {"note": "信息齐全"},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["product"]["review_status"], "approved")
        self.assertEqual(payload["review"]["decision"], "approved")
        self.assertEqual(payload["review"]["reviewer_id"], "reviewer-test-1")
        self.assertEqual(payload["review"]["product_id"], product["id"])
        self.assertEqual(payload["review"]["note"], "信息齐全")

        connection = open_db(self.db_path)
        try:
            row = connection.execute(
                "SELECT review_status FROM products WHERE id = ?",
                (product["id"],),
            ).fetchone()
            self.assertEqual(row["review_status"], "approved")
            review = connection.execute(
                "SELECT * FROM product_reviews WHERE product_id = ?",
                (product["id"],),
            ).fetchone()
            self.assertEqual(review["decision"], "approved")
            self.assertEqual(review["reviewer_id"], "reviewer-test-1")
            self.assertEqual(review["note"], "信息齐全")
        finally:
            connection.close()

    def test_04_approved_product_appears_in_selection(self) -> None:
        pending = self.create(name="仍待审核的抹布")
        approved = self.create(name="已通过的清洁布")
        status, payload = self.server.request(
            "POST",
            f"/api/platform/products/{approved['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(status, 200, payload)

        list_status, listed = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(list_status, 200, listed)
        ids = [item["id"] for item in listed["products"]]
        self.assertEqual(ids, [approved["id"]])
        self.assertNotIn(pending["id"], ids)
        self.assertTrue(
            all(item["review_status"] == "approved" for item in listed["products"])
        )

    def test_05_operator_select_persists_selection_row(self) -> None:
        product = self.create()
        approve_status, approved = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(approve_status, 200, approved)
        status, payload = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["selection"]["product_id"], product["id"])
        self.assertEqual(payload["selection"]["operator_id"], "operator-test-1")
        self.assertRegex(
            payload["selection"]["selected_at"],
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$",
        )
        self.assertEqual(payload["product"]["review_status"], "approved")

        connection = open_db(self.db_path)
        try:
            row = connection.execute(
                "SELECT * FROM selections WHERE product_id = ?",
                (product["id"],),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["operator_id"], "operator-test-1")
            self.assertEqual(row["selected_at"], payload["selection"]["selected_at"])
            count = connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            connection.close()

    def test_06_role_and_auth_enforced(self) -> None:
        product = self.create()
        self.create(MERCHANT_2, name="第二家商家的商品")

        own_status, own = self.server.request(
            "GET", "/api/merchant/products", MERCHANT
        )
        self.assertEqual(own_status, 200, own)
        self.assertEqual([item["merchant_id"] for item in own["products"]], ["merchant-test-1"])

        other_status, other = self.server.request(
            "GET", f"/api/merchant/products/{product['id']}", MERCHANT_2
        )
        self.assert_error(other_status, other, 404, "not_found")

        before = self._counts()

        cases = [
            ("POST", "/api/merchant/products", None, sample_product(), 401, "unauthorized"),
            ("GET", "/api/platform/products?status=pending", None, None, 401, "unauthorized"),
            ("POST", f"/api/platform/products/{product['id']}/approve", None, {}, 401, "unauthorized"),
            ("GET", "/api/products/selection", None, None, 401, "unauthorized"),
            ("POST", f"/api/platform/products/{product['id']}/select", None, {}, 401, "unauthorized"),
            ("POST", "/api/merchant/products", "not-a-real-token", sample_product(), 401, "unauthorized"),
            ("POST", f"/api/platform/products/{product['id']}/approve", MERCHANT, {}, 403, "forbidden"),
            ("POST", f"/api/platform/products/{product['id']}/select", MERCHANT, {}, 403, "forbidden"),
            ("POST", f"/api/platform/products/{product['id']}/approve", OPERATOR, {}, 403, "forbidden"),
            ("GET", "/api/platform/products?status=pending", OPERATOR, None, 403, "forbidden"),
            ("POST", "/api/merchant/products", REVIEWER, sample_product(), 403, "forbidden"),
            ("POST", f"/api/platform/products/{product['id']}/select", REVIEWER, {}, 403, "forbidden"),
            ("GET", "/api/products/selection", REVIEWER, None, 403, "forbidden"),
            ("GET", "/api/merchant/products", REVIEWER, None, 403, "forbidden"),
            ("POST", "/api/merchant/products", OPERATOR, sample_product(), 403, "forbidden"),
        ]
        for method, path, token, body, expected_status, code in cases:
            status, payload = self.server.request(method, path, token, body)
            self.assert_error(status, payload, expected_status, code)

        after = self._counts()
        self.assertEqual(after, before)
        connection = open_db(self.db_path)
        try:
            status_row = connection.execute(
                "SELECT review_status FROM products WHERE id = ?",
                (product["id"],),
            ).fetchone()
            self.assertEqual(status_row["review_status"], "pending")
            product_count = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            self.assertEqual(product_count, 2)
        finally:
            connection.close()

    def test_07_invalid_transitions_do_not_duplicate(self) -> None:
        approved = self.create(name="待重复审核")
        first_status, first = self.server.request(
            "POST",
            f"/api/platform/products/{approved['id']}/approve",
            REVIEWER,
            {"note": "第一次通过"},
        )
        self.assertEqual(first_status, 200, first)
        updated_at = first["product"]["updated_at"]

        again_status, again = self.server.request(
            "POST",
            f"/api/platform/products/{approved['id']}/approve",
            REVIEWER,
            {"note": "第二次不该写入"},
        )
        self.assert_error(again_status, again, 409, "already_approved")
        self.assertIn("重复", again["error"]["message"])

        pending = self.create(name="尚未通过")
        select_pending_status, select_pending = self.server.request(
            "POST",
            f"/api/platform/products/{pending['id']}/select",
            OPERATOR,
            {},
        )
        self.assert_error(select_pending_status, select_pending, 409, "not_approved")
        self.assertIn("审核通过", select_pending["error"]["message"])

        select_status, selected = self.server.request(
            "POST",
            f"/api/platform/products/{approved['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(select_status, 200, selected)
        select_again_status, select_again = self.server.request(
            "POST",
            f"/api/platform/products/{approved['id']}/select",
            OPERATOR,
            {},
        )
        self.assert_error(select_again_status, select_again, 409, "already_selected")

        rejected_id = self._insert_status("rejected")
        reject_approve_status, reject_approve = self.server.request(
            "POST",
            f"/api/platform/products/{rejected_id}/approve",
            REVIEWER,
            {},
        )
        self.assert_error(reject_approve_status, reject_approve, 409, "invalid_transition")
        self.assertIn("rejected", reject_approve["error"]["message"])
        reject_select_status, reject_select = self.server.request(
            "POST",
            f"/api/platform/products/{rejected_id}/select",
            OPERATOR,
            {},
        )
        self.assert_error(reject_select_status, reject_select, 409, "not_approved")

        connection = open_db(self.db_path)
        try:
            reviews = connection.execute(
                "SELECT note FROM product_reviews WHERE product_id = ?",
                (approved["id"],),
            ).fetchall()
            self.assertEqual(len(reviews), 1)
            self.assertEqual(reviews[0]["note"], "第一次通过")
            still = connection.execute(
                "SELECT review_status, updated_at FROM products WHERE id = ?",
                (approved["id"],),
            ).fetchone()
            self.assertEqual(still["review_status"], "approved")
            self.assertEqual(still["updated_at"], updated_at)
            pending_row = connection.execute(
                "SELECT review_status FROM products WHERE id = ?",
                (pending["id"],),
            ).fetchone()
            self.assertEqual(pending_row["review_status"], "pending")
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM selections WHERE product_id = ?",
                    (pending["id"],),
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM selections WHERE product_id = ?",
                    (approved["id"],),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM product_reviews WHERE product_id = ?",
                    (rejected_id,),
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM selections WHERE product_id = ?",
                    (rejected_id,),
                ).fetchone()[0],
                0,
            )
        finally:
            connection.close()

    def test_08_data_survives_process_restart(self) -> None:
        product = self.create(name="重启后仍在")
        approve_status, approved = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/approve",
            REVIEWER,
            {"note": "重启前通过"},
        )
        self.assertEqual(approve_status, 200, approved)
        select_status, selected = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(select_status, 200, selected)
        self.server.close()
        self.assertIsNotNone(self.server.proc)
        self.assertIsNotNone(self.server.proc.poll())

        connection = open_db(self.db_path)
        try:
            row = connection.execute(
                "SELECT review_status FROM products WHERE id = ?",
                (product["id"],),
            ).fetchone()
            self.assertEqual(row["review_status"], "approved")
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM product_reviews").fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0],
                1,
            )
        finally:
            connection.close()

        restarted = ApiServer(self.db_path)
        self.addCleanup(restarted.close)
        list_status, listed = restarted.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(list_status, 200, listed)
        self.assertEqual([item["id"] for item in listed["products"]], [product["id"]])
        self.assertEqual(listed["products"][0]["name"], "重启后仍在")
        self.assertEqual(
            listed["products"][0]["selected_at"],
            selected["selection"]["selected_at"],
        )
        pending_status, pending = restarted.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending)
        self.assertEqual(pending["products"], [])

    def test_09_requery_shows_selected_at_and_repeat_select_conflicts(self) -> None:
        waiting = self.create(name="尚未选品")
        chosen = self.create(name="准备选品")
        for product in (waiting, chosen):
            status, payload = self.server.request(
                "POST",
                f"/api/platform/products/{product['id']}/approve",
                REVIEWER,
                {},
            )
            self.assertEqual(status, 200, payload)

        status, listed = self.server.request("GET", "/api/products/selection", OPERATOR)
        self.assertEqual(status, 200, listed)
        by_id = {item["id"]: item for item in listed["products"]}
        self.assertIsNone(by_id[waiting["id"]]["selected_at"])
        self.assertIsNone(by_id[chosen["id"]]["selected_at"])

        status, selected = self.server.request(
            "POST",
            f"/api/platform/products/{chosen['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(status, 200, selected)
        selected_at = selected["selection"]["selected_at"]

        status, again = self.server.request("GET", "/api/products/selection", OPERATOR)
        self.assertEqual(status, 200, again)
        by_id = {item["id"]: item for item in again["products"]}
        self.assertEqual(by_id[chosen["id"]]["selected_at"], selected_at)
        self.assertIsNone(by_id[waiting["id"]]["selected_at"])

        status, conflict = self.server.request(
            "POST",
            f"/api/platform/products/{chosen['id']}/select",
            OPERATOR,
            {},
        )
        self.assert_error(status, conflict, 409, "already_selected")

        connection = open_db(self.db_path)
        try:
            rows = connection.execute(
                "SELECT selected_at FROM selections WHERE product_id = ?",
                (chosen["id"],),
            ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["selected_at"], selected_at)
            untouched = connection.execute(
                "SELECT COUNT(*) FROM selections WHERE product_id = ?",
                (waiting["id"],),
            ).fetchone()[0]
            self.assertEqual(untouched, 0)
        finally:
            connection.close()

    def test_10_operator_page_disables_button_from_selected_at(self) -> None:
        status, html = self.server.request_text("GET", "/operator/select")
        self.assertEqual(status, 200)
        self.assertIn("function isAlreadySelected(product)", html)
        self.assertIn("button.disabled = chosen", html)
        self.assertNotIn("sessionStorage", html)
        self.assertNotIn("localStorage", html)

    def _counts(self) -> tuple[int, int, int]:
        connection = open_db(self.db_path)
        try:
            products = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            reviews = connection.execute(
                "SELECT COUNT(*) FROM product_reviews"
            ).fetchone()[0]
            selections = connection.execute(
                "SELECT COUNT(*) FROM selections"
            ).fetchone()[0]
            return products, reviews, selections
        finally:
            connection.close()

    def _insert_status(self, review_status: str) -> int:
        now = "2026-01-01T00:00:00Z"
        connection = open_db(self.db_path)
        try:
            cursor = connection.execute(
                """
                INSERT INTO products (
                    merchant_id, name, brand, quantity, specification, price, features,
                    source_statement, material, dimensions, weight, fabric, wet_thickness,
                    standard, review_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "merchant-test-1",
                    "状态约束商品",
                    "示意品牌",
                    "1片",
                    "1 cm",
                    "1.00",
                    "特点",
                    "示意来源",
                    "材质",
                    "尺寸",
                    "重量",
                    "面料",
                    "厚度",
                    "GB/T ××××",
                    review_status,
                    now,
                    now,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid)
        finally:
            connection.close()


class SchemaTests(unittest.TestCase):
    def test_documented_tokens_are_local_fixtures(self) -> None:
        self.assertEqual(TEST_TOKENS[MERCHANT], {"role": "merchant", "id": "merchant-test-1"})
        self.assertEqual(
            TEST_TOKENS[MERCHANT_2], {"role": "merchant", "id": "merchant-test-2"}
        )
        self.assertEqual(
            TEST_TOKENS[REVIEWER],
            {"role": "platform_reviewer", "id": "reviewer-test-1"},
        )
        self.assertEqual(
            TEST_TOKENS[OPERATOR],
            {"role": "platform_operator", "id": "operator-test-1"},
        )

    def test_schema_accepts_rejected_and_rejects_unknown_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "schema.sqlite"
            self._migrate(db_path)
            connection = sqlite3.connect(db_path)
            try:
                self._insert(connection, "rejected")
                with self.assertRaises(sqlite3.IntegrityError):
                    self._insert(connection, "published")
                connection.rollback()
                review_columns = [
                    row[1]
                    for row in connection.execute("PRAGMA table_info(product_reviews)")
                ]
                selection_columns = [
                    row[1]
                    for row in connection.execute("PRAGMA table_info(selections)")
                ]
                self.assertEqual(
                    review_columns,
                    ["id", "product_id", "reviewer_id", "decision", "note", "reviewed_at"],
                )
                self.assertEqual(
                    selection_columns,
                    ["id", "product_id", "operator_id", "selected_at"],
                )
            finally:
                connection.close()

    def test_two_connections_initialize_the_same_database(self) -> None:
        for _ in range(8):
            with tempfile.TemporaryDirectory() as tmp:
                db_path = str(Path(tmp) / "concurrent.sqlite")
                barrier = threading.Barrier(2)
                errors: list[BaseException] = []

                def run() -> None:
                    try:
                        barrier.wait(timeout=5)
                        init_db(db_path)
                    except BaseException as exc:  # noqa: BLE001
                        errors.append(exc)

                threads = [
                    threading.Thread(target=run),
                    threading.Thread(target=run),
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=15)
                    self.assertFalse(thread.is_alive())
                self.assertEqual(errors, [])

                connection = sqlite3.connect(db_path)
                try:
                    versions = [
                        row[0]
                        for row in connection.execute(
                            "SELECT version FROM schema_migrations"
                        )
                    ]
                    self.assertEqual(versions, ["001_init"])
                    names = {
                        row[0]
                        for row in connection.execute(
                            "SELECT name FROM sqlite_master WHERE type = 'table'"
                        )
                    }
                    self.assertTrue(
                        {"products", "product_reviews", "selections"} <= names
                    )
                    columns = [
                        row[1]
                        for row in connection.execute("PRAGMA table_info(products)")
                    ]
                    self.assertEqual(columns, PRODUCT_COLUMNS)
                finally:
                    connection.close()

    def test_failed_migration_rolls_back_partial_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "partial.sqlite"
            connection = connect(str(db_path))
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    apply_migration(
                        connection,
                        "bad",
                        [
                            "CREATE TABLE half_done (id INTEGER PRIMARY KEY)",
                            "INSERT INTO missing_table (id) VALUES (1)",
                        ],
                        "2026-01-01T00:00:00Z",
                    )
            finally:
                connection.close()

            connection = sqlite3.connect(db_path)
            try:
                names = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                self.assertNotIn("half_done", names)
                if "schema_migrations" in names:
                    versions = [
                        row[0]
                        for row in connection.execute(
                            "SELECT version FROM schema_migrations"
                        )
                    ]
                    self.assertEqual(versions, [])
            finally:
                connection.close()

            init_db(str(db_path))
            connection = sqlite3.connect(db_path)
            try:
                versions = [
                    row[0]
                    for row in connection.execute(
                        "SELECT version FROM schema_migrations ORDER BY version"
                    )
                ]
                self.assertEqual(versions, ["001_init"])
                names = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                self.assertTrue(
                    {"products", "product_reviews", "selections"} <= names
                )
                self.assertNotIn("half_done", names)
            finally:
                connection.close()

    def test_migrate_twice_keeps_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "twice.sqlite"
            self._migrate(db_path)
            connection = sqlite3.connect(db_path)
            try:
                self._insert(connection, "pending")
                connection.commit()
            finally:
                connection.close()
            self._migrate(db_path)
            connection = sqlite3.connect(db_path)
            try:
                count = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
                status = connection.execute(
                    "SELECT review_status FROM products"
                ).fetchone()[0]
                version = connection.execute(
                    "SELECT version FROM schema_migrations"
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(count, 1)
            self.assertEqual(status, "pending")
            self.assertEqual(version, "001_init")

    def _migrate(self, db_path: Path) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "backend.migrate", "--db", str(db_path)],
            cwd=str(REPO_ROOT),
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("schema applied", completed.stdout)

    def _insert(self, connection: sqlite3.Connection, review_status: str) -> None:
        now = "2026-01-01T00:00:00Z"
        connection.execute(
            """
            INSERT INTO products (
                merchant_id, name, brand, quantity, specification, price, features,
                source_statement, material, dimensions, weight, fabric, wet_thickness,
                standard, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "merchant-test-1",
                "建表检查",
                "示意品牌",
                "1片",
                "1 cm",
                "1.00",
                "特点",
                "示意来源",
                "材质",
                "尺寸",
                "重量",
                "面料",
                "厚度",
                "GB/T ××××",
                review_status,
                now,
                now,
            ),
        )


if __name__ == "__main__":
    unittest.main()
