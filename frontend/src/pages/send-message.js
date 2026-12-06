/**
 * Send Message page — compose and send messages.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, loadingHtml, errorHtml, showFormMsg } from '../components/ui.js';

export function renderSendMessagePage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">发送消息</h1>
        <p class="page-subtitle">选择模板、渠道和接收人，即时发送消息</p>
      </div>
    </div>
    <div id="send-content">${loadingHtml('加载模板列表…')}</div>
  `;

  const contentEl = container.querySelector('#send-content');
  let templates = [];

  loadTemplates();

  async function loadTemplates() {
    try {
      const res = await apiRequest('GET', '/api/v1/templates', { query: { page: 1, size: 100 } });
      const data = res.data?.code === 0 ? res.data.data : null;
      templates = (data?.list || []).filter((t) => t.status === 'ACTIVE');
      renderForm();
    } catch (err) {
      contentEl.innerHTML = errorHtml(err.message || '加载模板失败');
    }
  }

  function renderForm() {
    if (!templates.length) {
      contentEl.innerHTML = '<p class="text-muted">暂无可用模板。请先在"模板管理"中创建并激活模板。</p>';
      return;
    }

    const firstTpl = templates[0];
    const vars = extractVars(firstTpl.content || '');

    contentEl.innerHTML = `
      <div class="card">
        <h2 class="card-title" style="margin-bottom:16px;">发送消息</h2>
        <form id="send-form">
          <!-- Send mode toggle -->
          <div class="field">
            <label class="label">发送模式</label>
            <div class="tabs tabs--nested" style="margin-bottom:0;">
              <button type="button" class="tab active" data-send-mode="instant">即时发送</button>
              <button type="button" class="tab" data-send-mode="scheduled">定时发送</button>
            </div>
          </div>

          <!-- Scheduled time (hidden by default) -->
          <div class="field hidden" id="send-scheduled-wrap">
            <label class="label" for="send-scheduled-at">发送时间</label>
            <input class="input" id="send-scheduled-at" type="datetime-local" />
          </div>

          <!-- Template selection -->
          <div class="field">
            <label class="label" for="send-template">
              消息模板
              <button type="button" class="btn btn-sm btn-ghost" id="send-refresh-tpls" title="刷新模板列表" style="margin-left:8px;padding:2px 8px;font-size:11px;">🔄 刷新</button>
            </label>
            <select class="input" id="send-template">
              ${templates.map((t) => `<option value="${t.templateId ?? t.id}" data-channel="${escAttr(t.channelType)}" data-content="${escAttr(t.content || '')}">${esc(t.name)} (${esc(t.channelType)})</option>`).join('')}
            </select>
          </div>

          <!-- Channel -->
          <div class="field">
            <label class="label" for="send-channel">渠道</label>
            <select class="input" id="send-channel">
              <option value="IN_APP">IN_APP（站内信）</option>
              <option value="EMAIL">EMAIL（邮件）</option>
              <option value="TENCENT_SMS">TENCENT_SMS（短信 — 501 未实现）</option>
            </select>
          </div>

          <!-- Receiver -->
          <div class="field">
            <label class="label" for="send-receiver">接收人</label>
            <input class="input" id="send-receiver" type="text" placeholder="IN_APP: userId · EMAIL: 邮箱地址 · SMS: 手机号" />
          </div>

          <!-- Variables -->
          <div id="send-vars-section">
            ${vars.length ? `
              <div style="margin-bottom:12px;">
                <span style="font-size:12px;color:var(--text-dim);">模板变量</span>
                ${vars.map((v) => `
                  <div class="field" style="margin-top:6px;">
                    <label class="label" for="send-var-${v}">\${${esc(v)}}</label>
                    <input class="input" id="send-var-${v}" type="text" placeholder="输入 ${esc(v)} 的值" />
                  </div>
                `).join('')}
              </div>
            ` : '<p class="text-muted" style="margin-bottom:12px;">此模板无需变量</p>'}
          </div>

          <!-- Submit -->
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn">发送消息</button>
            <span class="form-msg" id="send-msg" style="display:none;"></span>
          </div>
        </form>
      </div>

      <!-- Preview -->
      <div class="card" id="send-preview-card">
        <h2 class="card-title" style="margin-bottom:8px;">模板预览</h2>
        <pre id="send-preview" style="font-size:13px;color:var(--text-muted);white-space:pre-wrap;word-break:break-word;">${esc(firstTpl.content || '—')}</pre>
      </div>
    `;

    bindForm();
  }

  function bindForm() {
    const templateSelect = contentEl.querySelector('#send-template');
    const channelSelect = contentEl.querySelector('#send-channel');
    const form = contentEl.querySelector('#send-form');
    const previewEl = contentEl.querySelector('#send-preview');
    const scheduledWrap = contentEl.querySelector('#send-scheduled-wrap');
    const scheduledInput = contentEl.querySelector('#send-scheduled-at');

    let sendMode = 'instant';

    // Mode toggle
    contentEl.querySelectorAll('[data-send-mode]').forEach((tab) => {
      tab.addEventListener('click', () => {
        sendMode = tab.dataset.sendMode;
        contentEl.querySelectorAll('[data-send-mode]').forEach((t) => t.classList.toggle('active', t === tab));
        scheduledWrap?.classList.toggle('hidden', sendMode !== 'scheduled');
        // Set default scheduled time to 1 hour from now
        if (sendMode === 'scheduled' && scheduledInput && !scheduledInput.value) {
          const dt = new Date(Date.now() + 3600000);
          scheduledInput.value = dt.toISOString().slice(0, 16);
        }
      });
    });

    // Update channel and preview when template changes
    templateSelect?.addEventListener('change', () => {
      const opt = templateSelect.selectedOptions[0];
      if (opt) {
        const channel = opt.dataset.channel;
        if (channel) channelSelect.value = channel;
        const content = opt.dataset.content || '';
        if (previewEl) previewEl.textContent = content;
        // Rebuild variable inputs
        refreshVarInputs(content);
      }
    });

    // Set initial channel
    const firstOpt = templateSelect?.selectedOptions[0];
    if (firstOpt && channelSelect) {
      channelSelect.value = firstOpt.dataset.channel || 'IN_APP';
    }

    // Refresh templates button
    contentEl.querySelector('#send-refresh-tpls')?.addEventListener('click', async () => {
      const btn = contentEl.querySelector('#send-refresh-tpls');
      if (btn) btn.disabled = true;
      try {
        const res = await apiRequest('GET', '/api/v1/templates', { query: { page: 1, size: 100 } });
        const data = res.data?.code === 0 ? res.data.data : null;
        templates = (data?.list || []).filter((t) => t.status === 'ACTIVE');
        renderForm();
      } catch (err) {
        showToast('刷新模板失败: ' + (err.message || '网络错误'), 'error');
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = contentEl.querySelector('#send-msg');
      const templateId = Number(templateSelect?.value);
      const channelType = channelSelect?.value;
      const receiver = contentEl.querySelector('#send-receiver')?.value.trim();

      if (!templateId) { showFormMsg(msgEl, '请选择模板', false); return; }
      if (!receiver) { showFormMsg(msgEl, '请填写接收人', false); return; }
      if (channelType === 'TENCENT_SMS') { showFormMsg(msgEl, '短信功能开发中（501）', false); return; }

      // Validate scheduled time
      if (sendMode === 'scheduled') {
        const scheduledAt = scheduledInput?.value;
        if (!scheduledAt) { showFormMsg(msgEl, '请选择发送时间', false); return; }
        const dt = new Date(scheduledAt);
        if (dt <= new Date()) { showFormMsg(msgEl, '发送时间必须在未来', false); return; }
      }

      // Collect variables
      const variables = {};
      const content = templateSelect?.selectedOptions[0]?.dataset.content || '';
      const varNames = extractVars(content);
      varNames.forEach((v) => {
        const val = contentEl.querySelector(`#send-var-${v}`)?.value.trim();
        if (val) variables[v] = val;
      });

      const body = {
        templateId,
        channelType,
        receiver,
        variables: Object.keys(variables).length > 0 ? variables : undefined,
      };

      // Add scheduled time
      const apiPath = sendMode === 'scheduled' ? '/api/v1/send/scheduled' : '/api/v1/send/instant';
      if (sendMode === 'scheduled') {
        body.scheduledAt = scheduledInput?.value;
      }

      try {
        const r = await apiRequest('POST', apiPath, { body });
        if (r.data?.code === 0) {
          const msg = sendMode === 'scheduled' ? '定时消息已创建' : '消息已发送';
          showFormMsg(msgEl, msg, true);
          showToast(msg + '成功', 'success');
          // Reset form for scheduled
          if (sendMode === 'scheduled') {
            if (scheduledInput) scheduledInput.value = '';
          }
        } else if (r.data?.code === 501) {
          showFormMsg(msgEl, '功能开发中，敬请期待', false);
        } else {
          showFormMsg(msgEl, r.data?.message || '发送失败', false);
        }
      } catch (err) {
        showFormMsg(msgEl, err.message || '请求失败', false);
      }
    });
  }

  function refreshVarInputs(content) {
    const section = contentEl.querySelector('#send-vars-section');
    if (!section) return;
    const vars = extractVars(content);
    if (!vars.length) {
      section.innerHTML = '<p class="text-muted" style="margin-bottom:12px;">此模板无需变量</p>';
      return;
    }
    section.innerHTML = `
      <div style="margin-bottom:12px;">
        <span style="font-size:12px;color:var(--text-dim);">模板变量</span>
        ${vars.map((v) => `
          <div class="field" style="margin-top:6px;">
            <label class="label" for="send-var-${v}">\${${esc(v)}}</label>
            <input class="input" id="send-var-${v}" type="text" placeholder="输入 ${esc(v)} 的值" />
          </div>
        `).join('')}
      </div>`;
  }
}

/** Extract ${varName} placeholders from template content. */
function extractVars(content) {
  const re = /\$\{(\w+)\}/g;
  const vars = new Set();
  let m;
  while ((m = re.exec(content || '')) !== null) vars.add(m[1]);
  return [...vars];
}
