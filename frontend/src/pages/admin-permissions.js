/**
 * Admin Permissions page — manage permission definitions, group permissions,
 * user permissions, and approval workflow (admin only).
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, loadingHtml, errorHtml, renderTableHtml, showFormMsg, confirmDialog, statusBadgeHtml } from '../components/ui.js';

const PERM_TABS = [
  { id: 'defs', label: '权限定义' },
  { id: 'group-perms', label: '分组权限' },
  { id: 'user-perms', label: '用户权限' },
  { id: 'approvals', label: '审批管理' },
];

export function renderAdminPermissionsPage(container, defaultTab = 'defs') {
  if (!session.isAdmin) {
    container.innerHTML = `<div class="page-empty"><div class="page-empty-icon">🔒</div><h2>需要管理员权限</h2><p>权限管理仅限管理员访问。</p></div>`;
    return;
  }

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">权限管理</h1>
        <p class="page-subtitle">管理权限定义、分配和审批</p>
      </div>
    </div>
    <div id="admin-perm-content">${loadingHtml()}</div>
    <div id="admin-perm-form-area"></div>
  `;

  let activeTab = defaultTab;
  const contentEl = container.querySelector('#admin-perm-content');
  const formArea = container.querySelector('#admin-perm-form-area');

  renderTabs();

  function renderTabs() {
    contentEl.innerHTML = `
      <div class="tabs">
        ${PERM_TABS.map((t) => `<button class="tab${t.id === activeTab ? ' active' : ''}" data-ap-tab="${t.id}">${esc(t.label)}</button>`).join('')}
      </div>
      <div id="ap-sub"></div>
    `;

    contentEl.querySelectorAll('[data-ap-tab]').forEach((btn) => {
      btn.addEventListener('click', () => { activeTab = btn.dataset.apTab; renderTabs(); });
    });

    const subEl = contentEl.querySelector('#ap-sub');
    if (activeTab === 'defs') renderPermDefs(subEl);
    else if (activeTab === 'group-perms') renderGroupPerms(subEl);
    else if (activeTab === 'user-perms') renderUserPerms(subEl);
    else renderApprovals(subEl);
  }

  // ── 1. Permission Definitions ──
  function renderPermDefs(el) {
    let page = 1; const size = 10;

    el.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;">
          <input class="input search-input" type="search" id="apd-keyword" placeholder="搜索 permCode / 名称…" />
          <button class="btn btn-sm" id="apd-search">查询</button>
          <button class="btn btn-sm btn-ghost" id="apd-create-btn">+ 创建权限</button>
        </div>
        <div id="apd-list">${loadingHtml()}</div>
      </div>
    `;

    el.querySelector('#apd-search')?.addEventListener('click', () => { page = 1; loadPerms(); });
    el.querySelector('#apd-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadPerms(); } });
    el.querySelector('#apd-create-btn')?.addEventListener('click', showCreatePermForm);
    loadPerms();

    async function loadPerms() {
      const listEl = el.querySelector('#apd-list');
      listEl.innerHTML = loadingHtml();
      const keyword = el.querySelector('#apd-keyword')?.value.trim() || '';
      const q = { page, size }; if (keyword) q.keyword = keyword;

      try {
        const res = await apiRequest('GET', '/api/v1/admin/permissions', { query: q });
        const data = res.data?.code === 0 ? res.data.data : null;
        if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

        const list = data.list || [];
        if (!list.length) { listEl.innerHTML = '<p class="text-muted">暂无权限定义。点击"+ 创建权限"新建。</p>'; return; }

        listEl.innerHTML = renderTableHtml({
          columns: [
            { key: 'permId', label: 'ID' },
            { key: 'permCode', label: 'Code', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
            { key: 'permName', label: '名称' },
            { key: 'active', label: '启用', fmt: (v) => v ? '<span class="badge badge-success">是</span>' : '<span class="badge badge-muted">否</span>' },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '编辑', cls: 'btn-ghost btn-sm', onClick: () => showEditPermForm(row) },
            { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deletePerm(row) },
          ],
        });
        bindListActions(listEl);
      } catch (err) { listEl.innerHTML = errorHtml(err.message || '查询失败'); }
    }

    function bindListActions(root) {
      root.querySelectorAll('[data-row]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const row = JSON.parse(btn.dataset.row);
          if (Number(btn.dataset.action) === 0) showEditPermForm(row);
          else deletePerm(row);
        });
      });
    }

    function showCreatePermForm() {
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">创建权限</h2><button class="btn btn-sm btn-ghost" id="ap-form-close">关闭</button></div>
          <form id="ap-create-form">
            <div class="field"><label class="label" for="ap-cr-code">permCode</label><input class="input" id="ap-cr-code" type="text" placeholder="例：user:add" required /></div>
            <div class="field"><label class="label" for="ap-cr-name">permName</label><input class="input" id="ap-cr-name" type="text" placeholder="例：新增用户" required /></div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">创建</button><span class="form-msg" id="ap-cr-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      formArea.querySelector('#ap-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#ap-create-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#ap-cr-msg');
        const permCode = formArea.querySelector('#ap-cr-code')?.value.trim();
        const permName = formArea.querySelector('#ap-cr-name')?.value.trim();
        if (!permCode || !permName) { showFormMsg(msgEl, '请填写完整', false); return; }
        try {
          const r = await apiRequest('POST', '/api/v1/admin/permissions', { body: { permCode, permName } });
          if (r.data?.code === 0) { showToast('权限创建成功', 'success'); formArea.innerHTML = ''; loadPerms(); }
          else showFormMsg(msgEl, r.data?.message || '创建失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    function showEditPermForm(row) {
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">编辑权限 · ${esc(row.permCode)}</h2><button class="btn btn-sm btn-ghost" id="ap-form-close">关闭</button></div>
          <form id="ap-edit-form">
            <div class="field"><label class="label" for="ap-ed-code">permCode</label><input class="input" id="ap-ed-code" type="text" value="${escAttr(row.permCode || '')}" /></div>
            <div class="field"><label class="label" for="ap-ed-name">permName</label><input class="input" id="ap-ed-name" type="text" value="${escAttr(row.permName || '')}" /></div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">保存</button><span class="form-msg" id="ap-ed-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      formArea.querySelector('#ap-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#ap-edit-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#ap-ed-msg');
        try {
          const r = await apiRequest('PATCH', '/api/v1/admin/permissions', {
            body: { permId: row.permId, permCode: formArea.querySelector('#ap-ed-code')?.value.trim(), permName: formArea.querySelector('#ap-ed-name')?.value.trim() },
          });
          if (r.data?.code === 0) { showToast('权限已更新', 'success'); formArea.innerHTML = ''; loadPerms(); }
          else showFormMsg(msgEl, r.data?.message || '更新失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    async function deletePerm(row) {
      const ok = await confirmDialog('删除权限', `确定删除权限 "${esc(row.permCode)}"？关联的分组权限和用户权限将级联清理。`);
      if (!ok) return;
      try {
        const r = await apiRequest('DELETE', '/api/v1/admin/permissions', { body: { permId: row.permId } });
        if (r.data?.code === 0) { showToast('权限已删除', 'success'); loadPerms(); }
        else showToast(r.data?.message || '删除失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }

  // ── 2. Group Permissions ──
  function renderGroupPerms(el) {
    el.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;">
          <input class="input" type="number" id="apg-group-id" placeholder="分组 ID（必填）" min="1" style="width:140px;" />
          <button class="btn btn-sm" id="apg-search">查询</button>
          <button class="btn btn-sm btn-ghost" id="apg-add-btn">+ 分配权限</button>
        </div>
        <div id="apg-list"><p class="text-muted">请输入分组 ID 后查询。</p></div>
      </div>
    `;

    el.querySelector('#apg-search')?.addEventListener('click', loadPerms);
    el.querySelector('#apg-add-btn')?.addEventListener('click', showAddForm);

    async function loadPerms() {
      const listEl = el.querySelector('#apg-list');
      const groupId = el.querySelector('#apg-group-id')?.value.trim();
      if (!groupId) { listEl.innerHTML = '<p class="text-muted">请输入分组 ID。</p>'; return; }

      listEl.innerHTML = loadingHtml();
      try {
        const res = await apiRequest('GET', '/api/v1/admin/group-permissions', { query: { groupId } });
        const data = res.data?.code === 0 ? res.data.data : null;
        const list = Array.isArray(data?.list) ? data.list : Array.isArray(data) ? data : [];
        if (!list.length) { listEl.innerHTML = '<p class="text-muted">该分组暂无权限。</p>'; return; }

        listEl.innerHTML = renderTableHtml({
          columns: [
            { key: 'id', label: '关联 ID' },
            { key: 'groupId', label: '分组 ID' },
            { key: 'permCode', label: 'Code', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
            { key: 'permName', label: '名称' },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '移除', cls: 'btn-ghost btn-sm', onClick: () => removePerm(groupId, row) },
          ],
        });
        listEl.querySelectorAll('[data-row]').forEach((btn) => {
          btn.addEventListener('click', () => { const row = JSON.parse(btn.dataset.row); removePerm(groupId, row); });
        });
      } catch (err) { listEl.innerHTML = errorHtml(err.message || '查询失败'); }
    }

    function showAddForm() {
      const groupId = el.querySelector('#apg-group-id')?.value.trim();
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">为分组 ${esc(groupId)} 分配权限</h2><button class="btn btn-sm btn-ghost" id="apg-form-close">关闭</button></div>
          <form id="apg-add-form">
            <div class="field"><label class="label" for="apg-perm-id">权限 ID (permId)</label><input class="input" id="apg-perm-id" type="number" min="1" required /></div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">分配</button><span class="form-msg" id="apg-add-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      formArea.querySelector('#apg-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#apg-add-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#apg-add-msg');
        const permId = Number(formArea.querySelector('#apg-perm-id')?.value);
        if (!permId || !groupId) { showFormMsg(msgEl, '请填写完整', false); return; }
        try {
          const r = await apiRequest('POST', '/api/v1/admin/group-permissions', { body: { groupId: Number(groupId), permId } });
          if (r.data?.code === 0) { showToast('权限已分配', 'success'); formArea.innerHTML = ''; loadPerms(); }
          else showFormMsg(msgEl, r.data?.message || '分配失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    async function removePerm(groupId, row) {
      const ok = await confirmDialog('移除权限', `确定移除分组 ${groupId} 的权限 "${esc(row.permCode)}"？`);
      if (!ok) return;
      try {
        const r = await apiRequest('DELETE', '/api/v1/admin/group-permissions', { body: { id: row.id } });
        if (r.data?.code === 0) { showToast('权限已移除', 'success'); loadPerms(); }
        else showToast(r.data?.message || '移除失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }

  // ── 3. User Permissions ──
  function renderUserPerms(el) {
    el.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap;">
          <input class="input" type="number" id="apu-user-id" placeholder="用户 ID（必填）" min="1" style="width:140px;" />
          <select class="input" id="apu-status" style="width:120px;">
            <option value="">全部状态</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="PENDING">PENDING</option>
            <option value="REJECTED">REJECTED</option>
          </select>
          <button class="btn btn-sm" id="apu-search">查询</button>
          <button class="btn btn-sm btn-ghost" id="apu-add-btn">+ 分配权限</button>
        </div>
        <div id="apu-list"><p class="text-muted">请输入用户 ID 后查询。</p></div>
      </div>
    `;

    el.querySelector('#apu-search')?.addEventListener('click', loadPerms);
    el.querySelector('#apu-add-btn')?.addEventListener('click', showAddForm);

    async function loadPerms() {
      const listEl = el.querySelector('#apu-list');
      const userId = el.querySelector('#apu-user-id')?.value.trim();
      const status = el.querySelector('#apu-status')?.value || '';
      if (!userId) { listEl.innerHTML = '<p class="text-muted">请输入用户 ID。</p>'; return; }

      listEl.innerHTML = loadingHtml();
      try {
        const q = { userId }; if (status) q.status = status;
        const res = await apiRequest('GET', '/api/v1/admin/user-permissions', { query: q });
        const data = res.data?.code === 0 ? res.data.data : null;
        const list = Array.isArray(data?.list) ? data.list : Array.isArray(data) ? data : [];
        if (!list.length) { listEl.innerHTML = '<p class="text-muted">该用户暂无直接权限。</p>'; return; }

        listEl.innerHTML = renderTableHtml({
          columns: [
            { key: 'id', label: '关联 ID' },
            { key: 'permCode', label: 'Code', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
            { key: 'permName', label: '名称' },
            { key: 'status', label: '状态', fmt: (v) => statusBadgeHtml(v) },
          ],
          rows: list,
          rowActions: (row) => {
            const actions = [{ label: '移除', cls: 'btn-ghost btn-sm', onClick: () => removePerm(userId, row) }];
            if (row.status === 'PENDING') {
              actions.push({ label: '批准', cls: 'btn-ghost btn-sm', onClick: () => approvePerm(row) });
              actions.push({ label: '拒绝', cls: 'btn-ghost btn-sm', onClick: () => rejectPerm(row) });
            }
            return actions;
          },
        });
        listEl.querySelectorAll('[data-row]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const row = JSON.parse(btn.dataset.row);
            const idx = Number(btn.dataset.action);
            if (idx === 0) removePerm(userId, row);
            else if (idx === 1) approvePerm(row);
            else if (idx === 2) rejectPerm(row);
          });
        });
      } catch (err) { listEl.innerHTML = errorHtml(err.message || '查询失败'); }
    }

    function showAddForm() {
      const userId = el.querySelector('#apu-user-id')?.value.trim();
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">为用户 ${esc(userId)} 分配权限</h2><button class="btn btn-sm btn-ghost" id="apu-form-close">关闭</button></div>
          <form id="apu-add-form">
            <div class="field"><label class="label" for="apu-perm-id">权限 ID (permId)</label><input class="input" id="apu-perm-id" type="number" min="1" required /></div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">分配</button><span class="form-msg" id="apu-add-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      formArea.querySelector('#apu-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#apu-add-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#apu-add-msg');
        const permId = Number(formArea.querySelector('#apu-perm-id')?.value);
        if (!permId || !userId) { showFormMsg(msgEl, '请填写完整', false); return; }
        try {
          const r = await apiRequest('POST', '/api/v1/admin/user-permissions', { body: { userId: Number(userId), permId } });
          if (r.data?.code === 0) { showToast('权限已分配', 'success'); formArea.innerHTML = ''; loadPerms(); }
          else showFormMsg(msgEl, r.data?.message || '分配失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    async function removePerm(userId, row) {
      const ok = await confirmDialog('移除权限', `确定移除用户 ${userId} 的权限 "${esc(row.permCode)}"？`);
      if (!ok) return;
      try {
        const r = await apiRequest('DELETE', '/api/v1/admin/user-permissions', { body: { id: row.id } });
        if (r.data?.code === 0) { showToast('权限已移除', 'success'); loadPerms(); }
        else showToast(r.data?.message || '移除失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }

    async function approvePerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/user-permissions/${row.id}/approve`, { body: {} });
        if (r.data?.code === 0) { showToast('申请已批准', 'success'); loadPerms(); }
        else showToast(r.data?.message || '批准失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }

    async function rejectPerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/user-permissions/${row.id}/reject`, { body: {} });
        if (r.data?.code === 0) { showToast('申请已拒绝', 'success'); loadPerms(); }
        else showToast(r.data?.message || '拒绝失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }

  // ── 4. Approvals ──
  function renderApprovals(el) {
    el.innerHTML = `
      <div id="appv-user-section">
        <div class="card">
          <h2 class="card-title" style="margin-bottom:12px;">用户权限审批</h2>
          <p class="text-muted" style="margin-bottom:12px;">所有 PENDING 状态的用户权限申请。</p>
          <div id="appv-user-list">${loadingHtml()}</div>
        </div>
      </div>
      <div id="appv-group-section">
        <div class="card">
          <h2 class="card-title" style="margin-bottom:12px;">分组权限审批</h2>
          <p class="text-muted" style="margin-bottom:12px;">所有 PENDING 状态的分组权限申请。</p>
          <div id="appv-group-list">${loadingHtml()}</div>
        </div>
      </div>
    `;

    loadApprovals();

    async function loadApprovals() {
      try {
        const res = await apiRequest('GET', '/api/v1/admin/applications');
        const data = res.data?.code === 0 ? res.data.data : null;
        const allList = data?.list || [];

        // Split into user and group applications
        const userApps = allList.filter((a) => a.status === 'PENDING' && !a.groupId);
        const groupApps = allList.filter((a) => a.status === 'PENDING' && a.groupId);

        // Render user applications
        const userListEl = el.querySelector('#appv-user-list');
        if (!userApps.length) {
          userListEl.innerHTML = '<p class="text-muted">暂无待审批的用户权限申请。</p>';
        } else {
          userListEl.innerHTML = renderTableHtml({
            columns: [
              { key: 'id', label: '申请 ID' },
              { key: 'userId', label: '用户 ID', fmt: (v) => esc(v || '—') },
              { key: 'permCode', label: '权限', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
              { key: 'permName', label: '名称' },
              { key: 'createdAt', label: '申请时间' },
            ],
            rows: userApps,
            rowActions: (row) => [
              { label: '批准', cls: 'btn-ghost btn-sm', onClick: () => approveUserPerm(row) },
              { label: '拒绝', cls: 'btn-ghost btn-sm', onClick: () => rejectUserPerm(row) },
            ],
          });
          bindApprovalActions(userListEl, 'user');
        }

        // Render group applications
        const groupListEl = el.querySelector('#appv-group-list');
        if (!groupApps.length) {
          groupListEl.innerHTML = '<p class="text-muted">暂无待审批的分组权限申请。</p>';
        } else {
          groupListEl.innerHTML = renderTableHtml({
            columns: [
              { key: 'id', label: '申请 ID' },
              { key: 'groupId', label: '分组 ID', fmt: (v) => esc(v || '—') },
              { key: 'permCode', label: '权限', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
              { key: 'permName', label: '名称' },
              { key: 'createdAt', label: '申请时间' },
            ],
            rows: groupApps,
            rowActions: (row) => [
              { label: '批准', cls: 'btn-ghost btn-sm', onClick: () => approveGroupPerm(row) },
              { label: '拒绝', cls: 'btn-ghost btn-sm', onClick: () => rejectGroupPerm(row) },
            ],
          });
          bindApprovalActions(groupListEl, 'group');
        }
      } catch (err) {
        el.querySelector('#appv-user-list').innerHTML = errorHtml(err.message || '加载失败');
      }
    }

    function bindApprovalActions(root, type) {
      root.querySelectorAll('[data-row]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const row = JSON.parse(btn.dataset.row);
          if (Number(btn.dataset.action) === 0) {
            type === 'group' ? approveGroupPerm(row) : approveUserPerm(row);
          } else {
            type === 'group' ? rejectGroupPerm(row) : rejectUserPerm(row);
          }
        });
      });
    }

    async function approveUserPerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/user-permissions/${row.id}/approve`, { body: {} });
        if (r.data?.code === 0) { showToast('用户权限已批准', 'success'); loadApprovals(); }
        else showToast(r.data?.message || '批准失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }

    async function rejectUserPerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/user-permissions/${row.id}/reject`, { body: {} });
        if (r.data?.code === 0) { showToast('用户权限已拒绝', 'success'); loadApprovals(); }
        else showToast(r.data?.message || '拒绝失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }

    async function approveGroupPerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/group-permissions/${row.id}/approve`, { body: {} });
        if (r.data?.code === 0) { showToast('分组权限已批准', 'success'); loadApprovals(); }
        else showToast(r.data?.message || '批准失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }

    async function rejectGroupPerm(row) {
      try {
        const r = await apiRequest('POST', `/api/v1/admin/group-permissions/${row.id}/reject`, { body: {} });
        if (r.data?.code === 0) { showToast('分组权限已拒绝', 'success'); loadApprovals(); }
        else showToast(r.data?.message || '拒绝失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }
}
