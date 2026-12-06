/**
 * Reusable UI component helpers.
 * All render* functions return HTML strings.
 * Event binding is done via event delegation or caller responsibility.
 */

// ── Escaping ──

export function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

export function escAttr(str) {
  return esc(str).replace(/"/g, '&quot;');
}

// ── DateTime formatting ──

export function formatDateTime(raw) {
  if (!raw) return '—';
  const s = String(raw);
  const m = s.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/);
  if (m) return `${m[1]} ${m[2]}`;
  return s.length > 19 ? s.slice(0, 19).replace('T', ' ') : s;
}

export function formatTs(ms) {
  if (ms == null || ms === '') return '—';
  const n = Number(ms);
  if (Number.isNaN(n)) return String(ms);
  try {
    return new Date(n).toLocaleString();
  } catch {
    return String(ms);
  }
}

export function shortId(id, maxLen = 12) {
  const s = String(id ?? '');
  if (s.length <= maxLen) return s;
  return `${s.slice(0, 8)}…${s.slice(-4)}`;
}

// ── Toast notifications ──

let toastTimer = null;
let toastEl = null;

/**
 * @param {string} message
 * @param {'success'|'error'|'info'|'warning'} type
 * @param {number} [duration=3000]
 */
export function showToast(message, type = 'info', duration = 3000) {
  if (!toastEl) {
    toastEl = document.createElement('div');
    toastEl.className = 'toast-container';
    document.body.appendChild(toastEl);
  }

  const item = document.createElement('div');
  item.className = `toast toast-${type}`;
  item.innerHTML = `<span>${esc(message)}</span>`;
  toastEl.appendChild(item);

  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    item.classList.add('toast-out');
    setTimeout(() => item.remove(), 300);
  }, duration);
}

// ── Loading spinner ──

export function loadingHtml(text = '加载中…') {
  return `<div class="loading-wrap"><div class="spinner"></div><p class="loading-text">${esc(text)}</p></div>`;
}

// ── Empty state ──

export function emptyHtml(icon, title, desc) {
  return `
    <div class="page-empty">
      <div class="page-empty-icon">${icon || '📭'}</div>
      <h2>${esc(title)}</h2>
      ${desc ? `<p>${esc(desc)}</p>` : ''}
    </div>`;
}

// ── Error message ──

export function errorHtml(message) {
  return `<p class="form-msg form-msg-err">${esc(message)}</p>`;
}

// ── Badge / Tag ──

export function badgeHtml(text, cls = '') {
  return `<span class="badge ${cls}">${esc(text)}</span>`;
}

export function statusBadgeHtml(status) {
  const map = {
    ACTIVE: 'badge-success',
    DRAFT: 'badge-muted',
    DISABLED: 'badge-warning',
    PENDING: 'badge-info',
    REJECTED: 'badge-error',
    LOCKED: 'badge-error',
    DEREGISTERED: 'badge-error',
    INACTIVE: 'badge-warning',
    EXPIRED: 'badge-warning',
  };
  return badgeHtml(status, map[status] || '');
}

// ── Tabs ──

/**
 * @param {Array<{ id: string, label: string }>} tabs
 * @param {string} activeId
 * @returns {string} HTML
 */
export function renderTabsHtml(tabs, activeId, cls = '') {
  return `
    <div class="tabs ${cls}" role="tablist">
      ${tabs
        .map(
          (t) => `
        <button type="button" class="tab${t.id === activeId ? ' active' : ''}" data-tab="${t.id}" role="tab">
          ${esc(t.label)}
        </button>`
        )
        .join('')}
    </div>`;
}

/**
 * @param {HTMLElement} root
 * @param {(tabId: string) => void} onSelect
 */
export function bindTabs(root, onSelect) {
  root.querySelectorAll('[data-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.tab;
      root.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('active', b.dataset.tab === id));
      onSelect(id);
    });
  });
}

// ── Table ──

/**
 * @param {Object} opts
 * @param {Array<{ key: string, label: string, fmt?: (v: any, row: object) => string }>} opts.columns
 * @param {object[]} opts.rows
 * @param {{ label: string, cls?: string, onClick: string }} [opts.rowAction] — onClick is a JS expression where `row` = row JSON
 * @param {((row: object) => Array<{ label: string, cls?: string, onClick: string }>)} [opts.rowActions]
 * @param {string} [opts.emptyText]
 */
export function renderTableHtml(opts) {
  const { columns, rows, emptyText = '暂无数据' } = opts;
  if (!rows.length) {
    return `<p class="text-muted">${esc(emptyText)}</p>`;
  }

  return `
    <div class="table-wrap">
      <table class="table">
        <thead>
          <tr>
            ${columns.map((c) => `<th>${esc(c.label)}</th>`).join('')}
            ${opts.rowAction || opts.rowActions ? '<th class="th-actions">操作</th>' : ''}
          </tr>
        </thead>
        <tbody>
          ${rows
            .map((row, idx) => {
              const actions = typeof opts.rowActions === 'function' ? opts.rowActions(row) : [];
              const singleAction = !actions.length ? opts.rowAction : null;
              const rowJson = escAttr(JSON.stringify(row));
              return `
            <tr>
              ${columns
                .map((c) => {
                  const val = row[c.key];
                  const html = c.fmt ? c.fmt(val, row) : esc(val);
                  return `<td>${html}</td>`;
                })
                .join('')}
              ${singleAction || actions.length
                ? `<td class="td-actions">
                    ${singleAction
                      ? `<button class="btn btn-sm ${singleAction.cls || 'btn-ghost'}" data-row='${rowJson}' data-action="0">${esc(singleAction.label)}</button>`
                      : actions
                          .map(
                            (a, i) =>
                              `<button class="btn btn-sm ${a.cls || 'btn-ghost'}" data-row='${rowJson}' data-action="${i}">${esc(a.label)}</button>`
                          )
                          .join(' ')}
                  </td>`
                : ''}
            </tr>`;
            })
            .join('')}
        </tbody>
      </table>
    </div>`;
}

/**
 * Bind row action buttons.
 * @param {HTMLElement} root
 * @param {(action: { label: string, cls?: string, onClick: string }, row: object) => void} handler
 */
export function bindRowActions(root, handler) {
  root.querySelectorAll('[data-row]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const row = JSON.parse(btn.dataset.row);
      const actions = handler(row);
      const idx = Number(btn.dataset.action);
      const action = Array.isArray(actions) ? actions[idx] : actions;
      if (action && action.onClick) {
        try {
          // onClick is a function name or inline code — we expect it to be a callback
          if (typeof action.onClick === 'function') {
            action.onClick();
          }
        } catch (e) {
          console.error('Row action error:', e);
        }
      }
    });
  });
}

// ── Pagination ──

/**
 * @param {Object} opts
 * @param {number} opts.page
 * @param {number} opts.totalPages
 * @param {number} opts.total
 * @param {string} opts.idPrefix — unique prefix for button IDs
 */
export function renderPaginationHtml(opts) {
  const { page, totalPages, total, idPrefix } = opts;
  return `
    <div class="pager">
      <span class="pager-info">共 ${total.toLocaleString()} 条 · 第 ${page}/${totalPages} 页</span>
      <div class="pager-controls">
        <button class="btn btn-sm btn-ghost" id="${idPrefix}-prev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
        <button class="btn btn-sm btn-ghost" id="${idPrefix}-next" ${page >= totalPages ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
}

/**
 * @param {HTMLElement} root
 * @param {string} idPrefix
 * @param {number} page
 * @param {number} totalPages
 * @param {(p: number) => void} onChange
 */
export function bindPagination(root, idPrefix, page, totalPages, onChange) {
  root.querySelector(`#${idPrefix}-prev`)?.addEventListener('click', () => {
    if (page > 1) onChange(page - 1);
  });
  root.querySelector(`#${idPrefix}-next`)?.addEventListener('click', () => {
    if (page < totalPages) onChange(page + 1);
  });
}

// ── Search bar ──

/**
 * @param {Object} opts
 * @param {string} [opts.placeholder]
 * @param {Array<{ key: string, label: string, options: Array<{ value: string, label: string }> }>} [opts.filters]
 * @returns {string}
 */
export function renderSearchBarHtml(opts) {
  const { placeholder = '搜索…', filters = [] } = opts;
  return `
    <div class="search-bar">
      <input class="input search-input" type="search" id="search-keyword" placeholder="${escAttr(placeholder)}" />
      ${filters
        .map(
          (f) => `
        <select class="input search-select" id="search-filter-${f.key}">
          ${f.options.map((o) => `<option value="${escAttr(o.value)}">${esc(o.label)}</option>`).join('')}
        </select>`
        )
        .join('')}
      <button class="btn btn-sm" id="search-btn">查询</button>
    </div>`;
}

/**
 * @param {HTMLElement} root
 * @param {{ filterKeys: string[] }} opts
 * @param {(keyword: string, filters: Record<string, string>) => void} onSearch
 */
export function bindSearchBar(root, opts, onSearch) {
  const { filterKeys = [] } = opts;
  const searchBtn = root.querySelector('#search-btn');
  const keywordEl = root.querySelector('#search-keyword');

  const doSearch = () => {
    const keyword = keywordEl?.value?.trim() || '';
    const filters = {};
    filterKeys.forEach((key) => {
      const el = root.querySelector(`#search-filter-${key}`);
      if (el) filters[key] = el.value;
    });
    onSearch(keyword, filters);
  };

  searchBtn?.addEventListener('click', doSearch);
  keywordEl?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') doSearch();
  });
}

// ── Form helpers ──

/**
 * @param {HTMLElement} el — message display element
 * @param {string} text
 * @param {boolean} ok
 */
export function showFormMsg(el, text, ok) {
  if (!el) return;
  el.textContent = text;
  el.className = `form-msg ${ok ? 'form-msg-ok' : 'form-msg-err'}`;
  el.style.display = '';
}

/**
 * Render a simple field.
 */
export function fieldHtml(label, inputHtml) {
  return `<div class="field"><label class="label">${esc(label)}</label>${inputHtml}</div>`;
}

export function textInputHtml(id, placeholder = '', type = 'text', value = '') {
  return `<input class="input" id="${id}" type="${type}" placeholder="${escAttr(placeholder)}" value="${escAttr(value)}" />`;
}

export function selectHtml(id, options, selectedValue = '') {
  return `
    <select class="input" id="${id}">
      ${options.map((o) => `<option value="${escAttr(o.value)}"${o.value === selectedValue ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}
    </select>`;
}

// ── API response helper ──

/**
 * Check API response and handle common error codes.
 * @param {{ code: number, message?: string, data?: any }} data
 * @param {string} successMsg
 * @returns {{ ok: boolean, message: string }}
 */
export function checkApiResponse(data, successMsg = '操作成功') {
  if (!data) return { ok: false, message: '无响应数据' };
  if (data.code === 0) {
    return { ok: true, message: successMsg };
  }
  if (data.code === 501) {
    return { ok: false, message: '该通道暂不可用，请更换通道或联系管理员' };
  }
  return { ok: false, message: data.message || `错误 (code=${data.code})` };
}

// ── extAttributes editor ──

/**
 * Render an editable key-value editor for extAttributes.
 * @param {object} extAttrs — current extAttributes map
 * @param {string[]} [protectedKeys] — keys that should be displayed as read-only (e.g. avatarUrl, oauthProvider)
 * @param {string} [idPrefix] — unique prefix to avoid ID collisions on pages with multiple editors
 * @returns {string} HTML
 */
export function renderExtAttrsEditorHtml(extAttrs, protectedKeys = [], idPrefix = 'ext') {
  const attrs = extAttrs && typeof extAttrs === 'object' ? extAttrs : {};
  const entries = Object.entries(attrs);
  const editable = entries.filter(([k]) => !protectedKeys.includes(k));
  const readOnly = entries.filter(([k]) => protectedKeys.includes(k));

  return `
    <div class="ext-attrs-editor" id="${idPrefix}-attrs-editor">
      ${readOnly.length ? `
        <div class="ext-attrs-section">
          <span class="ext-attrs-section-label">系统属性（只读）</span>
          ${readOnly.map(([k, v]) => `
            <div class="ext-attrs-row ext-attrs-row-ro">
              <input class="input" type="text" value="${escAttr(String(k))}" disabled />
              <input class="input" type="text" value="${escAttr(typeof v === 'object' ? JSON.stringify(v) : String(v))}" disabled />
            </div>
          `).join('')}
        </div>
      ` : ''}
      <div class="ext-attrs-section">
        <span class="ext-attrs-section-label">自定义属性</span>
        <div class="ext-attrs-rows" id="${idPrefix}-attrs-rows">
          ${editable.map(([k, v]) => `
            <div class="ext-attrs-row">
              <input class="input ext-attrs-key" type="text" placeholder="属性名" value="${escAttr(String(k))}" />
              <input class="input ext-attrs-val" type="text" placeholder="属性值" value="${escAttr(typeof v === 'object' ? JSON.stringify(v) : String(v))}" />
              <button type="button" class="btn btn-sm btn-ghost ext-attrs-del" title="删除">✕</button>
            </div>
          `).join('')}
        </div>
        <button type="button" class="btn btn-sm btn-ghost ext-attrs-add-btn" id="${idPrefix}-attrs-add">+ 添加属性</button>
      </div>
    </div>`;
}

/**
 * Bind extAttributes editor add/remove row interactions.
 * @param {HTMLElement} root — container element
 * @param {string} [idPrefix]
 */
export function bindExtAttrsEditor(root, idPrefix = 'ext') {
  const rowsEl = root.querySelector(`#${idPrefix}-attrs-rows`);
  const addBtn = root.querySelector(`#${idPrefix}-attrs-add`);

  addBtn?.addEventListener('click', () => {
    const row = document.createElement('div');
    row.className = 'ext-attrs-row';
    row.innerHTML = `
      <input class="input ext-attrs-key" type="text" placeholder="属性名" />
      <input class="input ext-attrs-val" type="text" placeholder="属性值" />
      <button type="button" class="btn btn-sm btn-ghost ext-attrs-del" title="删除">✕</button>
    `;
    row.querySelector('.ext-attrs-del').addEventListener('click', () => row.remove());
    rowsEl.appendChild(row);
  });

  // Bind existing delete buttons
  rowsEl?.querySelectorAll('.ext-attrs-del').forEach((btn) => {
    btn.addEventListener('click', () => btn.closest('.ext-attrs-row')?.remove());
  });
}

/**
 * Collect extAttributes from the editor.
 * @param {HTMLElement} root
 * @param {string} [idPrefix]
 * @returns {object} extAttributes map (null if empty)
 */
export function collectExtAttrs(root, idPrefix = 'ext') {
  const rows = root.querySelectorAll(`#${idPrefix}-attrs-rows .ext-attrs-row`);
  const result = {};
  rows.forEach((row) => {
    const keyEl = row.querySelector('.ext-attrs-key');
    const valEl = row.querySelector('.ext-attrs-val');
    const key = keyEl?.value?.trim();
    if (key) {
      let val = valEl?.value ?? '';
      // Try parsing JSON values
      try { val = JSON.parse(val); } catch { /* keep as string */ }
      result[key] = val;
    }
  });
  return Object.keys(result).length > 0 ? result : null;
}

// ── Modal ──

/**
 * Show a simple confirm dialog.
 * @param {string} title
 * @param {string} message
 * @returns {Promise<boolean>}
 */
export function confirmDialog(title, message) {
  return new Promise((resolve) => {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    overlay.innerHTML = `
      <div class="modal">
        <h3 class="modal-title">${esc(title)}</h3>
        <p class="modal-body">${esc(message)}</p>
        <div class="modal-actions">
          <button class="btn btn-ghost" id="modal-cancel">取消</button>
          <button class="btn btn-primary" id="modal-confirm">确认</button>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);

    overlay.querySelector('#modal-cancel').addEventListener('click', () => {
      overlay.remove();
      resolve(false);
    });
    overlay.querySelector('#modal-confirm').addEventListener('click', () => {
      overlay.remove();
      resolve(true);
    });
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) {
        overlay.remove();
        resolve(false);
      }
    });
  });
}
