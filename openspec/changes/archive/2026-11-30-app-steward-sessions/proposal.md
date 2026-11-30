# 每个 app 一个管家会话

## Why

2026-11-30 发现：会诊 M-6282F095 里排给 Claude 的 29 条任务从 11-23 起一直排队。原负责会话已归档，总线只认 app（peer），不认具体会话，所以没人发现。补救时又碰到三个问题：领件只能按会诊整批领，想领 3 条结果 29 条全被领走；领件结果近 50 万字符，撑爆调用方上下文；逐条退回（requeue）时每条都响门铃，把挂着的待命端反复叫醒。

使用者的要求：每个 app 单独一个会话负责 Consilium，像管家一样负责交接、分配和传话，任务不落下。

## What Changes

- 每个 app 登记一个**管家会话**（`session_label`）。没登记时沿用 `<peer>-standby`。
- 任务可以派给**具体会话**（`assigned_session`）；会诊可以登记**负责会话**（`owner_session`），之后派给该 app 的任务默认归它。
- 总线记录每个会话的最近活动。负责会话离线超过时限（默认 10 分钟，且没有挂着的等待）后，它名下排队的任务和回执自动归管家，并叫醒管家。
- 领件（`consilium_pickup_inbox`）不会拿走派给其他在线会话的任务；支持 `task_ids` 只领指定几条；支持 `detail=summary` 只回摘要；整包超过上限时自动降为摘要，全文用新工具 `consilium_get_task` 单条取。
- 新工具 `consilium_assign`：换管家、改会诊负责会话、把任务分配或转交给某个会话（已认领的先静默退回）。`consilium_dispatch_task` 和建会诊时的任务可直接指定会话，用来传话。
- `consilium_requeue_task` 加 `ring`，默认 `true`；传 `false` 时不响门铃。
- `consilium_status` 增加各 app 管家、会话名单、积压数和最老一条的等待时间。
- 窗口左下角每个 app 显示管家、积压数和最老等待时间；管家离线或有孤儿任务时标红，点开可以换管家、整批交给管家或转给其他会话。面板里列出各会话的在线状态、负责的会诊和排队任务。
- 工具 schema 补齐：`create_mission` 增加 `tier`、`owner_session`，任务项增加 `session_label`。

## Capabilities

### Modified Capabilities

- `bus`：会话名单与在线判定、管家、任务路由、按条领件和摘要、静默退回。
- `dashboard`：管家与积压显示、交接操作。

## Impact

SQLite 新增 `sessions`、`stewards` 两张表，`tasks.assigned_session`、`missions.owner_session`、`missions.owner_peer` 三列；新代码首次启动时自动迁移，发布前按惯例把 `bus.db` 备份到 `backups/`。旧客户端不传新参数时行为不变，只是不再拿走派给其他在线会话的任务。
