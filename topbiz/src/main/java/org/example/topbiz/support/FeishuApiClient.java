package org.example.topbiz.support;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.example.topbiz.config.OAuthProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.*;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;

import java.time.Duration;
import java.util.HashMap;
import java.util.Map;

/**
 * 飞书开放平台 API 客户端（OAuth + 消息推送）。
 * 通过 RestTemplate 直接调用飞书 REST API，无需引入重量级 SDK。
 *
 * 飞书 OAuth 流程：
 * 1. 获取 app_access_token（缓存于 Redis，2h TTL）
 * 2. 用授权码换取 user_access_token
 * 3. 用 user_access_token 获取用户信息
 *
 * 飞书消息推送：
 * 4. 发送消息到指定用户（支持 open_id/union_id/email/chat_id）
 */
@Component
public class FeishuApiClient {

    private static final Logger log = LoggerFactory.getLogger(FeishuApiClient.class);

    private static final String APP_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal";
    private static final String USER_TOKEN_URL = "https://open.feishu.cn/open-apis/authen/v1/oidc/access_token";
    private static final String USER_INFO_URL = "https://open.feishu.cn/open-apis/authen/v1/user_info";
    private static final String SEND_MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages";
    private static final String REDIS_KEY_APP_TOKEN = "oauth:feishu:app_token";

    private final String appId;
    private final String appSecret;
    private final RestTemplate restTemplate;
    private final StringRedisTemplate redisTemplate;
    private final ObjectMapper objectMapper = new ObjectMapper();

    @Autowired
    public FeishuApiClient(OAuthProperties oauthProps,
                           RestTemplate restTemplate, StringRedisTemplate redisTemplate) {
        OAuthProperties.Feishu feishu = oauthProps.getFeishu();
        this.appId = feishu.getAppId();
        this.appSecret = feishu.getAppSecret();
        this.restTemplate = restTemplate;
        this.redisTemplate = redisTemplate;
    }

    /**
     * 获取 app_access_token（带 Redis 缓存，TTL 110 分钟 &lt; 2h 过期时间）
     */
    public String getAppAccessToken() {
        // 尝试从 Redis 获取
        String cached = redisTemplate.opsForValue().get(REDIS_KEY_APP_TOKEN);
        if (cached != null && !cached.isEmpty()) {
            return cached;
        }

        // 请求飞书获取
        Map<String, Object> body = new HashMap<>();
        body.put("app_id", appId);
        body.put("app_secret", appSecret);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        HttpEntity<Map<String, Object>> request = new HttpEntity<>(body, headers);

        try {
            ResponseEntity<Map> response = restTemplate.postForEntity(APP_TOKEN_URL, request, Map.class);
            Map<String, Object> respBody = response.getBody();
            if (respBody == null || !"0".equals(String.valueOf(respBody.get("code")))) {
                log.error("获取飞书 app_access_token 失败: {}", respBody);
                throw new RuntimeException("获取飞书 app_access_token 失败: " + respBody);
            }
            String token = (String) respBody.get("app_access_token");
            // 缓存 110 分钟
            redisTemplate.opsForValue().set(REDIS_KEY_APP_TOKEN, token, Duration.ofMinutes(110));
            return token;
        } catch (Exception e) {
            log.error("获取飞书 app_access_token 异常", e);
            throw new RuntimeException("获取飞书 app_access_token 失败: " + e.getMessage(), e);
        }
    }

    /**
     * 用授权码换取 user_access_token
     */
    public Map<String, Object> exchangeCodeForUserToken(String code, String appAccessToken) {
        Map<String, Object> body = new HashMap<>();
        body.put("grant_type", "authorization_code");
        body.put("code", code);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.setBearerAuth(appAccessToken);
        HttpEntity<Map<String, Object>> request = new HttpEntity<>(body, headers);

        try {
            ResponseEntity<Map> response = restTemplate.postForEntity(USER_TOKEN_URL, request, Map.class);
            Map<String, Object> respBody = response.getBody();
            if (respBody == null || !"0".equals(String.valueOf(respBody.get("code")))) {
                String feishuMsg = respBody != null ? String.valueOf(respBody.getOrDefault("msg", "")) : "无响应";
                log.error("飞书 code 换 token 失败: {}", respBody);
                throw new RuntimeException("飞书授权码换取 token 失败: " + feishuMsg);
            }
            Map<String, Object> data = (Map<String, Object>) respBody.get("data");
            if (data == null) {
                throw new RuntimeException("飞书 token 响应无 data 字段");
            }
            return data; // 包含 access_token, refresh_token, open_id 等
        } catch (RuntimeException e) {
            throw e; // 直接抛出，避免重复包装消息
        } catch (Exception e) {
            log.error("飞书 code 换 token 异常", e);
            throw new RuntimeException("飞书授权码换取 token 失败: " + e.getMessage(), e);
        }
    }

    /**
     * 用 user_access_token 获取用户信息
     */
    public Map<String, Object> getUserInfo(String userAccessToken) {
        HttpHeaders headers = new HttpHeaders();
        headers.setBearerAuth(userAccessToken);
        HttpEntity<Void> request = new HttpEntity<>(headers);

        try {
            ResponseEntity<Map> response = restTemplate.exchange(
                    USER_INFO_URL, HttpMethod.GET, request, Map.class);
            Map<String, Object> respBody = response.getBody();
            if (respBody == null || !"0".equals(String.valueOf(respBody.get("code")))) {
                log.error("飞书获取用户信息失败: {}", respBody);
                throw new RuntimeException("飞书获取用户信息失败");
            }
            Map<String, Object> data = (Map<String, Object>) respBody.get("data");
            if (data == null) {
                throw new RuntimeException("飞书用户信息响应无 data 字段");
            }
            return data; // 包含 open_id, union_id, name, avatar_url, email, mobile 等
        } catch (Exception e) {
            log.error("飞书获取用户信息异常", e);
            throw new RuntimeException("飞书获取用户信息失败: " + e.getMessage(), e);
        }
    }

    // ==================== 消息推送 ====================

    /**
     * 发送飞书消息。receiveIdType 支持 "open_id"（默认）、"union_id"、"email"、"chat_id"。
     *
     * @param receiveIdType  接收者 ID 类型
     * @param receiveId      接收者 ID
     * @param msgType        消息类型（text / interactive / post / image 等）
     * @param contentJson    消息内容 JSON 字符串（飞书消息 content 字段）
     */
    public Map<String, Object> sendMessage(String receiveIdType, String receiveId,
                                           String msgType, String contentJson) {
        String appToken = getAppAccessToken();

        Map<String, Object> body = new HashMap<>();
        body.put("receive_id", receiveId);
        body.put("msg_type", msgType);
        body.put("content", contentJson);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.setBearerAuth(appToken);
        HttpEntity<Map<String, Object>> request = new HttpEntity<>(body, headers);

        String url = SEND_MESSAGE_URL + "?receive_id_type=" + receiveIdType;

        try {
            ResponseEntity<Map> response = restTemplate.postForEntity(url, request, Map.class);
            Map<String, Object> respBody = response.getBody();
            if (respBody == null || !"0".equals(String.valueOf(respBody.get("code")))) {
                log.error("飞书消息发送失败: {}", respBody);
                throw new RuntimeException("飞书消息发送失败: " + respBody);
            }
            return (Map<String, Object>) respBody.get("data");
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            log.error("飞书消息发送异常", e);
            throw new RuntimeException("飞书消息发送失败: " + e.getMessage(), e);
        }
    }

    /**
     * 发送文本消息的便捷方法。
     */
    public Map<String, Object> sendTextMessage(String receiveIdType, String receiveId, String text) {
        try {
            Map<String, Object> content = Map.of("text", text);
            return sendMessage(receiveIdType, receiveId, "text", objectMapper.writeValueAsString(content));
        } catch (JsonProcessingException e) {
            throw new RuntimeException("序列化飞书文本消息失败", e);
        }
    }
}
