# ai-supermarket

仓库根目录的 HTML / Markdown 仍是静态界面原型，没有接后端。

本地服务的演示入口是 `/`。演示有两条路径：商家在 `/merchant?page=submit` 提交后，到 `/platform/review` 做商品信息核验；顾客在 `/customer/chat` 看一段固定的 AI 推荐对话。演示首页不放运营选品入口。运营选品接口和 `/operator/select` 仍保留，已选商品的按钮仍按 `selected_at` 禁用。

商家提报调用 `POST /api/merchant/products`，商品列表调用 `GET /api/merchant/products`。平台审核页请求 `GET /api/platform/products?status=pending`，通过调用 `POST /api/platform/products/{id}/approve`。顾客固定对话请求 `GET /api/demo/customer-chat`，不读取商家提交的商品。原来的顾客选品页 `/customer/select` 仍只请求 `GET /api/customer/products`。根目录的静态原型页面（含 `merchant.html`、`platform-review-layout.html`、`index.html` 和 `select-layout.html`）仍然不接这个 API。

运行方式、本地测试令牌和接口说明见 [docs/api.md](docs/api.md)。

```bash
python3 -m backend.server --db data/supermarket.sqlite --host 127.0.0.1 --port 8080
python3 -m unittest discover -s tests -t . -v
```

`local-test-merchant`、`local-test-reviewer`、`local-test-operator` 是仓库里的假令牌，只供本机测试，不是生产凭证。
