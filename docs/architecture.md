# 项目二 架构与数据架构说明

## 1. 目标与硬性约束

系统面向 HR 员工信息管理，硬性要求：并发写入下工号不重号；薪资每次变更可追溯；离职可恢复；报表秒开。

架构约束（对应指导书 A1–A6）：

| 编号 | 约束 | 本项目落实方式 |
| --- | --- | --- |
| A1 | 事务边界只覆盖 MySQL，禁止同请求双写 | 写服务只在 `transaction()` 内写 MySQL；请求结束后由 Worker 异步投影 |
| A2 | 跨库同步必须经 Outbox，防重复、防丢失 | 业务表与 `outbox_events` 同事务提交；Worker 幂等消费 + 重试 + stale 恢复 |
| A3 | 派生库只读，页面不得直接改 MongoDB | 页面/ API 的写操作全部走 `employee_service`；MongoDB 仅由 Worker 与运维重建脚本写入 |
| A4 | 工号由权威库生成 | MySQL `id_sequence` 行锁自增；MongoDB `id_counters` 仅作对比实验 |
| A5 | 权威库多表写入同事务；派生库可最终一致 | 员工 + 薪资流水 + Outbox 同事务；宽表/统计允许毫秒级滞后 |
| A6 | 说明为何不用跨库事务、不做双向同步 | 见第 9 节 |

## 2. 架构类型与组件

**多语言持久化（Polyglot Persistence）+ 权威库/派生库纵向分工 + Outbox 事件驱动最终一致。**

```mermaid
flowchart LR
    subgraph 写侧
        UI1[Flask 表单 / JSON API] --> CMD[命令入口<br/>白名单校验 + 事务编排]
        CMD -->|本地事务| MY[(MySQL 8.0<br/>departments / employees<br/>salary_history / outbox_events<br/>id_sequence)]
        MY -->|pending 事件| W[Outbox Worker]
    end
    subgraph 读侧
        UI2[Flask 页面] --> Q[查询入口]
        Q -->|列表 / 详情 / 报表| MG[(MongoDB<br/>employee_view / dept_stats<br/>audit_log / sync_metrics)]
    end
    W -->|幂等 upsert| MG
    Q -.未命中回源.-> MY
    REC[对账页面 / CLI] --> MY
    REC --> MG
```

| 层 / 组件 | 必须承担的职责 | 禁止事项 |
| --- | --- | --- |
| 命令入口 | 字段白名单校验、事务编排 | 不做报表聚合 |
| MySQL 权威库 | 员工主档、部门、薪资流水、事件表、工号序列 | 不承担列表与报表查询 |
| MongoDB 派生库 | 宽表快照、聚合结果、审计日志、弹性档案 | 不作为权威数据源、不被页面直接写 |
| 同步机制 | 消费事件表、幂等投影 | 不反向写权威库 |
| 查询入口 | 列表分页、详情、聚合统计、检索 | 不做任何写入 |
| 对账机制 | 输出两库差异清单 | 不自动修复 |

## 3. 数据架构

### 3.1 MySQL 权威库

| 表 | 关键字段 | 约束/索引 |
| --- | --- | --- |
| `departments` | `id`、`name`、`manager` | PK `id`；`uk_departments_name(name)` 唯一 |
| `employees` | `emp_no`、`name`、`dept_id`、`salary`、`hire_date`、`status`、`version`、`profile`、`updated_at` | PK `emp_no`；`idx_employees_dept_status(dept_id,status)`；`idx_employees_hire_date`；FK `dept_id → departments.id`；`CHECK salary >= 0` |
| `salary_history` | `id`、`emp_no`、`old_salary`、`new_salary`、`changed_at`、`operator` | PK `id`；`idx_salary_emp_time(emp_no,changed_at)`；FK 员工 |
| `outbox_events` | `id`、`event_id`、`aggregate_id`、`event_type`、`payload`、`status`、`retry_count`、`last_error`、`created_at`、`started_at`、`processed_at` | PK `id`；`uk_outbox_event_id(event_id)` 唯一；`idx_outbox_status_id(status,id)`；`idx_outbox_status_event(status,event_id)`；`idx_outbox_aggregate(aggregate_id,id)` |
| `id_sequence` | `name`、`seq` | PK `name`；`emp_no` 序列初始 100000 |

说明：

- `status` 为 `active / left`，软删除只改状态，不物理删除。
- `version` 是乐观锁版本号，每次修改 +1。
- `profile` 是弹性档案（技能/项目/证书）的权威 JSON 副本。原因见 3.3。
- 初始薪资也写一条 `0 → salary` 的薪资流水，保证“每次变更可追溯”。

### 3.2 MongoDB 派生库

| 集合 | 关键字段 | 索引 |
| --- | --- | --- |
| `employee_view` | `emp_no`、`name`、`dept_id`、`dept_name`、`salary`、`hire_date`、`status`、`deleted`、`version`、`updated_at`、`profile{skills,projects,certificates}` | `uk_emp_no` 唯一；`idx_dept_deleted(dept_id,deleted)`；`idx_name`；`idx_deleted_status_dept`；`idx_deleted_emp_no`；`idx_hire_date`；`idx_updated_at` |
| `dept_stats` | `dept_id`、`dept_name`、`headcount`、`avg_salary`、`max_salary`、`min_salary`、`refreshed_at` | `uk_dept_id` 唯一 |
| `audit_log` | `event_id`、`action`、`event_type`、`emp_no`、`before`、`after`、`operator`、`version`、`ts` | `uk_audit_event(event_id)` 唯一；`ttl_audit_ts(ts)` 90 天；`idx_emp_ts` |
| `sync_metrics` | `event_id`、`emp_no`、`source`、`event_created_at`、`projected_at`、`latency_ms`、`created_at` | `ttl_metric(created_at)` 30 天；`idx_metric_emp` |
| `id_counters` | `_id`、`seq` | 仅方案对比，不参与生产工号生成 |

### 3.3 关联、冗余与档案归属

1. **跨库业务主键是工号**。MySQL 用 `emp_no` 主键，MongoDB 用 `emp_no` 唯一索引；对账、重投、幂等都以工号为锚点。
2. **宽表冗余部门名称**。列表页直接读 `employee_view.dept_name`，不做 `$lookup`，避免关联查询拖慢分页。
3. **部门外键参照完整性只在 MySQL 维护**。MongoDB 不建外键；部门改名时需要后续事件/重建刷新（当前演示未提供部门管理页面，部门种子固定）。
4. **弹性档案的权威副本为什么在 MySQL**：A3 禁止页面直接写 MongoDB；若档案只存 MongoDB，编辑时就必须“读派生库 → 回写派生库”，违反 A3 且引入双写。把档案作为员工聚合的 JSON 字段随主档同事务保存，事件携带完整快照，MongoDB 宽表冗余该档案用于一次查询展示。文档模型的灵活性体现在宽表嵌套结构与聚合管道上。
5. **MongoDB 不是主从复制**。它不订阅 MySQL binlog，而是消费业务事件，按职责投影。

## 4. 七条数据流向

### 4.1 新增员工

1. 命令入口只接受白名单字段：`name、dept_id、salary、hire_date、skills、projects、certificates、operator`；未知字段直接 400。
2. 校验姓名非空、部门存在、薪资范围、入职日期格式、档案条目结构。
3. 事务开始：
   - `SELECT seq FROM id_sequence WHERE name='emp_no' FOR UPDATE`，递增得到 `EMP100001`；
   - `INSERT employees`（version=1）；
   - `INSERT salary_history`（0 → salary）；
   - `INSERT outbox_events`（`EMPLOYEE_CREATED`，payload 含 `after` 完整快照）；
   - 提交。
4. 请求返回工号；Worker 异步消费事件，upsert `employee_view`、写 `audit_log`、写 `sync_metrics`、刷新 `dept_stats`。
5. 页面立即跳详情；若 Worker 尚未投影，详情回源 MySQL 并提示。

### 4.2 修改与调岗

1. 事务内 `SELECT ... FOR UPDATE` 锁员工行。
2. 比较提交的 `version` 与当前 `version`；不一致返回 409，提示刷新。
3. 校验新部门；若薪资变化写 `salary_history(old,new,changed_at,operator)`。
4. 更新员工字段，`version + 1`，写 `EMPLOYEE_UPDATED` 事件，payload 同时带 `before` 与 `after`。
5. Worker 只在新事件 `version >=` 派生库版本时覆盖；调岗时同时刷新新旧部门统计。

### 4.3 离职与恢复

1. 离职：`status='left'`、`version+1`，写 `EMPLOYEE_LEFT`；MongoDB `deleted=true`。
2. 列表查询固定 `deleted=false`，所以离职员工不再出现；详情仍可直达，显示“已删除”与恢复按钮。
3. 恢复：`status='active'`、`version+1`，写 `EMPLOYEE_RESTORED`；MongoDB `deleted=false`，列表重现。
4. 数据全程保留，不做物理删除。

### 4.4 投影

1. Worker 用 `SELECT ... FOR UPDATE SKIP LOCKED` 领取一批 `pending` 事件，置为 `processing` 后提交。
2. 逐条应用：
   - 读 `employee_view` 当前版本；
   - 旧事件（版本更低）直接跳过；
   - `update_one({emp_no, version: {$lte: 新版本}}, {$set: 快照})`，不存在则插入；
   - `audit_log` 以 `event_id` 唯一索引防重复；
   - 写 `sync_metrics` 记录延迟；
   - 整批结束后刷新 `dept_stats`。
3. 成功置 `done`；异常 `retry_count+1`，小于上限回 `pending`，达到上限置 `failed` 并记录 `last_error`。
4. Worker 启动时把停留超过 120 秒的 `processing` 恢复为 `pending`。

### 4.5 查询

- 列表：MongoDB `count_documents` + `find().sort().skip().limit()`；筛选条件为部门、入职时间区间；默认按工号升序。
- 详情：优先 `employee_view.findOne({emp_no})`；未命中回源 MySQL 主档，标记 `source=mysql-fallback`。
- 薪资流水：始终读 MySQL 权威表。
- 审计日志：读 MongoDB `audit_log`。
- 查询入口不写任何库；回源只读。

### 4.6 报表

两条路径：

1. **物化结果（默认，秒开）**：Worker 每批事件后对 `employee_view` 执行一次 `$match + $group`，把结果 upsert 到 `dept_stats`（含零人在职部门）；页面直接读 `dept_stats`。
2. **实时聚合（`?live=1`）**：页面请求时直接对 `employee_view` 执行聚合管道：

```javascript
[
  { $match: { deleted: false, status: "active" } },
  { $group: {
      _id: { dept_id: "$dept_id", dept_name: "$dept_name" },
      headcount: { $sum: 1 },
      avg_salary: { $avg: "$salary" },
      max_salary: { $max: "$salary" },
      min_salary: { $min: "$salary" }
  }},
  { $sort: { headcount: -1, "_id.dept_id": 1 } }
]
```

结果按人数降序；空部门补 0，保证报表完整。

### 4.7 故障分支

| 故障 | 处理 |
| --- | --- |
| Worker 停机 | 事件在 MySQL 积压；重启后按 id 顺序追平；`worker_downtime_test` 记录积压与追平耗时 |
| 投递失败 | 单条事件重试 3 次；仍失败置 `failed` 并记录错误；`fault_demo requeue` 可重新排队 |
| 两库不一致 | `reconcile` 输出缺档/薪资/状态/部门差异；不自动修复；管理员可执行 `rebuild_projection` 重建派生库 |
| Worker 崩溃 | 启动时恢复 stale `processing` 事件，避免永久卡住 |
| MongoDB 不可用 | 列表/详情回源 MySQL；报表显示不可用，不影响写侧 |

## 5. Outbox 机制细节

### 5.1 事务性发件箱

业务表与事件表在同一个 MySQL 本地事务中提交。只要事务成功，事件一定存在；只要事务回滚，事件一定不存在。这样把“业务成功”和“事件必达”绑定在一起。

### 5.2 领取与确认

```sql
SELECT id, event_id, aggregate_id, event_type, payload, retry_count, created_at
FROM outbox_events
WHERE status = 'pending'
ORDER BY id ASC
LIMIT 200
FOR UPDATE SKIP LOCKED;
```

领取后置 `processing`，处理完置 `done`。`SKIP LOCKED` 支持多 Worker 并行而不重复领取。

### 5.3 幂等

- `employee_view.emp_no` 唯一索引 + 按工号 upsert：重复事件得到同一文档。
- 版本比较：只有 `新事件.version >= 派生库.version` 才覆盖，防止旧事件晚到导致回退。
- `audit_log.event_id` 唯一索引：同一事件重复投递不会重复审计。
- 实测：把已 `done` 事件重置为 `pending` 重投，审计仍 1 条、宽表仍 1 条。

### 5.4 顺序

- 单 Worker：按 `outbox.id` 升序，天然保证同一员工事件顺序。
- 多 Worker：领取条件增加 `MOD(CRC32(aggregate_id), 分片数) = 分片号`。同一工号哈希到固定分片，员工内顺序不变；不同员工可并行。
- 版本比较是第二道保险：即使发生跨分片乱序，旧事件也不会覆盖新快照。

## 6. 一致性与延迟

### 6.1 延迟定义

`sync_metrics.latency_ms = 投影完成时间 - outbox_events.created_at`，覆盖排队 + 投影全过程。页面统计最近 5000 条，使用 nearest-rank 计算 P50/P95。

### 6.2 实测结果

| 场景 | 样本 | P50 | P95 | max |
| --- | --- | --- | --- | --- |
| 稳态新增/修改 | 20 | 318.28ms | 415.52ms | 441.57ms |
| 页面累计稳态指标 | 25 | 264.88ms | 415.52ms | 441.57ms |
| 1 万条批量导入（仅参考，不计入稳态） | 5000 | 4132.96ms | 8021.93ms | 9527.15ms |

批量导入时生成速度远高于单 Worker 投影速度，队列积压导致延迟升高；这属于数据迁移场景。稳态 P95 为 415.52ms，满足 N3 ≤ 1s。

### 6.3 Worker 停机演练

`worker_downtime_test` 会：停机写入 30 条事件 → 等待 600 秒 → 一次性追平 → 对账。结果写入 `docs/worker_downtime_result.json`：

```
停机时长：600s
停机时积压：30 条
重启后积压：0 条
追平耗时：1.308s
对账：MySQL 10,061 行 / MongoDB 10,061 行，差异 0
```

## 7. 两库对账

对账以 MySQL 为基准：

| 差异类型 | 判定 |
| --- | --- |
| 缺档 | MySQL 工号不在 MongoDB，或 MongoDB 工号不在 MySQL |
| 薪资差异 | `Decimal(MySQL.salary) != Decimal(Mongo.salary)` |
| 状态差异 | `status` 不一致，或 `deleted` 与 `status=='left'` 不一致 |
| 部门差异 | `dept_id` 不一致 |

对账只读、只报告，不自动修复。实测 10,064 行差异为 0。差异非 0 时 CLI 退出码为 1，可用于流水线。

## 8. 索引设计与执行计划

| 查询 | 使用索引 | 说明 |
| --- | --- | --- |
| 默认列表 `deleted=false` + 按工号排序 | `idx_deleted_emp_no` | 过滤与排序同索引，避免内存排序 |
| 部门 + 删除标记筛选 | `idx_dept_deleted` | 复合索引前缀 |
| 姓名精确/前缀检索 | `idx_name` | 未使用全文索引，满足当前需求 |
| 工号唯一/详情 | `uk_emp_no` | 唯一索引 |
| 审计按员工 + 时间 | `idx_emp_ts` | 详情页审计倒序 |
| 审计/指标过期清理 | TTL 索引 | 审计 90 天、指标 30 天 |

N2 实测（10,064 文档、100 次请求）：

```
P50=22.16ms P95=35.98ms max=48.55ms
执行计划：stage=IXSCAN index=idx_deleted_emp_no
docsExamined=20 keysExamined=20 returned=20
```

`docsExamined` 与返回条数一致，说明分页查询走索引且没有多余扫描。

## 9. 为什么不用跨库事务、为什么不做双向同步

**不用跨库事务**：

1. MySQL InnoDB 事务无法覆盖 MongoDB，XA/2PC 会让两个异构库强耦合，任一库不可用都会阻塞写侧。
2. 2PC 仍无法消除协调者故障、网络分区后的不确定状态，运维复杂度远高于业务收益。
3. 本系统读模型允许短暂滞后，属于天然适合最终一致的场景。

**不做双向同步**：

1. MongoDB 是派生库，数据可由 MySQL 完整重建；一旦允许反向写，就有两个权威源。
2. 双向同步会出现循环回写、冲突合并、删除复活等问题，且违反 A3“派生库只读”与 A4“工号由权威库生成”。
3. 单向投影的故障恢复简单：积压重放、版本比较、唯一事件号即可保证收敛。

## 10. 工号生成方案对比

| 方案 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- |
| MySQL `id_sequence` 行锁 | 与员工插入同事务；严格唯一；失败可回滚；可读 | 高并发下同一行锁有竞争 | **采用** |
| MongoDB `id_counters` `$inc` | 单文档原子、吞吐高 | 不在 MySQL 事务内；插入失败会产生空洞；违反 A4；无法与业务回滚 | 仅保留作对比实验 |
| UUID / ObjectId | 无中心竞争 | 不可读、不适合 HR 工号习惯 | 不采用 |

本机实测（`emp_no_scheme_demo --count 200`，同步提交）：

```
MySQL 行锁事务：7159.6ms，28 次/秒
MongoDB $inc ：59.0ms，3388 次/秒
```

MongoDB 分配快约 120 倍，但无法与员工插入同事务；HR 场景写并发不高，正确性与可追溯性优先，因此生产仍用 MySQL 序列。

## 11. 已知限制

1. Flask 自带开发服务器仅用于课程演示，生产应使用 Waitress/Gunicorn。
2. 未实现登录与权限；`operator` 字段用于演示审计留痕，默认 `admin`。
3. 部门管理页面未实现，部门由种子脚本维护；部门改名不会自动刷新历史宽表，需要后续事件或重建。
4. 默认单 Worker；多 Worker 分片参数已支持，但未做压测。
5. MongoDB 以单节点运行；本系统不使用 MongoDB 多文档事务，因此不要求副本集。
6. 弹性档案权威副本在 MySQL JSON 列，MongoDB 宽表为派生冗余；这是为了遵守“派生库只读”的折中，详见 3.3。
