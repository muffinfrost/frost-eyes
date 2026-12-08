# frost-eyes

Phone camera mini-window MCP for AI assistants.

在聊天里弹出一个相机小窗：对方点同意后开摄像头，倒数三秒拍照，照片只保存在你自己的服务器上。AI 可以用工具查看最近拍到的照片。

只用 Python 标准库，没有第三方依赖。

## 功能

- `camera`：打开相机小窗（MCP App UI）
- `latest_photo` / `get_photo` / `list_photos`：查看已拍照片
- 上传接口带密钥；MCP 路径也带路径暗号

## 快速开始

1. 复制配置：

```bash
cp .env.example .env
# 编辑 .env：填入自己的 EYE_PATH_TOKEN、EYE_UPLOAD_KEY、EYE_PUBLIC
```

2. 启动（会自动读取同目录 `.env`）：

```bash
python3 server.py
```

默认监听 `127.0.0.1:8791`。

3. 用反向代理把公网 HTTPS 转到本机，例如：

- `https://mcp.example.com/eye/` → `http://127.0.0.1:8791/eye/`
- MCP 连接地址形如：`https://mcp.example.com/eye/<EYE_PATH_TOKEN>/mcp`
- 小窗上传地址：`https://mcp.example.com/eye/upload?k=<EYE_UPLOAD_KEY>`

4. 可选：用 `eye-mcp.service.example` 做成 systemd 服务（把 `EnvironmentFile` 指到你的 env）。

## 环境变量

| 变量 | 含义 |
| --- | --- |
| `EYE_PORT` | 本地端口，默认 `8791` |
| `EYE_BIND` | 监听地址，默认 `127.0.0.1` |
| `EYE_BASE_PATH` | URL 路径前缀，默认 `/eye` |
| `EYE_PATH_TOKEN` | MCP 路径暗号（连接器 URL 的一部分） |
| `EYE_UPLOAD_KEY` | 上传接口密钥 |
| `EYE_PUBLIC` | 对外 HTTPS 根地址，例如 `https://mcp.example.com` |
| `EYE_DIR` | 照片保存目录，默认项目下 `./photos` |

## 注意

- 仓库不包含真实密钥、域名、服务器地址或任何照片。
- 请自己保管 `.env`，不要提交。
- 拍照需要浏览器/客户端授予摄像头权限。

## License

MIT
