/**
 * Login / Register / Password Reset / OAuth page.
 * Full-screen layout (hides shell sidebar + header).
 */
import { apiRequest, session, refreshSession, onSessionChange } from '../api/client.js';
import { navigateTo } from '../router.js';
import { showToast } from '../components/ui.js';
import { getOrCreateDeviceId } from '../api/device-id.js';

const EMAIL_RE =
  /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$/;
const COUNTDOWN_SEC = 60;

function withDeviceId(body) {
  return { ...body, deviceId: getOrCreateDeviceId() };
}

function esc(str) {
  return String(str ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escAttr(str) {
  return esc(str).replace(/"/g, '&quot;');
}

export function renderLoginPage(container) {
  // Full-screen login: hide sidebar+header via CSS class
  const shell = document.querySelector('.shell');
  if (shell) shell.classList.add('shell-login');

  container.innerHTML = `
    <div class="login-wrap">
      <div class="login-card">
        <div class="login-logo">◈</div>
        <h1 class="login-title" id="login-title">欢迎</h1>
        <p class="login-sub" id="login-sub">邮箱登录或注册 DevOps 平台</p>

        <p class="login-back-wrap hidden" id="login-back-wrap">
          <button type="button" class="btn btn-ghost btn-sm" id="login-back-btn">← 返回登录</button>
        </p>

        <div class="tabs login-tabs" id="login-tabs" role="tablist">
          <button type="button" class="tab active" data-intent="login">登录</button>
          <button type="button" class="tab" data-intent="register">注册</button>
        </div>

        <div class="login-mode-switch" id="login-mode-switch">
          <button type="button" class="btn btn-sm btn-ghost login-mode-btn active" data-mode="password">邮箱 + 密码</button>
          <button type="button" class="btn btn-sm btn-ghost login-mode-btn" data-mode="code">邮箱 + 验证码</button>
        </div>

        <div class="login-steps hidden" id="login-steps" aria-hidden="true">
          <span class="login-step-dot active" data-step="email">1</span>
          <span class="login-step-line"></span>
          <span class="login-step-dot" data-step="code">2</span>
        </div>
        <p class="login-step-label hidden" id="login-step-label"></p>

        <form class="login-form" id="login-form" novalidate>
          <div id="login-panel"></div>
          <div class="login-actions" id="login-actions"></div>
        </form>

        <div class="login-status" id="login-status" role="status"></div>

        <div class="login-divider" id="login-oauth-divider">
          <span class="login-divider-text">第三方登录</span>
        </div>
        <div class="login-oauth-btns" id="login-oauth-btns">
          <button type="button" class="btn btn-ghost login-oauth-btn" data-provider="feishu">
            📄 飞书登录
          </button>
          <button type="button" class="btn btn-ghost login-oauth-btn" data-provider="wechat">
            💬 微信登录
          </button>
        </div>
      </div>
    </div>
  `;

  bindLogin(container);

  // If already logged in, redirect
  if (session.userId != null) {
    navigateTo('/home/profile');
  }

  // Listen for session change (e.g., after OAuth callback refresh)
  const unsub = onSessionChange(() => {
    if (session.userId != null) {
      unsub();
      navigateTo('/home/profile');
    }
  });
}

function bindLogin(container) {
  let intent = 'login';
  let mode = 'password';
  let wizardStep = 'email';
  let countdownTimer = null;
  let pendingEmail = '';
  let pendingCode = '';

  const tabs = container.querySelectorAll('#login-tabs .tab');
  const tabsWrap = container.querySelector('#login-tabs');
  const modeSwitch = container.querySelector('#login-mode-switch');
  const modeBtns = container.querySelectorAll('.login-mode-btn');
  const stepsEl = container.querySelector('#login-steps');
  const stepLabelEl = container.querySelector('#login-step-label');
  const panelEl = container.querySelector('#login-panel');
  const actionsEl = container.querySelector('#login-actions');
  const form = container.querySelector('#login-form');
  const statusEl = container.querySelector('#login-status');
  const titleEl = container.querySelector('#login-title');
  const subEl = container.querySelector('#login-sub');
  const backWrap = container.querySelector('#login-back-wrap');
  const backBtn = container.querySelector('#login-back-btn');

  function showStatus(message, type = 'info') {
    statusEl.textContent = message;
    statusEl.className = `login-status visible ${type}`;
  }

  function clearStatus() {
    statusEl.className = 'login-status';
    statusEl.textContent = '';
  }

  function exitReset() {
    intent = 'login'; mode = 'password'; wizardStep = 'email';
    pendingEmail = ''; pendingCode = '';
    tabs.forEach((t) => t.classList.toggle('active', t.dataset.intent === 'login'));
    renderPanel();
  }

  function bindPasswordToggles(root) {
    root.querySelectorAll('.login-pwd-toggle').forEach((btn) => {
      btn.addEventListener('click', () => {
        const input = root.querySelector(`#${btn.dataset.target}`);
        if (!input) return;
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.textContent = show ? '🙈' : '👁';
      });
    });
  }

  function passwordFieldHtml(id, label, autocomplete = 'new-password') {
    return `
      <div class="field">
        <label class="label" for="${id}">${label}</label>
        <div class="login-pwd-row">
          <input class="input" id="${id}" type="password" autocomplete="${autocomplete}" minlength="6" placeholder="至少 6 位" />
          <button type="button" class="login-pwd-toggle" data-target="${id}" aria-label="显示或隐藏密码">👁</button>
        </div>
      </div>`;
  }

  function getEmailFromForm() {
    const el = panelEl.querySelector('#login-email');
    return el ? el.value.trim().toLowerCase() : pendingEmail;
  }

  function validateEmail(email) {
    if (!email) { showStatus('请输入邮箱', 'error'); return false; }
    if (!EMAIL_RE.test(email)) { showStatus('邮箱格式无效', 'error'); return false; }
    return true;
  }

  function updateChrome() {
    const isReset = intent === 'reset';
    tabsWrap.classList.toggle('hidden', isReset);
    modeSwitch.classList.toggle('hidden', isReset);
    backWrap.classList.toggle('hidden', !isReset);
    titleEl.textContent = isReset ? '重置密码' : '欢迎';
    subEl.textContent = isReset ? '通过邮箱验证码设置新密码' : '邮箱登录或注册 DevOps 平台';
  }

  function updateStepIndicator() {
    const showSteps = (intent === 'register' && mode === 'code') || intent === 'reset';
    stepsEl.classList.toggle('hidden', !showSteps);
    stepLabelEl.classList.toggle('hidden', !showSteps);
    if (!showSteps) return;

    const labels = intent === 'reset'
      ? { email: '步骤 1：输入邮箱并获取验证码', code: '步骤 2：填写邮箱验证码', setPassword: '步骤 3：设置新密码' }
      : { email: '步骤 1：输入邮箱并获取验证码', code: '步骤 2：填写邮箱验证码' };
    stepLabelEl.textContent = labels[wizardStep] ?? '';

    const order = intent === 'reset' ? ['email', 'code', 'setPassword'] : ['email', 'code'];
    const current = order.indexOf(wizardStep);
    stepsEl.querySelectorAll('.login-step-dot').forEach((dot) => {
      const idx = order.indexOf(dot.dataset.step);
      dot.classList.toggle('active', idx === current);
      dot.classList.toggle('done', idx < current);
    });
  }

  function renderPanel() {
    clearStatus();
    updateChrome();

    const isReg = intent === 'register';
    const isReset = intent === 'reset';
    const isPwd = mode === 'password';
    const isRegCodeWizard = isReg && !isPwd;
    const isResetWizard = isReset;

    if (isResetWizard && wizardStep === 'email') {
      panelEl.innerHTML = `<div class="field"><label class="label" for="login-email">邮箱</label><input class="input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email" value="${escAttr(pendingEmail)}" /></div>`;
      actionsEl.innerHTML = `<button type="button" class="btn" id="login-send-code">获取验证码</button>`;
    } else if (isResetWizard && wizardStep === 'code') {
      panelEl.innerHTML = `<div class="field"><label class="label">邮箱</label><input class="input" type="email" value="${escAttr(pendingEmail)}" disabled /></div><div class="field"><label class="label" for="login-code">验证码</label><input class="input" id="login-code" type="text" inputmode="numeric" maxlength="8" autocomplete="one-time-code" placeholder="6 位验证码" value="${escAttr(pendingCode)}" /></div>`;
      actionsEl.innerHTML = `<button type="button" class="btn btn-ghost" id="login-back">上一步</button><button type="button" class="btn" id="login-next">下一步</button>`;
    } else if (isResetWizard && wizardStep === 'setPassword') {
      panelEl.innerHTML = `<div class="field"><label class="label">邮箱</label><input class="input" type="email" value="${escAttr(pendingEmail)}" disabled /></div>${passwordFieldHtml('login-password', '新密码', 'new-password')}${passwordFieldHtml('login-password-confirm', '确认密码', 'new-password')}`;
      actionsEl.innerHTML = `<button type="button" class="btn btn-ghost" id="login-back">上一步</button><button type="submit" class="btn" id="login-submit">重置密码</button>`;
      bindPasswordToggles(panelEl);
    } else if (isRegCodeWizard && wizardStep === 'email') {
      panelEl.innerHTML = `<div class="field"><label class="label" for="login-email">邮箱</label><input class="input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email" value="${escAttr(pendingEmail)}" /></div>`;
      actionsEl.innerHTML = `<button type="button" class="btn" id="login-send-code">获取验证码</button>`;
    } else if (isRegCodeWizard && wizardStep === 'code') {
      panelEl.innerHTML = `<div class="field"><label class="label">邮箱</label><input class="input" type="email" value="${escAttr(pendingEmail)}" disabled /></div><div class="field"><label class="label" for="login-code">验证码</label><input class="input" id="login-code" type="text" inputmode="numeric" maxlength="8" autocomplete="one-time-code" placeholder="6 位验证码" value="${escAttr(pendingCode)}" /></div>`;
      actionsEl.innerHTML = `<button type="button" class="btn btn-ghost" id="login-back">上一步</button><button type="submit" class="btn" id="login-submit">完成注册</button>`;
    } else if (isReg && isPwd) {
      panelEl.innerHTML = `<div class="field"><label class="label" for="login-email">邮箱</label><input class="input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email" /></div>${passwordFieldHtml('login-password', '密码', 'new-password')}${passwordFieldHtml('login-password-confirm', '确认密码', 'new-password')}`;
      actionsEl.innerHTML = `<button type="submit" class="btn login-submit-btn" id="login-submit">注册</button>`;
      bindPasswordToggles(panelEl);
    } else if (!isReg && isPwd) {
      panelEl.innerHTML = `<div class="field"><label class="label" for="login-email">邮箱</label><input class="input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email" /></div>${passwordFieldHtml('login-password', '密码', 'current-password')}<p class="login-forgot-wrap"><button type="button" class="login-forgot-link" id="login-forgot">忘记密码？</button></p>`;
      actionsEl.innerHTML = `<button type="submit" class="btn login-submit-btn" id="login-submit">登录</button>`;
      bindPasswordToggles(panelEl);
    } else {
      panelEl.innerHTML = `<div class="field"><label class="label" for="login-email">邮箱</label><input class="input" id="login-email" type="email" placeholder="you@example.com" autocomplete="email" /></div><div class="field"><label class="label" for="login-code">验证码</label><div class="login-code-row"><input class="input" id="login-code" type="text" inputmode="numeric" maxlength="8" autocomplete="one-time-code" placeholder="6 位验证码" /><button type="button" class="btn btn-ghost btn-sm" id="login-send-code">获取验证码</button></div></div>`;
      actionsEl.innerHTML = `<button type="submit" class="btn login-submit-btn" id="login-submit">登录</button>`;
    }

    bindPanelActions();
    updateStepIndicator();
  }

  function startCountdown(btn) {
    let countdown = COUNTDOWN_SEC;
    btn.disabled = true;
    btn.textContent = `${countdown}s 后重试`;
    if (countdownTimer) clearInterval(countdownTimer);
    countdownTimer = setInterval(() => {
      countdown -= 1;
      if (countdown <= 0) {
        clearInterval(countdownTimer);
        countdownTimer = null;
        btn.disabled = false;
        btn.textContent = '获取验证码';
      } else {
        btn.textContent = `${countdown}s 后重试`;
      }
    }, 1000);
  }

  function bindPanelActions() {
    panelEl.querySelector('#login-forgot')?.addEventListener('click', () => {
      intent = 'reset'; wizardStep = 'email'; pendingEmail = ''; pendingCode = '';
      renderPanel();
    });

    const sendBtn = actionsEl.querySelector('#login-send-code') || panelEl.querySelector('#login-send-code');
    if (sendBtn) {
      const origClick = sendBtn.onclick;
      sendBtn.addEventListener('click', async () => {
        clearStatus();
        const email = getEmailFromForm();
        if (!validateEmail(email)) return;

        let path;
        if (intent === 'reset') path = '/api/v1/password/reset/email_code';
        else if (intent === 'register') path = '/api/v1/register';
        else path = '/api/v1/login';

        sendBtn.disabled = true;
        try {
          const res = await apiRequest('POST', path, { body: { email } });
          if (res.data?.code === 0) {
            pendingEmail = email;
            showStatus('验证码已发送，请查收邮件', 'success');
            startCountdown(sendBtn);
            if ((intent === 'register' && mode === 'code' && wizardStep === 'email') || (intent === 'reset' && wizardStep === 'email')) {
              wizardStep = 'code';
              renderPanel();
            }
          } else {
            showStatus(res.data?.message || '发送失败', 'error');
            sendBtn.disabled = false;
          }
        } catch (e) {
          showStatus(e.message || '网络错误', 'error');
          sendBtn.disabled = false;
        }
      });
    }

    actionsEl.querySelector('#login-back')?.addEventListener('click', () => {
      clearStatus();
      if (wizardStep === 'setPassword') wizardStep = 'code';
      else if (wizardStep === 'code') wizardStep = 'email';
      renderPanel();
    });

    actionsEl.querySelector('#login-next')?.addEventListener('click', () => {
      clearStatus();
      const code = panelEl.querySelector('#login-code')?.value.trim();
      if (!code) { showStatus('请输入验证码', 'error'); return; }
      pendingCode = code;
      wizardStep = 'setPassword';
      renderPanel();
    });
  }

  backBtn.addEventListener('click', exitReset);

  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      intent = tab.dataset.intent; wizardStep = 'email'; pendingEmail = ''; pendingCode = '';
      tabs.forEach((t) => t.classList.toggle('active', t === tab));
      renderPanel();
    });
  });

  modeBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      mode = btn.dataset.mode; wizardStep = 'email'; pendingEmail = ''; pendingCode = '';
      modeBtns.forEach((b) => b.classList.toggle('active', b === btn));
      renderPanel();
    });
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    clearStatus();

    const submitBtn = actionsEl.querySelector('#login-submit') || form.querySelector('#login-submit');
    if (submitBtn) submitBtn.disabled = true;

    try {
      if (intent === 'reset' && wizardStep === 'setPassword') {
        const pwdEl = panelEl.querySelector('#login-password');
        const confirmEl = panelEl.querySelector('#login-password-confirm');
        const newPassword = pwdEl?.value ?? '';
        const confirm = confirmEl?.value ?? '';
        if (!newPassword || newPassword.length < 6) { showStatus('密码长度不能少于 6 位', 'error'); return; }
        if (newPassword !== confirm) { showStatus('两次输入的密码不一致', 'error'); return; }

        const res = await apiRequest('POST', '/api/v1/password/reset', { body: { email: pendingEmail, code: pendingCode, newPassword } });
        if (res.data?.code === 0) {
          showStatus('密码已重置，请使用新密码登录', 'success');
          setTimeout(exitReset, 1500);
        } else {
          showStatus(res.data?.message || '重置失败', 'error');
        }
        return;
      }

      if (intent === 'register' && mode === 'code' && wizardStep === 'code') {
        const code = panelEl.querySelector('#login-code')?.value.trim();
        if (!code) { showStatus('请输入验证码', 'error'); return; }
        const res = await apiRequest('POST', '/api/v1/register', { body: withDeviceId({ email: pendingEmail, code }) });
        if (res.data?.code === 0) {
          showStatus(`注册成功`, 'success');
          await refreshSession();
          navigateTo('/home/profile');
        } else {
          showStatus(res.data?.message || '注册失败', 'error');
        }
        return;
      }

      const email = getEmailFromForm();
      if (!validateEmail(email)) return;

      if (intent === 'register' && mode === 'password') {
        const pwdEl = panelEl.querySelector('#login-password');
        const confirmEl = panelEl.querySelector('#login-password-confirm');
        const password = pwdEl?.value ?? '';
        const confirm = confirmEl?.value ?? '';
        if (!password || password.length < 6) { showStatus('密码长度不能少于 6 位', 'error'); return; }
        if (password !== confirm) { showStatus('两次输入的密码不一致', 'error'); return; }
        const res = await apiRequest('POST', '/api/v1/register', { body: withDeviceId({ email, password }) });
        if (res.data?.code === 0) {
          showStatus('注册成功', 'success');
          await refreshSession();
          navigateTo('/home/profile');
        } else {
          showStatus(res.data?.message || '注册失败', 'error');
        }
        return;
      }

      if (intent === 'login' && mode === 'password') {
        const pwdEl = panelEl.querySelector('#login-password');
        const password = pwdEl?.value ?? '';
        if (!password || password.length < 6) { showStatus('密码长度不能少于 6 位', 'error'); return; }
        const res = await apiRequest('POST', '/api/v1/login', { body: withDeviceId({ email, password }) });
        if (res.data?.code === 0) {
          showStatus('登录成功', 'success');
          await refreshSession();
          navigateTo('/home/profile');
        } else {
          showStatus(res.data?.message || '登录失败', 'error');
        }
        return;
      }

      if (intent === 'login' && mode === 'code') {
        const code = panelEl.querySelector('#login-code')?.value.trim();
        if (!code) { showStatus('请输入验证码', 'error'); return; }
        const res = await apiRequest('POST', '/api/v1/login', { body: withDeviceId({ email, code }) });
        if (res.data?.code === 0) {
          showStatus('登录成功', 'success');
          await refreshSession();
          navigateTo('/home/profile');
        } else {
          showStatus(res.data?.message || '登录失败', 'error');
        }
      }
    } catch (err) {
      showStatus(err.message || '网络错误', 'error');
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });

  // OAuth buttons
  container.querySelectorAll('.login-oauth-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      clearStatus();
      const provider = btn.dataset.provider;
      btn.disabled = true;
      try {
        const res = await apiRequest('GET', `/api/v1/oauth/${provider}/authorize`);
        if (res.data?.code === 0 && res.data?.data?.authUrl) {
          window.location.href = res.data.data.authUrl;
        } else {
          showStatus(res.data?.message || `${provider} 授权失败`, 'error');
          btn.disabled = false;
        }
      } catch (e) {
        showStatus(e.message || '网络错误', 'error');
        btn.disabled = false;
      }
    });
  });

  renderPanel();
}
