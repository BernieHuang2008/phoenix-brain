# Phoenix Brain 架构设计

三层结构：Dispatch -> TaskSession -> Sub-agent。代码模块与运行时数据分离，所有状态落在可迁移的 `DATA_DIR`（默认 `./data`）。

## 目录

```
phoenix_brain/
├── dispatch/      # 任务分类：直接回答 or 新建 TaskSession
├── sessions/      # TaskSession 生命周期、上下文、Reflection 触发
├── sub_agent/     # 子代理：定义解析、Docker 配置合并、运行时、隔离、结果协议
├── skills/        # Skill 框架：发现、渐进加载、从经验生成技能包
├── tools/         # 服务器侧工具注册表（fs/shell/web/browser/app）
├── memory/        # session 存储、expertise 检索与写入
├── infra/         # systemd/pm2、代理、认证、沙箱宿主依赖
└── data/          # 运行时数据（迁移时整体搬走，改 DATA_DIR 即可）
```

## 数据目录（DATA_DIR）

- `sessions/<session-uuid>/`：一个 agent/chat session 的全部痕迹
  - `meta.json`：目标、状态、项目、标签、使用的 expertise/skills
  - `transcript.jsonl`：append-only，记录用户消息、模型思考、tool call/result、子代理事件
  - `workspace/`：宿主机同步的可写工作目录（强制挂载给其子代理）
  - `artifacts/`：交付产物
  - `subagents/<subagent-uuid>/`：该子代理的 meta、transcript、产物
- `expertise/<expertise-id>/`：经验指南 + 默认环境定义（`expertise.md`、`env.json`、`Dockerfile`）
- `skills/<skill-name>/`：已安装技能包（`SKILL.md`、`scripts/`、`resources/`）
- `indexes/`：SQLite/embedding 索引，可由原始数据重建
- `tmp/`：运行时临时目录（容器内 `/tmp` 映射或 tmpfs 后备）

所有内部引用只存相对 `DATA_DIR` 的路径，UUID 作为唯一 ID。

## 子代理环境：三层配置合并

创建 sub-agent 时按优先级合并，保护键不可被上层覆盖：

1. **最小基线（强制，不可移除）**
   - 挂载 `data/sessions/<session-uuid>/workspace` 到 `/workspace`，rw
   - 可写 `/tmp`
   - 容器内 root，可运行 `apt` 等包管理器自装软件，容器内有可写层并允许出网；持久化需求由 workspace 承载
   - 容器/命名空间隔离，默认看不到宿主机其余路径
   - 注入 `AGENT_UUID`、`SESSION_UUID`
2. **Expertise 默认环境**：基础镜像或 Dockerfile、预装包（如 `bluez`/`bluetoothctl`）、工具、环境变量、默认技能、默认挂载
3. **父代理覆盖（子代理实例创建时可选）**：换镜像/加包、增删挂载（`ro`/`rw`）、网络策略、资源限制、环境变量、skills

合并结果生成 effective spec 并写入 session transcript，保证可追溯。挂载的宿主机路径必须位于允许根目录（`DATA_DIR`、配置的项目目录白名单），父代理新增挂载默认 `ro`，`rw` 需显式声明。expertise 创建/修改时构建镜像（tag 含内容 hash）。

## TaskSession 与子代理

- Session 是权限、上下文、文件边界；可并发创建多个子代理，持有取消/超时/汇总。
- 子代理创建模式：完全自定义，或基于一个/多个 expertise（注入指南 + 默认环境）再覆盖。
- 子代理返回结构化结果 `{summary, findings[], artifacts[], changed_files[], need_followup}`，不把完整上下文回灌给父级。

## Skills

- 每个 skill = `SKILL.md`（frontmatter: name/description/when_to_use）+ `scripts/` + `resources/`。
- 渐进披露：提示词只放 metadata，命中后再加载全文与脚本。
- 与 expertise 分工：expertise 是“经验 + 默认环境”，skill 是“可复用能力包”；Reflection 可产出其中任一种。

## 记忆与 Reflection

- Session 结束触发 Reflection：判断是否属于重复任务、是否有新结论；优先更新已有 expertise，否则新建。
- expertise 含结构清晰指南、触发词/标签、环境推荐；检索按 tag/project/embedding，命中后建议导入新子代理。

## 前端（React，VSCode 式 Workspace）

技术栈：后端 Python（FastAPI），前端 React + TypeScript（Vite）。

布局：

- 最左 Activity Bar：目前一个入口（Tasks/Sessions），可继续加 expertise、skills 等。
- 左侧 Sidebar（类文件树）：列出所有派发的 task/chat session，每项显示简短标题 + 创建时间。3 个月内用相对时间（`7 days ago`、`1 month ago`），超过 3 个月用绝对日期（`2026-05-20`）。
- 右侧主工作区：选中 session 后展示该任务的 **Roadmap/Workflow 图**。
- 底部 Status Bar：连接状态、运行中的子代理数、Docker 状态、数据目录等。

Roadmap：

- 每个 session 执行任务前先产出计划，计划节点与 workflow 上的节点一一对应，按依赖连线（类 GitHub Actions workflow / 思维导图）。
- 节点状态：`pending` 灰色；`working` 黄色方块 + 旋转黄条；`failed` 红色 + 半透明弱化，可改走新分支路线；`done` 绿色对勾。
- 节点卡片：3–7 字标题、≤20 字灰色简介、正在此节点工作的 agent 列表。
- Agent 显示名：expert 为 `<expert-name>/<uid 前 6 位>`（如 `bluetooth/a1b2c3`）；普通 sub-agent 仅显示 `<uid 前 6 位>`（如 `ABC256`）。
- 点击 agent 进入 agent 详情页：对话历史、思考、tool call 记录，可暂停/恢复、追加聊天消息。

## Expertise 命名

- 领域/类型 expertise：小写 slug，如 `bluetooth`、`docker-networking`。
- 项目 expertise：`P_<project>`，如 `P_phoenix_brain`。

## 部署

- 服务监听 `127.0.0.1:3456`，通过 Tailscale/TLS 反代 + ACCESS_KEY 暴露给手机。
- 数据路径由 `DATA_DIR` 指定（建议绝对路径），systemd/pm2 托管；容器运行时需要宿主机 Docker 或等价沙箱。

## 本地运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/seed_demo.py          # 可选：写入演示数据
.venv/bin/uvicorn main:app --host 127.0.0.1 --port 3456

cd frontend && npm install && npm run dev      # http://127.0.0.1:5173
```

当前 API：sessions（列表、创建、编辑、取消、roadmap、history、artifacts、questions、answer、reflect/reflection）、agents（详情、run、pause、resume、cancel、messages、container GET/POST/DELETE）、settings/models CRUD、dispatch、prompts、expertise CRUD + 检索、skills CRUD、`GET /api/health`、WebSocket `/api/ws`。
Prompt 文件位于各模块 `prompts/` 目录，由 `/api/prompts` 汇总；Agent 运行通过 Docker（默认 `phoenix_brain_agent_<uuid>` + `ubuntu:24.04`，资源限制与安全选项默认开启），支持 timeout/cancel、退出后自动清理容器、持久化 pending 消息、本地哈希 embedding 索引、browser/http 工具、Reflection 自动沉淀 expertise。
Python 包名使用 `sub_agent/`（`sub-agent` 带连字符无法作为包导入）。
