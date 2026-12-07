-- Migration 001. Idempotent bootstrap for the local MVP database.
-- review_status is pending, approved, or rejected.
-- rejected is stored and constrained here. This MVP has no reject API.

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    brand TEXT NOT NULL,
    quantity TEXT NOT NULL,
    specification TEXT NOT NULL,
    price TEXT NOT NULL,
    features TEXT NOT NULL,
    source_statement TEXT NOT NULL,
    material TEXT NOT NULL,
    dimensions TEXT NOT NULL,
    weight TEXT NOT NULL,
    fabric TEXT NOT NULL,
    wet_thickness TEXT NOT NULL,
    standard TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products (id),
    reviewer_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    note TEXT,
    reviewed_at TEXT NOT NULL,
    UNIQUE (product_id)
);

CREATE TABLE IF NOT EXISTS selections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products (id),
    operator_id TEXT NOT NULL,
    selected_at TEXT NOT NULL,
    UNIQUE (product_id)
);

CREATE INDEX IF NOT EXISTS idx_products_merchant_id ON products (merchant_id);
CREATE INDEX IF NOT EXISTS idx_products_review_status ON products (review_status);
