/**
 * Profile page — view/edit profile with extAttributes display.
 */
import { apiRequest } from '../api/client.js';
import { showToast, esc, escAttr, formatDateTime, loadingHtml, errorHtml, showFormMsg, badgeHtml, renderExtAttrsEditorHtml, bindExtAttrsEditor, collectExtAttrs } from '../components/ui.js';

export function renderProfilePage(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">我的信息</h1>
        <p class="page-subtitle">查看和修改个人信息与扩展属性</p>
      </div>
    </div>
    <div id="profile-content">${loadingHtml('加载个人信息…')}</div>
  `;

  loadProfile(container.querySelector('#profile-content'));
}

async function loadProfile(el) {
  try {
    const [profileRes, groupsRes] = await Promise.all([
      apiRequest('GET', '/api/v1/profile'),
      apiRequest('GET', '/api/v1/groups'),
    ]);
    const profile = profileRes.data?.code === 0 ? profileRes.data.data : null;
    const myGroups = groupsRes.data?.code === 0 ? (groupsRes.data.data?.list || groupsRes.data.data?.groups || []) : [];

    if (!profile) {
      el.innerHTML = errorHtml(profileRes.data?.message || '无法加载用户信息');
      return;
    }

    const extAttrs = profile.extAttributes || {};
    const avatarUrl = extAttrs.avatarUrl;
    const oauthProvider = extAttrs.oauthProvider;

    // Build extAttributes display (excluding avatar and oauth which get special treatment)
    const otherAttrs = Object.entries(extAttrs).filter(([k]) => k !== 'avatarUrl' && k !== 'oauthProvider');

    el.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">基本信息</h2>
          ${oauthProvider ? badgeHtml(oauthProvider === 'feishu' ? '飞书登录' : oauthProvider === 'wechat' ? '微信登录' : oauthProvider, 'badge-accent') : ''}
        </div>
        ${avatarUrl ? `
          <div style="margin-bottom:16px;display:flex;align-items:center;gap:12px;">
            <img src="${escAttr(avatarUrl)}" alt="头像" style="width:64px;height:64px;border-radius:50%;object-fit:cover;border:2px solid var(--border);" />
            <div>
              <div style="font-weight:600;">${esc(profile.displayName || '—')}</div>
              <div style="font-size:12px;color:var(--text-muted);">OAuth 头像</div>
            </div>
          </div>
        ` : ''}
        <dl class="dl">
          <dt>用户 ID</dt><dd>${esc(profile.userId)}</dd>
          <dt>显示名</dt><dd>${esc(profile.displayName || '—')}</dd>
          <dt>性别</dt><dd>${sexLabel(profile.sex)}</dd>
          <dt>状态</dt><dd>${esc(profile.status || '—')}</dd>
          <dt>最后登录</dt><dd>${formatDateTime(profile.lastLoginAt)}</dd>
          <dt>登录 IP</dt><dd>${esc(profile.lastLoginIp || '—')}</dd>
          <dt>注册时间</dt><dd>${formatDateTime(profile.createdAt)}</dd>
        </dl>
        ${Array.isArray(profile.credentials) && profile.credentials.length ? `
          <div style="margin-top:14px;">
            <span style="font-size:12px;color:var(--text-dim);">绑定凭证</span>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px;">
              ${profile.credentials.map((c) => badgeHtml(`${c.identityType}: ${esc(c.identifier)}`, c.verified ? 'badge-success' : 'badge-muted')).join('')}
            </div>
          </div>
        ` : ''}
        ${otherAttrs.length ? `
          <div style="margin-top:14px;">
            <span style="font-size:12px;color:var(--text-dim);">扩展属性</span>
            <dl class="dl" style="margin-top:6px;">
              ${otherAttrs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(typeof v === 'object' ? JSON.stringify(v) : String(v))}</dd>`).join('')}
            </dl>
          </div>
        ` : ''}
      </div>

      ${myGroups.length ? `
      <div class="card">
        <h2 class="card-title" style="margin-bottom:12px;">我的分组</h2>
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>组 ID</th><th>名称</th><th>描述</th><th>类型</th></tr></thead>
            <tbody>
              ${myGroups.map((g) => `
                <tr>
                  <td>${esc(g.groupId)}</td>
                  <td>${esc(g.name || '—')}</td>
                  <td>${esc(g.description || '—')}</td>
                  <td>${g.isAdmin ? badgeHtml('管理员组', 'badge-warning') : badgeHtml('普通组', 'badge-muted')}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
      ` : ''}

      <div class="card">
        <h2 class="card-title" style="margin-bottom:16px;">修改资料</h2>
        <form id="profile-form">
          <div class="field">
            <label class="label" for="pf-display-name">显示名</label>
            <input class="input" id="pf-display-name" type="text" maxlength="64" value="${escAttr(profile.displayName || '')}" />
          </div>
          <div class="field">
            <label class="label" for="pf-sex">性别</label>
            <select class="input" id="pf-sex">
              <option value="0"${profile.sex === 0 || profile.sex == null ? ' selected' : ''}>未设置</option>
              <option value="1"${profile.sex === 1 ? ' selected' : ''}>男</option>
              <option value="2"${profile.sex === 2 ? ' selected' : ''}>女</option>
            </select>
          </div>
          <div class="field">
            <label class="label">扩展属性</label>
            ${renderExtAttrsEditorHtml(profile.extAttributes, ['avatarUrl', 'oauthProvider'], 'pf-ext')}
          </div>
          <div style="display:flex;align-items:center;gap:12px;">
            <button type="submit" class="btn btn-sm">保存资料</button>
            <span class="form-msg" id="pf-msg" style="display:none;"></span>
          </div>
        </form>
      </div>
    `;

    el.querySelector('#profile-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msgEl = el.querySelector('#pf-msg');
      const displayName = el.querySelector('#pf-display-name')?.value.trim();
      const sex = Number(el.querySelector('#pf-sex')?.value ?? 0);
      const extAttributes = collectExtAttrs(el, 'pf-ext');
      try {
        const r = await apiRequest('PATCH', '/api/v1/profile', { body: { displayName, sex, extAttributes } });
        if (r.data?.code === 0) {
          showFormMsg(msgEl, '保存成功', true);
          showToast('个人资料已更新', 'success');
        } else {
          showFormMsg(msgEl, r.data?.message || '保存失败', false);
        }
      } catch (err) {
        showFormMsg(msgEl, err.message || '请求失败', false);
      }
    });

    // Bind extAttributes editor
    bindExtAttrsEditor(el, 'pf-ext');
  } catch (err) {
    el.innerHTML = errorHtml(err.message || '加载失败');
  }
}

function sexLabel(v) {
  if (v === 1) return '男';
  if (v === 2) return '女';
  return '未设置';
}
