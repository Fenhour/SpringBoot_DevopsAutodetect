package org.example.userservice.service;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import org.example.common.auth.CredentialType;
import org.example.common.auth.CredentialValidator;
import org.example.userservice.entity.*;
import org.example.userservice.mapper.*;
import org.example.userservice.support.RbacDefaults;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.*;

/**
 * 用户服务：注册、登录、用户管理、分组管理、权限管理
 */
@Service
public class UserService {

    private static final Logger log = LoggerFactory.getLogger(UserService.class);

    @Autowired
    private UserMapper userMapper;

    @Autowired
    private UserAuthMapper userAuthMapper;

    @Autowired
    private GroupMapper groupMapper;

    @Autowired
    private PermissionMapper permissionMapper;

    @Autowired
    private UserGroupMapper userGroupMapper;

    @Autowired
    private GroupPermissionMapper groupPermissionMapper;

    @Autowired
    private UserPermissionMapper userPermissionMapper;

    @Autowired
    private LoginHistoryMapper loginHistoryMapper;

    @Autowired
    private UserSessionMapper userSessionMapper;

    private final BCryptPasswordEncoder passwordEncoder = new BCryptPasswordEncoder();

    // ==================== 注册 & 登录 ====================

    /**
     * 用户注册
     */
    @Transactional(rollbackFor = Exception.class)
    public Map<String, Object> register(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String credentialTypeStr = (String) request.get("credentialType");
        String credential = (String) request.get("credential");
        String password = (String) request.get("password");
        String code = (String) request.get("code"); // 验证码注册时，密码为空

        if (credentialTypeStr == null || credential == null || (password == null && code == null)) {
            result.put("code", 400);
            result.put("message", "参数不完整：credentialType, credential, password 必填");
            return result;
        }

        CredentialType credentialType = CredentialType.parse(credentialTypeStr);
        if (credentialType == null) {
            result.put("code", 400);
            result.put("message", "credentialType 必须为 PHONE / EMAIL / USERNAME / FEISHU / WECHAT");
            return result;
        }

        Optional<String> formatError = CredentialValidator.validate(credentialType, credential);
        if (formatError.isPresent()) {
            result.put("code", 400);
            result.put("message", formatError.get());
            return result;
        }
        credential = CredentialValidator.normalizeCredential(credentialType, credential);
        credentialTypeStr = credentialType.name();

        if (password != null && !password.isEmpty() && password.length() < 6) {
            result.put("code", 400);
            result.put("message", "密码长度不能少于6位");
            return result;
        }

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("identity_type", credentialTypeStr);
        authWrapper.eq("identifier", credential);
        UserAuth existingAuth = userAuthMapper.selectOne(authWrapper);
        if (existingAuth != null) {
            User existingUser = userMapper.selectById(existingAuth.getUserId());
            if (existingUser != null && existingUser.getIsDeleted() != 1
                    && "DEREGISTERED".equalsIgnoreCase(existingUser.getStatus())) {
                return reactivateDeregisteredUser(existingUser, existingAuth, credential, password);
            }
            result.put("code", 409);
            result.put("message", "该凭证已被注册");
            return result;
        }

        String secretHash = (password != null && !password.isEmpty()) ? passwordEncoder.encode(password) : "";

        User user = new User();
        user.setDisplayName(credential);
        user.setStatus("ACTIVE");
        user.setIsDeleted(0);
        user.setCreatedAt(LocalDateTime.now());
        user.setUpdatedAt(LocalDateTime.now());
        // 自定义扩展属性
        if (request.containsKey("extAttributes") && request.get("extAttributes") instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> ext = (Map<String, Object>) request.get("extAttributes");
            user.setExtAttributes(ext.isEmpty() ? null : ext);
        }
        userMapper.insert(user);

        // 给新用户自动分配 user 权限
        QueryWrapper<Permission> permWrapper = new QueryWrapper<>();
        permWrapper.eq("perm_code", "user");
        Permission userPerm = permissionMapper.selectOne(permWrapper);
        if (userPerm != null) {
            UserPermission up = new UserPermission();
            up.setUserId(user.getUserId());
            up.setPermId(userPerm.getPermId());
            up.setStatus("ACTIVE");
            up.setCreatedAt(LocalDateTime.now());
            userPermissionMapper.insert(up);
        }

        UserAuth userAuth = new UserAuth();
        userAuth.setUserId(user.getUserId());
        userAuth.setIdentityType(credentialTypeStr);
        userAuth.setIdentifier(credential);
        userAuth.setSecretHash(password != null && !password.isEmpty() ? secretHash : "");
        userAuth.setVerified(1);
        userAuth.setCreatedAt(LocalDateTime.now());
        userAuthMapper.insert(userAuth);

        assignDefaultGroups(user.getUserId());

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        result.put("data", data);
        return result;
    }

    private Map<String, Object> reactivateDeregisteredUser(User user, UserAuth userAuth,
                                                           String credential, String password) {
        Map<String, Object> result = new HashMap<>();

        user.setStatus("ACTIVE");
        user.setDisplayName(credential);
        user.setUpdatedAt(LocalDateTime.now());
        userMapper.updateById(user);

        userAuth.setSecretHash(passwordEncoder.encode(password));
        userAuthMapper.updateById(userAuth);

        assignDefaultGroups(user.getUserId());

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        result.put("data", data);
        return result;
    }

    /**
     * 注册补偿回滚：物理删除 user + user_auth（TopBiz 邮件确认失败时调用）
     */
    @Transactional(rollbackFor = Exception.class)
    public Map<String, Object> compensateRegister(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();
        Object userIdObj = request.get("userId");
        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("user_id", userId);
        userAuthMapper.delete(authWrapper);

        QueryWrapper<UserGroup> ugWrapper = new QueryWrapper<>();
        ugWrapper.eq("user_id", userId);
        userGroupMapper.delete(ugWrapper);

        QueryWrapper<UserPermission> upWrapper = new QueryWrapper<>();
        upWrapper.eq("user_id", userId);
        userPermissionMapper.delete(upWrapper);

        userMapper.deleteById(userId);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 用户登录（v0.4.0: 增加 IP 捕获、状态检查、登录历史记录、IP 突变检测）
     */
    public Map<String, Object> login(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String credentialType = (String) request.get("credentialType");
        String credential = (String) request.get("credential");
        String password = (String) request.get("password");
        String code = (String) request.get("code"); // 验证码登录时，密码为空
        String clientIp = (String) request.get("clientIp");
        String userAgent = (String) request.get("userAgent");
        boolean codeVerified = Boolean.TRUE.equals(request.get("codeVerified"));

        if (credentialType == null || credential == null) {
            result.put("code", 400);
            result.put("message", "参数不完整");
            return result;
        }

        if (!codeVerified && (password == null || password.isBlank())) {
            result.put("code", 400);
            result.put("message", "参数不完整：需要密码或验证码登录");
            return result;
        }

        CredentialType type = CredentialType.parse(credentialType);
        if (type != null) {
            Optional<String> formatError = CredentialValidator.validate(type, credential);
            if (formatError.isPresent()) {
                result.put("code", 400);
                result.put("message", formatError.get());
                return result;
            }
            credential = CredentialValidator.normalizeCredential(type, credential);
            credentialType = type.name();
        }

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("identity_type", credentialType);
        authWrapper.eq("identifier", credential);
        UserAuth userAuth = userAuthMapper.selectOne(authWrapper);

        if (userAuth == null) {
            result.put("code", 401);
            result.put("message", "凭证不存在");
            return result;
        }

        if (!codeVerified) {
            if (!passwordEncoder.matches(password, userAuth.getSecretHash())) {
                result.put("code", 401);
                result.put("message", "密码错误");
                return result;
            }
        }

        User user = userMapper.selectById(userAuth.getUserId());
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 401);
            result.put("message", "用户不存在或已注销");
            return result;
        }

        // v0.4.0: 账户状态检查
        if ("LOCKED".equals(user.getStatus())) {
            result.put("code", 403);
            result.put("message", "账户已被锁定，请联系管理员");
            return result;
        }
        if ("DEREGISTERED".equalsIgnoreCase(user.getStatus())) {
            result.put("code", 403);
            result.put("message", "账户已注销，无法登录");
            return result;
        }
        if ("RISKY".equals(user.getStatus())) {
            // RISKY 用户允许登录，但记录警告（实际审计日志由 topbiz 记录）
            System.err.println("[WARN] 风险用户登录: userId=" + user.getUserId() + ", ip=" + clientIp);
        }

        // 更新最后登录时间和 IP
        user.setLastLoginAt(LocalDateTime.now());
        if (clientIp != null && !clientIp.isEmpty()) {
            user.setLastLoginIp(clientIp);
        }
        userMapper.updateById(user);

        // v0.4.0: 记录登录历史
        LoginHistory history = new LoginHistory();
        history.setUserId(user.getUserId());
        history.setClientIp(clientIp != null ? clientIp : "unknown");
        history.setUserAgent(userAgent);
        history.setLoginAt(LocalDateTime.now());
        loginHistoryMapper.insert(history);

        // v0.4.0: 内联 IP 突变检测
        if (clientIp != null && !clientIp.isEmpty()) {
            checkIpMutation(user.getUserId(), clientIp);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        data.put("displayName", user.getDisplayName());
        result.put("data", data);
        return result;
    }

    // ==================== 用户自助服务 ====================

    /**
     * 修改密码（已知旧密码）
     */
    public Map<String, Object> changePassword(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        String oldPassword = (String) request.get("oldPassword");
        String newPassword = (String) request.get("newPassword");

        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        if (oldPassword == null || oldPassword.isEmpty()) {
            result.put("code", 400);
            result.put("message", "旧密码不能为空");
            return result;
        }
        if (newPassword == null || newPassword.length() < 6) {
            result.put("code", 400);
            result.put("message", "新密码长度不能少于6位");
            return result;
        }
        if (oldPassword.equals(newPassword)) {
            result.put("code", 400);
            result.put("message", "新密码不能与旧密码相同");
            return result;
        }

        // 查找用户的密码凭证
        QueryWrapper<UserAuth> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.isNotNull("secret_hash");
        List<UserAuth> auths = userAuthMapper.selectList(wrapper);

        if (auths.isEmpty()) {
            result.put("code", 404);
            result.put("message", "未找到可修改的密码凭证");
            return result;
        }

        // 校验旧密码
        UserAuth targetAuth = auths.get(0);
        if (!passwordEncoder.matches(oldPassword, targetAuth.getSecretHash())) {
            result.put("code", 401);
            result.put("message", "旧密码错误");
            return result;
        }

        // 更新所有密码凭证
        String newHash = passwordEncoder.encode(newPassword);
        for (UserAuth auth : auths) {
            auth.setSecretHash(newHash);
            userAuthMapper.updateById(auth);
        }

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 修改个人基本信息（displayName, sex）
     */
    public Map<String, Object> updateProfile(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        if (request.containsKey("displayName")) {
            String displayName = (String) request.get("displayName");
            if (displayName == null || displayName.trim().isEmpty()) {
                result.put("code", 400);
                result.put("message", "displayName 不能为空");
                return result;
            }
            user.setDisplayName(displayName.trim());
        }
        if (request.containsKey("sex")) {
            Object sexObj = request.get("sex");
            user.setSex(sexObj != null ? Integer.valueOf(String.valueOf(sexObj)) : null);
        }
        // 自定义扩展属性（合并模式）
        if (request.containsKey("extAttributes")) {
            Object extObj = request.get("extAttributes");
            if (extObj instanceof Map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> incoming = (Map<String, Object>) extObj;
                if (incoming.isEmpty()) {
                    user.setExtAttributes(null);
                } else {
                    Map<String, Object> existing = user.getExtAttributes();
                    if (existing == null) {
                        existing = new java.util.LinkedHashMap<>();
                    }
                    existing.putAll(incoming);
                    user.setExtAttributes(existing);
                }
            } else if (extObj == null) {
                user.setExtAttributes(null);
            }
        }
        user.setUpdatedAt(LocalDateTime.now());
        userMapper.updateById(user);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        data.put("displayName", user.getDisplayName());
        data.put("sex", user.getSex());
        data.put("extAttributes", user.getExtAttributes());
        result.put("data", data);
        return result;
    }

    /**
     * 查询当前用户完整信息（User 实体 + 凭证列表）
     */
    public Map<String, Object> getUserProfile(Long userId) {
        Map<String, Object> result = new HashMap<>();

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("user_id", userId);
        List<Map<String, Object>> credentials = new ArrayList<>();
        for (UserAuth auth : userAuthMapper.selectList(authWrapper)) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("identityType", auth.getIdentityType());
            item.put("identifier", maskIdentifier(auth.getIdentityType(), auth.getIdentifier()));
            item.put("verified", auth.getVerified());
            credentials.add(item);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("userId", user.getUserId());
        data.put("displayName", user.getDisplayName());
        data.put("sex", user.getSex());
        data.put("status", user.getStatus());
        data.put("lastLoginAt", user.getLastLoginAt() != null ? user.getLastLoginAt().toString() : null);
        data.put("lastLoginIp", user.getLastLoginIp());
        data.put("extAttributes", user.getExtAttributes());
        data.put("createdAt", user.getCreatedAt() != null ? user.getCreatedAt().toString() : null);
        data.put("updatedAt", user.getUpdatedAt() != null ? user.getUpdatedAt().toString() : null);
        data.put("credentials", credentials);
        result.put("data", data);
        return result;
    }

    private static String maskIdentifier(String identityType, String identifier) {
        if (identifier == null || identifier.isEmpty()) {
            return identifier;
        }
        if ("EMAIL".equalsIgnoreCase(identityType) && identifier.contains("@")) {
            int at = identifier.indexOf('@');
            String local = identifier.substring(0, at);
            String domain = identifier.substring(at);
            if (local.length() <= 2) {
                return "**" + domain;
            }
            return local.charAt(0) + "***" + local.charAt(local.length() - 1) + domain;
        }
        if (identifier.length() <= 4) {
            return "****";
        }
        return identifier.substring(0, 2) + "****" + identifier.substring(identifier.length() - 2);
    }

    /**
     * 重置密码（忘记密码 — 验证码核验由 topbiz 完成）
     */
    public Map<String, Object> resetPassword(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String credentialType = (String) request.get("credentialType");
        String credential = (String) request.get("credential");
        String newPassword = (String) request.get("newPassword");

        if (credentialType == null || credential == null) {
            result.put("code", 400);
            result.put("message", "credentialType 和 credential 必填");
            return result;
        }

        if (newPassword == null || newPassword.length() < 6) {
            result.put("code", 400);
            result.put("message", "新密码长度不能少于6位");
            return result;
        }

        // 查找凭证
        QueryWrapper<UserAuth> wrapper = new QueryWrapper<>();
        wrapper.eq("identity_type", credentialType);
        wrapper.eq("identifier", credential);
        UserAuth userAuth = userAuthMapper.selectOne(wrapper);

        if (userAuth == null) {
            result.put("code", 404);
            result.put("message", "凭证不存在");
            return result;
        }

        // 重置该凭证密码
        userAuth.setSecretHash(passwordEncoder.encode(newPassword));
        userAuthMapper.updateById(userAuth);

        Long userId = userAuth.getUserId();
        terminateAllActiveSessions(userId);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", userId);
        result.put("data", data);
        return result;
    }

    /**
     * OAuth 第三方登录/注册（飞书、微信等扫码后回调）
     * 若 openid 已绑定 → 返回已有 userId（登录）；否则 → 自动创建用户并绑定（注册）
     */
    @Transactional(rollbackFor = Exception.class)
    public Map<String, Object> oauthAuthenticate(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String identityType = (String) request.get("identityType");
        String identifier = (String) request.get("identifier");
        String displayName = (String) request.get("displayName");
        String avatarUrl = (String) request.get("avatarUrl");
        String clientIp = (String) request.get("clientIp");
        String userAgent = (String) request.get("userAgent");

        // 校验
        if (!"FEISHU".equals(identityType) && !"WECHAT".equals(identityType)) {
            result.put("code", 400);
            result.put("message", "identityType 必须为 FEISHU 或 WECHAT");
            return result;
        }
        if (identifier == null || identifier.isBlank()) {
            result.put("code", 400);
            result.put("message", "identifier (openid) 不能为空");
            return result;
        }

        // 查已有 OAuth 凭证
        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("identity_type", identityType);
        authWrapper.eq("identifier", identifier);
        UserAuth existingAuth = userAuthMapper.selectOne(authWrapper);

        if (existingAuth != null) {
            // 已有用户 → 登录
            User user = userMapper.selectById(existingAuth.getUserId());
            if (user == null || user.getIsDeleted() == 1) {
                result.put("code", 401);
                result.put("message", "用户不存在或已注销");
                return result;
            }
            if ("LOCKED".equals(user.getStatus())) {
                result.put("code", 403);
                result.put("message", "账户已被锁定");
                return result;
            }
            if ("DEREGISTERED".equalsIgnoreCase(user.getStatus())) {
                result.put("code", 403);
                result.put("message", "账户已注销");
                return result;
            }

            // 更新最后登录
            user.setLastLoginAt(LocalDateTime.now());
            if (clientIp != null && !clientIp.isEmpty()) {
                user.setLastLoginIp(clientIp);
            }
            user.setUpdatedAt(LocalDateTime.now());
            userMapper.updateById(user);

            // 记录登录历史
            LoginHistory history = new LoginHistory();
            history.setUserId(user.getUserId());
            history.setClientIp(clientIp != null ? clientIp : "unknown");
            history.setUserAgent(userAgent);
            history.setLoginAt(LocalDateTime.now());
            loginHistoryMapper.insert(history);

            // IP 突变检测
            if (clientIp != null && !clientIp.isEmpty()) {
                checkIpMutation(user.getUserId(), clientIp);
            }

            result.put("code", 0);
            result.put("message", "ok");
            Map<String, Object> data = new HashMap<>();
            data.put("userId", user.getUserId());
            data.put("displayName", user.getDisplayName());
            data.put("isNew", false);
            data.put("extAttributes", user.getExtAttributes());
            result.put("data", data);
            return result;
        }

        // 新用户 → 自动注册
        User user = new User();
        user.setDisplayName(displayName != null && !displayName.isBlank() ? displayName : identifier);
        user.setStatus("ACTIVE");
        user.setIsDeleted(0);
        user.setCreatedAt(LocalDateTime.now());
        user.setUpdatedAt(LocalDateTime.now());
        user.setLastLoginAt(LocalDateTime.now());
        if (clientIp != null && !clientIp.isEmpty()) {
            user.setLastLoginIp(clientIp);
        }

        // OAuth 信息存入 extAttributes
        Map<String, Object> extAttrs = new LinkedHashMap<>();
        if (avatarUrl != null && !avatarUrl.isBlank()) {
            extAttrs.put("avatarUrl", avatarUrl);
        }
        extAttrs.put("oauthProvider", identityType.toLowerCase());
        user.setExtAttributes(extAttrs.isEmpty() ? null : extAttrs);
        userMapper.insert(user);

        // 自动分配 "user" 权限
        QueryWrapper<Permission> permWrapper = new QueryWrapper<>();
        permWrapper.eq("perm_code", "user");
        Permission userPerm = permissionMapper.selectOne(permWrapper);
        if (userPerm != null) {
            UserPermission up = new UserPermission();
            up.setUserId(user.getUserId());
            up.setPermId(userPerm.getPermId());
            up.setStatus("ACTIVE");
            up.setCreatedAt(LocalDateTime.now());
            userPermissionMapper.insert(up);
        }

        // 创建 OAuth 凭证
        UserAuth userAuth = new UserAuth();
        userAuth.setUserId(user.getUserId());
        userAuth.setIdentityType(identityType);
        userAuth.setIdentifier(identifier);
        userAuth.setSecretHash("");  // OAuth 无密码
        userAuth.setVerified(1);
        userAuth.setCreatedAt(LocalDateTime.now());
        userAuthMapper.insert(userAuth);

        // 分配默认组
        assignDefaultGroups(user.getUserId());

        // 记录登录历史
        LoginHistory history = new LoginHistory();
        history.setUserId(user.getUserId());
        history.setClientIp(clientIp != null ? clientIp : "unknown");
        history.setUserAgent(userAgent);
        history.setLoginAt(LocalDateTime.now());
        loginHistoryMapper.insert(history);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        data.put("displayName", user.getDisplayName());
        data.put("isNew", true);
        data.put("extAttributes", user.getExtAttributes());
        result.put("data", data);
        return result;
    }

    /**
     * 绑定新凭证到已有账号
     */
    public Map<String, Object> bindCredential(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        String credentialType = (String) request.get("credentialType");
        String credential = (String) request.get("credential");
        String password = (String) request.get("password");

        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        if (credentialType == null || credential == null) {
            result.put("code", 400);
            result.put("message", "credentialType 和 credential 必填");
            return result;
        }

        if (!credentialType.equals("PHONE") && !credentialType.equals("EMAIL")
                && !credentialType.equals("USERNAME")
                && !credentialType.equals("FEISHU") && !credentialType.equals("WECHAT")) {
            result.put("code", 400);
            result.put("message", "credentialType 必须为 PHONE / EMAIL / USERNAME / FEISHU / WECHAT");
            return result;
        }

        // 检查用户是否存在
        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        // 检查凭证是否已被使用
        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("identity_type", credentialType);
        authWrapper.eq("identifier", credential);
        if (userAuthMapper.selectOne(authWrapper) != null) {
            result.put("code", 409);
            result.put("message", "该凭证已被其他账号使用");
            return result;
        }

        // 创建新凭证
        UserAuth userAuth = new UserAuth();
        userAuth.setUserId(userId);
        userAuth.setIdentityType(credentialType);
        userAuth.setIdentifier(credential);
        if (password != null && !password.isEmpty()) {
            if (password != null && !password.isEmpty() && password.length() < 6) {
                result.put("code", 400);
                result.put("message", "密码长度不能少于6位");
                return result;
            }
            userAuth.setSecretHash(passwordEncoder.encode(password));
        }
        userAuth.setVerified(1);
        userAuth.setCreatedAt(LocalDateTime.now());
        userAuthMapper.insert(userAuth);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("authId", userAuth.getAuthId());
        data.put("credentialType", credentialType);
        data.put("credential", credential);
        result.put("data", data);
        return result;
    }

    // ==================== 用户生命周期 ====================

    /**
     * 用户注销：更新状态为 DEREGISTERED
     */
    public Map<String, Object> deregister(Long userId) {
        Map<String, Object> result = new HashMap<>();

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        user.setStatus("DEREGISTERED");
        user.setUpdatedAt(LocalDateTime.now());
        userMapper.updateById(user);

        terminateAllActiveSessions(userId);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 用户登出（会话由 topbiz Shiro 管理，此处仅返回成功）
     */
    public Map<String, Object> logout(Long userId) {
        Map<String, Object> result = new HashMap<>();
        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 查询用户权限：user_permission（直接）∪ group_permission（通过分组）
     */
    public Map<String, Object> getPermissions(Long userId) {
        Map<String, Object> result = new HashMap<>();
        Set<String> permCodes = new LinkedHashSet<>();

        // 1. 直接权限（仅聚合 status=ACTIVE 的授权记录）
        QueryWrapper<UserPermission> upWrapper = new QueryWrapper<>();
        upWrapper.eq("user_id", userId);
        upWrapper.eq("status", "ACTIVE");
        for (UserPermission up : userPermissionMapper.selectList(upWrapper)) {
            Permission p = permissionMapper.selectById(up.getPermId());
            if (p != null && p.getActive() == 1) {
                permCodes.add(p.getPermCode());
            }
        }

        // 2. 通过分组的权限（仅聚合 status=ACTIVE 的授权记录）
        QueryWrapper<UserGroup> ugWrapper = new QueryWrapper<>();
        ugWrapper.eq("user_id", userId);
        List<String> roles = new ArrayList<>();
        boolean isAdmin = false;
        for (UserGroup ug : userGroupMapper.selectList(ugWrapper)) {
            Group group = groupMapper.selectById(ug.getGroupId());
            if (group != null && group.getIsDeleted() == 0) {
                roles.add(group.getName());
                if (group.getIsAdmin() != null && group.getIsAdmin() == 1) {
                    isAdmin = true;
                }
            }
            QueryWrapper<GroupPermission> gpWrapper = new QueryWrapper<>();
            gpWrapper.eq("group_id", ug.getGroupId());
            gpWrapper.eq("status", "ACTIVE");
            for (GroupPermission gp : groupPermissionMapper.selectList(gpWrapper)) {
                Permission p = permissionMapper.selectById(gp.getPermId());
                if (p != null && p.getActive() == 1) {
                    permCodes.add(p.getPermCode());
                }
            }
        }

        // 3. 根据权限推导角色
        if (permCodes.contains("*") || permCodes.contains("admin")) {
            roles.add("admin");
        } else {
            roles.add("user");
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("permissions", new ArrayList<>(permCodes));
        data.put("roles", roles);
        if (isAdmin) {
            data.put("is_admin", true);
        }
        result.put("data", data);
        return result;
    }

    private void assignDefaultGroups(Long userId) {
        joinGroupIfAbsent(userId, RbacDefaults.GROUP_MEMBER);
        if (RbacDefaults.FIRST_ADMIN_USER_ID == userId) {
            joinGroupIfAbsent(userId, RbacDefaults.GROUP_ADMIN);
        }
    }

    private void joinGroupIfAbsent(Long userId, String groupName) {
        QueryWrapper<Group> groupWrapper = new QueryWrapper<>();
        groupWrapper.eq("name", groupName);
        groupWrapper.eq("is_deleted", 0);
        Group group = groupMapper.selectOne(groupWrapper);
        if (group == null) {
            log.warn("默认用户组 {} 不存在，跳过赋权（请执行 docs/sql/02b_user_rbac_seed.sql）", groupName);
            return;
        }

        QueryWrapper<UserGroup> ugWrapper = new QueryWrapper<>();
        ugWrapper.eq("user_id", userId);
        ugWrapper.eq("group_id", group.getGroupId());
        if (userGroupMapper.selectCount(ugWrapper) > 0) {
            return;
        }

        UserGroup userGroup = new UserGroup();
        userGroup.setUserId(userId);
        userGroup.setGroupId(group.getGroupId());
        userGroupMapper.insert(userGroup);
    }

    /**
     * 查询用户所属分组
     */
    public Map<String, Object> getGroups(Long userId) {
        Map<String, Object> result = new HashMap<>();

        QueryWrapper<UserGroup> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        List<UserGroup> userGroups = userGroupMapper.selectList(wrapper);

        List<Map<String, Object>> groups = new ArrayList<>();
        for (UserGroup ug : userGroups) {
            Group group = groupMapper.selectById(ug.getGroupId());
            if (group != null && group.getIsDeleted() == 0) {
                Map<String, Object> g = new HashMap<>();
                g.put("groupId", group.getGroupId());
                g.put("name", group.getName());
                g.put("description", group.getDescription());
                g.put("extAttributes", group.getExtAttributes());
                groups.add(g);
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("groups", groups);
        result.put("data", data);
        return result;
    }

    // ==================== 管理员：用户管理 ====================

    /**
     * 管理员创建用户
     */
    public Map<String, Object> createUser(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String credentialType = (String) request.get("credentialType");
        String credential = (String) request.get("credential");
        String password = (String) request.get("password");
        String code = (String) request.get("code"); // 验证码注册时，密码为空
        String displayName = (String) request.getOrDefault("displayName", credential);

        if (credentialType == null || credential == null || (password == null && code == null)) {
            result.put("code", 400);
            result.put("message", "参数不完整：credentialType, credential, password 必填");
            return result;
        }

        if (!credentialType.equals("PHONE") && !credentialType.equals("EMAIL")
                && !credentialType.equals("USERNAME")
                && !credentialType.equals("FEISHU") && !credentialType.equals("WECHAT")) {
            result.put("code", 400);
            result.put("message", "credentialType 必须为 PHONE / EMAIL / USERNAME / FEISHU / WECHAT");
            return result;
        }

        if (password != null && !password.isEmpty() && password.length() < 6) {
            result.put("code", 400);
            result.put("message", "密码长度不能少于6位");
            return result;
        }

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("identity_type", credentialType);
        authWrapper.eq("identifier", credential);
        if (userAuthMapper.selectOne(authWrapper) != null) {
            result.put("code", 409);
            result.put("message", "该凭证已被使用");
            return result;
        }

        String secretHash = (password != null && !password.isEmpty()) ? passwordEncoder.encode(password) : "";

        User user = new User();
        user.setDisplayName(displayName);
        user.setStatus("ACTIVE");
        user.setIsDeleted(0);
        user.setCreatedAt(LocalDateTime.now());
        user.setUpdatedAt(LocalDateTime.now());
        // 自定义扩展属性
        if (request.containsKey("extAttributes") && request.get("extAttributes") instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> ext = (Map<String, Object>) request.get("extAttributes");
            user.setExtAttributes(ext.isEmpty() ? null : ext);
        }
        userMapper.insert(user);

        UserAuth userAuth = new UserAuth();
        userAuth.setUserId(user.getUserId());
        userAuth.setIdentityType(credentialType);
        userAuth.setIdentifier(credential);
        userAuth.setSecretHash(password != null && !password.isEmpty() ? secretHash : "");
        userAuth.setVerified(1);
        userAuth.setCreatedAt(LocalDateTime.now());
        userAuthMapper.insert(userAuth);

        assignDefaultGroups(user.getUserId());

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("userId", user.getUserId());
        result.put("data", data);
        return result;
    }

    /**
     * 管理员删除用户（逻辑删除）
     */
    public Map<String, Object> deleteUser(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        user.setIsDeleted(1);
        user.setUpdatedAt(LocalDateTime.now());
        userMapper.updateById(user);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 管理员更新用户
     */
    public Map<String, Object> updateUser(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        if (request.containsKey("displayName")) {
            user.setDisplayName((String) request.get("displayName"));
        }
        if (request.containsKey("status")) {
            user.setStatus((String) request.get("status"));
        }
        if (request.containsKey("sex")) {
            Object sexObj = request.get("sex");
            user.setSex(sexObj != null ? Integer.valueOf(String.valueOf(sexObj)) : null);
        }
        // 自定义扩展属性（合并模式）
        if (request.containsKey("extAttributes")) {
            Object extObj = request.get("extAttributes");
            if (extObj instanceof Map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> incoming = (Map<String, Object>) extObj;
                if (incoming.isEmpty()) {
                    user.setExtAttributes(null);
                } else {
                    Map<String, Object> existing = user.getExtAttributes();
                    if (existing == null) {
                        existing = new java.util.LinkedHashMap<>();
                    }
                    existing.putAll(incoming);
                    user.setExtAttributes(existing);
                }
            } else if (extObj == null) {
                user.setExtAttributes(null);
            }
        }
        user.setUpdatedAt(LocalDateTime.now());
        userMapper.updateById(user);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 管理员查询用户列表（分页 + 条件筛选）
     */
    public Map<String, Object> searchUsers(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        int page = parseIntOrDefault(params.get("page"), 1);
        int size = parseIntOrDefault(params.get("size"), 10);
        String keyword = (String) params.get("keyword");
        String status = (String) params.get("status");

        // 计数查询（不含 ORDER BY，兼容 H2）
        QueryWrapper<User> countWrapper = new QueryWrapper<>();
        countWrapper.eq("is_deleted", 0);
        if (status != null && !status.isEmpty()) {
            countWrapper.eq("status", status);
        }
        if (keyword != null && !keyword.isEmpty()) {
            countWrapper.like("display_name", keyword);
        }
        long total = userMapper.selectCount(countWrapper);

        // 列表查询（含排序 + 分页）
        QueryWrapper<User> listWrapper = new QueryWrapper<>();
        listWrapper.eq("is_deleted", 0);
        if (status != null && !status.isEmpty()) {
            listWrapper.eq("status", status);
        }
        if (keyword != null && !keyword.isEmpty()) {
            listWrapper.like("display_name", keyword);
        }
        listWrapper.orderByDesc("created_at");
        int offset = (page - 1) * size;
        listWrapper.last("LIMIT " + offset + "," + size);
        List<User> users = userMapper.selectList(listWrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (User u : users) {
            Map<String, Object> item = new HashMap<>();
            item.put("userId", u.getUserId());
            item.put("displayName", u.getDisplayName());
            item.put("sex", u.getSex());
            item.put("status", u.getStatus());
            item.put("extAttributes", u.getExtAttributes());
            item.put("createdAt", u.getCreatedAt());
            list.add(item);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        data.put("total", total);
        data.put("page", page);
        data.put("size", size);
        result.put("data", data);
        return result;
    }

    // ==================== 分组管理 ====================

    public Map<String, Object> createGroup(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String name = (String) request.get("name");
        if (name == null || name.isEmpty()) {
            result.put("code", 400);
            result.put("message", "name 必填");
            return result;
        }

        // 幂等：检查分组名是否已存在
        QueryWrapper<Group> existWrapper = new QueryWrapper<>();
        existWrapper.eq("name", name).eq("is_deleted", 0);
        if (groupMapper.selectCount(existWrapper) > 0) {
            result.put("code", 409);
            result.put("message", "分组已存在");
            return result;
        }

        Group group = new Group();
        group.setName(name);
        group.setDescription((String) request.get("description"));

        Object creatorObj = request.get("creatorUserId");
        if (creatorObj != null) {
            group.setCreatorUserId(Long.valueOf(String.valueOf(creatorObj)));
        }

        group.setIsAdmin(0);
        group.setIsDeleted(0);
        group.setCreatedAt(LocalDateTime.now());
        // 自定义扩展属性
        if (request.containsKey("extAttributes") && request.get("extAttributes") instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> ext = (Map<String, Object>) request.get("extAttributes");
            group.setExtAttributes(ext.isEmpty() ? null : ext);
        }
        groupMapper.insert(group);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("groupId", group.getGroupId());
        result.put("data", data);
        return result;
    }

    public Map<String, Object> deleteGroup(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = request.get("groupId");
        if (groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        Group group = groupMapper.selectById(groupId);
        if (group == null || group.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "分组不存在");
            return result;
        }

        // 级联清理：移除该分组下所有用户关联
        QueryWrapper<UserGroup> ugWrapper = new QueryWrapper<>();
        ugWrapper.eq("group_id", groupId);
        userGroupMapper.delete(ugWrapper);

        // 级联清理：移除该分组下所有权限关联
        QueryWrapper<GroupPermission> gpWrapper = new QueryWrapper<>();
        gpWrapper.eq("group_id", groupId);
        groupPermissionMapper.delete(gpWrapper);

        // 逻辑删除分组
        group.setIsDeleted(1);
        groupMapper.updateById(group);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> updateGroup(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = request.get("groupId");
        if (groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        Group group = groupMapper.selectById(groupId);
        if (group == null || group.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "分组不存在");
            return result;
        }

        // 幂等：如果改名，检查新名字是否与其他分组冲突
        if (request.containsKey("name")) {
            String newName = (String) request.get("name");
            if (!newName.equals(group.getName())) {
                QueryWrapper<Group> dupWrapper = new QueryWrapper<>();
                dupWrapper.eq("name", newName).eq("is_deleted", 0).ne("group_id", groupId);
                if (groupMapper.selectCount(dupWrapper) > 0) {
                    result.put("code", 409);
                    result.put("message", "分组名称已存在");
                    return result;
                }
            }
            group.setName(newName);
        }
        if (request.containsKey("description")) {
            group.setDescription((String) request.get("description"));
        }
        // 自定义扩展属性（合并模式）
        if (request.containsKey("extAttributes")) {
            Object extObj = request.get("extAttributes");
            if (extObj instanceof Map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> incoming = (Map<String, Object>) extObj;
                if (incoming.isEmpty()) {
                    group.setExtAttributes(null);
                } else {
                    Map<String, Object> existing = group.getExtAttributes();
                    if (existing == null) {
                        existing = new java.util.LinkedHashMap<>();
                    }
                    existing.putAll(incoming);
                    group.setExtAttributes(existing);
                }
            } else if (extObj == null) {
                group.setExtAttributes(null);
            }
        }
        groupMapper.updateById(group);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> searchGroups(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        int page = parseIntOrDefault(params.get("page"), 1);
        int size = parseIntOrDefault(params.get("size"), 10);
        String keyword = (String) params.get("keyword");

        // 计数查询（不含 ORDER BY，兼容 H2）
        QueryWrapper<Group> countWrapper = new QueryWrapper<>();
        countWrapper.eq("is_deleted", 0);
        if (keyword != null && !keyword.isEmpty()) {
            countWrapper.like("name", keyword);
        }
        long total = groupMapper.selectCount(countWrapper);

        // 列表查询（含排序 + 分页）
        QueryWrapper<Group> listWrapper = new QueryWrapper<>();
        listWrapper.eq("is_deleted", 0);
        if (keyword != null && !keyword.isEmpty()) {
            listWrapper.like("name", keyword);
        }
        listWrapper.orderByDesc("created_at");
        int offset = (page - 1) * size;
        listWrapper.last("LIMIT " + offset + "," + size);
        List<Group> groups = groupMapper.selectList(listWrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (Group g : groups) {
            Map<String, Object> item = new HashMap<>();
            item.put("groupId", g.getGroupId());
            item.put("name", g.getName());
            item.put("description", g.getDescription());
            item.put("creatorUserId", g.getCreatorUserId());
            item.put("isAdmin", g.getIsAdmin());
            item.put("extAttributes", g.getExtAttributes());
            item.put("createdAt", g.getCreatedAt());
            list.add(item);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        data.put("total", total);
        data.put("page", page);
        data.put("size", size);
        result.put("data", data);
        return result;
    }

    // ==================== 用户组管理 ====================

    public Map<String, Object> addUserToGroup(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        Object groupIdObj = request.get("groupId");
        if (userIdObj == null || groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 和 groupId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        // 校验用户存在
        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        // 校验分组存在
        Group group = groupMapper.selectById(groupId);
        if (group == null || group.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "分组不存在");
            return result;
        }

        // 检查是否已在组中
        QueryWrapper<UserGroup> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("group_id", groupId);
        if (userGroupMapper.selectOne(wrapper) != null) {
            result.put("code", 409);
            result.put("message", "用户已在该分组中");
            return result;
        }

        UserGroup userGroup = new UserGroup();
        userGroup.setUserId(userId);
        userGroup.setGroupId(groupId);
        userGroupMapper.insert(userGroup);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> removeUserFromGroup(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        Object groupIdObj = request.get("groupId");
        if (userIdObj == null || groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 和 groupId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        QueryWrapper<UserGroup> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("group_id", groupId);
        UserGroup userGroup = userGroupMapper.selectOne(wrapper);

        if (userGroup == null) {
            result.put("code", 404);
            result.put("message", "用户不在该分组中");
            return result;
        }

        userGroupMapper.deleteById(userGroup.getId());

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> searchGroupUsers(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = params.get("groupId");
        if (groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        int page = parseIntOrDefault(params.get("page"), 1);
        int size = parseIntOrDefault(params.get("size"), 10);

        QueryWrapper<UserGroup> wrapper = new QueryWrapper<>();
        wrapper.eq("group_id", groupId);

        long total = userGroupMapper.selectCount(wrapper);
        int offset = (page - 1) * size;
        wrapper.last("LIMIT " + offset + "," + size);
        List<UserGroup> userGroups = userGroupMapper.selectList(wrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (UserGroup ug : userGroups) {
            User user = userMapper.selectById(ug.getUserId());
            if (user != null && user.getIsDeleted() == 0) {
                Map<String, Object> item = new HashMap<>();
                item.put("userId", user.getUserId());
                item.put("displayName", user.getDisplayName());
                item.put("status", user.getStatus());
                list.add(item);
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        data.put("total", total);
        data.put("page", page);
        data.put("size", size);
        result.put("data", data);
        return result;
    }

    // ==================== 权限管理 ====================

    public Map<String, Object> createPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        String permCode = (String) request.get("permCode");
        String permName = (String) request.get("permName");
        if (permCode == null || permCode.isEmpty() || permName == null || permName.isEmpty()) {
            result.put("code", 400);
            result.put("message", "permCode 和 permName 必填");
            return result;
        }

        // 检查编码唯一性
        QueryWrapper<Permission> wrapper = new QueryWrapper<>();
        wrapper.eq("perm_code", permCode);
        if (permissionMapper.selectOne(wrapper) != null) {
            result.put("code", 409);
            result.put("message", "权限编码已存在");
            return result;
        }

        Permission permission = new Permission();
        permission.setPermCode(permCode);
        permission.setPermName(permName);
        permission.setActive(1);
        permissionMapper.insert(permission);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("permId", permission.getPermId());
        result.put("data", data);
        return result;
    }

    public Map<String, Object> deletePermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object permIdObj = request.get("permId");
        if (permIdObj == null) {
            result.put("code", 400);
            result.put("message", "permId 必填");
            return result;
        }
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        Permission permission = permissionMapper.selectById(permId);
        if (permission == null) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        // 级联清理：移除该权限与所有分组的关联
        QueryWrapper<GroupPermission> gpWrapper = new QueryWrapper<>();
        gpWrapper.eq("perm_id", permId);
        groupPermissionMapper.delete(gpWrapper);

        // 级联清理：移除该权限与所有用户的直接关联
        QueryWrapper<UserPermission> upWrapper = new QueryWrapper<>();
        upWrapper.eq("perm_id", permId);
        userPermissionMapper.delete(upWrapper);

        // 停用权限
        permission.setActive(0);
        permissionMapper.updateById(permission);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> updatePermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object permIdObj = request.get("permId");
        if (permIdObj == null) {
            result.put("code", 400);
            result.put("message", "permId 必填");
            return result;
        }
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        Permission permission = permissionMapper.selectById(permId);
        if (permission == null) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        // 幂等：如果改了 permCode，检查新编码是否与其他权限冲突
        if (request.containsKey("permCode")) {
            String newCode = (String) request.get("permCode");
            if (!newCode.equals(permission.getPermCode())) {
                QueryWrapper<Permission> dupWrapper = new QueryWrapper<>();
                dupWrapper.eq("perm_code", newCode).ne("perm_id", permId);
                if (permissionMapper.selectCount(dupWrapper) > 0) {
                    result.put("code", 409);
                    result.put("message", "权限编码已存在");
                    return result;
                }
            }
            permission.setPermCode(newCode);
        }
        if (request.containsKey("permName")) {
            permission.setPermName((String) request.get("permName"));
        }
        permissionMapper.updateById(permission);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> searchPermissions(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        int page = parseIntOrDefault(params.get("page"), 1);
        int size = parseIntOrDefault(params.get("size"), 10);
        String keyword = (String) params.get("keyword");

        // 计数查询（不含 ORDER BY，兼容 H2）
        QueryWrapper<Permission> countWrapper = new QueryWrapper<>();
        countWrapper.eq("active", 1);
        if (keyword != null && !keyword.isEmpty()) {
            countWrapper.and(w -> w.like("perm_code", keyword).or().like("perm_name", keyword));
        }
        long total = permissionMapper.selectCount(countWrapper);

        // 列表查询（含排序 + 分页）
        QueryWrapper<Permission> listWrapper = new QueryWrapper<>();
        listWrapper.eq("active", 1);
        if (keyword != null && !keyword.isEmpty()) {
            listWrapper.and(w -> w.like("perm_code", keyword).or().like("perm_name", keyword));
        }
        listWrapper.orderByAsc("perm_id");
        int offset = (page - 1) * size;
        listWrapper.last("LIMIT " + offset + "," + size);
        List<Permission> permissions = permissionMapper.selectList(listWrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (Permission p : permissions) {
            Map<String, Object> item = new HashMap<>();
            item.put("permId", p.getPermId());
            item.put("permCode", p.getPermCode());
            item.put("permName", p.getPermName());
            item.put("active", p.getActive());
            list.add(item);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        data.put("total", total);
        data.put("page", page);
        data.put("size", size);
        result.put("data", data);
        return result;
    }

    // ==================== 分组权限管理 ====================

    public Map<String, Object> createGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = request.get("groupId");
        Object permIdObj = request.get("permId");
        if (groupIdObj == null || permIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 和 permId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        // 校验分组存在
        Group group = groupMapper.selectById(groupId);
        if (group == null || group.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "分组不存在");
            return result;
        }

        // 校验权限存在
        Permission permission = permissionMapper.selectById(permId);
        if (permission == null || permission.getActive() == 0) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        // 检查是否已关联
        QueryWrapper<GroupPermission> wrapper = new QueryWrapper<>();
        wrapper.eq("group_id", groupId);
        wrapper.eq("perm_id", permId);
        if (groupPermissionMapper.selectOne(wrapper) != null) {
            result.put("code", 409);
            result.put("message", "该分组已关联此权限");
            return result;
        }

        GroupPermission gp = new GroupPermission();
        gp.setGroupId(groupId);
        gp.setPermId(permId);
        gp.setStatus("ACTIVE");
        gp.setCreatedAt(LocalDateTime.now());
        groupPermissionMapper.insert(gp);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> deleteGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        GroupPermission gp = groupPermissionMapper.selectById(id);
        if (gp == null) {
            result.put("code", 404);
            result.put("message", "分组权限关联不存在");
            return result;
        }

        groupPermissionMapper.deleteById(id);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> updateGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        GroupPermission gp = groupPermissionMapper.selectById(id);
        if (gp == null) {
            result.put("code", 404);
            result.put("message", "分组权限关联不存在");
            return result;
        }

        if (request.containsKey("permId")) {
            Long newPermId = Long.valueOf(String.valueOf(request.get("permId")));

            // 幂等：检查新权限是否已关联到该分组
            if (!newPermId.equals(gp.getPermId())) {
                QueryWrapper<GroupPermission> dupWrapper = new QueryWrapper<>();
                dupWrapper.eq("group_id", gp.getGroupId())
                        .eq("perm_id", newPermId)
                        .ne("id", id);
                if (groupPermissionMapper.selectCount(dupWrapper) > 0) {
                    result.put("code", 409);
                    result.put("message", "该分组已关联此权限");
                    return result;
                }
            }
            gp.setPermId(newPermId);
        }
        groupPermissionMapper.updateById(gp);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> searchGroupPermissions(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = params.get("groupId");
        if (groupIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));

        QueryWrapper<GroupPermission> wrapper = new QueryWrapper<>();
        wrapper.eq("group_id", groupId);
        List<GroupPermission> gpList = groupPermissionMapper.selectList(wrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (GroupPermission gp : gpList) {
            Permission p = permissionMapper.selectById(gp.getPermId());
            if (p != null) {
                Map<String, Object> item = new HashMap<>();
                item.put("id", gp.getId());
                item.put("groupId", gp.getGroupId());
                item.put("permId", p.getPermId());
                item.put("permCode", p.getPermCode());
                item.put("permName", p.getPermName());
                list.add(item);
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        result.put("data", data);
        return result;
    }

    // ==================== 用户直接权限管理 ====================

    public Map<String, Object> createUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        Object permIdObj = request.get("permId");
        if (userIdObj == null || permIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 和 permId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        Permission permission = permissionMapper.selectById(permId);
        if (permission == null || permission.getActive() == 0) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        QueryWrapper<UserPermission> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("perm_id", permId);
        if (userPermissionMapper.selectOne(wrapper) != null) {
            result.put("code", 409);
            result.put("message", "用户已拥有该权限");
            return result;
        }

        UserPermission up = new UserPermission();
        up.setUserId(userId);
        up.setPermId(permId);
        up.setStatus("ACTIVE");
        up.setCreatedAt(LocalDateTime.now());
        userPermissionMapper.insert(up);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> deleteUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        UserPermission up = userPermissionMapper.selectById(id);
        if (up == null) {
            result.put("code", 404);
            result.put("message", "用户权限关联不存在");
            return result;
        }

        userPermissionMapper.deleteById(id);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> updateUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        UserPermission up = userPermissionMapper.selectById(id);
        if (up == null) {
            result.put("code", 404);
            result.put("message", "用户权限关联不存在");
            return result;
        }

        if (request.containsKey("permId")) {
            Long newPermId = Long.valueOf(String.valueOf(request.get("permId")));

            // 幂等：检查新权限是否已分配给该用户
            if (!newPermId.equals(up.getPermId())) {
                QueryWrapper<UserPermission> dupWrapper = new QueryWrapper<>();
                dupWrapper.eq("user_id", up.getUserId())
                        .eq("perm_id", newPermId)
                        .ne("id", id);
                if (userPermissionMapper.selectCount(dupWrapper) > 0) {
                    result.put("code", 409);
                    result.put("message", "用户已拥有该权限");
                    return result;
                }
            }

            Permission permission = permissionMapper.selectById(newPermId);
            if (permission == null || permission.getActive() == 0) {
                result.put("code", 404);
                result.put("message", "权限不存在");
                return result;
            }
            up.setPermId(newPermId);
        }
        userPermissionMapper.updateById(up);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    public Map<String, Object> searchUserPermissions(Map<String, Object> params) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = params.get("userId");
        if (userIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));

        QueryWrapper<UserPermission> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        String statusFilter = (String) params.get("status");
        if (statusFilter != null && !statusFilter.isBlank()) {
            wrapper.eq("status", statusFilter.trim());
        }
        List<UserPermission> upList = userPermissionMapper.selectList(wrapper);

        List<Map<String, Object>> list = new ArrayList<>();
        for (UserPermission up : upList) {
            Permission p = permissionMapper.selectById(up.getPermId());
            if (p != null) {
                Map<String, Object> item = new HashMap<>();
                item.put("id", up.getId());
                item.put("userId", up.getUserId());
                item.put("permId", p.getPermId());
                item.put("permCode", p.getPermCode());
                item.put("permName", p.getPermName());
                item.put("status", up.getStatus());
                item.put("createdAt", up.getCreatedAt() != null ? up.getCreatedAt().toString() : null);
                list.add(item);
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("list", list);
        result.put("data", data);
        return result;
    }

    // ==================== 权限申请与审批 ====================

    /**
     * 用户申请权限（1.1.11）
     * 三步拦截：Token校验（由 topbiz 完成）→ 查重已有权限(ACTIVE) → 查重在途申请(PENDING)
     */
    public Map<String, Object> applyUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        Object permIdObj = request.get("permId");
        if (userIdObj == null || permIdObj == null) {
            result.put("code", 400);
            result.put("message", "userId 和 permId 必填");
            return result;
        }
        Long userId = Long.valueOf(String.valueOf(userIdObj));
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        // 校验用户存在
        User user = userMapper.selectById(userId);
        if (user == null || user.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "用户不存在");
            return result;
        }

        // 校验权限存在
        Permission permission = permissionMapper.selectById(permId);
        if (permission == null || permission.getActive() == 0) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        // 第一步：查重已有权限（status=ACTIVE）
        QueryWrapper<UserPermission> activeWrapper = new QueryWrapper<>();
        activeWrapper.eq("user_id", userId);
        activeWrapper.eq("perm_id", permId);
        activeWrapper.eq("status", "ACTIVE");
        if (userPermissionMapper.selectOne(activeWrapper) != null) {
            result.put("code", 409);
            result.put("message", "您已拥有该权限，无需重复申请");
            return result;
        }

        // 第二步：查重在途申请（status=PENDING）
        QueryWrapper<UserPermission> pendingWrapper = new QueryWrapper<>();
        pendingWrapper.eq("user_id", userId);
        pendingWrapper.eq("perm_id", permId);
        pendingWrapper.eq("status", "PENDING");
        if (userPermissionMapper.selectOne(pendingWrapper) != null) {
            result.put("code", 409);
            result.put("message", "您已提交过该权限的申请，请等待审批");
            return result;
        }

        // 第三步：创建申请记录（status=PENDING）
        UserPermission up = new UserPermission();
        up.setUserId(userId);
        up.setPermId(permId);
        up.setStatus("PENDING");
        up.setCreatedAt(LocalDateTime.now());
        userPermissionMapper.insert(up);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("id", up.getId());
        data.put("status", "PENDING");
        result.put("data", data);
        return result;
    }

    /**
     * 管理员审批通过用户权限申请
     */
    public Map<String, Object> approveUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        UserPermission up = userPermissionMapper.selectById(id);
        if (up == null) {
            result.put("code", 404);
            result.put("message", "申请记录不存在");
            return result;
        }

        if (!"PENDING".equals(up.getStatus())) {
            result.put("code", 400);
            result.put("message", "该申请状态为 " + up.getStatus() + "，无法审批");
            return result;
        }

        up.setStatus("ACTIVE");
        userPermissionMapper.updateById(up);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 管理员驳回用户权限申请
     */
    public Map<String, Object> rejectUserPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        UserPermission up = userPermissionMapper.selectById(id);
        if (up == null) {
            result.put("code", 404);
            result.put("message", "申请记录不存在");
            return result;
        }

        if (!"PENDING".equals(up.getStatus())) {
            result.put("code", 400);
            result.put("message", "该申请状态为 " + up.getStatus() + "，无法审批");
            return result;
        }

        up.setStatus("REJECTED");
        userPermissionMapper.updateById(up);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 组申请权限（1.1.13.5）
     * 逻辑与用户申请权限对称：查重 ACTIVE → 查重 PENDING → 创建 PENDING 记录
     */
    public Map<String, Object> applyGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object groupIdObj = request.get("groupId");
        Object permIdObj = request.get("permId");
        if (groupIdObj == null || permIdObj == null) {
            result.put("code", 400);
            result.put("message", "groupId 和 permId 必填");
            return result;
        }
        Long groupId = Long.valueOf(String.valueOf(groupIdObj));
        Long permId = Long.valueOf(String.valueOf(permIdObj));

        // 校验分组存在
        Group group = groupMapper.selectById(groupId);
        if (group == null || group.getIsDeleted() == 1) {
            result.put("code", 404);
            result.put("message", "分组不存在");
            return result;
        }

        // 校验权限存在
        Permission permission = permissionMapper.selectById(permId);
        if (permission == null || permission.getActive() == 0) {
            result.put("code", 404);
            result.put("message", "权限不存在");
            return result;
        }

        // 第一步：查重已有权限（status=ACTIVE）
        QueryWrapper<GroupPermission> activeWrapper = new QueryWrapper<>();
        activeWrapper.eq("group_id", groupId);
        activeWrapper.eq("perm_id", permId);
        activeWrapper.eq("status", "ACTIVE");
        if (groupPermissionMapper.selectOne(activeWrapper) != null) {
            result.put("code", 409);
            result.put("message", "该分组已拥有此权限，无需重复申请");
            return result;
        }

        // 第二步：查重在途申请（status=PENDING）
        QueryWrapper<GroupPermission> pendingWrapper = new QueryWrapper<>();
        pendingWrapper.eq("group_id", groupId);
        pendingWrapper.eq("perm_id", permId);
        pendingWrapper.eq("status", "PENDING");
        if (groupPermissionMapper.selectOne(pendingWrapper) != null) {
            result.put("code", 409);
            result.put("message", "该分组已提交过此权限的申请，请等待审批");
            return result;
        }

        // 第三步：创建申请记录（status=PENDING）
        GroupPermission gp = new GroupPermission();
        gp.setGroupId(groupId);
        gp.setPermId(permId);
        gp.setStatus("PENDING");
        gp.setCreatedAt(LocalDateTime.now());
        groupPermissionMapper.insert(gp);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("id", gp.getId());
        data.put("status", "PENDING");
        result.put("data", data);
        return result;
    }

    /**
     * 管理员审批通过组权限申请
     */
    public Map<String, Object> approveGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        GroupPermission gp = groupPermissionMapper.selectById(id);
        if (gp == null) {
            result.put("code", 404);
            result.put("message", "申请记录不存在");
            return result;
        }

        if (!"PENDING".equals(gp.getStatus())) {
            result.put("code", 400);
            result.put("message", "该申请状态为 " + gp.getStatus() + "，无法审批");
            return result;
        }

        gp.setStatus("ACTIVE");
        groupPermissionMapper.updateById(gp);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 管理员驳回组权限申请
     */
    public Map<String, Object> rejectGroupPermission(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object idObj = request.get("id");
        if (idObj == null) {
            result.put("code", 400);
            result.put("message", "id 必填");
            return result;
        }
        Long id = Long.valueOf(String.valueOf(idObj));

        GroupPermission gp = groupPermissionMapper.selectById(id);
        if (gp == null) {
            result.put("code", 404);
            result.put("message", "申请记录不存在");
            return result;
        }

        if (!"PENDING".equals(gp.getStatus())) {
            result.put("code", 400);
            result.put("message", "该申请状态为 " + gp.getStatus() + "，无法审批");
            return result;
        }

        gp.setStatus("REJECTED");
        groupPermissionMapper.updateById(gp);

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    // ==================== 自驱任务 ====================

    /**
     * 认证过期检测：扫描 user_auth.expired_at 超过阈值的用户，标记状态为 EXPIRED
     */
    public Map<String, Object> expireStaleAuths(int days) {
        Map<String, Object> result = new HashMap<>();
        LocalDateTime threshold = LocalDateTime.now().minusDays(days);

        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.isNotNull("expired_at");
        authWrapper.lt("expired_at", threshold);
        List<UserAuth> expiredAuths = userAuthMapper.selectList(authWrapper);

        Set<Long> affectedUserIds = new LinkedHashSet<>();
        for (UserAuth auth : expiredAuths) {
            User user = userMapper.selectById(auth.getUserId());
            if (user != null && user.getIsDeleted() == 0 && "ACTIVE".equals(user.getStatus())) {
                user.setStatus("EXPIRED");
                user.setUpdatedAt(LocalDateTime.now());
                userMapper.updateById(user);
                affectedUserIds.add(user.getUserId());
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("affectedCount", affectedUserIds.size());
        data.put("threshold", threshold.toString());
        result.put("data", data);
        return result;
    }

    /**
     * 长期未活跃用户识别：扫描 last_login_at 超过阈值的活跃用户，标记为 INACTIVE
     */
    public Map<String, Object> deactivateInactiveUsers(int days) {
        Map<String, Object> result = new HashMap<>();
        LocalDateTime threshold = LocalDateTime.now().minusDays(days);

        QueryWrapper<User> wrapper = new QueryWrapper<>();
        wrapper.eq("is_deleted", 0);
        wrapper.eq("status", "ACTIVE");
        wrapper.and(w -> w.isNull("last_login_at").or().lt("last_login_at", threshold));
        List<User> inactiveUsers = userMapper.selectList(wrapper);

        int count = 0;
        for (User user : inactiveUsers) {
            user.setStatus("INACTIVE");
            user.setUpdatedAt(LocalDateTime.now());
            userMapper.updateById(user);
            count++;
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("affectedCount", count);
        data.put("threshold", threshold.toString());
        result.put("data", data);
        return result;
    }

    /**
     * 物理删除已注销用户（超过保留期限）
     */
    public Map<String, Object> purgeDeregisteredUsers(int days) {
        Map<String, Object> result = new HashMap<>();
        LocalDateTime threshold = LocalDateTime.now().minusDays(days);

        QueryWrapper<User> wrapper = new QueryWrapper<>();
        wrapper.eq("status", "DEREGISTERED");
        wrapper.lt("updated_at", threshold);
        List<User> deregisteredUsers = userMapper.selectList(wrapper);

        int count = 0;
        for (User user : deregisteredUsers) {
            physicalDeleteUser(user.getUserId());
            count++;
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("deletedCount", count);
        data.put("threshold", threshold.toString());
        result.put("data", data);
        return result;
    }

    /**
     * 物理删除用户及其所有关联数据
     */
    private void physicalDeleteUser(Long userId) {
        QueryWrapper<UserAuth> authWrapper = new QueryWrapper<>();
        authWrapper.eq("user_id", userId);
        userAuthMapper.delete(authWrapper);

        QueryWrapper<UserGroup> ugWrapper = new QueryWrapper<>();
        ugWrapper.eq("user_id", userId);
        userGroupMapper.delete(ugWrapper);

        QueryWrapper<UserPermission> upWrapper = new QueryWrapper<>();
        upWrapper.eq("user_id", userId);
        userPermissionMapper.delete(upWrapper);

        userMapper.deleteById(userId);
    }

    // ==================== 数据清理任务 ====================

    /**
     * 清理用户过期缓存（1.2.3.1）
     * 建立缓存键命名规范与版本管理策略。
     * 当前 Shiro 会话缓存由 Redis TTL 自动管理，此方法预留为应用级缓存清理入口。
     *
     * 缓存键命名规范：
     *   user:perm:v{version}:{userId}    — 用户权限缓存
     *   user:profile:v{version}:{userId} — 用户信息缓存
     *   shiro:session:{sessionId}        — Shiro 会话（由 Spring Session 管理）
     *
     * 版本轮换时，旧版本缓存由 Redis TTL 自动过期，无需主动删除。
     */
    public Map<String, Object> cleanExpiredCaches() {
        Map<String, Object> result = new HashMap<>();
        // Shiro 会话缓存由 Redis TTL 自动管理，应用级缓存尚未大量使用
        // 此端点预留为缓存版本升级时的旧版 Key 清理入口
        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("note", "Redis TTL 自动管理会话过期；应用级缓存启用后可通过此端点触发版本清理");
        data.put("cacheKeyConventions", new String[]{
                "user:perm:v{version}:{userId}",
                "user:profile:v{version}:{userId}",
                "shiro:session:{sessionId}"
        });
        result.put("data", data);
        return result;
    }

    /**
     * 清理用户过期数据（1.2.3.3）
     * 物理删除超过保留期限的已驳回权限申请记录，防止 junction 表无限增长。
     *
     * @param retentionDays 保留天数（默认 90 天），超过此期限的 REJECTED 记录将被物理删除
     */
    public Map<String, Object> cleanExpiredData(int retentionDays) {
        Map<String, Object> result = new HashMap<>();
        LocalDateTime threshold = LocalDateTime.now().minusDays(retentionDays);

        // 1. 清理过期的 REJECTED 用户权限申请记录
        QueryWrapper<UserPermission> upWrapper = new QueryWrapper<>();
        upWrapper.eq("status", "REJECTED");
        upWrapper.lt("created_at", threshold);
        long upDeleted = userPermissionMapper.selectCount(upWrapper);
        if (upDeleted > 0) {
            userPermissionMapper.delete(upWrapper);
        }

        // 2. 清理过期的 REJECTED 组权限申请记录
        QueryWrapper<GroupPermission> gpWrapper = new QueryWrapper<>();
        gpWrapper.eq("status", "REJECTED");
        gpWrapper.lt("created_at", threshold);
        long gpDeleted = groupPermissionMapper.selectCount(gpWrapper);
        if (gpDeleted > 0) {
            groupPermissionMapper.delete(gpWrapper);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("deletedUserPermissions", upDeleted);
        data.put("deletedGroupPermissions", gpDeleted);
        data.put("retentionDays", retentionDays);
        data.put("threshold", threshold.toString());
        result.put("data", data);
        return result;
    }

    // ==================== v0.4.0: IP 突变检测 & 多端会话管理 ====================

    /**
     * 内联 IP 突变检测（登录时调用）
     * 查询最近 5 条登录历史，统计最近 24 小时内的不同 /16 子网数。
     * ≥3 → 标记 RISKY；≥5 → 标记 LOCKED。
     */
    private void checkIpMutation(Long userId, String currentIp) {
        String currentSubnet = extractSubnet(currentIp);
        if (currentSubnet == null) return;

        LocalDateTime since = LocalDateTime.now().minusHours(24);

        // 查询最近 5 条登录历史
        QueryWrapper<LoginHistory> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.orderByDesc("login_at");
        wrapper.last("LIMIT 5");
        List<LoginHistory> recentLogins = loginHistoryMapper.selectList(wrapper);

        // 统计 24 小时内不同的 /16 子网
        Set<String> subnets = new LinkedHashSet<>();
        subnets.add(currentSubnet);
        for (LoginHistory lh : recentLogins) {
            if (lh.getLoginAt() != null && lh.getLoginAt().isAfter(since)) {
                String sn = extractSubnet(lh.getClientIp());
                if (sn != null) subnets.add(sn);
            }
        }

        int distinctSubnets = subnets.size();
        if (distinctSubnets >= 5) {
            // 锁定账户
            User user = userMapper.selectById(userId);
            if (user != null && !"LOCKED".equals(user.getStatus())) {
                user.setStatus("LOCKED");
                user.setUpdatedAt(LocalDateTime.now());
                userMapper.updateById(user);
                System.err.println("[SECURITY] 用户 " + userId + " 24h 内从 " + distinctSubnets
                        + " 个不同 /16 子网登录，已自动锁定。子网: " + subnets);
            }
        } else if (distinctSubnets >= 3) {
            // 标记为风险
            User user = userMapper.selectById(userId);
            if (user != null && "ACTIVE".equals(user.getStatus())) {
                user.setStatus("RISKY");
                user.setUpdatedAt(LocalDateTime.now());
                userMapper.updateById(user);
                System.err.println("[SECURITY] 用户 " + userId + " 24h 内从 " + distinctSubnets
                        + " 个不同 /16 子网登录，已标记 RISKY。子网: " + subnets);
            }
        }
    }

    /**
     * 提取 IPv4 的 /16 子网前缀（前两个 octet）
     * 例: "192.168.1.100" → "192.168"
     */
    private String extractSubnet(String ip) {
        if (ip == null || ip.isEmpty()) return null;
        String[] parts = ip.split("\\.");
        if (parts.length >= 2) {
            return parts[0] + "." + parts[1];
        }
        return null;
    }

    /**
     * IP 突变定时扫描（1.2.2.2 调度任务）
     * 扫描 login_history，对 24h 内从多个 /16 子网登录的用户标记 RISKY/LOCKED。
     */
    public Map<String, Object> scanIpMutations(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();
        int hours = request.containsKey("hours") ? parseIntOrDefault(request.get("hours"), 24) : 24;
        LocalDateTime since = LocalDateTime.now().minusHours(hours);

        // 查询所有在时间窗口内的登录历史
        QueryWrapper<LoginHistory> wrapper = new QueryWrapper<>();
        wrapper.ge("login_at", since);
        wrapper.orderByAsc("user_id");
        List<LoginHistory> allLogins = loginHistoryMapper.selectList(wrapper);

        // 按 userId 分组统计不同子网
        Map<Long, Set<String>> userSubnets = new LinkedHashMap<>();
        for (LoginHistory lh : allLogins) {
            String subnet = extractSubnet(lh.getClientIp());
            if (subnet != null) {
                userSubnets.computeIfAbsent(lh.getUserId(), k -> new LinkedHashSet<>()).add(subnet);
            }
        }

        int riskyCount = 0;
        int lockedCount = 0;
        for (Map.Entry<Long, Set<String>> entry : userSubnets.entrySet()) {
            Long userId = entry.getKey();
            int distinct = entry.getValue().size();

            User user = userMapper.selectById(userId);
            if (user == null || user.getIsDeleted() == 1) continue;

            if (distinct >= 5 && !"LOCKED".equals(user.getStatus())) {
                user.setStatus("LOCKED");
                user.setUpdatedAt(LocalDateTime.now());
                userMapper.updateById(user);
                lockedCount++;
            } else if (distinct >= 3 && "ACTIVE".equals(user.getStatus())) {
                user.setStatus("RISKY");
                user.setUpdatedAt(LocalDateTime.now());
                userMapper.updateById(user);
                riskyCount++;
            }
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("riskyCount", riskyCount);
        data.put("lockedCount", lockedCount);
        data.put("scannedUsers", userSubnets.size());
        data.put("hours", hours);
        result.put("data", data);
        return result;
    }

    // ==================== v0.4.0: 多端会话管理 ====================

    /**
     * 注册用户会话（登录成功后调用，按 userId + deviceId upsert）
     */
    public Map<String, Object> registerSession(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();

        Object userIdObj = request.get("userId");
        String sessionId = (String) request.get("sessionId");
        String deviceId = (String) request.get("deviceId");
        String deviceType = (String) request.get("deviceType");
        String clientIp = (String) request.get("clientIp");
        String userAgent = (String) request.get("userAgent");

        if (userIdObj == null || sessionId == null) {
            result.put("code", 400);
            result.put("message", "userId 和 sessionId 必填");
            return result;
        }
        if (deviceId == null || deviceId.isBlank()) {
            result.put("code", 400);
            result.put("message", "deviceId 必填");
            return result;
        }

        Long userId = Long.valueOf(String.valueOf(userIdObj));
        deviceId = deviceId.trim();

        QueryWrapper<UserSession> bySession = new QueryWrapper<>();
        bySession.eq("session_id", sessionId);
        if (userSessionMapper.selectCount(bySession) > 0) {
            result.put("code", 0);
            result.put("message", "session already registered");
            return result;
        }

        QueryWrapper<UserSession> byDevice = new QueryWrapper<>();
        byDevice.eq("user_id", userId);
        byDevice.eq("device_id", deviceId);
        UserSession existing = userSessionMapper.selectOne(byDevice);

        LocalDateTime now = LocalDateTime.now();
        if (existing != null) {
            existing.setSessionId(sessionId);
            existing.setDeviceType(deviceType != null ? deviceType : "UNKNOWN");
            existing.setClientIp(clientIp);
            existing.setUserAgent(userAgent);
            existing.setLoginAt(now);
            existing.setLastActiveAt(now);
            existing.setStatus("ACTIVE");
            userSessionMapper.updateById(existing);
        } else {
            UserSession session = new UserSession();
            session.setUserId(userId);
            session.setDeviceId(deviceId);
            session.setSessionId(sessionId);
            session.setDeviceType(deviceType != null ? deviceType : "UNKNOWN");
            session.setClientIp(clientIp);
            session.setUserAgent(userAgent);
            session.setLoginAt(now);
            session.setLastActiveAt(now);
            session.setStatus("ACTIVE");
            userSessionMapper.insert(session);
        }

        result.put("code", 0);
        result.put("message", "ok");
        return result;
    }

    /**
     * 查询用户的所有活跃会话
     */
    public Map<String, Object> getUserSessions(Long userId) {
        Map<String, Object> result = new HashMap<>();

        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("status", "ACTIVE");
        wrapper.orderByDesc("login_at");
        List<UserSession> sessions = userSessionMapper.selectList(wrapper);

        List<Map<String, Object>> sessionList = new ArrayList<>();
        for (UserSession s : sessions) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("id", s.getId());
            item.put("deviceId", s.getDeviceId());
            item.put("sessionId", s.getSessionId());
            item.put("deviceType", s.getDeviceType());
            item.put("clientIp", s.getClientIp());
            item.put("userAgent", s.getUserAgent());
            item.put("loginAt", s.getLoginAt() != null ? s.getLoginAt().toString() : null);
            item.put("lastActiveAt", s.getLastActiveAt() != null ? s.getLastActiveAt().toString() : null);
            sessionList.add(item);
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("sessions", sessionList);
        data.put("count", sessionList.size());
        result.put("data", data);
        return result;
    }

    /**
     * 终止指定设备（标记为 TERMINATED，返回 sessionId 供 BFF 清理 Redis）
     */
    public Map<String, Object> terminateDevice(Long userId, String deviceId) {
        Map<String, Object> result = new HashMap<>();

        if (deviceId == null || deviceId.isBlank()) {
            result.put("code", 400);
            result.put("message", "deviceId 不能为空");
            return result;
        }

        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("device_id", deviceId.trim());
        wrapper.eq("status", "ACTIVE");
        UserSession session = userSessionMapper.selectOne(wrapper);

        if (session == null) {
            result.put("code", 404);
            result.put("message", "设备不存在或已下线");
            return result;
        }

        session.setStatus("TERMINATED");
        session.setLastActiveAt(LocalDateTime.now());
        userSessionMapper.updateById(session);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("deviceId", deviceId);
        data.put("sessionId", session.getSessionId());
        data.put("userId", userId);
        result.put("data", data);
        return result;
    }

    /**
     * 终止指定会话（标记为 TERMINATED）
     */
    public Map<String, Object> terminateSession(String sessionId) {
        Map<String, Object> result = new HashMap<>();

        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("session_id", sessionId);
        UserSession session = userSessionMapper.selectOne(wrapper);

        if (session == null) {
            result.put("code", 404);
            result.put("message", "会话不存在");
            return result;
        }

        session.setStatus("TERMINATED");
        session.setLastActiveAt(LocalDateTime.now());
        userSessionMapper.updateById(session);

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("sessionId", sessionId);
        data.put("deviceId", session.getDeviceId());
        data.put("userId", session.getUserId());
        result.put("data", data);
        return result;
    }

    private void terminateAllActiveSessions(Long userId) {
        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("status", "ACTIVE");
        List<UserSession> sessions = userSessionMapper.selectList(wrapper);
        for (UserSession s : sessions) {
            s.setStatus("TERMINATED");
            s.setLastActiveAt(LocalDateTime.now());
            userSessionMapper.updateById(s);
        }
    }

    /**
     * 终止用户除当前会话/设备外的所有其他活跃会话
     */
    public Map<String, Object> terminateOtherSessions(Long userId, String currentSessionId, String currentDeviceId) {
        Map<String, Object> result = new HashMap<>();

        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("user_id", userId);
        wrapper.eq("status", "ACTIVE");
        if (currentSessionId != null && !currentSessionId.isBlank()) {
            wrapper.ne("session_id", currentSessionId);
        }
        if (currentDeviceId != null && !currentDeviceId.isBlank()) {
            wrapper.ne("device_id", currentDeviceId.trim());
        }
        List<UserSession> others = userSessionMapper.selectList(wrapper);

        int count = 0;
        for (UserSession s : others) {
            s.setStatus("TERMINATED");
            s.setLastActiveAt(LocalDateTime.now());
            userSessionMapper.updateById(s);
            count++;
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("terminatedCount", count);
        result.put("data", data);
        return result;
    }

    /**
     * 清理过期会话（2.1.5 调度任务）
     * 将创建超过 sessionTtlMinutes 分钟且仍为 ACTIVE 的会话标记为 EXPIRED。
     */
    public Map<String, Object> cleanStaleSessions(Map<String, Object> request) {
        Map<String, Object> result = new HashMap<>();
        int ttlMinutes = request.containsKey("ttlMinutes") ? parseIntOrDefault(request.get("ttlMinutes"), 30) : 30;
        LocalDateTime threshold = LocalDateTime.now().minusMinutes(ttlMinutes);

        QueryWrapper<UserSession> wrapper = new QueryWrapper<>();
        wrapper.eq("status", "ACTIVE");
        wrapper.lt("login_at", threshold);
        List<UserSession> staleSessions = userSessionMapper.selectList(wrapper);

        int count = 0;
        for (UserSession s : staleSessions) {
            s.setStatus("EXPIRED");
            s.setLastActiveAt(LocalDateTime.now());
            userSessionMapper.updateById(s);
            count++;
        }

        result.put("code", 0);
        result.put("message", "ok");
        Map<String, Object> data = new HashMap<>();
        data.put("expiredCount", count);
        data.put("ttlMinutes", ttlMinutes);
        result.put("data", data);
        return result;
    }

    // ==================== 工具方法 ====================

    private int parseIntOrDefault(Object obj, int defaultValue) {
        if (obj == null) return defaultValue;
        try {
            return Integer.parseInt(String.valueOf(obj));
        } catch (NumberFormatException e) {
            return defaultValue;
        }
    }
}
