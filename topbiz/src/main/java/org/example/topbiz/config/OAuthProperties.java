package org.example.topbiz.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * OAuth 第三方登录配置（飞书、微信）。
 * 绑定 devops.oauth 前缀，默认全部禁用。
 */
@Component
@ConfigurationProperties(prefix = "devops.oauth")
public class OAuthProperties {

    private final Feishu feishu = new Feishu();
    private final Wechat wechat = new Wechat();

    public Feishu getFeishu() { return feishu; }
    public Wechat getWechat() { return wechat; }

    public static class Feishu {
        /** 飞书开放平台 App ID */
        private String appId;
        /** 飞书开放平台 App Secret */
        private String appSecret;
        /** OAuth 回调地址 */
        private String redirectUri;
        /** 是否启用 */
        private boolean enabled = false;

        public String getAppId() { return appId; }
        public void setAppId(String appId) { this.appId = appId; }
        public String getAppSecret() { return appSecret; }
        public void setAppSecret(String appSecret) { this.appSecret = appSecret; }
        public String getRedirectUri() { return redirectUri; }
        public void setRedirectUri(String redirectUri) { this.redirectUri = redirectUri; }
        public boolean isEnabled() { return enabled; }
        public void setEnabled(boolean enabled) { this.enabled = enabled; }
    }

    public static class Wechat {
        /** 微信开放平台 App ID */
        private String appId;
        /** 微信开放平台 App Secret */
        private String appSecret;
        /** OAuth 回调地址 */
        private String redirectUri;
        /** 微信开放平台 Token（用于消息校验） */
        private String token;
        /** 微信开放平台 AES Key（用于消息加解密） */
        private String aesKey;
        /** 是否启用 */
        private boolean enabled = false;

        public String getAppId() { return appId; }
        public void setAppId(String appId) { this.appId = appId; }
        public String getAppSecret() { return appSecret; }
        public void setAppSecret(String appSecret) { this.appSecret = appSecret; }
        public String getRedirectUri() { return redirectUri; }
        public void setRedirectUri(String redirectUri) { this.redirectUri = redirectUri; }
        public String getToken() { return token; }
        public void setToken(String token) { this.token = token; }
        public String getAesKey() { return aesKey; }
        public void setAesKey(String aesKey) { this.aesKey = aesKey; }
        public boolean isEnabled() { return enabled; }
        public void setEnabled(boolean enabled) { this.enabled = enabled; }
    }
}
