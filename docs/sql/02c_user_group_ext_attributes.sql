-- =====================================================
-- user / group 添加 ext_attributes JSON 字段
-- 用法：mysql -u root -p < docs/sql/02c_user_group_ext_attributes.sql
-- 前置：已执行 02_devops_user.sql
-- 可重复执行（使用信息模式判断列是否存在）
-- =====================================================

USE devops_user;

-- user 表：添加 ext_attributes JSON 列
SET @col_exists = (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'user' AND COLUMN_NAME = 'ext_attributes'
);
SET @sql = IF(@col_exists = 0,
    'ALTER TABLE `user` ADD COLUMN `ext_attributes` JSON NULL COMMENT ''自定义扩展属性（JSON格式）'' AFTER `status`',
    'SELECT ''skip user.ext_attributes''');
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- group 表：添加 ext_attributes JSON 列
SET @col_exists = (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'group' AND COLUMN_NAME = 'ext_attributes'
);
SET @sql = IF(@col_exists = 0,
    'ALTER TABLE `group` ADD COLUMN `ext_attributes` JSON NULL COMMENT ''自定义扩展属性（JSON格式）'' AFTER `description`',
    'SELECT ''skip group.ext_attributes''');
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
