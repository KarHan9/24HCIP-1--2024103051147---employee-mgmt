-- 项目二：员工信息管理系统 —— MySQL 权威库建表脚本
-- 执行账号需要 employee_mgmt 库的建表权限（可用 emp_app）
-- 说明：MySQL 只承担主数据、薪资流水、Outbox 事件与工号序列；不承担列表/报表查询。

CREATE TABLE IF NOT EXISTS departments (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '部门标识',
    name        VARCHAR(64)  NOT NULL COMMENT '部门名称',
    manager     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '负责人',
    created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_departments_name (name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '部门表';

CREATE TABLE IF NOT EXISTS employees (
    emp_no      VARCHAR(16)  NOT NULL COMMENT '工号，权威库生成',
    name        VARCHAR(64)  NOT NULL COMMENT '姓名',
    dept_id     INT UNSIGNED NOT NULL COMMENT '部门外键',
    salary      DECIMAL(10, 2) NOT NULL COMMENT '当前薪资',
    hire_date   DATE         NOT NULL COMMENT '入职时间',
    status      ENUM('active', 'left') NOT NULL DEFAULT 'active' COMMENT '在职状态',
    version     INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '乐观锁版本号',
    profile     JSON         NULL COMMENT '弹性档案（技能/项目/证书）权威副本',
    updated_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (emp_no),
    KEY idx_employees_dept_status (dept_id, status),
    KEY idx_employees_hire_date (hire_date),
    KEY idx_employees_status (status),
    CONSTRAINT fk_employees_dept FOREIGN KEY (dept_id) REFERENCES departments (id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    CONSTRAINT chk_employees_salary CHECK (salary >= 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '员工主档（权威）';

CREATE TABLE IF NOT EXISTS salary_history (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '流水号',
    emp_no      VARCHAR(16)  NOT NULL COMMENT '工号',
    old_salary  DECIMAL(10, 2) NOT NULL COMMENT '变更前薪资',
    new_salary  DECIMAL(10, 2) NOT NULL COMMENT '变更后薪资',
    changed_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '变更时间',
    operator    VARCHAR(64)  NOT NULL DEFAULT 'admin' COMMENT '操作人',
    PRIMARY KEY (id),
    KEY idx_salary_emp_time (emp_no, changed_at),
    CONSTRAINT fk_salary_emp FOREIGN KEY (emp_no) REFERENCES employees (emp_no)
        ON UPDATE RESTRICT ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '薪资流水（权威）';

CREATE TABLE IF NOT EXISTS outbox_events (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    event_id     CHAR(36)     NOT NULL COMMENT '全局唯一事件号，用于幂等',
    aggregate_id VARCHAR(16)  NOT NULL COMMENT '聚合标识，本项目为工号',
    event_type   VARCHAR(32)  NOT NULL COMMENT '事件类型',
    payload      JSON         NOT NULL COMMENT '事件负载（含投影所需快照）',
    status       ENUM('pending', 'processing', 'done', 'failed') NOT NULL DEFAULT 'pending',
    retry_count  INT UNSIGNED NOT NULL DEFAULT 0,
    last_error   VARCHAR(500) NULL,
    created_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    started_at   DATETIME(3)  NULL,
    processed_at DATETIME(3)  NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_outbox_event_id (event_id),
    KEY idx_outbox_status_id (status, id),
    KEY idx_outbox_status_event (status, event_id),
    KEY idx_outbox_aggregate (aggregate_id, id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '事务性发件箱（Outbox）';

CREATE TABLE IF NOT EXISTS id_sequence (
    name VARCHAR(32) NOT NULL COMMENT '序列名',
    seq  BIGINT UNSIGNED NOT NULL COMMENT '当前值',
    PRIMARY KEY (name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '权威工号序列；MongoDB id_counters 仅用于方案对比';
