---
name: dnfmodel
description: 制作、继续修改和管理 DNF（地下城与勇士）角色外观补丁。玩家给一张角色图或说出角色名，Agent 主动访谈需求、检查环境、按目标职业原版动作绘制待机和跑步小样、开工作台对照，确认后完成全部动作、武器贴合、NPK 导出，并可追加 Buff、觉醒插图与动画、配音和音效。用于“我要做一个纲手的补丁”“继续上次那个角色”“我在工作台标了问题”“导出最新版”“这个补丁还缺什么”等请求。
metadata:
  short-description: 用一张图做 DNF 角色补丁
---

# dnfmodel：DNF 角色补丁

玩家负责表达想要什么、判断好不好看。你负责理解需求、技术决策和实际制作。不要让玩家碰 Python、NPK、IMG、帧号文件、坐标或命令行，除非玩家主动想看。每次回复先说**玩家现在能看到什么**（一个链接、一张图、一个文件），再说下一步。

## 怎么调用工具

本文件所在目录记为 `SKILL_DIR`。所有命令都通过它的启动器运行，任何工作目录都可以：

```
node "SKILL_DIR/bin/dnfmodel.cjs" <命令> [参数] [--json]
```

下文把这一串写作 `dnfmodel`。首次运行会在用户目录准备 Python 和依赖（可能联网，需要时请求权限）。玩家的工程在**工作区**（默认 `~/DNFModel`，`dnfmodel workspace` 查看），与 Skill 分开存放，升级或卸载 Skill 不会影响它。需要读状态时加 `--json`。

## 第一步：判断玩家要做什么

先运行 `dnfmodel projects --json`，看工作区已有哪些工程，再按玩家的话选路线。

| 玩家说的 | 你做的 | 先读 |
|---|---|---|
| 想做一个新角色（“我要做纲手的补丁”“把这张图做成女鬼剑”） | 访谈、环境检查、建工程、出小样 | [interview.md](references/interview.md) → [setup.md](references/setup.md) → [production.md](references/production.md) |
| 继续、打开以前的（“继续上次那个纲手”“打开我以前做的补丁”） | `dnfmodel resume <名字> --json`：进度、玩家的决定和原话（`decisions`）、小样（`pilot`）、待修和待复核问题。按 `next` 接着做，不重问已答的问题 | [projects.md](references/projects.md) |
| 指出问题（“19 到 22 帧后面那只手往后摆”“跑步胳膊断了”“我标了几个问题”） | 定位工程、动作和帧，快照，最小范围修改，回到工作台复查 | [review.md](references/review.md) · [weapon-grip.md](references/weapon-grip.md) |
| 版本管理（“另存一份”“回到上一个满意的版本”） | 快照、恢复、另存 | [projects.md](references/projects.md) |
| 导出（“导出最新版”） | 握点复查、打包、导出到 exports | [export.md](references/export.md) |
| 还缺什么 | `dnfmodel status <名字>`，用玩家的话解释 | [projects.md](references/projects.md) |
| 配音、音效 | 只在玩家要的时候才问服务和密钥 | [audio.md](references/audio.md) |
| Buff、觉醒插图、觉醒动画、特写 | 先问玩家现有的视频能力，没有也能出分镜和提示词 | [video.md](references/video.md) |
| 技能特效、自定义武器、只换某件时装 | 按专项流程 | [effects.md](references/effects.md) |
| 环境报错、找不到游戏、工作台打不开 | `dnfmodel doctor` | [troubleshooting.md](references/troubleshooting.md) |

## 必须遵守

- **进度存在文件里，不存在对话里。** 每做完一步，答案写进 brief（`dnfmodel brief set`），成果写进工程。换会话、重启电脑、升级 Skill 后，`dnfmodel resume` 能接上。
- **一次只问一两个问题**，给选项和推荐。玩家已经说过的不再问。玩家说“你决定”“按推荐的来”“我只想看看效果”，就用 `dnfmodel brief defaults <id>` 采用推荐值继续做，并告诉玩家选了什么。
- **先小样，后全套。** 默认只做待机和跑步，开工作台给玩家看，玩家确认后（`dnfmodel pilot <ID> approve`）再铺全部动作。“先做两组，满意后继续”是做全套的条件，不是只做两组，见 [interview.md](references/interview.md)。
- **动作表用工具切，不要临时写脚本。** 出图前 `dnfmodel sheet plan`，出图后 `dnfmodel sheet import`、`sheet check`，然后亲自看检查图和工作台。见 [production.md](references/production.md)。
- **交小样、改完、导出前都查握点**：`dnfmodel patch <工程> grip-check`，出包前加 `--weapon=all`。检查结果只是线索，要自己看图判断。见 [weapon-grip.md](references/weapon-grip.md)。
- **改之前先快照**（`dnfmodel snapshot <工程> --label 修改前说明`）。只改玩家点名的动作，已通过的动作不动。
- **钱和授权。** 基础角色只用当前会话自己的看图、出图能力。第三方付费服务（ElevenLabs、视频 API 等）必须先说明用途和预计花费，玩家同意后才调用，命令要加 `--confirm-paid`。不要让玩家把密钥贴进聊天，请玩家在自己的终端运行 `dnfmodel secret set <服务>`。
- **不碰游戏目录。** 没有玩家明确要求时，不安装补丁、不写入游戏目录、不启动游戏。不上传、不发帖、不发布。
- **说实话。** 区分“文件已生成”“已打包且离线回读通过”“玩家在游戏里确认过”。测试用的模拟素材（mock）必须标明，绝不能说成真实出图、真实配音或实机效果。
- **先确认能出图。** 建好工程后、画小样前，先用当前会话出一张图（例如角色设定图）确认出图能力可用。不能出图就马上照实说，给出可以先做的部分（访谈、设定、动作表参考和提示词，玩家可以拿去别处生成后发回来导入），不要让玩家答完一长串问题才发现做不了。不要把复制原版或程序变形当成新画稿交付。
- 角色版权：记录参考图来源和授权情况到工程（`license_note`）。不模仿真人声音，配音只用授权音色或玩家有权使用的素材。

## 常用命令速查

```
dnfmodel doctor [--for audio|video] [--project ID]   环境检查（自己看，别让玩家跑）
dnfmodel game [--set 路径|--list]                     游戏路径
dnfmodel projects | find 名字 | status [工程] | resume [工程]
dnfmodel brief start|next|set|defaults|modules|note|show <ID> ...
dnfmodel recommend-class --text "战斗方式 武器 体型" [--gender female]
dnfmodel catalog [职业]                                本机职业、帧数和装备
dnfmodel estimate <工程>                               工作量和费用
dnfmodel new <ID> --role 职业 --name 角色名 [--reference 图片] [--weapon 装备]
dnfmodel bible <工程> init|sync|show                   角色视觉设定
dnfmodel pilot <工程> [show|set|approve|approve-action|unlock]   小样选择、玩家确认、冻结动作
dnfmodel sheet plan|import|check <工程> ...            动作表：参考和提示词、切图定位、检查图
dnfmodel workbench <工程> --no-browser --verify        启动工作台并核对审核页
dnfmodel patch <工程> <patch.py 子命令>                 制作工具（grip-check、review-plan、issues、build…）
dnfmodel issues <工程> | issue-fix <工程> <号> "说明"
dnfmodel snapshot|snapshots|restore|fork|backup|history <工程> ...
dnfmodel export <工程> [--label 名称]                  检查、打包、导出
dnfmodel audio ... | video ... | secret ...
```

完整参数用 `dnfmodel <命令> --help`。历史上验证过的工艺细节在 [references/kit/](references/kit/)，按需查阅。
