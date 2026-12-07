-- 创建权威库（需用有 CREATE 权限的账号执行）
-- 应用账号与授权请用 src/scripts/bootstrap_db.py 创建，避免把口令写入仓库。
CREATE DATABASE IF NOT EXISTS employee_mgmt
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;
