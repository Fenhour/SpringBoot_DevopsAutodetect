/**
 * Variables page — browse, create, edit, delete template variables.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, showFormMsg, confirmDialog, statusBadgeHtml, badgeHtml } from '../components/ui.js';

const VAR_TYPES = ['STRING', 'NUMBER', 'BOOLEAN', 'JSON', 'ARRAY'];
const VAR_SCOPES = ['GLOBAL', 'TEMPLATE'];

export function renderVariablesPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">变量管理</h1>
        <p class="page-subtitle">管理消息模板中可用的变量定义</p>
      </div>
      <button class="btn btn-sm" id="var-create-btn">+ 创建变量</button>
    </div>
    <div id="var-content">${loadingHtml('加载变量…')}</div>
    <div id="var-form-area"></div>
  `;

  let page = 1;
  const size = 10;
  const contentEl = container.querySelector('#var-content');
  const formArea = container.querySelector('#var-form-area');

  container.querySelector('#var-create-btn')?.addEventListener('click', () => showCreateForm());

  renderListPanel();

  function renderListPanel() {
    contentEl.innerHTML = `
      <div class="card">
        <div class="search-bar">
          <input class="input search-input" type="search" id="var-keyword" placeholder="搜索 varKey / 名称…" />
          <select class="input search-select" id="var-type-filter">
            <option value="">全部类型</option>
            ${VAR_TYPES.map((t) => `<option value="${t}">${t}</option>`).join('')}
          </select>
          <button class="btn btn-sm" id="var-search-btn">查询</button>
        </div>
        <div id="var-list">${loadingHtml()}</div>
      </div>
    `;

    contentEl.querySelector('#var-search-btn')?.addEventListener('click', () => { page = 1; loadList(); });
    contentEl.querySelector('#var-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadList(); } });
    loadList();
  }

  async function loadList() {
    const listEl = contentEl.querySelector('#var-list');
    if (!listEl) return;
    listEl.innerHTML = loadingHtml();

    const keyword = contentEl.querySelector('#var-keyword')?.value.trim() || '';
    const type = contentEl.querySelector('#var-type-filter')?.value || '';
    const query = { page, size };
    if (keyword) query.keyword = keyword;
    if (type) query.type = type;

    try {
      const res = await apiRequest('GET', '/api/v1/variables', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '无法加载变量'); return; }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        listEl.innerHTML = '<p class="text-muted">暂无变量，点击右上角"创建变量"新建。创建后可在模板中使用 <code>${变量名}</code> 引用。</p>';
        return;
      }

      listEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'varKey', label: 'Key', fmt: (v) => `<code class="perm-code">${esc(v)}</code>` },
            { key: 'name', label: '名称' },
            { key: 'type', label: '类型', fmt: (v) => `<span class="badge badge-accent">${esc(v || 'STRING')}</span>` },
            { key: 'required', label: '必填', fmt: (v) => v ? badgeHtml('是', 'badge-warning') : badgeHtml('否', 'badge-muted') },
            { key: 'defaultValue', label: '默认值', fmt: (v) => esc(v || '—') },
            { key: 'scope', label: '作用域', fmt: (v) => `<span class="badge badge-info">${esc(v || 'GLOBAL')}</span>` },
            { key: 'status', label: '状态', fmt: (v) => statusBadgeHtml(v || 'ACTIVE') },
            { key: 'createdAt', label: '创建时间', fmt: (v) => formatDateTime(v) },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '编辑', cls: 'btn-ghost btn-sm', onClick: () => showEditForm(row) },
            { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteVariable(row) },
          ],
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'var' })}
      `;

      bindPagination(listEl, 'var', page, totalPages, (p) => { page = p; loadList(); });
      bindActions(listEl);
    } catch (err) {
      listEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }

  function bindActions(root) {
    root.querySelectorAll('[data-row]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const row = JSON.parse(btn.dataset.row);
        const idx = Number(btn.dataset.action);
        if (idx === 0) showEditForm(row);
        else deleteVariable(row);
      });
    });
  }

  function showCreateForm() {
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">创建变量</h2>
          <button class="btn btn-sm btn-ghost" id="var-form-close">关闭</button>
        </div>
        <form id="var-create-form">
          <div class="field">
            <label class="label" for="var-cr-key">变量 Key *</label>
            <input class="input" id="var-cr-key" type="text" placeholder="例：username" required pattern="[a-zA-Z_][a-zA-Z0-9_]*" />
            <span style="font-size:11px;color:var(--text-dim);">只能包含字母、数字、下划线，以字母或下划线开头。在模板中使用 <code>\${username}</code> 引用。</span>
          </div>
          <div class="field">
            <label class="label" for="var-cr-name">显示名称 *</label>
            <input class="input" id="var-cr-name" type="text" placeholder="例：用户姓名" required />
          </div>
          <div class="field">
            <label class="label" for="var-cr-type">类型</label>
            <select class="input" id="var-cr-type">
              ${VAR_TYPES.map((t) => `<option value="${t}">${t}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="label" style="display:flex;align-items:center;gap:8px;">
              <input type="checkbox" id="var-cr-required" style="width:auto;" /> 必填
            </label>
          </div>
          <div class="field">
            <label class="label" for="var-cr-default">默认值（可选）</label>
            <input class="input" id="var-cr-default" type="text" placeholder="未填写时使用的默认值" />
          </div>
          <div class="field">
            <label class="label" for="var-cr-scope">作用域</label>
            <select class="input" id="var-cr-scope">
              ${VAR_SCOPES.map((s) => `<option value="${s}">${s}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="label" for="var-cr-desc">描述（可选）</label>
            <input class="input" id="var-cr-desc" type="text" placeholder="变量的用途说明" />
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">创建</button>
            <span class="form-msg" id="var-cr-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    formArea.querySelector('#var-form-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });
    formArea.querySelector('#var-create-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#var-cr-msg');
      const varKey = formArea.querySelector('#var-cr-key')?.value.trim();
      const name = formArea.querySelector('#var-cr-name')?.value.trim();
      const type = formArea.querySelector('#var-cr-type')?.value;
      const required = formArea.querySelector('#var-cr-required')?.checked;
      const defaultValue = formArea.querySelector('#var-cr-default')?.value.trim();
      const scope = formArea.querySelector('#var-cr-scope')?.value;
      const description = formArea.querySelector('#var-cr-desc')?.value.trim();

      if (!varKey) { showFormMsg(msgEl, '请填写变量 Key', false); return; }
      if (!name) { showFormMsg(msgEl, '请填写显示名称', false); return; }

      try {
        const body = { varKey, name, type: type || 'STRING', required: required ? 1 : 0, scope: scope || 'GLOBAL' };
        if (defaultValue) body.defaultValue = defaultValue;
        if (description) body.description = description;
        const r = await apiRequest('POST', '/api/v1/variables', { body });
        if (r.data?.code === 0) {
          showToast('变量创建成功', 'success');
          formArea.innerHTML = '';
          page = 1; loadList();
        } else {
          showFormMsg(msgEl, r.data?.message || '创建失败', false);
        }
      } catch (err) {
        showFormMsg(msgEl, err.message || '请求失败', false);
      }
    });
  }

  function showEditForm(row) {
    const varId = row.variableId ?? row.id;
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">编辑变量 · <code class="perm-code">${esc(row.varKey)}</code></h2>
          <button class="btn btn-sm btn-ghost" id="var-form-close">关闭</button>
        </div>
        <form id="var-edit-form">
          <div class="field">
            <label class="label" for="var-ed-name">显示名称</label>
            <input class="input" id="var-ed-name" type="text" value="${escAttr(row.name || '')}" required />
          </div>
          <div class="field">
            <label class="label" for="var-ed-type">类型</label>
            <select class="input" id="var-ed-type">
              ${VAR_TYPES.map((t) => `<option value="${t}"${(row.type || 'STRING') === t ? ' selected' : ''}>${t}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="label" style="display:flex;align-items:center;gap:8px;">
              <input type="checkbox" id="var-ed-required" style="width:auto;"${row.required ? ' checked' : ''} /> 必填
            </label>
          </div>
          <div class="field">
            <label class="label" for="var-ed-default">默认值（可选）</label>
            <input class="input" id="var-ed-default" type="text" value="${escAttr(row.defaultValue || '')}" placeholder="未填写时使用的默认值" />
          </div>
          <div class="field">
            <label class="label" for="var-ed-scope">作用域</label>
            <select class="input" id="var-ed-scope">
              ${VAR_SCOPES.map((s) => `<option value="${s}"${(row.scope || 'GLOBAL') === s ? ' selected' : ''}>${s}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="label" for="var-ed-desc">描述（可选）</label>
            <input class="input" id="var-ed-desc" type="text" value="${escAttr(row.description || '')}" placeholder="变量的用途说明" />
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">保存</button>
            <span class="form-msg" id="var-ed-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    formArea.querySelector('#var-form-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });
    formArea.querySelector('#var-edit-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#var-ed-msg');
      const name = formArea.querySelector('#var-ed-name')?.value.trim();
      const type = formArea.querySelector('#var-ed-type')?.value;
      const required = formArea.querySelector('#var-ed-required')?.checked;
      const defaultValue = formArea.querySelector('#var-ed-default')?.value.trim();
      const scope = formArea.querySelector('#var-ed-scope')?.value;
      const description = formArea.querySelector('#var-ed-desc')?.value.trim();

      if (!name) { showFormMsg(msgEl, '请填写显示名称', false); return; }

      try {
        const body = { name, type: type || 'STRING', required: required ? 1 : 0, scope: scope || 'GLOBAL' };
        if (defaultValue) body.defaultValue = defaultValue;
        if (description) body.description = description;
        const r = await apiRequest('PUT', `/api/v1/variables/${varId}`, { pathParams: { variableId: String(varId) }, body });
        if (r.data?.code === 0) {
          showToast('变量已更新', 'success');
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

  async function deleteVariable(row) {
    const varId = row.variableId ?? row.id;
    const ok = await confirmDialog('删除变量', `确定删除变量 "${esc(row.varKey)}"？请注意：模板中引用了此变量的占位符将无法被系统识别。`);
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', `/api/v1/variables/${varId}`, { pathParams: { variableId: String(varId) } });
      if (r.data?.code === 0) {
        showToast('变量已删除', 'success');
        loadList();
      } else {
        showToast(r.data?.message || '删除失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }
}
