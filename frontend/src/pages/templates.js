/**
 * Templates page — browse, create, update status, delete templates.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, showFormMsg, confirmDialog, statusBadgeHtml } from '../components/ui.js';

const CHANNELS = [
  { value: '', label: '全部渠道' },
  { value: 'EMAIL', label: 'EMAIL' },
  { value: 'IN_APP', label: 'IN_APP' },
  { value: 'TENCENT_SMS', label: 'TENCENT_SMS' },
];

const TPL_STATUSES = ['DRAFT', 'ACTIVE', 'DISABLED'];

export function renderTemplatesPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">模板管理</h1>
        <p class="page-subtitle">创建、查看和管理消息模板</p>
      </div>
      <button class="btn btn-sm" id="tpl-create-btn">+ 创建模板</button>
    </div>
    <div id="tpl-content">${loadingHtml('加载模板…')}</div>
    <div id="tpl-detail" style="display:none;"></div>
  `;

  let page = 1;
  const size = 10;
  const contentEl = container.querySelector('#tpl-content');

  // Search bar
  contentEl.innerHTML = `
    <div class="card">
      <div class="search-bar">
        <input class="input search-input" type="search" id="tpl-keyword" placeholder="搜索模板名称…" />
        <select class="input search-select" id="tpl-channel">
          ${CHANNELS.map((c) => `<option value="${c.value}">${c.label}</option>`).join('')}
        </select>
        <select class="input search-select" id="tpl-status">
          <option value="">全部状态</option>
          ${TPL_STATUSES.map((s) => `<option value="${s}">${s}</option>`).join('')}
        </select>
        <button class="btn btn-sm" id="tpl-search-btn">查询</button>
      </div>
      <div id="tpl-list">${loadingHtml()}</div>
    </div>
  `;

  const listEl = container.querySelector('#tpl-list');
  loadList();

  container.querySelector('#tpl-search-btn')?.addEventListener('click', () => { page = 1; loadList(); });
  container.querySelector('#tpl-keyword')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { page = 1; loadList(); } });

  container.querySelector('#tpl-create-btn')?.addEventListener('click', () => showCreateForm(container));

  async function loadList() {
    listEl.innerHTML = loadingHtml();
    const keyword = container.querySelector('#tpl-keyword')?.value.trim() || '';
    const channelType = container.querySelector('#tpl-channel')?.value || '';
    const status = container.querySelector('#tpl-status')?.value || '';
    const query = { page, size };
    if (keyword) query.keyword = keyword;
    if (channelType) query.channelType = channelType;
    if (status) query.status = status;

    try {
      const res = await apiRequest('GET', '/api/v1/templates', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { listEl.innerHTML = errorHtml(res.data?.message || '无法加载模板'); return; }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        listEl.innerHTML = '<p class="text-muted">暂无模板，点击右上角"创建模板"新建。</p>';
        return;
      }

      listEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'templateId', label: 'ID', fmt: (v) => esc(v) },
            { key: 'name', label: '名称' },
            { key: 'channelType', label: '渠道', fmt: (v) => `<span class="badge badge-accent">${esc(v)}</span>` },
            { key: 'status', label: '状态', fmt: (v) => statusBadgeHtml(v) },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '详情', cls: 'btn-ghost btn-sm', onClick: () => showDetail(container, row) },
            { label: '切换状态', cls: 'btn-ghost btn-sm', onClick: () => changeStatus(container, row) },
            { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteTemplate(row) },
          ],
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'tpl' })}
      `;

      bindPagination(listEl, 'tpl', page, totalPages, (p) => { page = p; loadList(); });
      bindTplActions(listEl, container);
    } catch (err) {
      listEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }
}

function bindTplActions(root, container) {
  root.querySelectorAll('[data-row]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const row = JSON.parse(btn.dataset.row);
      const idx = Number(btn.dataset.action);
      if (idx === 0) showDetail(container, row);
      else if (idx === 1) changeStatus(container, row);
      else if (idx === 2) deleteTemplate(row);
    });
  });
}

function showDetail(container, tpl) {
  const detailEl = container.querySelector('#tpl-detail');
  const tplId = tpl.templateId ?? tpl.id;
  const vars = extractVars(tpl.content || '');

  detailEl.style.display = '';
  detailEl.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h2 class="card-title">模板详情 · ${esc(tpl.name)}</h2>
        <button class="btn btn-sm btn-ghost" id="tpl-detail-close">关闭</button>
      </div>
      <dl class="dl" style="margin-bottom:16px;">
        <dt>ID</dt><dd>${esc(tplId)}</dd>
        <dt>渠道</dt><dd><span class="badge badge-accent">${esc(tpl.channelType)}</span></dd>
        <dt>状态</dt><dd>${statusBadgeHtml(tpl.status)}</dd>
      </dl>
      <div style="margin-bottom:12px;">
        <span style="font-size:12px;color:var(--text-dim);">内容</span>
        <pre style="font-size:13px;color:var(--text);background:rgba(0,0,0,0.2);padding:12px;border-radius:6px;white-space:pre-wrap;word-break:break-word;">${esc(tpl.content || '—')}</pre>
      </div>
      ${vars.length ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;"><span style="font-size:12px;color:var(--text-dim);">变量：</span>${vars.map((v) => `<code class="perm-code">\${${esc(v)}}</code>`).join('')}</div>` : ''}
    </div>
  `;

  container.querySelector('#tpl-detail-close')?.addEventListener('click', () => {
    detailEl.style.display = 'none';
  });
}

async function changeStatus(container, tpl) {
  const tplId = tpl.templateId ?? tpl.id;
  const currentStatus = tpl.status;
  const nextStatus = currentStatus === 'ACTIVE' ? 'DISABLED' : 'ACTIVE';

  const ok = await confirmDialog('切换状态', `将模板 "${esc(tpl.name)}" 从 ${currentStatus} 切换为 ${nextStatus}？`);
  if (!ok) return;

  try {
    const r = await apiRequest('PUT', '/api/v1/templates/{id}/status', {
      pathParams: { id: String(tplId) },
      body: { status: nextStatus },
    });
    if (r.data?.code === 0) {
      showToast(`状态已更新为 ${nextStatus}`, 'success');
      // Reload
      container.querySelector('#tpl-search-btn')?.click();
    } else {
      showToast(r.data?.message || '更新失败', 'error');
    }
  } catch (err) {
    showToast(err.message || '请求失败', 'error');
  }
}

async function deleteTemplate(tpl) {
  const tplId = tpl.templateId ?? tpl.id;
  const ok = await confirmDialog('删除模板', `确定删除模板 "${esc(tpl.name)}"？`);
  if (!ok) return;

  try {
    const r = await apiRequest('DELETE', `/api/v1/templates/${tplId}`);
    if (r.data?.code === 0) {
      showToast('模板已删除', 'success');
      document.querySelector('#tpl-search-btn')?.click();
    } else {
      showToast(r.data?.message || '删除失败', 'error');
    }
  } catch (err) {
    showToast(err.message || '请求失败', 'error');
  }
}

function showCreateForm(container) {
  const detailEl = container.querySelector('#tpl-detail');
  detailEl.style.display = '';
  detailEl.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h2 class="card-title">创建模板</h2>
        <button class="btn btn-sm btn-ghost" id="tpl-create-close">关闭</button>
      </div>
      <form id="tpl-create-form">
        <div class="field">
          <label class="label" for="tpl-create-name">模板名称</label>
          <input class="input" id="tpl-create-name" type="text" placeholder="例：welcome_email" required />
        </div>
        <div class="field">
          <label class="label" for="tpl-create-channel">渠道</label>
          <select class="input" id="tpl-create-channel">
            <option value="EMAIL">EMAIL</option>
            <option value="IN_APP">IN_APP</option>
            <option value="TENCENT_SMS">TENCENT_SMS</option>
          </select>
        </div>
        <div class="field">
          <label class="label" for="tpl-create-content">内容</label>
          <textarea class="input" id="tpl-create-content" rows="6" placeholder="消息内容，支持 ${'$'}{变量名} 占位符"></textarea>
        </div>
        <div id="tpl-create-vars-ref" style="margin-bottom:14px;font-size:12px;color:var(--text-muted);">加载可用变量…</div>
        <div style="display:flex;align-items:center;gap:12px;">
          <button type="submit" class="btn btn-sm">创建</button>
          <span class="form-msg" id="tpl-create-msg" style="display:none;"></span>
        </div>
      </form>
    </div>
  `;

  detailEl.querySelector('#tpl-create-close')?.addEventListener('click', () => {
    detailEl.style.display = 'none';
  });

  // Load available variables for reference
  loadVariableRefs(detailEl);

  detailEl.querySelector('#tpl-create-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const msgEl = detailEl.querySelector('#tpl-create-msg');
    const name = detailEl.querySelector('#tpl-create-name')?.value.trim();
    const channelType = detailEl.querySelector('#tpl-create-channel')?.value;
    const content = detailEl.querySelector('#tpl-create-content')?.value.trim();

    if (!name) { showFormMsg(msgEl, '请填写模板名称', false); return; }
    if (!content) { showFormMsg(msgEl, '请填写模板内容', false); return; }

    const body = { name, channelType, content };

    try {
      const r = await apiRequest('POST', '/api/v1/templates', { body });
      if (r.data?.code === 0) {
        showToast('模板创建成功', 'success');
        detailEl.style.display = 'none';
        container.querySelector('#tpl-search-btn')?.click();
      } else {
        showFormMsg(msgEl, r.data?.message || '创建失败', false);
      }
    } catch (err) {
      showFormMsg(msgEl, err.message || '请求失败', false);
    }
  });
}

async function loadVariableRefs(container) {
  const refEl = container.querySelector('#tpl-create-vars-ref');
  if (!refEl) return;
  try {
    const res = await apiRequest('GET', '/api/v1/variables', { query: { page: 1, size: 100 } });
    const data = res.data?.code === 0 ? res.data.data : null;
    const vars = data?.list || [];
    if (!vars.length) {
      refEl.innerHTML = '<span style="color:var(--text-dim);">暂无可用变量，可在"变量管理"中创建</span>';
      return;
    }
    refEl.innerHTML = `
      <span style="color:var(--text-dim);">可用变量（点击复制）：</span>
      <span style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
        ${vars.map((v) => `<code class="perm-code" style="cursor:pointer;" title="${esc(v.description || v.name || '')} — 类型: ${esc(v.type || 'string')}" data-var-key="${escAttr('${' + v.varKey + '}')}">\${${esc(v.varKey)}}</code>`).join('')}
      </span>
    `;
    // Click to copy variable placeholder
    refEl.querySelectorAll('[data-var-key]').forEach((code) => {
      code.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(code.dataset.varKey);
          showToast('已复制: ' + code.dataset.varKey, 'success');
        } catch {
          showToast(code.dataset.varKey, 'info', 3000);
        }
      });
    });
  } catch {
    refEl.innerHTML = '<span style="color:var(--text-dim);">无法加载变量列表</span>';
  }
}

function extractVars(content) {
  const re = /\$\{(\w+)\}/g;
  const vars = new Set();
  let m;
  while ((m = re.exec(content || '')) !== null) vars.add(m[1]);
  return [...vars];
}
