/**
 * HTTP client — all requests proxied to TopBiz :9090 via Vite.
 */

/** @type {{ userId: number|null, isAdmin: boolean, roles: string[] }} */
export const session = {
  userId: null,
  isAdmin: false,
  roles: [],
};

const sessionListeners = new Set();

/**
 * Subscribe to session changes (login/logout/role change).
 * @param {() => void} fn
 * @returns {() => void} unsubscribe
 */
export function onSessionChange(fn) {
  sessionListeners.add(fn);
  return () => sessionListeners.delete(fn);
}

function notifySession() {
  sessionListeners.forEach((fn) => fn());
}

/**
 * @param {string} method
 * @param {string} path
 * @param {{ body?: object, query?: object, pathParams?: object }} [opts]
 * @returns {Promise<{ ok: boolean, status: number, data: any, headers: Headers }>}
 */
export async function apiRequest(method, path, opts = {}) {
  const { body, query = {}, pathParams = {} } = opts;

  let url = path.replace(/\{(\w+)\}/g, (_, key) => {
    const val = pathParams[key];
    if (val === undefined || val === '') throw new Error(`Missing path param: ${key}`);
    return encodeURIComponent(String(val));
  });

  const qs = Object.entries(query).filter(
    ([, v]) => v !== undefined && v !== null && String(v).trim() !== ''
  );
  if (qs.length > 0) {
    url += '?' + new URLSearchParams(qs.map(([k, v]) => [k, String(v)])).toString();
  }

  const init = {
    method: method.toUpperCase(),
    credentials: 'include',
    headers: { Accept: 'application/json' },
  };

  if (body !== undefined && !['GET', 'HEAD'].includes(init.method)) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }

  const start = performance.now();
  let res;
  let parsed;

  try {
    res = await fetch(url, init);
    const text = await res.text();
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = text;
    }

    updateSessionFromResponse(parsed, method, path);

    return { ok: res.ok, status: res.status, data: parsed, headers: res.headers };
  } catch (err) {
    throw err;
  }
}

function updateSessionFromResponse(data, method, path) {
  if (!data || typeof data !== 'object') return;

  // Login success
  if (path.includes('/login') && method.toUpperCase() === 'POST' && data.code === 0) {
    const uid = data.data?.userId;
    if (uid != null) {
      session.userId = Number(uid);
      notifySession();
    }
  }

  // Register success
  if (path.includes('/register') && method.toUpperCase() === 'POST' && data.code === 0) {
    const uid = data.data?.userId;
    if (uid != null) {
      session.userId = Number(uid);
      notifySession();
    }
  }

  // Logout
  if (path.includes('/logout') && method.toUpperCase() === 'POST' && data.code === 0) {
    session.userId = null;
    session.isAdmin = false;
    session.roles = [];
    notifySession();
  }

  // Deregister
  if (path.includes('/deregister') && method.toUpperCase() === 'POST' && data.code === 0) {
    session.userId = null;
    session.isAdmin = false;
    session.roles = [];
    notifySession();
  }

  // Profile fetch — update userId
  if (path.endsWith('/profile') && method.toUpperCase() === 'GET' && data.code === 0) {
    const uid = data.data?.userId ?? data.data?.id;
    if (uid != null && session.userId !== Number(uid)) {
      session.userId = Number(uid);
      notifySession();
    }
  }

  // Permissions fetch — update roles + isAdmin
  if (path === '/api/v1/permissions' && method.toUpperCase() === 'GET' && data.code === 0) {
    const d = data.data || {};
    const roles = Array.isArray(d.roles) ? d.roles : [];
    const permissions = Array.isArray(d.permissions) ? d.permissions : [];
    const wasAdmin = session.isAdmin;
    session.roles = roles;
    session.isAdmin =
      d.is_admin === true ||
      d.isAdmin === true ||
      d.admin === true ||
      roles.includes('admin') ||
      roles.some((r) => String(r).toLowerCase() === 'admin') ||
      permissions.includes('admin');
    if (wasAdmin !== session.isAdmin) {
      notifySession();
    }
  }
}

export function clearSession() {
  session.userId = null;
  session.isAdmin = false;
  session.roles = [];
  notifySession();
}

export async function refreshSession() {
  try {
    await Promise.all([
      apiRequest('GET', '/api/v1/profile'),
      apiRequest('GET', '/api/v1/permissions'),
    ]);
  } catch {
    /* not logged in */
  }
}
