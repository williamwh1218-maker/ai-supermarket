"""Local tests for the customer catalog page and its read-only API.

The page and API run in the same local server and temporary SQLite file as the
merchant, review, and operator flows. Nothing here calls a host other than
127.0.0.1. The page script is also executed with Node against a fake document
so empty, error, and text-rendering behavior run without a browser.
"""

from __future__ import annotations

import json
import shutil
import subprocess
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
    OPERATOR,
    REVIEWER,
    ApiServer,
    open_db,
    sample_product,
)

NODE_HARNESS = r"""
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3];
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) {
  console.error("missing script");
  process.exit(1);
}
let source = scriptMatch[1].replace(
  /loadProducts\(\);\s*$/,
  "globalThis.loadProducts = loadProducts;\nglobalThis.__pending = loadProducts();\n"
);

class El {
  constructor(tag) {
    this.tag = tag || "";
    this.children = [];
    this.hidden = false;
    this._text = "";
    this.className = "";
    this.id = "";
    this.type = "";
    this.dataset = {};
    this.listeners = {};
  }
  get textContent() { return this._text; }
  set textContent(value) {
    this._text = value == null ? "" : String(value);
    this.children = [];
  }
  get innerHTML() { throw new Error("innerHTML read"); }
  set innerHTML(_value) { throw new Error("innerHTML write"); }
  get outerHTML() { throw new Error("outerHTML read"); }
  set outerHTML(_value) { throw new Error("outerHTML write"); }
  insertAdjacentHTML() { throw new Error("insertAdjacentHTML"); }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  replaceChildren() {
    this.children = [];
  }
  addEventListener(type, fn) {
    this.listeners[type] = fn;
  }
}

const elements = {};
function ensure(id) {
  if (!elements[id]) elements[id] = new El("stub");
  elements[id].id = id;
  return elements[id];
}
["reload", "listError", "emptyMsg", "cards", "choiceNote"].forEach(ensure);
const emptyMatch = html.match(/<p id="emptyMsg"[^>]*>([^<]*)<\/p>/);
elements.emptyMsg._text = emptyMatch ? emptyMatch[1] : "";
elements.listError.hidden = true;
elements.choiceNote.hidden = true;

const createdTags = [];
const fetchCalls = [];
const product = {
  id: 7,
  name: "<img src=x onerror=alert(1)>",
  brand: "品牌<script>",
  price: "12.00",
  specification: "1 cm",
  features: "<b>特点</b>",
  source_statement: "来源</script><script>alert(1)</script>",
  selected_at: "2026-01-01T00:00:00Z"
};

function response(ok, payload, jsonThrows) {
  return {
    ok: ok,
    json: async function () {
      if (jsonThrows) throw new Error("bad json");
      return payload;
    }
  };
}

const scenarios = {
  empty: function () {
    return response(true, { products: [] }, false);
  },
  products: function () {
    return response(true, { products: [product] }, false);
  },
  down: function () {
    throw new Error("network down");
  },
  http: function () {
    return response(false, { error: { code: "internal_error", message: "服务器内部错误" } }, false);
  },
  html_error: function () {
    return response(false, { error: { message: "<img src=x onerror=alert(1)>不要渲染" } }, false);
  },
  badjson: function () {
    return response(true, null, true);
  },
  notarray: function () {
    return response(true, { products: { name: "伪造商品" } }, false);
  },
  render_then_fail: function () {
    return response(true, { products: [product] }, false);
  },
  choose: function () {
    return response(true, { products: [product] }, false);
  }
};

globalThis.document = {
  getElementById: function (id) { return ensure(id); },
  createElement: function (tag) {
    createdTags.push(tag);
    return new El(tag);
  },
  write: function () { throw new Error("document.write"); }
};
globalThis.fetch = async function (url, options) {
  fetchCalls.push({ url: String(url), options: options || {} });
  return scenarios[scenario]();
};

function collect(el) {
  if (!el.children.length) return el._text ? [el._text] : [];
  const texts = [];
  el.children.forEach(function (child) {
    collect(child).forEach(function (text) { texts.push(text); });
  });
  return texts;
}

function findButtons(el, found) {
  if (el.tag === "button") found.push(el);
  el.children.forEach(function (child) { findButtons(child, found); });
  return found;
}

function snapshot() {
  return {
    fetchCalls: fetchCalls.map(function (call) {
      return { url: call.url, cache: call.options.cache || "" };
    }),
    createdTags: createdTags.slice(),
    error: { hidden: elements.listError.hidden, text: elements.listError.textContent },
    empty: { hidden: elements.emptyMsg.hidden, text: elements.emptyMsg.textContent },
    choice: { hidden: elements.choiceNote.hidden, text: elements.choiceNote.textContent },
    cards: elements.cards.children.map(function (card) { return collect(card); }),
    cardCount: elements.cards.children.length
  };
}

eval(source);
globalThis.__pending.then(async function () {
  if (scenario === "choose") {
    const before = fetchCalls.length;
    const buttons = findButtons(elements.cards, []);
    if (buttons.length !== 1 || !buttons[0].listeners.click) {
      throw new Error("choose button missing");
    }
    buttons[0].listeners.click();
    const result = snapshot();
    result.fetchCountAfterClick = fetchCalls.length - before;
    console.log(JSON.stringify(result));
    return;
  }
  if (scenario === "render_then_fail") {
    const shown = snapshot();
    if (shown.cardCount !== 1) throw new Error("expected a card before the failure");
    globalThis.fetch = async function () {
      fetchCalls.push({ url: "second", options: {} });
      throw new Error("network down");
    };
    await globalThis.loadProducts();
    const result = snapshot();
    result.hadCardBeforeFailure = true;
    console.log(JSON.stringify(result));
    return;
  }
  console.log(JSON.stringify(snapshot()));
}).catch(function (err) {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""


class CustomerSelectPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "app.sqlite"
        self.server = ApiServer(self.db_path)
        self.addCleanup(self.server.close)

    def assert_error(self, status, payload, expected_status: int, code: str) -> str:
        self.assertEqual(status, expected_status, payload)
        self.assertIsInstance(payload, dict)
        self.assertNotIn("products", payload)
        self.assertEqual(payload["error"]["code"], code)
        message = payload["error"]["message"]
        self.assertIsInstance(message, str)
        self.assertTrue(message.strip())
        return message

    def page_html(self) -> str:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}/customer/select",
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            content_type = response.headers.get("Content-Type", "")
            self.assertIn("text/html", content_type)
            self.assertIn("charset=utf-8", content_type.lower())
            self.assertEqual(response.headers.get("Cache-Control"), "no-store")
            return response.read().decode("utf-8")

    def counts(self) -> tuple[int, int, int]:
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

    def customer_products(self, token: str | None = None) -> list[dict]:
        status, payload = self.server.request(
            "GET", "/api/customer/products", token
        )
        self.assertEqual(status, 200, payload)
        self.assertIsInstance(payload, dict)
        self.assertEqual(list(payload), ["products"])
        self.assertIsInstance(payload["products"], list)
        return payload["products"]

    def create(self, name: str, **overrides) -> dict:
        status, payload = self.server.request(
            "POST",
            "/api/merchant/products",
            MERCHANT,
            sample_product(name=name, **overrides),
        )
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["product"]["review_status"], "pending")
        return payload["product"]

    def approve(self, product_id: int) -> dict:
        status, payload = self.server.request(
            "POST",
            f"/api/platform/products/{product_id}/approve",
            REVIEWER,
            {},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["product"]["review_status"], "approved")
        return payload

    def select(self, product_id: int) -> dict:
        status, payload = self.server.request(
            "POST",
            f"/api/platform/products/{product_id}/select",
            OPERATOR,
            {},
        )
        self.assertEqual(status, 200, payload)
        return payload

    def stored_customer_fields(self, product_id: int) -> dict:
        connection = open_db(self.db_path)
        try:
            row = connection.execute(
                """
                SELECT
                    products.id AS id,
                    products.name AS name,
                    products.brand AS brand,
                    products.price AS price,
                    products.specification AS specification,
                    products.features AS features,
                    products.source_statement AS source_statement,
                    selections.selected_at AS selected_at
                FROM products
                INNER JOIN selections ON selections.product_id = products.id
                WHERE products.id = ?
                """,
                (product_id,),
            ).fetchone()
            self.assertIsNotNone(row)
            return {key: row[key] for key in row.keys()}
        finally:
            connection.close()

    def test_01_page_is_static_text_and_keeps_other_pages(self) -> None:
        html = self.page_html()
        disk = (
            REPO_ROOT / "backend" / "static" / "customer-select.html"
        ).read_text(encoding="utf-8")
        self.assertEqual(html, disk)
        self.assertIn('id="cards"', html)
        self.assertIn('<div id="cards" class="cards"></div>', html)
        self.assertIn("暂无已入选商品。完成审核并选品后，刷新本页即可看到。", html)
        self.assertIn("服务不可用，入选商品没有加载成功。", html)
        self.assertIn('fetch("/api/customer/products"', html)
        self.assertEqual(html.count("fetch("), 1)
        self.assertIn('button.textContent = "选择这件"', html)
        self.assertIn("本页只记录这次选择，不创建订单。", html)
        self.assertIn("textContent", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("insertAdjacentHTML", html)
        self.assertNotIn("outerHTML", html)
        self.assertNotIn("document.write", html)
        self.assertNotIn("/api/merchant", html)
        self.assertNotIn("/api/platform", html)
        self.assertNotIn("/api/products/selection", html)
        self.assertNotIn("method: \"POST\"", html)
        self.assertNotIn("method: 'POST'", html)
        for baked_in in (
            "超细纤维清洁布",
            "干态木浆棉抹布",
            "示意品牌甲",
            "竹纤维洗碗巾",
            "¥24.80",
            "¥19.90",
        ):
            self.assertNotIn(baked_in, html)
        choose_start = html.find("function chooseProduct")
        render_start = html.find("function renderProducts")
        self.assertGreater(choose_start, 0)
        self.assertGreater(render_start, choose_start)
        self.assertNotIn("fetch", html[choose_start:render_start])
        load_start = html.find("async function loadProducts")
        load = html[load_start:]
        self.assertLess(load.find("catch (err)"), load.find("renderProducts(payload.products)"))
        self.assertLess(
            load.find('showOnlyError("服务不可用，入选商品没有加载成功。")'),
            load.find("renderProducts(payload.products)"),
        )
        self.assertLess(
            load.find("if (!response.ok || !payload || !Array.isArray(payload.products))"),
            load.find("renderProducts(payload.products)"),
        )
        self.assertNotIn("renderProducts([", html)

        prototype = (REPO_ROOT / "select-layout.html").read_text(encoding="utf-8")
        self.assertIn("示意品牌甲", prototype)
        self.assertIn("选这件，去确认", prototype)

        post_status, post_payload = self.server.request("POST", "/customer/select", None, {})
        self.assert_error(post_status, post_payload, 405, "method_not_allowed")
        self.assertEqual(self.counts(), (0, 0, 0))

        merchant_status, merchant_html = self.server.request_text("GET", "/merchant")
        self.assertEqual(merchant_status, 200)
        self.assertIn("fetch('/api/merchant/products'", merchant_html)
        self.assertIn('value="local-test-merchant"', merchant_html)

        review_status, review_html = self.server.request_text("GET", "/platform/review")
        self.assertEqual(review_status, 200)
        self.assertIn("fetch('/api/platform/products?status=pending'", review_html)
        self.assertIn("fetch('/api/platform/products/' + productId + '/approve'", review_html)
        self.assertIn('value="local-test-reviewer"', review_html)

        operator_status, operator_html = self.server.request_text("GET", "/operator/select")
        self.assertEqual(operator_status, 200)
        self.assertIn("function isAlreadySelected(product)", operator_html)
        self.assertIn("local-test-operator", operator_html)
        self.assertIn('fetch("/api/products/selection"', operator_html)

    def test_02_unapproved_and_unselected_products_stay_hidden(self) -> None:
        self.assertEqual(self.customer_products(), [])

        pending = self.create("尚未审核")
        approved = self.create("已审核未选")
        rejected = self._insert_product("rejected", "已驳回但仍有选品行")
        self._insert_selection(rejected, "2026-01-02T00:00:00Z")
        self.approve(approved["id"])

        hidden_ids = {pending["id"], approved["id"], rejected}
        self.assertEqual(self.customer_products(), [])
        self.assertTrue(hidden_ids.isdisjoint({item["id"] for item in self.customer_products()}))

        operator_status, operator_payload = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(operator_status, 200, operator_payload)
        operator_ids = [item["id"] for item in operator_payload["products"]]
        self.assertEqual(operator_ids, [approved["id"]])
        self.assertIsNone(operator_payload["products"][0]["selected_at"])
        self.assertNotIn(pending["id"], operator_ids)
        self.assertNotIn(rejected, operator_ids)

        pending_status, pending_payload = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending_payload)
        self.assertEqual([item["id"] for item in pending_payload["products"]], [pending["id"]])

    def test_03_submit_review_select_then_refresh_shows_database_fields(self) -> None:
        marker = "刷新后可见<script>alert(1)</script>"
        before = self.page_html()
        self.assertEqual(self.customer_products(), [])

        created = self.create(
            marker,
            brand="数据库品牌",
            price="18.50",
            specification="数据库规格",
            features="数据库特点<img src=x>",
            source_statement="数据库来源",
        )
        self.assertEqual(self.customer_products(), [])
        self.approve(created["id"])
        self.assertEqual(self.customer_products(), [])
        self.assertEqual(self.customer_products(MERCHANT), [])
        self.assertEqual(self.customer_products(OPERATOR), [])

        selected = self.select(created["id"])
        listed = self.customer_products()
        self.assertEqual(listed, [self.stored_customer_fields(created["id"])])
        self.assertEqual(listed[0]["name"], marker)
        self.assertEqual(listed[0]["brand"], "数据库品牌")
        self.assertEqual(listed[0]["price"], "18.50")
        self.assertEqual(listed[0]["specification"], "数据库规格")
        self.assertEqual(listed[0]["features"], "数据库特点<img src=x>")
        self.assertEqual(listed[0]["source_statement"], "数据库来源")
        self.assertEqual(listed[0]["selected_at"], selected["selection"]["selected_at"])
        self.assertNotIn("merchant_id", listed[0])

        refreshed = self.customer_products()
        self.assertEqual(refreshed, listed)
        after = self.page_html()
        self.assertEqual(after, before)
        self.assertNotIn(marker, after)
        self.assertNotIn("数据库品牌", after)
        self.assertNotIn("<script>alert(1)</script>", after)

        later = self.create("第二件刷新后出现")
        self.approve(later["id"])
        self.assertEqual([item["id"] for item in self.customer_products()], [created["id"]])
        self.select(later["id"])
        self.assertEqual(
            [item["id"] for item in self.customer_products()],
            [created["id"], later["id"]],
        )
        self.assertEqual(
            [item["name"] for item in self.customer_products()],
            [marker, "第二件刷新后出现"],
        )

        connection = open_db(self.db_path)
        try:
            connection.execute(
                "UPDATE products SET review_status = 'rejected' WHERE id = ?",
                (later["id"],),
            )
            connection.commit()
        finally:
            connection.close()
        self.assertEqual([item["id"] for item in self.customer_products()], [created["id"]])

    def test_04_empty_and_failures_do_not_invent_products(self) -> None:
        self.assertEqual(self.counts(), (0, 0, 0))
        self.assertEqual(self.customer_products(), [])
        html = self.page_html()
        self.assertIn("暂无已入选商品。完成审核并选品后，刷新本页即可看到。", html)
        self.assertIn('<div id="cards" class="cards"></div>', html)

        status, payload = self.server.request("POST", "/api/customer/products", None, {})
        self.assert_error(status, payload, 405, "method_not_allowed")
        status, payload = self.server.request(
            "POST", "/api/customer/products", MERCHANT, {"name": "伪造商品"}
        )
        self.assert_error(status, payload, 405, "method_not_allowed")
        status, payload = self.server.request("GET", "/api/customer/products/1", None)
        self.assert_error(status, payload, 404, "not_found")
        self.assertEqual(self.counts(), (0, 0, 0))
        self.assertEqual(self.customer_products(), [])

    def test_05_client_shows_empty_or_error_and_renders_text(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.fail("node is required to execute the customer page script")
        html = self.page_html()
        harness = Path(self.tmp.name) / "customer-page-harness.js"
        harness.write_text(NODE_HARNESS, encoding="utf-8")
        page = Path(self.tmp.name) / "customer-select.html"
        page.write_text(html, encoding="utf-8")

        empty = self._run_page(node, harness, page, "empty")
        self.assertEqual(empty["fetchCalls"], [{"url": "/api/customer/products", "cache": "no-store"}])
        self.assertEqual(empty["cardCount"], 0)
        self.assertEqual(empty["createdTags"], [])
        self.assertTrue(empty["error"]["hidden"])
        self.assertEqual(empty["error"]["text"], "")
        self.assertFalse(empty["empty"]["hidden"])
        self.assertEqual(empty["empty"]["text"], "暂无已入选商品。完成审核并选品后，刷新本页即可看到。")
        self.assertTrue(empty["choice"]["hidden"])

        shown = self._run_page(node, harness, page, "products")
        self.assertEqual(shown["cardCount"], 1)
        self.assertEqual(
            shown["createdTags"],
            [
                "article",
                "h2",
                "button",
                "p",
                "span",
                "span",
                "p",
                "span",
                "span",
                "p",
                "span",
                "span",
                "p",
                "span",
                "span",
                "p",
                "span",
                "span",
            ],
        )
        self.assertNotIn("img", shown["createdTags"])
        self.assertNotIn("script", shown["createdTags"])
        card = shown["cards"][0]
        self.assertEqual(
            card,
            [
                "<img src=x onerror=alert(1)>",
                "品牌",
                "品牌<script>",
                "价格",
                "12.00",
                "规格",
                "1 cm",
                "产品特点",
                "<b>特点</b>",
                "来源",
                "来源</script><script>alert(1)</script>",
                "选择这件",
            ],
        )
        self.assertTrue(shown["error"]["hidden"])
        self.assertTrue(shown["empty"]["hidden"])

        down = self._run_page(node, harness, page, "down")
        self._assert_only_error(down, "服务不可用，入选商品没有加载成功。")

        http_error = self._run_page(node, harness, page, "http")
        self._assert_only_error(http_error, "服务器内部错误")

        html_error = self._run_page(node, harness, page, "html_error")
        self._assert_only_error(html_error, "<img src=x onerror=alert(1)>不要渲染")
        self.assertNotIn("img", html_error["createdTags"])

        bad_json = self._run_page(node, harness, page, "badjson")
        self._assert_only_error(bad_json, "服务不可用，入选商品没有加载成功。")

        not_array = self._run_page(node, harness, page, "notarray")
        self._assert_only_error(not_array, "服务不可用，入选商品没有加载成功。")
        self.assertNotIn("伪造商品", json.dumps(not_array, ensure_ascii=False))

        failed_after = self._run_page(node, harness, page, "render_then_fail")
        self.assertTrue(failed_after["hadCardBeforeFailure"])
        self._assert_only_error(failed_after, "服务不可用，入选商品没有加载成功。")
        self.assertNotIn("<img src=x onerror=alert(1)>", failed_after["error"]["text"])

        chosen = self._run_page(node, harness, page, "choose")
        self.assertEqual(chosen["fetchCountAfterClick"], 0)
        self.assertFalse(chosen["choice"]["hidden"])
        self.assertEqual(
            chosen["choice"]["text"],
            "已选择这件：<img src=x onerror=alert(1)>。本页只记录这次选择，不创建订单。",
        )
        self.assertEqual(chosen["fetchCalls"], [{"url": "/api/customer/products", "cache": "no-store"}])

    def test_06_merchant_review_and_operator_behavior_stays(self) -> None:
        product = self.create("原流程商品")
        merchant_status, merchant_rows = self.server.request(
            "GET", "/api/merchant/products", MERCHANT
        )
        self.assertEqual(merchant_status, 200, merchant_rows)
        self.assertEqual(merchant_rows["products"][0]["review_status"], "pending")
        self.assertEqual(merchant_rows["products"][0]["name"], "原流程商品")

        missing_status, missing = self.server.request(
            "GET", "/api/platform/products?status=pending", None
        )
        self.assert_error(missing_status, missing, 401, "unauthorized")
        wrong_status, wrong = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/approve",
            MERCHANT,
            {},
        )
        self.assert_error(wrong_status, wrong, 403, "forbidden")

        self.approve(product["id"])
        pending_status, pending_rows = self.server.request(
            "GET", "/api/platform/products?status=pending", REVIEWER
        )
        self.assertEqual(pending_status, 200, pending_rows)
        self.assertEqual(pending_rows["products"], [])

        selection_status, selection_rows = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(selection_status, 200, selection_rows)
        self.assertEqual(len(selection_rows["products"]), 1)
        self.assertIsNone(selection_rows["products"][0]["selected_at"])
        self.assertEqual(selection_rows["products"][0]["name"], "原流程商品")
        self.assertIn("merchant_id", selection_rows["products"][0])
        self.assertEqual(self.customer_products(), [])

        selected = self.select(product["id"])
        again_status, again = self.server.request(
            "POST",
            f"/api/platform/products/{product['id']}/select",
            OPERATOR,
            {},
        )
        self.assert_error(again_status, again, 409, "already_selected")
        selection_status, selection_rows = self.server.request(
            "GET", "/api/products/selection", OPERATOR
        )
        self.assertEqual(selection_status, 200, selection_rows)
        self.assertEqual(
            selection_rows["products"][0]["selected_at"],
            selected["selection"]["selected_at"],
        )
        self.assertEqual(self.counts(), (1, 1, 1))
        self.assertEqual(self.customer_products()[0]["id"], product["id"])

        operator_status, operator_html = self.server.request_text("GET", "/operator/select")
        self.assertEqual(operator_status, 200)
        self.assertIn("button.disabled = chosen", operator_html)
        self.assertNotIn("/api/customer/products", operator_html)

    def _assert_only_error(self, result: dict, message: str) -> None:
        self.assertEqual(result["cardCount"], 0)
        self.assertEqual(result["cards"], [])
        self.assertFalse(result["error"]["hidden"])
        self.assertEqual(result["error"]["text"], message)
        self.assertTrue(result["empty"]["hidden"])
        self.assertTrue(result["choice"]["hidden"])
        self.assertEqual(result["choice"]["text"], "")

    def _run_page(self, node: str, harness: Path, page: Path, scenario: str) -> dict:
        completed = subprocess.run(
            [node, str(harness), str(page), scenario],
            cwd=str(REPO_ROOT),
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"{scenario}\nstdout={completed.stdout}\nstderr={completed.stderr}",
        )
        return json.loads(completed.stdout)

    def _insert_product(self, review_status: str, name: str) -> int:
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
                    name,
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

    def _insert_selection(self, product_id: int, selected_at: str) -> None:
        connection = open_db(self.db_path)
        try:
            connection.execute(
                """
                INSERT INTO selections (product_id, operator_id, selected_at)
                VALUES (?, ?, ?)
                """,
                (product_id, "operator-test-1", selected_at),
            )
            connection.commit()
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
