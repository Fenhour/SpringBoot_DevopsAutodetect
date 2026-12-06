/**
 * Hash-based SPA router with route guards.
 */
import { session, refreshSession } from './api/client.js';
import { renderShell, updateShellAuth } from './ui/shell.js';
import { showToast } from './components/ui.js';

/** @type {Array<{ path: string, title: string, auth: boolean, adminOnly?: boolean, render: (HTMLElement) => void }>} */
const routes = [];

let currentRoute = null;
let shellRoot = null;
let mainEl = null;

/**
 * @param {Array<{ path: string, title: string, auth: boolean, adminOnly?: boolean, render: (HTMLElement) => void }>} routeDefs
 * @param {HTMLElement} root
 */
export function initRouter(routeDefs, root) {
  routes.length = 0;
  routes.push(...routeDefs);
  shellRoot = root;

  // Build shell once
  renderShell(root);
  mainEl = root.querySelector('#main-content');
  if (!mainEl) {
    // Shell hasn't been initialized yet in the DOM — wait for it
    const observer = new MutationObserver(() => {
      mainEl = root.querySelector('#main-content');
      if (mainEl) {
        observer.disconnect();
        navigateTo(getCurrentHash());
      }
    });
    observer.observe(root, { childList: true, subtree: true });
  }

  window.addEventListener('hashchange', () => {
    navigateTo(getCurrentHash());
  });

  // Initial navigation
  if (mainEl) {
    navigateTo(getCurrentHash());
  }
}

function getCurrentHash() {
  const hash = window.location.hash.replace(/^#/, '') || '/login';
  return hash.startsWith('/') ? hash : '/' + hash;
}

/**
 * Navigate to a hash path.
 * @param {string} path — e.g. "/home/profile"
 */
export function navigateTo(path) {
  if (path !== window.location.hash.replace(/^#/, '')) {
    window.location.hash = '#' + path;
    return; // hashchange will fire and call navigateTo again
  }
  _renderRoute(path);
}

/**
 * @param {string} path
 */
function _renderRoute(path) {
  // Strip query string for route matching
  const pathOnly = path.split('?')[0];

  let route = routes.find((r) => {
    if (r.path === pathOnly) return true;
    // Support path params like /admin/users/:id
    const routeParts = r.path.split('/');
    const pathParts = pathOnly.split('/');
    if (routeParts.length !== pathParts.length) return false;
    return routeParts.every((seg, i) => seg.startsWith(':') || seg === pathParts[i]);
  });

  if (!route) {
    route = routes.find((r) => r.path === '/login') || routes[0];
  }

  // Auth guard
  if (route.auth && session.userId == null) {
    window.location.hash = '#/login';
    return;
  }

  // Admin guard
  if (route.adminOnly && !session.isAdmin) {
    if (mainEl) {
      mainEl.innerHTML = `
        <div class="page-empty">
          <div class="page-empty-icon">🔒</div>
          <h2>需要管理员权限</h2>
          <p>当前账号无 admin 角色，无法访问此页面。</p>
          <button class="btn" onclick="window.location.hash='#/home/profile'">返回主页</button>
        </div>
      `;
    }
    document.title = '无权限 — DevOps Console';
    return;
  }

  currentRoute = route;
  document.title = route.title + ' — DevOps Console';

  if (mainEl) {
    updateShellAuth();
    route.render(mainEl);
  }
}

/**
 * Initialize session and redirect.
 */
export async function boot() {
  try {
    await refreshSession();
  } catch {
    // Not logged in
  }

  // Check for OAuth callback params
  const params = new URLSearchParams(window.location.search);
  const oauth = params.get('oauth');

  if (oauth === 'success') {
    // Clear URL params
    const url = new URL(window.location);
    url.searchParams.delete('oauth');
    url.searchParams.delete('provider');
    url.searchParams.delete('message');
    window.history.replaceState({}, '', url);

    await refreshSession();
    const provider = params.get('provider') || '第三方';
    setTimeout(() => showToast(`${provider} 登录成功`, 'success'), 300);
    navigateTo('/home/profile');
    return;
  }

  if (oauth === 'error') {
    const url = new URL(window.location);
    url.searchParams.delete('oauth');
    url.searchParams.delete('provider');
    url.searchParams.delete('message');
    window.history.replaceState({}, '', url);

    const message = params.get('message') || '授权失败';
    setTimeout(() => showToast(`第三方登录失败: ${decodeURIComponent(message)}`, 'error'), 300);
    navigateTo('/login');
    return;
  }

  // Default: go to current hash or login
  const hash = getCurrentHash();
  const route = routes.find((r) => r.path === hash.split('?')[0]);
  if (route && route.auth && session.userId == null) {
    navigateTo('/login');
  } else {
    navigateTo(hash);
  }
}

export function getCurrentRoute() {
  return currentRoute;
}
