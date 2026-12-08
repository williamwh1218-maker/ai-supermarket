"""Local checks for the Issue 21 demo data flow.

These tests stay on 127.0.0.1 and the temporary SQLite file. They do not
call a model, a standards site, or any other host.
"""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.demo_catalog import customer_chat, match_execution_standard  # noqa: E402
from tests.test_product_loop import (  # noqa: E402
    MERCHANT,
    OPERATOR,
    PRODUCT_COLUMNS,
    REVIEWER,
    ApiServer,
    open_db,
    sample_product,
)


REPORT_LABELS = ["模拟资料", "商家提供 · 平台仅展示"]


def declaration_body(template: dict, *, with_report: bool) -> dict:
    prefill = template["prefill"]
    params = {
        field["key"]: prefill[field["form"]]
        for field in template["fields"]
    }
    declaration = {
        "category_id": template["id"],
        "claims": prefill["claims"],
        "category_params": params,
    }
    if with_report:
        declaration["report_demo_id"] = template["report_demo"]["id"]
    return sample_product(
        name=prefill["name"],
        brand=prefill["brand"],
        quantity=prefill["qty"],
        specification=prefill["spec"],
        price=prefill["price"],
        features=prefill["features"],
        source_statement=prefill["source"],
        material=prefill["material"],
        dimensions=prefill["size"],
        weight=prefill["weight"],
        fabric=prefill["fabric"],
        wet_thickness=prefill["thickness"],
        standard=prefill["standard"],
        demo_declaration=declaration,
    )


class DemoCatalogTests(unittest.TestCase):
    def test_chat_caps_products_and_does_not_infer_scene_labels(self) -> None:
        chat = customer_chat()
        self.assertEqual(chat["max_products_per_response"], 4)
        self.assertTrue(chat["independent_of_merchant_submissions"])
        assistant = chat["turns"][1]
        products = assistant["products"]
        self.assertLessEqual(len(products), 4)
        self.assertEqual(len(products), 4)
        self.assertNotIn("第五件演示商品不展示", [item["name"] for item in products])

        by_id = {item["id"]: item for item in products}
        marked_with_report = by_id["demo-cloth-script-mark"]
        marked_without_report = by_id["demo-bag-script-mark"]
        report_without_mark = by_id["demo-cloth-report-without-mark"]
        neither = by_id["demo-bag-without-report-or-mark"]
        self.assertEqual(marked_with_report["scene_label"], "已检测（模拟）")
        self.assertEqual(marked_with_report["report"]["labels"], REPORT_LABELS)
        self.assertEqual(marked_without_report["scene_label"], "未检测（模拟）")
        self.assertIsNone(marked_without_report["report"])
        self.assertIsNone(report_without_mark["scene_label"])
        self.assertEqual(report_without_mark["report"]["labels"], REPORT_LABELS)
        self.assertIsNone(neither["scene_label"])
        self.assertIsNone(neither["report"])

        source = inspect.getsource(customer_chat)
        self.assertNotIn("已检测", source)
        self.assertNotIn("未检测", source)
        self.assertNotIn("scene_label", source)
        catalog = (REPO_ROOT / "backend" / "demo_catalog.py").read_text(encoding="utf-8")
        self.assertNotRegex(catalog, r"scene_label\s*=\s*.*report")

    def test_pending_standards_do_not_open_a_category(self) -> None:
        cloth = match_execution_standard("fz/t 64043-2014")
        self.assertEqual(cloth["category_id"], "cleaning_cloth")
        self.assertEqual(cloth["standard"]["check"], "已核对")
        self.assertEqual(cloth["standard"]["name"], "擦拭用高吸水纤维织物")
        self.assertTrue(cloth["standard"]["source_url"].startswith("https://"))

        bag = match_execution_standard("GB/T24454-2009")
        self.assertEqual(bag["category_id"], "garbage_bag")
        self.assertEqual({field["key"] for field in bag["fields"]}, {
            "film_material",
            "film_thickness",
            "bag_size",
            "load_capacity",
            "closure",
        })
        self.assertNotEqual(
            [field["key"] for field in cloth["fields"]],
            [field["key"] for field in bag["fields"]],
        )

        towel = match_execution_standard("GB/T 22864-2020")
        self.assertIsNone(towel["category_id"])
        self.assertEqual(towel["standard"]["check"], "待确认")
        self.assertEqual(towel["standard"]["name"], "毛巾")
        self.assertEqual(towel["fields"], [])

        misquoted = match_execution_standard("GB/T 38417-2019")
        self.assertIsNone(misquoted["category_id"])
        self.assertEqual(misquoted["standard"]["check"], "待确认")
        self.assertIn("停经杆", misquoted["standard"]["name"])
        self.assertNotIn("清洁布", misquoted["standard"]["name"])


class DemoFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "app.sqlite"
        self.server = ApiServer(self.db_path)
        self.addCleanup(self.server.close)

    def templates(self) -> dict[str, dict]:
        status, payload = self.server.request("GET", "/api/demo/templates", None)
        self.assertEqual(status, 200, payload)
        return {item["id"]: item for item in payload["templates"]}

    def test_submit_review_keeps_report_separate_from_verification(self) -> None:
        templates = self.templates()
        self.assertEqual(set(templates), {"cleaning_cloth", "garbage_bag"})
        for template in templates.values():
            self.assertEqual(template["demo_tag"], "演示")
            self.assertTrue(any(item["check"] == "已核对" for item in template["standards"]))
            self.assertTrue(any(item["check"] == "待确认" for item in template["standards"]))
            for standard in template["standards"]:
                self.assertTrue(standard["number"])
                self.assertTrue(standard["name"])
                self.assertTrue(standard["source_url"].startswith("https://"))

        cloth_status, cloth = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            declaration_body(templates["cleaning_cloth"], with_report=False),
        )
        self.assertEqual(cloth_status, 201, cloth)
        self.assertIsNone(cloth["product"]["declaration"]["report"])
        self.assertEqual(cloth["product"]["declaration"]["category_label"], "抹布")
        self.assertEqual(cloth["product"]["declaration"]["standard_check"], "已核对")
        self.assertFalse(cloth["product"]["declaration"]["report_required_for_verification"])
        self.assertFalse(cloth["product"]["declaration"]["verification_creates_detection"])

        bag_status, bag = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            declaration_body(templates["garbage_bag"], with_report=True),
        )
        self.assertEqual(bag_status, 201, bag)
        self.assertEqual(bag["product"]["declaration"]["report"]["labels"], REPORT_LABELS)
        self.assertEqual(bag["product"]["declaration"]["category_label"], "垃圾袋")
        self.assertNotEqual(
            [item["key"] for item in cloth["product"]["declaration"]["category_params"]],
            [item["key"] for item in bag["product"]["declaration"]["category_params"]],
        )

        pending_status, pending = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending)
        pending_by_id = {item["id"]: item for item in pending["products"]}
        self.assertIsNone(pending_by_id[cloth["product"]["id"]]["declaration"]["report"])
        self.assertEqual(
            pending_by_id[bag["product"]["id"]]["declaration"]["report"]["labels"],
            REPORT_LABELS,
        )
        self.assertIn(
            "执行标准",
            pending_by_id[cloth["product"]["id"]]["declaration"]["verification_target"],
        )

        approve_status, approved = self.server.request(
            "POST",
            f"/api/platform/products/{cloth['product']['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(approve_status, 200, approved)
        self.assertEqual(approved["product"]["review_status"], "approved")
        self.assertEqual(approved["review"]["decision"], "approved")
        self.assertIsNone(approved["review"]["note"])
        self.assertNotIn("declaration", approved["product"])
        encoded = json.dumps(approved, ensure_ascii=False)
        self.assertNotIn("已检测", encoded)
        self.assertNotIn("未检测", encoded)

        bag_approve_status, bag_approved = self.server.request(
            "POST",
            f"/api/platform/products/{bag['product']['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(bag_approve_status, 200, bag_approved)
        self.assertEqual(bag_approved["review"]["decision"], "approved")
        self.assertNotIn("模拟资料", json.dumps(bag_approved, ensure_ascii=False))

        select_status, selected = self.server.request(
            "POST",
            f"/api/platform/products/{cloth['product']['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(select_status, 200, selected)
        self.assertNotIn("declaration", selected["product"])
        self.assertEqual(
            set(selected["selection"]),
            {"id", "product_id", "operator_id", "selected_at"},
        )

        selection_status, selection = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(selection_status, 200, selection)
        listed = {item["id"]: item for item in selection["products"]}
        self.assertEqual(set(listed[cloth["product"]["id"]]), set(PRODUCT_COLUMNS) | {"selected_at"})
        self.assertNotIn("declaration", listed[cloth["product"]["id"]])

        connection = open_db(self.db_path)
        try:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(products)")]
            self.assertEqual(columns, PRODUCT_COLUMNS)
            declarations = connection.execute(
                "SELECT COUNT(*) FROM product_declarations"
            ).fetchone()[0]
            self.assertEqual(declarations, 2)
        finally:
            connection.close()

    def test_unmatched_standard_does_not_store_a_declaration(self) -> None:
        templates = self.templates()
        body = declaration_body(templates["cleaning_cloth"], with_report=False)
        body["standard"] = "GB/T 22864-2020"
        status, payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, body
        )
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "validation_error")

        forged = declaration_body(templates["cleaning_cloth"], with_report=False)
        forged["demo_declaration"]["standard_check"] = "已核对"
        forged["demo_declaration"]["report"] = {"labels": ["已检测"]}
        forged_status, forged_payload = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, forged
        )
        self.assertEqual(forged_status, 400, forged_payload)

        connection = open_db(self.db_path)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM products").fetchone()[0],
                0,
            )
        finally:
            connection.close()

    def test_customer_chat_ignores_merchant_rows_and_home_omits_operator(self) -> None:
        marker = "只存在于商家表的商品"
        created_status, created = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name=marker),
        )
        self.assertEqual(created_status, 201, created)

        chat_status, chat = self.server.request("GET", "/api/demo/customer-chat", None)
        self.assertEqual(chat_status, 200, chat)
        encoded = json.dumps(chat, ensure_ascii=False)
        self.assertNotIn(marker, encoded)
        self.assertLessEqual(len(chat["turns"][1]["products"]), 4)
        self.assertNotIn("merchant_id", chat["turns"][1]["products"][0])
        self.assertNotIn("review_status", chat["turns"][1]["products"][0])

        home_status, home = self.server.request_text("GET", "/")
        self.assertEqual(home_status, 200)
        self.assertIn('href="/merchant?page=submit"', home)
        self.assertIn('href="/platform/review"', home)
        self.assertIn('href="/customer/chat"', home)
        self.assertNotIn("运营选品", home)
        self.assertNotIn("/operator/select", home)

        demo_status, demo = self.server.request_text("GET", "/demo")
        self.assertEqual(demo_status, 200)
        self.assertNotIn("运营选品", demo)
        self.assertNotIn("/operator/select", demo)

        chat_page_status, chat_page = self.server.request_text("GET", "/customer/chat")
        self.assertEqual(chat_page_status, 200)
        self.assertIn('fetch("/api/demo/customer-chat"', chat_page)
        self.assertEqual(chat_page.count("fetch("), 1)
        self.assertIn("slice(0, 4)", chat_page)
        self.assertNotIn("已检测（模拟）", chat_page)
        self.assertNotIn("未检测（模拟）", chat_page)
        self.assertNotIn("/api/customer/products", chat_page)
        self.assertNotIn("/api/merchant", chat_page)
        self.assertNotIn("/api/platform", chat_page)
        self.assertNotIn("innerHTML", chat_page)

        merchant_status, merchant_page = self.server.request_text("GET", "/merchant")
        self.assertEqual(merchant_status, 200)
        self.assertIn("演示模板 · 抹布", merchant_page)
        self.assertIn("演示模板 · 垃圾袋", merchant_page)
        self.assertIn('name="standard"', merchant_page)
        self.assertIn('data-for-category="cleaning_cloth"', merchant_page)
        self.assertIn('data-for-category="garbage_bag"', merchant_page)
        self.assertLess(
            merchant_page.find('name="standard"'),
            merchant_page.find('data-for-category="cleaning_cloth"'),
        )
        self.assertLess(
            merchant_page.find('name="standard"'),
            merchant_page.find('data-for-category="garbage_bag"'),
        )

        review_status, review_page = self.server.request_text("GET", "/platform/review")
        self.assertEqual(review_status, 200)
        self.assertIn("商家申报（本次核验对象）", review_page)
        self.assertIn("检测报告（与核验结果分开）", review_page)
        self.assertNotIn("运营选品", review_page)
        self.assertNotIn("已检测（模拟）", review_page)
        self.assertNotIn("未检测（模拟）", review_page)

        operator_status, operator_page = self.server.request_text("GET", "/operator/select")
        self.assertEqual(operator_status, 200)
        self.assertIn("function isAlreadySelected(product)", operator_page)
        self.assertIn('fetch("/api/products/selection"', operator_page)
        self.assertIn("local-test-operator", operator_page)


if __name__ == "__main__":
    unittest.main()
