/**
 * Admin Groups page — manage groups and members (admin only).
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, showFormMsg, confirmDialog, badgeHtml, renderExtAttrsEditorHtml, bindExtAttrsEditor, collectExtAttrs } from '../components/ui.js';

const GROUP_TABS = [
  { id: 'groups', label: '分组列表' },
  { id: 'members', label: '组成员' },
];

export function renderAdminGroupsPage(container) {
  if (!session.isAdmin) {
    container.innerHTML = `<div class="page-empty"><div class="page-empty-icon">🔒</div><h2>需要管理员权限</h2><p>分组管理仅限管理员访问。</p></div>`;
    return;
  }

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">分组管理</h1>
        <p class="page-subtitle">管理用户分组及成员分配</p>
      </div>
    </div>
    <div id="admin-group-content">${loadingHtml()}</div>
    <div id="admin-group-form-area"></div>
  `;

  let activeTab = 'groups';
  const contentEl = container.querySelector('#admin-group-content');
  const formArea = container.querySelector('#admin-group-form-area');

  renderTabs();

  function renderTabs() {
    contentEl.innerHTML = `
      <div class="tabs">
        ${GROUP_TABS.map((t) => `<button class="tab${t.id === activeTab ? ' active' : ''}" data-ag-tab="${t.id}">${esc(t.label)}</button>`).join('')}
      </div>
      <div id="ag-sub"></div>
    `;

    contentEl.querySelectorAll('[data-ag-tab]').forEach((btn) => {
      btn.addEventListener('click', () => { activeTab = btn.dataset.agTab; renderTabs(); });
    });

    const subEl = contentEl.querySelector('#ag-sub');
    if (activeTab === 'groups') renderGroups(subEl);
    else renderMembers(subEl);
  }

  // ── Groups ──
  function renderGroups(el) {
    let page = 1; const size = 10;

    el.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;">
          <input class="input search-input" type="search" id="ag-keyword" placeholder="搜索分组名…" />
          <button class="btn btn-sm" id="ag-search">查询</button>
          <button class="btn btn-sm btn-ghost" id="ag-create-btn">+ 创建分组</button>
        </div>
        <div id="ag-list">${loadingHtml()}</div>
      </div>
    `;

    el.querySelector('#ag-search')?.addEventListener('click', () => { page = 1; loadGroups(); });
    el.querySelector('#ag-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadGroups(); } });
    el.querySelector('#ag-create-btn')?.addEventListener('click', showCreateGroupForm);
    loadGroups();

    async function loadGroups() {
      const listEl = el.querySelector('#ag-list');
      listEl.innerHTML = loadingHtml();
      const keyword = el.querySelector('#ag-keyword')?.value.trim() || '';
      const q = { page, size }; if (keyword) q.keyword = keyword;

      try {
        const res = await apiRequest('GET', '/api/v1/admin/groups', { query: q });
        const data = res.data?.code === 0 ? res.data.data : null;
        if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

        const list = data.list || [];
        const total = Number(data.total ?? 0);
        const totalPages = Math.max(1, Math.ceil(total / size));

        if (!list.length) { listEl.innerHTML = '<p class="text-muted">暂无分组。点击"+ 创建分组"新建。</p>'; return; }

        listEl.innerHTML = `
          ${renderTableHtml({
            columns: [
              { key: 'groupId', label: 'ID' },
              { key: 'name', label: '名称' },
              { key: 'description', label: '描述', fmt: (v) => esc(v || '—') },
              { key: 'isAdmin', label: 'Admin 组', fmt: (v) => v ? badgeHtml('是', 'badge-warning') : badgeHtml('否', 'badge-muted') },
              { key: 'creatorUserId', label: '创建者', fmt: (v) => v ? esc(String(v)) : '—' },
              { key: 'createdAt', label: '创建时间', fmt: (v) => formatDateTime(v) },
            ],
            rows: list,
            rowActions: (row) => [
              { label: '编辑', cls: 'btn-ghost btn-sm', onClick: () => showEditGroupForm(row) },
              { label: '权限', cls: 'btn-ghost btn-sm', onClick: () => showGroupPermApplyForm(row) },
              { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteGroup(row) },
            ],
          })}
          ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'ag' })}
        `;
        bindPagination(listEl, 'ag', page, totalPages, (p) => { page = p; loadGroups(); });
        bindGroupActions(listEl);
      } catch (err) { listEl.innerHTML = errorHtml(err.message || '查询失败'); }
    }

    function bindGroupActions(root) {
      root.querySelectorAll('[data-row]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const row = JSON.parse(btn.dataset.row);
          const idx = Number(btn.dataset.action);
          if (idx === 0) showEditGroupForm(row);
          else if (idx === 1) showGroupPermApplyForm(row);
          else deleteGroup(row);
        });
      });
    }

    function showCreateGroupForm() {
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">创建分组</h2><button class="btn btn-sm btn-ghost" id="ag-form-close">关闭</button></div>
          <form id="ag-create-form">
            <div class="field"><label class="label" for="ag-cr-name">名称</label><input class="input" id="ag-cr-name" type="text" required /></div>
            <div class="field"><label class="label" for="ag-cr-desc">描述（可选）</label><input class="input" id="ag-cr-desc" type="text" /></div>
            <div class="field">
              <label class="label">扩展属性</label>
              ${renderExtAttrsEditorHtml(null, [], 'ag-cr-ext')}
            </div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">创建</button><span class="form-msg" id="ag-cr-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      bindExtAttrsEditor(formArea, 'ag-cr-ext');
      formArea.querySelector('#ag-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#ag-create-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#ag-cr-msg');
        const name = formArea.querySelector('#ag-cr-name')?.value.trim();
        const description = formArea.querySelector('#ag-cr-desc')?.value.trim();
        const extAttributes = collectExtAttrs(formArea, 'ag-cr-ext');
        if (!name) { showFormMsg(msgEl, '请填写名称', false); return; }
        try {
          const body = { name, description: description || undefined };
          if (extAttributes) body.extAttributes = extAttributes;
          const r = await apiRequest('POST', '/api/v1/admin/groups', { body });
          if (r.data?.code === 0) { showToast('分组创建成功', 'success'); formArea.innerHTML = ''; loadGroups(); }
          else showFormMsg(msgEl, r.data?.message || '创建失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    function showEditGroupForm(group) {
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">编辑分组 · ${esc(group.name)}</h2><button class="btn btn-sm btn-ghost" id="ag-form-close">关闭</button></div>
          <form id="ag-edit-form">
            <div class="field"><label class="label" for="ag-ed-name">名称</label><input class="input" id="ag-ed-name" type="text" value="${escAttr(group.name || '')}" /></div>
            <div class="field"><label class="label" for="ag-ed-desc">描述</label><input class="input" id="ag-ed-desc" type="text" value="${escAttr(group.description || '')}" /></div>
            <div class="field">
              <label class="label">扩展属性</label>
              ${renderExtAttrsEditorHtml(group.extAttributes, [], 'ag-ed-ext')}
            </div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">保存</button><span class="form-msg" id="ag-ed-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      bindExtAttrsEditor(formArea, 'ag-ed-ext');
      formArea.querySelector('#ag-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#ag-edit-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#ag-ed-msg');
        const extAttributes = collectExtAttrs(formArea, 'ag-ed-ext');
        try {
          const body = {
            groupId: group.groupId,
            name: formArea.querySelector('#ag-ed-name')?.value.trim(),
            description: formArea.querySelector('#ag-ed-desc')?.value.trim(),
          };
          if (extAttributes) body.extAttributes = extAttributes;
          const r = await apiRequest('PATCH', '/api/v1/admin/groups', { body });
          if (r.data?.code === 0) { showToast('分组已更新', 'success'); formArea.innerHTML = ''; loadGroups(); }
          else showFormMsg(msgEl, r.data?.message || '更新失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    async function deleteGroup(group) {
      const ok = await confirmDialog('删除分组', `确定删除分组 "${esc(group.name)}"？关联的成员和权限将级联清理。`);
      if (!ok) return;
      try {
        const r = await apiRequest('DELETE', '/api/v1/admin/groups', { body: { groupId: group.groupId } });
        if (r.data?.code === 0) { showToast('分组已删除', 'success'); loadGroups(); }
        else showToast(r.data?.message || '删除失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }

    function showGroupPermApplyForm(group) {
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">为分组申请权限 · ${esc(group.name)}</h2>
            <button class="btn btn-sm btn-ghost" id="ag-perm-form-close">关闭</button>
          </div>
          <form id="ag-perm-form">
            <div class="field">
              <label class="label" for="ag-perm-id">权限 ID (permId)</label>
              <input class="input" id="ag-perm-id" type="number" min="1" required placeholder="输入要申请的权限 ID" />
            </div>
            <div style="display:flex;align-items:center;gap:12px;">
              <button type="submit" class="btn btn-sm">提交申请</button>
              <span class="form-msg" id="ag-perm-msg" style="display:none;"></span>
            </div>
          </form>
        </div>
      `;
      formArea.querySelector('#ag-perm-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#ag-perm-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#ag-perm-msg');
        const permId = Number(formArea.querySelector('#ag-perm-id')?.value);
        if (!permId) { showFormMsg(msgEl, '请填写权限 ID', false); return; }
        try {
          const r = await apiRequest('POST', `/api/v1/admin/groups/${group.groupId}/permissions/apply`, {
            pathParams: { groupId: String(group.groupId) },
            body: { permId, groupId: group.groupId },
          });
          if (r.data?.code === 0) {
            showToast('权限申请已提交，等待管理员审批', 'success');
            formArea.innerHTML = '';
          } else {
            showFormMsg(msgEl, r.data?.message || '申请失败', false);
          }
        } catch (err) {
          showFormMsg(msgEl, err.message || '请求失败', false);
        }
      });
    }

  // ── Members ──
  function renderMembers(el) {
    let page = 1; const size = 10;

    el.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap;">
          <input class="input" type="number" id="agm-group-id" placeholder="分组 ID（必填）" min="1" style="width:140px;" />
          <input class="input" type="search" id="agm-keyword" placeholder="搜索成员名…" style="width:160px;" />
          <button class="btn btn-sm" id="agm-search">查询成员</button>
          <button class="btn btn-sm btn-ghost" id="agm-add-btn">+ 添加成员</button>
        </div>
        <div id="agm-list"><p class="text-muted">请输入分组 ID 后查询。</p></div>
      </div>
    `;

    el.querySelector('#agm-search')?.addEventListener('click', () => { page = 1; loadMembers(); });
    el.querySelector('#agm-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadMembers(); } });
    el.querySelector('#agm-add-btn')?.addEventListener('click', showAddMemberForm);

    async function loadMembers() {
      const listEl = el.querySelector('#agm-list');
      const groupId = el.querySelector('#agm-group-id')?.value.trim();
      if (!groupId) { listEl.innerHTML = '<p class="text-muted">请输入分组 ID。</p>'; return; }

      listEl.innerHTML = loadingHtml();
      try {
        const res = await apiRequest('GET', '/api/v1/admin/group-users', { query: { groupId, page, size } });
        const data = res.data?.code === 0 ? res.data.data : null;
        if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

        let list = data.list || [];
        const keyword = el.querySelector('#agm-keyword')?.value.trim().toLowerCase();
        if (keyword) {
          list = list.filter((m) =>
            String(m.displayName || '').toLowerCase().includes(keyword) ||
            String(m.userId).includes(keyword)
          );
        }
        const total = list.length;
        const totalPages = Math.max(1, Math.ceil(total / size));

        if (!list.length) { listEl.innerHTML = '<p class="text-muted">该分组暂无匹配成员。</p>'; return; }

        listEl.innerHTML = `
          ${renderTableHtml({
            columns: [
              { key: 'userId', label: '用户 ID' },
              { key: 'displayName', label: '显示名', fmt: (v) => esc(v || '—') },
              { key: 'status', label: '状态' },
            ],
            rows: list,
            rowActions: (row) => [{ label: '移除', cls: 'btn-ghost btn-sm', onClick: () => removeMember(groupId, row) }],
          })}
          ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'agm' })}
        `;
        bindPagination(listEl, 'agm', page, totalPages, (p) => { page = p; loadMembers(); });
        listEl.querySelectorAll('[data-row]').forEach((btn) => {
          btn.addEventListener('click', () => { const row = JSON.parse(btn.dataset.row); removeMember(groupId, row); });
        });
      } catch (err) { listEl.innerHTML = errorHtml(err.message || '查询失败'); }
    }

    function showAddMemberForm() {
      const groupId = el.querySelector('#agm-group-id')?.value.trim();
      formArea.innerHTML = `
        <div class="card">
          <div class="card-header"><h2 class="card-title">添加成员到分组 ${esc(groupId || '')}</h2><button class="btn btn-sm btn-ghost" id="agm-form-close">关闭</button></div>
          <form id="agm-add-form">
            <div class="field"><label class="label" for="agm-user-id">用户 ID</label><input class="input" id="agm-user-id" type="number" min="1" required /></div>
            <div style="display:flex;align-items:center;gap:12px;"><button type="submit" class="btn btn-sm">添加</button><span class="form-msg" id="agm-add-msg" style="display:none;"></span></div>
          </form>
        </div>
      `;
      formArea.querySelector('#agm-form-close').addEventListener('click', () => { formArea.innerHTML = ''; });
      formArea.querySelector('#agm-add-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msgEl = formArea.querySelector('#agm-add-msg');
        const userId = Number(formArea.querySelector('#agm-user-id')?.value);
        if (!userId || !groupId) { showFormMsg(msgEl, '请填写用户 ID 和分组 ID', false); return; }
        try {
          const r = await apiRequest('POST', '/api/v1/admin/group-users', { body: { userId, groupId: Number(groupId) } });
          if (r.data?.code === 0) { showToast('成员添加成功', 'success'); formArea.innerHTML = ''; loadMembers(); }
          else showFormMsg(msgEl, r.data?.message || '添加失败', false);
        } catch (err) { showFormMsg(msgEl, err.message || '请求失败', false); }
      });
    }

    async function removeMember(groupId, row) {
      const ok = await confirmDialog('移除成员', `确定将用户 ${esc(row.displayName || row.userId)} 从分组 ${groupId} 移除？`);
      if (!ok) return;
      try {
        const r = await apiRequest('DELETE', '/api/v1/admin/group-users', { body: { userId: row.userId, groupId: Number(groupId) } });
        if (r.data?.code === 0) { showToast('成员已移除', 'success'); loadMembers(); }
        else showToast(r.data?.message || '移除失败', 'error');
      } catch (err) { showToast(err.message || '请求失败', 'error'); }
    }
  }
}
