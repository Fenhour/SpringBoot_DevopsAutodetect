-- =====================================================
-- 删除旧版 EAV 属性表（已被 user/group.ext_attributes JSON 字段替代）
-- 用法：mysql -u root -p < docs/sql/02d_drop_legacy_attribute.sql
-- 前置：已执行 02c_user_group_ext_attributes.sql（确保 ext_attributes 列已存在）
-- 可重复执行（使用 IF EXISTS）
-- =====================================================

USE devops_user;

DROP TABLE IF EXISTS `attribute`;
