"""Local tests for the merchant submit page served by the API process.

The page is exercised through the same local server and temporary SQLite file
as the product loop. Nothing here calls a host other than 127.0.0.1.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_product_loop import (  # noqa: E402
    MERCHANT,
    MERCHANT_2,
    OPERATOR,
    REVIEWER,
    ApiServer,
    open_db,
)

EXPECTED_FIELD_MAP = {
    "name": "name",
    "brand": "brand",
    "qty": "quantity",
    "spec": "specification",
    "price": "price",
    "features": "features",
    "source": "source_statement",
    "material": "material",
    "size": "dimensions",
    "weight": "weight",
    "fabric": "fabric",
    "thickness": "wet_thickness",
    "standard": "standard",
}

FORM_VALUES = {
    "name": "干态木浆棉抹布",
    "brand": "示意品牌乙",
    "qty": "5片/袋",
    "spec": "干态 19 × 17.5 × 0.2 cm",
    "price": "19.90",
    "features": "湿水后变厚，可重复擦拭",
    "source": "示意商家所述，未经核验",
    "material": "木浆棉",
    "size": "干态 19 × 17.5 cm",
    "weight": "约 80 g/袋（5片）",
    "fabric": "木浆棉无纺布",
    "thickness": "湿水后约 0.8 cm",
    "standard": "GB/T ××××",
}


def field_map_from_page(html: str) -> dict:
    match = re.search(
        r'<script type="application/json" id="field-map">\s*(\{.*?\})\s*</script>',
        html,
        re.DOTALL,
    )
    if match is None:
        raise AssertionError("merchant page is missing the field-map JSON")
    parsed = json.loads(match.group(1))
    if not isinstance(parsed, dict):
        raise AssertionError("field-map JSON must be an object")
    return parsed


def api_body_from_form(mapping: dict, form: dict) -> dict:
    return {mapping[name]: form[name] for name in mapping}


class MerchantPageTests(unittest.TestCase):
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
        self.assertNotIn("已提交", message)
        return message

    def product_count(self) -> int:
        connection = open_db(self.db_path)
        try:
            return connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        finally:
            connection.close()

    def page_html(self) -> str:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}/merchant",
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            content_type = response.headers.get("Content-Type", "")
            self.assertIn("text/html", content_type)
            return response.read().decode("utf-8")

    def test_01_merchant_route_serves_real_submit_page(self) -> None:
        html = self.page_html()
        self.assertNotIn("不会提交", html)
        self.assertNotIn("不会真的送出", html)
        self.assertIn('value="local-test-merchant"', html)
        self.assertIn('id="productRows"', html)
        self.assertIn('<tbody id="productRows"></tbody>', html)
        self.assertIn("fetch('/api/merchant/products'", html)
        self.assertIn("method: 'POST'", html)
        self.assertIn("JSON.parse(document.getElementById('field-map').textContent)", html)
        self.assertLess(
            html.find('id="field-map"'),
            html.find("JSON.parse(document.getElementById('field-map').textContent)"),
        )
        self.assertIn("payload.product.id", html)
        self.assertIn("payload.product.review_status", html)
        self.assertIn("await loadProducts()", html)
        self.assertIn("服务不可用，提交没有成功。", html)
        self.assertIn("服务不可用，商品列表没有加载成功。", html)
        self.assertIn("if (!token) return {};", html)
        self.assertIn("error.message", html)
        success_at = html.find("已提交。商品编号 ")
        self.assertGreater(success_at, html.find("if (!response.ok"))
        self.assertGreater(html.find("await loadProducts()", success_at), success_at)

        root_prototype = (REPO_ROOT / "merchant.html").read_text(encoding="utf-8")
        self.assertIn("不会提交", root_prototype)

        operator_status, operator_html = self.server.request_text("GET", "/operator/select")
        self.assertEqual(operator_status, 200)
        self.assertIn("function isAlreadySelected(product)", operator_html)
        self.assertIn("local-test-operator", operator_html)

        post_status, post_payload = self.server.request("POST", "/merchant", MERCHANT, {})
        self.assert_error(post_status, post_payload, 405, "method_not_allowed")
        self.assertEqual(self.product_count(), 0)

    def test_02_field_map_submit_persists_pending_and_list_refreshes(self) -> None:
        html = self.page_html()
        mapping = field_map_from_page(html)
        self.assertEqual(mapping, EXPECTED_FIELD_MAP)
        for form_name in FORM_VALUES:
            self.assertIn(f'name="{form_name}"', html)

        body = api_body_from_form(mapping, FORM_VALUES)
        self.assertEqual(set(body), set(EXPECTED_FIELD_MAP.values()))
        for form_name in ("qty", "spec", "source", "size", "thickness"):
            self.assertNotIn(form_name, body)
        self.assertEqual(body["quantity"], FORM_VALUES["qty"])
        self.assertEqual(body["specification"], FORM_VALUES["spec"])
        self.assertEqual(body["source_statement"], FORM_VALUES["source"])
        self.assertEqual(body["dimensions"], FORM_VALUES["size"])
        self.assertEqual(body["wet_thickness"], FORM_VALUES["thickness"])
        self.assertEqual(body["name"], FORM_VALUES["name"])
        self.assertEqual(body["brand"], FORM_VALUES["brand"])
        self.assertEqual(body["price"], FORM_VALUES["price"])

        status, payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, body
        )
        self.assertEqual(status, 201, payload)
        product = payload["product"]
        self.assertEqual(product["review_status"], "pending")
        self.assertEqual(product["merchant_id"], "merchant-test-1")
        self.assertIsInstance(product["id"], int)
        for api_name, value in body.items():
            self.assertEqual(product[api_name], value)

        other_status, other_payload = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT_2,
            api_body_from_form(
                mapping,
                {**FORM_VALUES, "name": "第二家商家的抹布"},
            ),
        )
        self.assertEqual(other_status, 201, other_payload)

        list_status, listed = self.server.request(
            "GET", "/api/merchant/products", MERCHANT
        )
        self.assertEqual(list_status, 200, listed)
        self.assertEqual([item["id"] for item in listed["products"]], [product["id"]])
        self.assertEqual(listed["products"][0]["review_status"], "pending")
        self.assertEqual(listed["products"][0]["quantity"], FORM_VALUES["qty"])
        self.assertEqual(
            listed["products"][0]["source_statement"], FORM_VALUES["source"]
        )
        self.assertTrue(
            all(item["merchant_id"] == "merchant-test-1" for item in listed["products"])
        )
        self.assertNotIn(
            "第二家商家的抹布",
            [item["name"] for item in listed["products"]],
        )

        connection = open_db(self.db_path)
        try:
            row = connection.execute(
                "SELECT * FROM products WHERE id = ?",
                (product["id"],),
            ).fetchone()
            self.assertEqual(row["review_status"], "pending")
            self.assertEqual(row["merchant_id"], "merchant-test-1")
            self.assertEqual(row["specification"], FORM_VALUES["spec"])
            self.assertEqual(row["dimensions"], FORM_VALUES["size"])
            self.assertEqual(row["wet_thickness"], FORM_VALUES["thickness"])
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM products").fetchone()[0],
                2,
            )
        finally:
            connection.close()

    def test_03_auth_and_validation_failures_do_not_insert_rows(self) -> None:
        html = self.page_html()
        mapping = field_map_from_page(html)
        valid = api_body_from_form(mapping, FORM_VALUES)
        self.assertEqual(self.product_count(), 0)

        missing_token_status, missing_token = self.server.request(
            "POST", "/api/merchant/products", None, valid
        )
        missing_token_message = self.assert_error(
            missing_token_status, missing_token, 401, "unauthorized"
        )
        self.assertIn("认证", missing_token_message)

        reviewer_status, reviewer = self.server.request(
            "POST", "/api/merchant/products", REVIEWER, valid
        )
        reviewer_message = self.assert_error(
            reviewer_status, reviewer, 403, "forbidden"
        )
        self.assertIn("无权", reviewer_message)

        operator_status, operator = self.server.request(
            "POST", "/api/merchant/products", OPERATOR, valid
        )
        self.assert_error(operator_status, operator, 403, "forbidden")

        empty_name = dict(valid)
        empty_name["name"] = "  "
        empty_status, empty_payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, empty_name
        )
        empty_message = self.assert_error(
            empty_status, empty_payload, 400, "validation_error"
        )
        self.assertIn("name", empty_message)

        unmapped = dict(FORM_VALUES)
        unmapped_status, unmapped_payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, unmapped
        )
        unmapped_message = self.assert_error(
            unmapped_status, unmapped_payload, 400, "validation_error"
        )
        self.assertTrue(
            "quantity" in unmapped_message or "缺少字段" in unmapped_message
        )

        self.assertEqual(self.product_count(), 0)
        connection = open_db(self.db_path)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM product_reviews").fetchone()[0],
                0,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0],
                0,
            )
        finally:
            connection.close()

        list_status, listed = self.server.request(
            "GET", "/api/merchant/products", MERCHANT
        )
        self.assertEqual(list_status, 200, listed)
        self.assertEqual(listed["products"], [])

        no_token_list_status, no_token_list = self.server.request(
            "GET", "/api/merchant/products", None
        )
        self.assert_error(no_token_list_status, no_token_list, 401, "unauthorized")
        wrong_role_status, wrong_role = self.server.request(
            "GET", "/api/merchant/products", REVIEWER
        )
        self.assert_error(wrong_role_status, wrong_role, 403, "forbidden")
        self.assertEqual(self.product_count(), 0)


if __name__ == "__main__":
    unittest.main()
