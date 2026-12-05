<!-- lang-switch -->
**简体中文**

# 本地开发环境部署（Windows / macOS / Linux）

> 面向二次开发：一条命令把整套开发环境跑起来，不需要读文档猜环境变量。

与[快速开始](quickstart.md)里的 Docker 方式不同，本文介绍的是**源码开发模式**——
直接跑后端与前端的热重载服务，改代码即时生效，适合改功能、做二次开发。

---

## 30 秒上手

```bash
git clone https://github.com/dramaclaw/dramaclaw.git
cd dramaclaw

# 一条命令：检查环境 → 装依赖 → 构建 canvas → 启动前后端
novelvideo deploy run
```

Windows 用户也可以直接双击 `scripts/start-dev.cmd`。

启动成功后：

| 服务 | 地址 |
|---|---|
| 前端界面 | <http://127.0.0.1:5173> |
| API 根路径 | <http://127.0.0.1:8780/api/v1> |
| 健康检查 | <http://127.0.0.1:8780/healthz> |

按 `Ctrl+C` 停止。

---

## 前置依赖

| 工具 | 版本 | 安装 |
|---|---|---|
| Python | 3.11 – 3.12 | <https://www.python.org/downloads/> |
| uv | 最新 | `winget install astral-sh.uv` / <https://docs.astral.sh/uv/> |
| Node.js | 20+ | <https://nodejs.org/> |
| pnpm | 9+ | `npm install -g pnpm` |
| ffmpeg | 任意 | 视频/音频合成需要，可选 |

不确定环境是否齐全？先体检：

```bash
novelvideo deploy check
```

它会逐项检查依赖、目录、端口占用和服务状态，并给出可执行的修复建议。

---

## 命令一览

```bash
novelvideo deploy run       # 启动 API + 前端
novelvideo deploy check     # 环境体检（不启动服务）
novelvideo deploy stop      # 停止服务
```

### `run` 的常用参数

```bash
novelvideo deploy run \
  --api-port 8780 \        # API 端口
  --fe-port 5173 \         # 前端端口
  --host 127.0.0.1 \       # 监听地址
  --data-root ./data \     # 数据目录（默认 <root>/.local-data）
  --skip-sync \            # 跳过 Python 依赖同步
  --skip-frontend \        # 只启动后端
  --no-build-canvas \      # 跳过 canvas bundle 构建
  --no-reload \            # 关闭 API 热重载
  --open                   # 启动后自动打开浏览器
```

**端口被占用时不用手动处理**：工具会自动顺延到下一个可用端口，并让前端代理指向实际端口。

---

## 目录约定

| 路径 | 内容 |
|---|---|
| `<root>/.local-data/state` | 项目状态、会话数据 |
| `<root>/.local-data/output` | 生成的视频、音频、图片 |
| `<root>/.local-data/runtime` | 运行时缓存 |
| `<root>/.local-data/logs` | 服务日志（`api.log` / `frontend.log`） |
| `<root>/.local-data/logs/pids.json` | 运行中的进程 PID，供 `deploy stop` 使用 |

用 `--data-root` 可以把数据放到别处（例如更大的磁盘）。

---

## 配置

工具会自动从 `.env.example` 生成 `.env`。需要接入真实模型时，在 `.env` 里填写：

```dotenv
NEWAPI_BASE_URL=https://your-gateway.example.com
NEWAPI_API_KEY=sk-xxxxxxxx
```

不配置也能启动，界面能正常打开，只是 AI 生成功能会报错。

---

## 平台差异

| 项目 | Windows | macOS / Linux |
|---|---|---|
| 聊天 Agent（Codex） | ❌ 官方未发布 Windows 包，自动降级为禁用 | ✅ 正常 |
| 其余流水线（剧本→分镜→生成→合成） | ✅ | ✅ |
| 前端工具链 | 走 `node node_modules/vite/bin/vite.js`，避免 pnpm 在部分环境下静默挂起 | 同左 |

> Windows 上 Codex 不可用只影响**对话式 Agent**，
> 剧本生成、分镜、图像/视频合成等核心链路不受影响。

---

## 常见问题

**端口被占用**
工具会自动顺延。若想指定端口，用 `--api-port` / `--fe-port`。

**上次的服务没关干净**
`novelvideo deploy run` 启动前会自动清理占用端口的残留进程。
也可以手动 `novelvideo deploy stop`。

**前端起来了但接口 404**
检查后端 API 端口是否被顺延过——`deploy run` 的输出里会打印实际使用的地址。

**依赖装不上 / 太慢**
```bash
export UV_CACHE_DIR=/path/to/fast-disk/uv-cache   # 缓存放到 SSD
export UV_LINK_MODE=copy                           # Windows 必需
```

**想看完整启动日志**
```bash
cat <root>/.local-data/logs/api.log
cat <root>/.local-data/logs/frontend.log
```

---

## 与 Docker 方式的关系

| | 开发模式（本文） | Docker 模式 |
|---|---|---|
| 代码改动生效 | 热重载，即时 | 需要重建镜像 |
| 启动速度 | 秒级 | 分钟级（需拉镜像） |
| 调试 | 直接断点 | 需挂载源码 |
| 适合 | 二次开发 | 生产部署 |

两者数据目录独立，可以同时跑；注意别用同一组端口。
