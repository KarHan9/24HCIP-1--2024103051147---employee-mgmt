"""Flask 应用：列表/详情/增改删/报表/对账/审计，以及 JSON API。

写侧只调用 employee_service（MySQL 事务 + Outbox）；读侧只调用 query/report 服务（MongoDB）。
"""
from __future__ import annotations

import math
from datetime import date

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from .config import settings
from .db import get_mongo_db, ping_mongo, ping_mysql
from .errors import AppError, ConflictError, NotFoundError, ValidationError
from .services.employee_service import (
    change_status,
    create_employee,
    list_departments,
    update_employee,
)
from .services.query_service import (
    get_employee_detail,
    get_salary_history,
    list_audit_logs,
    list_employees,
)
from .services.reconcile_service import reconcile
from .services.report_service import (
    live_stats,
    materialized_stats,
    outbox_stats,
    sync_latency_stats,
)
from .worker.projector import start_background_worker

STATUS_LABELS = {"active": "在职", "left": "离职"}
ACTION_LABELS = {
    "CREATE": "新增",
    "UPDATE": "修改",
    "LEFT": "离职",
    "RESTORED": "恢复",
    "EMPLOYEE_CREATED": "新增",
    "EMPLOYEE_UPDATED": "修改",
    "EMPLOYEE_LEFT": "离职",
    "EMPLOYEE_RESTORED": "恢复",
}


def _arg_int(name: str, default: int | None = None) -> int | None:
    raw = request.args.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValidationError(f"{name} 必须是整数") from None


def _arg_date(name: str) -> date | None:
    raw = request.args.get(name, "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError(f"{name} 必须是 YYYY-MM-DD 格式") from None


def _parse_lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _parse_skills(text: str) -> list[dict]:
    items = []
    for line in _parse_lines(text):
        name, _, level = line.partition(":")
        if not level:
            name, _, level = line.partition("：")
        items.append({"name": name.strip(), "level": level.strip()})
    return items


def _parse_pipe(text: str, keys: tuple[str, ...]) -> list[dict]:
    items = []
    for line in _parse_lines(text):
        parts = [part.strip() for part in line.replace("｜", "|").split("|")]
        parts += [""] * (len(keys) - len(parts))
        items.append(dict(zip(keys, parts[: len(keys)])))
    return items


def _form_payload(form) -> dict:
    data: dict = {}
    for field in ("name", "dept_id", "salary", "hire_date", "operator"):
        value = (form.get(field) or "").strip()
        if value:
            data[field] = value
    data["skills"] = _parse_skills(form.get("skills", ""))
    data["projects"] = _parse_pipe(form.get("projects", ""), ("name", "role", "description"))
    data["certificates"] = _parse_pipe(
        form.get("certificates", ""), ("name", "issuer", "issued_date")
    )
    version = (form.get("version") or "").strip()
    if version:
        data["version"] = version
    return data


def _profile_text(profile: dict) -> dict:
    skills = "\n".join(
        f"{item.get('name', '')}:{item.get('level', '')}"
        for item in (profile or {}).get("skills", [])
    )
    projects = "\n".join(
        "|".join(
            [
                item.get("name", ""),
                item.get("role", ""),
                item.get("description", ""),
            ]
        )
        for item in (profile or {}).get("projects", [])
    )
    certificates = "\n".join(
        "|".join(
            [
                item.get("name", ""),
                item.get("issuer", ""),
                item.get("issued_date", ""),
            ]
        )
        for item in (profile or {}).get("certificates", [])
    )
    return {"skills": skills, "projects": projects, "certificates": certificates}


def create_app(start_worker: bool = True) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.secret_key = settings.secret_key
    app.config["JSON_AS_ASCII"] = False
    if hasattr(app, "json"):
        app.json.ensure_ascii = False

    @app.template_filter("money")
    def money(value) -> str:
        try:
            return f"{float(value or 0):,.2f}"
        except (TypeError, ValueError):
            return "0.00"

    @app.template_filter("dt")
    def dt(value) -> str:
        if not value:
            return "-"
        return str(value).replace("T", " ")[:19]

    @app.template_filter("status_label")
    def status_label(value) -> str:
        return STATUS_LABELS.get(value, value or "-")

    @app.template_filter("action_label")
    def action_label(value) -> str:
        return ACTION_LABELS.get(value, value or "-")

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return redirect(url_for("employees_list"))

    @app.get("/employees")
    def employees_list():
        try:
            dept_id = _arg_int("dept_id")
            hire_from = _arg_date("hire_from")
            hire_to = _arg_date("hire_to")
            page = max(1, _arg_int("page", 1) or 1)
            size = min(max(1, _arg_int("size", 20) or 20), 100)
        except ValidationError as exc:
            flash(str(exc), "error")
            dept_id, hire_from, hire_to, page, size = None, None, None, 1, 20
        sort_field = request.args.get("sort", "emp_no")
        if sort_field not in {"emp_no", "hire_date", "salary", "name"}:
            sort_field = "emp_no"
        order = "desc" if request.args.get("order") == "desc" else "asc"
        result = list_employees(
            dept_id=dept_id,
            hire_from=hire_from,
            hire_to=hire_to,
            page=page,
            size=size,
            sort_field=sort_field,
            descending=order == "desc",
        )
        total_pages = max(1, math.ceil(result["total"] / result["size"]))
        return render_template(
            "list.html",
            active="employees",
            result=result,
            departments=list_departments(),
            dept_id=dept_id,
            hire_from=hire_from.isoformat() if hire_from else "",
            hire_to=hire_to.isoformat() if hire_to else "",
            page=page,
            total_pages=total_pages,
            size=size,
            sort_field=sort_field,
            order=order,
        )

    @app.get("/employees/new")
    def employee_new():
        departments = list_departments()
        form = {
            "name": "",
            "dept_id": str(departments[0]["id"]) if departments else "",
            "salary": "",
            "hire_date": date.today().isoformat(),
            "skills": "",
            "projects": "",
            "certificates": "",
        }
        return render_template(
            "form.html",
            active="new",
            mode="create",
            form=form,
            departments=departments,
            version="",
            emp_no=None,
        )

    @app.post("/employees/new")
    def employee_create():
        try:
            result = create_employee(_form_payload(request.form))
        except ValidationError as exc:
            flash(str(exc), "error")
            return (
                render_template(
                    "form.html",
                    active="new",
                    mode="create",
                    form=request.form,
                    departments=list_departments(),
                    version="",
                    emp_no=None,
                    error=str(exc),
                ),
                400,
            )
        flash(f"员工 {result['emp_no']} 创建成功，Outbox 事件已写入，投影异步完成", "success")
        return redirect(url_for("employee_detail", emp_no=result["emp_no"]))

    @app.get("/employees/<emp_no>")
    def employee_detail(emp_no: str):
        try:
            employee, source = get_employee_detail(emp_no)
        except NotFoundError:
            abort(404)
        return render_template(
            "detail.html",
            active="employees",
            employee=employee,
            source=source,
            salary_history=get_salary_history(emp_no),
            audit_logs=list_audit_logs(emp_no, limit=30),
        )

    @app.get("/employees/<emp_no>/edit")
    def employee_edit(emp_no: str):
        try:
            employee, _ = get_employee_detail(emp_no)
        except NotFoundError:
            abort(404)
        form = {
            "name": employee["name"],
            "dept_id": str(employee["dept_id"]),
            "salary": f"{float(employee['salary']):.2f}",
            "hire_date": employee["hire_date"],
            **_profile_text(employee.get("profile") or {}),
        }
        return render_template(
            "form.html",
            active="employees",
            mode="edit",
            form=form,
            departments=list_departments(),
            version=employee["version"],
            emp_no=emp_no,
        )

    @app.post("/employees/<emp_no>/edit")
    def employee_update(emp_no: str):
        try:
            update_employee(emp_no, _form_payload(request.form))
        except ConflictError as exc:
            flash(str(exc), "error")
            return redirect(url_for("employee_edit", emp_no=emp_no))
        except ValidationError as exc:
            flash(str(exc), "error")
            return (
                render_template(
                    "form.html",
                    active="employees",
                    mode="edit",
                    form=request.form,
                    departments=list_departments(),
                    version=request.form.get("version", ""),
                    emp_no=emp_no,
                    error=str(exc),
                ),
                400,
            )
        flash(f"员工 {emp_no} 修改成功", "success")
        return redirect(url_for("employee_detail", emp_no=emp_no))

    @app.post("/employees/<emp_no>/delete")
    def employee_delete(emp_no: str):
        try:
            version = int(request.form.get("version", "0"))
            change_status(emp_no, version, "left", request.form.get("operator", "admin"))
        except (ValidationError, ValueError) as exc:
            flash(str(exc), "error")
        except ConflictError as exc:
            flash(str(exc), "error")
        else:
            flash(f"员工 {emp_no} 已标记离职（软删除），可在详情页恢复", "success")
        return redirect(url_for("employee_detail", emp_no=emp_no))

    @app.post("/employees/<emp_no>/restore")
    def employee_restore(emp_no: str):
        try:
            version = int(request.form.get("version", "0"))
            change_status(emp_no, version, "active", request.form.get("operator", "admin"))
        except (ValidationError, ValueError) as exc:
            flash(str(exc), "error")
        except ConflictError as exc:
            flash(str(exc), "error")
        else:
            flash(f"员工 {emp_no} 已恢复在职", "success")
        return redirect(url_for("employee_detail", emp_no=emp_no))

    @app.get("/reports/departments")
    def reports():
        live = request.args.get("live") == "1"
        stats = live_stats() if live else materialized_stats()
        return render_template(
            "stats.html",
            active="reports",
            stats=stats,
            live=live,
            latency=sync_latency_stats(),
            outbox=outbox_stats(),
        )

    @app.get("/reconcile")
    def reconcile_page():
        result = reconcile() if request.args.get("run") == "1" else None
        return render_template("reconcile.html", active="reconcile", result=result)

    @app.get("/audit")
    def audit_page():
        emp_no = request.args.get("emp_no", "").strip() or None
        return render_template(
            "audit.html",
            active="audit",
            logs=list_audit_logs(emp_no, limit=200),
            emp_no=emp_no or "",
        )

    # -------------------------------------------------------------------- api
    @app.get("/api/health")
    def api_health():
        mongo_ok = ping_mongo()
        employee_count = -1
        if mongo_ok:
            try:
                employee_count = get_mongo_db()["employee_view"].count_documents({})
            except Exception:
                employee_count = -1
        try:
            outbox_counts = outbox_stats()["counts"]
        except Exception:
            outbox_counts = {}
        return jsonify(
            {
                "mysql": ping_mysql(),
                "mongodb": mongo_ok,
                "employee_view_count": employee_count,
                "outbox": outbox_counts,
            }
        )

    @app.get("/api/departments")
    def api_departments():
        return jsonify({"items": list_departments()})

    @app.get("/api/employees")
    def api_employees():
        result = list_employees(
            dept_id=_arg_int("dept_id"),
            hire_from=_arg_date("hire_from"),
            hire_to=_arg_date("hire_to"),
            page=max(1, _arg_int("page", 1) or 1),
            size=min(max(1, _arg_int("size", 20) or 20), 100),
            sort_field=request.args.get("sort", "emp_no"),
            descending=request.args.get("order") == "desc",
        )
        return jsonify(result)

    @app.post("/api/employees")
    def api_create_employee():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("请求体必须是 JSON 对象")
        result = create_employee(payload)
        return jsonify({"ok": True, **result}), 201

    @app.get("/api/employees/<emp_no>")
    def api_employee_detail(emp_no: str):
        employee, source = get_employee_detail(emp_no)
        return jsonify({"source": source, "item": employee})

    @app.put("/api/employees/<emp_no>")
    def api_update_employee(emp_no: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("请求体必须是 JSON 对象")
        return jsonify({"ok": True, **update_employee(emp_no, payload)})

    @app.post("/api/employees/<emp_no>/delete")
    def api_delete_employee(emp_no: str):
        payload = request.get_json(silent=True) or {}
        version = int(payload.get("version", 0))
        return jsonify(
            {
                "ok": True,
                **change_status(emp_no, version, "left", payload.get("operator", "admin")),
            }
        )

    @app.post("/api/employees/<emp_no>/restore")
    def api_restore_employee(emp_no: str):
        payload = request.get_json(silent=True) or {}
        version = int(payload.get("version", 0))
        return jsonify(
            {
                "ok": True,
                **change_status(emp_no, version, "active", payload.get("operator", "admin")),
            }
        )

    @app.get("/api/reports/departments")
    def api_reports():
        live = request.args.get("live") == "1"
        return jsonify(
            {
                "stats": (live_stats() if live else materialized_stats()),
                "latency": sync_latency_stats(),
                "outbox": outbox_stats(),
            }
        )

    @app.get("/api/reconcile")
    def api_reconcile():
        return jsonify(reconcile())

    # ----------------------------------------------------------------- errors
    @app.errorhandler(AppError)
    def handle_app_error(error: AppError):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": str(error)}), error.status_code
        flash(str(error), "error")
        return redirect(request.referrer or url_for("employees_list"))

    @app.errorhandler(404)
    def handle_not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "资源不存在"}), 404
        return render_template("404.html", message="页面或员工不存在"), 404

    @app.errorhandler(500)
    def handle_server_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "服务器内部错误"}), 500
        return render_template("500.html", message="服务器内部错误，请查看终端日志"), 500

    if start_worker and settings.enable_inline_worker:
        start_background_worker()

    return app
