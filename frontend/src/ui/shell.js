import { session, onSessionChange, clearSession, apiRequest } from '../api/client.js';
import { navigateTo } from '../router.js';
import { esc } from '../components/ui.js';

let els = {};
let userMenuOpen = false;

const NAV_SECTIONS = [
  {
    id: 'home', label: '主页', icon: '◉', auth: true, adminOnly: false,
    defaultPath: '/home/profile',
    children: [
      { id: 'home-profile', label: '我的信息', path: '/home/profile' },
      { id: 'home-security', label: '账号安全', path: '/home/security' },
      { id: 'home-devices', label: '设备与会话', path: '/home/devices' },
      { id: 'home-permissions', label: '我的权限', path: '/home/permissions' },
    ],
  },
  {
    id: 'messages', label: '消息', icon: '✉', auth: true, adminOnly: false,
    defaultPath: '/messages/inbox',
    children: [
      { id: 'msg-inbox', label: '收件箱', path: '/messages/inbox' },
      { id: 'msg-send', label: '发送消息', path: '/messages/send' },
      { id: 'msg-templates', label: '模板管理', path: '/messages/templates' },
      { id: 'msg-carriers', label: '载体管理', path: '/messages/carriers' },
      { id: 'msg-records', label: '发送记录', path: '/messages/records' },
      { id: 'msg-variables', label: '变量管理', path: '/messages/variables' },
    ],
  },
  {
    id: 'logs', label: '日志', icon: '▤', auth: true, adminOnly: true,
    defaultPath: '/logs/audit',
    children: [
      { id: 'logs-audit', label: '审计日志', path: '/logs/audit' },
      { id: 'logs-ops', label: '运维日志', path: '/logs/ops' },
      { id: 'logs-metrics', label: '日志指标', path: '/logs/metrics' },
    ],
  },
  {
    id: 'agent', label: '智能诊断', icon: '✦', auth: true, adminOnly: true,
    defaultPath: '/agent',
    children: [
      { id: 'agent-rca', label: '自动巡检与根因', path: '/agent', external: 'http://localhost:8090' },
    ],
  },
  {
    id: 'admin', label: '管理', icon: '⚙', auth: true, adminOnly: true,
    defaultPath: '/admin/users',
    children: [
      { id: 'admin-users', label: '用户管理', path: '/admin/users' },
      { id: 'admin-groups', label: '分组管理', path: '/admin/groups' },
      { id: 'admin-perms', label: '权限管理', path: '/admin/permissions' },
      { id: 'admin-approvals', label: '权限审核', path: '/admin/approvals', badge: true },
    ],
  },
];

// Track which sections are expanded (persists across re-renders within session)
let expandedSections = new Set();

/**
 * @param {HTMLElement} root
 */
export function renderShell(root) {
  root.innerHTML = `
    <div class="bg-orbs">
      <div class="orb orb-1"></div>
      <div class="orb orb-2"></div>
      <div class="orb orb-3"></div>
    </div>
    <div class="shell">
      <header class="header">
        <div class="header-brand">
          <div class="header-logo">◈</div>
          <div>
            <div class="header-title">DevOps Console</div>
            <div class="header-sub">SpringBoot DevOps 管理平台</div>
          </div>
        </div>
        <div class="header-meta" id="header-meta"></div>
      </header>
      <div class="body-row">
        <nav class="sidebar" id="sidebar"></nav>
        <main class="main" id="main-content">
          <div class="loading-wrap"><div class="spinner"></div><p class="loading-text">加载中…</p></div>
        </main>
      </div>
    </div>
  `;

  els = {
    sidebar: root.querySelector('#sidebar'),
    main: root.querySelector('#main-content'),
    headerMeta: root.querySelector('#header-meta'),
  };

  renderSidebar();
  renderHeaderMeta();

  onSessionChange(() => {
    renderSidebar();
    renderHeaderMeta();
  });
}

function renderSidebar() {
  if (!els.sidebar) return;

  const loggedIn = session.userId != null;
  const currentHash = window.location.hash.replace(/^#/, '') || '/login';

  // Auto-expand the section that contains the current route
  NAV_SECTIONS.forEach((section) => {
    const anyChildActive = section.children.some((c) => currentHash.startsWith(c.path));
    if (anyChildActive) expandedSections.add(section.id);
  });

  els.sidebar.innerHTML = `
    <div class="sidebar-nav">
      ${NAV_SECTIONS.map((section) => {
        // Hide admin-only sections from non-admin users
        if (section.adminOnly && !session.isAdmin) return '';

        const isExpanded = expandedSections.has(section.id);
        const anyChildActive = section.children.some((c) => currentHash.startsWith(c.path));

        return `
        <div class="nav-section" data-section="${section.id}">
          <button class="nav-item nav-parent ${anyChildActive ? 'active' : ''}" data-nav="${section.id}" ${!loggedIn && section.auth ? 'disabled' : ''}>
            <span class="nav-arrow">${isExpanded ? '▼' : '▶'}</span>
            <span class="nav-icon">${section.icon}</span>
            <span>${section.label}</span>
            ${section.adminOnly ? '<span class="nav-badge">admin</span>' : ''}
          </button>
          <div class="nav-children ${isExpanded ? '' : 'hidden'}">
            ${section.children.map((child) => `
              <button class="nav-subitem ${currentHash.startsWith(child.path) ? 'active' : ''}" data-path="${child.path}" ${child.external ? `data-external="${child.external}"` : ''} ${!loggedIn && section.auth ? 'disabled' : ''}>
                <span>${child.label}</span>
                ${child.badge ? '<span id="approval-badge" class="nav-badge nav-badge-pending" style="display:none;">0</span>' : ''}
              </button>
            `).join('')}
          </div>
        </div>
      `;
      }).join('')}
    </div>
    <div class="sidebar-footer">
      ${loggedIn
        ? `<button class="btn btn-sm btn-ghost sidebar-logout" id="sidebar-logout">登出</button>`
        : `<button class="btn btn-sm sidebar-logout" id="sidebar-login-btn">登录 / 注册</button>`}
    </div>
  `;

  // Parent clicks — toggle expand, or navigate to default on double-click
  els.sidebar.querySelectorAll('.nav-parent').forEach((btn) => {
    btn.addEventListener('click', () => {
      const sectionId = btn.dataset.nav;
      if (expandedSections.has(sectionId)) {
        expandedSections.delete(sectionId);
      } else {
        expandedSections.add(sectionId);
      }
      renderSidebar();
      // Navigate to default path for this section
      const section = NAV_SECTIONS.find((s) => s.id === sectionId);
      const external = section?.children?.[0]?.external;
      if (external) window.open(external, '_blank');
      else if (section) navigateTo(section.defaultPath);
    });
  });

  // Sub-item clicks — navigate
  els.sidebar.querySelectorAll('.nav-subitem').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.dataset.external) window.open(btn.dataset.external, '_blank');
      else navigateTo(btn.dataset.path);
    });
  });

  // Logout
  els.sidebar.querySelector('#sidebar-logout')?.addEventListener('click', async () => {
    try {
      await apiRequest('POST', '/api/v1/logout', { body: {} });
    } catch {
      // ignore
    }
    clearSession();
    navigateTo('/login');
  });

  els.sidebar.querySelector('#sidebar-login-btn')?.addEventListener('click', () => {
    navigateTo('/login');
  });

  // Highlight active nav based on current hash
  highlightActiveNav();

  // Load pending approval count badge for admin users
  if (session.isAdmin) loadApprovalBadge();
}

async function loadApprovalBadge() {
  try {
    const res = await apiRequest('GET', '/api/v1/admin/applications');
    const data = res.data?.code === 0 ? res.data.data : null;
    const count = data?.total ?? (data?.list?.length ?? 0);
    const badge = document.querySelector('#approval-badge');
    if (badge) {
      if (count > 0) {
        badge.textContent = count;
        badge.style.display = '';
      } else {
        badge.style.display = 'none';
      }
    }
  } catch {
    // ignore error, keep badge hidden
  }
}

function highlightActiveNav() {
  const hash = window.location.hash.replace(/^#/, '');
  els.sidebar?.querySelectorAll('.nav-parent').forEach((btn) => {
    const sectionId = btn.dataset.nav;
    const section = NAV_SECTIONS.find((s) => s.id === sectionId);
    if (section) {
      const anyActive = section.children.some((c) => hash.startsWith(c.path));
      btn.classList.toggle('active', anyActive);
    }
  });
  els.sidebar?.querySelectorAll('.nav-subitem').forEach((btn) => {
    btn.classList.toggle('active', hash.startsWith(btn.dataset.path));
  });
}

function renderHeaderMeta() {
  if (!els.headerMeta) return;

  if (session.userId != null) {
    const roleText = session.isAdmin ? '管理员' : (session.roles.length > 0 ? session.roles.join(' · ') : '用户');
    els.headerMeta.innerHTML = `
      <div class="header-user-menu" id="header-user-menu">
        <button class="header-user-btn" id="header-user-btn">
          <span class="header-user-avatar">${esc(String(session.userId)).slice(0, 2).toUpperCase()}</span>
          <span class="header-user-name">ID: ${session.userId}</span>
          <span class="header-user-arrow">▾</span>
        </button>
        <div class="header-user-dropdown hidden" id="header-user-dropdown">
          <div class="header-user-dropdown-item header-user-dropdown-info">
            <span class="header-user-dropdown-name">用户 ID: ${session.userId}</span>
            <span class="header-user-dropdown-role ${session.isAdmin ? 'meta-admin' : ''}">${roleText}</span>
          </div>
          <div class="header-user-dropdown-divider"></div>
          <button class="header-user-dropdown-item header-user-dropdown-action" data-action="profile">👤 我的信息</button>
          <button class="header-user-dropdown-item header-user-dropdown-action header-user-dropdown-logout" data-action="logout">🚪 退出登录</button>
        </div>
      </div>
    `;

    // Toggle dropdown
    const menuBtn = els.headerMeta.querySelector('#header-user-btn');
    const dropdown = els.headerMeta.querySelector('#header-user-dropdown');

    menuBtn?.addEventListener('click', (e) => {
      e.stopPropagation();
      userMenuOpen = !userMenuOpen;
      dropdown?.classList.toggle('hidden', !userMenuOpen);
    });

    // Close on click outside
    document.addEventListener('click', (e) => {
      if (userMenuOpen && !els.headerMeta?.contains(e.target)) {
        userMenuOpen = false;
        dropdown?.classList.add('hidden');
      }
    });

    // Dropdown actions
    els.headerMeta.querySelectorAll('.header-user-dropdown-action').forEach((btn) => {
      btn.addEventListener('click', () => {
        userMenuOpen = false;
        dropdown?.classList.add('hidden');
        const action = btn.dataset.action;
        if (action === 'profile') {
          navigateTo('/home/profile');
        } else if (action === 'logout') {
          handleLogout();
        }
      });
    });
  } else {
    els.headerMeta.innerHTML = `
      <button class="btn btn-sm" id="header-login-btn">登录</button>
    `;
    els.headerMeta.querySelector('#header-login-btn')?.addEventListener('click', () => {
      navigateTo('/login');
    });
  }
}

async function handleLogout() {
  try {
    await apiRequest('POST', '/api/v1/logout', { body: {} });
  } catch {
    // ignore
  }
  clearSession();
  navigateTo('/login');
}

/**
 * Update shell auth state after route change.
 */
export function updateShellAuth() {
  // Remove full-screen login class when navigating away from login
  const shell = document.querySelector('.shell');
  if (shell) shell.classList.remove('shell-login');
  highlightActiveNav();
  renderSidebar();
  renderHeaderMeta();
}
