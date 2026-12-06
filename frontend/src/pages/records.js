/**
 * Sending Records page — view and delete sending records.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination, confirmDialog, statusBadgeHtml } from '../components/ui.js';

export function renderRecordsPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">发送记录</h1>
        <p class="page-subtitle">查看消息发送历史记录</p>
      </div>
    </div>
    <div class="card">
      <div id="records-content">${loadingHtml('加载发送记录…')}</div>
    </div>
  `;

  let page = 1;
  const size = 10;
  const contentEl = container.querySelector('#records-content');

  renderSearchAndList();

  function renderSearchAndList() {
    contentEl.innerHTML = `
      <div class="search-bar">
        <select class="input search-select" id="rec-channel">
          <option value="">全部渠道</option>
          <option value="EMAIL">EMAIL</option>
          <option value="IN_APP">IN_APP</option>
          <option value="TENCENT_SMS">TENCENT_SMS</option>
        </select>
        <select class="input search-select" id="rec-status">
          <option value="">全部状态</option>
          <option value="SUCCESS">成功</option>
          <option value="FAILED">失败</option>
          <option value="PENDING">待发送</option>
        </select>
        <button class="btn btn-sm" id="rec-search-btn">查询</button>
      </div>
      <div id="rec-list">${loadingHtml()}</div>
    `;

    contentEl.querySelector('#rec-search-btn')?.addEventListener('click', () => { page = 1; loadRecords(); });
    loadRecords();
  }

  async function loadRecords() {
    const listEl = contentEl.querySelector('#rec-list');
    if (!listEl) return;
    listEl.innerHTML = loadingHtml();

    const channelType = contentEl.querySelector('#rec-channel')?.value || '';
    const status = contentEl.querySelector('#rec-status')?.value || '';
    const query = { page, size };
    if (channelType) query.channelType = channelType;
    if (status) query.status = status;

    try {
      const res = await apiRequest('GET', '/api/v1/sending-records', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) {
        listEl.innerHTML = errorHtml(res.data?.message || '无法加载发送记录');
        return;
      }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        listEl.innerHTML = '<p class="text-muted">暂无发送记录。</p>';
        return;
      }

      listEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'id', label: 'ID' },
            { key: 'templateName', label: '模板', fmt: (v) => esc(v || '—') },
            { key: 'channelType', label: '渠道', fmt: (v) => `<span class="badge badge-accent">${esc(v)}</span>` },
            { key: 'receiver', label: '接收人' },
            { key: 'status', label: '状态', fmt: (v) => statusBadgeHtml(v) },
            { key: 'createdAt', label: '发送时间', fmt: (v) => formatDateTime(v) },
          ],
          rows: list,
          rowActions: (row) => [
            { label: '删除', cls: 'btn-ghost btn-sm', onClick: () => deleteRecord(row) },
          ],
          emptyText: '暂无记录',
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'records' })}
      `;

      bindPagination(listEl, 'records', page, totalPages, (p) => { page = p; loadRecords(); });
      bindActions(listEl);
    } catch (err) {
      listEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }

  function bindActions(root) {
    root.querySelectorAll('[data-row]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const row = JSON.parse(btn.dataset.row);
        deleteRecord(row);
      });
    });
  }

  async function deleteRecord(row) {
    const recordId = row.id;
    if (!recordId) return;
    const ok = await confirmDialog('删除记录', `确定删除发送记录 #${recordId}？`);
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', `/api/v1/sending-records/${recordId}`);
      if (r.data?.code === 0) {
        showToast('记录已删除', 'success');
        loadRecords();
      } else {
        showToast(r.data?.message || '删除失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  }
}
