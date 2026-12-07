-- 项目二：基础部门与工号序列（可重复执行）
INSERT INTO departments (name, manager) VALUES
    ('技术部', '张伟'),
    ('人力资源部', '李娜'),
    ('财务部', '王强'),
    ('市场部', '赵敏'),
    ('运营部', '陈晨')
ON DUPLICATE KEY UPDATE manager = VALUES(manager);

INSERT IGNORE INTO id_sequence (name, seq) VALUES ('emp_no', 100000);
