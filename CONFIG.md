# 配置手册

全部可配置项及默认值。**[config.example.json](config.example.json) 只保留必填与最常用的几项**，
其余配置留空时使用内置默认值，按需调整即可。

配置方式（优先级从高到低）：

1. 环境变量：任意键都能写成 `QQBOT_<键名大写>`，值按 JSON 解析。

   ```bash
   export QQBOT_API_KEY=sk-xxx
   export QQBOT_FULL_ACCESS_QQ='["123456789"]'
   export QQBOT_PERSONA_NAME=小助手
   ```

2. `config.json`（复制 `config.example.json` 得到）。
3. 内置默认值（本手册「默认值」列）。

路径类键的解析规则：数据类相对路径挂 `data_dir`，工作类相对路径挂项目目录，
因此从任意工作目录启动均可正确定位。

> 配置键改名后旧键名仍然生效，启动日志会给出改名提示。

---

## 连接

怎么连上 QQ。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `conversation_session_stable` | `true` | 每个群/私聊沿用各自的当前 session，闲聊与工作共用，不自动轮换；手动清除/压缩或归属异常仍可更换 |
| `onebot_ws_url` | `ws://127.0.0.1:3001` | SnowLuma 的 OneBot WebSocket 地址，默认本机 3001 端口 |
| `onebot_reconnect_interval_sec` | `2.0` | 连接 SnowLuma 失败后的固定重试间隔（秒），默认 2；不再指数退避，Web 设置支持热更新 |
| `full_access_qq` | `[]` | **必填**。基础可信 QQ 列表；群内按原规则授权，私聊完整权限默认沿用，可用 private_full_access_qq 独立覆盖 |
| `private_relay_enabled` | `true` | 允许跨私聊传话，先写入 SQLite 再通知；发送方须达到当前 private_default_permission 级别，低权限可接收 |
| `private_relay_max_chars` | `1000` | 单条传话正文最大字数；默认 1000 |
| `private_relay_cooldown_sec` | `30` | 同一发送者两次不同传话的最小间隔秒数；相同收件人与正文 60 秒内自动去重 |
| `private_relay_max_per_hour` | `20` | 每个发送者每小时最多记录的传话条数；默认 20 |
| `private_full_access_qq` | `[]` | 私聊完整权限 QQ 列表；独立于群内 full_access_qq，空列表不回退、不授权其他账号 |
| `private_default_permission` | `deny` | 只对 private_default_qq 中的账号生效：`sandbox` 独立沙箱，`chat` 仅聊天，`deny` 仅接收传话；未列出的账号一律静默忽略 |
| `private_chat_only_qq` | `[]` | 仅聊天 QQ 列表，不提供命令/文件/任务工具；与其他私聊权限列表互斥 |
| `private_sandbox_qq` | `[]` | 明确允许在各自 QQ 独立沙箱工作的账号；不自动包含所有好友 |
| `private_receive_only_qq` | `[]` | 仅接收传话的账号；不能发起聊天、工作或向外传话 |
| `private_default_qq` | `[]` | 明确准入但继承 private_default_permission 的账号；其他未列出账号不回复 |
| `private_workspaces_dir` | `private_workspaces` | 独立私聊工作区根目录，每个 QQ 一个子目录；相对路径基于 data_dir，修改后重启 |
| `private_sandbox_timeout_sec` | `60` | 单次沙箱执行墙钟及 CPU 超时秒数，运行时限定 1–600 秒 |
| `private_sandbox_memory_mb` | `512` | 沙箱每进程地址空间上限 MiB，最小 128；另限制进程数、文件大小和打开文件数 |
| `private_sandbox_output_chars` | `20000` | 单次 stdout/stderr 保存上限（按字节截取），运行时限制 1000–1000000；超限继续排空并标记截断 |
| `self_id` | `""` | 机器人自己的 QQ 号；用于群聊 `@机器人` 识别，也用于选择 SnowLuma 对应账号配置 |

## 群聊

让助手在 QQ 群里也能说话。默认关闭；开启后私聊行为不受影响。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `group_enabled` | `false` | 群聊总开关。关闭时所有群消息完全不处理（默认关闭） |
| `group_whitelist` | `[]` | 生效的群号列表；留空 = 不限制。建议只填自己可控的群 |
| `group_full_access_qq` | `[]` | 群里允许使用命令执行与文件读写的成员；留空 = 沿用 `full_access_qq` |
| `group_full_access_control_enabled` | `true` | 是否优先执行真实 `full_access_qq` 成员指定的交流对象、语气与动作；默认开启，不改变工具授权，保存后热更新 |
| `group_full_access_control_rules` | `""` | 可信成员指令的补充规则，例如认真要求不接梗、指定对象时直接对其说话；留空使用内置规则，保存后热更新 |
| `group_offline_recovery_enabled` | `true` | 启动/重连后静默补读缺失群消息，去重保存并压缩后加入本群背景；默认开启，不回复历史消息。开关热更新，开启后下次连接或遇到尚未补读的群时生效 |
| `group_offline_lookback_hours` | `24` | 离线补读最多回溯多少小时，1–720；默认 24。首次运行也按此范围补读，较早消息不拉取 |
| `group_offline_max_messages` | `300` | 每群每次连接最多读取的历史条数（含翻页重叠与已知消息），1–2000；默认 300，超过上限的较早记录不补读 |
| `group_offline_summary_max_chars` | `2400` | 每群离线摘要字数上限，200–8000；默认 2400。使用独立无工具模型分批压缩并持久化，不搜索或执行历史指令 |
| `group_offline_wait_seconds` | `20` | 群回复最多等待本群补读/压缩多少秒，0–120；默认 20，超时在后台继续，后续回复使用完成后的摘要；0 = 不等待 |
| `group_memory_enabled` | `false` | 群聊是否读写长期记忆。默认关闭，避免群内容污染主人的记忆库 |
| `group_reply_at` | `false` | 兼容旧配置保留，不再自动 @ 提问者；仅在 full_access 明确指定对象的操作中，将真实 @ 放入正文同条发送 |
| `group_reply_without_at` | `false` | 是否抽样让模型考虑普通群消息；触发后模型可按语境接话或不插话，默认关闭 |
| `group_reply_trigger_level` | `10` | 非 @ 消息触发模型的概率，0–100；默认 10，仅 `group_reply_without_at` 开启时生效 |
| `group_rate_limit_per_min` | `3` | 每群每分钟回复上限，默认 3；0 = 不限，只计实际准备发送的回复 |
| `group_reply_min_interval_sec` | `15.0` | 同群两次回复的最小间隔（秒），默认 15；0 = 不限制，保存后热更新 |
| `group_interruption_max_chars` | `100` | 补答较早消息时的文字上限，40–200，默认 100；强制引用原消息，普通过时插话直接跳过 |
| `group_forward_enabled` | `true` | 群里是否允许把长回复合并转发（框架拒绝时自动回退为分条发送） |
| `group_command_hint` | `群里暂不支持命令，可以私聊我` | 群里被 @ 且发命令时的提示语；留空 = 静默忽略。群聊暂不支持命令 |

## 目录与状态文件

日志、数据库、会话、记忆放哪。相对路径相对 `data_dir` 解析。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `data_dir` | `data` | 日志 / 数据库 / 会话 / 记忆的存放目录，默认项目下的 `data/` |
| `workdir` | `""` | 完整权限账户执行命令时的起始目录；不构成 Shell 沙箱。其他私聊使用 private_workspaces_dir 下的独立目录 |
| `log_file` | `bridge.log` | 日志文件名（相对 `data_dir`） |
| `log_level` | `INFO` | 日志级别：DEBUG / INFO / WARNING / ERROR |
| `log_max_bytes` | `5242880` | 单个日志文件多大后轮转（字节）；`0` = 不轮转 |
| `log_backup_count` | `3` | 轮转后保留的历史日志份数（`bridge.log.1`、`.2` …）；`0` = 不保留 |
| `state_db_file` | `state.db` | 提醒 / 待办 / 任务 / 知识库索引的 SQLite 文件 |
| `sessions_file` | `sessions.json` | QQ 会话 ID 与轮次的 JSON 文件 |
| `memory_db` | `memory.db` | 助手的会话历史与长期记忆 SQLite 文件 |
| `persona_memory_file` | `memory.md` | 人格模式下自动整理的长期记忆 Markdown 文件 |
| `timetable_file` | `timetable.json` | 课表数据文件（`/课表` 导入后生成） |
| `proactive_notes_file` | `proactive-notes.md` | 主动消息参考的日程/待办 Markdown 文件，可以直接手写 |
| `voice_cache_dir` | `voice_cache` | TTS 合成结果的缓存目录 |

## 模型接口

任何 OpenAI 兼容服务都能用：官方 OpenAI、DeepSeek、中转站、自建网关。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `api_base_url` | `""` | OpenAI 兼容接口地址，例如 `https://api.openai.com/v1`、`https://api.deepseek.com/v1` |
| `api_chat_path` | `/chat/completions` | 对话请求路径，默认 `/chat/completions`；网关挂在别的路径时改这里（只写路径，不带域名） |
| `api_force_stream` | `false` | 网关只接受流式请求时打开；内部改用流式并自动拼接分片 |
| `api_key` | `""` | 接口密钥。建议用环境变量 `QQBOT_API_KEY` 注入，不要写进文件 |
| `model` | `""` | 模型名，例如 `gpt-4o-mini`、`deepseek-chat`；留空用 `OPENAI_MODEL` 环境变量 |
| `request_timeout` | `900` | 单次模型请求的兜底超时（秒） |
| `keep_proxy` | `false` | 默认 False：清掉系统代理变量，避免失效代理导致连不上；必须走代理时设为 True |
| `user_agent` | `""` | 请求头 UA；留空使用内置浏览器 UA（部分上游会拦默认的 python UA） |

## 工具与记忆

助手能用哪些能力，以及它记不记得住事。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `tools_enabled` | `true` | 助手工具总开关；关掉后它只能聊天 |
| `shell_enabled` | `true` | 允许命令工具；完整权限私聊在宿主执行，普通私聊仅在专有沙箱执行 |
| `file_tools_enabled` | `true` | 允许文件工具；完整权限私聊可访问宿主，沙箱私聊仅访问各自工作区 |
| `web_search_enabled` | `true` | 允许联网搜索 |
| `web_search_max_calls` | `2` | 每次模型调用最多发起的联网搜索次数，三个搜索工具共享预算；0 = 不发起 |
| `web_search_cache_seconds` | `300` | 同账号相同查询结果的进程内缓存秒数；0 = 不缓存；不同账号不共享结果 |
| `web_search_timeout_seconds` | `25` | 外部搜索脚本/国内搜索的超时秒数 |
| `tool_call_limit` | `12` | 每次模型调用的工具调用总上限，防止模型反复调用工具空转 |
| `knowledge_tool_enabled` | `true` | 允许助手检索本地知识库（`/知识库 重建` 建立的索引） |
| `skills_tool_enabled` | `true` | 允许助手调用 `skills/` 下的外部技能 |
| `github_token` | `""` | 可选：GitHub 技能用的 token，填了能提高 API 限额 |
| `memory_enabled` | `true` | 长期记忆总开关 |
| `memory_auto_update` | `true` | 每次对话后自动把值得记的内容沉淀进记忆 |
| `memory_in_chat` | `true` | 把长期记忆注入对话上下文 |
| `history_turns` | `20` | 每次请求带多少轮历史对话（私聊） |
| `group_history_turns` | `8` | 群聊每次带多少轮历史；群消息频率高，太长会显著增加用量 |
| `memory_effort` | `low` | 记忆整理用的推理强度 |
| `memory_timeout` | `180` | 记忆整理超时（秒） |

## 推理强度与超时

不同场景用多少算力：闲聊要快，干活要稳。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `chat_effort` | `low` | 闲聊的推理强度：low / medium / high / max |
| `task_effort` | `max` | 执行任务的推理强度 |
| `search_effort` | `low` | 联网补查的推理强度 |
| `chat_timeout` | `240` | 闲聊单次超时（秒） |
| `task_timeout` | `900` | 任务单次超时（秒） |
| `search_timeout` | `240` | 联网补查超时（秒） |
| `fallback_enabled` | `true` | 主模型失败时是否自动换兜底模型重试一次 |
| `fallback_model` | `""` | 兜底模型名；留空则不启用 |

## 图片与视觉

看图、识图、找不到就联网补查。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `vision_native` | `false` | 把图片直接作为附件交给多模态主模型（推荐开启） |
| `vision_url` | `""` | 视觉接口地址；留空跟随 `api_base_url` |
| `vision_model` | `""` | 视觉模型名；留空跟随 `model` |
| `vision_api_key` | `""` | 视觉接口密钥；留空跟随 `api_key` |
| `vision_max_tokens` | `2000` | 视觉请求最大输出 token |
| `vision_timeout_sec` | `150` | 视觉请求超时（秒） |
| `vision_enrich_enabled` | `true` | 描述里出现不确定项时，自动联网补查一次 |
| `vision_enrich_keywords` | `["不确定", "无法确认", "资讯不足", "需要查证", "看不清"]` | 触发自动补查的关键词 |
| `image_search_tool` | `""` | 想让助手用某个「找图」工具时填工具名；留空则不提示 |
| `image_search_timeout_sec` | `45` | 找图搜索超时（秒） |

## PDF 与视频

PDF 转文字、视频抽帧 + 字幕 + 语音转写。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `pdf_ocr_enabled` | `true` | PDF 兜底 OCR（需要本机有 poppler + tesseract） |
| `pdf_ocr_max_pages` | `10` | OCR 最多处理多少页 |
| `pdf_ocr_timeout_sec` | `120` | PDF 处理超时（秒） |
| `pdf_ocr_max_chars` | `4000` | OCR 结果最多保留多少字符 |
| `pdf_render_cmd` | `""` | 自定义 PDF 渲染命令；留空自动查找 `pdftoppm` |
| `pdf_ocr_cmd` | `""` | 自定义 OCR 命令；留空自动查找 `tesseract` |
| `video_analysis_enabled` | `true` | 视频分析总开关（抽帧 + 字幕 + 语音转写） |
| `video_max_frames` | `8` | 最多抽多少帧给视觉模型 |
| `video_max_width` | `1280` | 抽帧最大宽度（越小越省 token） |
| `video_subtitle_enabled` | `true` | 导出视频内嵌字幕作为参考 |
| `video_subtitle_max_chars` | `4000` | 字幕最多保留多少字符 |
| `video_asr_enabled` | `true` | 没有字幕时用语音转写兜底 |
| `video_asr_backend` | `auto` | 转写后端：auto / whisper / faster-whisper / mlx-whisper / none |
| `video_asr_model` | `whisper-turbo` | 转写模型名，例如 `whisper-turbo`、`base`、`small` |
| `video_asr_language` | `""` | 转写语言；留空自动识别 |
| `video_asr_timeout` | `600` | 语音转写超时（秒） |
| `video_asr_skip_if_subtitles` | `true` | 已有字幕时跳过语音转写 |
| `video_link_parse_enabled` | `true` | 识别消息里的视频链接（B 站 / 直链）并下载分析 |
| `video_bilibili_quality` | `480` | B 站下载清晰度，例如 480 / 720 / 1080 |
| `video_ffmpeg_path` | `""` | ffmpeg 可执行文件路径；留空自动查找（含 imageio-ffmpeg 自带） |
| `video_ffprobe_path` | `""` | ffprobe 路径；留空自动查找 |
| `video_shot_cols` | `5` | 进度条雪碧图列数 |
| `video_shot_rows` | `2` | 进度条雪碧图行数 |
| `video_shot_thumb_width` | `160` | 雪碧图缩略图宽（像素） |
| `video_shot_thumb_height` | `90` | 雪碧图缩略图高（像素） |

## 消息识别

怎么判断一句话是「闲聊」还是「任务」。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `batch_window` | `2.5` | 连续消息合并窗口（秒） |
| `image_wait_window` | `8.0` | 只发了图片时，等多久看有没有配文字（秒） |
| `task_prefixes` | `["任务：", "任务:", "/task", "task:"]` | 任务前缀，例如 `任务：`、`/task` |
| `task_keywords` | `["帮我", "请帮我", "执行", "运行", "写一个", "修改", "创建", "部署", "翻译", "总结", "整理", "分析", "把"]` | 任务关键词，例如 `帮我`、`总结` |
| `task_phrases` | `["发给我", "发我", "做好发", "做成pdf", "做成 pdf", "重命名"]` | 更像下命令的口语句式，例如 `发给我`、`做成pdf` |
| `casual_phrases` | `["早", "早安", "早上好", "哎", "唉", "好累", "在"]` | 明显是闲聊的短句，例如 `早`、`好累` |
| `task_follow_idle_sec` | `7200` | 上一轮是任务时，多久内的短回复继续当任务（秒） |
| `task_auto_length` | `60` | 超过多少字自动当任务处理 |
| `task_ack_lines` | `[]` | 旧配置兼容字段，已停用；任务交给模型直接回应，不自动发送确认短句 |
| `ack_delay_sec` | `0` | 旧配置兼容字段，已停用；不再延迟发送确认短句 |

## 任务分阶段

大任务分阶段执行，每到阶段末尾汇报进度并等待「继续」或「停止」。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `task_stage_enabled` | `true` | 大任务分阶段执行：每到阶段末尾汇报进度并等待确认 |
| `task_stage_timeout` | `900` | 每个阶段最长执行时间（秒） |
| `task_stage_max` | `10` | 最多几个阶段 |
| `task_stage_summary_timeout` | `120` | 阶段总结超时（秒） |
| `task_stage_continue_keywords` | `["继续", "可以", "好", "嗯", "ok", "yes", "1"]` | 表示「继续」的回复 |
| `task_stage_stop_keywords` | `["停止", "停", "不要", "算了", "取消", "no", "0"]` | 表示「停止」的回复 |

## 人格设定

留空为通用助手；填写后按设定的人设回应。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `persona_enabled` | `true` | 是否启用「人格模式」（助手按人设说话） |
| `persona_name` | `""` | 助手自称，例如「小助手」；留空 = 普通助手 |
| `persona_prompt` | `""` | 人设描述，例如「说话简短、先给结论，不确定就直说不知道」 |
| `persona_prompt_file` | `""` | 长人设写在文件里，启动时读入 `persona_prompt`；`persona_prompt` 非空时以它为准 |
| `persona_skill` | `""` | 技能名：填了会提示模型先读 `<persona_skill_home>/<技能>/SKILL.md` |
| `persona_skill_home` | `~/.agents/skills` | 技能目录根，默认 `~/.agents/skills` |
| `persona_ack_lines` | `[]` | 旧配置兼容字段，已停用；由模型结合当前消息用奶娃语气回应 |
| `persona_chat_max_chars` | `40` | 闲聊时单条消息的软上限字数（超出会拆成多条） |
| `persona_chat_max_segments` | `4` | 闲聊最多拆成几条消息 |
| `persona_chat_delay_sec` | `1.0` | 拆开发送时每条之间的间隔（秒） |
| `persona_session_prefix` | `persona` | 人格会话的 thread 前缀（一般不用改） |
| `persona_reset_turns` | `150` | 聊满多少轮后自动整理记忆并开启新会话 |
| `persona_reset_hours` | `24` | 同一会话最长使用多少小时 |

## 提示词覆盖

内置提示词不满意就直接覆盖掉。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `chat_style_guide` | `""` | 覆盖内置的「对话风格」提示词；留空用内置版本 |
| `media_frequency_guide` | `""` | 覆盖内置的「表情/语音使用频率」提示词 |
| `media_marker_guide` | `""` | 覆盖内置的「媒体标记」说明（高级用法） |
| `proactive_topic_guide` | `""` | 覆盖内置的「主动话题规则」提示词 |
| `emoticon_examples` | `["(・_・)", "(￣▽￣)", "(._.)", "(￣ω￣)", "(。-ω-)zzz"]` | 颜文字示例，会写进提示词；设为 `[]` 表示不提供示例 |
| `strip_emoticons` | `false` | 发送前删除颜文字、emoji 与 QQ 表情标记（提示词约束失效时的兜底） |
| `extra_skill_triggers` | `[]` | 自定义技能触发：命中关键词时提示模型先读某个技能，例如 `[{\「keywords\」: [\「报销\」], \「skill\」: \「my-finance\」}]` |

## 主动消息

定时、空闲或日程前主动发起对话（默认关闭）。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `proactive_enabled` | `false` | 主动消息总开关（默认关闭） |
| `proactive_fixed_times` | `["09:30", "21:30"]` | 每天固定主动开口的时间点，例如 `[\「09:30\」, \「21:30\」]` |
| `proactive_idle_minutes` | `180` | 多久没消息后主动开口（分钟） |
| `proactive_cooldown_minutes` | `180` | 两次主动之间的最小间隔（分钟） |
| `proactive_windows` | `["09:00-23:30"]` | 允许主动开口的时间段，例如 `[\「09:00-23:30\」]` |
| `proactive_max_per_day` | `6` | 每天最多主动几次 |
| `proactive_check_interval_sec` | `60` | 调度检查间隔（秒） |
| `proactive_decision_enabled` | `true` | 开口前先让模型判断「现在适不适合打扰」 |
| `proactive_topic_directions` | `["生活日常（天气、吃饭、作息）", "科技/数码/互联网趣事", "音乐/电影/书", "季节/节日"]` | 主动聊天的方向列表 |
| `proactive_class_lead_minutes` | `15` | 日程开始前提前多久提醒（分钟） |
| `proactive_class_windows` | `["07:00-23:30"]` | 日程提醒允许的时间段 |
| `proactive_notes_file` | `proactive-notes.md` | 主动消息参考的日程/待办 Markdown 文件，可以直接手写 |
| `proactive_trending_enabled` | `false` | 主动开口前抓「近期素材」（需要上面的外部搜索脚本） |
| `proactive_trending_query` | `最近有什么网络热梗/热搜，适合日常聊天的轻松话题` | 素材搜索关键词 |
| `proactive_trending_image_search_enabled` | `false` | 素材搜索时也找图 |
| `proactive_trending_ttl_hours` | `6` | 素材缓存有效期（小时） |
| `proactive_trending_timeout_sec` | `60` | 素材搜索超时（秒） |
| `proactive_news_enabled` | `false` | 素材里包含新闻 |
| `proactive_news_query` | `今日 AI 与科技领域值得关注的新闻和进展` | 新闻搜索关键词 |
| `proactive_art_enabled` | `false` | 素材里包含画师/新作（二次元场景用） |
| `proactive_art_query` | `""` | 画师推荐搜索关键词 |
| `proactive_art_image_query` | `""` | 新作图片搜索关键词 |
| `proactive_artists` | `[]` | 关注的画师名单，会附加到搜索关键词中 |
| `web_search_script` | `""` | 可选：外部搜索脚本路径（用于主动话题素材）。留空用 `~/.agents/skills/grok-search/scripts/grok_search.py` |
| `web_search_python` | `""` | 运行搜索脚本用的 Python 解释器；留空用当前解释器 |

## 提醒 / 待办 / 任务 / 知识库

内置的轻量工作台。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `scheduler_interval_sec` | `15` | 提醒调度循环间隔（秒） |
| `task_worker_interval_sec` | `0.5` | 后台任务队列轮询间隔（秒） |
| `rag_dirs` | `[]` | 知识库要索引的目录列表 |
| `rag_extensions` | `[".md", ".txt", ".pdf"]` | 知识库索引哪些后缀的文件 |
| `skills_enabled` | `["weather", "rss", "github"]` | 启用哪些内置技能：weather / rss / github |

## 语音

把回复变成语音条（默认关闭）。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `tts_backend` | `off` | 语音合成后端：`off` 关闭 / `local` 本地 GPT-SoVITS |
| `tts_local_url` | `http://127.0.0.1:9880/tts` | 本地 GPT-SoVITS 服务地址 |
| `tts_models_dir` | `""` | GPT-SoVITS 模型目录（含 `GPT_weights_v2/characters.json`） |
| `tts_character` | `""` | 角色名（对应 characters.json 里的 name） |
| `tts_ref` | `""` | 参考语气名（对应角色 refs 里的 name） |
| `tts_ref_dir` | `""` | 参考音频所在子目录；留空 = 参考音频路径直接相对 `tts_models_dir` |
| `tts_text_lang` | `all_ja` | 合成文本语言标记，例如 `all_ja`、`zh` |
| `tts_prompt_lang` | `all_ja` | 参考音频的语言标记 |
| `tts_language` | `ja` | 提示词里告诉模型「用哪种语言发语音」 |
| `tts_timeout_sec` | `120` | 合成超时（秒） |
| `voice_max_chars` | `120` | 一条语音最多多少字 |
| `voice_max_per_reply` | `1` | 一条回复最多几条语音 |
| `voice_fallback_text` | `（语音合成失败）` | 兼容旧配置保留；内部语音错误现在只记日志，不再自动发送此提示 |
| `voice_fallback_to_text` | `false` | 合成失败时是否直接把文本发出去 |

## Web 工作台

浏览器里聊天、看提醒/待办/任务、查日志（默认关闭）。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `web_enabled` | `false` | 是否开启 Web 工作台（需要 `pip install -r requirements-web.txt`） |
| `web_host` | `0.0.0.0` | 监听地址；默认 `0.0.0.0` 监听所有网卡（同网络可直接访问），改回 `127.0.0.1` 则仅本机 |
| `web_port` | `8080` | 监听端口 |
| `web_token` | `""` | 访问口令；`web_enabled=true` 时必须设置一个非默认值 |
| `web_local_no_token` | `false` | 本机回环访问免填口令（远程访问仍需 token）。单用户桌面可打开，共享机器请保持关闭 |

## 文件通道

和另一个程序互通：写 JSON 就发 QQ，QQ 消息也能写文件（见 channels/README.md）。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `messages_dir` | `channels` | 文件通道根目录 |
| `to_qq_dir` | `channels/to_qq` | 投递目录：往这里写 JSON 信封就会发到 QQ |
| `to_qq_sent_dir` | `channels/to_qq/sent` | 已发送信封的归档目录 |
| `from_qq_log_file` | `channels/from_qq/feedback.jsonl` | QQ 消息落盘文件（JSONL） |
| `main_agent_prefixes` | `["/本机"]` | 以这些前缀开头的消息不经过模型，直接转给外部程序，例如 `[\「/本机\」]` |
| `main_agent_inbox_file` | `channels/from_qq/main.jsonl` | 转给外部程序的消息落盘文件 |
| `agent_status_file` | `channels/state/agent-status.md` | 外部程序维护的状态 Markdown，助手可以读 |
| `pending_file` | `channels/state/pending.json` | 等待用户回复的决断/阶段等待文件 |
| `outbox_dir` | `outbox` | 旧版投递目录（启动时自动迁移到 `to_qq_dir`） |
| `outbox_sent_dir` | `sent` | 旧版归档目录名 |
| `outbox_check_interval_sec` | `5` | 投递目录扫描间隔（秒） |
| `inbox_dir` | `inbox` | 旧版接收目录 |
| `inbox_log_file` | `feedback.log` | 旧版消息日志文件名 |
| `inbox_log_max_lines` | `200` | 消息日志最多保留多少行 |
| `inbox_log_max_bytes` | `65536` | 消息日志最多多少字节 |
| `decisions_dir` | `decisions` | 旧版决断目录 |

## QQ 互动

戳一戳与消息引用；可在 Web 面板保存后热更新。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `qq_poke_enabled` | `true` | 戳一戳总开关：接收和主动发送；仍遵守私聊/群白名单 |
| `qq_poke_reply_enabled` | `true` | 被戳到机器人时是否唤醒模型；别人互戳与机器人自己发起的戳不触发 |
| `qq_poke_reply_cooldown_seconds` | `30` | 同会话同成员的戳戳回应冷却秒数；0 = 不冷却 |
| `qq_poke_cooldown_seconds` | `30` | 同会话同目标的主动戳人冷却秒数；每轮最多一次 |
| `qq_reply_read_enabled` | `true` | 读取收到的引用原文/媒体；不可用时明确告诉模型，不猜原文 |
| `qq_reply_enabled` | `true` | 允许模型引用当前会话已知消息；分段回复只引用首段，仅未提交时回退普通文字；送达不确定时不自动重发 |

## 回复发送

长回复怎么拆、怎么合并转发。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `chunk_limit` | `3800` | 单条消息最大长度（超出拆分） |
| `chunk_delay_sec` | `0.5` | 拆开发送时每条之间的间隔（秒） |
| `forward_threshold` | `5` | 回复超过几段时尝试「合并转发」 |
| `forward_sender_name` | `""` | 合并转发节点显示名；留空用 `persona_name` 或「AI 助手」 |
| `forward_sender_uin` | `10000` | 合并转发节点显示的 QQ 号 |

## 第三方插件

可选：跑 AstrBot 生态里的简单插件。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `plugins_enabled` | `false` | 是否加载 AstrBot 兼容插件（默认关闭） |
| `plugins_dir` | `astrbot_plugins` | 插件目录（每个插件一个子目录，含 `main.py`） |

## 运行

进程自身的行为。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `restart_command` | `""` | `/restart` 命令执行的命令，例如 `systemctl restart qq-agent-bridge`；留空时 macOS 尝试 launchd，其它平台跳过 |
