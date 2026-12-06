/**
 * My Permissions page — my permissions, catalog, applications.
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, statusBadgeHtml } from '../components/ui.js';

const SUB_TABS = [
  { id: 'mine', label: '我的权限' },
  { id: 'groups', label: '我的分组' },
  { id: 'catalog', label: '权限目录' },
  { id: 'applications', label: '我的申请' },
];

let ownedSet = new Set();
let roles = [];

export function renderMyPermissionsPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">我的权限</h1>
        <p class="page-subtitle">查看拥有的权限、浏览权限目录、提交申请</p>
      </div>
    </div>
    <div id="perm-content">${loadingHtml('加载权限信息…')}</div>
  `;

  const contentEl = container.querySelector('#perm-content');
  let activeTab = 'mine';

  initPerms().then(() => renderSub());

  async function initPerms() {
    try {
      const res = await apiRequest('GET', '/api/v1/permissions');
      const data = res.data?.code === 0 ? res.data.data : null;
      roles = data?.roles || [];
      ownedSet = new Set(data?.permissions || []);
    } catch {
      // ignore
    }
  }

  function renderSub() {
    activeTab = activeTab || 'mine';
    const visibleTabs = session.isAdmin
      ? SUB_TABS.filter((t) => t.id === 'mine' || t.id === 'groups')
      : SUB_TABS;
    contentEl.innerHTML = `
      <div class="tabs">
        ${visibleTabs.map((t) => `<button class="tab${t.id === activeTab ? ' active' : ''}" data-tab="${t.id}">${esc(t.label)}</button>`).join('')}
      </div>
      <div id="perm-sub"></div>
    `;
    contentEl.querySelectorAll('[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        activeTab = btn.dataset.tab;
        renderSub();
      });
    });

    const subEl = contentEl.querySelector('#perm-sub');
    if (activeTab === 'mine') renderMine(subEl);
    else if (activeTab === 'groups') renderMyGroups(subEl);
    else if (activeTab === 'catalog') renderCatalog(subEl);
    else renderApplications(subEl);
  }
}

function renderMine(el) {
  el.innerHTML = `
    <div class="card">
      <h2 class="card-title" style="margin-bottom:12px;">角色</h2>
      ${roles.length
        ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">${roles.map((r) => `<span class="badge badge-accent">${esc(r)}</span>`).join('')}</div>`
        : '<p class="text-muted">暂无角色</p>'}
    </div>
    <div class="card">
      <h2 class="card-title" style="margin-bottom:12px;">权限码（${ownedSet.size}）</h2>
      ${ownedSet.size
        ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">${[...ownedSet].map((p) => `<code class="perm-code">${esc(p)}</code>`).join('')}</div>`
        : '<p class="text-muted">暂无权限记录</p>'}
    </div>
  `;
}

async function renderMyGroups(el) {
  el.innerHTML = `<div class="card"><div id="my-groups-content">${loadingHtml('加载分组信息…')}</div></div>`;

  const contentEl = el.querySelector('#my-groups-content');
  try {
    const res = await apiRequest('GET', '/api/v1/groups');
    const data = res.data?.code === 0 ? res.data.data : null;
    if (!data) {
      contentEl.innerHTML = errorHtml(res.data?.message || '加载分组失败');
      return;
    }

    const groups = data.groups || data.list || [];
    if (!groups.length) {
      contentEl.innerHTML = '<p class="text-muted">你暂未加入任何分组。联系管理员将你添加至相应分组。</p>';
      return;
    }

    contentEl.innerHTML = `
      <h2 class="card-title" style="margin-bottom:12px;">所属分组（${groups.length}）</h2>
      <div style="display:flex;flex-direction:column;gap:12px;">
        ${groups.map((g) => `
          <div style="padding:12px;background:rgba(99,149,241,0.05);border-radius:8px;border:1px solid var(--border);">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
              <strong style="font-size:14px;">${esc(g.name)}</strong>
              ${g.isAdmin ? '<span class="badge badge-warning">管理员组</span>' : ''}
              <span class="text-muted" style="font-size:11px;">ID: ${esc(g.groupId)}</span>
            </div>
            ${g.description ? `<p class="text-muted" style="font-size:13px;margin:4px 0;">${esc(g.description)}</p>` : ''}
            ${g.extAttributes && Object.keys(g.extAttributes).length > 0 ? `
              <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
                ${Object.entries(g.extAttributes).map(([k, v]) => `<code style="font-size:10px;padding:2px 6px;background:rgba(255,255,255,0.05);border-radius:4px;">${esc(k)}: ${esc(String(v))}</code>`).join('')}
              </div>
            ` : ''}
          </div>
        `).join('')}
      </div>
    `;
  } catch (err) {
    contentEl.innerHTML = errorHtml(err.message || '加载分组失败');
  }
}

function renderCatalog(el) {
  let page = 1;
  const size = 10;
  let keyword = '';
  let filter = 'applyable';

  el.innerHTML = `
    <div class="card">
      <div class="search-bar">
        <input class="input search-input" type="search" id="cat-keyword" placeholder="搜索 permCode / 名称…" value="${escAttr(keyword)}" />
        <select class="input search-select" id="cat-filter">
          <option value="applyable"${filter === 'applyable' ? ' selected' : ''}>仅可申请</option>
          <option value="all"${filter === 'all' ? ' selected' : ''}>全部</option>
        </select>
        <button class="btn btn-sm" id="cat-search">查询</button>
      </div>
      <div id="cat-result">${loadingHtml('加载权限目录…')}</div>
    </div>
  `;

  const searchBtn = el.querySelector('#cat-search');
  const keywordEl = el.querySelector('#cat-keyword');

  const doSearch = () => {
    keyword = keywordEl?.value?.trim() || '';
    filter = el.querySelector('#cat-filter')?.value || 'applyable';
    page = 1;
    loadCatalog(el.querySelector('#cat-result'));
  };

  searchBtn?.addEventListener('click', doSearch);
  keywordEl?.addEventListener('keydown', (e) => { if (e.key === 'Enter') doSearch(); });

  loadCatalog(el.querySelector('#cat-result'));

  async function loadCatalog(resultEl) {
    resultEl.innerHTML = loadingHtml();
    try {
      const q = { page, size };
      if (keyword) q.keyword = keyword;
      const res = await apiRequest('GET', '/api/v1/permissions/catalog', { query: q });
      if (res.data?.code !== 0) {
        resultEl.innerHTML = errorHtml(res.data?.message || '加载失败');
        return;
      }
      let list = res.data.data?.list || [];
      if (filter === 'applyable') list = list.filter((p) => !ownedSet.has(p.permCode));
      const total = Number(res.data.data?.total ?? list.length);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        resultEl.innerHTML = filter === 'applyable'
          ? '<p class="text-muted">暂无可申请权限（可切换"全部"查看已拥有项）</p>'
          : '<p class="text-muted">无匹配权限</p>';
        return;
      }

      resultEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'permId', label: 'ID' },
            { key: 'permCode', label: 'Code', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
            { key: 'permName', label: '名称' },
            { key: 'owned', label: '状态', fmt: (_, row) => ownedSet.has(row.permCode) ? '<span class="badge badge-success">已拥有</span>' : '<span class="badge badge-info">可申请</span>' },
          ],
          rows: list.map((p) => ({ ...p, owned: ownedSet.has(p.permCode) })),
          rowActions: (row) => {
            if (ownedSet.has(row.permCode)) return [];
            return [{ label: '申请', cls: 'btn-sm', onClick: () => applyPerm(row.permId) }];
          },
          emptyText: '无匹配权限',
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'cat' })}
      `;

      bindPagination(resultEl, 'cat', page, totalPages, (p) => { page = p; loadCatalog(resultEl); });
      bindCatalogActions(resultEl);
    } catch (err) {
      resultEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }

  async function applyPerm(permId) {
    if (!permId) return;
    try {
      const r = await apiRequest('POST', '/api/v1/permissions/apply', { body: { permId } });
      if (r.data?.code === 0) {
        showToast('申请已提交，等待管理员审批', 'success');
      } else {
        showToast(r.data?.message || '申请失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }

  function bindCatalogActions(root) {
    root.querySelectorAll('[data-row]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const row = JSON.parse(btn.dataset.row);
        if (!ownedSet.has(row.permCode)) applyPerm(row.permId);
      });
    });
  }
}

function renderApplications(el) {
  el.innerHTML = `<div class="card"><div id="app-list">${loadingHtml('加载申请记录…')}</div></div>`;

  const listEl = el.querySelector('#app-list');
  loadApplications(listEl);

  async function loadApplications(target) {
    try {
      const res = await apiRequest('GET', '/api/v1/permissions/applications');
      const list = res.data?.code === 0 ? (res.data.data?.list || []) : null;
      if (list === null) { target.innerHTML = errorHtml(res.data?.message || '加载失败'); return; }
      if (!list.length) { target.innerHTML = '<p class="text-muted">暂无进行中的申请。可在"权限目录"中提交新申请。</p>'; return; }

      target.innerHTML = renderTableHtml({
        columns: [
          { key: 'permCode', label: 'Code', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
          { key: 'permName', label: '名称' },
          { key: 'status', label: '状态', fmt: (v) => formatAppStatus(v) },
          { key: 'createdAt', label: '申请时间', fmt: (v) => formatDateTime(v) },
        ],
        rows: list,
        emptyText: '暂无申请',
      });
    } catch (err) {
      target.innerHTML = errorHtml(err.message || '加载失败');
    }
  }
}

function formatAppStatus(status) {
  if (status === 'PENDING') return '<span class="badge badge-info">审批中</span>';
  if (status === 'REJECTED') return '<span class="badge badge-error">已驳回</span>';
  if (status === 'ACTIVE') return '<span class="badge badge-success">已通过</span>';
  return esc(status || '—');
}
