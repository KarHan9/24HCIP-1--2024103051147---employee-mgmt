"""统一的业务异常，Web 层据此返回 400/404/409。"""
from __future__ import annotations


class AppError(Exception):
    status_code = 400


class ValidationError(AppError):
    status_code = 400


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409
