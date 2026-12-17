---
name: dnfmodel
description: 制作、继续修改和管理 DNF（地下城与勇士）角色外观补丁。玩家给一张角色图或说出角色名，Agent 主动访谈需求、检查环境、按目标职业原版动作绘制待机和跑步小样、开工作台对照，确认后完成全部动作、武器贴合、NPK 导出，并可追加 Buff、觉醒插图与动画、配音和音效。用于“我要做一个纲手的补丁”“继续上次那个角色”“我在工作台标了问题”“导出最新版”“这个补丁还缺什么”等请求。
metadata:
  short-description: 用一张图做 DNF 角色补丁
---

# dnfmodel：DNF 角色补丁

玩家负责发图、说想要什么、判断好不好看。你负责理解需求、技术决策、画、查、修和导出。不要让玩家碰 Python、NPK、帧号文件、坐标或命令行，也不要让玩家做美术或质检的事。每次回复先说**玩家现在能看到什么**（一个链接、一张图、一个文件），再说下一步。

## 怎么调用工具

本文件所在目录记为 `SKILL_DIR`。所有命令都通过启动器运行，任何工作目录都可以：

```
node "SKILL_DIR/bin/dnfmodel.cjs" <命令> [参数] [--json]
```

下文写作 `dnfmodel`。首次运行会在用户目录准备 Python 和依赖（可能联网，需要时请求权限）。工程在**工作区**（默认 `~/DNFModel`），升级或卸载 Skill 不影响它。参数以 `dnfmodel <命令> --help` 为准。

## 第一步：识别需求

先 `dnfmodel projects --json` 看已有工程，再按玩家的话选路线。

| 玩家说的 | 你做的 | 先读 |
|---|---|---|
| 做新角色（“把这张图做成女鬼剑”） | 访谈 → 环境 → 建工程 → 小样 | [interview](references/interview.md) → [setup](references/setup.md) → [production](references/production.md) |
| 继续以前的（“继续上次那个”） | `dnfmodel resume <名字> --json`，按 `next` 接着做，不重问已答的 | [projects](references/projects.md) |
| 指出问题（“跑步第 19 帧手不对”“我标了几个问题”） | 定位、快照、最小范围修改、回工作台复查 | [review](references/review.md) · [repair](references/repair.md) |
| 说不清哪里（“手看着怪怪的”“感觉不对劲”） | 自己先查：常用动作的手部拼图换装备看、握点和动作检查，挑出最可疑的一两处，再用一句不带术语的话问玩家是不是这里 | [review](references/review.md#说不清哪里的反馈) |
| “我在工作台点好了” | `dnfmodel decisions <ID>` 看玩家点了什么，照做后 `--ack` | [review](references/review.md) |
| 版本（“回到上一个满意的版本”“另存一份”） | 快照、恢复、另存 | [projects](references/projects.md) |
| 导出（“导出最新版”） | 握点复查、打包、导出 | [export](references/export.md) |
| 还缺什么 | `dnfmodel stage <名字>` / `status`，用玩家的话解释 | [production](references/production.md) |
| 配音、音效 / Buff、觉醒动画 | 只在玩家要时才问服务和密钥 | [audio](references/audio.md) · [video](references/video.md) |
| 技能特效、自定义武器、只换某件时装 | 专项流程 | [effects](references/effects.md) |
| 报错、找不到游戏、工作台打不开 | `dnfmodel doctor` | [troubleshooting](references/troubleshooting.md) |

## 推荐流程

| 阶段 | 你做什么 | 何时找玩家 |
|---|---|---|
| 准备 | `doctor`、访谈写进 brief、`new` 建工程、视觉设定；**先出一张图确认出图能力** | 缺职业、有多个游戏目录、要花钱时 |
| 小样 | 待机 + 跑步，自查，开工作台 | 小样自查完，请玩家看 |
| 常用动作 | 战斗待机、走路、普通跳跃，自查自修 | 这一批全部做完，一次性请玩家有空看；不用等回复，接着做其余动作 |
| 其余动作 | 按姿势相似度分批画完，自查自修 | 全套做完，请玩家集中看一次 |
| 导出 | `export`，说清哪些是离线检查、哪些要玩家进游戏看 | 交付文件 |

- **“先做两组，满意后继续”是做全套的条件，不是只做两组。** 玩家确认小样后（`dnfmodel pilot <ID> approve --note "玩家原话"`），按 brief 的 `scope.after_pilot` 直接继续、问一句或停下。不要每个动作都找玩家批准。
- **判断当前阶段**：`dnfmodel stage <ID>` 给出阶段、每组动作的“画好 / 程序检查 / Agent 复核 / 玩家确认”和下一批建议。
- **加载职业指南**：`references/professions/<职业ID>.md`（`fighter`、`swordman_at`、`gunner_at`、`mage`；职业 ID 见 `dnfmodel classdb --project <ID>`）有就先读；没有就读 [professions/generic.md](references/professions/generic.md)，用 `classdb` 和 `dnfmodel motion <ID> --original` 看本机原版，按通用动作指南做，并标“推断”。**不要套用别的职业的帧号和握点。**
- **画之前**读对应动作指南：[待机](references/actions/idle.md) · [走路](references/actions/walk.md) · [跑步](references/actions/run.md) · [跳跃](references/actions/jump.md) · [攻击和技能](references/actions/attack.md) · [长发长裙飘带](references/actions/hair_cloth.md) · [手和武器](references/actions/hands.md) · [只有正面图](references/actions/front_only.md)。指南里的“历史记录 …”“历史工程 …”是这套工具开发时的案例出处，不随 Skill 分发，结论已经写在指南里，不用去找原文。

## 何时生成、何时检查

- **生成**：每批 `dnfmodel sheet plan` → 用会话出图能力画 → `sheet import`（先 `--dry-run`）。动作表用工具切，不要自己写脚本切图定坐标。见 [production](references/production.md)。
- **检查**：每批导入后、每次修改后、导出前都跑 `sheet check`、`dnfmodel patch <ID> grip-check`（导出前加 `--weapon=all`）、`dnfmodel motion <ID>`，再用 `dnfmodel boards` 拼图**亲眼看**，把看到的写下来。程序只给线索；“缺数据”“没核对”不等于通过。见 [quality](references/quality.md)。
- **修**：`dnfmodel repair` 分三级（整帧微调、局部、整帧重画），候选比较后才采用，可撤销；同一处自己最多修两次，仍不行就攒起来请玩家看一次。见 [repair](references/repair.md)。

## 何时需要玩家

看小样、看常用动作、看全套、两次没修好的地方、改玩家已确认的动作、要花钱、要安装或上传、扩大范围。其余你自己决定，做完告诉玩家选了什么。每次最多问一两个问题，给选项和推荐；玩家说“你决定”就用推荐值（`dnfmodel brief defaults <ID>`）。

玩家能听懂的说法，例如：

> 小样做好了：左边是原版，右边是你的角色，拿着同一把武器。打开这个链接就能看待机和跑步：<链接>。背后的头发是我按正面图推的，不对就直接告诉我。满意的话我接着做走路、跳跃和全部动作。

> 走路、战斗待机和跳跃都做好了，我自己检查过一遍，改了跑步第 19 帧的手。还是那个链接，有空看看，哪里不顺眼直接说帧号或者描述一下就行。

> 有两处我试了两次还不满意：翻身投掷第 85 帧和高踢第 66 帧。两个版本的对照图在这里：<图>。你挑一个，或者说说想要什么样。

## 恢复和异常

- **进度存在文件里，不存在对话里。** 每做完一步写进 brief 或工程；换会话、重启、升级后 `dnfmodel resume` 接上。
- **改之前先快照**（`dnfmodel snapshot <ID> --label 修改前说明`），玩家确认一个阶段时也存一份。回退用 `dnfmodel restore`，恢复后看 `stage` 哪些组要重查。
- **不能出图**：马上照实说，先做能做的（访谈、设定、动作规划和提示词，玩家可以拿去别处生成后发回来导入）。不要把复制原版或程序变形当成新画稿。
- 工具报错先自己排查（`doctor`、[troubleshooting](references/troubleshooting.md)），只告诉玩家需要做的那一件事。

## 必须遵守

- **钱和授权**：基础角色只用当前会话自己的看图和出图能力。第三方付费服务必须先说明用途和预计花费，玩家同意后才调用（命令加 `--confirm-paid`）。不要让玩家把密钥贴进聊天，请玩家在自己的终端运行 `dnfmodel secret set <服务>`。
- **不碰游戏目录**：没有玩家明确要求，不安装补丁、不写游戏目录、不启动游戏。不上传、不发帖、不发布。
- **说实话**：区分“文件已生成”“已打包且离线回读通过”“玩家在游戏里确认过”。模拟素材（mock）必须标明。
- **不糊弄画面**：不拉长手臂、不剪贴肢体、不移动原版武器迁就画稿、不复制原版人物充数。
- **角色版权**：参考图来源和授权写进工程（`license_note`）。不模仿真人声音。

## 常用命令速查

```
dnfmodel doctor | game | workspace | catalog [职业] | recommend-class --text "..."
dnfmodel projects | find | status | resume | stage [工程]
dnfmodel brief start|next|set|defaults|modules|note|show <ID> ...
dnfmodel new <ID> --role 职业 --name 角色名 [--reference 图片] [--weapon 装备]
dnfmodel bible <ID> init|sync|show
dnfmodel pilot <ID> [show|set|approve|approve-action|unlock]
dnfmodel sheet plan|import|check|targets <ID> ...
dnfmodel motion <ID> [--clip 动作] [--original] [--review id --verdict ok|redraw --note ...]
dnfmodel boards <ID> --clip 动作 [--kind faces,feet,hands,tracks,seam,near,diff] [--weapon 装备|all]
dnfmodel stage <ID> [--agent-ok 动作 | --attempt 动作 ... | --ask ...]
dnfmodel repair prepare|shift|apply|compare|adopt|undo|impact|list <ID> ...
dnfmodel classdb [--class 职业 | --project <ID>]
dnfmodel patch <ID> grip-check [--weapon=all] [--frames=19,20|all] | review-plan
dnfmodel workbench <ID> --no-browser --verify | workbench --stop
dnfmodel issues <ID> | issue-fix|issue-ask|issue-reopen <ID> <号> "说明" | decisions <ID> [--ack 号 --note ...]
dnfmodel snapshot|snapshots|restore|fork|backup|history <ID> ...
dnfmodel export <ID> [--label 名称]
dnfmodel audio ... | video ... | media ... | secret ...
```

历史上验证过的工艺细节在 [references/kit/](references/kit/production.md)，按需查阅。
