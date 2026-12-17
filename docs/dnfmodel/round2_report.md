# dnfmodel 第二轮返工报告（0.2.0 候选）

对应 7c58f8c 验收：`output/accept-7c58f8c-2058/验收报告.md` 与 `给Claude的返修单.md`。每一项都先按验收给的入口复现，补一个修复前失败的回归测试，再改源码。下面写的“已验证”都指在隔离目录里实际运行过；没跑过的写在“没验证”。

## 一、逐项结果

### 必须先修

| 验收问题 | 复现 | 原因 | 修复 | 回归测试 |
|---|---|---|---|---|
| 出包后工作台打不开（P0） | 复现：发行包里没有 `survey_gunner_effects`，有 NPK 时 worker 抛 `ModuleNotFoundError`，主服务器 `RemoteDisconnected` | 生成清单是手写白名单，延迟导入没人检查 | IMG 读取函数提到新模块 `scripts/dnf_img.py`（旧脚本照常可用）；`build_dnfmodel_skill.py` 每次生成和 `--check` 都做导入闭包检查（AST，含相对导入和 `import_module("…")`），漏打包就构建失败；只允许 `kit/video.py` 里三个开发专用导入，且必须包在 `try/except ModuleNotFoundError` 里给中文提示。附加外观读不出来时跳过并给中文原因，人物审核照常；worker 其他异常返回 500 JSON，页面显示原因而不是一直“读取中” | `test_dnfmodel_package`：`RuntimeClosureTests`（4 项）、`WorkerDegradationTests`、`PackagedProject`（真实 npm pack → 假用户安装 → 删除解包目录 → 导入乱菊完整工程 → export 10189 条目 → 杀服务器进程树 → 冷启动 `--verify` ready 90 项 → 切三把武器 → 提问题 → 再导出） |
| 空工程 `--verify` 也算成功 | 复现：units=0 仍退出 0 | 只查服务能否访问 | 结果分 `reachable` 和 `ready`，不可审时退出 4 并说明原因 | `VerifyTests` |
| 收费 ComfyUI 绕过确认（P0） | 复现：`--paid` 的 ComfyUI 不加 `--confirm-paid` 也进到 `_run_comfyui` | 确认写在 command 分支里 | 所有可能收费的调用在适配器之前统一过 `secrets.require_paid_ok()`：没确认就拒绝；需求里“不用付费服务”时连 `--confirm-paid` 也拒绝；有上限时按记录累计 | `test_dnfmodel_media`：ComfyUI 与 command 各自在未确认时 0 个请求、0 个子进程；确认后只执行所选任务；`budget.paid=none` 优先 |
| 恢复后新笔迹还在（P0） | 复现：快照后第 10 帧加红像素，restore 后仍是 `[255,70,100,255]`，`frame_edits/0009.json` 还在 | 只把快照里的文件拷回，之后新增的文件留着，图层不在快照里 | 按“受管理的文件集合”精确恢复（设计目录、成品帧、图层、逐帧编辑、可选原图）：改过的放回，之后新增的删掉；先存 `before_restore`，分阶段暂存后逐个替换，任何一步失败全部放回。问题单、审核记录、历史、玩家确认（`production.json`）和动作表原图不回退 | `test_dnfmodel_history`（14 项）：新进程用工作台 `FrameEditor` 比对合成图；分层工程；零帧快照；注入第 4 次替换失败回滚；文件被占用回滚；只恢复画面；另存的分层工程。`test_dnfmodel_flow`：恢复画面但保留动作表原图和玩家确认 |

### 新玩家流程

| 验收问题 | 修复 | 回归测试 |
|---|---|---|
| 小样显示 8/12、按第一个“待机”猜、已修待复核仍叫人画小样 | 新增制作计划 `design/<ID>/production.json`（`scripts/dnfmodel/plan.py`）：小样用哪些动作和帧记录一次；没记录时按已画完的待机/跑步组推断（排除抬手、战斗待机等）。status、resume、工作台首页的“常用动作小样”和动作表工具都读这一份。下一步的顺序：待修问题 → 已修待复核（“#1 叉腰待机 第 10 帧，不要重画其他动作”）→ 画小样 → 等玩家确认 → 后续 | `test_pilot_follows_what_was_drawn_and_what_was_chosen`（普通待机和叉腰待机分别测）、`test_workbench_dashboard_reads_the_same_pilot`、`test_fixed_issue_points_to_the_frames_to_recheck`、`test_approving_an_unfinished_pilot_is_refused` |
| 换会话丢意图：“先看两组，满意后做全套，不用付费” | 新问题 `scope.after_pilot`（full / ask / stop），与“只做小样”分开保存；`brief note` 存玩家原话；`resume --json` 带回 `decisions`（每项值和来源 user/default/agent）和 `pilot`；`new` 不再把玩家说的职业改成 Agent 来源；`brief start` 给了职业时注册表立即显示职业；快速体验 + 满意后继续 = 完整角色的模块，确认前显示“等小样确认”。估时统一为同一公式 | `test_pilot_then_full_is_kept_apart_from_pilot_only`、`test_class_from_brief_start_reaches_the_project_list`、`test_estimate_and_docs_agree_on_pilot_time`、访谈测试 |
| 从动作表到真实帧靠临时脚本 | 新增 `dnfmodel sheet plan / import / check`（`scripts/dnfmodel/sheet.py`），见下面“制作工艺” | `Sheet` 7 项 + `RealSheet`（用验收的真实 pilot.png） |
| 首次 `projects --json` 混入 pip 输出 | uv、venv、pip 的输出全部改到标准错误 | `test_first_run_json_stdout_is_clean`（预置未完成的 venv，pip 真的运行） |
| skills add 后没有回退点 | 启动器每次运行都给“本机还没备份过的已安装版本”留一份（每版本一份，最多 3 个，原子写入）；`rollback` 选与当前不同的最新备份；文档分开写两条路线的前提（npm：Node 18+；skills add：Node 22.20+ 和 Git）和回退差别 | 3 项启动器测试 |
| 发行清单不够严 | `package.json` 只列 `SKILL.md`、`agents/`、`bin/`、`references/`、`runtime/`；`--check` 拒绝不是生成也不在手写清单里的文件，以及任何游戏包、本地配置、像密钥的文件名；prepack 用 `npm pack --dry-run --json` 的实际清单逐项对比 | 5 个探针文件逐个导致 `npm pack` 失败且不产出 tgz |

### 已有功能回归

| 验收问题 | 修复 | 回归测试 |
|---|---|---|
| `video import` 三个入口报 `Namespace 没有 file` | 子命令和 `--command` 字段改名（`video_command` / `audio_command`），去掉 main 里的特例 | 中文带空格文件名的 buff、cutin、still 从 CLI 导入、处理、打包 |
| 没装 FFmpeg 体检却说就绪 | 体检真的编码一小段单声道 Vorbis；找编码器的顺序：`DNFMODEL_FFMPEG`、`audio provider --ffmpeg`、PATH、WinGet 链接、PyAV；都不行就说明怎么装 | 无 FFmpeg 时 `doctor --for audio` 不就绪 |
| command 配音输出无扩展名；不存在的音效路径也能打包 | 输出加 `.wav`；打包前核对路径在本机音效目录里，自定义路径要 `--custom-path` | 媒体测试 |
| Buff 等编码报完成、已打包插图显示未开始 | 状态由 `audio.module_status()` / `video.module_status()` 按真实产物判断（已编码 .bk2、仍存在的 NPK）；等编码器时为“受阻” | 媒体测试 |
| 批量导入遇到空 designs 中断、重试撞 WinError 183 | 写之前先逐个预检；只有登记没有文件的工程跳过并说明；已存在的文件夹只有和来源完全相同时才接着补完；每个工程导入后就保存注册表 | `test_batch_import_skips_registry_only_and_retries` 等 |
| Doro 分层工程导入后编辑器缺图层 | 导入带上 `layers/`、`parts/`、`frame_edit.json` 指向的文件夹和旧备份 | 用真实 doro_snowman 读出 5 层 |
| 换机丢快照、握点检查缺合成图 | `backup` 默认完整（快照、原图、成品、逐文件哈希），`--light` 是轻量导出；导入后找得到客户端就自动重建原版合成帧，找不到给出下一步命令 | 真实乱菊：完整备份 → 新工作区导入 → 246 帧重建、快照可恢复、grip-check 246/246 |
| 同一秒的快照顺序乱、不能按标签恢复 | 记录纳秒时间；按名字 → 标签 → 部分名字匹配 | `test_same_second_snapshots_and_label` |
| `test_bootstrap` 一项一直失败 | 不是启动器的问题：测试用裸文件名调用 cmd，而 Agent 的终端设置了 `NoDefaultCurrentDirectoryInExePath=1`，cmd 根本不在当前目录找。用 `.\` 调用后，空 PATH 返回 3、坏 uv 报 SHA-256 不符，与期望一致 | 测试改为显式路径 |

## 二、制作工艺（这轮的重点）

验收 Agent 上一轮为了把一张生成的动作表变成帧，临时写了切图、去背景、定缩放、对拳头的脚本，常数只适合那两张图。这些现在是随包的工具，**判断交给 Agent 看图，确定性的计算交给程序**：

| 步骤 | 工具做什么 | Agent 做什么 |
|---|---|---|
| 出图前 | `sheet plan`：按这个职业自己的原版帧生成灰底姿势参考（品红点是原版握点）、带帧号的对照、提示词（一句话身份、画风、每个动作的要点，例如“持刀手握拳在品红点”）。小样以后的批次另附玩家确认过的帧作风格锚点 | 用会话的出图能力生成；先试一次再答应玩家 |
| 切分 | 透明图用自身 alpha；纯色底按边缘中位色抠并反混色；去掉 alpha<40 的抠图雾和红/绿描边；连通域找人物（不要求等宽格子），碎片并入最近的人物，按行排序 | 数量不对时看 `segments.png`，用 `--boxes` 或 `--order` 指定 |
| 缩放 | 整张表一个比例：原版可见身高中位数 ÷ 新图可见身高中位数（可乘 `height_factor`） | 角色本来就该更高/更矮时设 `height_factor` |
| 定位 | 脚底对原版地面，下五分之一中心对齐，再用轮廓重合在 ±14/±3 像素内微调 | — |
| 握点 | `--align grip` 让 Agent 给的拳头点落到原版握点；`grip-feet` 同时解一个统一缩放让拳头和脚底都对上，最多 ±8%，超出就报出来 | 看图给拳头位置 `--anchors "9:196,372;…"`；超出范围说明手臂画得不对，要重画，不靠拉伸 |
| 检查 | `sheet check` 和每次导入后：身高与原版、本批中位数的偏差，脚底差，贴边，半透明杂点（会把轮廓高度量大），拿武器的原版 \| 新版 \| 握点放大对照图 | 必须看对照图；告警为空也要看 |
| 保护 | 导入前自动快照、原图存档；玩家确认过的动作冻结，不加 `--replace-approved` 不会被覆盖 | 只重画玩家点名的帧 |

用验收的真实素材复现：pilot.png 12 帧导入，统一比例 0.2919，去掉 127 950 个抠图雾像素；对照图里第一版待机刀柄落在粉色披巾上，正是验收的 1 号问题。idle-fix.png 自动定位时拳头比刀柄低约 8 像素；`--align grip-feet` 加四个拳头点，要求 116% 被限制在 108% 并说明原因，脚底差 3–5 像素，拳头贴到刀柄（验收 Agent 当时手调的是 105%、脚悬空 4 像素）。验收帧上的 1.88 “轮廓高度比”就是这些半透明杂点造成的，工作台的比例现在按可见像素计算。

**没有做的事**：不自动拉伸手臂、不扭曲、不拼接肢体、不复制原版人物；不识别手部（锚点由 Agent 看图给）；不把临时脚本的坐标写进工具。

## 三、测试

见 [test_report.md](test_report.md) 第二轮部分。

## 四、独立验收

见 [round2_acceptance.md](round2_acceptance.md)。

独立验收结论是“可以交给 Codex 复验”，另发现 D1–D10 共 10 个问题，已全部处理，每项都有回归测试，见 [round2_acceptance.md](round2_acceptance.md)。其中握点那一项（D3）的结论是：

- 用轮廓去检测“握住武器的是拳头还是围巾”，实测分不开对错，所以**工具不假装能判断握持**；
- 改为把“没人核对过”的帧一直标出来，直到 Agent 用 `--anchors` 按拳头位置重导，或看过带武器的检查图后写下看到了什么。

## 五、还需要 Codex 复验的

- 有出图能力的新会话从一张新图做完整套 246 帧（第三层验证）。本轮只用验收的 12+4 帧真实生成图验证了工艺工具。
- 真实新 Windows 账号里的 Codex 全局发现和自然语言触发。
- 一个不同骨架的角色走完整流程。
- 公开 npm 和 GitHub 的真实安装（发布获准后）。
