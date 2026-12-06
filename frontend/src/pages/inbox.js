/**
 * Inbox page — view in-app messages.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination } from '../components/ui.js';

export function renderInboxPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">收件箱</h1>
        <p class="page-subtitle">查看发送给您的站内信</p>
      </div>
    </div>
    <div class="card">
      <div id="inbox-content">${loadingHtml('加载收件箱…')}</div>
    </div>
  `;

  let page = 1;
  const size = 10;
  const contentEl = container.querySelector('#inbox-content');

  loadInbox();

  async function loadInbox() {
    contentEl.innerHTML = loadingHtml();
    try {
      const res = await apiRequest('GET', '/api/v1/messages/inbox', { query: { page, size } });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) {
        contentEl.innerHTML = errorHtml(res.data?.message || '无法加载收件箱');
        return;
      }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        contentEl.innerHTML = '<p class="text-muted">收件箱为空，暂无站内消息。</p>';
        return;
      }

      contentEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'subject', label: '主题', fmt: (v) => esc(v || '(无主题)') },
            { key: 'content', label: '内容', fmt: (v) => esc((v || '').length > 100 ? v.slice(0, 100) + '…' : (v || '—')) },
            { key: 'senderName', label: '发送者', fmt: (v) => esc(v || '系统') },
            { key: 'createdAt', label: '时间', fmt: (v) => formatDateTime(v) },
            { key: 'isRead', label: '状态', fmt: (v) => v ? '<span class="badge badge-muted">已读</span>' : '<span class="badge badge-info">未读</span>' },
          ],
          rows: list,
          emptyText: '暂无消息',
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'inbox' })}
      `;

      bindPagination(contentEl, 'inbox', page, totalPages, (p) => { page = p; loadInbox(); });
    } catch (err) {
      contentEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }
}
