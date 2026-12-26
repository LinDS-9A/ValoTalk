# ValoTalk 官网（静态站）

线上地址：<https://valotalk.me>（www 同域跳转 HTTPS）

## 目录

- `index.html` — 落地页（内联 CSS/JS，无本地图片依赖，图标为内联 SVG）
- `404.html` — 404 页（nginx 中标记为 internal，禁止直接访问）
- `announce.json` — 远端公告 JSON，供程序免更新拉取；`Cache-Control: no-cache`

## announce.json 结构

```json
{
  "text": "公告正文",
  "url": "可选链接，可为空字符串",
  "updated_at": "YYYY-MM-DD"
}
```

## 服务端部署（香港 ECS，47.83.135.34）

- 站点根目录：`/var/www/valotalk/`
- nginx 配置：`/etc/nginx/sites-available/valotalk.conf`（软链到 `sites-enabled/`）
- 证书：Let's Encrypt（certbot --nginx，覆盖 `valotalk.me` 与 `www.valotalk.me`），自动续期
- DNS：阿里云云解析，两条 A 记录 `@`、`www` → `47.83.135.34`，TTL 10 分钟

## 更新流程

1. 改本目录文件；
2. 上传到 ECS `/var/www/valotalk/` 对应文件；
3. `nginx -t && systemctl reload nginx`（纯静态一般无需 reload）。

> 公告只改 `announce.json` 即可，无需改页面、无需重新打包程序（程序侧远端拉取器接入后生效）。
