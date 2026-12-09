# 商品提报 → 审核 → 选品 → 顾客可见 API

本地 MVP。商家提交商品，平台审核人通过，商品进入选品列表，平台运营标记选品。顾客页只读取已经审核通过并且已经选品的商品。数据写入 SQLite 文件。服务重启后数据仍在。

静态原型页面（`index.html`、根目录 `merchant.html` 等）没有接这个 API，仍是原来的界面示意。商家提报的本地入口是服务提供的 `/merchant`，不是根目录那个原型文件。

本服务只监听本机，不调用外部身份、支付、短信或对象存储。

## 如何运行

在仓库根目录执行：

```bash
python3 -m backend.migrate --db data/supermarket.sqlite
python3 -m backend.server --db data/supermarket.sqlite --host 127.0.0.1 --port 8080
```

`backend.server` 启动时也会执行同一套迁移。迁移脚本是 `backend/migrations/001_init.sql`。版本是否已应用、执行建表、写入版本号，这三步在同一个写事务里完成。另一个进程会等到事务提交后再看版本，因此并发初始化不会把同一版本登记两次，失败时也不会留下半张表。重复执行不会清空已有数据。

默认只绑定 `127.0.0.1`。数据库路径可用 `--db` 或环境变量 `SQLITE_PATH`。

演示首页：`http://127.0.0.1:8080/`。首页只有商家提报、平台核验、顾客固定推荐对话这几项入口，不放运营选品入口，也不把运营选品写成演示步骤。

商家提报页：`http://127.0.0.1:8080/merchant?page=submit`。页面提供抹布、垃圾袋两套标成「演示」的模板。先填执行标准，再请求 `GET /api/demo/match?standard=`。只有目录里「已核对」且适用于该类目的标准会展开类目字段。标准号、名称、官方出处和「待确认」来自 `GET /api/demo/templates`。检测报告是选填，只能选用目录里的演示报告。

平台审核页：`http://127.0.0.1:8080/platform/review`。待审详情展示商家申报的执行标准、类目、类目参数和声明。报告单独展示，并带「模拟资料」「商家提供 · 平台仅展示」。没有报告也可以通过。通过不会写入检测结论。

顾客固定对话：`http://127.0.0.1:8080/customer/chat`。页面只请求 `GET /api/demo/customer-chat`。每次回复最多 4 件商品，数据写在 `backend/demo_catalog.py`，不查商品表。

运营选品页仍是 `http://127.0.0.1:8080/operator/select`。页面只根据列表里的 `selected_at` 禁用「选品」按钮。`GET /api/products/selection` 和 `POST /api/platform/products/{id}/select` 的字段与调用方式和原来相同，不返回类目申报。

商家后台页：`http://127.0.0.1:8080/merchant`。默认令牌是 `local-test-merchant`。商品提报表单把页面字段 `qty`、`spec`、`source`、`size`、`thickness` 分别提交为 `quantity`、`specification`、`source_statement`、`dimensions`、`wet_thickness`，其余字段按 API 原名提交。成功后页面显示返回的商品编号和 `pending` 状态，并重新请求 `GET /api/merchant/products`。列表只显示当前令牌对应商家的商品。401、403、400 以及服务不可用时只显示错误，不显示成功。核验状态页用同一份商品数据分开显示核验状态和报告提供状态。没有报告也可以核验通过。订单列表仍是界面示意。顾客侧静态原型（`index.html`、`select-layout.html` 等）仍然不接这个 API。

新版提报表单在选中演示模板后会带 `demo_form: true`。这时执行标准必须匹配已核对类目，并写入对应的 `demo_declaration`。标准改成未知或待确认后，不能带着旧类目字段提交，也不能作为无类目商品提交。不带 `demo_form` 的旧请求仍可以不带类目申报。运营选品接口不读取这个字段。

平台审核页：`http://127.0.0.1:8080/platform/review`。默认令牌是 `local-test-reviewer`。页面请求 `GET /api/platform/products?status=pending`，点击「通过」后请求 `POST /api/platform/products/{id}/approve`，请求体为 `{}`。成功后显示商品编号和 `approved`，并重新加载待审核列表，该商品不再出现在待审核列表。审核通过的商品仍会出现在运营选品接口里，但演示首页不提供该入口。缺少令牌、令牌无法识别、角色不对、重复通过，以及服务不可用时，只显示错误，不显示成功。重复通过时页面显示接口返回的冲突说明，不新增审核记录。本页不提供驳回。根目录 `platform-review-layout.html` 仍是界面示意，不接这个 API。

顾客选品页：`http://127.0.0.1:8080/customer/select`。页面请求 `GET /api/customer/products`，只渲染已经审核通过且已选品的商品。卡片字段是名称、品牌、价格、规格、产品特点和来源，都来自数据库。列表为空时显示「暂无已入选商品」。请求失败、响应不是成功 JSON，或 `products` 不是数组时，只显示错误，不填入商品。商品文本用文本节点写入，不把商品字段当成 HTML。点击「选择这件」只在本页记下这次选择，不创建订单，也不调用支付、库存、物流或检测。这个接口不使用令牌。根目录 `index.html` 和 `select-layout.html` 仍是界面示意，不接这个 API。

## 如何测试

在仓库根目录执行，不访问外部网络：

```bash
python3 -m unittest discover -s tests -t . -v
```

测试会启动本机 API 进程，写入临时 SQLite 文件，并在进程退出后重新打开该文件。

## 本地测试令牌

下面这些 Bearer 令牌是写在仓库里的固定假身份，只给本机开发和自动化测试用。它们不是生产凭证，不对应真实商家、顾客、订单或支付账号。

请求头：`Authorization: Bearer <token>`

| 令牌 | 角色 | 身份 id | 可以做的事 |
|---|---|---|---|
| `local-test-merchant` | merchant | `merchant-test-1` | 提交并读取自己的商品 |
| `local-test-merchant-2` | merchant | `merchant-test-2` | 另一家商家，只能看到自己的商品 |
| `local-test-reviewer` | platform_reviewer | `reviewer-test-1` | 查看待审商品并审核通过 |
| `local-test-operator` | platform_operator | `operator-test-1` | 查看已通过商品并选品 |

没有令牌、令牌无法识别：`401`。角色不对：`403`。服务端会拒绝越权请求，不依赖页面上藏按钮。

## 审核状态

`products.review_status` 只有三种：

- `pending`：商家已提交，等待审核。创建接口由服务端写入这个值，客户端传别的状态也会被忽略。
- `approved`：审核通过，才会出现在选品列表。
- `rejected`：已在表约束和状态流转里定义。当前没有驳回接口，也没有驳回页面。不是 `pending` 的商品不能再次通过；不是 `approved` 的商品不能选品。

## 接口

### `POST /api/merchant/products`

商家提交一件商品。角色：`merchant`。成功 `201`。

服务端写入 `review_status=pending`，`merchant_id` 取自令牌，不采用请求体里的同名字段。

```json
{
  "name": "超细纤维清洁布",
  "brand": "示意品牌甲",
  "quantity": "5片/袋",
  "specification": "30 × 30 cm",
  "price": "24.80",
  "features": "吸水快，可重复使用",
  "source_statement": "示意商家所述，未经核验",
  "material": "超细纤维",
  "dimensions": "30 × 30 cm",
  "weight": "约 150 g/袋（5片）",
  "fabric": "超细纤维绒面，无复合层",
  "wet_thickness": "约 0.3 cm",
  "standard": "GB/T ××××"
}
```

以上是示意字段，不是真实在售商品。`price` 建议用字符串，以免小数格式被改写。

### `GET /api/merchant/products`

商家读取自己提交的商品。角色：`merchant`。

### `GET /api/merchant/products/{id}`

商家读取自己的一件商品。不是自己的商品返回 `404`。

### `GET /api/platform/products?status=pending`

审核人查看待审商品。角色：`platform_reviewer`。`status` 必须是 `pending`。

### `POST /api/platform/products/{id}/approve`

审核人通过一件待审商品。角色：`platform_reviewer`。

可选请求体：`{"note": "信息齐全"}`。成功时商品变为 `approved`，并插入一行 `product_reviews`（`decision` 为 `approved`）。

已经通过：`409`，`error.code` 为 `already_approved`，不会再插入审核行。其他非 `pending` 状态：`409`，`error.code` 为 `invalid_transition`。

### `GET /api/products/selection`

只返回 `review_status=approved` 的商品。角色：`platform_operator`。未审核商品不会出现。

每件商品额外带有 `selected_at`。还没选品时为 `null`；已经选品时为 `selections.selected_at`。运营页用这个字段禁用重复选品。服务重启或刷新页面后，重新请求本接口仍能看出哪一件已选。重复点击选品仍由服务端返回 `409`。

### `POST /api/platform/products/{id}/select`

运营选品。角色：`platform_operator`。商品必须已经是 `approved`。成功时插入一行 `selections`。

未通过：`409`，`error.code` 为 `not_approved`，不插入选品行。已经选过：`409`，`error.code` 为 `already_selected`，不插入第二行。

### `GET /api/demo/templates`

不需要令牌。返回抹布、垃圾袋两套演示模板，以及每套模板核对过的标准。`check` 为 `已核对` 或 `待确认`。`applicable` 为 true 的已核对标准才会在匹配接口里打开类目字段。

### `GET /api/demo/match?standard=`

不需要令牌。按标准号匹配类目。比较时忽略空格和大小写。匹配不到、或该标准号在目录里是待确认时，`category_id` 为 null，`standard.check` 为 `待确认`，`fields` 为空。

### `GET /api/demo/customer-chat`

不需要令牌。返回固定对话。不读取商品表，也不读取审核结果。每个带 `products` 的回复最多 4 件。`scene_label` 是脚本原文，可以是 `已检测（模拟）`、`未检测（模拟）` 或 null。它不由 `report` 是否存在推算。有报告时，`report.labels` 含 `模拟资料` 和 `商家提供 · 平台仅展示`。

### 类目申报

`POST /api/merchant/products` 仍要求原来的全部字段。可以额外带 `demo_declaration`：

```json
{
  "demo_declaration": {
    "category_id": "cleaning_cloth",
    "claims": "商家声明：供厨房台面反复擦拭。此为申报声明，不是检测结论。",
    "category_params": {
      "material": "超细纤维（演示）",
      "dimensions": "30 × 30 cm",
      "weight": "约 40 g/片（演示）",
      "fabric": "超细纤维织物（演示）",
      "wet_thickness": "约 0.2 cm（演示）"
    },
    "report_demo_id": "cleaning-cloth-report"
  }
}
```

`report_demo_id` 可以省略。服务端只用商品里的 `standard` 做匹配，不接受客户端自己写的核对结果。标准对不上类目时返回 `400`，不插入商品。报告内容由服务端按演示目录抄入，并固定带上那两句标注。

新版提报表单在选中演示模板后提交时带 `demo_form: true`。这时必须有匹配上的 `demo_declaration`。执行标准改成未知或待确认后，带着旧类目字段会返回 `400`，不带类目申报也会返回 `400`，都不会插入商品。不带 `demo_form` 的旧请求仍可以不写类目申报。`declaration.report_provision_status` 为「商家已提供」或「商家未提供」，和商品的 `review_status` 分开。

商家读取和待审列表里的商品会多一个 `declaration`。没有申报时为 null。审核通过接口和选品接口的商品对象不带这个字段。`product_reviews.decision` 仍只是 `approved`，不会变成检测结论。

类目申报存在 `product_declarations`。`products` 的列没有增加。这张表由 `init_db` 在迁移 001 之后补建，因此 `schema_migrations` 仍只有 `001_init`。

### `GET /api/customer/products`

只读。不需要令牌。请求头里的 `Authorization` 会被忽略，也不会因此多返回字段。只返回同时满足 `review_status=approved` 且在 `selections` 里有一行的商品。未审核、已驳回、已审核但尚未选品的商品都不会出现。查询参数不改变这个范围。

成功 `200`：

```json
{
  "products": [
    {
      "id": 1,
      "name": "超细纤维清洁布",
      "brand": "示意品牌甲",
      "price": "24.80",
      "specification": "30 × 30 cm",
      "features": "吸水快，可重复使用",
      "source_statement": "示意商家所述，未经核验",
      "selected_at": "2026-01-01T00:00:00Z"
    }
  ]
}
```

以上是字段形状的示意，不是预置商品。空库返回 `{"products": []}`。`name`、`brand`、`price`、`specification`、`features`、`source_statement` 来自 `products`，`selected_at` 来自 `selections`。不返回 `merchant_id` 或审核备注。

本接口不写入。`POST` 等方法返回 `405`。它不创建订单。

## 错误体

失败时响应是 JSON：

```json
{"error": {"code": "already_approved", "message": "商品已审核通过，不能重复审核"}}
```

| HTTP | code | 何时出现 |
|---|---|---|
| 400 | `validation_error` | 缺字段、字段类型不对、待审列表的 status 不是 pending |
| 401 | `unauthorized` | 没有令牌或令牌无法识别 |
| 403 | `forbidden` | 角色不能做这个操作 |
| 404 | `not_found` | 商品不存在，或商家读取别人的商品 |
| 405 | `method_not_allowed` | 路径存在但方法不对 |
| 409 | `already_approved` | 重复审核通过 |
| 409 | `invalid_transition` | 当前状态不允许通过，例如 `rejected` |
| 409 | `not_approved` | 选品时商品还不是 `approved` |
| 409 | `already_selected` | 重复选品 |

## 数据表

- `products`：商品与 `review_status`
- `product_reviews`：一次审核决定，同一商品最多一行
- `selections`：一次选品，同一商品最多一行

建表语句见 `backend/migrations/001_init.sql`。
