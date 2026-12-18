# 变更日志

本文件记录 DramaClaw CE 在 `feature/windows-local-deploy` 分支相对 `master`
基线（DramaClaw 2.2.0 导入）的全部新增与修改。

- 基线：`master` @ `ce830dd` — *chore: 导入 DramaClaw 2.2.0 源码作为二次开发基线*
- 分支：`feature/windows-local-deploy`
- 规模：**38 个提交**，**107 个文件**，**+18,610 / −803** 行
  - 新增文件 64 个，修改文件 43 个，删除文件 0 个
  - 后端 Python 40 · 前端 TS/TSX 47 · 测试 28 · 脚本/文档 6

---

## 目录

1. [本地算力出图全链路（ComfyUI 直连）](#1-本地算力出图全链路comfyui-直连)
2. [虾塘资产版面编排与一键四视图](#2-虾塘资产版面编排与一键四视图)
3. [模型配置与渠道能力](#3-模型配置与渠道能力)
4. [跨平台本地一键部署](#4-跨平台本地一键部署)
5. [取消 30 分钟强制任务超时](#5-取消-30-分钟强制任务超时)
6. [AI 改画：无可读提示](#6-ai-改画无可读提示)
7. [网格出图：补上 ComfyUI 直连分支](#7-网格出图补上-comfyui-直连分支)
8. [模型网关稳定性修复](#8-模型网关稳定性修复)
9. [新增 API 端点](#9-新增-api-端点)
10. [新增依赖与配置项](#10-新增依赖与配置项)
11. [测试覆盖](#11-测试覆盖)
12. [提交索引](#12-提交索引)

---

## 1. 本地算力出图（ComfyUI 直连）

本机 ComfyUI（`:8188`）的算力被完整接入 DramaClaw，**不再经过 NewAPI 网关**
（网关的 ComfyUI 适配器只挂在 task 通道，图片端点会被原样转发并被 ComfyUI
拒为 405）。

### 1.1 新增

| 文件 | 说明 |
| --- | --- |
| `src/novelvideo/generators/comfyui_image.py` | ComfyUI 图像生成器（429 行）。支持文生图、**img2img 参考图**（`reference_image` + `reference_denoise`，默认 0.85，clamp `[0.4, 0.9]`）、自动 seed 随机化（修复固定 seed 串脸）、UUID 上传名（避免覆盖同名参考图） |
| `src/novelvideo/generators/comfyui_local_video.py` | 本地视频生成器（261 行），MiniMax H3 工作流 |
| `src/novelvideo/comfyui_model_discovery.py` | ComfyUI 模型发现（477 行）。兼容新版 `/models` 目录式接口与旧版 `/object_info`，按目录分类模型，自动探测端口（8188/8189/8190/8000/8180），排除 `custom_nodes`/`configs` 等非模型目录 |
| `frontend/src/components/settings/comfyui-model-reference.tsx` | 「引用 COMFYUI 模型」面板：拉取模型清单，点一下即写入工作流 loader 节点 |
| `frontend/src/components/settings/comfyui-model-picker.tsx` | ComfyUI 模型选择器 |
| `frontend/src/components/settings/comfyui-selects.tsx` | 模型名称 / Workflow ID 改为可输入下拉（Combobox） |
| `frontend/src/components/settings/comfyui-template-card.tsx` | 内置工作流模板卡片，一键建渠道 + 填地址 + 写入路由 |
| `frontend/src/lib/comfyui-template-qwen-image.ts` | **Qwen Image 2.1 本地出图模板**（本机实测 1024×1024 / 8 步 / cfg 1.0 / 53 秒出图） |
| `frontend/src/lib/comfyui-template-sla.ts` | **MiniMax H3 4-step SLA 模板**（4 步调度 + H3SLAAttention 稀疏注意力，显存与耗时更低） |
| `frontend/src/lib/comfyui-templates.ts` | MiniMax H3 t2v / i2v / r2v 三套内置模板 |
| `frontend/src/lib/comfyui-workflow-config.ts` | 工作流解析逻辑收敛（原来三处重复） |
| `frontend/src/lib/comfyui-workflow-model.ts` | 把模型名写进工作流 JSON 的 loader 节点 |
| `scripts/convert_comfyui_workflow.py` | ComfyUI 前端格式 → API Format 转换器（借 `/object_info` 对齐 `widgets_values`） |

### 1.2 修改

| 文件 | 改动 |
| --- | --- |
| `src/novelvideo/generators/scene_reference_images.py` | 派生场景图支持**单张参考图 img2img**（原来报「ComfyUI 直连暂不支持参考图输入」） |
| `src/novelvideo/director_world/scene_360_builder.py` | 360 全景改走 ComfyUI 直连，默认 **1K**（2K 会 OOM/超时），超时放宽到 1500s |
| `src/novelvideo/generators/nanobanana_prop.py` | 道具生成接入 ComfyUI 直连 |
| `src/novelvideo/generators/nanobanana_character.py` | 角色生成接入 ComfyUI 直连；人物参数前置为 `CHARACTER SPEC (HIGHEST PRIORITY)`，修「写实模板里 `IDENTITY ANCHOR` 压过女性参数」 |
| `src/novelvideo/stage_asset_tasks.py` | 场景/道具资产任务接入 ComfyUI 直连 |
| `src/novelvideo/generators/video_generator.py` | 视频生成接入本地通道 |
| `src/novelvideo/config.py` | 新增 `COMFYUI_IMAGE_MODEL`；`comfyui_local_image` 作为可选出图渠道；新增 `resolve_comfyui_mapped_image_model()` 自动把映射到 ComfyUI 的媒体模型切到直连 |
| `src/novelvideo/model_gateway_settings.py` | 支持按路由级模型名解析 ComfyUI 媒体模型 |
| `src/novelvideo/utils/path_resolver.py` | 路径解析适配 |

### 1.3 修复

- `8c6fbbf` 空工作流时**自动创建 loader 节点**并写入模型名（不再只报错把人卡死）
- `6b28ef0` 渠道模型名留空时兜底为第一个工作流 id，避免保存被 400 拦下
- `61ee2eb` 端口探测白名单补 `host.docker.internal`
- `446ad30` 支持新版 ComfyUI 目录式模型接口与端口自动探测
- `07ec294` 局域网网关访问绕过环境代理（`trust_env=False`）
- `c92c699` 模板下拉显示友好名称而不是内部 id
- `c65f19a` 后端放宽为「至少一个模型名」，每条路由可带自己的模型名
- `d2e5657` ComfyUI 模型清单在**所有**模型名输入框都能拉到

---

## 2. 虾塘资产版面编排与一键四视图

### 2.1 新增

| 文件 | 说明 |
| --- | --- |
| `src/novelvideo/asset_autorun.py` | **资产编排器**（1054 行）。步骤顺序 `characters → character_images → character_turnarounds → scenes → scene_images → props → prop_images`，支持 `regenerate*` 标记跳过「已有图」检查 |
| `src/novelvideo/api/routes/asset_autorun.py` | 一键续跑端点（206 行） |
| `src/novelvideo/api/routes/asset_auto_generate.py` | **版面级独立端点**（301 行）。每个版面独立、只作用该版面；`重新生成` 强制全量重刷 |
| `frontend/src/components/assets/asset-autorun-panel.tsx` | 一键续跑面板（401 行） |
| `frontend/src/components/assets/character-turnaround-block.tsx` | 角色四视图版面块（109 行） |
| `frontend/src/lib/queries/asset-autorun.ts` | 编排状态查询 |
| `frontend/src/lib/queries/asset-auto-generate.ts` | 版面级自动生成查询（独立 store，独立 cancel/status，**不写** `AutorunStore`） |
| `scripts/add_autorun_i18n.py`、`scripts/add_turnaround_i18n.py` | i18n 批量补齐脚本 |

### 2.2 功能行为

- **角色版面**：增加「重新生成」刷新图标、「一键四视图」网格图标
- **场景版面**：「重新生成」全量重刷该版面所有图片
- **道具版面**：增加「自动提取」——从剧本提取道具名称并生成提示词
- **角色/场景/道具**三个版面各增加独立「自动生成 / 重新生成」
- **四视图提示词**改读人物参数：性别 + 年龄段 + 身形 + 描述 + 面部提示词
  （移除 `appearance_details`），修「陆星生成陆沉形象」
- `character_turnarounds` 步骤只跑四视图，不混入其它步骤

### 2.3 修改

| 文件 | 改动 |
| --- | --- |
| `frontend/src/routes/_app/projects.$project/characters.lazy.tsx` | 角色版面新增重新生成/自动提取/一键四视图按钮（+194 行） |
| `src/novelvideo/task_backend/runners/character_image.py` | 新增 `_build_turnaround_prompt()`，只拼性别/年龄段/身形/描述/面部五项（+144 行） |
| `src/novelvideo/api/routes/characters.py` | 新增四视图异步生成端点 |
| `src/novelvideo/api/routes/freezone.py` | 配合调整 |
| `frontend/src/lib/queries/characters.ts`、`frontend/src/types/character.ts` | 四视图类型与查询 |
| 6 语言 locale（zh/en/ko/my/pt/vi） | 补 `autoGenerate`/`autoExtractProps`/`autoTurnaround` 等文案 |

---

## 3. 模型配置与渠道能力

### 3.1 新增

| 文件 | 说明 |
| --- | --- |
| `src/novelvideo/model_discovery.py` | Agent 模型发现（191 行）：地址规整（兼容带/不带 `/v1`）、响应解析、**错误脱敏**（上游异常常含请求头与密钥，一律不外泄） |
| `src/novelvideo/agent_llm_presets.py` | 11 家内置服务商预设（OpenAI / DeepSeek / 硅基流动 / Moonshot-Kimi / 阿里云百炼 / 智谱 GLM / 火山方舟 Ark / MiniMax 国际版+国内版 / OpenRouter / 自建兼容网关） |
| `frontend/src/components/settings/agent-llm-panel.tsx` | Agent 模型独立面板（425 行），从 settings-dialog 抽离 |
| `frontend/src/lib/channel-model-sources.ts` | 模型候选来源合并（NewAPI 渠道 / 上游直连） |
| `frontend/src/lib/provider-channel-options.ts` | 供应商渠道下拉（始终提供 ComfyUI 兜底项） |
| `frontend/src/lib/media-model-auto-match.ts` | 媒体模型两级自动匹配（先按名字精确，再按媒体类型兜底） |
| `frontend/src/lib/api-errors.ts` | 请求/响应错误文案提取为共享工具 |

### 3.2 功能行为

- **Agent 模型快捷添加**：下拉选服务商即自动填网关地址与推荐模型
- **Agent 模型拉取**：`POST /model-gateway/agent/models`，从任意 OpenAI 兼容网关 `/v1/models` 拉取
- **上游模型名直连拉取**：`POST .../provider-channel/upstream-models`，用已保存渠道凭证直接请求上游，**不需要先同步进 NewAPI**
  - 失败原因可诊断：`timeout` / `unauthorized` / `not_found` / `network_error` / `base_url_required` / `gateway_error` / `invalid_response`
  - 密钥只在服务端取，不经过浏览器
- **ComfyUI 模板入口**在「自定义」与「本地+官方混合」两种模式都可用
- **媒体模型自动匹配**按钮：按路由模型名与媒体模型 ID 对上，自动接好「已配置渠道 + 上游模型名」

### 3.3 修改

| 文件 | 改动 |
| --- | --- |
| `frontend/src/components/settings/settings-dialog.tsx` | 重构，拆分 ComfyUI / Agent 面板（1011 行变更） |
| `frontend/src/components/settings/channel-model-input.tsx` | 同时拉两路模型候选并合并去重，显示来源；加「重新拉取」按钮（+175 行） |
| `frontend/src/lib/queries/model-gateway.ts` | 新增预设与模型拉取查询（+158 行） |
| `src/novelvideo/api/routes/model_gateway.py` | 新增 4 个端点（+226 行） |
| `src/novelvideo/config.py` | Agent 面板配置项整理 |

### 3.4 修复

- `74b22fd` 「自动匹配」改读**后端权威配置**（原来只读前端 store 旧快照）；修正 upstreamModel 填的是 ComfyUI checkpoint 文件名而非媒体模型 ID 的错配；补齐 `LingShan-NB-2` 映射
- `5479929` ComfyUI 模型名可从实例拉取；渠道同步进 store；路由补 `match.models`
- `071b3b6` 上游模型名支持直连上游拉取
- `90dd255` 供应商渠道下拉始终提供 ComfyUI（原来 NewAPI 未初始化时看不到）
- `a7e9325` 模型名称与工作流 ID 改为下拉选择

---

## 4. 跨平台本地一键部署

### 4.1 新增

| 文件 | 说明 |
| --- | --- |
| `src/novelvideo/local_deploy.py` | 跨平台部署核心：启动 API + 前端、自动装依赖、构建 canvas、端口占用顺延、健康探测、进程生命周期管理。模块 docstring 写明七段职责与四条关键约束（bind 语义、只清孤儿、停止标记、上层接管 stdout 时派生独立进程） |
| `src/novelvideo/local_deploy_cli.py` | `novelvideo deploy` 命令组：`run` / `check` / `stop`。CLI 层只做「参数解析 → 构造 DeployConfig → 调底层函数」，逻辑不重复实现，保证与 `start-dev.cmd` 行为一致；模块 docstring 列出 0/2/3/4/5/6/7/8/9 十个退出码含义 |
| `scripts/start-dev.cmd` | Windows 双击即可启动 |
| `docs/zh/getting-started/local-dev-deployment.md` | 本地开发部署完整说明 |
| `Dockerfile.local-sync` | 增量镜像方案（构建 13 秒 vs 全量 30-60 分钟） |
| `frontend/vitest.config.ts` | 补 vitest 配置（+2 行） |
| `tests/test_local_deploy_cli.py` | CLI 层测试（15 例）：根目录三级回退、命令注册、体检不启服务、停止标记落盘、退出码文档 |

### 4.2 命令与退出码

| 命令 | 作用 | 退出码 |
| --- | --- | --- |
| `novelvideo deploy run` | 一键启动本地开发环境（API + React 前端） | 0 正常结束 / 3 依赖同步失败 / 4 前端准备失败 / 5 API 未就绪 / 6 前端未就绪 / 7 API 意外退出 / 8 前端意外退出 / 9 派生进程失败 |
| `novelvideo deploy check` | 环境体检：依赖、目录、端口、服务状态（**不启动任何服务**） | 0 就绪 / 2 缺必需工具 |
| `novelvideo deploy stop` | 停止由 deploy 启动的服务（含历史残留孤儿进程） | 0 |

### 4.3 脚本内说明补全

`local_deploy.py` 与 `local_deploy_cli.py` 的 **53 个函数全部带 docstring**
（此前 14 个缺失），逐个说明「做什么 / 为什么这么做 / 踩过什么坑」：

- `log` / `which` —— 输出等级与前缀约定；`which` 刻意做成薄封装便于测试打桩
- `DeployConfig.__post_init__` —— 路径绝对化是必须的：部署会在多个工作目录下派生子进程，相对路径会解析到别处
- `DeployConfig.state_dir` / `output_dir` / `runtime_dir` —— 各自装什么数据，避免新人分不清
- `resolve_cmd` —— Windows 三级回退：`node <pkg>/bin/*.mjs` → 批处理里的真实 exe → shell 包装
- `_extract_batch_exe` —— 解析 `pnpm.CMD` 里的 `%~dp0` 变量再展开路径；批处理引用了不存在的 exe 时返回 None 而非假路径
- `port_in_use` —— **bind 而非 connect**：僵尸 socket 会接受连接但不可 bind，用 connect 会误判端口被占用而让部署无谓顺延
- `http_ok` —— 4xx 也算「服务在」，端口占用判定交给 `port_in_use`，两者职责分开
- `load_dotenv` —— `PATH` / `PATHEXT` / `SYSTEMROOT` 等系统变量必须保留系统值，否则 pnpm / node 子进程找不到解释器
- `prepare_dirs` / `start_api` / `start_frontend` / `stop_processes` / `write_pids` / `status` —— 目录一次性建齐；前端代理必须指向**顺延后**的实际端口；`write_pids` 一并记录端口与 URL，后续 stop / check 才知道当时用的哪组端口
- `cleanup_stale` —— 只清孤儿：父进程已死而自己还在跑的是残留；父进程仍存活的是另一个正常运行中的实例，不能误杀
- `_stop_was_requested` —— 不能用「pids.json 不存在」作判据，服务尚未写盘时它同样不存在

### 4.4 修复

- `93bfe28` 多实例共存时不再误杀其他实例（改为只清理**孤儿进程**）
- `347a783` 主动停止服务不再被误判为异常退出（引入 `logs/stop.requested` 标记文件）
- `c662c77` 修复端口误判（connect 探测 → bind 试探）与僵尸进程导致的部署失败
- `c8666eb` 修复 Windows 批处理脚本的编码与行尾（纯 ASCII + CRLF + chcp 65001）
- `fe59a5a` 修复 `start-dev.cmd` 的路径拼接（双点变三点）与非交互环境工具探测
- `c09fe9d` 增量镜像改为整包覆盖，避免漏掉新增模块
- `7752075` 忽略本地开发运行时数据目录 `.local-data/`

### 4.5 测试用例

`tests/test_local_deploy.py` 从 **18 例扩到 57 例**，新增分组：

| 分组 | 覆盖内容 |
| --- | --- |
| `TestDeployConfig` | URL 跟随 host/port、四个派生目录、CE 模式环境变量、禁用外部依赖（Redis/Celery/控制面）、剥离 `NODE_OPTIONS` 注入、保留 PATH |
| `TestDeployConfigPaths` | 路径绝对化、log_dir 归属、UTF-8 编码变量、uv 硬链接模式、PNPM_HOME 保留、聊天后端不注入 |
| `TestResolveCmd` | 绝对路径保留、未知命令原样返回、参数透传、Windows `pnpm.CMD` 优先真实 exe |
| `TestResolveCmdEdgeCases` | 空命令、类 Unix 相对路径不被当成命令名去找 |
| `TestBatchExeExtraction` | 从 `.CMD` 提取真实 exe、无 exe 引用、文件不存在、引用不存在的 exe 返回 None |
| `TestJsEntryLookup` | 定位 `.mjs` / `.cjs` 入口、缺失返回 None |
| `TestPortHelpers` | 监听端口检测、空闲端口、**bind 语义**（僵尸 socket 场景）、端口顺延 |
| `TestFindFreePort` | 端口全占用时抛出带指引的 RuntimeError |
| `TestCleanup` | 清理 pid 文件、文件缺失容忍、损坏 JSON 容忍 |
| `TestStopSemantics` | 停止标记检测、**pids.json 缺失不能当停止信号** |
| `TestProcessScoping` | 孤儿判定需父进程已死、按路径限定作用域、命中自身项目 |
| `TestDotenvLoading` | 键值加载、不覆盖已有值、**系统变量保护**（PATH/PATHEXT/HOME/SYSTEMROOT/TEMP）、文件缺失无操作、畸形行跳过 |
| `TestStatusAndPidFile` | 状态查询契约、不可达端口报 False、pid 文件记录端口与 URL、**顺延后落盘的是实际端口** |
| `TestEnvHelpers` | Node 运行时探测、空 PATH、PATH 内存在 node、无 PATH 键 |

`tests/test_local_deploy_cli.py`（15 例）：

| 分组 | 覆盖内容 |
| --- | --- |
| `TestResolveRoot` | 显式 root 优先、向上查找项目根、包安装位置反推、结果为绝对路径 |
| `TestCommandRegistration` | run/check/stop 三个子命令注册、帮助可渲染 |
| `TestDeployCheck` | 体检输出、创建数据目录、**不启动服务且不写 pids.json** |
| `TestDeployStop` | 无实例时不报错、**停止标记落盘** |
| `TestDeployRunArguments` | 全部文档化参数出现在 help |
| `TestCliModuleDocs` | 模块 docstring 含退出码约定、每个命令都带说明 |

---

## 5. 取消 30 分钟强制任务超时

**问题**：在虾塘（freezone）里生成剧本，任务跑到 30 分钟被系统判定超时、自动停止，
报错「任务超过 30 分钟未完成，已自动放弃」。这个 30 分钟是代码里写死的**猜测值**，
不是真实约束——下游没有任何地方要求任务必须在 30 分钟内结束。

**根因**：`run_core._project_task_timeout_seconds()` 默认返回 `30 * 60`，
并据此向任务 envelope 注入 `__deadline_monotonic`；协作式取消监听器
（`await_with_cancel_watch`）到达 deadline 就 `main_task.cancel()`，
任务被强杀。

### 5.1 改动

| 位置 | 原行为 | 现行为 |
| --- | --- | --- |
| `task_backend/run_core.py::_project_task_timeout_seconds()` | 默认 `30 * 60` | 默认 **`0`（无时限）**；`ST_PROJECT_TASK_TIMEOUT_S` 仍可显式配置 |
| `task_backend/run_core.py::_task_timeout_message()` | 无此函数 | 新增；超时为 0 时不再显示「超过 0 分钟」 |
| `task_backend/cancel.py::TaskTimedOut` | 兜底 `30 * 60` | 兜底 `0`（无时限语义） |
| `freezone/server_workflow_actions.py` | `task_timeout_seconds` 硬编码 `1800.0` | 默认 **`0`**，由 `ST_FREEZONE_ACTION_TIMEOUT_S` 配置 |
| `freezone/server_workflow_driver.py` | `WORKFLOW_ACTION_TIMEOUT_SECONDS` / `WORKFLOW_CAPACITY_TIMEOUT_SECONDS` 硬编码 `30 * 60` | 默认 **`0`**，分别由 `ST_FREEZONE_ACTION_TIMEOUT_S` / `ST_FREEZONE_CAPACITY_TIMEOUT_S` 配置 |
| `freezone/text_node.py` | 剧本 / 视觉模型 HTTP 超时硬编码 `300.0` | 新增 `_story_script_timeout_seconds()`，默认 **1800s**（上限 7200s），可用 `FREEZONE_STORY_SCRIPT_TIMEOUT_SECONDS` 覆盖 |

### 5.2 关键约束：**可中断性没有丢**

放开墙钟上限不等于任务变成不可中断。协作式取消监听器仍然工作：

- 用户点「取消」→ 监听器检测到取消标记 → `TaskCancelled`，任务立即中断
- 任务正常完成 → 不受影响
- 部署显式配置了时限 → 时限依然生效，且超时异常带回真实秒数

### 5.3 配套的 deadline 语义修正

`server_workflow_actions.py` 里 7 处 `deadline = monotonic() + task_timeout_seconds`
与 1 处超时判定，统一收敛到两个新方法，避免逐处改漏：

- `WorkflowActionRunner.deadline()` —— 超时为 0 时返回 `None`（无期限）
- `WorkflowActionRunner.deadline_exceeded(started)` —— 超时为 0 时恒为 `False`

`submit_task()` 里 `monotonic() > deadline` 的比较同步加了 `deadline is not None` 判空，
否则无期限模式下会直接抛 `TypeError`。

### 5.4 部署配置

`dramaclaw-deploy/.env` 新增（均有注释说明）：

```bash
# 项目任务墙钟上限（秒）。0 = 不设上限
ST_PROJECT_TASK_TIMEOUT_S=0
# freezone 画布节点动作 / 容量等待的墙钟上限（秒）。0 = 不设上限
# ST_FREEZONE_ACTION_TIMEOUT_S=0
# ST_FREEZONE_CAPACITY_TIMEOUT_S=0
# 剧本 / 分镜脚本生成的模型调用超时（单次 HTTP 请求），单位秒
# FREEZONE_STORY_SCRIPT_TIMEOUT_SECONDS=1800
```

### 5.5 测试

- `test_task_timeout.py`：新增 `TestNoForcedWallClockTimeout`（5 例）+ 显式时限保留用例
- `test_task_credit_errors.py`：更新 2 处旧断言（原写死 30 分钟）
- `test_server_workflow_driver.py`：超时路径测试改为显式注入超时值

---

## 6. AI 改画：无可读提示

**问题**：虾塘分镜页点「AI 改画」弹英文错误 `No sketches found`，用户看不出该做什么。

**根因**（不是功能坏了，是提示缺失 + 前置条件没校验）：

1. 后端 `detect_sketch_identities` 返回英文错误，前端 `toast.error(res.error)` 原样弹出
2. 「AI 改画」/「重新配色」在无草图时照样可点，点了才知道不行

实测 `chuanqi` 项目：**525 个 Beat、28 个场次都在，但 `sketches/ep001/` 目录不存在，
全容器没有一张 `beat_*.png`** —— 该项目只有剧本，从没生成过草图。
正常流程是「生成草图 → 重新配色 → AI 改画」，第一步缺失。

### 6.1 后端（`api/routes/generation.py`）

| 原错误 | 现错误 | error_code |
| --- | --- | --- |
| `No sketches found` | 本集还没有草图，无法进行 AI 改画。请先生成草图（草稿视图 → 生成草图），再执行「重新配色」与「AI 改画」。 | `NO_SKETCHES` |
| `No sketch colors assigned. Call assign-colors first` | 本集还没有为角色/道具分配颜色标记，无法进行 AI 改画。请先点击「重新配色」。 | `NO_SKETCH_COLORS` |
| `No beats found for episode N` | 第 N 集还没有分镜（Beat）数据，无法进行 AI 改画。请先完成剧本拆分。 | `NO_BEATS` |

### 6.2 前端（`components/episode/beat-workbench/batch-bar.tsx`）

- 新增 `hasSketches`——按 `beat.sketch_url` 判断，口径与后端 `episodes.py` 的
  `_attach_asset_urls`（按文件是否存在动态附加 URL）一致
- 无草图时「AI 改画」/「重新配色」按钮变灰（`opacity-60` + `aria-disabled`），
  tooltip 直接说明缺什么、下一步做什么
- 点击「AI 改画」时前端先拦截并提示，不再白跑一趟后端

### 6.3 i18n

6 语言（zh/en/ko/my/pt/vi）新增 `episode.workbench.batch.aiDetectNeedsSketches`。

### 6.4 测试

- `test_api_sketch_ai_detection.py`：+2 例（无草图返回 `NO_SKETCHES` 且不发起模型调用；
  无配色返回 `NO_SKETCH_COLORS`）→ 10 passed
- `batch-bar.test.tsx`：+1 例（无草图时「AI 改画」不发起请求、给中文提示）→ 11 passed
- `tsc -b` 零错误

---

## 7. 网格出图：补上 ComfyUI 直连分支

**问题**：虾塘「草图重生成」报
`草图重生未生成可用图片（mode=1x1_2-3_sketch, beats=[1]）：'NoneType' object has no attribute 'ImageConfig'`。

**根因**：`nanobanana_grid.py` **根本没有 comfyui provider 分支**。

provider 分支链是 `openrouter → huimeng → openai → newapi → else(google)`，
provider=comfyui 没有自己的分支，就掉进最后的 google 兜底。而 google 分支用的
`types` 只在 `if self.provider == "google":` 时才导入，其它 provider 下它是
`None` —— 于是必然撞上 `types.ImageConfig` 的 AttributeError。

角色（`nanobanana_character`）和道具（`nanobanana_prop`）早就有 comfyui 分支，
网格这一家漏了，所以只有草图 / 渲染网格这条路会炸。

### 7.1 改动

| 位置 | 改动 |
| --- | --- |
| `generators/nanobanana_grid.py` | 5 个出图入口补 comfyui 直连分支：`_generate_image` / `generate_grid` / `reformat_sketch` / `upscale_with_nanobanana` / `generate_single_preview`（`generate_batch_api` 是 Google Batch API 专用，已有 `provider != "google"` 显式拦截，不走分支链） |
| `generators/comfyui_image.py` | 默认超时 600 → **1200 秒** |

沿用角色模块的既有范式：图片端点不能经 NewAPI（网关的 ComfyUI 适配器只挂 task
通道，走 `/v1/images/generations` 会被原样转发给 ComfyUI 并被拒 405），直接调
`generate_comfyui_image`；prompt 从 contents 取纯文本，参考图走 `reference_image`
（img2img），尺寸按 `comfyui_image_dimensions` 算。

**超时为什么要放宽**：本机实测 768×1152 的 Qwen Image 2.1 在 34 GB 内存 /
RTX 3080 上花了约 **6.5 分钟**（389 秒），且模型加载阶段显存没占用、内存被
offload 吃紧。600 秒在机器压力大时不够，会误判失败并打断正在出图的任务。

### 7.2 测试

新增 `tests/test_nanobanana_grid_comfyui.py`（5 例），用 AST 锁住三件事：

1. 每个用 `types.ImageConfig` 的出图入口都必须有 comfyui 分支（漏一个就重犯）
2. comfyui 必须是出图分支链的**第一项**——排到后面 provider=comfyui 就已经
   命中别的分支，永远走不到本地 ComfyUI
3. comfyui 分支体内不得出现 `types.`（它在非 google provider 下是 None）

相关回归 **68 例通过**。

---

## 8. 模型网关稳定性修复

| 提交 | 修复内容 |
| --- | --- |
| `4d74360` | **上游业务错误可读化**。MiniMax 等上游把额度/限流错误塞进响应体 `base_resp`，HTTP 仍是 200、`choices=null`；NewAPI 原样透传甚至按 prompt tokens 扣费，pydantic-ai 只能报 `ChatCompletion.choices` 校验失败，用户完全看不出是渠道额度问题。现在覆写 `_validate_completion`，读取 SDK 保留的 `model_extra['base_resp']`，抛出可读的 `NewAPIUpstreamBusinessError`：「上游模型服务返回业务错误（status_code=2056）：已达到 Token Plan 用量上限…请检查该渠道的套餐额度/密钥，或更换模型网关后重试」 |
| `74b22fd` | 「自动匹配」提示「没有可自动匹配的模型」——渠道同步只在「渠道不存在」或「没有密钥」时才写 settings，渠道已存在就永远不更新 |
| `6512c3f` | 移除未使用的测试变量 |

---

## 9. 新增 API 端点

```
POST   /api/v1/projects/{project}/assets/auto-run
GET    /api/v1/projects/{project}/assets/auto-run
POST   /api/v1/projects/{project}/assets/auto-run/cancel

POST   /api/v1/projects/{project}/assets/auto-generate
GET    /api/v1/projects/{project}/assets/auto-generate
POST   /api/v1/projects/{project}/assets/auto-generate/cancel

POST   /api/v1/projects/{project}/characters/{name}/turnaround-async

GET    /api/v1/model-gateway/agent/presets
POST   /api/v1/model-gateway/agent/models
POST   /api/v1/model-gateway/custom/newapi/comfyui/models
POST   /api/v1/model-gateway/custom/newapi/provider-channel/upstream-models
```

---

## 10. 新增依赖与配置项

### 后端 Python 依赖

- `httpx`（ComfyUI / 上游模型发现）
- `psutil`（部署进程管理）

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `COMFYUI_IMAGE_MODEL` | `LingShan-G2` | 本机 ComfyUI 直连出图用的媒体模型 ID |
| `NEWAPI_TEXT_TIMEOUT_SECONDS` | `300` | newAPI 文本模型 HTTP 超时（秒） |
| `NEWAPI_TEXT_OUTPUT_TOKENS` | `8192` | newAPI 文本模型输出上限 |

### 前端构建

- `vite` 6、`vitest` 3、`@tanstack/react-query` 5、`react` 19

---

## 11. 测试覆盖

新增 **27 个测试文件**，覆盖本次全部新功能：

**后端（Python / pytest）**
`test_local_deploy.py`（57 例）· `test_local_deploy_cli.py`（15 例）·
`test_asset_autorun.py`（448 行）·
`test_asset_autorun_asset_images.py`（280 行）· `test_api_asset_auto_generate.py`（299 行）·
`test_api_asset_autorun.py`（154 行）· `test_comfyui_image.py`（143 例）·
`test_comfyui_image_reference.py`（410 行）· `test_comfyui_model_discovery.py`（306 行）·
`test_comfyui_local_video.py`（122 例）· `test_model_discovery.py`（186 例）·
`test_character_turnaround_prompt.py`（129 例）· `test_scene_360_comfyui.py`（205 例）·
`test_scene_reference_comfyui.py`（310 行）· `test_nanobanana_character_comfyui.py`（131 例）·
`test_nanobanana_prop_comfyui.py`（89 例）· `test_newapi_channel_models.py`（103 例）·
`test_newapi_provisioner_wait.py`（49 例）· `test_newapi_text_gateway.py`（+61 行，新增上游业务错误可读化用例）·
`test_task_timeout.py`（58 例，含 `TestNoForcedWallClockTimeout` 5 例）·
`test_task_credit_errors.py`（+超时语义更新）·
`test_server_workflow_driver.py`（超时路径改为显式注入）·
`test_nanobanana_grid_comfyui.py`（5 例，用 AST 锁住网格出图的 comfyui 分支完整性）·
`test_nanobanana_prop_comfyui.py`（89 例）· `test_nanobanana_character_comfyui.py`（131 例）

**前端（TS / vitest）**
`asset-autorun-panel.test.tsx` · `character-turnaround-block.test.tsx` ·
`agent-llm-panel.test.tsx` · `asset-autorun-steps.test.ts` ·
`channel-model-sources.test.ts` · `comfyui-workflow-config.test.ts` ·
`comfyui-workflow-model.test.ts` · `media-model-auto-match.test.ts` ·
`provider-channel-options.test.ts`

---

## 12. 提交索引

按时间正序（最早 → 最新），共 38 个提交：

| # | 提交 | 说明 |
| --- | --- | --- |
| 1 | `677383d` | feat(deploy): 跨平台本地一键部署工具 |
| 2 | `67ae284` | docs(deploy): 补充本地开发部署指南与单元测试 |
| 3 | `c8666eb` | fix(deploy): 修复 Windows 批处理脚本的编码与行尾 |
| 4 | `c662c77` | fix(deploy): 修复端口误判与僵尸进程导致的部署失败 |
| 5 | `347a783` | fix(deploy): 主动停止服务不再被误判为异常退出 |
| 6 | `93bfe28` | fix(deploy): 多实例共存时不再误杀其他实例 |
| 7 | `f21e4da` | feat(model-config): 强化第三方配置，Agent 模型支持快捷添加与模型拉取 |
| 8 | `fe59a5a` | fix(deploy): 修复 start-dev.cmd 的路径拼接与工具探测 |
| 9 | `3fb28bf` | feat(docker): 新增本地改动同步到 Docker 的增量镜像方案 |
| 10 | `af2ba40` | feat(comfyui): 支持从 ComfyUI / Comfy Desktop 拉取并引用模型 |
| 11 | `c09fe9d` | fix(docker): 增量镜像改为整包覆盖，避免漏掉新增模块 |
| 12 | `7752075` | chore: 忽略本地开发运行时数据目录 .local-data/ |
| 13 | `90dd255` | fix(model-config): 供应商渠道下拉始终提供 ComfyUI |
| 14 | `6512c3f` | test: 移除未使用的测试变量 |
| 15 | `07ec294` | fix(model-discovery): 局域网网关访问绕过环境代理 |
| 16 | `446ad30` | fix(comfyui): 支持新版 ComfyUI 的目录式模型接口与端口自动探测 |
| 17 | `61ee2eb` | fix(comfyui): 端口探测也覆盖 host.docker.internal |
| 18 | `8c6fbbf` | fix(comfyui): 空工作流时自动创建加载节点，不再只报错 |
| 19 | `ed11455` | feat(model-config): 自定义模式也提供 ComfyUI 模板入口 |
| 20 | `303a28b` | feat(comfyui): 内置 MiniMax H3 4-step SLA 工作流，模板改为可选 |
| 21 | `c92c699` | fix(comfyui): 模板下拉显示友好名称而不是内部 id |
| 22 | `a7e9325` | feat(comfyui): 模型名称与工作流 ID 改为下拉选择 |
| 23 | `6b28ef0` | fix(comfyui): 渠道模型名留空时兜底，避免保存被 400 拦下 |
| 24 | `071b3b6` | feat(model-config): 上游模型名支持直连上游拉取，图片/视频/音频模型更好配 |
| 25 | `5479929` | fix(model-config): ComfyUI 模型名可从实例拉取，渠道同步进 store，路由补 match.models |
| 26 | `d2e5657` | fix(model-config): ComfyUI 模型清单在所有模型名输入框都能拉到 |
| 27 | `c65f19a` | feat(model-config): ComfyUI 路由级模型名 + 媒体模型自动匹配 |
| 28 | `d0d8a24` | feat(comfyui): 内置本地 Qwen Image 2.1 出图模板，模板带媒体类型 |
| 29 | `74b22fd` | fix(model-config): 自动匹配改读后端权威配置，并校正上游模型名 |
| 30 | `c18c9c3` | feat(local-comfyui): 本地算力出图全链路与虾塘版面编排增强 |
| 31 | `4d74360` | fix(gateway): surface upstream base_resp quota errors instead of ChatCompletion validation error |
| 32 | `f11ab47` | docs(changelog): 记录 master..feature 分支全部新增与修改 |
| 33 | `1aaf428` | docs(readme): 在 What's New 顶部链接 CHANGELOG 与 Releases |
| 34 | `a744236` | docs(deploy): 本地部署脚本补齐函数说明与测试用例（部署测试 18 → 72 例） |
| 35 | `c5926df` | docs(readme): 精简后补回 CHANGELOG 与 Releases 入口 |
| 36 | `e46070b` | fix(tasks): 取消 30 分钟强制任务超时，长任务不再被墙钟掐断 |
| 37 | `6ca101a` | fix(sketch): AI 改画在无草图时给出可读提示，不再抛英文错误 |
| 38 | *本次* | fix(comfyui): 网格出图补上 comfyui 分支，修 ImageConfig 的 NoneType 崩溃 |

---

## 已知问题

**MiniMax 渠道额度耗尽（status_code 2056）**

2026-12-16 排查「规划身份 · ep1 失败」时发现：NewAPI 渠道 `DC-minimax` 映射的
`MiniMax-M3` / `MiniMax-M4` 均返回「已达到 Token Plan 用量上限」。上游以
HTTP 200 + `choices=null` + `base_resp` 透传，NewAPI 仍按 prompt tokens 扣费。

已修好报错可读化（见第 5 节），但**额度本身需充值/换 key/换渠道**才能真正跑通。
可选路径：

1. 升级 MiniMax Token Plan 套餐或购买积分（配置不用动）
2. 更换 MiniMax API key（改 NewAPI 渠道 1）
3. 临时切本地 Ollama `qwen3.8-27b:iq2m`（已装，支持 tools/thinking/completion，
   但 27B 量化模型的质量与速度明显不如 M3，仅建议临时用）
