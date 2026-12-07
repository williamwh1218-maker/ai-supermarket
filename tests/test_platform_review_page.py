"""Local tests for the platform review page served by the API process.

The page is exercised through the same local server and temporary SQLite file
as the product loop. Nothing here calls a host other than 127.0.0.1.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_product_loop import (  # noqa: E402
    MERCHANT,
    OPERATOR,
    REVIEWER,
    ApiServer,
    open_db,
    sample_product,
)


class PlatformReviewPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "app.sqlite"
        self.server = ApiServer(self.db_path)
        self.addCleanup(self.server.close)

    def assert_error(self, status, payload, expected_status: int, code: str) -> str:
        self.assertEqual(status, expected_status, payload)
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["error"]["code"], code)
        message = payload["error"]["message"]
        self.assertIsInstance(message, str)
        self.assertTrue(message.strip())
        self.assertNotIn("已通过", message)
        return message

    def page_html(self) -> str:
        status, html = self.server.request_text("GET", "/platform/review")
        self.assertEqual(status, 200)
        self.assertIn("text/html", self._content_type("/platform/review"))
        return html

    def _content_type(self, path: str) -> str:
        import urllib.request

        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}{path}",
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.headers.get("Content-Type", "")

    def review_rows(self, product_id: int) -> list:
        connection = open_db(self.db_path)
        try:
            return connection.execute(
                """
                SELECT product_id, reviewer_id, decision, note
                FROM product_reviews
                WHERE product_id = ?
                ORDER BY id ASC
                """,
                (product_id,),
            ).fetchall()
        finally:
            connection.close()

    def test_01_review_route_serves_real_page(self) -> None:
        html = self.page_html()
        self.assertIn('value="local-test-reviewer"', html)
        self.assertIn('id="pendingBody"', html)
        self.assertIn('<tbody id="pendingBody"></tbody>', html)
        self.assertIn("fetch('/api/platform/products?status=pending'", html)
        self.assertIn(
            "fetch('/api/platform/products/' + productId + '/approve'",
            html,
        )
        self.assertIn("method: 'POST'", html)
        self.assertIn("body: '{}'", html)
        self.assertIn("if (!token) return {};", html)
        self.assertIn("payload.error.message", html)
        self.assertIn("payload.product.review_status", html)
        self.assertIn("暂无待审核商品。商家在提报页提交审核后，这里会出现待审项。", html)
        self.assertIn("服务不可用，待审核列表没有加载成功。", html)
        self.assertIn("服务不可用，审核没有成功。", html)
        self.assertIn("source_statement", html)
        self.assertIn("wet_thickness", html)
        self.assertIn("dimensions", html)
        self.assertNotIn("竹纤维洗碗巾", html)
        self.assertNotIn("innerHTML", html)
        success_at = html.find("已通过。商品编号 ")
        failure_at = html.find("if (!response.ok || !payload || !payload.product")
        self.assertGreater(failure_at, 0)
        self.assertGreater(success_at, failure_at)
        self.assertGreater(html.find("await loadProducts()", success_at), success_at)

        prototype = (REPO_ROOT / "platform-review-layout.html").read_text(encoding="utf-8")
        self.assertIn("竹纤维洗碗巾", prototype)
        self.assertIn("界面示意，非真实后台", prototype)

        post_status, post_payload = self.server.request(
            "POST", "/platform/review", REVIEWER, {}
        )
        self.assert_error(post_status, post_payload, 405, "method_not_allowed")

        merchant_status, merchant_html = self.server.request_text("GET", "/merchant")
        self.assertEqual(merchant_status, 200)
        self.assertIn("fetch('/api/merchant/products'", merchant_html)
        self.assertIn('value="local-test-merchant"', merchant_html)

        operator_status, operator_html = self.server.request_text("GET", "/operator/select")
        self.assertEqual(operator_status, 200)
        self.assertIn("function isAlreadySelected(product)", operator_html)
        self.assertIn("local-test-operator", operator_html)
        self.assertIn('fetch("/api/products/selection"', operator_html)

    def test_02_approve_removes_pending_and_exposes_selection(self) -> None:
        created_status, created = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name="待审核清洁布"),
        )
        self.assertEqual(created_status, 201, created)
        product = created["product"]
        self.assertEqual(product["review_status"], "pending")

        pending_status, pending = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending)
        self.assertEqual([item["id"] for item in pending["products"]], [product["id"]])
        self.assertEqual(pending["products"][0]["name"], "待审核清洁布")
        self.assertEqual(pending["products"][0]["brand"], product["brand"])
        self.assertEqual(pending["products"][0]["price"], product["price"])
        self.assertEqual(pending["products"][0]["source_statement"], product["source_statement"])

        before_selection_status, before_selection = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(before_selection_status, 200, before_selection)
        self.assertNotIn(
            product["id"],
            [item["id"] for item in before_selection["products"]],
        )

        approve_status, approved = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(approve_status, 200, approved)
        self.assertEqual(approved["product"]["id"], product["id"])
        self.assertEqual(approved["product"]["review_status"], "approved")
        self.assertEqual(approved["review"]["decision"], "approved")
        self.assertEqual(approved["review"]["reviewer_id"], "reviewer-test-1")
        self.assertIsNone(approved["review"]["note"])

        pending_after_status, pending_after = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_after_status, 200, pending_after)
        self.assertNotIn(
            product["id"],
            [item["id"] for item in pending_after["products"]],
        )

        selection_status, selection = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(selection_status, 200, selection)
        listed = {item["id"]: item for item in selection["products"]}
        self.assertIn(product["id"], listed)
        self.assertEqual(listed[product["id"]]["name"], "待审核清洁布")
        self.assertIsNone(listed[product["id"]]["selected_at"])
        self.assertEqual(listed[product["id"]]["review_status"], "approved")

        merchant_status, merchant_rows = self.server.request(
            "GET", "/api/merchant/products", MERCHANT
        )
        self.assertEqual(merchant_status, 200, merchant_rows)
        self.assertEqual(
            [item["id"] for item in merchant_rows["products"]],
            [product["id"]],
        )
        self.assertEqual(merchant_rows["products"][0]["review_status"], "approved")

        again_status, again = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name="审核后仍可提报"),
        )
        self.assertEqual(again_status, 201, again)
        self.assertEqual(again["product"]["review_status"], "pending")

    def test_03_repeat_approve_conflicts_without_a_second_review_row(self) -> None:
        created_status, created = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name="不可重复通过"),
        )
        self.assertEqual(created_status, 201, created)
        product_id = created["product"]["id"]

        first_status, first = self.server.request(
            "POST",
            f"/api/platform/products/{product_id}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(first_status, 200, first)
        self.assertEqual(len(self.review_rows(product_id)), 1)

        again_status, again = self.server.request(
            "POST",
            f"/api/platform/products/{product_id}/approve",
            REVIEWER,
            {},
        )
        message = self.assert_error(again_status, again, 409, "already_approved")
        self.assertIn("重复", message)
        rows = self.review_rows(product_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["decision"], "approved")
        self.assertEqual(rows[0]["reviewer_id"], "reviewer-test-1")
        self.assertIsNone(rows[0]["note"])

        html = self.page_html()
        self.assertIn("errorMessage(payload)", html)
        self.assertLess(
            html.find("errorEl.textContent = errorMessage(payload);"),
            html.find("已通过。商品编号 "),
        )

    def test_04_missing_wrong_and_forbidden_tokens_return_api_errors(self) -> None:
        created_status, created = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name="权限检查商品"),
        )
        self.assertEqual(created_status, 201, created)
        product_id = created["product"]["id"]
        approve_path = f"/api/platform/products/{product_id}/approve"

        missing_list_status, missing_list = self.server.request(
            "GET", "/api/platform/products?status=pending", None
        )
        missing_list_message = self.assert_error(
            missing_list_status, missing_list, 401, "unauthorized"
        )
        self.assertIn("认证", missing_list_message)

        missing_approve_status, missing_approve = self.server.request(
            "POST", approve_path, None, {}
        )
        missing_approve_message = self.assert_error(
            missing_approve_status, missing_approve, 401, "unauthorized"
        )
        self.assertIn("认证", missing_approve_message)

        wrong_list_status, wrong_list = self.server.request(
            "GET", "/api/platform/products?status=pending", "not-a-real-token"
        )
        wrong_list_message = self.assert_error(
            wrong_list_status, wrong_list, 401, "unauthorized"
        )
        self.assertIn("无效", wrong_list_message)

        wrong_approve_status, wrong_approve = self.server.request(
            "POST", approve_path, "not-a-real-token", {}
        )
        wrong_approve_message = self.assert_error(
            wrong_approve_status, wrong_approve, 401, "unauthorized"
        )
        self.assertIn("无效", wrong_approve_message)

        merchant_list_status, merchant_list = self.server.request(
            "GET", "/api/platform/products?status=pending", MERCHANT
        )
        merchant_list_message = self.assert_error(
            merchant_list_status, merchant_list, 403, "forbidden"
        )
        self.assertIn("无权", merchant_list_message)

        operator_list_status, operator_list = self.server.request(
            "GET", "/api/platform/products?status=pending", OPERATOR
        )
        self.assert_error(operator_list_status, operator_list, 403, "forbidden")

        merchant_approve_status, merchant_approve = self.server.request(
            "POST", approve_path, MERCHANT, {}
        )
        merchant_approve_message = self.assert_error(
            merchant_approve_status, merchant_approve, 403, "forbidden"
        )
        self.assertIn("无权", merchant_approve_message)

        operator_approve_status, operator_approve = self.server.request(
            "POST", approve_path, OPERATOR, {}
        )
        self.assert_error(operator_approve_status, operator_approve, 403, "forbidden")

        self.assertEqual(self.review_rows(product_id), [])
        connection = open_db(self.db_path)
        try:
            status_row = connection.execute(
                "SELECT review_status FROM products WHERE id = ?",
                (product_id,),
            ).fetchone()
            self.assertEqual(status_row["review_status"], "pending")
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0],
                0,
            )
        finally:
            connection.close()

        html = self.page_html()
        self.assertIn("showListError(errorMessage(payload));", html)
        self.assertIn("errorEl.textContent = errorMessage(payload);", html)


if __name__ == "__main__":
    unittest.main()
