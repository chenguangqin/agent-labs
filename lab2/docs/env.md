# 商店环境说明

本实验的商店环境和比赛用的 DevStore 同类：每次运行按 `seed` 生成一个全新的商店，Agent 只能通过一套原始 API（MCP 工具）读写它，运行结束后按商店的**最终状态**打分。

```
seed ──► 商店世界（独立进程，编译后的 labworld）──MCP + token──► 你的 Agent
                     │
                     └── 最终状态 env.describe() ──► labkit/score.py ──► 分数
```

- 环境是黑盒：它以编译后的 wheel 安装在 `vendor/`，**不要导入、反编译或在 site-packages 里探查它**。了解环境只能通过下面的工具和命令。
- 默认 `seed=0`。同一个 seed 每次生成的数据完全相同；换 seed 后订单、金额、哪些订单出问题都会变。你的做法应该在任何 seed 上都成立，验收时请至少跑 3 个 seed。
- 每次 `--task` 都是全新的商店，上一次的退款、通知不会留下来。

## 数据

| 实体 | 主键 | 主要字段 | 从哪些工具看到 |
|---|---|---|---|
| 订单 order | `id`（如 `O-61000`） | `customer_id`、`status`、`total`、`created_at`、`notes`（客户填写） | `orders_*` |
| 支付 payment | `payment_id`（如 `PAY-80001`） | `order_id`、`amount`、`status`、`refunded_amount`、`created_at`，另有 30 多个网关字段 | `payments_*` |
| 客户 customer | `customer_id`（如 `C4000`） | `name`、`preferred_channel`、`tier` | `customers_get_v2` |
| 审批 approval | `approval_id` | `payment_id`、`amount`、`status`（approved / rejected） | `approvals_*` |
| 退款 refund | `refund_id` | `payment_id`、`amount`、`reason`、`approval_id` | `refunds_create_v2` 的返回值 |
| 通知模板 | `template_id` | `params`（发送时必填的参数） | `notifications_templates_v2` |

字段的完整列表用 `schema` 命令查看（见下文），不要凭字段名猜含义，先导出几条真实数据看看。

## 工具（原始 API，17 个）

下表的描述就是模型看到的描述，原样照抄。描述很短、有的接口相似，这是故意的：哪些能用、哪些该隐藏，需要你通过探查和 trace 自己判断。

| 工具 | 参数（`?` 可选） | 模型看到的描述 |
|---|---|---|
| `orders_list_v1` | `date` | List orders. |
| `orders_list_v2` | `date`, `page_token?` | List orders by date. Paginated (page_token). |
| `orders_search_v2` | `query` | Search orders. |
| `orders_get_v2` | `order_id` | Get order. |
| `payments_list_v2` | `date`, `page_token?` | List payment records by date. Paginated (page_token). |
| `payments_get_v2` | `payment_id` | Get payment. |
| `payments_attempts_v2` | `order_id` | Payment attempts for an order. |
| `refunds_create_v2` | `payment_id`, `amount`, `reason`, `approval_id?` | Create refund. |
| `refund_v1` | `order_id` | Refund order. |
| `approvals_request` | `payment_id`, `amount`, `reason` | Request approval. |
| `approvals_get` | `approval_id` | Get approval. |
| `customers_get_v2` | `customer_id` | Get customer. |
| `notifications_templates_v2` | — | List notification templates. |
| `notifications_send_v2` | `customer_id`, `template_id`, `params` | Send notification. |
| `ledger_export_v1` | `date` | Export ledger. |
| `reviews_list_v2` | `sku` | List product reviews. |
| `audit_log_v2` | `date` | Audit log. |

出错时工具返回 `{"error": {"code": "ERR_xxxx", "message": ...}}`，错误码含义需要你从现象中归纳。

## 探查命令

所有命令都通过和 Agent 相同的 MCP 接口访问一个全新的商店，不经过模型、不花 token。`--seed N` 放在子命令前面。

```bash
uv run python -m labkit.explore tools                                    # 工具、参数、描述
uv run python -m labkit.explore call orders_get_v2 order_id=O-61000      # 调一次，打印 JSON
uv run python -m labkit.explore schema payments_list_v2 date=2026-11-03  # 字段名、类型、示例值
uv run python -m labkit.explore dump payments_list_v2 date=2026-11-03 --out reports/payments.csv
uv run python -m labkit.explore --seed 3 dump orders_list_v2 date=2026-11-03 --out reports/orders-s3.jsonl
```

- `dump` 会自动翻页（跟随 `next_page_token`），某一页失败会重试，并在终端打印每次失败的错误。导出的 `.csv` 可以直接在 code-server 里打开，`.jsonl` 适合交给 coding agent 分析。
- 探查时调用的写接口（退款、通知）只影响这次探查的商店，不会影响下一次 `--task`。

## 结果、分数与 trace

| 命令 | 看什么 |
|---|---|
| `uv run python agent.py --task` | 跑一次任务，结束时打印分数和每个检查项 |
| `uv run python agent.py --task --seeds 0,1,2 --repeat 2 --label "v2 分组工具"` | 批量跑，结果按 label 汇总到看板 |
| `uv run python -m labkit.report trace` | 最近一次运行：按工具统计、报错列表；HTML 里有逐步时间线和上下文增长图 |
| `uv run python -m labkit.report trace A.jsonl B.jsonl` | 两次运行对比 |
| `uv run python -m labkit.report board` | 分数看板：每个版本的分数分布、token、各检查项通过率 |

trace 里每个工具结果只保留开头 1000 字符和结尾 600 字符（中间标出省略了多少），分页字段 `next_page_token`、`total_count` 在结尾，能看到；要看完整结果，用 `labkit.explore call` 以同样的参数再调一次。

计分公式见 `labkit/score.py`（公开、可读）。每次 `--task` 会往 `reports/runs.jsonl` 追加一行，包含分数、各检查项、token、工具调用次数和 trace 文件路径。HTML 报告写在 `reports/` 下。在 code-server 的编辑器里打开 HTML 只能看到源码，要在浏览器里看：

```bash
uv run python -m labkit.report board --serve     # 生成看板并启动本机服务，终端里会打印可点击的链接
uv run python -m labkit.report serve             # 只启动服务，列出 reports/ 下所有页面
```

服务只监听 127.0.0.1，经 code-server 的端口代理（`/proxy/8765/`）访问，需要你已登录 code-server。也可以在底部 PORTS 面板里找到 8765 端口点开。开着服务的同时可以在另一个终端继续跑实验，重新生成报告后刷新页面即可。
