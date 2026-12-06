package org.example.topbiz.support;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.*;
import org.springframework.web.client.RestTemplate;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Map;

/**
 * 微信开放平台 OAuth API 客户端。
 * 通过 RestTemplate 直接调用微信 OAuth REST API。
 *
 * 微信扫码登录流程（网站应用）：
 * 1. 前端跳转微信 QR Connect URL → 用户扫码授权
 * 2. 微信回调返回 code + state
 * 3. 用 code 换 access_token + openid
 * 4. 用 access_token + openid 获取用户信息
 *
 * 参考：https://developers.weixin.qq.com/doc/oplatform/Website_App/WeChat_Login/Wechat_Login.html
 */
public class WechatApiClient {

    private static final Logger log = LoggerFactory.getLogger(WechatApiClient.class);

    private static final String TOKEN_URL = "https://api.weixin.qq.com/sns/oauth2/access_token";
    private static final String USER_INFO_URL = "https://api.weixin.qq.com/sns/userinfo";
    private static final String QR_CONNECT_URL = "https://open.weixin.qq.com/connect/qrconnect";

    private final String appId;
    private final String appSecret;
    private final String redirectUri;
    private final RestTemplate restTemplate;

    public WechatApiClient(String appId, String appSecret, String redirectUri,
                           RestTemplate restTemplate) {
        this.appId = appId;
        this.appSecret = appSecret;
        this.redirectUri = redirectUri;
        this.restTemplate = restTemplate;
    }

    /**
     * 生成微信扫码登录 URL（QR Connect）
     */
    public String buildQrConnectUrl(String state) {
        return String.format(
                "%s?appid=%s&redirect_uri=%s&response_type=code&scope=snsapi_login&state=%s",
                QR_CONNECT_URL,
                appId,
                URLEncoder.encode(redirectUri, StandardCharsets.UTF_8),
                state
        ) + "#wechat_redirect";
    }

    /**
     * 用授权码换取 access_token + openid + unionid
     */
    public Map<String, Object> exchangeCodeForToken(String code) {
        String url = String.format("%s?appid=%s&secret=%s&code=%s&grant_type=authorization_code",
                TOKEN_URL, appId, appSecret, code);

        try {
            ResponseEntity<Map> response = restTemplate.getForEntity(url, Map.class);
            Map<String, Object> body = response.getBody();
            if (body == null || body.containsKey("errcode")) {
                log.error("微信 code 换 token 失败: {}", body);
                throw new RuntimeException("微信授权码换取 token 失败: " +
                        (body != null ? body.get("errmsg") : "unknown"));
            }
            return body; // 包含 access_token, openid, unionid 等
        } catch (Exception e) {
            log.error("微信 code 换 token 异常", e);
            throw new RuntimeException("微信授权码换取 token 失败: " + e.getMessage(), e);
        }
    }

    /**
     * 获取微信用户信息
     */
    public Map<String, Object> getUserInfo(String accessToken, String openid) {
        String url = String.format("%s?access_token=%s&openid=%s&lang=zh_CN",
                USER_INFO_URL, accessToken, openid);

        try {
            ResponseEntity<Map> response = restTemplate.getForEntity(url, Map.class);
            Map<String, Object> body = response.getBody();
            if (body == null || body.containsKey("errcode")) {
                log.error("微信获取用户信息失败: {}", body);
                throw new RuntimeException("微信获取用户信息失败: " +
                        (body != null ? body.get("errmsg") : "unknown"));
            }
            return body; // 包含 openid, nickname, headimgurl, sex, unionid 等
        } catch (Exception e) {
            log.error("微信获取用户信息异常", e);
            throw new RuntimeException("微信获取用户信息失败: " + e.getMessage(), e);
        }
    }
}
