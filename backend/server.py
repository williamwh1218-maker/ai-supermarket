"""Local HTTP API for product submit, review, selection, and customer catalog.

The process binds to 127.0.0.1 by default and talks only to a SQLite file.
It does not call external services.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from backend.auth import ROLE_MERCHANT, ROLE_OPERATOR, ROLE_REVIEWER, TEST_TOKENS
from backend.db import connect, init_db
from backend.demo_catalog import customer_chat, match_execution_standard, public_templates
from backend.service import (
    ApiError,
    approve_product,
    create_product,
    get_product_for_merchant,
    list_approved_products,
    list_customer_products,
    list_pending_products,
    list_products_for_merchant,
    select_product,
)

MAX_BODY_BYTES = 65_536
OPERATOR_PAGE = Path(__file__).resolve().parent / "static" / "operator-select.html"
MERCHANT_PAGE = Path(__file__).resolve().parent / "static" / "merchant.html"
PLATFORM_REVIEW_PAGE = Path(__file__).resolve().parent / "static" / "platform-review.html"
CUSTOMER_PAGE = Path(__file__).resolve().parent / "static" / "customer-select.html"
DEMO_HOME_PAGE = Path(__file__).resolve().parent / "static" / "demo-home.html"
CUSTOMER_CHAT_PAGE = Path(__file__).resolve().parent / "static" / "customer-chat.html"
APPROVE_PATH = re.compile(r"^/api/platform/products/(\d+)/approve$")
SELECT_PATH = re.compile(r"^/api/platform/products/(\d+)/select$")
MERCHANT_PRODUCT_PATH = re.compile(r"^/api/merchant/products/(\d+)$")


def parse_product_id(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ApiError(404, "not_found", "商品不存在") from exc
    if value < 1 or value > 2**63 - 1:
        raise ApiError(404, "not_found", "商品不存在")
    return value


class Handler(BaseHTTPRequestHandler):
    server: "ApiServer"

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_POST(self) -> None:  # noqa: N802
        self._handle()

    def _handle(self) -> None:
        try:
            self._route()
        except ApiError as exc:
            self._send(exc.status, exc.payload())
        except Exception:
            traceback.print_exc()
            self._send(
                500,
                {"error": {"code": "internal_error", "message": "服务器内部错误"}},
            )

    def _route(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query, keep_blank_values=True)

        if path == "/api/merchant/products":
            self._merchant_collection()
            return

        merchant_match = MERCHANT_PRODUCT_PATH.match(path)
        if merchant_match:
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            principal = self._require_role(ROLE_MERCHANT)
            product_id = parse_product_id(merchant_match.group(1))
            self._with_db(
                lambda connection: self._send(
                    200,
                    {
                        "product": get_product_for_merchant(
                            connection, principal["id"], product_id
                        )
                    },
                )
            )
            return

        if path == "/api/platform/products":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._require_role(ROLE_REVIEWER)
            if query.get("status", []) != ["pending"]:
                raise ApiError(400, "validation_error", "该接口只接受 status=pending")
            self._with_db(
                lambda connection: self._send(
                    200, {"products": list_pending_products(connection)}
                )
            )
            return

        approve_match = APPROVE_PATH.match(path)
        if approve_match:
            if self.command != "POST":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            principal = self._require_role(ROLE_REVIEWER)
            product_id = parse_product_id(approve_match.group(1))
            body = self._read_body()
            self._with_db(
                lambda connection: self._send(
                    200,
                    approve_product(connection, principal["id"], product_id, body),
                )
            )
            return

        if path == "/api/products/selection":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._require_role(ROLE_OPERATOR)
            self._with_db(
                lambda connection: self._send(
                    200, {"products": list_approved_products(connection)}
                )
            )
            return

        select_match = SELECT_PATH.match(path)
        if select_match:
            if self.command != "POST":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            principal = self._require_role(ROLE_OPERATOR)
            product_id = parse_product_id(select_match.group(1))
            self._read_body()
            self._with_db(
                lambda connection: self._send(
                    200,
                    select_product(connection, principal["id"], product_id),
                )
            )
            return

        if path == "/api/customer/products":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._with_db(
                lambda connection: self._send(
                    200, {"products": list_customer_products(connection)}
                )
            )
            return

        if path == "/operator/select":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(OPERATOR_PAGE.read_text(encoding="utf-8"))
            return

        if path == "/merchant":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(MERCHANT_PAGE.read_text(encoding="utf-8"))
            return

        if path == "/platform/review":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(PLATFORM_REVIEW_PAGE.read_text(encoding="utf-8"))
            return

        if path == "/customer/select":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(CUSTOMER_PAGE.read_text(encoding="utf-8"))
            return

        if path in ("/", "/demo"):
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(DEMO_HOME_PAGE.read_text(encoding="utf-8"))
            return

        if path == "/customer/chat":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send_html(CUSTOMER_CHAT_PAGE.read_text(encoding="utf-8"))
            return

        if path == "/api/demo/templates":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send(200, public_templates())
            return

        if path == "/api/demo/match":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            raw_standard = query.get("standard", [""])[0]
            self._send(200, match_execution_standard(raw_standard))
            return

        if path == "/api/demo/customer-chat":
            if self.command != "GET":
                raise ApiError(405, "method_not_allowed", "不支持的方法")
            self._send(200, customer_chat())
            return

        raise ApiError(404, "not_found", "接口不存在")

    def _merchant_collection(self) -> None:
        principal = self._require_role(ROLE_MERCHANT)
        if self.command == "POST":
            body = self._read_body()
            self._with_db(
                lambda connection: self._send(
                    201,
                    {"product": create_product(connection, principal["id"], body)},
                )
            )
            return
        if self.command == "GET":
            self._with_db(
                lambda connection: self._send(
                    200,
                    {
                        "products": list_products_for_merchant(
                            connection, principal["id"]
                        )
                    },
                )
            )
            return
        raise ApiError(405, "method_not_allowed", "不支持的方法")

    def _require_role(self, role: str) -> dict[str, str]:
        header = self.headers.get("Authorization", "")
        if not header.strip():
            raise ApiError(401, "unauthorized", "缺少认证信息")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme != "Bearer" or not token or " " in token:
            raise ApiError(401, "unauthorized", "认证信息无效")
        principal = TEST_TOKENS.get(token)
        if principal is None:
            raise ApiError(401, "unauthorized", "认证信息无效")
        if principal["role"] != role:
            raise ApiError(403, "forbidden", "当前身份无权执行此操作")
        return principal

    def _read_body(self) -> dict:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ApiError(400, "validation_error", "Content-Length 无效") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError(400, "validation_error", "请求体过大")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "validation_error", "请求体不是合法 JSON") from exc
        if not isinstance(parsed, dict):
            raise ApiError(400, "validation_error", "请求体必须是 JSON 对象")
        return parsed

    def _with_db(self, action) -> None:
        connection = connect(self.server.db_path)
        try:
            action(connection)
        finally:
            connection.close()

    def _send(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html: str) -> None:
        raw = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[api] " + (fmt % args) + "\n")


class ApiServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    db_path: str

    def __init__(self, host: str, port: int, db_path: str):
        super().__init__((host, port), Handler)
        self.db_path = db_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local product review, selection, and customer catalog API"
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("SQLITE_PATH", "data/supermarket.sqlite"),
        help="SQLite database file path",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    init_db(args.db)
    server = ApiServer(args.host, args.port, args.db)
    _host, port = server.server_address
    print(f"LISTENING {port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
