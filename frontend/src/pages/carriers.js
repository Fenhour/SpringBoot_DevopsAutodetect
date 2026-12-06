/**
 * Carriers page — manage message carriers (channels).
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, loadingHtml, errorHtml, renderTableHtml, showFormMsg, confirmDialog } from '../components/ui.js';

const CHANNEL_TYPES = [
  { value: '', label: '全部渠道' },
  { value: 'EMAIL', label: 'EMAIL' },
  { value: 'IN_APP', label: 'IN_APP' },
  { value: 'TENCENT_SMS', label: 'TENCENT_SMS' },
];

export function renderCarriersPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">载体管理</h1>
        <p class="page-subtitle">管理消息通道载体（邮件服务器、短信配置等）</p>
      </div>
      <button class="btn btn-sm" id="carrier-create-btn">+ 新增载体</button>
    </div>
    <div id="carrier-content">${loadingHtml('加载载体…')}</div>
    <div id="carrier-form-area"></div>
  `;

  const contentEl = container.querySelector('#carrier-content');
  const formArea = container.querySelector('#carrier-form-area');

  loadList();

  container.querySelector('#carrier-create-btn')?.addEventListener('click', () => showCreateForm());

  async function loadList() {
    contentEl.innerHTML = `
      <div class="card">
        <div class="search-bar">
          <select class="input search-select" id="carrier-channel-filter">
            ${CHANNEL_TYPES.map((c) => `<option value="${c.value}">${c.label}</option>`).join('')}
          </select>
          <button class="btn btn-sm" id="carrier-load-btn">查询</button>
        </div>
        <div id="carrier-list">${loadingHtml()}</div>
      </div>
    `;

    contentEl.querySelector('#carrier-load-btn')?.addEventListener('click', loadList);

    const listEl = contentEl.querySelector('#carrier-list');
    const channelType = contentEl.querySelector('#carrier-channel-filter')?.value || '';
    const query = channelType ? { channelType } : {};

    try {
      const res = await apiRequest('GET', '/api/v1/msg/carriers', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      const list = Array.isArray(data?.list) ? data.list : Array.isArray(data) ? data : data ? [data] : [];

      if (!list.length) {
        listEl.innerHTML = '<p class="text-muted">暂无载体记录。</p>';
        return;
      }

      listEl.innerHTML = renderTableHtml({
        columns: [
          { key: 'carrierId', label: 'ID', fmt: (v) => esc(v) },
          { key: 'name', label: '名称' },
          { key: 'channelType', label: '渠道', fmt: (v) => `<span class="badge badge-accent">${esc(v)}</span>` },
          { key: 'provider', label: 'Provider', fmt: (v) => esc(v || '—') },
          { key: 'enabled', label: '启用', fmt: (v) => v ? '<span class="badge badge-success">是</span>' : '<span class="badge badge-muted">否</span>' },
        ],
        rows: list,
        rowActions: (row) => [
          { label: '详情', cls: 'btn-ghost btn-sm', onClick: () => showDetail(row) },
          { label: '编辑', cls: 'btn-ghost btn-sm', onClick: () => showEditForm(row) },
          { label: '测试', cls: 'btn-ghost btn-sm', onClick: () => testCarrier(row) },
          { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteCarrier(row) },
        ],
      });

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
        if (idx === 0) showDetail(row);
        else if (idx === 1) showEditForm(row);
        else if (idx === 2) testCarrier(row);
        else if (idx === 3) deleteCarrier(row);
      });
    });
  }

  function showDetail(carrier) {
    const id = carrier.carrierId ?? carrier.id;
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">载体详情 · ${esc(carrier.name)}</h2>
          <button class="btn btn-sm btn-ghost" id="carrier-detail-close">关闭</button>
        </div>
        <dl class="dl" style="margin-bottom:16px;">
          <dt>ID</dt><dd>${esc(id)}</dd>
          <dt>渠道</dt><dd><span class="badge badge-accent">${esc(carrier.channelType)}</span></dd>
          <dt>Provider</dt><dd>${esc(carrier.provider || '—')}</dd>
          <dt>启用</dt><dd>${carrier.enabled ? '是' : '否'}</dd>
        </dl>
        ${carrier.configJson ? `<div><span style="font-size:12px;color:var(--text-dim);">配置（已脱敏）</span><pre style="font-size:13px;color:var(--text-muted);background:rgba(0,0,0,0.2);padding:12px;border-radius:6px;white-space:pre-wrap;margin-top:4px;">${esc(typeof carrier.configJson === 'string' ? carrier.configJson : JSON.stringify(carrier.configJson, null, 2))}</pre></div>` : ''}
      </div>
    `;
    formArea.querySelector('#carrier-detail-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });
  }

  function showEditForm(carrier) {
    const id = carrier.carrierId ?? carrier.id;
    let configStr = '';
    if (carrier.configJson) {
      configStr = typeof carrier.configJson === 'string' ? carrier.configJson : JSON.stringify(carrier.configJson, null, 2);
    }
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">编辑载体 · ${esc(carrier.name)}</h2>
          <button class="btn btn-sm btn-ghost" id="carrier-edit-close">关闭</button>
        </div>
        <form id="carrier-edit-form">
          <div class="field">
            <label class="label" for="carrier-edit-name">名称</label>
            <input class="input" id="carrier-edit-name" type="text" value="${escAttr(carrier.name || '')}" required />
          </div>
          <div class="field">
            <label class="label" for="carrier-edit-channel">渠道</label>
            <input class="input" id="carrier-edit-channel" type="text" value="${escAttr(carrier.channelType)}" disabled />
          </div>
          <div class="field">
            <label class="label" for="carrier-edit-provider">Provider</label>
            <input class="input" id="carrier-edit-provider" type="text" value="${escAttr(carrier.provider || '')}" placeholder="例：smtp" />
          </div>
          <div class="field">
            <label class="label" for="carrier-edit-config">配置 JSON</label>
            <textarea class="input" id="carrier-edit-config" rows="4" placeholder='{"host":"smtp.qq.com","port":465}'>${esc(configStr)}</textarea>
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">保存</button>
            <span class="form-msg" id="carrier-edit-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    formArea.querySelector('#carrier-edit-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });

    formArea.querySelector('#carrier-edit-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#carrier-edit-msg');
      const name = formArea.querySelector('#carrier-edit-name')?.value.trim();
      const provider = formArea.querySelector('#carrier-edit-provider')?.value.trim();
      let config = {};
      const raw = formArea.querySelector('#carrier-edit-config')?.value.trim();
      if (raw) { try { config = JSON.parse(raw); } catch { config = { raw }; } }

      if (!name) { showFormMsg(msgEl, '请填写名称', false); return; }

      try {
        const body = { name, channelType: carrier.channelType, config };
        if (provider) body.provider = provider;
        const r = await apiRequest('PUT', `/api/v1/msg/carriers/${id}`, { pathParams: { id: String(id) }, body });
        if (r.data?.code === 0) {
          showToast('载体已更新', 'success');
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

  async function testCarrier(carrier) {
    const id = carrier.carrierId ?? carrier.id;
    if (carrier.channelType !== 'EMAIL') {
      showToast('仅支持 EMAIL 通道连通性测试', 'warning');
      return;
    }
    const testTo = prompt('输入测试收件地址（邮箱）：');
    if (!testTo) return;
    try {
      const r = await apiRequest('POST', `/api/v1/msg/carriers/${id}/test`, {
        pathParams: { id: String(id) },
        body: { testTo },
      });
      if (r.data?.code === 0) {
        showToast('连通性测试通过', 'success');
      } else {
        showToast(r.data?.message || '测试失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }

  async function deleteCarrier(carrier) {
    const id = carrier.carrierId ?? carrier.id;
    const ok = await confirmDialog('删除载体', `确定删除载体 "${esc(carrier.name)}"？`);
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', `/api/v1/msg/carriers/${id}`, { pathParams: { id: String(id) } });
      if (r.data?.code === 0) {
        showToast('载体已删除', 'success');
        loadList();
      } else {
        showToast(r.data?.message || '删除失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }

  function showCreateForm() {
    formArea.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">新增载体</h2>
          <button class="btn btn-sm btn-ghost" id="carrier-create-close">关闭</button>
        </div>
        <form id="carrier-create-form">
          <div class="field">
            <label class="label" for="carrier-create-name">名称</label>
            <input class="input" id="carrier-create-name" type="text" placeholder="例：QQ SMTP" required />
          </div>
          <div class="field">
            <label class="label" for="carrier-create-channel">渠道</label>
            <select class="input" id="carrier-create-channel">
              <option value="EMAIL">EMAIL</option>
              <option value="IN_APP">IN_APP</option>
              <option value="TENCENT_SMS">TENCENT_SMS</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="carrier-create-config">配置 JSON</label>
            <textarea class="input" id="carrier-create-config" rows="4" placeholder='{"host":"smtp.qq.com","port":465}'></textarea>
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">创建</button>
            <span class="form-msg" id="carrier-create-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    formArea.querySelector('#carrier-create-close')?.addEventListener('click', () => { formArea.innerHTML = ''; });

    formArea.querySelector('#carrier-create-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = formArea.querySelector('#carrier-create-msg');
      const name = formArea.querySelector('#carrier-create-name')?.value.trim();
      const channelType = formArea.querySelector('#carrier-create-channel')?.value;
      let config = {};
      const raw = formArea.querySelector('#carrier-create-config')?.value.trim();
      if (raw) { try { config = JSON.parse(raw); } catch { config = { raw }; } }

      if (!name) { showFormMsg(msgEl, '请填写名称', false); return; }

      try {
        const r = await apiRequest('POST', '/api/v1/msg/carriers', { body: { name, channelType, config } });
        if (r.data?.code === 0) {
          showToast('载体创建成功', 'success');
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
}
