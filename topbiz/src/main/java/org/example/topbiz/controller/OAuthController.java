package org.example.topbiz.controller;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.example.topbiz.service.OAuthService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.UUID;

/**
 * OAuth 第三方登录控制器（飞书、微信扫码）。
 */
@RestController
public class OAuthController {

    @Autowired
    private OAuthService oauthService;

    /** 前端地址，OAuth 回调后重定向到此 */
    @Value("${devops.oauth.frontend-url:http://localhost:5173}")
    private String frontendUrl;

    // ==================== 飞书 ====================

    /**
     * 获取飞书 OAuth 授权 URL
     */
    @GetMapping("/api/v1/oauth/feishu/authorize")
    public Map<String, Object> feishuAuthorize() {
        return oauthService.getFeishuAuthorizeUrl();
    }

    /**
     * 飞书 OAuth 回调（浏览器重定向到此，处理完成后重定向前端）
     */
    @GetMapping("/api/v1/oauth/feishu/callback")
    public void feishuCallback(@RequestParam String code,
                               @RequestParam String state,
                               HttpServletRequest request,
                               HttpServletResponse response) throws IOException {
        String clientIp = getClientIp(request);
        String userAgent = request.getHeader("User-Agent");
        String deviceId = resolveDeviceId(request);

        Map<String, Object> result = oauthService.handleFeishuCallback(
                code, state, clientIp, userAgent, deviceId);

        if ("0".equals(String.valueOf(result.get("code")))) {
            response.sendRedirect(frontendUrl + "/login?oauth=success&provider=feishu");
        } else {
            String msg = String.valueOf(result.getOrDefault("message", "unknown"));
            response.sendRedirect(frontendUrl + "/login?oauth=error&message=" +
                    URLEncoder.encode(msg, StandardCharsets.UTF_8));
        }
    }

    // ==================== 微信 ====================

    /**
     * 获取微信扫码登录 URL
     */
    @GetMapping("/api/v1/oauth/wechat/authorize")
    public Map<String, Object> wechatAuthorize() {
        return oauthService.getWechatAuthorizeUrl();
    }

    /**
     * 微信 OAuth 回调
     */
    @GetMapping("/api/v1/oauth/wechat/callback")
    public void wechatCallback(@RequestParam(required = false) String code,
                               @RequestParam(required = false) String state,
                               HttpServletRequest request,
                               HttpServletResponse response) throws IOException {
        // 微信用户取消授权时只传 state 不传 code
        if (code == null || code.isBlank()) {
            response.sendRedirect(frontendUrl + "/login?oauth=error&message=" +
                    URLEncoder.encode("用户取消授权", StandardCharsets.UTF_8));
            return;
        }

        String clientIp = getClientIp(request);
        String userAgent = request.getHeader("User-Agent");
        String deviceId = resolveDeviceId(request);

        Map<String, Object> result = oauthService.handleWechatCallback(
                code, state != null ? state : "", clientIp, userAgent, deviceId);

        if ("0".equals(String.valueOf(result.get("code")))) {
            response.sendRedirect(frontendUrl + "/login?oauth=success&provider=wechat");
        } else {
            String msg = String.valueOf(result.getOrDefault("message", "unknown"));
            response.sendRedirect(frontendUrl + "/login?oauth=error&message=" +
                    URLEncoder.encode(msg, StandardCharsets.UTF_8));
        }
    }

    // ==================== 工具方法 ====================

    private String getClientIp(HttpServletRequest request) {
        String ip = request.getHeader("X-Forwarded-For");
        if (ip != null && !ip.isBlank()) {
            return ip.split(",")[0].trim();
        }
        ip = request.getHeader("X-Real-IP");
        if (ip != null && !ip.isBlank()) {
            return ip.trim();
        }
        return request.getRemoteAddr();
    }

    private String resolveDeviceId(HttpServletRequest request) {
        String deviceId = request.getHeader("X-Device-Id");
        if (deviceId != null && !deviceId.isBlank()) {
            return deviceId.trim();
        }
        return UUID.randomUUID().toString();
    }
}
