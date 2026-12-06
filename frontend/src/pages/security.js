/**
 * Security page — change password, reset password, bind credential, deregister, logout.
 */
import { apiRequest, clearSession } from '../api/client.js';
import { navigateTo } from '../router.js';
import { showToast, esc, escAttr, showFormMsg, confirmDialog } from '../components/ui.js';

export function renderSecurityPage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">账号安全</h1>
        <p class="page-subtitle">密码管理、账号绑定与注销</p>
      </div>
    </div>

    <!-- Change Password -->
    <div class="card">
      <h2 class="card-title" style="margin-bottom:12px;">修改密码</h2>
      <p class="text-muted" style="margin-bottom:16px;">修改成功后当前会话仍有效。</p>
      <form id="sec-pwd-form">
        <div class="field">
          <label class="label" for="sec-old-pwd">旧密码</label>
          <input class="input" id="sec-old-pwd" type="password" autocomplete="current-password" />
        </div>
        <div class="field">
          <label class="label" for="sec-new-pwd">新密码</label>
          <input class="input" id="sec-new-pwd" type="password" autocomplete="new-password" minlength="6" placeholder="至少 6 位" />
        </div>
        <div style="display:flex;align-items:center;gap:12px;">
          <button type="submit" class="btn btn-sm">修改密码</button>
          <span class="form-msg" id="sec-pwd-msg" style="display:none;"></span>
        </div>
      </form>
    </div>

    <!-- Reset Password (forgot) -->
    <div class="card">
      <h2 class="card-title" style="margin-bottom:12px;">重置密码（忘记密码）</h2>
      <p class="text-muted" style="margin-bottom:16px;">通过邮箱验证码设置新密码。</p>
      <form id="sec-reset-form">
        <div class="field">
          <label class="label" for="sec-reset-email">邮箱</label>
          <input class="input" id="sec-reset-email" type="email" placeholder="you@example.com" autocomplete="email" />
        </div>
        <div class="field">
          <label class="label" for="sec-reset-code">验证码</label>
          <div style="display:flex;gap:8px;">
            <input class="input" id="sec-reset-code" type="text" inputmode="numeric" maxlength="8" placeholder="6 位验证码" style="flex:1;" />
            <button type="button" class="btn btn-sm btn-ghost" id="sec-reset-send" style="flex-shrink:0;">获取验证码</button>
          </div>
        </div>
        <div class="field">
          <label class="label" for="sec-reset-new-pwd">新密码</label>
          <input class="input" id="sec-reset-new-pwd" type="password" autocomplete="new-password" minlength="6" placeholder="至少 6 位" />
        </div>
        <div style="display:flex;align-items:center;gap:12px;">
          <button type="submit" class="btn btn-sm">重置密码</button>
          <span class="form-msg" id="sec-reset-msg" style="display:none;"></span>
        </div>
      </form>
    </div>

    <!-- Bind Credential -->
    <div class="card">
      <h2 class="card-title" style="margin-bottom:12px;">绑定凭据</h2>
      <p class="text-muted" style="margin-bottom:16px;">为当前账号绑定额外的登录方式。</p>
      <form id="sec-bind-form">
        <div class="field">
          <label class="label" for="sec-bind-type">凭据类型</label>
          <select class="input" id="sec-bind-type">
            <option value="EMAIL">EMAIL</option>
            <option value="PHONE">PHONE</option>
            <option value="USERNAME">USERNAME</option>
          </select>
        </div>
        <div class="field">
          <label class="label" for="sec-bind-value">凭据值</label>
          <input class="input" id="sec-bind-value" type="text" placeholder="邮箱/手机号/用户名" />
        </div>
        <div class="field">
          <label class="label" for="sec-bind-pwd">当前密码（可选）</label>
          <input class="input" id="sec-bind-pwd" type="password" autocomplete="current-password" placeholder="留空跳过" />
        </div>
        <div style="display:flex;align-items:center;gap:12px;">
          <button type="submit" class="btn btn-sm">绑定</button>
          <span class="form-msg" id="sec-bind-msg" style="display:none;"></span>
        </div>
      </form>
    </div>

    <!-- Danger Zone -->
    <div class="card" style="border-color:rgba(248,113,113,0.3);">
      <h2 class="card-title" style="margin-bottom:12px;color:var(--danger);">危险操作</h2>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn btn-sm btn-ghost" id="sec-logout-all">登出所有其他会话</button>
        <button type="button" class="btn btn-sm btn-danger" id="sec-deregister">注销账号</button>
      </div>
      <span class="form-msg" id="sec-danger-msg" style="display:none;"></span>
    </div>
  `;

  bindEvents(container);
}

function bindEvents(container) {
  // Change password
  container.querySelector('#sec-pwd-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const msgEl = container.querySelector('#sec-pwd-msg');
    const oldPassword = container.querySelector('#sec-old-pwd')?.value ?? '';
    const newPassword = container.querySelector('#sec-new-pwd')?.value ?? '';
    if (newPassword.length < 6) { showFormMsg(msgEl, '新密码至少 6 位', false); return; }
    try {
      const r = await apiRequest('PUT', '/api/v1/password', { body: { oldPassword, newPassword } });
      if (r.data?.code === 0) {
        showFormMsg(msgEl, '密码已修改', true);
        showToast('密码修改成功', 'success');
        container.querySelector('#sec-old-pwd').value = '';
        container.querySelector('#sec-new-pwd').value = '';
      } else {
        showFormMsg(msgEl, r.data?.message || '修改失败', false);
      }
    } catch (err) {
      showFormMsg(msgEl, err.message || '请求失败', false);
    }
  });

  // Reset password: send code
  let resetCountdown = null;
  container.querySelector('#sec-reset-send')?.addEventListener('click', async () => {
    const btn = container.querySelector('#sec-reset-send');
    const email = container.querySelector('#sec-reset-email')?.value.trim();
    if (!email) { showToast('请输入邮箱', 'warning'); return; }

    btn.disabled = true;
    try {
      const res = await apiRequest('POST', '/api/v1/password/reset/email_code', { body: { email } });
      if (res.data?.code === 0) {
        showToast('验证码已发送', 'success');
        let cd = 60;
        btn.textContent = `${cd}s 后重试`;
        resetCountdown = setInterval(() => {
          cd--;
          if (cd <= 0) {
            clearInterval(resetCountdown);
            btn.disabled = false;
            btn.textContent = '获取验证码';
          } else {
            btn.textContent = `${cd}s 后重试`;
          }
        }, 1000);
      } else {
        showToast(res.data?.message || '发送失败', 'error');
        btn.disabled = false;
      }
    } catch (err) {
      showToast(err.message || '网络错误', 'error');
      btn.disabled = false;
    }
  });

  // Reset password form submit
  container.querySelector('#sec-reset-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const msgEl = container.querySelector('#sec-reset-msg');
    const email = container.querySelector('#sec-reset-email')?.value.trim();
    const code = container.querySelector('#sec-reset-code')?.value.trim();
    const newPassword = container.querySelector('#sec-reset-new-pwd')?.value ?? '';
    if (!email || !code) { showFormMsg(msgEl, '请填写邮箱和验证码', false); return; }
    if (newPassword.length < 6) { showFormMsg(msgEl, '新密码至少 6 位', false); return; }
    try {
      const r = await apiRequest('POST', '/api/v1/password/reset', { body: { email, code, newPassword } });
      if (r.data?.code === 0) {
        showFormMsg(msgEl, '密码已重置，请使用新密码登录', true);
        showToast('密码重置成功', 'success');
      } else {
        showFormMsg(msgEl, r.data?.message || '重置失败', false);
      }
    } catch (err) {
      showFormMsg(msgEl, err.message || '请求失败', false);
    }
  });

  // Bind credential
  container.querySelector('#sec-bind-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const msgEl = container.querySelector('#sec-bind-msg');
    const credentialType = container.querySelector('#sec-bind-type')?.value;
    const credential = container.querySelector('#sec-bind-value')?.value.trim();
    const password = container.querySelector('#sec-bind-pwd')?.value || undefined;
    if (!credential) { showFormMsg(msgEl, '请输入凭据值', false); return; }
    try {
      const body = { credentialType, credential };
      if (password) body.password = password;
      const r = await apiRequest('POST', '/api/v1/account/bind', { body });
      if (r.data?.code === 0) {
        showFormMsg(msgEl, '绑定成功', true);
        showToast('凭据绑定成功', 'success');
        container.querySelector('#sec-bind-value').value = '';
        container.querySelector('#sec-bind-pwd').value = '';
      } else {
        showFormMsg(msgEl, r.data?.message || '绑定失败', false);
      }
    } catch (err) {
      showFormMsg(msgEl, err.message || '请求失败', false);
    }
  });

  // Logout all other sessions
  container.querySelector('#sec-logout-all')?.addEventListener('click', async () => {
    const ok = await confirmDialog('登出其他会话', '确定登出除当前会话外的所有其他会话？');
    if (!ok) return;
    try {
      const r = await apiRequest('DELETE', '/api/v1/sessions', { query: { scope: 'others' } });
      if (r.data?.code === 0) {
        showToast('已登出其他所有会话', 'success');
      } else {
        showToast(r.data?.message || '操作失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  });

  // Deregister
  container.querySelector('#sec-deregister')?.addEventListener('click', async () => {
    const ok = await confirmDialog('注销账号', '注销后账号将无法登录，所有会话立即失效。确定继续？');
    if (!ok) return;
    try {
      const r = await apiRequest('POST', '/api/v1/deregister');
      if (r.data?.code === 0) {
        showToast('账号已注销', 'info');
        clearSession();
        navigateTo('/login');
      } else {
        showToast(r.data?.message || '注销失败', 'error');
      }
    } catch (err) {
      showToast(err.message || '请求失败', 'error');
    }
  });
}
