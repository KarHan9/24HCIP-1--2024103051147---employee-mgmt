"""命令入口的字段白名单与输入校验。"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from ..errors import ValidationError


def reject_unknown(data: dict, allowed: Iterable[str]) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ValidationError(f"不允许的字段：{', '.join(unknown)}")


def as_text(value: Any, field: str, *, max_len: int, required: bool = True) -> str | None:
    if value is None:
        if required:
            raise ValidationError(f"{field} 不能为空")
        return None
    text = str(value).strip()
    if required and not text:
        raise ValidationError(f"{field} 不能为空")
    if len(text) > max_len:
        raise ValidationError(f"{field} 长度不能超过 {max_len}")
    return text


def as_int(value: Any, field: str, *, minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} 必须是整数") from None
    if number < minimum:
        raise ValidationError(f"{field} 不能小于 {minimum}")
    return number


def as_decimal(value: Any, field: str, *, minimum: Decimal, maximum: Decimal) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{field} 必须是数字") from None
    if number < minimum or number > maximum:
        raise ValidationError(f"{field} 必须在 {minimum} ~ {maximum} 之间")
    return number.quantize(Decimal("0.01"))


def as_date(value: Any, field: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValidationError(f"{field} 必须是 YYYY-MM-DD 格式") from None


def _as_item_list(value: Any, field: str) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValidationError(f"{field} 必须是数组")
    if len(value) > 50:
        raise ValidationError(f"{field} 最多 50 条")
    for item in value:
        if not isinstance(item, dict):
            raise ValidationError(f"{field} 的每一项必须是对象")
    return value


def normalize_skills(value: Any) -> list[dict]:
    items = _as_item_list(value, "skills")
    result = []
    for item in items:
        name = as_text(item.get("name"), "技能名称", max_len=64)
        level = as_text(item.get("level"), "技能等级", max_len=32, required=False) or ""
        result.append({"name": name, "level": level})
    return result


def normalize_projects(value: Any) -> list[dict]:
    items = _as_item_list(value, "projects")
    result = []
    for item in items:
        name = as_text(item.get("name"), "项目名称", max_len=64)
        role = as_text(item.get("role"), "项目角色", max_len=64, required=False) or ""
        description = (
            as_text(item.get("description"), "项目描述", max_len=500, required=False) or ""
        )
        result.append({"name": name, "role": role, "description": description})
    return result


def normalize_certificates(value: Any) -> list[dict]:
    items = _as_item_list(value, "certificates")
    result = []
    for item in items:
        name = as_text(item.get("name"), "证书名称", max_len=64)
        issuer = as_text(item.get("issuer"), "颁发机构", max_len=64, required=False) or ""
        issued_date = (
            as_text(item.get("issued_date"), "颁发日期", max_len=32, required=False) or ""
        )
        result.append({"name": name, "issuer": issuer, "issued_date": issued_date})
    return result


def empty_profile() -> dict:
    return {"skills": [], "projects": [], "certificates": []}


def load_profile(raw: Any) -> dict:
    """MySQL JSON 列可能是 str，也可能已是 dict。"""
    if not raw:
        return empty_profile()
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return empty_profile()
    if not isinstance(raw, dict):
        return empty_profile()
    return {
        "skills": raw.get("skills") or [],
        "projects": raw.get("projects") or [],
        "certificates": raw.get("certificates") or [],
    }
