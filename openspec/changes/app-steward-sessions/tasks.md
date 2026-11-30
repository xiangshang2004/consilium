# 实施任务

## 1. 总线

- [x] 1.1 迁移：`sessions`、`stewards` 表，`tasks.assigned_session`、`missions.owner_session`、`missions.owner_peer`。
- [x] 1.2 会话活动记录与在线判定（等待租约＋最近活动）。
- [x] 1.3 路由：handler 计算、孤儿判定；领件排除他人在线会话的条目，管家范围。
- [x] 1.4 领件 `task_ids`、`detail=summary`、整包上限降级；`consilium_get_task`。
- [x] 1.5 `consilium_assign`：换管家、会诊负责会话、任务改派（含静默退回）。
- [x] 1.6 `requeue` 的 `ring`；派任务、建会诊可指定会话；建会诊记负责会话和 tier。
- [x] 1.7 seq 文件的管家和会话视图，等待按视图唤醒；回收循环对新孤儿响铃。
- [x] 1.8 `consilium_status` 输出管家名单和积压。

## 2. 窗口

- [x] 2.1 左下角各 app 显示管家、积压、最老等待；离线或孤儿时标红。
- [x] 2.2 管家面板：会话名单、换管家、整批交给管家、转给其他会话。
- [x] 2.3 负责关系在左下角管家面板里显示和交回（窗口只列窗口里发起的会诊，peer 自建会诊不进对话列表，所以不放标题栏）。

## 3. 文档与验证

- [x] 3.1 测试覆盖路由、孤儿、按条领件、摘要、静默退回、改派。
- [x] 3.2 更新 README（中英）、两份技能说明、Claude 待命提示词与 CHANGELOG。
- [ ] 3.3 发布前备份 `bus.db`，用 M-6282F095 的真实场景验证。
