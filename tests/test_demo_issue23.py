"""Regression checks for Issue 23 business wording and category validation.

These tests stay on 127.0.0.1 and a temporary SQLite file.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_demo_issue21 import REPORT_LABELS, declaration_body  # noqa: E402
from tests.test_product_loop import (  # noqa: E402
    MERCHANT,
    OPERATOR,
    PRODUCT_COLUMNS,
    REVIEWER,
    ApiServer,
    open_db,
    sample_product,
)

OBSOLETE_WORDING = (
    "审核通过即可上架并标待检验",
    "一个月内抽检",
    "第一阶段抽检费用由平台承担",
    "标待检验",
    "待检验",
    "抽检",
    "吸水性能达到对应执行标准要求",
)

MERCHANT_PAGES = (
    REPO_ROOT / "backend" / "static" / "merchant.html",
    REPO_ROOT / "merchant.html",
)

CLOTH_ONLY_KEYS = ("weight", "fabric", "wet_thickness")
CLOTH_PARAM_KEYS = ("material", "dimensions", "weight", "fabric", "wet_thickness")


def _node_review_view(product: dict) -> dict:
    node = shutil.which("node")
    if node is None:
        raise AssertionError("node is required to check the review page filter")
    script = r"""
const fs = require("fs");
const html = fs.readFileSync(process.argv[1], "utf8");
const start = html.indexOf("var FIELDS");
const end = html.indexOf("var pendingItems");
if (start < 0 || end < start) {
  throw new Error("review page filter is missing");
}
const product = JSON.parse(process.argv[2]);
const view = new Function("product", html.slice(start, end) + `
  const fields = detailFieldsFor(product);
  const params = visibleCategoryParams(product.declaration || {});
  return {
    fieldKeys: fields.map(pair => pair[0]),
    fieldLabels: fields.map(pair => pair[1]),
    paramKeys: params.map(param => param.key),
    paramLabels: params.map(param => param.label),
    paramValues: params.map(param => param.value)
  };
`)(product);
process.stdout.write(JSON.stringify(view));
"""
    completed = subprocess.run(
        [node, "-e", script, str(REPO_ROOT / "backend" / "static" / "platform-review.html"), json.dumps(product, ensure_ascii=False)],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout)
    return json.loads(completed.stdout)


class MerchantWordingTests(unittest.TestCase):
    def test_obsolete_inspection_wording_is_gone_from_both_merchant_pages(self) -> None:
        for path in MERCHANT_PAGES:
            text = path.read_text(encoding="utf-8")
            for phrase in OBSOLETE_WORDING:
                self.assertNotIn(phrase, text, f"{path.name} still contains {phrase}")
            self.assertIn("核验状态", text)
            self.assertIn("报告提供状态", text)
            self.assertIn("没有报告也可以核验通过", text)
            self.assertIn("平台只展示", text)
            self.assertIn("返回商品列表", text)
            self.assertIn("去商品提报", text)

        root = (REPO_ROOT / "merchant.html").read_text(encoding="utf-8")
        served = (REPO_ROOT / "backend" / "static" / "merchant.html").read_text(encoding="utf-8")
        self.assertIn("不会提交", root)
        self.assertNotIn("不会提交", served)
        self.assertIn("id=\"verifyRows\"", served)
        self.assertIn("id=\"reloadVerify\"", served)
        self.assertLess(
            served.find("不能作为无类目商品提交。"),
            served.find("method: 'POST'"),
        )
        self.assertIn("body.demo_form = true", served)
        self.assertNotIn("legacy.value = '演示占位，不作为垃圾袋核验项'", served)


class CategorySubmitTests(unittest.TestCase):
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

    def product_count(self) -> int:
        connection = open_db(self.db_path)
        try:
            return connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        finally:
            connection.close()

    def test_template_then_unknown_standard_cannot_keep_category_or_skip_it(self) -> None:
        templates = self.templates()
        stale_standards = ("GB/T 22864-2020", "企业标准-待确认")
        for standard in stale_standards:
            stale = declaration_body(templates["cleaning_cloth"], with_report=False)
            stale["standard"] = standard
            stale["demo_form"] = True
            status, payload = self.server.request(
                "POST", "/api/merchant/products", MERCHANT, stale
            )
            self.assertEqual(status, 400, payload)
            self.assertEqual(payload["error"]["code"], "validation_error")
            self.assertIn("不能写入类目申报", payload["error"]["message"])

            uncategorized = sample_product(
                name="模板后改成待确认标准",
                standard=standard,
                material=templates["cleaning_cloth"]["prefill"]["material"],
                dimensions=templates["cleaning_cloth"]["prefill"]["size"],
                weight=templates["cleaning_cloth"]["prefill"]["weight"],
                fabric=templates["cleaning_cloth"]["prefill"]["fabric"],
                wet_thickness=templates["cleaning_cloth"]["prefill"]["thickness"],
                demo_form=True,
            )
            bare_status, bare = self.server.request(
                "POST", "/api/merchant/products", MERCHANT, uncategorized
            )
            self.assertEqual(bare_status, 400, bare)
            self.assertEqual(bare["error"]["code"], "validation_error")
            self.assertIn("不能作为无类目商品提交", bare["error"]["message"])
        self.assertEqual(self.product_count(), 0)

        old_status, old = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name="旧接口不带类目"),
        )
        self.assertEqual(old_status, 201, old)
        self.assertIsNone(old["product"]["declaration"])
        self.assertNotIn("demo_form", old["product"])

    def test_garbage_bag_review_does_not_treat_cloth_fields_as_verification(self) -> None:
        templates = self.templates()
        bag_body = declaration_body(templates["garbage_bag"], with_report=False)
        bag_body["demo_form"] = True
        bag_body["weight"] = "演示占位，不作为垃圾袋核验项"
        bag_body["fabric"] = "演示占位，不作为垃圾袋核验项"
        bag_body["wet_thickness"] = "演示占位，不作为垃圾袋核验项"
        status, created = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, bag_body
        )
        self.assertEqual(status, 201, created)
        declaration = created["product"]["declaration"]
        self.assertEqual(declaration["category_id"], "garbage_bag")
        self.assertIsNone(declaration["report"])
        self.assertEqual(declaration["report_provision_status"], "商家未提供")
        self.assertFalse(declaration["report_required_for_verification"])
        param_keys = [item["key"] for item in declaration["category_params"]]
        param_labels = [item["label"] for item in declaration["category_params"]]
        self.assertEqual(param_keys, [
            "film_material",
            "film_thickness",
            "bag_size",
            "load_capacity",
            "closure",
        ])
        for cloth_key in CLOTH_PARAM_KEYS:
            self.assertNotIn(cloth_key, param_keys)
        self.assertNotIn("面料", param_labels)
        self.assertNotIn("湿水后厚度", param_labels)
        self.assertNotIn("重量", param_labels)

        pending_status, pending = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending)
        listed = pending["products"][0]
        view = _node_review_view(listed)
        for key in CLOTH_ONLY_KEYS:
            self.assertNotIn(key, view["fieldKeys"])
        self.assertNotIn("面料", view["fieldLabels"])
        self.assertNotIn("湿水后厚度", view["fieldLabels"])
        self.assertNotIn("重量", view["fieldLabels"])
        self.assertNotIn("演示占位，不作为垃圾袋核验项", view["paramValues"])
        self.assertEqual(view["paramKeys"], param_keys)
        rendered = json.dumps(view, ensure_ascii=False)
        self.assertNotIn("演示占位，不作为垃圾袋核验项", rendered)

        cloth_body = declaration_body(templates["cleaning_cloth"], with_report=True)
        cloth_body["demo_form"] = True
        cloth_status, cloth = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, cloth_body
        )
        self.assertEqual(cloth_status, 201, cloth)
        self.assertEqual(cloth["product"]["declaration"]["report_provision_status"], "商家已提供")
        self.assertEqual(cloth["product"]["declaration"]["report"]["labels"], REPORT_LABELS)
        cloth_keys = [item["key"] for item in cloth["product"]["declaration"]["category_params"]]
        self.assertEqual(list(CLOTH_PARAM_KEYS), cloth_keys)
        self.assertNotIn("film_material", cloth_keys)

    def test_statuses_chat_and_operator_api_stay_separate(self) -> None:
        templates = self.templates()
        marker = "只存在于本次商家提报的垃圾袋"
        body = declaration_body(templates["garbage_bag"], with_report=False)
        body["name"] = marker
        body["demo_form"] = True
        created_status, created = self.server.request(
            "POST", "/api/merchant/products", MERCHANT, body
        )
        self.assertEqual(created_status, 201, created)
        self.assertEqual(created["product"]["review_status"], "pending")
        self.assertEqual(
            created["product"]["declaration"]["report_provision_status"],
            "商家未提供",
        )
        self.assertNotEqual(
            created["product"]["review_status"],
            created["product"]["declaration"]["report_provision_status"],
        )

        approve_status, approved = self.server.request(
            "POST",
            f"/api/platform/products/{created['product']['id']}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(approve_status, 200, approved)
        self.assertEqual(approved["product"]["review_status"], "approved")
        self.assertNotIn("declaration", approved["product"])
        self.assertNotIn("模拟资料", json.dumps(approved, ensure_ascii=False))

        own_status, own = self.server.request("GET", "/api/merchant/products", MERCHANT)
        self.assertEqual(own_status, 200, own)
        stored = own["products"][0]
        self.assertEqual(stored["review_status"], "approved")
        self.assertEqual(stored["declaration"]["report_provision_status"], "商家未提供")
        self.assertIsNone(stored["declaration"]["report"])

        chat_status, chat = self.server.request("GET", "/api/demo/customer-chat", None)
        self.assertEqual(chat_status, 200, chat)
        encoded = json.dumps(chat, ensure_ascii=False)
        self.assertNotIn(marker, encoded)
        self.assertTrue(chat["independent_of_merchant_submissions"])
        self.assertLessEqual(len(chat["turns"][1]["products"]), 4)
        reports = [
            item["report"]
            for item in chat["turns"][1]["products"]
            if item["report"] is not None
        ]
        self.assertTrue(reports)
        for report in reports:
            self.assertEqual(report["labels"], REPORT_LABELS)

        home_status, home = self.server.request_text("GET", "/")
        self.assertEqual(home_status, 200)
        self.assertNotIn("运营选品", home)
        self.assertNotIn("/operator/select", home)

        select_status, selected = self.server.request(
            "POST",
            f"/api/platform/products/{created['product']['id']}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(select_status, 200, selected)
        self.assertNotIn("declaration", selected["product"])
        self.assertEqual(set(selected["product"]), set(PRODUCT_COLUMNS))
        selection_status, selection = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(selection_status, 200, selection)
        listed = selection["products"][0]
        self.assertNotIn("declaration", listed)
        self.assertNotIn("demo_form", listed)
        self.assertEqual(set(listed), set(PRODUCT_COLUMNS) | {"selected_at"})


if __name__ == "__main__":
    unittest.main()
