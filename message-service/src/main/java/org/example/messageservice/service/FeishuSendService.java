package org.example.messageservice.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.example.messageservice.entity.MsgCarrier;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

import java.time.Duration;
import java.util.HashMap;
import java.util.Map;

/**
 * 飞书消息发送服务。
 * 通过 carrier configJson 读取飞书应用凭据，调用飞书开放平台 Message API 发送消息。
 */
@Service
public class FeishuSendService {

    private static final Logger log = LoggerFactory.getLogger(FeishuSendService.class);

    private static final String APP_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal";
    private static final String SEND_MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages";
    private static final String REDIS_KEY_APP_TOKEN_PREFIX = "msg:feishu:app_token:";

    private final RestTemplate restTemplate;
    private final StringRedisTemplate redisTemplate;
    private final ObjectMapper objectMapper = new ObjectMapper();

    @Autowired
    public FeishuSendService(RestTemplate restTemplate, StringRedisTemplate redisTemplate) {
        this.restTemplate = restTemplate;
        this.redisTemplate = redisTemplate;
    }

    /**
     * 发送文本消息到飞书用户。
     *
     * @param carrier   消息载体（configJson 须包含 appId、appSecret）
     * @param openId    飞书用户 open_id
     * @param text      文本内容
     */
    public void sendText(MsgCarrier carrier, String openId, String text) {
        try {
            Map<String, Object> content = Map.of("text", text);
            sendMessage(carrier, openId, "text", objectMapper.writeValueAsString(content));
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("序列化飞书文本消息失败", e);
        }
    }

    /**
     * 发送任意类型的飞书消息。receiveIdType 默认 "open_id"。
     */
    public void sendMessage(MsgCarrier carrier, String receiveId, String msgType, String contentJson) {
        JsonNode config = parseConfig(carrier);
        String appId = required(config, "appId");
        String appSecret = required(config, "appSecret");
        String receiveIdType = config.hasNonNull("receiveIdType")
                ? config.get("receiveIdType").asText() : "open_id";

        String appToken = getAppAccessToken(appId, appSecret);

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
                throw new IllegalStateException("飞书消息发送失败: " + respBody);
            }
            log.info("飞书消息发送成功: receiveId={}, msgType={}", receiveId, msgType);
        } catch (IllegalStateException e) {
            throw e;
        } catch (Exception e) {
            log.error("飞书消息发送异常", e);
            throw new IllegalStateException("飞书消息发送失败: " + e.getMessage(), e);
        }
    }

    /**
     * 获取 app_access_token（按 carrier 隔离缓存）
     */
    private String getAppAccessToken(String appId, String appSecret) {
        String redisKey = REDIS_KEY_APP_TOKEN_PREFIX + appId;
        String cached = redisTemplate.opsForValue().get(redisKey);
        if (cached != null && !cached.isEmpty()) {
            return cached;
        }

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
                throw new IllegalStateException("获取飞书 app_access_token 失败: " + respBody);
            }
            String token = (String) respBody.get("app_access_token");
            redisTemplate.opsForValue().set(redisKey, token, Duration.ofMinutes(110));
            return token;
        } catch (IllegalStateException e) {
            throw e;
        } catch (Exception e) {
            throw new IllegalStateException("获取飞书 app_access_token 失败: " + e.getMessage(), e);
        }
    }

    private JsonNode parseConfig(MsgCarrier carrier) {
        if (carrier.getConfigJson() == null || carrier.getConfigJson().isBlank()) {
            throw new IllegalStateException("载体 configJson 未配置飞书应用凭据");
        }
        try {
            return objectMapper.readTree(carrier.getConfigJson());
        } catch (Exception e) {
            throw new IllegalStateException("载体 configJson 解析失败", e);
        }
    }

    private String required(JsonNode node, String field) {
        if (!node.hasNonNull(field)) {
            throw new IllegalStateException("载体 configJson 缺少字段: " + field);
        }
        return node.get(field).asText();
    }
}
