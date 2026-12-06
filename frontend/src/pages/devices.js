/**
 * Devices & Sessions page.
 */
import { apiRequest } from '../api/client.js';
import { getOrCreateDeviceId } from '../api/device-id.js';
import { showToast, esc, escAttr, formatDateTime, shortId, loadingHtml, errorHtml, renderTableHtml, confirmDialog } from '../components/ui.js';

const SUB_TABS = [
  { id: 'devices', label: '我的设备' },
  { id: 'sessions', label: '活跃会话' },
];

export function renderDevicesPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">设备与会话</h1>
        <p class="page-subtitle">管理登录设备和活跃会话</p>
      </div>
    </div>
    <div id="devices-content">${loadingHtml()}</div>
  `;

  const contentEl = container.querySelector('#devices-content');
  let activeTab = 'devices';

  async function render(subTab) {
    activeTab = subTab;
    contentEl.innerHTML = `
      <div class="tabs">${SUB_TABS.map((t) => `<button class="tab${t.id === subTab ? ' active' : ''}" data-tab="${t.id}">${esc(t.label)}</button>`).join('')}</div>
      <div id="devices-sub">${loadingHtml()}</div>
    `;
    contentEl.querySelectorAll('[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => render(btn.dataset.tab));
    });

    const subEl = contentEl.querySelector('#devices-sub');
    const currentDeviceId = getOrCreateDeviceId();

    try {
      const res = await apiRequest('GET', '/api/v1/sessions');
      const data = res.data?.code === 0 ? res.data.data : null;
      const sessions = data?.sessions || [];

      if (subTab === 'devices') {
        renderDevices(subEl, sessions, currentDeviceId, () => render('devices'));
      } else {
        renderSessions(subEl, sessions, () => render('sessions'));
      }
    } catch (err) {
      subEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }

  render(activeTab);
}

function renderDevices(el, sessions, currentDeviceId, reload) {
  el.innerHTML = `
    <div class="card">
      <p class="text-muted" style="margin-bottom:12px;">本机设备号：
        <code style="font-size:11px;background:rgba(255,255,255,0.05);padding:2px 6px;border-radius:4px;" title="${escAttr(currentDeviceId)}">${esc(shortId(currentDeviceId))}</code>
        <button class="btn btn-sm btn-ghost" id="dev-copy-id">复制</button>
      </p>
      <div id="dev-list">${renderTableHtml({
        columns: [
          { key: 'deviceId', label: '设备号', fmt: (v) => `<code style="font-size:11px;">${esc(shortId(v))}</code>` },
          { key: 'deviceType', label: '类型' },
          { key: 'clientIp', label: '最近 IP' },
          { key: 'loginAt', label: '最近登录', fmt: (v) => formatDateTime(v) },
        ],
        rows: sessions,
        rowActions: (row) => {
          if (row.isCurrent) return [{ label: '当前设备', cls: 'btn-ghost', onClick: null }];
          return [{ label: '移除设备', cls: 'btn-ghost', onClick: () => kickDevice(row.deviceId, reload) }];
        },
        emptyText: '暂无注册设备',
      })}</div>
    </div>
  `;

  el.querySelector('#dev-copy-id')?.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(currentDeviceId);
      showToast('设备号已复制', 'success');
    } catch {
      showToast(currentDeviceId, 'info', 5000);
    }
  });

  bindDeviceActions(el, reload);
}

function renderSessions(el, sessions, reload) {
  el.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h2 class="card-title">活跃会话（${sessions.length}）</h2>
        <button class="btn btn-sm btn-ghost" id="dev-kick-others" ${sessions.length <= 1 ? 'disabled' : ''}>登出其他会话</button>
      </div>
      <div id="sess-list">${renderTableHtml({
        columns: [
          { key: 'sessionId', label: '会话 ID', fmt: (v) => `<code style="font-size:11px;">${esc(shortId(v))}</code>` },
          { key: 'deviceId', label: '关联设备', fmt: (v) => `<code style="font-size:11px;">${esc(shortId(v))}</code>` },
          { key: 'lastActiveAt', label: '最后活跃', fmt: (v) => formatDateTime(v || '') },
          { key: 'isCurrent', label: '状态', fmt: (v) => v ? badge('当前会话') : '<span class="text-muted">其他</span>' },
        ],
        rows: sessions,
        rowActions: (row) => {
          if (row.isCurrent) return [{ label: '当前', cls: 'btn-ghost', onClick: null }];
          return [{ label: '结束会话', cls: 'btn-ghost', onClick: () => kickSession(row.sessionId, reload) }];
        },
        emptyText: '暂无活跃会话',
      })}</div>
    </div>
  `;

  el.querySelector('#dev-kick-others')?.addEventListener('click', async () => {
    const ok = await confirmDialog('登出其他会话', '确定登出除当前会话外的所有其他会话？');
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', '/api/v1/sessions', { query: { scope: 'others' } });
      if (r.data?.code === 0) { showToast('已登出所有其他会话', 'success'); reload(); }
      else showToast(r.data?.message || '操作失败', 'error');
    } catch (err) { showToast(err.message || '请求失败', 'error'); }
  });

  bindSessionActions(el, reload);
}

function badge(text) {
  return `<span class="badge badge-accent">${esc(text)}</span>`;
}

async function kickDevice(deviceId, reload) {
  if (!deviceId) return;
  const ok = await confirmDialog('移除设备', `确定移除设备 ${shortId(deviceId)}？该设备上的所有会话将失效。`);
  if (!ok) return;
  try {
    const r = await apiRequest('DELETE', `/api/v1/devices/${encodeURIComponent(deviceId)}`);
    if (r.data?.code === 0) { showToast('设备已移除', 'success'); reload(); }
    else showToast(r.data?.message || '操作失败', 'error');
  } catch (err) { showToast(err.message || '请求失败', 'error'); }
}

async function kickSession(sessionId, reload) {
  if (!sessionId) return;
  const ok = await confirmDialog('结束会话', `确定结束会话 ${shortId(sessionId)}？`);
  if (!ok) return;
  try {
    const r = await apiRequest('DELETE', `/api/v1/sessions/${encodeURIComponent(sessionId)}`);
    if (r.data?.code === 0) { showToast('会话已结束', 'success'); reload(); }
    else showToast(r.data?.message || '操作失败', 'error');
  } catch (err) { showToast(err.message || '请求失败', 'error'); }
}

function bindDeviceActions(root, reload) {
  root.querySelectorAll('[data-row]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const row = JSON.parse(btn.dataset.row);
      const idx = Number(btn.dataset.action);
      if (idx === 0 && !row.isCurrent) kickDevice(row.deviceId, reload);
    });
  });
}

function bindSessionActions(root, reload) {
  root.querySelectorAll('[data-row]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const row = JSON.parse(btn.dataset.row);
      const idx = Number(btn.dataset.action);
      if (idx === 0 && !row.isCurrent) kickSession(row.sessionId, reload);
    });
  });
}
