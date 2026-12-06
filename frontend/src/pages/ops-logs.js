/**
 * Ops Logs page — query and export operational logs from ClickHouse (admin only).
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, formatTs, loadingHtml, errorHtml, renderTableHtml, renderPaginationHtml, bindPagination } from '../components/ui.js';
import { downloadTextFile, exportFormatMime, timestampForFilename } from '../api/download.js';
import {
  createDefaultOpsState, buildOpsQueryBody, buildOpsExportBody,
  TIME_RANGES, TIME_MODES, SORT_FIELDS, SORT_ORDERS, FILTER_GROUPS,
  summarizeActiveFilters, clearFilterTag, OPS_EXPORT_MAX_SIZE,
} from '../api/log-query-spec.js';

export function renderOpsLogsPage(container) {
  if (!session.isAdmin) {
    container.innerHTML = `<div class="page-empty"><div class="page-empty-icon">🔒</div><h2>需要管理员权限</h2><p>运维日志仅限管理员访问。</p></div>`;
    return;
  }

  let state = createDefaultOpsState();
  let exportFormat = 'csv';

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">运维日志</h1>
        <p class="page-subtitle">ClickHouse access_log — API 访问日志查询与导出</p>
      </div>
    </div>
    <div id="ops-content">${loadingHtml()}</div>
  `;

  const contentEl = container.querySelector('#ops-content');
  renderPanel();

  function renderPanel() {
    const isCustom = state.timeMode === 'custom';
    const tags = summarizeActiveFilters(state);

    contentEl.innerHTML = `
      <div class="card">
        <h2 class="card-title">时间范围</h2>
        <div style="display:flex;gap:4px;margin-bottom:8px;flex-wrap:wrap;">
          ${TIME_MODES.map((m) => `<button class="btn btn-sm ${state.timeMode === m.id ? '' : 'btn-ghost'}" data-ops-mode="${m.id}">${m.label}</button>`).join('')}
        </div>
        <div id="ops-time-preset" ${isCustom ? 'style="display:none;"' : ''}>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">
            ${TIME_RANGES.map((t) => `<button class="btn btn-sm ${state.timeRange === t.id ? '' : 'btn-ghost'}" data-ops-time="${t.id}">${t.label}</button>`).join('')}
          </div>
        </div>
        <div id="ops-time-custom" ${isCustom ? '' : 'style="display:none;"'}>
          <div style="display:flex;gap:12px;flex-wrap:wrap;">
            <div class="field"><label class="label">开始</label><input class="input input-sm" type="datetime-local" id="ops-start" value="${escAttr(state.startTime || '')}" /></div>
            <div class="field"><label class="label">结束</label><input class="input input-sm" type="datetime-local" id="ops-end" value="${escAttr(state.endTime || '')}" /></div>
          </div>
        </div>

        <h2 class="card-title" style="margin-top:16px;">排序</h2>
        <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:4px;">
          ${SORT_FIELDS.map((f) => `<button class="btn btn-sm ${state.sortField === f.id ? '' : 'btn-ghost'}" data-ops-sort="${f.id}">${f.label}</button>`).join('')}
        </div>
        <div style="display:flex;gap:4px;flex-wrap:wrap;">
          ${SORT_ORDERS.map((o) => `<button class="btn btn-sm ${state.sortOrder === o.id ? '' : 'btn-ghost'}" data-ops-order="${o.id}">${o.label}</button>`).join('')}
        </div>

        <!-- Filters -->
        ${FILTER_GROUPS.map((g) => `
          <h2 class="card-title" style="margin-top:16px;">${g.title}</h2>
          <div style="display:flex;gap:4px;flex-wrap:wrap;" data-group="${g.title}">
            ${g.filters.map((f) => {
              if (f.kind === 'service') {
                const on = state.services.includes(f.serviceValue);
                return `<button class="btn btn-sm ${on ? '' : 'btn-ghost'}" data-ops-service="${f.serviceValue}">${f.label}</button>`;
              }
              if (f.kind === 'boolean') {
                const on = state[f.key];
                return `<button class="btn btn-sm ${on ? '' : 'btn-ghost'}" data-ops-bool="${f.key}">${f.label}</button>`;
              }
              const on = state.activeFields.has(f.key) || (state[f.key] !== undefined && String(state[f.key]).trim() !== '');
              return `<button class="btn btn-sm ${on ? '' : 'btn-ghost'}" data-ops-field="${f.key}" title="${escAttr(f.hint || '')}">${f.label}</button>`;
            }).join('')}
          </div>
          <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:8px;" data-group-inputs="${g.title}">
            ${g.filters.filter((f) => f.kind !== 'service' && f.kind !== 'boolean' && state.activeFields.has(f.key)).map((f) => `
              <div class="field"><label class="label">${f.label}</label><input class="input input-sm" type="${f.inputType === 'number' ? 'number' : 'text'}" data-ops-input="${f.key}" value="${escAttr(String(state[f.key] ?? ''))}" placeholder="${f.kind === 'prefix' ? '/api/...' : ''}" /></div>
            `).join('')}
          </div>
        `).join('')}

        ${tags.length ? `
          <h2 class="card-title" style="margin-top:16px;">已选条件</h2>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">${tags.map((t) => `<button class="btn btn-sm btn-ghost" data-ops-tag="${t.key}" style="font-size:11px;">${esc(t.label)} ×</button>`).join('')}</div>
        ` : ''}

        <div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap;">
          <button class="btn btn-sm" id="ops-search">查询</button>
          <button class="btn btn-sm btn-ghost" id="ops-reset">重置</button>
        </div>

        <!-- Export -->
        <h2 class="card-title" style="margin-top:16px;">导出</h2>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <select class="input input-sm" id="ops-export-format" style="width:auto;">
            <option value="csv"${exportFormat === 'csv' ? ' selected' : ''}>CSV</option>
            <option value="json"${exportFormat === 'json' ? ' selected' : ''}>JSON</option>
            <option value="txt"${exportFormat === 'txt' ? ' selected' : ''}>TXT</option>
          </select>
          <button class="btn btn-sm btn-ghost" id="ops-export">导出</button>
          <span id="ops-export-status" class="text-muted" style="font-size:12px;"></span>
        </div>
        <p class="text-muted" style="font-size:11px;">单次最多 ${OPS_EXPORT_MAX_SIZE.toLocaleString()} 条</p>
      </div>

      <div class="card">
        <div id="ops-results">${loadingHtml('点击"查询"加载数据')}</div>
      </div>
    `;

    bindControls();
  }

  function bindControls() {
    // Time mode
    contentEl.querySelectorAll('[data-ops-mode]').forEach((btn) => {
      btn.addEventListener('click', () => { state.timeMode = btn.dataset.opsMode; renderPanel(); });
    });
    contentEl.querySelectorAll('[data-ops-time]').forEach((btn) => {
      btn.addEventListener('click', () => { state.timeRange = btn.dataset.opsTime; renderPanel(); });
    });
    contentEl.querySelector('#ops-start')?.addEventListener('input', (e) => { state.startTime = e.target.value; });
    contentEl.querySelector('#ops-end')?.addEventListener('input', (e) => { state.endTime = e.target.value; });

    // Sort
    contentEl.querySelectorAll('[data-ops-sort]').forEach((btn) => {
      btn.addEventListener('click', () => { state.sortField = btn.dataset.opsSort; renderPanel(); });
    });
    contentEl.querySelectorAll('[data-ops-order]').forEach((btn) => {
      btn.addEventListener('click', () => { state.sortOrder = btn.dataset.opsOrder; renderPanel(); });
    });

    // Service chips
    contentEl.querySelectorAll('[data-ops-service]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const s = btn.dataset.opsService;
        if (state.services.includes(s)) state.services = state.services.filter((x) => x !== s);
        else state.services.push(s);
        renderPanel();
      });
    });

    // Boolean chips
    contentEl.querySelectorAll('[data-ops-bool]').forEach((btn) => {
      btn.addEventListener('click', () => { state[btn.dataset.opsBool] = !state[btn.dataset.opsBool]; renderPanel(); });
    });

    // Field chips
    contentEl.querySelectorAll('[data-ops-field]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const k = btn.dataset.opsField;
        if (state.activeFields.has(k)) { state.activeFields.delete(k); state[k] = ''; }
        else state.activeFields.add(k);
        renderPanel();
      });
    });

    // Field inputs
    contentEl.querySelectorAll('[data-ops-input]').forEach((input) => {
      input.addEventListener('input', () => { state[input.dataset.opsInput] = input.value; });
    });

    // Tag remove
    contentEl.querySelectorAll('[data-ops-tag]').forEach((btn) => {
      btn.addEventListener('click', () => { clearFilterTag(state, btn.dataset.opsTag); renderPanel(); });
    });

    // Buttons
    contentEl.querySelector('#ops-search')?.addEventListener('click', runSearch);
    contentEl.querySelector('#ops-reset')?.addEventListener('click', () => {
      state = createDefaultOpsState();
      renderPanel();
    });
    contentEl.querySelector('#ops-export-format')?.addEventListener('change', (e) => { exportFormat = e.target.value; });
    contentEl.querySelector('#ops-export')?.addEventListener('click', runExport);
  }

  async function runSearch() {
    const resultsEl = contentEl.querySelector('#ops-results');
    if (!resultsEl) return;
    resultsEl.innerHTML = loadingHtml('查询中…');

    const body = buildOpsQueryBody(state);
    try {
      const res = await apiRequest('POST', '/api/v1/log/ops/query', { body });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { resultsEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

      const list = data.list || [];
      const total = Number(data.total ?? 0);
      const page = Number(data.page ?? state.page);
      const size = Number(data.size ?? state.size);
      const totalPages = Math.max(1, Math.ceil(total / size));
      state.page = page;

      if (!list.length) { resultsEl.innerHTML = '<p class="text-muted">无匹配记录，请调整筛选条件。</p>'; return; }

      resultsEl.innerHTML = `
        <p class="text-muted" style="margin-bottom:12px;">${formatTs(data.start_time)} — ${formatTs(data.end_time)} · 共 ${total.toLocaleString()} 条</p>
        ${renderTableHtml({
          columns: [
            { key: 'trace_id', label: 'Trace', fmt: (v) => `<code style="font-size:10px;">${esc((v || '').length > 12 ? v.slice(0, 12) + '…' : (v || '—'))}</code>` },
            { key: 'service_name', label: '服务' },
            { key: 'method', label: '方法' },
            { key: 'uri', label: 'URI', fmt: (v) => `<span style="font-size:12px;word-break:break-all;">${esc(v)}</span>` },
            { key: 'http_status', label: '状态' },
            { key: 'cost_ms', label: '耗时', fmt: (v) => `${esc(v)}ms` },
            { key: 'timestamp', label: '时间', fmt: (v) => formatTs(v) },
          ],
          rows: list,
        })}
        ${renderPaginationHtml({ page, totalPages, total, idPrefix: 'ops' })}
      `;

      bindPagination(resultsEl, 'ops', page, totalPages, (p) => { state.page = p; runSearch(); });
    } catch (err) {
      resultsEl.innerHTML = errorHtml(err.message || '查询失败');
    }
  }

  async function runExport() {
    const statusEl = contentEl.querySelector('#ops-export-status');
    const body = buildOpsExportBody(state, exportFormat);
    if (statusEl) statusEl.textContent = '导出中…';

    try {
      const res = await apiRequest('POST', '/api/v1/log/ops/export', { body });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { if (statusEl) statusEl.innerHTML = `<span style="color:var(--danger);">${esc(res.data?.message || '导出失败')}</span>`; return; }

      const content = data.content ?? '';
      const ext = data.format || exportFormat;
      const filename = `ops-logs-${timestampForFilename()}.${ext}`;
      downloadTextFile(content, filename, exportFormatMime(ext));

      const count = data.count ?? 0;
      let msg = `已导出 ${Number(count).toLocaleString()} 条（${ext.toUpperCase()}）`;
      if (data.truncated) msg += ` · 结果已截断`;
      if (statusEl) statusEl.textContent = msg;
      showToast('导出完成', 'success');
    } catch (err) {
      if (statusEl) statusEl.innerHTML = `<span style="color:var(--danger);">${esc(err.message || '导出失败')}</span>`;
    }
  }
}
