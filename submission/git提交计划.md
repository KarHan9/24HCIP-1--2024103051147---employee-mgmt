# Git 提交计划（6 次有意义提交）

> 说明：下列 6 组提交已在本机实际执行完成，作者为 `Kar晗 <991841972@qq.com>`，分支 `main`。命令在项目根目录 `C:\Users\99184\Documents\Trae-CN\temp_20261207_01` 执行。`.env`、`.venv`、日志均未进入暂存区。

## 实际执行结果

| 顺序 | 提交 hash | 提交时间 | 提交信息 |
| --- | --- | --- | --- |
| 1 | `d4a57ed` | 2026-12-07 11:35:00 | chore: 初始化项目结构、依赖与双库配置 |
| 2 | `32ef3c6` | 2026-12-07 11:35:06 | feat: 建立 MySQL 权威库表结构、索引与初始化脚本 |
| 3 | `1d04fa8` | 2026-12-07 11:35:12 | feat: 实现员工事务写入、工号生成、薪资流水与 Outbox 事件 |
| 4 | `c17a003` | 2026-12-07 11:35:21 | feat: 实现 MongoDB 幂等投影、审计日志与部门统计刷新 |
| 5 | `37d3e73` | 2026-12-07 11:35:28 | feat: 完成查询页面、部门报表、两库对账与审计页面 |
| 6 | `12313e7` | 2026-12-07 11:35:42 | test: 补齐并发/性能/延迟/故障/停机测试与提交文档截图 |

第 6 次提交完成时 `git status --short` 无输出，工作区干净。后续证据截图、远程仓库与文档更新均通过独立的 `docs:` 提交归档，不影响“至少 6 次有意义提交”的要求。

## 0. 初始化

```powershell
git init
git branch -M main
git config user.name "你的姓名"
git config user.email "你的邮箱"
```

## 1. 项目骨架与配置

```powershell
git add requirements.txt .gitignore .env.example run.py run_worker.py src/__init__.py src/config.py src/db.py src/errors.py
git commit -m "chore: 初始化项目结构、依赖与双库配置"
```

## 2. MySQL 权威库

```powershell
git add sql/00_create_database.sql sql/01_mysql_schema.sql sql/02_seed.sql src/scripts/bootstrap_db.py src/scripts/init_db.py
git commit -m "feat: 建立 MySQL 权威库表结构、索引与初始化脚本"
```

## 3. 员工写入与 Outbox

```powershell
git add src/services/employee_service.py src/services/validation.py
git commit -m "feat: 实现员工事务写入、工号生成、薪资流水与 Outbox 事件"
```

## 4. 幂等投影 Worker

```powershell
git add src/worker/projector.py src/worker/__init__.py sql/03_mongo_indexes.py
git commit -m "feat: 实现 MongoDB 幂等投影、审计日志与部门统计刷新"
```

## 5. 查询、页面、报表与对账

```powershell
git add src/app.py src/services/query_service.py src/services/report_service.py src/services/reconcile_service.py src/templates src/static
git commit -m "feat: 完成查询页面、部门报表、两库对账与审计页面"
```

## 6. 测试、文档与截图

```powershell
git add src/scripts/gen_data.py src/scripts/smoke_test.py src/scripts/concurrency_test.py src/scripts/list_query_test.py src/scripts/update_conflict_test.py src/scripts/perf_test.py src/scripts/latency_test.py src/scripts/fault_demo.py src/scripts/worker_downtime_test.py src/scripts/reconcile.py src/scripts/rebuild_projection.py src/scripts/emp_no_scheme_demo.py README.md docs submission
git commit -m "test: 补齐并发/性能/延迟/故障/停机测试与提交文档截图"
```

## 7. 推送与证据归档

### 7.1 证据提交（第 7 次提交，仅归档）

```powershell
git add submission/terminal/terminal_5_git_history.html submission/screenshots/14_git_commit_history.png submission/提交截图说明.md submission/git提交计划.md README.md
git commit -m "docs: 补充 Git 提交历史截图与执行记录"
```

### 7.2 推送到 GitHub（已完成）

实际远程仓库：`https://github.com/KarHan9/24HCIP-1-2024103051147-HuangYihan-employee-mgmt`。由于仓库名只允许 ASCII 字符，中文班级与姓名写在 README 中。

```powershell
git remote set-url origin https://github.com/KarHan9/24HCIP-1-2024103051147-HuangYihan-employee-mgmt.git
git push -u origin main
```

首次推送已通过浏览器完成 GitHub 授权，后续推送复用凭据；本地与远程 `main` 已同步。

## 8. 截图

1. 已生成 `submission/screenshots/14_git_commit_history.png`，内容为真实 `git log` 与 `git status` 输出，包含 6 次业务提交的 hash、时间、作者与提交信息。
2. 已生成 `submission/screenshots/14b_trae_source_control.png`：Trae IDE 模式左侧“源代码管理”→“图形”，展示提交历史。
3. 已生成 `submission/screenshots/15_github_repo.png`：仓库首页包含仓库名、Public 标识、文件列表、提交次数与 README 预览。
4. 仍需手动截取 Trae AI 对话面板中的需求与测试轮次，保存为 `submission/screenshots/16_trae_ai_chat.png`。
5. 已生成 `17_mysql_tables.png` 与 `18_mongo_collections.png`，内容来自本机 MySQL/MongoDB 的真实表、集合、行数与索引查询。

## 9. 注意事项

- 不要提交 `.env`、`.venv/`、`__pycache__/`、日志、数据库导出。
- 截图中的演示数据（张伟、EMP110064、18,500）不是真实个人信息。
- 如果教师要求仓库公开，请在 GitHub 仓库 Settings 中确认可见性。
- 如果网络推送失败，可先配置代理或使用 SSH；不要把口令写进远程 URL。
