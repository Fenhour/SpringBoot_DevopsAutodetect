/**
 * Admin Users page — manage users (admin only).
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, showFormMsg, confirmDialog, statusBadgeHtml, badgeHtml, renderExtAttrsEditorHtml, bindExtAttrsEditor, collectExtAttrs } from '../components/ui.js';

export function renderAdminUsersPage(container) {
  if (!session.isAdmin) {
    container.innerHTML = `<div class="page-empty"><div class="page-empty-icon">🔒</div><h2>需要管理员权限</h2><p>用户管理仅限管理员访问。</p></div>`;
    return;
  }

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">用户管理</h1>
        <p class="page-subtitle">创建、查询、修改和删除用户</p>
      </div>
      <button class="btn btn-sm" id="admin-user-create-btn">+ 新增用户</button>
    </div>
    <div id="admin-user-content">${loadingHtml()}</div>
    <div id="admin-user-form-area"></div>
    <div id="admin-user-detail-area"></div>
  `;

  let page = 1;
  const size = 10;
  const contentEl = container.querySelector('#admin-user-content');
  const formArea = container.querySelector('#admin-user-form-area');
  const detailArea = container.querySelector('#admin-user-detail-area');

  renderListPanel();

  container.querySelector('#admin-user-create-btn')?.addEventListener('click', () => showCreateForm());

  function renderListPanel() {
    contentEl.innerHTML = `
      <div class="card">
        <div class="search-bar">
          <input class="input search-input" type="search" id="admin-user-keyword" placeholder="搜索 displayName / email…" />
          <select class="input search-select" id="admin-user-status">
            <option value="">全部状态</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="LOCKED">LOCKED</option>
            <option value="DEREGISTERED">DEREGISTERED</option>
            <option value="INACTIVE">INACTIVE</option>
            <option value="RISKY">RISKY</option>
            <option value="EXPIRED">EXPIRED</option>
          </select>
          <button class="btn btn-sm" id="admin-user-search">查询</button>
        </div>
        <div id="admin-user-list">${loadingHtml()}</div>
      </div>
    `;

    contentEl.querySelector('#admin-user-search')?.addEventListener('click', () => { page = 1; loadList(); });
    contentEl.querySelector('#admin-user-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadList(); } });
    loadList();
  }

  async function loadList() {
    const listEl = contentEl.querySelector('#admin-user-list');
    if (!listEl) return;
    listEl.innerHTML = loadingHtml();

    const keyword = contentEl.querySelector('#admin-user-keyword')?.value.trim() || '';
    const status = contentEl.querySelector('#admin-user-status')?.value || '';
    const query = { page, size };
    if (keyword) query.keyword = keyword;
    if (status) query.status = status;

    try {
      const res = await apiRequest('GET', '/api/v1/admin/users', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) { listEl.innerHTML = '<p class="text-muted">无匹配用户。</p>'; return; }

      listEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'userId', label: 'ID' },
            { key: 'displayName', label: '显示名', fmt: (v) => esc(v || '—') },
            { key: 'sex', label: '性别', fmt: (v) => v === 1 ? '男' : v === 2 ? '女' : '—' },
            { key: 'status', label: '状态', fmt: (v) => statusBadgeHtml(v) },
            { key: 'lastLoginAt', label: '最后登录', fmt: (v) => formatDateTime(v) },
            { key: 'createdAt', label: '注册时间', fmt: (v) => formatDateTime(v) },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '编辑', cls: 'btn-ghost btn-sm', onClick: () => showEditForm(row) },
            { label: '分组', cls: 'btn-ghost btn-sm', onClick: () => showUserGroups(row) },
            { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteUser(row) },
          ],
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'au' })}
      `;

      bindPagination(listEl, 'au', page, totalPages, (p) => { page = p; loadList(); });

      listEl.querySelectorAll('[data-row]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const row = JSON.parse(btn.dataset.row);
          const idx = Number(btn.dataset.action);
          if (idx === 0) showEditForm(row);
          else if (idx === 1) showUserGroups(row);
          else deleteUser(row);
        });
      });
    } catch (err) {
      listEl.innerHTML = errorHtml(err.message || '查询失败');
    }
  }

  function showCreateForm() {
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">新增用户</h2>
          <button class="btn btn-sm btn-ghost" id="admin-user-form-close">关闭</button>
        </div>
        <form id="admin-user-create-form">
          <div class="field"><label class="label" for="au-cr-type">凭据类型</label>
            <select class="input" id="au-cr-type">
              <option value="EMAIL">EMAIL</option>
              <option value="USERNAME">USERNAME</option>
              <option value="PHONE">PHONE</option>
            </select>
          </div>
          <div class="field"><label class="label" for="au-cr-value">凭据值</label><input class="input" id="au-cr-value" type="text" required /></div>
          <div class="field"><label class="label" for="au-cr-pwd">密码（≥6位）</label><input class="input" id="au-cr-pwd" type="password" minlength="6" /></div>
          <div class="field"><label class="label" for="au-cr-name">显示名（可选）</label><input class="input" id="au-cr-name" type="text" /></div>
          <div class="field">
            <label class="label">扩展属性</label>
            ${renderExtAttrsEditorHtml(null, [], 'au-cr-ext')}
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">创建</button>
            <span class="form-msg" id="au-cr-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    bindExtAttrsEditor(formArea, 'au-cr-ext');

    formArea.querySelector('#admin-user-form-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });
    formArea.querySelector('#admin-user-create-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#au-cr-msg');
      const credentialType = formArea.querySelector('#au-cr-type')?.value;
      const credential = formArea.querySelector('#au-cr-value')?.value.trim();
      const password = formArea.querySelector('#au-cr-pwd')?.value;
      const displayName = formArea.querySelector('#au-cr-name')?.value.trim();
      const extAttributes = collectExtAttrs(formArea, 'au-cr-ext');

      if (!credential) { showFormMsg(msgEl, '请填写凭据值', false); return; }
      if (!password || password.length < 6) { showFormMsg(msgEl, '密码至少 6 位', false); return; }

      try {
        const body = { credentialType, credential, password };
        if (displayName) body.displayName = displayName;
        if (extAttributes) body.extAttributes = extAttributes;
        const r = await apiRequest('POST', '/api/v1/admin/users', { body });
        if (r.data?.code === 0) {
          showToast('用户创建成功', 'success');
          formArea.innerHTML = '';
          loadList();
        } else {
          showFormMsg(msgEl, r.data?.message || '创建失败', false);
        }
      } catch (err) {
        showFormMsg(msgEl, err.message || '请求失败', false);
      }
    });
  }

  function showEditForm(user) {
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">修改用户 · ID: ${esc(user.userId)}</h2>
          <button class="btn btn-sm btn-ghost" id="admin-user-form-close">关闭</button>
        </div>
        <form id="admin-user-edit-form">
          <div class="field"><label class="label" for="au-ed-name">显示名</label><input class="input" id="au-ed-name" type="text" value="${escAttr(user.displayName || '')}" /></div>
          <div class="field"><label class="label" for="au-ed-status">状态</label>
            <select class="input" id="au-ed-status">
              <option value="ACTIVE"${user.status === 'ACTIVE' ? ' selected' : ''}>ACTIVE</option>
              <option value="LOCKED"${user.status === 'LOCKED' ? ' selected' : ''}>LOCKED</option>
              <option value="INACTIVE"${user.status === 'INACTIVE' ? ' selected' : ''}>INACTIVE</option>
              <option value="RISKY"${user.status === 'RISKY' ? ' selected' : ''}>RISKY</option>
              <option value="EXPIRED"${user.status === 'EXPIRED' ? ' selected' : ''}>EXPIRED</option>
            </select>
          </div>
          <div class="field"><label class="label" for="au-ed-sex">性别</label>
            <select class="input" id="au-ed-sex">
              <option value="0"${user.sex === 0 || !user.sex ? ' selected' : ''}>未设置</option>
              <option value="1"${user.sex === 1 ? ' selected' : ''}>男</option>
              <option value="2"${user.sex === 2 ? ' selected' : ''}>女</option>
            </select>
          </div>
          <div class="field">
            <label class="label">扩展属性</label>
            ${renderExtAttrsEditorHtml(user.extAttributes, ['avatarUrl', 'oauthProvider'], 'au-ed-ext')}
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">保存</button>
            <span class="form-msg" id="au-ed-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    bindExtAttrsEditor(formArea, 'au-ed-ext');

    formArea.querySelector('#admin-user-form-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });
    formArea.querySelector('#admin-user-edit-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#au-ed-msg');
      const extAttributes = collectExtAttrs(formArea, 'au-ed-ext');
      const body = {
        userId: user.userId,
        displayName: formArea.querySelector('#au-ed-name')?.value.trim() || undefined,
        status: formArea.querySelector('#au-ed-status')?.value,
        sex: Number(formArea.querySelector('#au-ed-sex')?.value ?? 0),
      };
      if (extAttributes) body.extAttributes = extAttributes;
      try {
        const r = await apiRequest('PATCH', '/api/v1/admin/users', { body });
        if (r.data?.code === 0) {
          showToast('用户已更新', 'success');
          formArea.innerHTML = '';
          loadList();
        } else {
          showFormMsg(msgEl, r.data?.message || '更新失败', false);
        }
      } catch (err) {
        showFormMsg(msgEl, err.message || '请求失败', false);
      }
    });
  }

  async function showUserGroups(user) {
    detailArea.innerHTML = loadingHtml('加载用户分组…');
    formArea.innerHTML = '';

    try {
      const res = await apiRequest('GET', `/api/v1/admin/users/{userId}/groups`, { pathParams: { userId: String(user.userId) } });
      const data = res.data?.code === 0 ? res.data.data : null;
      const groups = data?.list || data?.groups || [];

      detailArea.innerHTML = `
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">用户分组 · ${esc(user.displayName || user.userId)}</h2>
            <button class="btn btn-sm btn-ghost" id="au-groups-close">关闭</button>
          </div>
          ${groups.length ? `
            <div class="table-wrap">
              <table class="table">
                <thead><tr><th>组 ID</th><th>名称</th><th>描述</th><th>Admin</th></tr></thead>
                <tbody>
                  ${groups.map((g) => `
                    <tr>
                      <td>${esc(g.groupId)}</td>
                      <td>${esc(g.name)}</td>
                      <td>${esc(g.description || '—')}</td>
                      <td>${g.isAdmin ? badgeHtml('admin', 'badge-warning') : '—'}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
          ` : '<p class="text-muted">该用户不属于任何分组。</p>'}
        </div>
      `;

      detailArea.querySelector('#au-groups-close')?.addEventListener('click', () => { detailArea.innerHTML = ''; });
    } catch (err) {
      detailArea.innerHTML = errorHtml(err.message || '查询失败');
    }
  }

  async function deleteUser(user) {
    const ok = await confirmDialog('删除用户', `确定删除用户 ${esc(user.displayName || user.userId)}？此操作为软删除。`);
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', '/api/v1/admin/users', { body: { userId: user.userId } });
      if (r.data?.code === 0) {
        showToast('用户已删除', 'success');
        loadList();
      } else {
        showToast(r.data?.message || '删除失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }
}
