package org.example.topbiz.service;

import org.example.topbiz.config.OAuthProperties;
import org.example.topbiz.feign.LogServiceClient;
import org.example.topbiz.feign.UserServiceClient;
import org.example.topbiz.support.FeishuApiClient;
import org.example.topbiz.support.WechatApiClient;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

/**
 * OAuth 第三方登录编排服务（飞书、微信扫码登录/注册）。
 */
@Service
public class OAuthService {

    private static final Logger log = LoggerFactory.getLogger(OAuthService.class);

    private static final String REDIS_STATE_PREFIX = "oauth:state:";

    @Autowired
    private OAuthProperties oauthProps;

    @Autowired
    private StringRedisTemplate redisTemplate;

    @Autowired
    private RestTemplate restTemplate;

    @Autowired
    private UserServiceClient userServiceClient;

    @Autowired
    private LogServiceClient logServiceClient;

    @Autowired
    private AuthService authService;

    @Autowired
    private FeishuApiClient feishuApiClient;

    // ==================== 飞书 ====================

    /**
     * 生成飞书授权 URL（含 state 防 CSRF）
     */
    public Map<String, Object> getFeishuAuthorizeUrl() {
        OAuthProperties.Feishu feishu = oauthProps.getFeishu();
        if (!feishu.isEnabled()) {
            return errorResult(503, "飞书 OAuth 未配置（devops.oauth.feishu.enabled=false）");
        }

        String state = UUID.randomUUID().toString();
        redisTemplate.opsForValue().set(REDIS_STATE_PREFIX + state, "feishu", Duration.ofMinutes(15));

        String authUrl = String.format(
                "https://open.feishu.cn/open-apis/authen/v1/authorize?app_id=%s&redirect_uri=%s&state=%s",
                feishu.getAppId(),
                URLEncoder.encode(feishu.getRedirectUri(), StandardCharsets.UTF_8),
                state
        );

        Map<String, Object> data = new HashMap<>();
        data.put("authUrl", authUrl);
        return successResult(data);
    }

    /**
     * 处理飞书 OAuth 回调
     */
    public Map<String, Object> handleFeishuCallback(String code, String state,
                                                     String clientIp, String userAgent,
                                                     String deviceId) {
        OAuthProperties.Feishu feishu = oauthProps.getFeishu();
        if (!feishu.isEnabled()) {
            return errorResult(503, "飞书 OAuth 未配置");
        }

        // 1. 校验 state
        String stateKey = REDIS_STATE_PREFIX + state;
        String stored = redisTemplate.opsForValue().get(stateKey);
        if (stored == null) {
            return errorResult(400, "state 无效或已过期");
        }
        redisTemplate.delete(stateKey);

        // 2. 使用注入的 API 客户端
        try {
            // 3. 获取 app_access_token
            String appToken = feishuApiClient.getAppAccessToken();

            // 4. 用 code 换 user token
            Map<String, Object> tokenData = feishuApiClient.exchangeCodeForUserToken(code, appToken);
            String userAccessToken = (String) tokenData.get("access_token");

            // 5. 获取用户信息
            Map<String, Object> userInfo = feishuApiClient.getUserInfo(userAccessToken);
            String openId = (String) userInfo.get("open_id");
            String name = (String) userInfo.get("name");
            String avatarUrl = (String) userInfo.get("avatar_url");

            // 6. 调用 user-service 进行认证（自动注册/登录）
            return authenticateAndLogin("FEISHU", openId, name, avatarUrl,
                    clientIp, userAgent, deviceId);

        } catch (Exception e) {
            log.error("飞书 OAuth 回调处理失败", e);
            return errorResult(500, "飞书登录失败: " + e.getMessage());
        }
    }

    // ==================== 微信 ====================

    /**
     * 生成微信扫码登录 URL
     */
    public Map<String, Object> getWechatAuthorizeUrl() {
        OAuthProperties.Wechat wechat = oauthProps.getWechat();
        if (!wechat.isEnabled()) {
            return errorResult(503, "微信 OAuth 未配置（devops.oauth.wechat.enabled=false）");
        }

        String state = UUID.randomUUID().toString();
        redisTemplate.opsForValue().set(REDIS_STATE_PREFIX + state, "wechat", Duration.ofMinutes(15));

        WechatApiClient wechatClient = new WechatApiClient(
                wechat.getAppId(), wechat.getAppSecret(), wechat.getRedirectUri(), restTemplate);
        String authUrl = wechatClient.buildQrConnectUrl(state);

        Map<String, Object> data = new HashMap<>();
        data.put("authUrl", authUrl);
        return successResult(data);
    }

    /**
     * 处理微信 OAuth 回调
     */
    public Map<String, Object> handleWechatCallback(String code, String state,
                                                     String clientIp, String userAgent,
                                                     String deviceId) {
        OAuthProperties.Wechat wechat = oauthProps.getWechat();
        if (!wechat.isEnabled()) {
            return errorResult(503, "微信 OAuth 未配置");
        }

        // 1. 校验 state
        String stateKey = REDIS_STATE_PREFIX + state;
        String stored = redisTemplate.opsForValue().get(stateKey);
        if (stored == null) {
            return errorResult(400, "state 无效或已过期");
        }
        redisTemplate.delete(stateKey);

        // 2. 创建 API 客户端
        WechatApiClient wechatClient = new WechatApiClient(
                wechat.getAppId(), wechat.getAppSecret(), wechat.getRedirectUri(), restTemplate);

        try {
            // 3. 用 code 换 token
            Map<String, Object> tokenData = wechatClient.exchangeCodeForToken(code);
            String accessToken = (String) tokenData.get("access_token");
            String openid = (String) tokenData.get("openid");
            // unionid 跨应用唯一标识，优先使用
            String unionid = (String) tokenData.get("unionid");
            String identifier = (unionid != null && !unionid.isBlank()) ? unionid : openid;

            // 4. 获取用户信息
            Map<String, Object> userInfo = wechatClient.getUserInfo(accessToken, openid);
            String nickname = (String) userInfo.get("nickname");
            String headimgurl = (String) userInfo.get("headimgurl");

            // 5. 调用 user-service 进行认证
            return authenticateAndLogin("WECHAT", identifier, nickname, headimgurl,
                    clientIp, userAgent, deviceId);

        } catch (Exception e) {
            log.error("微信 OAuth 回调处理失败", e);
            return errorResult(500, "微信登录失败: " + e.getMessage());
        }
    }

    // ==================== 内部方法 ====================

    /**
     * 调用 user-service oauthAuthenticate，然后建立 Shiro 会话
     */
    private Map<String, Object> authenticateAndLogin(String identityType, String identifier,
                                                      String displayName, String avatarUrl,
                                                      String clientIp, String userAgent,
                                                      String deviceId) {
        // 1. 调用 user-service 认证
        Map<String, Object> authRequest = new HashMap<>();
        authRequest.put("identityType", identityType);
        authRequest.put("identifier", identifier);
        authRequest.put("displayName", displayName);
        authRequest.put("avatarUrl", avatarUrl);
        authRequest.put("clientIp", clientIp);
        authRequest.put("userAgent", userAgent);

        Map<String, Object> authResult = userServiceClient.oauthAuthenticate(authRequest);

        if (authResult == null || !"0".equals(String.valueOf(authResult.get("code")))) {
            return authResult;
        }

        // 2. 获取 userId
        Map<String, Object> data = (Map<String, Object>) authResult.get("data");
        if (data == null || data.get("userId") == null) {
            return errorResult(500, "OAuth 认证返回数据异常");
        }
        Long userId = Long.valueOf(String.valueOf(data.get("userId")));
        boolean isNew = Boolean.TRUE.equals(data.get("isNew"));

        // 3. 建立 Shiro 会话（复用 AuthService 的会话建立逻辑）
        authService.establishLoginSession(userId, clientIp, userAgent, deviceId);

        // 4. 审计日志
        recordAudit(userId, isNew ? "USER_OAUTH_REGISTER" : "USER_OAUTH_LOGIN",
                identityType + ":" + identifier);

        return authResult;
    }

    private void recordAudit(Long userId, String operation, String targetId) {
        try {
            Map<String, Object> logRequest = new HashMap<>();
            logRequest.put("trace_id", MDC.get("traceId"));
            logRequest.put("user_id", userId);
            logRequest.put("operation", operation);
            logRequest.put("target_id", targetId);
            logRequest.put("success", true);
            logRequest.put("detail", operation + " via OAuth");
            logServiceClient.recordAudit(logRequest);
        } catch (Exception e) {
            log.warn("OAuth 审计日志记录失败: {}", e.getMessage());
        }
    }

    // ==================== 工具方法 ====================

    private Map<String, Object> successResult(Map<String, Object> data) {
        Map<String, Object> result = new HashMap<>();
        result.put("code", 0);
        result.put("message", "ok");
        result.put("data", data);
        return result;
    }

    private Map<String, Object> errorResult(int code, String message) {
        Map<String, Object> result = new HashMap<>();
        result.put("code", code);
        result.put("message", message);
        return result;
    }
}
