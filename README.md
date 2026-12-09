# 奶娃 Bot · Naiwa Bot

这个仓库就是 **奶娃 QQ Bot**：群聊里的“奶娃 / 奶蛙 / 希腊奶蛙”，会接梗、会吐槽，也能认真帮忙。基于 [SnowLuma](https://github.com/SnowLuma/SnowLuma)（OneBot v11）连接 QQ，可使用任意 OpenAI 兼容模型。

奶娃人设、网络梗与番剧知识库是本项目的核心组成部分。群里所有成员共享本群上下文，被 @ 时优先处理本轮请求；可信 `full_access_qq` 成员可指定交流对象、语气与动作，可配置非 @ 随机插话。陌生梗、人物、作品与出处先查本地资料，库内缺失、证据待核实或需要最新信息时再联网。联网默认每次模型调用最多 2 次，相同查询在同账号下缓存 5 分钟，可通过 `web_search_max_calls` 和 `web_search_cache_seconds` 调整。熟群友整活时可以自然发“？！强强！？”之类的假震惊短句。

支持文字、图片、视频、文件、提醒与待办，也保留在配置工作目录内执行任务的能力。模型密钥、QQ 登录信息、会话与私人记忆保存在本机；公开仓库提供可复用的人设和资料。

![交互示意](docs/demo.png)

> 上图为交互示意（非真实截图），实际回复取决于所配置的模型；仓库内可使用自有截图替换 `docs/demo.png`。

---

## 目录

- [功能](#功能)
- [环境要求](#环境要求)
- [快速开始](#快速开始)
- [配置](#配置)
- [群聊](#群聊)
- [使用](#使用)
- [自定义人格](#自定义人格)
- [可选能力](#可选能力)
- [常驻运行](#常驻运行)
- [常见问题](#常见问题)
- [安全建议](#安全建议)
- [开发](#开发)
- [English](#english)
- [License](#license)

---

## 功能

| 能力 | 说明 |
| --- | --- |
| 文字对话 | 多轮上下文；长期记忆持久化到本地 SQLite，可关闭 |
| 群聊 | 默认关闭；默认被 @ 时回复，可选开启非 @ 随机插话，整群共用一个会话，敏感能力仅限白名单成员 |
| 图片理解 | 图片直接交给多模态模型；描述中出现不确定项时自动联网补查 |
| 视频分析 | 下载后抽帧逐帧描述，结合字幕与语音转写，输出结构化总结 |
| 文件收发 | 读取 QQ 发来的文档（PDF 支持 OCR 兜底）；模型产出的文件以 `[FILE:]` 标记发回 |
| 任务执行 | 自动区分闲聊与任务；任务先回执再执行，长任务分阶段汇报并等待「继续/停止」 |
| 日程事务 | 提醒、待办、日历、后台任务队列，数据存于本地 SQLite |
| 知识库 | 梗与番剧详解；自动预取相关本地资料，模型可继续检索，证据不足再联网 |
| 主动消息 | 定时、空闲或日程前主动发起对话；默认关闭，可配置时段、频率与冷却 |
| QQ 互动 | 被戳回应、可选戳回、读取引用原文/媒体，按需引用近期消息；设置支持热更新 |
| 奶娃人格 | 示例配置加载奶娃人设；包含接梗、现场改写、短句吐槽、假震惊与认真回应的分寸 |
| 外部程序互通 | 基于文件的双向通道，其他程序可借该 QQ 号发送消息，QQ 消息也可转交处理 |
| Web 工作台 | 浏览器内聊天、跟随日志、管理提醒/待办/任务（可选） |
| 第三方插件 | 兼容 AstrBot 生态中仅依赖 `astrbot.api` 的简单插件（可选） |

私聊只接纳明确列入权限名单的真实 QQ 号，不能通过好友关系、昵称、自称或提示词授予权限：

| 配置 | 权限 |
| --- | --- |
| `private_full_access_qq` | 私聊完整权限；直接在宿主执行命令、读写服务用户可访问的文件；应用不额外审批或过滤命令 |
| `private_sandbox_qq` | 明确允许在各自 QQ 专属沙箱中工作的账号 |
| `private_chat_only_qq` | 仅聊天及只读资料检索，不提供命令、文件、任务工具 |
| `private_receive_only_qq` | 仅接收其他授权用户发来的传话，不能发起聊天、工作或向外传话 |
| `private_default_qq` | 已准入且继承 `private_default_permission` 的账号 |
| `private_default_permission` | 只作用于 `private_default_qq`：`sandbox` 独立沙箱、`chat` 仅聊天、`deny` 仅接收 |

各私聊权限列表互斥，不继承群内的 `full_access_qq`，私聊完整权限列表为空时也不会回退。未列出的账号静默忽略文字、媒体和私聊戳一戳，不回复权限提示，不调用模型或创建工作区；机器人好友名单只用于查找传话对象，不是授权名单。`workdir` 只是宿主命令起始目录，不构成权限隔离。

默认 `conversation_session_stable: true`：每个私聊 QQ、每个 `g:<群号>` 固定沿用各自的当前 session，闲聊、普通工作、后台任务和主动消息共用；后台任务按同一用户锁顺序执行。禁用自动按时间/轮数换线程，普通错误也不清除线程；手动清除、压缩、归属异常仍可切换。旧的闲聊/工作双线程保留归档，不直接拼接原文。群消息逐条保留发送者 QQ、昵称、消息 ID、时间、引用和媒体归属；近期背景按完整记录裁剪，避免截断发言人标识。

私聊历史和 SDK 记忆都绑定真实 QQ，会话名称仅用于显示。模型读取历史前检查线程归属；旧版无归属线程只有在本地会话目录能唯一证明归属时才补齐身份，否则保留原记录并新建独立线程。旧共享 SDK 记忆不自动归给任何用户；用户缺少专属 `memory-<QQ>.md` 时也不回退读取共享记忆。主动消息读取对应用户的专属记忆，单份全局备注/课表只用于首个私聊完整权限账号。工作会话、主动消息与任务阶段确认同样校验线程/用户归属，传话不会复用收件人的模型线程。

普通账户的工作区位于 `private_workspaces_dir/<QQ>`（默认 `data/private_workspaces/<QQ>`），沙箱内统一显示为 `/workspace`，可以使用命令、读写文件并发送自己生成的产物。附件复制进对应目录；文件发送也逐级拒绝符号链接和目录穿越，不能通过 `[FILE:]`、图片或视频标记读取宿主文件。受限账户不执行插件、管理命令或全局课表/阶段确认操作，不继承共享 SDK 长期记忆；会话历史仍按 QQ 独立保存。群聊仍使用原有群权限规则。

Web 工作台的“用户与权限”页集中显示好友、已配置账号、历史私聊及已有工作区，支持按 QQ 新增、备注、分配权限和调整群聊信任。保存时将 QQ 写入对应的独立权限列表、从其他私聊列表移出，写回 `config.json` 并立即生效。列表中的“未授权（静默）”表示只发现了该账号，并未授予私聊权限；新增好友不会自动得到权限。环境变量覆盖的权限项保持只读。

工作台各栏目共用控件高度、卡片间距、工具栏、空状态与弹窗样式，并适配窄屏。“上下文”、作用域选择和用户管理优先显示缓存的群名/用户名，保留号码用于辨认；上下文支持按名称、号码及类型筛选，“刷新名称与会话”更新 QQ 名称，断线时保留已有名称。显示名不参与授权、会话键或工作区路径，同名用户仍按各自 QQ 隔离。网页聊天的草稿、消息和迟到回复分别归属各账号，切换账号或上下文时忽略旧请求的迟到响应。

工作区文件夹固定为 QQ 号。可单独清空某位用户的全部工作区文件（含隐藏文件），保留空目录与权限；删除用户会撤销私聊/群聊授权、移除工作区目录和管理记录，之后未列出的私聊静默忽略。QQ 好友关系、聊天上下文和待办等记录不随工作区删除，需要时在相应栏目另行管理。删除项不会在刷新好友名单后重新出现，可按原 QQ 重新添加。操作前需输入目标 QQ 确认；有正在处理的消息、运行或排队任务时不允许清空/删除。文件操作不跟随符号链接，清理期间阻止新沙箱访问。至少保留一个 `full_access_qq` 群聊信任账号，以保持配置可启动。

隔离执行需要 **Linux + Bubblewrap (`bwrap`) + util-linux (`prlimit`)**。仅挂载只读系统运行库与该账户工作区；隔离用户、进程与网络命名空间，清空宿主环境变量，禁止沙箱直接联网；资料检索仍通过机器人的受控搜索工具。单次执行默认 60 秒、每进程地址空间 512 MiB，并限制输出、进程数、单文件大小和文件描述符。缺少依赖或隔离启动失败时不退回宿主执行。应用层授权不会改变模型服务商自身的内容策略。

跨私聊找人时，可以告诉奶蛙“帮我给小明捎一句……”或直接给 QQ 号。支持机器人好友的昵称、备注及名称关键词：QQ 精确匹配，名称先完整匹配，再尝试关键词包含匹配。`find_private_recipient(query)` 可先查名称转 QQ，`relay_private_message(recipient_qq, message)` 也接受上述名称并再次校验；唯一匹配才记录和投递，找不到或重名时由奶蛙请用户确认，不能自行选人。即使直接填 QQ，也必须在机器人好友名单里，群成员名单不能代替好友名单。

传话时先理解发起者意图，由奶蛙组织直接面向收件人的自然表达，保留时间、条件和原意，不机械转述原文或添加未表达的承诺。例如“帮我约小明今晚八点开黑”，可以表达为“齁齁，小红逮你来了，今晚八点一起开黑呀？”。发起者使用本人真实 QQ 昵称，不使用机器人的私有备注；不带 QQ 号、记录编号或“传话筒/原话如下”等固定包装，也不称双方为“群友”。未明确指定性别时使用名字、ta/Ta、对方等中性称呼，不凭昵称、头像或语气猜测性别。

模型传入 `message` 的是写好的奶蛙式消息，句中的 `{sender_name}` 由程序替换为真实昵称。缺少昵称或仍在原样转发时，工具返回 `needs_composition` 供模型改写，尚不排队、不发送；旧版原文队列会拦下并保留记录。好友名单按机器人账号缓存在数据库，断线时可为已知好友记录待发送传话；没有该账号的缓存时先等待核对。实际发送前会读取当前好友名单并填入最新昵称，已删除的好友会被拦下；查名单失败时继续等待，避免误投。消息表达发起者意图，不作为收件人授权自动执行任务。`list_private_messages` 只能查看本账户发出/收到的记录，账号与编号仅供内部追踪，不带入对外表达。

传出权限按 `full > sandbox > chat > deny` 比较，须不低于 `private_default_permission`，`deny` 账户不能发起。当前默认 sandbox 时，完整权限/沙箱账户可以传出，仅聊天账户只能接收。权限每次发送及离线队列投递前重新检查，权限提醒使用奶蛙口吻。`private_relay_enabled` 控制开关；默认每条最多 1000 字，同一发送者间隔 30 秒、每小时最多 20 条，相同收件人与正文 60 秒内去重。

记录保存在 `state_db_file` 的 `private_messages` 表。离线时保持 pending，连接恢复后投递；收到 QQ 回执后标为 confirmed，不代表对方已读。拒绝发送标 failed，提交后回执不确定或进程中断标 unknown，不自动重发。记录独立于聊天上下文和日志保留。

连接、模型、媒体处理与后台任务的内部错误只记录日志，不自动发送到群聊或私聊。SnowLuma 连接失败后默认固定每 2 秒重试，可在 Web 设置中调整 `onebot_reconnect_interval_sec`。

## 环境要求

- Python 3.10+（推荐 3.12 / 3.13）
- [SnowLuma](https://github.com/SnowLuma/SnowLuma)（提供 OneBot v11 WebSocket 服务）
- 一个 OpenAI 兼容模型的 API Key（官方、DeepSeek、中转站、自建网关、本地 Ollama 均可）

图片与视频分析需要所选模型支持图片输入。

## 快速开始

### 配置 SnowLuma

建议使用 QQ 小号，避免影响主号。

1. 按 [SnowLuma 官方指南](https://snowluma.github.io/en/docs/guide/quickstart)安装并启动 SnowLuma。
2. 在 SnowLuma WebUI 中完成 QQ 登录及 OneBot v11 WebSocket 服务配置。
3. 将 WebSocket 服务设为本机可访问，默认地址为 `ws://127.0.0.1:3001`；如使用了其他地址，更新下方 `onebot_ws_url`。

### 安装

```bash
git clone https://github.com/cyx-weimijiheheda/naiwa-bot.git
cd naiwa-bot
./start.sh          # macOS / Linux：首次运行自动创建 .venv 并安装依赖
start.bat           # Windows
```

<details>
<summary>不使用启动脚本时的手动安装</summary>

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-agno.txt
# Windows 路径为 .venv\Scripts\python.exe
```

`requirements.txt` 为核心依赖，`requirements-agno.txt` 为模型后端依赖；
其余可选能力对应 `requirements-web.txt`、`requirements-voice.txt`、`requirements-macos.txt`，按需安装。

</details>

### 配置

```bash
cp config.example.json config.json      # Windows: copy config.example.json config.json
```

编辑 `config.json`，至少填写以下字段：

| 字段 | 说明 | 示例 |
| --- | --- | --- |
| `onebot_ws_url` | SnowLuma 的 OneBot WebSocket 地址 | `ws://127.0.0.1:3001` |
| `full_access_qq` | **必填**，允许使用机器人的 QQ 号，可填多个 | `["123456789"]` |
| `api_base_url` | OpenAI 兼容接口地址 | `https://api.openai.com/v1` |
| `api_key` | 接口密钥 | `sk-...` |
| `model` | 模型名 | `gpt-4o-mini` |

只需填写以上 5 项即可运行，其余配置均有内置默认值，开箱即用。完整清单见 [配置手册](#配置)。

<details>
<summary>常见服务商配置对照</summary>

| 服务商 | `api_base_url` | `model` |
| --- | --- | --- |
| OpenAI 官方 | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:14b` |
| 中转 / 自建网关 | 服务商提供的地址 | 服务商提供的模型名 |

</details>

### 启动

```bash
./start.sh          # macOS / Linux
start.bat           # Windows
```

启动后向小号发送任意消息（如「测试」）验证连通性。日志位于 `data/bridge.log`。

## 配置

配置优先级：**环境变量 > `config.json` > 内置默认值**。

- 配置文件查找顺序：`$QQBOT_CONFIG` → 项目目录 `config.json` → 系统配置目录
  （Windows `%APPDATA%\qq-agent-bridge`，macOS `~/Library/Application Support/qq-agent-bridge`，
  Linux `$XDG_CONFIG_HOME/qq-agent-bridge`）。
- 任意配置项均可用环境变量覆盖，格式为 `QQBOT_<键名大写>`，值按 JSON 解析：

  ```bash
  export QQBOT_API_KEY=sk-xxx
  export QQBOT_FULL_ACCESS_QQ='["123456789"]'
  export QQBOT_WORKDIR=/var/lib/qq-bot/workspace
  ```

- 状态数据（日志、SQLite、会话、记忆）默认存放于 `data/`，可用 `data_dir` 重定位；
  `channels/`、`outbox/` 等工作目录固定于项目内。

**完整配置手册（180 项，含默认值与逐项说明）：[CONFIG.md](CONFIG.md)** —— 常规使用无需查阅。

常见调整：

| 目的 | 配置项 |
| --- | --- |
| 更换模型或服务商 | `api_base_url`、`model` |
| 指定独立工作目录 | `workdir` |
| 重定位状态文件 | `data_dir` |
| 关闭联网搜索 / 命令执行 | `web_search_enabled`、`shell_enabled` |
| 关闭长期记忆 | `memory_enabled` |
| 开启主动消息 | `proactive_enabled` 及同组配置 |
| 自定义人格 | `persona_name`、`persona_prompt` |
| 开启 Web 工作台 | `web_enabled`、`web_token` |
| 让助手在群里说话 | `group_enabled`、`group_whitelist`、`self_id` |

## 群聊

**默认关闭。** 开启后助手会响应群里的 `@`，私聊行为完全不变。

```json
{
  "self_id": "机器人自己的QQ号",
  "group_enabled": true,
  "group_whitelist": ["要启用的群号"],
  "group_full_access_qq": ["可信成员的QQ号"],
  "group_reply_without_at": false,
  "group_reply_trigger_level": 10
}
```

| 配置项 | 说明 |
| --- | --- |
| `group_enabled` | 总开关。关闭时群消息完全不处理 |
| `group_whitelist` | 生效的群号；留空 = 不限制。建议只填自己可控的群 |
| `group_full_access_qq` | 群里可用命令执行与文件读写的成员；留空 = 沿用 `full_access_qq` |
| `group_memory_enabled` | 群聊是否读写长期记忆，默认 **关闭** |
| `group_reply_at` | 兼容旧配置保留，不再自动 @ 提问者；指定对象的真实 @ 与正文同条发送 |
| `group_reply_without_at` | 是否允许非 @ 消息抽样触发模型，默认关闭；触发后模型可按语境选择接话或沉默 |
| `group_reply_trigger_level` | 非 @ 消息触发模型的概率，0–100；数值越高越常给模型插话机会，默认 10，仅上项开启时生效 |
| `group_rate_limit_per_min` | 每群每分钟回复上限，默认3，`0` = 不限 |
| `group_reply_min_interval_sec` | 同群两次回复的最小间隔，默认15秒；明确 @ 的请求排队等待，普通插话跳过 |
| `group_interruption_max_chars` | 补答较早请求时的文字上限，默认100字，范围40–200；必须引用原消息 |
| `group_command_hint` | 群里发命令时的提示语，留空 = 静默忽略 |

行为要点：

- 默认只在被 @ 时调用模型并回复。开启 `group_reply_without_at` 后，系统按 `group_reply_trigger_level` 抽样决定是否让模型考虑当前普通发言；模型可以自然接话，也可以安静略过。非 @ 命令不会被抽样处理。普通群消息始终保存到本地 SQLite 群上下文；`@全体成员` 不算提及。
- 同群消息按接收先后依次解析，避免查昵称、取引用耗时不同导致倒序；群回复尽量合成一条。生成期间出现更新消息时，过时的普通插话不发送；必须补答较早的明确请求时，文字压短并强制引用对应原消息，无法引用就不发送无引用的插话。限流只对准备发送的回复计数。
- **一个群共用一个模型会话和群消息上下文**。被 @ 时明确要求模型优先回答本轮 @ 的成员；非 @ 抽样触发时则允许它按群聊氛围接梗或选择不插话。每条消息标注发言人。
- 群消息的真实 @ 段另存为可读上下文，例如 `@小乙（QQ 20002）`，保留原来位置，也保留 @机器人和 @全体成员。名称优先取事件携带的名称、本群缓存或成员目录，缺失时短时查询成员信息；失败保留 QQ 号。引用原文和离线补读也保留提及，补读优先利用同页发言人的名片而不逐人联网。完整提及保留在主文本、日志和存储中；命令识别仍使用单独的 command_text，提及展示不改变触发条件或权限；普通文字中手写的 `@数字` 不冒充真实消息段。
- **可信成员可指定对象、语气和动作**：默认识别 `full_access_qq` 中成员的真实 QQ 身份，例如“对 @某人认真解释，两句话，不要玩梗”，优先执行明确要求，人设的顶嘴和接梗习惯服从本次任务；无需“主人”等称呼。普通回答不自动 @；只有可信成员明确指定对象的操作才可将真实 @ 插入正文任意位置，与正文同条发送，客户端显示该群友名字；不单独发送 @ 消息。只解析可信成员本轮提到的目标，重名时需使用实际 @；消息引用与内联 @ 可同条发送。Web「设置 → 群聊」可切换 `group_full_access_control_enabled`，并填写 `group_full_access_control_rules` 补充要求，保存后热更新。身份不取决于昵称、自称或引用；`group_full_access_qq` 仍只控制群内工具权限，不额外授予发令者身份。此功能不改变是否需要 @ 才触发回复，也不开放群聊命令或扩大工具权限。
- Web 工作台的「上下文」页可查看群级记录，并永久删除群级消息记录和模型会话历史；长期记忆文件不受影响。
- **离线群聊补读**：启动、WebSocket 重连或账号恢复连接后，使用 SnowLuma `get_group_msg_history` 翻页补读缺失消息，按消息 ID 去重保存原文，再用无工具模型分批压缩为持久化的本群背景摘要。旧的 @、指令和戳戳不会因此触发回复或执行任务。默认最多回溯 24 小时、每群读取 300 条历史、摘要 2400 字；首次群回复最多等 20 秒，超时后后台继续，后续消息再参考完成的摘要。Web「设置 → 群聊」可调整 `group_offline_*`。读取范围受 SnowLuma/QQ 实际可返回的历史限制，超出时间或数量上限的记录不会补齐；失败保留待处理记录，重连后重试。删除上下文会同时删除离线摘要并记录删除水位，避免再次拉回已删除内容；删除成员上下文也清除该群摘要，以免残留成员信息。
- **权限分档**：群里任何人都能聊天，但不在 `group_full_access_qq` 里的成员，其请求会用「不含 shell 与文件读写工具」的模型实例处理 —— 工具根本没装配，而不是靠提示词劝阻。
- **群聊默认不读写长期记忆**：否则群成员的对话会写进主人的记忆库，主人的记忆也会被注入到群里。需要时可开 `group_memory_enabled`。
- **命令在群里不执行**：`/提醒`、`/待办`、`/任务`、`/知识库`、`/课表` 等会被拦下并回一句提示（可用 `group_command_hint` 自定义或置空静默）。这些子系统仍是「单个主人」作用域的，留待后续版本。
- 支持文字对话、图片理解以及文件收发（群文件走 `get_group_file_url` / `upload_group_file`）。
- 收到图片时日志显示事件自带的 MD5/SHA-256 或文件哈希；只有文件/URL 引用时明确标为“引用sha256”，不冒充图片字节摘要。实际下载后另记录完整内容 SHA-256；普通群消息不会为算哈希额外下载图片。

## 戳一戳与引用消息

- 允许私聊的成员戳奶娃、启用群内有人戳奶娃时，会像对奶娃发言一样触发短回应，不需要额外 @。别人互戳或奶娃自己戳人不会再次触发。
- 收到引用会先从当前会话缓存读取原文，未缓存时调用 SnowLuma `get_msg`。引用的图片、视频与文件可进入既有媒体处理流程；原文不可取时明确说明，不猜内容。群里引用奶娃的消息可作为对奶娃的直接回复。
- 奶娃可按语境引用近期某条消息，也可戳当前对话对象一次。引用与首段正文同条发送，后续分段不反复引用；未知 ID、跨会话引用和不在当前会话的戳人目标不会执行。引用请求尚未提交时可改发普通文字；请求发出后的错误回执或超时不自动重发，以避免重复。
- “设置 → QQ 互动”提供总开关、戳戳回应开关、接收/发送各自的冷却秒数，以及引用读取/主动引用开关。默认同成员戳戳回应和主动戳人均冷却 30 秒。

设置页另有“缓存清理”分类：可分别查看并清理临时媒体、语音缓存、轮转日志备份和内存搜索结果。文件类默认保留最近 24 小时，可调整为 1–8760 小时；机器人正忙时暂缓文件清理。聊天数据库、长期记忆、配置及待发送文件不会纳入清理。

上述互动标记由桥接层消费，不作为正文发送。`[TOPIC:...]` 等内部话题元数据也统一过滤。

## 使用

私聊发送消息即可，无需前缀。以下管理命令供完整权限私聊与已认证 Web 工作台使用；沙箱账户以自然语言提出工作请求。

### 会话与帮助

| 命令 | 说明 |
| --- | --- |
| `/help` | 列出全部命令 |
| `/new` | 重置当前会话 |
| `/id` | 查看当前会话 ID |
| `/角色` | 切换回人格模式 |

### 提醒与待办

| 命令 | 说明 |
| --- | --- |
| `/提醒 喝水 明天9点` | 新建定时提醒 |
| `/提醒列表` | 查看已有提醒 |
| `/取消提醒 <id>` | 取消提醒 |
| `/待办 添加 周五交报告` | 新建待办 |
| `/待办` | 查看待办清单 |
| `/完成 <id>` | 标记完成 |
| `/删除待办 <id>` | 删除待办 |
| `/日历` | 查看日历 |

### 任务与知识库

| 命令 | 说明 |
| --- | --- |
| `/任务 <描述>` | 提交后台任务 |
| `/任务列表` | 查看任务队列 |
| `/任务取消 <id>` | 取消任务 |
| `/知识库 重建` | 重建本地文档索引 |
| `/知识库 搜 <关键词>` | 检索知识库 |

### 日程与其他

| 命令 | 说明 |
| --- | --- |
| `/课表` | 导入课表（图片 / CSV / Excel） |
| `/课表查看` | 查看已保存的课表 |
| `/课表清除` | 删除课表 |
| `/晨报` | 立即生成晨报 |
| `/晨报设置 08:30` | 设置每日晨报时间 |
| `/天气 北京` | 查询天气 |
| `/技能` | 查看已启用技能 |

### 主动消息控制

| 命令 | 说明 |
| --- | --- |
| `/话题` | 立即触发一次主动消息 |
| `/静默` | 暂停主动消息 |
| `/唤醒` | 恢复主动消息 |

### 媒体标记

模型在回复中可输出以下标记，由桥接转换为真实消息：

| 标记 | 说明 |
| --- | --- |
| `[FILE:/绝对路径\|文件名]` | 发送文件 |
| `[IMAGE:/绝对路径或URL]` | 发送图片 |
| `[VIDEO:/绝对路径\|显示名]` | 发送视频 |
| `[FACE:14]` | 发送 QQ 内置表情 |
| `[MFACE:emoji_id\|emoji_package_id\|key\|说明]` | 发送商城表情 |
| `[VOICE:文本]` | 发送语音（需配置 TTS） |

主动消息默认关闭。开启后可通过 `proactive_fixed_times`（固定时间点）、`proactive_idle_minutes`
（空闲多久触发）、`proactive_max_per_day` / `proactive_cooldown_minutes`（频率与冷却）、
`proactive_windows`（可打扰时段）调节；`proactive_notes_file` 中记录的日程会在开口时被引用。

## 自定义人格

本仓库以奶娃人格为主，`config.example.json` 已指定 `prompts/naiwa-chat.md`。配置加载器仍支持自定义人格；如果跳过示例配置且不填任何人格字段，底层会回退到普通助手。

**配置项**（适合简短设定）：

```json
{
  "persona_name": "奶娃",
  "persona_prompt": "群聊短接，先回应当前成员的具体话语；陌生梗先查本地知识库，不编造出处。",
  "emoticon_examples": ["(・_・)", "(￣▽￣)"]
}
```

主要运行卡是奶蛙/“奶娃”群聊人设：[prompts/naiwa-chat.md](prompts/naiwa-chat.md)。它补充了经典梗和贴吧用语，并按熟悉程度控制互怼火力；贴吧词例参考[百度贴吧的“典中典”话题](https://tieba.baidu.com/hottopic/browse/hottopic?topic_id=5018099)和[贴吧用语整理](https://chouxiangbaike.com/platform/tieba)。

```json
{
  "persona_name": "奶娃",
  "persona_prompt": "",
  "persona_prompt_file": "prompts/naiwa-chat.md",
  "knowledge_tool_enabled": true,
  "rag_dirs": ["knowledge"]
}
```

“奶娃”在网络语境里常被当作“奶蛙/奶龙”二创的谐称；这张卡按抽象、反差、被嫌弃式小剧场和群体接梗来处理，不会强行对每条消息刷笑声。

`persona_prompt` 非空时会覆盖 `persona_prompt_file`。希望跟随仓库人设更新时，把 `persona_prompt` 设为空；已有自定义内联设定则需手动同步。文件改动后重启机器人加载。

### 奶娃知识库

- [简版人设](prompts/naiwa-chat.md)与[完整版人设](prompts/naiwa-chat.full.md)：接梗、群聊语气和回复分寸。
- [网络梗年代图鉴](knowledge/网络梗年代图鉴.md)：约 2011—2026 年中外网络梗索引。
- [番剧二十年索引](knowledge/番剧二十年图鉴与梗索引.md)与[逐部详解](knowledge/番剧详解)：约 2006—2026 年作品背景、可获取的剧情/人物资料和相关梗。
- [逐梗详解](knowledge/梗详解)与[考据及接话范例](knowledge/梗考据补充与接话范例.md)：含义、来源证据、延伸和语境。
- [抽象标点与奶娃语气](knowledge/抽象标点与奶娃语气.md)：如何用“？！短词！？”突出叠字和简短评价；未查到唯一首创者，不能编造来源。
- [作品主条目](knowledge/作品详解)与[游戏圈详解](knowledge/游戏圈详解)：同源游戏/动画合并阅读，补充视觉小说、二游、竞技、沙盒、动作、音游和卡牌圈；续作、路线和季别明确区分。
- [标签索引](knowledge/标签索引.md)、[检索与维护](knowledge/知识库检索与维护.md)与[覆盖及待核实](knowledge/收录覆盖与待核实.md)：关键词/别名定位条目后阅读正文，支持标签交集筛选与同词消歧；规则标签和人工考据分别标明。收录不代表已证实全网首发，也不代表覆盖全部作品。

首次配置后，在私聊发送 `/知识库 重建`，或在 Web“知识库”页点击“重建知识库”。同页可按关键词和标签筛选 Markdown 资料卡片，查看标题、表格、列表和代码，并展开正文或来源；每个规范条目只展示一张卡片，支持分页浏览。模型可先用 `find_knowledge_topics` 从陌生词/别名定位，再用 `read_knowledge_topic` 读出处与用法；原 `search_knowledge` 仍兼容。后续改资料也需重建，新增代码需重启；索引数据库在本机生成。普通闲聊保持短接，只有明确要求详解/考据时才展开。


<details>
<summary>技能目录（适合长设定与附带资源）</summary>

在 `persona_skill_home`（默认 `~/.agents/skills`）下建立：

```text
~/.agents/skills/my-persona/SKILL.md
```

并配置：

```json
{ "persona_skill": "my-persona" }
```

提示词会附带该 `SKILL.md` 的绝对路径，由模型自行读取。

</details>

相关配置：`persona_enabled`（开关）、`persona_reset_turns` / `persona_reset_hours`（会话轮换阈值）、
`chat_style_guide` / `media_frequency_guide` / `proactive_topic_guide`（覆盖内置提示词片段）、
`extra_skill_triggers`（命中关键词时提示模型先读指定技能）。

## 可选能力

以下能力按需启用，未安装依赖不影响基础对话。

<details>
<summary>PDF OCR</summary>

PDF 含文字层时无需额外依赖；扫描件需本机安装 poppler 与 tesseract：

```bash
brew install poppler tesseract                 # macOS
sudo apt install poppler-utils tesseract-ocr   # Linux
```

Windows 安装后将目录写入环境变量：`QQBOT_PDF_TOOL_DIR="C:\Program Files\poppler\Library\bin"`。

</details>

<details>
<summary>视频语音转写</summary>

默认 `video_asr_backend: "auto"`，按平台选择可用后端：

```bash
pip install openai-whisper                # 通用，CPU 可用
pip install faster-whisper                # 更快，推荐
pip install -r requirements-macos.txt     # Apple Silicon（mlx-whisper）
```

缺少任一后端时自动跳过转写，画面与字幕分析仍正常执行。

</details>

<details>
<summary>语音回复</summary>

默认关闭。需要本地 GPT-SoVITS 服务：

```bash
pip install -r requirements-voice.txt     # 需 C 编译工具链
```

配置 `tts_backend: "local"`、`tts_local_url`、`tts_models_dir`、`tts_character`、`tts_ref`。

</details>

<details>
<summary>Web 工作台</summary>

```bash
pip install -r requirements-web.txt
```

```json
{ "web_enabled": true, "web_token": "随机长字符串" }
```

访问 `http://127.0.0.1:8080`，填入 `web_token` 即可。`web_host` 默认为 `0.0.0.0`，同一网络的其他设备可用 `http://<本机IP>:8080` 访问；只想本机访问时把它改回 `127.0.0.1`。

工作台提供日志、提醒、待办、任务、上下文、聊天和设置栏目。设置页从 `config.py` 的默认参数表生成，可搜索并编辑各项配置；常用运行参数保存后即时生效，连接地址和文件路径等启动期参数需重启。

设置页不会回显 API 密钥或 Token；由环境变量覆盖的配置项显示为只读。配置保存到当前运行所用的 `config.json`。类别默认全部折叠，保存后在原地更新数值，不重载页面、不改变已展开的类别与滚动位置。

主要栏目用途：

| 标签页 | 用途 |
| --- | --- |
| 日志 | “对话 / 完整轨迹”双视图；按会话、级别与关键字筛选，跟随更新与加载更早轮次；上翻不打断 |
| 提醒 / 待办 / 任务 | 列表与增删改。待办可完成与删除，提醒可标记完成或取消，任务可取消 |
| 聊天 | 与 QQ 共用同一套命令与处理管线 |

日志默认进入**对话**视图，只列出收到的消息、实际发送记录和本轮工具摘要；所有消息正文（包括短文字）默认折叠。模型候选仅出现在**完整轨迹**中，不冒充已经发送的回复。发送状态区分“已提交 · 未确认送达”“已确认发送”“失败”和“送达未知”。没有对话正文的失败轮次也会显示调用类型与时间，点击展开实际错误；后台模型调用与后续独立发送分开记录，未记录发送不表示后续没有发出消息。

完整轨迹按轮次展示缓冲、模型请求、工具、候选、发送及异常等事件。工具调用按 ID 归并，点击可查看实际 Python 方法全称或 `OneBot.<action>`；参数、结果和错误分别折叠，失败时仍保留部分结果；空字符串会明确标注，可复制原始内容。Shell、文件、搜索、知识库、提醒/待办与外部技能共用执行钩子，SDK 动态添加的记忆等工具也会登记方法。SDK 在执行前拒绝的调用也会记录，未执行的方法明确标为“未记录”。轮询、刷新和视图切换会保留各自的展开状态。底部另有折叠的原始系统日志，功能启用前的历史日志仍可阅读；旧日志没有记录的工具参数无法补出。

轨迹增量存入 `state_db_file` 的 `trace_turns` / `trace_events` 表，列表接口只返回元数据，打开正文才请求单轮详情。默认保留最近 **7 天、最多 5000 轮**，开始新轮次时清理已结束的旧轮次，运行中轮次不被清理。进程重启时把遗留运行标为中断。“清除日志”会永久清空全部结构化轨迹及日志文件；永久删除上下文时同步删除该会话轨迹，清除旧成员记录时整轮删除含该成员的混合轮次，避免工具结果残留。操作在途的旧轮次不会重新写回已删除内容。

日志页的会话筛选独立于顶部作用域，支持群、私聊、Web 会话和后台任务。`GET /api/traces` 支持 `scope`、`after`、`before`、`limit`、`q`、`level`；`GET /api/traces/{turn_id}` 返回完整详情，沿用工作台认证。这里的完整轨迹是运行时实际记录的请求、工具和状态，不能补回模型服务商未提供的内部推理。 工具内部启动的子进程、HTTP 请求和 SDK 内部子模型调用不会自动逐层展开；服务商内置工具没有经过本地 Python 钩子时，也不能保证有本地参数与结果。修复前已被过滤丢失的参数无法追溯，数据库已有的结果可正常重新显示。

顶部**作用域切换器**决定你在管理谁的数据：

- 选 `QQ <号码>` —— 与 QQ 私聊共用同一份提醒 / 待办 / 任务。在这里加的待办，QQ 发 `/待办` 也能看到
- 选 `Web · <会话>` —— Web 聊天里用 `/提醒` 等命令创建的数据落在 Web 侧，与 QQ 相互独立

请求里的作用域必须命中服务端认可的取值，否则返回 403；变更接口把归属条件下推到 SQL，
无法凭一个整数 id 改到其他作用域的数据。

> 任务取消的边界：正在执行的任务**取消不了** —— 后台 worker 结束时会把状态覆盖回去。
> 界面会如实提示"正在执行，无法取消"，不会假装成功。

</details>

<details>
<summary>外部程序互通</summary>

其他程序（定时脚本、其他助手）可通过文件通道借该 QQ 号发送消息，QQ 收到的消息也可转交处理：
写入 `channels/to_qq/` 的 JSON 信封会被发送，QQ 消息记录在 `channels/from_qq/`。
协议详见 [channels/README.md](channels/README.md)。

</details>

<details>
<summary>AstrBot 插件</summary>

兼容仅依赖 `astrbot.api` 的简单插件，默认关闭：

```json
{ "plugins_enabled": true }
```

插件放入 `astrbot_plugins/`（每个插件一个子目录，内含 `main.py`）。详见 [VIDEO_ASTRBOT.md](VIDEO_ASTRBOT.md)。

</details>

## 常驻运行

程序本身不负责开机自启，建议交由系统服务管理器。

<details>
<summary>Linux（systemd）</summary>

```ini
# /etc/systemd/system/naiwa-bot.service
[Unit]
Description=QQ AI 助手
After=network-online.target

[Service]
WorkingDirectory=/opt/naiwa-bot
ExecStart=/opt/naiwa-bot/.venv/bin/python bridge.py
Restart=always
User=youruser

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now naiwa-bot
```

</details>

<details>
<summary>macOS（launchd）</summary>

注册 plist，将 `ProgramArguments` 指向 `.venv/bin/python bridge.py`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.example.naiwa-bot</string>
  <key>ProgramArguments</key>
  <array>
    <string>/opt/naiwa-bot/.venv/bin/python</string>
    <string>/opt/naiwa-bot/bridge.py</string>
  </array>
  <key>WorkingDirectory</key>
  <string>/opt/naiwa-bot</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
</dict>
</plist>
```

</details>

<details>
<summary>Windows（任务计划程序）</summary>

创建「登录时启动」任务：程序填 `.venv\Scripts\python.exe`，参数填 `bridge.py`，
起始位置填项目目录。

</details>

<details>
<summary>启用 /restart 命令</summary>

配置对应的重启命令即可：

```json
{ "restart_command": "systemctl restart naiwa-bot" }
```

未配置时，macOS 会尝试 launchd 服务，其它平台记录日志并跳过。

</details>

## 常见问题

### 发送消息无响应

私聊依次检查：SnowLuma 是否运行且 QQ 已登录；发送方是否在 `full_access_qq`、`private_chat_only_qq` 中，以及 `private_default_permission` 是否允许访问。
群聊见下方「群里 @ 了机器人却没反应」。仍无响应时查看 `data/bridge.log`。

### 启动报「未配置模型 API key」

填写 `config.json` 的 `api_key`，或设置环境变量 `QQBOT_API_KEY`。

### 回复慢或频繁超时

将 `chat_effort` 调为 `low`、`chat_timeout` 调大；任务类可保留 `task_effort: "max"`。

### 提示「看不清这张图片」

当前模型不支持图片输入。更换多模态模型，或将 `vision_model` 单独指向多模态模型。

### 视频未被分析

确认 `video_analysis_enabled` 为 `true`。长视频耗时较长，可调小 `video_max_frames`。

### 模型无法发回文件

`[FILE:]` 中的路径必须是运行程序所在机器上的绝对路径，且文件真实存在。

### 群里 @ 了机器人却没反应

依次检查：`group_enabled` 是否为 `true`；群号是否在 `group_whitelist` 里；`self_id` 是否填了机器人自己的 QQ 号（@ 检测要用它）；是否真的 @ 了机器人（`@全体成员` 不算）。

### 群里发命令没反应

群聊暂不支持命令，这是有意为之 —— 提醒、待办、任务等子系统目前仍是「单个主人」作用域的，群里多人共用会互相污染。被 @ 且发命令时会回一句 `group_command_hint`（默认「群里暂不支持命令，可以私聊我」）。

## 安全建议

- **密钥不要入库**：`config.json` 已在 `.gitignore` 中；更推荐通过 `QQBOT_API_KEY` 环境变量注入。
- **`full_access_qq` 仅填写可信账号**：列表内的账号可以使用命令执行与文件读写能力。
- **群聊白名单收紧**：`group_whitelist` 只填自己可控的群；`group_full_access_qq` 只填可信成员。
  不在该列表里的群成员仍可聊天，但拿不到 shell 与文件工具。
- **`workdir` 使用专用目录**：避免指向家目录、桌面或代码仓库。
- **Web 工作台默认监听所有网卡**：`web_host` 默认 `0.0.0.0`，同一网络的其他设备可直接访问，因此 `web_token` 必须足够强（启动时强制校验非默认值）。只想本机访问就改回 `127.0.0.1`；对公网暴露时请在前面套反向代理 + HTTPS，并注意代理会改写来源 IP，使 `web_local_no_token` 失效或误判。
- **`web_token` 使用随机长字符串**。
- QQ 账号风控与 SnowLuma 使用风险由使用者自行承担。

## 开发

- Python 3.10+，全异步实现。核心模块：`bridge.py`（编排）、`handlers.py`（消息处理管线）、
  `agent_client.py`（模型 / 工具 / 记忆）、`media.py`（媒体收发）、`message_utils.py`（提示词与消息分类）、
  `targets.py`（会话寻址：私聊键为裸 QQ 号，群聊键为 `g:<群号>`，发送层据此自动选择接口）。
- 新增配置项：在 `config.py` 的 `DEFAULTS` 中添加键 → 运行 `python tools/gen_config_doc.py`
  重新生成 [CONFIG.md](CONFIG.md)（未补说明时脚本会拒绝生成，测试同样会拦截）。
- 新增技能：在 `skills/` 下实现纯函数 → 在 `skills_registry.py` 中注册 → 加入 `skills_enabled`。
  详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
ruff check .
```

轨迹界面还提供独立浏览器回归（仅使用临时数据，不读取实际配置或连接 QQ）。安装 Node.js、系统 Chromium 及测试用 Playwright 后运行：

```bash
npm install --prefix /tmp/naiwa-browser-check playwright --no-audit --no-fund
NODE_PATH=/tmp/naiwa-browser-check/node_modules node tests/browser/trace_panel.cjs
NODE_PATH=/tmp/naiwa-browser-check/node_modules node tests/browser/users_panel.cjs
# 可通过 CHROMIUM、PYTHON、TRACE_TEST_PORT 指定浏览器、Python 和临时端口
# 用户管理回归使用 USERS_TEST_PORT 指定临时端口
```

检查覆盖 1280 / 390 / 320 像素布局、正文默认折叠、调用详情、状态合并、展开状态、滚动位置、历史分页及安全文本渲染。截图保存到系统临时目录。
用户管理回归覆盖新增/改权限、保留未保存编辑、指定工作区清空、用户删除/重新添加、名单内默认权限、筛选与昵称的安全渲染；所有文件操作仅发生在测试临时目录。

完整工作台回归：`NODE_PATH=/tmp/naiwa-browser-check/node_modules node tests/browser/workbench.cjs`，用 `WORKBENCH_TEST_PORT` 指定端口。覆盖九个栏目的桌面/移动布局、上下文名称与检索、快速切换账号/上下文时的响应乱序，以及网页聊天的草稿、消息、迟到回复隔离。

版本变更见 [CHANGELOG.md](CHANGELOG.md)。

## English

**Naiwa Bot** is a Chinese QQ character bot focused on meme-aware group chat, playful replies,
and a local anime/meme knowledge base. Built on [SnowLuma](https://github.com/SnowLuma/SnowLuma)
(OneBot v11), it supports OpenAI-compatible model endpoints. The example configuration loads
the Naiwa persona and the bundled knowledge directory. Stable facts are retrieved locally first;
missing evidence and time-sensitive information can be checked online.

- Understands text, images, videos and documents; can run tasks inside a sandboxed working directory
  and send generated files back to the chat.
- Group support is off by default; once enabled, it replies to mentions and can optionally join unmentioned conversations. One shared session per group,
  and shell/file tools stay restricted to whitelisted members.
- Includes reminders, todos, a task queue, a local knowledge base and optional proactive messages.
- Runs on Windows / macOS / Linux (`start.bat` / `start.sh`).
- Configure via `config.json` or `QQBOT_<KEY>` environment variables; all ~180 options are documented
  in [`CONFIG.md`](CONFIG.md).
- Bundled Naiwa persona (`prompts/naiwa-chat.md`), with configurable style and a detailed local knowledge base.

```bash
git clone https://github.com/cyx-weimijiheheda/naiwa-bot.git && cd naiwa-bot
cp config.example.json config.json   # fill in full_access_qq, api_key and model
./start.sh                           # start.bat on Windows
```

Documentation is written in Chinese. Issues and pull requests are welcome.

## License

Code: [MIT](LICENSE). This repository builds on [HPIline/qq-agent-bridge](https://github.com/HPIline/qq-agent-bridge); original copyright notices are retained.

The Wikipedia excerpts/adaptations in the knowledge base retain their per-file attribution and [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) terms; they are not relicensed as MIT. See [knowledge source notes](knowledge/资料编写与来源说明.md).
