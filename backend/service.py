"""Product submit, review, selection, and customer catalog rules.

Customer reads do not write. All writes go to SQLite.
"""

from __future__ import annotations

import math
import sqlite3

from backend.db import transaction, utc_now

PRODUCT_COLUMNS = (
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
)

WRITABLE_FIELDS = (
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
)

MAX_FIELD_LENGTH = 4000


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


def product_dict(row: sqlite3.Row) -> dict:
    return {column: row[column] for column in PRODUCT_COLUMNS}


def review_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "reviewer_id": row["reviewer_id"],
        "decision": row["decision"],
        "note": row["note"],
        "reviewed_at": row["reviewed_at"],
    }


def selection_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "operator_id": row["operator_id"],
        "selected_at": row["selected_at"],
    }


def _require_text(value: object, field: str) -> str:
    if isinstance(value, bool) or not isinstance(value, str):
        raise ApiError(400, "validation_error", f"字段 {field} 必须是字符串")
    text = value.strip()
    if not text:
        raise ApiError(400, "validation_error", f"字段 {field} 不能为空")
    if len(text) > MAX_FIELD_LENGTH:
        raise ApiError(400, "validation_error", f"字段 {field} 过长")
    return text


def _clean_price(value: object) -> str:
    if isinstance(value, bool):
        raise ApiError(400, "validation_error", "字段 price 必须是字符串或数字")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ApiError(400, "validation_error", "字段 price 必须是有限数字")
        text = format(value, ".10f").rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, str):
        return _require_text(value, "price")
    raise ApiError(400, "validation_error", "字段 price 必须是字符串或数字")


def _clean_product_fields(body: dict) -> dict[str, str]:
    if not isinstance(body, dict):
        raise ApiError(400, "validation_error", "请求体必须是 JSON 对象")
    cleaned: dict[str, str] = {}
    for field in WRITABLE_FIELDS:
        if field not in body:
            raise ApiError(400, "validation_error", f"缺少字段 {field}")
        if field == "price":
            cleaned[field] = _clean_price(body[field])
        else:
            cleaned[field] = _require_text(body[field], field)
    return cleaned


def _clean_note(body: dict) -> str | None:
    if not isinstance(body, dict):
        raise ApiError(400, "validation_error", "请求体必须是 JSON 对象")
    if "note" not in body or body["note"] is None:
        return None
    note = body["note"]
    if not isinstance(note, str):
        raise ApiError(400, "validation_error", "字段 note 必须是字符串")
    text = note.strip()
    if not text:
        return None
    if len(text) > MAX_FIELD_LENGTH:
        raise ApiError(400, "validation_error", "字段 note 过长")
    return text


def create_product(connection: sqlite3.Connection, merchant_id: str, body: dict) -> dict:
    fields = _clean_product_fields(body)
    now = utc_now()
    with transaction(connection):
        cursor = connection.execute(
            """
            INSERT INTO products (
                merchant_id, name, brand, quantity, specification, price, features,
                source_statement, material, dimensions, weight, fabric, wet_thickness,
                standard, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                merchant_id,
                fields["name"],
                fields["brand"],
                fields["quantity"],
                fields["specification"],
                fields["price"],
                fields["features"],
                fields["source_statement"],
                fields["material"],
                fields["dimensions"],
                fields["weight"],
                fields["fabric"],
                fields["wet_thickness"],
                fields["standard"],
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return product_dict(row)


def list_products_for_merchant(connection: sqlite3.Connection, merchant_id: str) -> list[dict]:
    rows = connection.execute(
        "SELECT * FROM products WHERE merchant_id = ? ORDER BY id ASC",
        (merchant_id,),
    ).fetchall()
    return [product_dict(row) for row in rows]


def get_product_for_merchant(
    connection: sqlite3.Connection, merchant_id: str, product_id: int
) -> dict:
    row = connection.execute(
        "SELECT * FROM products WHERE id = ? AND merchant_id = ?",
        (product_id, merchant_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "not_found", "商品不存在")
    return product_dict(row)


def list_pending_products(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute(
        """
        SELECT * FROM products
        WHERE review_status = 'pending'
        ORDER BY id ASC
        """
    ).fetchall()
    return [product_dict(row) for row in rows]


CUSTOMER_FIELDS = (
    "id",
    "name",
    "brand",
    "price",
    "specification",
    "features",
    "source_statement",
    "selected_at",
)


def list_customer_products(connection: sqlite3.Connection) -> list[dict]:
    """Return products that are both approved and selected.

    Pending, rejected, and approved-but-not-selected rows are omitted.
    Only customer card fields and the selection timestamp are returned.
    """
    rows = connection.execute(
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
        WHERE products.review_status = 'approved'
        ORDER BY products.id ASC
        """
    ).fetchall()
    return [{field: row[field] for field in CUSTOMER_FIELDS} for row in rows]


def list_approved_products(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute(
        """
        SELECT
            products.*,
            selections.selected_at AS selected_at
        FROM products
        LEFT JOIN selections ON selections.product_id = products.id
        WHERE products.review_status = 'approved'
        ORDER BY products.id ASC
        """
    ).fetchall()
    products = []
    for row in rows:
        item = product_dict(row)
        item["selected_at"] = row["selected_at"]
        products.append(item)
    return products


def approve_product(
    connection: sqlite3.Connection, reviewer_id: str, product_id: int, body: dict
) -> dict:
    note = _clean_note(body)
    now = utc_now()
    with transaction(connection):
        row = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "商品不存在")
        status = row["review_status"]
        if status == "approved":
            raise ApiError(409, "already_approved", "商品已审核通过，不能重复审核")
        if status != "pending":
            raise ApiError(
                409,
                "invalid_transition",
                f"当前状态为 {status}，不能审核通过",
            )
        updated = connection.execute(
            """
            UPDATE products
            SET review_status = 'approved', updated_at = ?
            WHERE id = ? AND review_status = 'pending'
            """,
            (now, product_id),
        )
        if updated.rowcount != 1:
            raise ApiError(409, "invalid_transition", "审核状态已变化，未写入")
        try:
            review_cursor = connection.execute(
                """
                INSERT INTO product_reviews (
                    product_id, reviewer_id, decision, note, reviewed_at
                ) VALUES (?, ?, 'approved', ?, ?)
                """,
                (product_id, reviewer_id, note, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(409, "invalid_transition", "不能写入重复审核记录") from exc
        product = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        review = connection.execute(
            "SELECT * FROM product_reviews WHERE id = ?",
            (review_cursor.lastrowid,),
        ).fetchone()
    return {"product": product_dict(product), "review": review_dict(review)}


def select_product(
    connection: sqlite3.Connection, operator_id: str, product_id: int
) -> dict:
    now = utc_now()
    with transaction(connection):
        row = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "商品不存在")
        if row["review_status"] != "approved":
            raise ApiError(409, "not_approved", "只有审核通过的商品才能选品")
        existing = connection.execute(
            "SELECT id FROM selections WHERE product_id = ?",
            (product_id,),
        ).fetchone()
        if existing is not None:
            raise ApiError(409, "already_selected", "该商品已选品，不能重复选品")
        try:
            cursor = connection.execute(
                """
                INSERT INTO selections (product_id, operator_id, selected_at)
                VALUES (?, ?, ?)
                """,
                (product_id, operator_id, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(409, "already_selected", "该商品已选品，不能重复选品") from exc
        product = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        selection = connection.execute(
            "SELECT * FROM selections WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return {"product": product_dict(product), "selection": selection_dict(selection)}
