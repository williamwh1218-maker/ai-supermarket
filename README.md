# ai-supermarket

仓库根目录的 HTML / Markdown 仍是静态界面原型，没有接后端。

本分支增加一个本地 MVP：商家提报商品 → 平台审核通过 → 商品进入选品列表 → 平台标记选品。数据写在 SQLite 文件里。

运行方式、本地测试令牌和接口说明见 [docs/api.md](docs/api.md)。运营选品页在服务启动后打开 `/operator/select`，已选商品的按钮会按 `selected_at` 禁用。商家提报页在服务启动后打开 `/merchant`：商品提报调用 `POST /api/merchant/products`，商品列表调用 `GET /api/merchant/products`。平台审核页在服务启动后打开 `/platform/review`：待审核列表调用 `GET /api/platform/products?status=pending`，通过调用 `POST /api/platform/products/{id}/approve`。顾客选品页在服务启动后打开 `/customer/select`：只请求 `GET /api/customer/products`，展示已经审核通过且已选品的商品。根目录的静态原型页面（含 `merchant.html`、`platform-review-layout.html`、`index.html` 和 `select-layout.html`）仍然不接这个 API。

```bash
python3 -m backend.server --db data/supermarket.sqlite --host 127.0.0.1 --port 8080
python3 -m unittest discover -s tests -t . -v
```

`local-test-merchant`、`local-test-reviewer`、`local-test-operator` 是仓库里的假令牌，只供本机测试，不是生产凭证。
