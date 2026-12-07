# 员工信息管理系统（MongoDB 派生读库 + MySQL 权威库）

[![verify](https://github.com/KarHan9/24HCIP-1-2024103051147-HuangYihan-employee-mgmt/actions/workflows/verify.yml/badge.svg)](https://github.com/KarHan9/24HCIP-1-2024103051147-HuangYihan-employee-mgmt/actions/workflows/verify.yml)

> 计算机与人工智能学院 · 数据科学与大数据技术 · 《酒店卡口基于 NoSQL 数据库检索技术项目实践》
> 项目二：用 MongoDB 开发员工信息管理系统
>
> 班级：24HCIP大数据1班　学号：2024103051147　姓名：黄以涵

## 1. 项目简介

面向人力资源部门的员工信息系统，管理员工主档（工号、姓名、部门、薪资、入职时间、在职状态）、弹性档案（技能、项目经历、证书）、部门统计报表与操作审计。

系统采用 **多语言持久化 + 权威库/派生库纵向分工 + Outbox 事件驱动最终一致**：

- **MySQL 8.0 是权威库**：承担员工主档、部门、薪资流水、工号序列、Outbox 事件表的写入与事务约束。
- **MongoDB 是派生读库**：承担员工宽表、部门统计、审计日志、同步指标；页面列表/详情/报表优先读 MongoDB（详情中的薪资流水仍从 MySQL 权威表读取）。
- **Outbox Worker** 单向消费事件，幂等投影到 MongoDB；两库不是数据库主从，而是按职责分工。
- **对账脚本**只输出差异清单，不自动修复；派生库可由权威库重建。

所有写请求只写 MySQL；查询请求不写任何库，列表/详情优先读 MongoDB，未命中回源 MySQL；禁止在同一请求内双写两库。

## 2. 架构

```mermaid
flowchart LR
    UI[浏览器 / Flask 页面] -->|写命令| CMD[命令入口<br/>字段白名单 + 事务编排]
    CMD -->|本地事务| MY[(MySQL 权威库<br/>员工 / 部门 / 薪资流水<br/>Outbox / 工号序列)]
    MY -->|Outbox 事件| W[Outbox Worker]
    W -->|幂等投影| MG[(MongoDB 派生库<br/>员工宽表 / 部门统计<br/>审计日志 / 同步指标)]
    UI -->|读查询| Q[查询入口]
    Q -->|列表 / 详情 / 报表| MG
    Q -.未命中回源.-> MY
    REC[对账页面 / CLI] --> MY
    REC --> MG
```

| 组件 | 职责 | 禁止事项 |
| --- | --- | --- |
| 命令入口 | 字段白名单校验、事务编排 | 不做报表聚合 |
| MySQL 权威库 | 员工主档、部门、薪资流水、事件表、工号序列 | 不承担列表/报表查询 |
| MongoDB 派生库 | 宽表快照、聚合结果、审计日志、弹性档案 | 不作为权威数据源、不被页面直接修改 |
| Outbox Worker | 消费事件、幂等投影、刷新部门统计 | 不反向写权威库 |
| 查询入口 | 列表分页、详情、聚合统计、检索 | 不做任何写入 |
| 对账 | 输出缺档/薪资/状态/部门差异 | 不自动修复 |

## 3. 功能清单

| 编号 | 功能 | 实现位置 |
| --- | --- | --- |
| F1 | 员工列表：默认 20 条/页，部门 + 入职时间区间筛选，按工号排序 | `GET /employees`、`GET /api/employees` |
| F2 | 员工详情：主档 + 技能/项目/证书 | `GET /employees/<emp_no>` |
| F3 | 新增员工：字段白名单、工号由权威库生成、并发不重号 | `POST /employees/new`、`POST /api/employees` |
| F4 | 修改员工：薪资流水留痕、版本号乐观锁冲突提示 | `PUT /api/employees/<emp_no>`、编辑页 |
| F5 | 软删除与恢复：列表隐藏、库中保留、可恢复 | `POST .../delete`、`POST .../restore` |
| F6 | 部门统计：在职人数、平均/最高/最低薪资，按人数降序 | `/reports/departments`（物化 + 实时聚合） |
| F7 | 两库对账：缺档、薪资、状态、部门差异 | `/reconcile`、`python -m src.scripts.reconcile` |

## 4. 目录结构

```
.
├─ README.md
├─ requirements.txt
├─ .env.example              # 配置模板，真实 .env 不提交
├─ .gitignore
├─ run.py                    # Web 启动（默认内嵌单 Worker）
├─ run_worker.py             # 独立 Worker 进程
├─ sql/
│  ├─ 00_create_database.sql # 建库（账号创建由 bootstrap_db.py 完成）
│  ├─ 01_mysql_schema.sql    # 权威库建表
│  ├─ 02_seed.sql            # 部门与工号序列
│  └─ 03_mongo_indexes.py    # 派生库集合与索引
├─ src/
│  ├─ app.py                 # Flask 页面与 JSON API
│  ├─ config.py
│  ├─ db.py
│  ├─ errors.py
│  ├─ services/
│  │  ├─ employee_service.py # 写侧：事务、工号、薪资流水、Outbox
│  │  ├─ query_service.py    # 读侧：列表/详情/审计，未命中回源
│  │  ├─ report_service.py   # 部门统计、延迟指标、积压
│  │  ├─ reconcile_service.py
│  │  └─ validation.py       # 字段白名单与校验
│  ├─ worker/projector.py    # 事件消费、幂等投影、统计刷新
│  ├─ scripts/               # 初始化、造数、测试、对账、重建
│  ├─ templates/             # Jinja2 页面
│  └─ static/style.css
└─ docs/
   └─ architecture.md        # 架构与七条数据流向说明
```

## 5. 快速开始

环境要求：Python 3.8+（实测 3.12）、MySQL 8.0、MongoDB 4.0+（实测 8.3）、Git。

### 5.1 安装依赖

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 5.2 配置

```powershell
Copy-Item .env.example .env
```

编辑 `.env`，至少填写：

| 变量 | 说明 |
| --- | --- |
| `MYSQL_USER` / `MYSQL_PASSWORD` | 应用账号（默认 `emp_app`） |
| `MYSQL_DATABASE` | 默认 `employee_mgmt` |
| `MYSQL_ROOT_USER` / `MYSQL_ROOT_PASSWORD` | 仅首次建库建账号使用，之后可删除 |
| `MONGO_URI` / `MONGO_DB` | 默认 `mongodb://127.0.0.1:27017` / `employee_mgmt` |
| `ENABLE_INLINE_WORKER` | `true` 时 Web 进程内启动 Worker，便于演示 |

`.env` 已在 `.gitignore` 中，禁止提交真实口令。仓库只保留 `.env.example` 占位。

### 5.3 首次初始化

```powershell
# 创建数据库、应用账号、四张表、部门种子、MongoDB 集合与索引
.venv\Scripts\python.exe -m src.scripts.bootstrap_db
```

已有库/账号时，可只执行：

```powershell
.venv\Scripts\python.exe -m src.scripts.init_db
.venv\Scripts\python.exe sql\03_mongo_indexes.py
```

### 5.4 启动

```powershell
.venv\Scripts\python.exe run.py
```

访问 <http://127.0.0.1:5000>。默认同时启动进程内 Worker；生产或演示多 Worker 时可改为：

```powershell
# .env: ENABLE_INLINE_WORKER=false
.venv\Scripts\python.exe run_worker.py
```

### 5.5 生成 1 万条演示数据

```powershell
.venv\Scripts\python.exe -m src.scripts.gen_data --count 10000
```

脚本分批写入 MySQL + Outbox，并由 Worker 投影到 MongoDB，用于 N2/N3 压测与报表展示。

## 6. 测试与实测结果

以下结果均在本机（Windows、MySQL 8.0、MongoDB 8.3、Python 3.12）实测：

| 编号 | 命令 | 结果 |
| --- | --- | --- |
| 冒烟 | `python -m src.scripts.smoke_test` | 新增→投影→调薪→删除→恢复→旧版本 409 全部通过 |
| N1 | `python -m src.scripts.concurrency_test` | 10 线程并发，10 个不同工号，0.292s，投影 10/10 |
| F1 | `python -m src.scripts.list_query_test` | 部门 1 + 入职 2015~2020 共 679 条、34 页，无重复、排序正确 |
| F4 | `python -m src.scripts.update_conflict_test` | 同一版本并发修改，一个 200、一个 409，未相互覆盖 |
| N2 | `python -m src.scripts.perf_test` | 10,064 文档（测量时）100 次请求 P50=22.16ms、P95=35.98ms、max=48.55ms |
| N2 执行计划 | 同上输出 | `IXSCAN idx_deleted_emp_no`，docsExamined=20，返回 20 |
| N3 | `python -m src.scripts.latency_test` | 20 条测试样本 P50=318.28ms、P95=415.52ms；页面累计 25 条时 P50=264.88ms、P95=415.52ms |
| F7 | `python -m src.scripts.reconcile` | MySQL 10,186 行 / MongoDB 10,186 行，差异 0 |
| 失败重试 | `python -m src.scripts.fault_demo bad` | 非法事件重试 3 次后 `failed`，不阻塞后续事件 |
| 重复投递 | `python -m src.scripts.fault_demo duplicate` | 审计按 `event_id` 仅 1 条，宽表仅 1 条 |
| N4 | `python -m src.scripts.worker_downtime_test --downtime 600` | 停机 600s 积压 10 条，重启后 0.022s 追平，积压 0、对账 0 |

说明：`gen_data` 批量导入 1 万条事件时，队列本身会积压，P95 约 8 秒；该数据属于批量迁移，不计入稳态同步指标。页面上的延迟卡片只统计非 `seed`、非 `downtime-test` 事件。

## 7. 页面与 API

页面：

- `/employees` 列表（筛选、分页、排序）
- `/employees/new` 新增
- `/employees/<emp_no>` 详情（主档、弹性档案、薪资流水、审计）
- `/employees/<emp_no>/edit` 编辑
- `/reports/departments` 部门报表（`?live=1` 切换实时聚合）
- `/reconcile` 两库对账（`?run=1` 执行）
- `/audit` 审计日志

JSON API：

- `GET /api/health` 数据库连通性、宽表文档数、Outbox 状态
- `GET /api/departments`
- `GET /api/employees?dept_id=&hire_from=&hire_to=&page=&size=&sort=&order=`
- `POST /api/employees`
- `GET /api/employees/<emp_no>`
- `PUT /api/employees/<emp_no>`（必须带 `version`）
- `POST /api/employees/<emp_no>/delete|restore`（必须带 `version`）
- `GET /api/reports/departments?live=1`
- `GET /api/reconcile`

写 API 示例：

```json
{
  "name": "张三",
  "dept_id": 1,
  "salary": 15000,
  "hire_date": "2025-07-01",
  "skills": [{"name": "Python", "level": "熟练"}],
  "projects": [{"name": "实时数仓", "role": "开发", "description": "负责指标建设"}],
  "certificates": [{"name": "PMP", "issuer": "PMI", "issued_date": "2024-06"}],
  "operator": "admin"
}
```

## 8. 关键设计说明

### 8.1 为什么不用跨库事务

MySQL InnoDB 事务无法覆盖 MongoDB；引入 XA/两阶段提交会让两个异构库的可用性强耦合，且仍无法消除“业务已提交、网络失败”这类不确定状态。本项目把 **业务数据 + 事件** 放在同一个 MySQL 本地事务中，先保证“业务成功则事件必达”，再由 Worker 做最终一致的派生投影。读模型允许短暂滞后，换来写侧简单、可恢复。

### 8.2 为什么不做双向同步

MongoDB 是派生库，数据可由 MySQL 重建。如果允许反向写，就会出现两个权威源、循环同步与冲突合并问题，也会违反“派生库只读”的约束。因此同步严格单向：MySQL → Outbox → MongoDB。

### 8.3 工号生成

工号由 MySQL `id_sequence` 表在业务事务内 `SELECT ... FOR UPDATE` 递增生成，格式 `EMP100001`。并发新增时行锁保证不重号。MongoDB 的 `id_counters` 集合仅保留作方案对比实验，不作为生产来源（A4）。

对比实验：`python -m src.scripts.emp_no_scheme_demo --count 200`。本机实测 MySQL 行锁事务 28 次/秒，MongoDB `$inc` 4,076 次/秒；MongoDB 更快但无法与员工插入同事务，失败会产生工号空洞。

### 8.4 为什么弹性档案在 MySQL 也有一份 JSON

弹性档案是员工聚合的一部分，但页面不允许直接写 MongoDB。若只在 MongoDB 保存，编辑时就必须读派生库再回写，破坏“写侧单一路径”。因此 MySQL `employees.profile` 保存权威 JSON 副本，随主档同事务更新，事件携带完整快照；MongoDB 宽表冗余该档案用于一次查询展示。文档模型的灵活性体现在派生宽表的嵌套结构与聚合管道。

### 8.5 幂等、顺序与失败恢复

- 幂等：`employee_view` 以 `emp_no` 唯一键 upsert；仅当事件 `version >=` 派生库版本才覆盖；`audit_log.event_id` 唯一索引防止重复审计。
- 顺序：单 Worker 按 `outbox.id` 升序消费；多 Worker 用 `CRC32(工号) % 分片数` 固定分片，保证同一员工事件有序。
- 失败：单条事件失败只回滚该事件的投影，`retry_count` 递增，达到上限置 `failed` 并记录 `last_error`；执行 `fault_demo requeue` 可重新排队。
- 崩溃：Worker 启动时把停留超过 120 秒的 `processing` 事件恢复为 `pending`。

### 8.6 查询回源

列表与详情优先读 MongoDB；MongoDB 无匹配且 MySQL 有数据时，列表/详情回源 MySQL，并在页面标记“MySQL 回源”。查询入口本身不写任何库，回源只读。

## 9. 验收对照

| 要求 | 证据 |
| --- | --- |
| 工号并发唯一 | `concurrency_test`：10/10 不同工号 |
| 薪资变更可追溯 | `salary_history` 记录 0→15000、15000→16800；详情页流水 |
| 离职可恢复 | 软删除后 `deleted=true`，恢复后 `deleted=false`，列表重现 |
| 报表秒开 | `dept_stats` 物化单集合读取；也可 `$group` 实时聚合 |
| 两库差异为 0 | `reconcile`：10,186 行，0 差异 |
| 列表 P95 ≤ 200ms | 实测 35.98ms，`IXSCAN idx_deleted_emp_no` |
| 同步 P95 ≤ 1s | 实测 415.52ms（稳态） |
| Worker 停机 10 分钟可追平 | 见 `docs/worker_downtime_result.json` |
| 交付结构 | `README.md`、`sql/`、`src/`、`docs/`、`submission/`、`.gitignore` 齐全 |

## 10. Trae 与 GitHub 交付

- 项目已按指导书目录要求组织，可直接用 Trae 打开根目录。
- 建议在 Trae 源代码管理面板完成 **不少于 6 次** 有意义的提交，提交信息使用 `feat:` / `fix:` / `docs:` / `refactor:` 前缀。
- 仓库命名：`24HCIP-1-2024103051147-HuangYihan-employee-mgmt`。GitHub 仓库名只支持 ASCII 字符，因此姓名用拼音 `HuangYihan`、班级写作 `24HCIP-1`；完整中文班级与姓名见本书顶部。
- 需要留存的过程证据：Trae 编辑与终端运行截图、源代码管理提交截图、GitHub 仓库页截图、AI 对话记录。
- 已完成 6 次有意义的业务提交，并通过后续 `docs:` 提交归档证据与文档；提交作者为 `Kar晗 <991841972@qq.com>`。
- 远程仓库已配置并完成推送：`https://github.com/KarHan9/24HCIP-1-2024103051147-HuangYihan-employee-mgmt`；当前本地与远程 `main` 同步，工作区干净。
- 禁止提交 `.env`、真实口令、`venv`、日志与数据库导出文件，`.gitignore` 已覆盖。

## 11. 提交材料

`submission/` 目录已生成提交所需的截图与文档：

- `submission/提交截图说明.md`：25 张截图的清单、验收点对应关系，以及 Trae 面板 / AI 对话 / GitHub 首页 / 数据库对象 / Actions 校验 / 排错记录截图的说明。
- `submission/实训报告-测试与截图.md`：实训报告正文，含六部分内容、验收结果与截图。
- `submission/AI使用记录.md`：AI 对话与人工确认的文字记录。
- `submission/git提交计划.md`：6 次有意义提交的分组与命令。
- `submission/screenshots/`：共 24 张，包括 8 张系统页面截图、4 张终端运行记录图、Git 提交历史图、Trae 源代码管理面板图、GitHub 仓库首页图、MySQL/MongoDB 数据库对象截图各 1 张、3 张 Trae AI 对话截图、1 张 GitHub Actions 校验截图、1 张排错记录截图和 2 张 Trae 面板排错对话截图。

## 12. 常见问题

| 问题 | 处理 |
| --- | --- |
| MySQL 连接失败 | 检查 `.env` 账号密码；执行 `bootstrap_db` 创建 `emp_app` |
| MongoDB 列表为空 | 确认 Worker 在运行，Outbox 无积压；查看 `/api/health` |
| 报表人数为 0 | Worker 尚未刷新 `dept_stats`，访问 `?live=1` 看实时聚合 |
| 端口冲突 | 修改 `.env` 的 `FLASK_PORT` |
| 想重置演示数据 | 删除并重建 `employee_mgmt` 库，重新执行初始化与造数（会丢失数据） |

## 13. 参考

- MongoDB 官方手册：索引、聚合管道、事务、Schema 校验
- MySQL 8.0 参考手册：InnoDB 事务、外键、执行计划
- 《NoSQL 数据库入门与实践》刘瑜
- 《左手 MongoDB，右手 Redis》谢乾坤
