# 设计

## 路由规则

任务或事件发往 app P 时，按下面顺序决定由哪个会话处理（结果记为 handler，空串表示管家）：

1. 任务的 `assigned_session`；
2. 否则，若会诊的 `owner_peer` 是 P，用会诊的 `owner_session`；
3. 否则为空，即归管家。

handler 不在线时视为空，归管家，并标为“孤儿”（`orphaned_from` 记原会话）。不改库里的 `assigned_session`，原会话回来后自动接回。

## 在线判定

会话在线 = 有挂着的等待（`waiters/<peer>/*.lease` 里的 `session_label`），或 `sessions.last_seen_at` 在 `CONSILIUM_SESSION_STALE_SEC`（默认 600 秒，即 10 分钟）之内。领件、等待、上报进度、回执、建会诊、派任务，凡带 `session_label` 的调用都刷新 `last_seen_at`。

## 管家

`stewards(peer_id PK, session_label, assigned_at, assigned_by)`。没登记时管家名取 `<peer>-standby`。管家在线判定同上。

## 领件

- 管家（`session_label` 等于本 app 管家名）不传 `scope` 时使用新的 `steward` 范围：所有会诊中 handler 为空或为自己的条目，含孤儿。
- 其他会话：原有 `consilium`/`other`/`all` 过滤照旧，另外排除 handler 是其他在线会话的条目。
- `task_ids`：只认领列出的排队任务，事件只确认这些任务的事件。
- `detail`：`full`（默认）或 `summary`。摘要只含任务号、会诊、标题、提示词前 300 字和长度、指派会话、孤儿来源，不带对话历史和附件。`full` 时整包超过 `CONSILIUM_PICKUP_BUDGET_CHARS`（默认 60000 字符）后，剩下的任务降为摘要并标 `truncated=true`。
- 新工具 `consilium_get_task(task_id)` 返回单条全文、对话历史和附件，只读。

## 唤醒

seq 文件新增 `steward`（handler 为空的部分）和 `sessions`（按会话名统计的部分）。等待时：管家用 `steward` 视图；带会话名且不是 standby 的等待者用 `session` 视图（自己名下的条目加上原 scope 视图）。守护进程的回收循环发现新孤儿时给该 app 响一次门铃。

## 交接

`consilium_assign(peer_id, ...)` 三种用法，一次只做一种：

- `steward_label`：把调用方 app 的管家改成该会话。
- `mission_id` + `owner_session`：改会诊负责会话（`owner_peer` = 调用方 app）；空串表示交回管家。
- `task_ids` + `session_label`：把这些任务派给该会话；空串表示交回管家。已认领、进行中、受阻、失败的任务先按 requeue 归档当前尝试再改派。`ring` 默认 true。

只能操作发给调用方 app 的任务。窗口里的同类操作走 `/api/assign`。

## 兼容

旧 `scope` 默认规则保留（label 以 standby 结尾 → consilium）。但若该 label 就是管家（含默认名），改用 `steward` 范围；这会让管家也接手 peer 自建会诊里没人负责的任务——这正是 11-23 的漏洞。
