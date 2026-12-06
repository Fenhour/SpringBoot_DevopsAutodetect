/**
 * Metrics page — query log metrics and configure thresholds (admin only).
 */
import { apiRequest, session } from '../api/client.js';
import { showToast, esc, escAttr, formatTs, loadingHtml, errorHtml, showFormMsg } from '../components/ui.js';
import {
  createDefaultMetricState, buildMetricQueryParams, getMetricDef, formatMetricValue,
  suggestMetricSource, getTimeRangeLabel,
  METRIC_GROUPS, METRIC_SOURCES, SERVICE_NAMES, TIME_RANGES, TIME_MODES,
  AGGREGATE_METRICS, RANK_METRICS,
} from '../api/log-query-spec.js';

const THRESHOLD_KEY_LABELS = {
  error_rate_max: '错误率上限',
  p99_max: 'P99 耗时上限 (ms)',
  success_rate_min: '成功率下限',
  slow_count_max: '慢请求数上限',
};

export function renderMetricsPage(container) {
  if (!session.isAdmin) {
    container.innerHTML = `<div class="page-empty"><div class="page-empty-icon">🔒</div><h2>需要管理员权限</h2><p>日志指标仅限管理员访问。</p></div>`;
    return;
  }

  let state = createDefaultMetricState();

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">日志指标</h1>
        <p class="page-subtitle">基于 ClickHouse 访问日志的聚合统计</p>
      </div>
    </div>
    <div id="metrics-content">${loadingHtml()}</div>
  `;

  const contentEl = container.querySelector('#metrics-content');
  renderPanel();

  function renderPanel() {
    const isCustom = state.timeMode === 'custom';
    const metricDef = getMetricDef(state.selectedMetric);
    const isRank = RANK_METRICS.has(state.selectedMetric);
    const isQps = state.selectedMetric === 'qps';

    contentEl.innerHTML = `
      <!-- Query Section -->
      <div class="card">
        <h2 class="card-title">指标查询</h2>
        <p class="text-muted" style="font-size:12px;margin-bottom:12px;">7 天/30 天长区间建议使用 aggregate 数据源。</p>

        <h2 class="card-title" style="font-size:13px;">时间范围</h2>
        <div style="display:flex;gap:4px;margin-bottom:8px;flex-wrap:wrap;">
          ${TIME_MODES.map((m) => `<button class="btn btn-sm ${state.timeMode === m.id ? '' : 'btn-ghost'}" data-metric-mode="${m.id}">${m.label}</button>`).join('')}
        </div>
        <div id="metric-time-preset" ${isCustom ? 'style="display:none;"' : ''}>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">
            ${TIME_RANGES.map((t) => `<button class="btn btn-sm ${state.timeRange === t.id ? '' : 'btn-ghost'}" data-metric-time="${t.id}">${t.label}</button>`).join('')}
          </div>
        </div>
        <div id="metric-time-custom" ${isCustom ? '' : 'style="display:none;"'}>
          <div style="display:flex;gap:12px;flex-wrap:wrap;">
            <div class="field"><label class="label">开始</label><input class="input input-sm" type="datetime-local" id="metric-start" value="${escAttr(state.startTime || '')}" /></div>
            <div class="field"><label class="label">结束</label><input class="input input-sm" type="datetime-local" id="metric-end" value="${escAttr(state.endTime || '')}" /></div>
          </div>
        </div>

        <h2 class="card-title" style="font-size:13px;margin-top:12px;">数据源与筛选</h2>
        <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:flex-end;">
          <div class="field" style="min-width:140px;">
            <label class="label">数据源</label>
            <select class="input input-sm" id="metric-source" ${isRank ? 'disabled' : ''}>
              ${METRIC_SOURCES.map((s) => `<option value="${s.id}"${state.source === s.id ? ' selected' : ''}>${s.label}</option>`).join('')}
            </select>
          </div>
          <div class="field" style="min-width:140px;">
            <label class="label">服务</label>
            <select class="input input-sm" id="metric-service">
              <option value="">全部</option>
              ${SERVICE_NAMES.map((s) => `<option value="${s}"${state.serviceName === s ? ' selected' : ''}>${s}</option>`).join('')}
            </select>
          </div>
          <div class="field" style="min-width:160px;">
            <label class="label">URI 前缀</label>
            <input class="input input-sm" type="text" id="metric-api" value="${escAttr(state.apiPrefix)}" placeholder="/api/v1/..." />
          </div>
          ${isQps ? `<div class="field" style="min-width:100px;"><label class="label">QPS 间隔(s)</label><input class="input input-sm" type="number" id="metric-interval" value="${state.interval}" min="1" max="3600" /></div>` : ''}
        </div>

        ${isRank ? `<div class="field" style="margin-top:8px;max-width:120px;"><label class="label">Top N</label><input class="input input-sm" type="number" id="metric-topn" value="${state.topN}" min="1" max="50" /></div>` : ''}

        ${METRIC_GROUPS.map((g) => `
          <h2 class="card-title" style="font-size:13px;margin-top:12px;">${g.title}</h2>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">${g.metrics.map((m) => `<button class="btn btn-sm ${state.selectedMetric === m.id ? '' : 'btn-ghost'}" data-metric-id="${m.id}" title="${escAttr(m.desc)}">${m.label}</button>`).join('')}</div>
        `).join('')}

        ${metricDef ? `<div style="margin-top:8px;padding:8px 12px;background:rgba(99,149,241,0.05);border-radius:6px;"><strong style="font-size:13px;">${esc(metricDef.label)}</strong><p class="text-muted" style="font-size:12px;">${esc(metricDef.desc)}</p></div>` : ''}

        <div style="display:flex;gap:8px;margin-top:12px;">
          <button class="btn btn-sm" id="metric-query-btn">查询</button>
        </div>
        <div id="metric-result" style="margin-top:12px;"></div>
      </div>

      <!-- Threshold Section -->
      <div class="card">
        <h2 class="card-title">告警阈值配置</h2>
        <p class="text-muted" style="font-size:12px;margin-bottom:12px;">供指标监控与告警判定使用；修改后即时生效。</p>
        <div id="threshold-content">${loadingHtml('加载阈值…')}</div>
      </div>
    `;

    bindControls();
    loadThresholds();
  }

  function bindControls() {
    contentEl.querySelectorAll('[data-metric-mode]').forEach((btn) => {
      btn.addEventListener('click', () => { state.timeMode = btn.dataset.metricMode; renderPanel(); });
    });
    contentEl.querySelectorAll('[data-metric-time]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.timeRange = btn.dataset.metricTime;
        state.source = suggestMetricSource(state.selectedMetric, state.timeRange, state.source);
        renderPanel();
      });
    });
    contentEl.querySelector('#metric-start')?.addEventListener('input', (e) => { state.startTime = e.target.value; });
    contentEl.querySelector('#metric-end')?.addEventListener('input', (e) => { state.endTime = e.target.value; });
    contentEl.querySelector('#metric-source')?.addEventListener('change', (e) => { state.source = e.target.value; });
    contentEl.querySelector('#metric-service')?.addEventListener('change', (e) => { state.serviceName = e.target.value; });
    contentEl.querySelector('#metric-api')?.addEventListener('input', (e) => { state.apiPrefix = e.target.value; });
    contentEl.querySelector('#metric-interval')?.addEventListener('input', (e) => { state.interval = Number(e.target.value) || 60; });
    contentEl.querySelector('#metric-topn')?.addEventListener('input', (e) => { state.topN = Number(e.target.value) || 10; });

    contentEl.querySelectorAll('[data-metric-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.selectedMetric = btn.dataset.metricId;
        state.source = suggestMetricSource(state.selectedMetric, state.timeRange, state.source);
        renderPanel();
      });
    });

    contentEl.querySelector('#metric-query-btn')?.addEventListener('click', runQuery);
  }

  async function runQuery() {
    const resultEl = contentEl.querySelector('#metric-result');
    if (!resultEl) return;
    resultEl.innerHTML = loadingHtml('查询中…');

    const metricDef = getMetricDef(state.selectedMetric);
    const query = buildMetricQueryParams(state);

    try {
      const res = await apiRequest('GET', '/api/v1/log/metrics', { query });
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { resultEl.innerHTML = errorHtml(res.data?.message || '查询失败'); return; }

      const formatted = formatMetricValue(metricDef, data.value);
      let valueHtml;

      if (formatted.isRank && formatted.rows) {
        if (!formatted.rows.length) {
          valueHtml = '<p class="text-muted">该时间范围内无排行数据。</p>';
        } else {
          const isSlowestApi = state.selectedMetric === 'slowest_api';
          valueHtml = `
            <div class="table-wrap">
              <table class="table">
                <thead><tr>${isSlowestApi ? '<th>URI</th><th>最大耗时</th>' : '<th>IP</th><th>次数</th>'}</tr></thead>
                <tbody>${formatted.rows.map((row) => `
                  <tr>
                    <td style="word-break:break-all;font-size:12px;">${esc(isSlowestApi ? (row.uri ?? '—') : (row.client_ip ?? '—'))}</td>
                    <td>${esc(isSlowestApi ? Math.round(Number(row.max_cost_ms ?? 0)) + ' ms' : Number(row.cnt ?? 0).toLocaleString())}</td>
                  </tr>`).join('')}</tbody>
              </table>
            </div>`;
        }
      } else {
        valueHtml = `<p style="font-size:20px;font-weight:700;color:var(--accent);">${esc(formatted.display)}</p>`;
      }

      resultEl.innerHTML = `
        <div style="padding:12px;background:rgba(99,149,241,0.05);border-radius:8px;">
          <strong style="font-size:14px;">${esc(metricDef?.label ?? data.metric)}</strong>
          ${valueHtml}
          <p class="text-muted" style="font-size:11px;margin-top:4px;">${formatTs(data.start_time)} — ${formatTs(data.end_time)} · source=${esc(data.source || 'raw')}</p>
        </div>`;
    } catch (err) {
      resultEl.innerHTML = errorHtml(err.message || '查询失败');
    }
  }

  async function loadThresholds() {
    const thresholdEl = contentEl.querySelector('#threshold-content');
    if (!thresholdEl) return;

    try {
      const res = await apiRequest('GET', '/api/v1/log/metrics/config');
      const data = res.data?.code === 0 ? res.data.data : null;
      if (!data) { thresholdEl.innerHTML = errorHtml(res.data?.message || '加载失败'); return; }

      const configs = data.configs || [];
      if (!configs.length) { thresholdEl.innerHTML = '<p class="text-muted">暂无阈值配置。</p>'; return; }

      thresholdEl.innerHTML = `
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>配置项</th><th>阈值</th><th>级别</th><th>操作</th></tr></thead>
            <tbody>
              ${configs.map((row) => {
                const key = row.config_key ?? row.configKey ?? '';
                const label = THRESHOLD_KEY_LABELS[key] ?? key;
                return `
                <tr>
                  <td><strong>${esc(label)}</strong><br/><code style="font-size:10px;">${esc(key)}</code></td>
                  <td><input class="input input-sm" type="number" step="any" value="${escAttr(String(row.threshold_value ?? row.thresholdValue ?? ''))}" data-th-key="${escAttr(key)}" style="width:100px;" /></td>
                  <td>
                    <select class="input input-sm" data-th-severity="${escAttr(key)}" style="width:100px;">
                      <option value="WARN"${(row.severity ?? 'WARN') === 'WARN' ? ' selected' : ''}>WARN</option>
                      <option value="NORMAL"${(row.severity ?? 'WARN') === 'NORMAL' ? ' selected' : ''}>NORMAL</option>
                    </select>
                  </td>
                  <td>
                    <button class="btn btn-sm btn-ghost" data-th-save="${escAttr(key)}">保存</button>
                    <span class="text-muted" data-th-msg="${escAttr(key)}" style="font-size:11px;margin-left:6px;"></span>
                  </td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      `;

      thresholdEl.querySelectorAll('[data-th-save]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const key = btn.dataset.thSave;
          const valueInput = thresholdEl.querySelector(`[data-th-key="${key}"]`);
          const severitySelect = thresholdEl.querySelector(`[data-th-severity="${key}"]`);
          const msgEl = thresholdEl.querySelector(`[data-th-msg="${key}"]`);
          const thresholdValue = Number(valueInput?.value);

          if (valueInput && (valueInput.value === '' || Number.isNaN(thresholdValue))) {
            if (msgEl) msgEl.innerHTML = '<span style="color:var(--danger);">请输入有效数值</span>';
            return;
          }

          btn.disabled = true;
          if (msgEl) msgEl.textContent = '保存中…';

          try {
            const r = await apiRequest('PUT', '/api/v1/log/metrics/config', {
              body: { config_key: key, threshold_value: thresholdValue, severity: severitySelect?.value ?? 'WARN' },
            });
            if (r.data?.code === 0) {
              if (msgEl) msgEl.innerHTML = '<span style="color:var(--success);">已保存</span>';
              showToast('阈值已更新', 'success');
            } else {
              if (msgEl) msgEl.innerHTML = `<span style="color:var(--danger);">${esc(r.data?.message || '保存失败')}</span>`;
            }
          } catch (err) {
            if (msgEl) msgEl.innerHTML = `<span style="color:var(--danger);">${esc(err.message || '请求失败')}</span>`;
          } finally {
            btn.disabled = false;
          }
        });
      });
    } catch (err) {
      thresholdEl.innerHTML = errorHtml(err.message || '加载失败');
    }
  }
}
