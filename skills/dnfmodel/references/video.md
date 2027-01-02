# Buff、觉醒插图、觉醒动画和演出

**只有玩家选了这些模块才读这一页。** 这些都属于[额外内容](extra-content.md)，目标路径和原版帧数先用 `dnfmodel extras <职业> <转职>` 查。画什么、怎么构图、交付前看什么（手指、脸、文字）见 [美术指南](art-direction.md)：Buff 要在窄画面里顶满高度、帅气登场，觉醒插图和切入要有漫画感。先问玩家已有什么视频能力，不预设任何一家服务。没有任何视频模型也能做：玩家在网页或别的工具里生成后放进收件箱，或者直接给一张图。

## 游戏里能换什么（技术边界）

| 内容 | 游戏里的形式 | 尺寸和要求 | 已验证程度 |
|---|---|---|---|
| Buff 立绘动画 | `Video/Character/Cutscene_buf/<官方名>.bk2`，实际是 **Bink 1 带透明通道** | 470×668，15 fps，约 19 帧，下边对齐，无声 | Claude 女枪 Buff 玩家实机确认；其他职业同格式，未逐一实机 |
| Buff 插图（静态） | 同上，一张图做成 19 帧不动的 Buff 视频 | 同上 | 离线处理和检查，未实机 |
| 觉醒切入动画 | `sprite_character_<职业>_effect_cutin.NPK` 里的 IMG 透明帧序列 | 三觉画布 1067×600；**帧数必须与原版 IMG 一致** | 离线回读通过，未实机 |
| 一觉插图 | `sprite_interface_skillcutscene.NPK` 里的 IMG，一般单帧（枪剑士两个转职 2 帧） | 415×339 | 离线回读 |
| 特写、技能演出 | 游戏没有直接对应的位置 | 只作展示或切入素材 | 展示用途 |

**一个 MP4 不是游戏补丁。** 视频要经过抠背景、透明通道、裁切、改帧率、对齐坐标、打包，才能进游戏。只能换图像，出现的时机、长度和触发方式由游戏原有技能决定，不能新增演出。官方 Buff 文件是加密的 Neople 视频流，不能读取原版内容，只能按文件名整体替换。大部分技能特效 IMG 是 DXT 压缩（V5），替换时改写成 V2 并保持帧数和坐标，见 [effects.md](effects.md)。

## 视频从哪来

按玩家现有的能力选，**不要求玩家开通某一家**：

| 方式 | 怎么做 |
|---|---|
| 网页或任何工具生成后放进收件箱（推荐，不绑定服务） | `dnfmodel media inbox <ID>` 建好文件夹，玩家把文件放进去后再运行一次 |
| 玩家已经有的视频或图片文件 | `dnfmodel video import <ID> <文件> --kind buff` |
| 本机 ComfyUI（只连 127.0.0.1） | `dnfmodel video provider --set comfyui --workflow <API格式工作流.json>`，工作流里的文本填 `{{prompt}}`、`{{image}}` |
| 任意命令行工具或其他 Skill | `dnfmodel video provider --set command --command "工具 --prompt {prompt} --image {image} --out {out}"`，付费的加 `--paid` |
| 当前 Agent 自带的视频或 MCP 能力 | 生成后存成文件，放进收件箱或 `video import` |
| 什么都没有 | 只出分镜、关键帧和提示词（`video plan`），玩家以后再做 |

**收件箱流程**（玩家自行生成后本地导入）：

```
dnfmodel video plan <ID> --kind buff        先出分镜和提示词，收件箱的说明里会带上提示词
dnfmodel media inbox <ID>                   第一次运行建好 design/<ID>/video/收件箱/buff、cutin、still、closeup 和说明
dnfmodel media inbox <ID> --kind buff       玩家放好文件后再运行：每个新文件导入一次，读不出来的列出原因
```

收件箱里的文件只复制、不移动不修改；同一个文件（按内容）不会重复导入。告诉玩家文件夹位置时用 `media inbox` 返回的路径。

**接入别的视频模型**（不绑定供应商）：命令模板或 ComfyUI 已经能接大多数本机工具。在 Python 里还可以 `video.register_adapter(名称, 函数, paid=True)` 注册一个新方式：函数收到提示词、参考图和输出路径，写出视频文件即可。注册为付费的方式自动走下面的收费检查、估价和费用记录。本工具没有内置任何云端视频服务。

## 收费检查

只要视频方式被标为付费（`video provider --paid` 或注册时 `paid=True`），`generate` 在发请求、启动进程之前都要先通过同一道检查：先说清时长和费用，玩家同意后加 `--confirm-paid`。需求记录里 `budget.paid=none` 时即使加了 `--confirm-paid` 也拒绝，玩家亲口改主意后才运行 `dnfmodel brief set <ID> budget.paid=ask`。估价用 `--estimate-usd <美元>`，或让玩家按服务商当前价格存单价：`dnfmodel media price video comfyui --usd-per-second <美元>`。`budget.paid=cap` 时已记录的估算加本次估算超过 `budget.cap_usd` 会拒绝；设了上限却没有估算也会在调用前拒绝，确实无法估价、玩家明确同意这一次不估价时才加 `--confirm-no-estimate`。取消付费标记用 `dnfmodel video provider --free`。成功和失败都记进 `costs.jsonl`，用 `dnfmodel media costs <ID>` 查看；失败的不计入合计。本地工具找不到、超时、退出码不为 0、写出的文件读不出画面，都只给一句原因，不登记到工程。这些用本机假 ComfyUI、计数命令和注册的替身方式测过，没有调用真实付费服务。

## 流程

```
dnfmodel video plan <ID> --kind buff
dnfmodel video generate <ID> --kind buff --prompt "<提示词>" --image <立绘.png> --provider comfyui --confirm-paid --estimate-usd 0.5
dnfmodel video import <ID> <文件> --kind cutin
dnfmodel video process <ID> <素材ID> --key magenta --start 0.5 --end 2.0 --frames 11 --fps 15 --size 470x668 --crop 400x600+10+20
dnfmodel media check <ID> <素材ID>
dnfmodel video review <ID> <素材ID> --ok --note "两只手各五指，脸和设定一致，没有文字"
dnfmodel video build <ID> <素材ID> --buff-name 06_gunner_F_buf_meca.bk2
dnfmodel video build <ID> <素材ID> --img-path sprite/character/gunner/effect/cutin/atgunner_mechanic_neo.img
dnfmodel video list <ID>
dnfmodel video official --class gunner_at
```

- `process` 抠背景（`--key` 可选 auto、green、magenta、black、white、luma、none，默认按四角颜色自动判断）、去溢色、按所有帧的并集裁切、按规格缩放和对齐、重采样帧率，生成透明帧序列和预览（WebP/GIF），预览会出现在工作台工程页。Buff 贴底边并缩放到顶满高度（上方留 2%），姿势太横时才按宽度缩小。其余参数都可省略。一张 PNG 做 `--kind buff` 就是静态 Buff 插图（19 帧相同）。
- **资源检查**：`process` 后自动检查，`dnfmodel media check <ID>` 可以再看全部素材。逐项给出“通过 / 注意 / 不通过 / 缺数据”：透明背景（全透明、带方形背景）、画布尺寸、帧数（一觉插图必须单帧；切入要到打包时按原版 IMG 核对，之前是“缺数据”）、Buff 帧率、放大倍数（原素材太小会发糊）、洋红或绿色残留、角色碰到画布边缘、Bink 编码器有没有。Buff 另查“顶满高度”（人物最高占画面高度 90% 以上）。“看图确认”要你逐帧看过手指、脸、肢体、服装、文字和构图后用 `video review` 记下，画面重新处理后要重看。缺数据不算通过。抠图前后都要看：头发边缘、半透明特效、和背景同色的衣服。
- 切入动画的帧数不对时，按提示用 `--frames <原版帧数>` 重新抽帧。
- Buff 编码需要 RAD Video Tools（玩家自行从 RAD 官网获取）。没有时 `build` 准备好帧序列和清单，状态为“等待编码器”。玩家装好后 `dnfmodel video provider --bink <radvideo64.exe>` 再 `build`。编码后会解码回读比对。
- 进度只按真实文件算：Buff 要有编码好的 `.bk2`，切入和插图要有打出来的 NPK，文件被删了就不算完成；打包后又重新 `process` 的，要重新 `build` 才算完成。只备好帧、还在等编码器的 Buff 显示“缺少条件”。
- 官方文件名用 `dnfmodel video official --class gunner_at` 查（以本机客户端为准），工作台“游戏资源”页也有列表。
- **目标先核对。** `build` 先查目标是不是本工程职业的原版文件：Buff 名要在本机 `Cutscene_buf` 里、并以本职业前缀开头（女枪 `06_`）；切入要在 `sprite/character/<职业>/effect/cutin/` 下且属于本性别一侧（`at` 开头的是 at 装备一侧）；一觉插图要用本职业的 `skillcutscene` 前缀（女枪 `atgunner_`、女鬼剑 `ghostf_`）。少数文件不按这个规律起名，所以先查 `dnfmodel extras` 的资料，资料里有的以资料为准，没有的再按上面判断。原版一个文件里有几张插画、新素材只有 1 帧时，其余帧自动放客户端原图；资料里没写放哪一帧的，要加 `--slot-frame`。客户端里没有、别的职业的、没有客户端无法核对的目标都直接拒绝，提示里写明本工程是哪个职业。玩家明确要改别的职业的文件时才加 `--custom-path`：结果记为 `target_verified: false` 并列出原因，**不算这个模块完成**，不要说成“已替换”。Buff 名只能是文件名本身，不能带目录。
- 导入和生成的素材各存一份新文件（同一秒连续导入会自动加序号），不会覆盖工程里已有的素材，也不改动玩家的原文件。素材编号不会重复使用。每个工程的素材、打包结果和撤销记录只在自己的目录里。

## 替换和撤销

一个游戏目标同一时间只有一个替换：用新素材给同一个目标打包时，旧素材的打包结果收进它自己目录下的 `old/`（不删除，导出时不再带上）；同一素材重新打包也会先收起上一次的结果。

```
dnfmodel media undo <ID> sprite/interface/skillcutscene/atgunner_ranger.img    这个目标换回上一次的替换（没有就是游戏原版）
dnfmodel media undo <ID> still_02                                             撤销这个素材最近一次打包或移除
dnfmodel media undo <ID> --video                                              撤销最近一次演出打包或移除
dnfmodel media remove <ID> still_02                                           导错了的素材移出工程（文件保留，可撤销）
dnfmodel media history <ID>
```

## 说清楚

**验证到哪一步（2026-12，本机客户端，只读）：** 从命令行用带空格的中文文件名导入 Buff、切入（MP4）和插图（PNG）三种素材，再 process 和 build。Buff 19 帧 470×668 用 RAD Video Tools 编码并解码回读通过；女格斗家工程的 `grappler_neo.img` 切入 11 帧、`fighter_grap.img` 一觉插图 1 帧打包回读像素一致。不存在的 Buff 名、别的职业的 Buff、插图、切入被拒绝，`--custom-path` 的结果不计入完成，替换和撤销、收件箱、资源检查，都用测试目录里的假客户端和程序生成的色块验证，不是角色美术，也没有实机测试或 ComfyUI 真机联调。

mock 视频是测试用的彩色动画，不能说成生成结果。“已打包、离线回读通过”和“玩家在游戏里看过”是两回事；安装前请玩家备份原文件。
