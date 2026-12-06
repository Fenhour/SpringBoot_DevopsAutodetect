/**
 * DevOps Console — Entry point.
 */
import './styles/main.css';

import { initRouter, boot } from './router.js';
import { renderLoginPage } from './pages/login.js';
import { renderProfilePage } from './pages/profile.js';
import { renderSecurityPage } from './pages/security.js';
import { renderDevicesPage } from './pages/devices.js';
import { renderMyPermissionsPage } from './pages/my-permissions.js';
import { renderInboxPage } from './pages/inbox.js';
import { renderSendMessagePage } from './pages/send-message.js';
import { renderTemplatesPage } from './pages/templates.js';
import { renderCarriersPage } from './pages/carriers.js';
import { renderRecordsPage } from './pages/records.js';
import { renderVariablesPage } from './pages/variables.js';
import { renderAuditLogsPage } from './pages/audit-logs.js';
import { renderOpsLogsPage } from './pages/ops-logs.js';
import { renderMetricsPage } from './pages/metrics.js';
import { renderAdminUsersPage } from './pages/admin-users.js';
import { renderAdminGroupsPage } from './pages/admin-groups.js';
import { renderAdminPermissionsPage } from './pages/admin-permissions.js';

const routes = [
  { path: '/login', title: '登录', auth: false, render: renderLoginPage },
  { path: '/home/profile', title: '我的信息', auth: true, render: renderProfilePage },
  { path: '/home/security', title: '账号安全', auth: true, render: renderSecurityPage },
  { path: '/home/devices', title: '设备与会话', auth: true, render: renderDevicesPage },
  { path: '/home/permissions', title: '我的权限', auth: true, render: renderMyPermissionsPage },
  { path: '/messages/inbox', title: '收件箱', auth: true, render: renderInboxPage },
  { path: '/messages/send', title: '发送消息', auth: true, render: renderSendMessagePage },
  { path: '/messages/templates', title: '模板管理', auth: true, render: renderTemplatesPage },
  { path: '/messages/carriers', title: '载体管理', auth: true, render: renderCarriersPage },
  { path: '/messages/records', title: '发送记录', auth: true, render: renderRecordsPage },
  { path: '/messages/variables', title: '变量管理', auth: true, render: renderVariablesPage },
  { path: '/logs/audit', title: '审计日志', auth: true, adminOnly: true, render: renderAuditLogsPage },
  { path: '/logs/ops', title: '运维日志', auth: true, adminOnly: true, render: renderOpsLogsPage },
  { path: '/logs/metrics', title: '日志指标', auth: true, adminOnly: true, render: renderMetricsPage },
  { path: '/admin/users', title: '用户管理', auth: true, adminOnly: true, render: renderAdminUsersPage },
  { path: '/admin/groups', title: '分组管理', auth: true, adminOnly: true, render: renderAdminGroupsPage },
  { path: '/admin/permissions', title: '权限管理', auth: true, adminOnly: true, render: renderAdminPermissionsPage },
  { path: '/admin/approvals', title: '权限审核', auth: true, adminOnly: true, render: (container) => renderAdminPermissionsPage(container, 'approvals') },
];

const root = document.getElementById('app');
initRouter(routes, root);
boot();
