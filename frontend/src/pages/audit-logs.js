/**
 * Audit Logs page — query audit history (admin only).
 * Shows user audit records from MySQL audit_log with user display name resolution.
 */
import { apiRequest, session } from '../api/client.js';
import { resolveUserDisplayNames } from '../api/user-resolver.js';
import {
  showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml,
  renderTableHtml, renderPaginationHtml, bindPagination,
} from '../components/ui.js';
import {
  createDefaultAuditFilterState, buildAuditQueryParams,
  AUDIT_OPERATIONS, TIME_RANGES, TIME_MODES,
} from '../api/log-query-spec.js';

export function renderAuditLogsPage(container) {
  if (!session.isAdmin) {
    container.innerHTML = `
      <div class="page-empty">
        <div class="page-empty-icon">🔒</div>
        <h2>需要管理员权限</h2>
        <p>审计日志仅限管理员访问。</p>
      </div>`;
    return;
  }

  const filters = createDefaultAuditFilterState();
  let page = 1;
  const size = 20;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">审计日志</h1>
        <p class="page-subtitle">MySQL audit_log — 用户注册、登录、管理操作记录</p>
      </div>
    </div>
    <div id="audit-content"></div>
  `;

  const contentEl = container.querySelector('#audit-content');
  renderPanel();
  // Auto-load on initial entry
  loadAudit();

  // ── Render filter panel ──
  function renderPanel() {
    const isCustom = filters.timeMode === 'custom';

    contentEl.innerHTML = `
      <div class="card">
        <h2 class="card-title" style="margin-bottom:12px;">筛选条件</h2>
        <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px;">
          <div class="field" style="min-width:160px;">
            <label class="label">操作类型</label>
            <select class="input input-sm" id="audit-operation">
              ${AUDIT_OPERATIONS.map((o) => `<option value="${escAttr(o.id)}"${filters.operation === o.id ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}
            </select>
          </div>
          <div class="field" style="min-width:140px;">
            <label class="label">用户 ID（可选）</label>
            <input class="input input-sm" type="number" id="audit-user-id" value="${escAttr(String(filters.userId ?? ''))}" placeholder="留空=当前用户" min="1" />
          </div>
        </div>

        <!-- Time mode -->
        <div style="display:flex;gap:4px;margin-bottom:8px;flex-wrap:wrap;">
          ${TIME_MODES.map((m) => `<button class="btn btn-sm ${filters.timeMode === m.id ? '' : 'btn-ghost'}" data-audit-mode="${m.id}">${m.label}</button>`).join('')}
        </div>

        <div id="audit-time-preset" ${isCustom ? 'style="display:none;"' : ''}>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">
            ${TIME_RANGES.map((t) => `<button class="btn btn-sm ${filters.timeRange === t.id ? '' : 'btn-ghost'}" data-audit-time="${t.id}">${t.label}</button>`).join('')}
          </div>
        </div>

        <div id="audit-time-custom" ${isCustom ? '' : 'style="display:none;"'}>
          <div style="display:flex;gap:12px;flex-wrap:wrap;">
            <div class="field"><label class="label">开始</label><input class="input input-sm" type="datetime-local" id="audit-start" value="${escAttr(filters.startTime || '')}" /></div>
            <div class="field"><label class="label">结束</label><input class="input input-sm" type="datetime-local" id="audit-end" value="${escAttr(filters.endTime || '')}" /></div>
          </div>
        </div>

        <div style="margin-top:12px;display:flex;gap:8px;">
          <button class="btn btn-sm" id="audit-search">查询</button>
        </div>
      </div>
      <div class="card">
        <div id="audit-list">${loadingHtml('点击查询加载数据')}</div>
      </div>
    `;

    bindPanelEvents();
  }

  // ── Bind filter events ──
  function bindPanelEvents() {
    contentEl.querySelector('#audit-operation')?.addEventListener('change', (e) => {
      filters.operation = e.target.value;
    });
    contentEl.querySelector('#audit-user-id')?.addEventListener('input', (e) => {
      filters.userId = e.target.value;
    });

    contentEl.querySelectorAll('[data-audit-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        filters.timeMode = btn.dataset.auditMode;
        renderPanel();
      });
    });

    contentEl.querySelectorAll('[data-audit-time]').forEach((btn) => {
      btn.addEventListener('click', () => {
        filters.timeRange = btn.dataset.auditTime;
        renderPanel();
      });
    });

    contentEl.querySelector('#audit-start')?.addEventListener('input', (e) => {
      filters.startTime = e.target.value;
    });
    contentEl.querySelector('#audit-end')?.addEventListener('input', (e) => {
      filters.endTime = e.target.value;
    });

    contentEl.querySelector('#audit-search')?.addEventListener('click', () => {
      page = 1;
      loadAudit();
    });
  }

  // ── Load audit data ──
  async function loadAudit() {
    const listEl = contentEl.querySelector('#audit-list');
    if (!listEl) return;
    listEl.innerHTML = loadingHtml('查询中…');

    try {
      const query = buildAuditQueryParams(filters, { page, size });
      const res = await apiRequest('GET', '/api/v1/log', { query });
      const payload = res.data;

      if (payload?.code !== 0) {
        listEl.innerHTML = errorHtml(payload?.message || '查询失败');
        return;
      }

      const data = payload.data;
      if (!data) {
        listEl.innerHTML = errorHtml('返回数据为空');
        return;
      }

      let list = data.list || [];
      const total = Number(data.total ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / size));

      if (!list.length) {
        listEl.innerHTML = '<p class="text-muted">暂无审计记录。请调整筛选条件后重试。</p>';
        return;
      }

      // Resolve user display names for all userIds in the list
      const userIds = [...new Set(list.map((r) => Number(r.userId)).filter((id) => id > 0))];
      const nameMap = await resolveUserDisplayNames(userIds);

      // Enrich rows with display name
      const enrichedList = list.map((row) => ({
        ...row,
        _displayName: nameMap.get(Number(row.userId)) || `用户${row.userId}`,
      }));

      listEl.innerHTML = `
        ${renderTableHtml({
          columns: [
            { key: 'log_id', label: 'ID', fmt: (v) => esc(v) },
            { key: '_displayName', label: '用户', fmt: (v, row) => `<span title="ID: ${esc(row.userId)}">${esc(v)}</span>` },
            { key: 'operation', label: '操作', fmt: (v) => `<code style="font-size:11px;">${esc(v)}</code>` },
            { key: 'success', label: '成功', fmt: (v) => v ? '<span class="badge badge-success">是</span>' : '<span class="badge badge-error">否</span>' },
            { key: 'createdAt', label: '时间', fmt: (v) => formatDateTime(v) },
          ],
          rows: enrichedList,
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'audit' })}
      `;

      bindPagination(listEl, 'audit', page, totalPages, (p) => {
        page = p;
        loadAudit();
      });
    } catch (err) {
      listEl.innerHTML = errorHtml(err.message || '查询失败');
    }
  }
}
