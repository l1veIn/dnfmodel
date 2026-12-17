# Buff、觉醒插图、觉醒动画和演出

**只有玩家选了这些模块才读这一页。** 先问玩家已有什么视频能力，不预设任何一家服务。

## 游戏里能换什么（技术边界）

| 内容 | 游戏里的形式 | 尺寸和要求 | 已验证程度 |
|---|---|---|---|
| Buff 立绘动画 | `Video/Character/Cutscene_buf/<官方名>.bk2`，实际是 **Bink 1 带透明通道** | 470×668，15 fps，约 19 帧，下边对齐，无声 | Claude 女枪 Buff 玩家实机确认；其他职业同格式，未逐一实机 |
| 觉醒切入动画 | `sprite_character_<职业>_effect_cutin.NPK` 里的 IMG 透明帧序列 | 三觉画布 1067×600；**帧数必须与原版 IMG 一致** | 离线回读通过，未实机 |
| 一觉插图 | `sprite_interface_skillcutscene.NPK` 里的单帧 IMG | 415×339 | 离线回读 |
| 特写、技能演出 | 游戏没有直接对应的位置 | 只作展示或切入素材 | 展示用途 |

**一个 MP4 不是游戏补丁。** 视频要经过抠背景、透明通道、裁切、改帧率、对齐坐标、打包，才能进游戏。只能换图像，出现的时机、长度和触发方式由游戏原有技能决定，不能新增演出。官方 Buff 文件是加密的 Neople 视频流，不能读取原版内容，只能按文件名整体替换。大部分技能特效 IMG 是 DXT 压缩（V5），替换时改写成 V2 并保持帧数和坐标，见 [effects.md](effects.md)。

## 视频从哪来

按玩家现有的能力选，**不要求玩家开通某一家**：

| 方式 | 配置 |
|---|---|
| 玩家自己的视频文件（任何工具做的） | `dnfmodel video import <ID> 文件 --kind buff` |
| 本机 ComfyUI（只连 127.0.0.1） | `dnfmodel video provider --set comfyui --workflow <API格式工作流.json>`，工作流里的文本填 `{{prompt}}`、`{{image}}` |
| 任意命令行工具或其他 Skill | `dnfmodel video provider --set command --command "工具 --prompt {prompt} --image {image} --out {out}"`，付费的加 `--paid` |
| 网页生成后手动导入 | 给玩家提示词和参考图，玩家下载后 `video import` |
| 当前 Agent 自带的视频或 MCP 能力 | 生成后存成文件再 `video import` |
| 什么都没有 | 只出分镜、关键帧和提示词（下面的 plan），玩家以后再做 |

**收费检查是统一的。** 只要视频方式被标为 `--paid`（命令行工具、ComfyUI 或以后加的任何方式），`generate` 在发请求、启动进程之前都要先通过同一道检查：先说清时长和费用，玩家同意后加 `--confirm-paid`（可加 `--estimate-usd <美元>` 记录估算）。需求记录里 `budget.paid=none` 时即使加了 `--confirm-paid` 也拒绝，玩家亲口改主意后才运行 `dnfmodel brief set <ID> budget.paid=ask`。`budget.paid=cap` 时已记录的估算加本次估算超过 `budget.cap_usd` 会拒绝；设了上限却没给 `--estimate-usd` 也会在调用前拒绝，先按服务商价格估算告诉玩家。确实无法估价、玩家明确同意这一次不估价时才加 `--confirm-no-estimate`（结果里注明未核对上限，`budget.paid=none` 时照样拒绝）。取消付费标记用 `dnfmodel video provider --free`。这些用本机假 ComfyUI 和计数命令测过，没有调用真实付费服务。

## 流程

```
dnfmodel video plan <ID> --kind buff            分镜、关键帧说明、提示词（洋红纯色背景便于抠图）
dnfmodel video generate <ID> --kind buff --prompt "..." --image 立绘.png [--provider comfyui] [--confirm-paid]
dnfmodel video import <ID> 文件 --kind cutin
dnfmodel video process <ID> <素材ID> [--key auto|green|magenta|black|white|luma|none] [--start 秒 --end 秒] [--frames N] [--fps N] [--size 宽x高] [--crop 宽x高+X+Y]
dnfmodel video build <ID> <素材ID> --buff-name 06_gunner_F_buf_meca.bk2
dnfmodel video build <ID> <素材ID> --img-path sprite/character/gunner/effect/cutin/atgunner_mechanic_neo.img
dnfmodel video list <ID>
```

- `process` 抠背景（默认按四角颜色自动判断）、去溢色、按所有帧的并集裁切、按规格缩放和对齐、重采样帧率，生成透明帧序列和预览（WebP/GIF），预览会出现在工作台工程页。抠图前后都要看：头发边缘、半透明特效、和背景同色的衣服。
- 切入动画的帧数不对时，按提示用 `--frames <原版帧数>` 重新抽帧。
- Buff 编码需要 RAD Video Tools（玩家自行从 RAD 官网获取）。没有时 `build` 准备好帧序列和清单，状态为“等待编码器”。玩家装好后 `dnfmodel video provider --bink <radvideo64.exe>` 再 `build`。编码后会解码回读比对。
- 进度只按真实文件算：Buff 要有编码好的 `.bk2`，切入和插图要有打出来的 NPK，文件被删了就不算完成。只备好帧、还在等编码器的 Buff 显示“缺少条件”。
- 官方文件名用 `dnfmodel video official --class gunner_at` 查（以本机客户端为准），工作台“游戏资源”页也有列表。
- **目标先核对。** `build` 先查目标是不是本工程职业的原版文件：Buff 名要在本机 `Cutscene_buf` 里、并以本职业前缀开头（女枪 `06_`）；切入要在 `sprite/character/<职业>/effect/cutin/` 下且属于本性别一侧（`at` 开头的是 at 装备一侧）；一觉插图要用本职业的 `skillcutscene` 前缀（女枪 `atgunner_`、女鬼剑 `ghostf_`）。客户端里没有、别的职业的、没有客户端无法核对的目标都直接拒绝，提示里写明本工程是哪个职业。玩家明确要改别的职业的文件时才加 `--custom-path`：结果记为 `target_verified: false` 并列出原因，**不算这个模块完成**，不要说成“已替换”。Buff 名只能是文件名本身，不能带目录。
- 导入和生成的素材各存一份新文件（同一秒连续导入会自动加序号），不会覆盖工程里已有的素材，也不改动玩家的原文件。

## 说清楚

**验证到哪一步（2026-12，本机客户端，只读）：** 从命令行用带空格的中文文件名导入 Buff、切入（MP4）和插图（PNG）三种素材，再 process 和 build。Buff 19 帧 470×668 用 RAD Video Tools 编码并解码回读通过；女格斗家工程的 `grappler_neo.img` 切入 11 帧、`fighter_grap.img` 一觉插图 1 帧打包回读像素一致。不存在的 Buff 名、别的职业的 Buff、插图、切入被拒绝，以及 `--custom-path` 的结果不计入完成，用测试目录里的假客户端验证。测试素材是程序生成的色块，不是角色美术，也没有实机测试或 ComfyUI 真机联调。

mock 视频是测试用的彩色动画，不能说成生成结果。“已打包、离线回读通过”和“玩家在游戏里看过”是两回事；安装前请玩家备份原文件。
