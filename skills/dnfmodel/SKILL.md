---
name: dnfmodel
version: 0.7.0
description: 制作、修改和管理 DNF（地下城与勇士）角色外观及技能特效补丁。整身角色统一走 H3 新工艺（12GB+ N卡本机免费运行，或使用布丁云免下载云端渲染），并支持无独显 CPU 技能特效换色、录像切动作、控片制作、语音包、Buff、觉醒与离线回读验包。
metadata:
  short-description: 制作 DNF 角色补丁和技能特效（H3 本机 / 布丁云 + CPU 专项）
---

# dnfmodel：DNF 角色补丁

玩家负责发图、说想要什么、判断好不好看。你负责其余一切：环境检查、分流决策、定妆、录动作、检查、返修、导出。**不要让玩家碰目录、脚本、JSON、帧文件序号或握点坐标**，也不要让玩家做美术或质检。每次回复先说**玩家现在能看到什么**（一张图、一个链接、一个文件），再说下一步。

## 怎么调用工具

本文件所在目录记为 `SKILL_DIR`。所有命令都通过启动器运行，任何工作目录都可以：

```
node "SKILL_DIR/bin/dnfmodel.cjs" <命令> [参数] [--json]
```

下文写作 `dnfmodel`。参数以 `dnfmodel <命令> --help` 为准，H3 新工艺看 `dnfmodel h3 帮助`。**画图、看图、查帧、小修都有现成命令，别自己写 py。** 工程和数据都在 Skill 外面，升级或卸载不影响。

## 先按玩家想改的内容选入口

- **只问技能、换个颜色、只做特效（免费 CPU）**。不要求先做人物，不需要独显。想先浏览时用 `fx atlas --json`，交给玩家返回的离线图鉴。已选好时用 `fx plan 职业 转职 技能 --brief --json` 查范围，按[技能特效](references/effects.md)做 CPU 预览与验包。查 Buff、觉醒、语音和不确定的技能名时用 `extras`。
- **技能动作、连续出招或全套录制规划（免费 CPU）**。有本机录像时先读[按录像切动作](references/replay.md)。用 `replay plan 职业 技能 --json` 查实际帧序、回摆和缺口，按需出一段原速对照与模型控片。全套先查 `replay index 职业 --json` 分配不重复的目标帧位，保护已录、在途和待审段。
- **走跑、已签收动作、没有录像或分身冲突（免费 CPU）**。用 `control 职业 --json` 查原手标分段，按[独立控制片](references/portable-control.md)准备参考。不得将自动段号直接写入旧队列。参考片不能当作新角色回片。
- **dsh、文字模型或低配置电脑**。先读[轻量入口](references/dsh.md)。无客户端也可离线查询。没有视觉能力时把对照页交给能看图的人或模型，保留待审状态。云端上传、查价与付费按本次授权分别处理。
- **整身新角色**。统一走下文「先选工艺 → H3 新工艺（本机 / 布丁云）」。已有历史工程按原工艺续做。

## 收到图就开工

参考图和职业都给了（例如“我想把女格斗家改成这个角色”）就**直接开始，不访谈**，不重问玩家说过的。只缺职业时问一句；有多个游戏目录时让玩家选一个。一张正面图就够。

默认值（玩家没说就用，做完一句话告诉玩家）：整身替换，产出 NPK 和左原版、右新版的对比 GIF；人物空手画，武器和其他图层由游戏照常叠加；贴近 DNF 原版像素风。

- 走 **本地 H3（`h3_local`）** 时：第一次使用需要下载约 37GB 并接受模型许可，**必须由玩家本人同意**。
- 走 **布丁云（`h3_cloud`）** 时：必须先通过布丁 MCP `pudding_cloud` 查询玩家**布丁点余额**和**试录 2 段 / 全套预估点数**，把价格与余额透明告知玩家，**必须由玩家本人确认**后再消耗点数。

做本体期间，玩家没提就**不要提** ElevenLabs、Buff、觉醒、配音、音效，也不主动堆砌模型技术细节。本体交付后再按[额外内容](#额外内容)问一次。

## 先选工艺（必跑，严禁静默退回旧工艺）

多人合集、批量返修或要求提速时，先读[多人并行制作](references/parallel.md)和[录前预检](references/capture-preflight.md)。调度者独占当期预算和版本登记。每款先按实际职业验定妆和试录，玩家明确委托代审时按授权执行。回片即 `picks scan`，子代理并行领不同动作，先择时再看[实叠装备和身份](references/lane-review.md)。

做整身新角色前先运行一次：

```
dnfmodel craft --role <职业> --name <角色名> --json
```

严格按返回的 `route` 分流（详见 [references/video-craft.md](references/video-craft.md)）：

| `route` | 条件 | 你做的 |
|---|---|---|
| **`h3_local`** | Windows + NVIDIA ≥ 12GB 显存 + ≥ 32GB 内存 | 告诉玩家：本机显卡可以免费运行本地 H3（首次需下载约 37GB 模型），也可以选择【布丁云】免下载更快渲染。`trial` 为真时说明该配置未实测、先试录一段。 |
| **`h3_cloud`** | 显存 < 12GB（如 RTX 4060 8GB）/ 无 N 卡 / Mac / Linux / 内存 < 32GB | **绝不自动改走旧逐帧工艺！** 立即先调用布丁 MCP 的 `pudding_cloud` 查玩家的**布丁点余额**和**试录 2 段 / 全套预估点数**，清晰告知玩家费用与余额，**等玩家确认后再扣费渲染**。同时可顺带告知：若只想做特效换色、语音包、Buff/觉醒或控片参考，本机 CPU 即可免费做。 |
| **`resume_legacy`** | 工作区已有同名历史工程 | 续做原有工程，不强行切换。`ambiguous` 为真时先问玩家接哪一份。 |

- `fixes` 是能修好的本地问题（驱动旧、虚拟内存或硬盘空间不足），照 `fix` 用人话告诉玩家。
- **绝不自动分流到逐帧旧工艺**。只有当玩家了解布丁云方案后，仍主动明确点名要求旧逐帧画法时，才简短说明逐帧旧工艺已从轻量工艺包退役（耗时多轮且无内置逐帧工作台），尊重玩家选择，不强推。

**定妆规范**：一次给一组（默认 4 张），**玩家自己挑，你不代选**；都不喜欢就把玩家的话写进清单，再抽一组。选中正面后才画背面。填清单前必须读[DNF 画风](references/dnf-style.md)（浅色衣服再读[浅色角色](references/pale-characters.md)）。你自己能出图就加 `--只写提示词` 自己画；不能时说明会调用玩家本机 Codex 额度（每张约 3 万 token）。

## H3 新工艺（主路径）

### 路线 A：布丁云端 H3（`route == "h3_cloud"`，或玩家选择免下载云端加速）

1. 先调用布丁 MCP `pudding_cloud` 查询玩家当前**布丁点余额**与目标职业的**试录 2 段 / 全套预估点数**。
2. 向玩家清晰展示：本机硬件原因（一句话）或云端提速优势 + 当前余额 + 试录 2 段与全套预估点数。**停：玩家明确同意消耗点数后才发起云端渲染**。
3. 准备定妆（正面 4 选 1 → 背面），用 `dnfmodel capture pair` 检查正背比例与像素格宽。
4. 先用布丁云**试录 2 段**（走路 + 一个大动作）。**停：把试录动图发给玩家确认效果**。
5. 玩家认可后，经确认再跑剩余全套，逐段看图选片、核对握点与前景遮挡，离线打包 NPK 与左原版/右新版对比 GIF。**停：玩家验收**。

### 路线 B：本机免费 H3（`route == "h3_local"`）

以下命令前都加 `dnfmodel h3`（完整说明见 [references/video-craft.md](references/video-craft.md)）：

1. `needs_consent` 为真时：先跑 `安装`（只演练，不下载）。把下载体积（约 37GB）、存放位置、预计耗时和许可要点（美国、欧盟、英国、韩国不在授权范围）讲给玩家。**停：必须由玩家本人同意后**才跑 `安装 --同意 --后台`，用 `安装 --进度` 看进度。装好第一步即可先画定妆，全部装完跑一次 `检查`。
2. `新建 我的角色 --职业 女格斗家 --英文 my_role`，`定妆画布 我的角色 --参考 图.png`，照图填好 `清单.json`，`定妆出图 我的角色`（自己画加 `--只写提示词`）。**停：`候选总图.png` 给玩家挑**，再抽加 `--再抽`。
3. `选定妆 我的角色 2`，`定妆背面 我的角色`（自己画也加 `--只写提示词`），填 `描述.json`，`准备 我的角色`，看控制图。
4. `录制 我的角色 03 10 --后台`（换职业按 `准备` 的输出选段），`进度`，`落格 我的角色`，`试录 我的角色 03:20261222 10:20261222`。**停：给玩家看试录动图**。
5. `录制 我的角色 --全部 --后台`，可 `暂停`、`继续 --后台`。`落格 我的角色` 把录好的都落下来，看图后逐段登记（如 `选用 我的角色 03 10`），每段最多 3 个种子。
6. `合成 我的角色`，`查帧 我的角色`，用 `看` 放大脸、手、腿，小修写进 `修补.json` 再合成。`审图 我的角色` 后每张亲眼看过，才 `看过 我的角色 总图 脸 武器`。
7. `握点 我的角色 --weapon all`，`握点 我的角色 --前景`，`打包 我的角色`，`GIF 我的角色`，`预览 我的角色`。**停：玩家验收**，再 `冻结 我的角色`。

查看进度用 `dnfmodel h3 进度`。

## 额外内容（CPU 即可制作）

多人语音、Buff、觉醒或上架交接先看[离线交接](references/release-check.md)。本期未获发布授权时仅在独立目录做回读。语音按真实目标格式和触发组核查。演出另核网站预览时长及原图层时轴。

玩家提供现成语音、要求补齐配音或检查随机技能时，先读[按事件制作与复查角色语音包](references/audio-coverage.md)。按职业核实原包，用 `audio batch` 制作和 `audio coverage` 对账。已有录音直接使用，不需要额外语音服务。

角色本体之外的定制都叫**额外内容**：技能特效、Buff 动画、三觉变身演出、二觉横幅、一觉插画、定制配音。

- **默认先交付本体**，再问一次玩家要不要继续做、先做哪几样。玩家说不要就到此为止。
- 做之前用 `dnfmodel extras <职业> <转职>` 查文件在哪、多少帧，用 `--check` 和本机客户端核对。不要自己解包去找。
- 做法、打包规则和坑见 [extra-content](references/extra-content.md)。
- 武器、像素头、光环和界面按[部件补丁](references/part-patches.md)核对原图层、可选替换和冲突。

## 其他请求

| 玩家说的 | 你做的 | 先读 |
|---|---|---|
| “继续上次那个角色” | `dnfmodel h3 进度` 或 `dnfmodel craft --name <角色名> --json` 定位进度 | [video-craft](references/video-craft.md) |
| “特效换个颜色”“把雷鸣千军破改成金色” | `dnfmodel fx atlas` / `fx plan` / `fx preview` / `fx build`（免费 CPU） | [effects](references/effects.md) |
| “按我的录像切技能动作” | `dnfmodel replay plan` / `replay index` | [replay](references/replay.md) |
| “给我做动作控制片参考” | `dnfmodel control <职业> --render` | [portable-control](references/portable-control.md) |
| “还能再做点什么”“把大招和 Buff 也换了” | `dnfmodel extras <职业> <转职>` 查清范围再做 | [extra-content](references/extra-content.md) |
| 配音、音效 / Buff、觉醒插图和动画 | 先说明方式与花费，经确认后制作；交付前逐帧检查手指、脸、文字并 `video review` | [audio](references/audio.md) · [video](references/video.md) · [美术指南](references/art-direction.md) |
| 报错、找不到游戏、驱动旧 | `dnfmodel doctor` / `dnfmodel h3 检查` | [setup](references/setup.md) · [troubleshooting](references/troubleshooting.md) |

## 必须遵守

- **什么时候停下来问玩家**：本地首次下载模型前（`h3_local`）、调用布丁云扣费前（`h3_cloud`，须先报价与亮明余额）、挑定妆、看试录、验收成品，以及安装、上传或扩大范围。每次最多问一两个问题，给清晰选项。
- **钱和授权**：调用布丁云或任何外部付费服务前，必须先查价/说明花费并获得玩家明确同意；第三方密钥请玩家在终端 `dnfmodel secret set <服务>`，不要贴进聊天。
- **不碰游戏目录**：没有玩家明确要求，不安装补丁、不写游戏目录、不启动游戏；不擅自上传、发帖或发布。
- **说实话**：区分“文件已生成”“离线回读通过”“玩家在游戏里确认过”。模拟素材（mock）必须标明。
- **不糊弄画面**：不拉长手臂、不剪贴肢体、不移动原版武器迁就画稿；不能出图时照实说。
- **角色版权**：参考图来源写进工程。不模仿真人声音。

## 常用命令速查

```
dnfmodel doctor | game [--list | --set 路径] | workspace | catalog [职业] | projects
dnfmodel craft [--role 职业] [--name 角色名] [--prefer h3_local|h3_cloud] [--set 数据文件夹 | --forget]
dnfmodel h3 帮助 | 判断 | 检查 | 安装 | 新建 | 定妆画布 | 定妆出图 | 选定妆 | 定妆背面 | 准备 | 录制 | 进度 | 落格 | 试录 | 选用 | 合成 | 查帧 | 审图 | 看过 | 握点 | 打包 | GIF | 预览 | 冻结
dnfmodel fx atlas | plan | preview | build ...           # CPU 技能特效换色与回读打包
dnfmodel control <职业> [段号] [--render]                 # CPU 独立动作控制片
dnfmodel replay plan | index ...                         # 按玩家录像切技能动作
dnfmodel extras [职业] [转职] [--type buff,still,second,third,doll,fx,voice] [--skill 技能] [--check]
dnfmodel audio catalog | coverage | batch | import | process | build ...
dnfmodel video plan | import | process | review | build | official ...
dnfmodel style face <职业> | board <小人.png> | check <图> --cell 12
dnfmodel capture pair | check | prepare | record ...
dnfmodel picks scan | status | board | claim | gear | identity | submit | reopen | transfer | handoff ...
dnfmodel release-check <离线计划.json> --json
```
