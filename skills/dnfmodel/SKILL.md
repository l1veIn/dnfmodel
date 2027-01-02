---
name: dnfmodel
description: 制作、修改和管理 DNF（地下城与勇士）角色外观及技能特效补丁。按职业和转职离线查技能、属性分层和动作，支持无独显的 CPU 换色预览、NPK 回读、动作控制片制作，以及整身替换、选帧、装备复核、Buff、觉醒、语音和多角色合集。适用于只改一个技能、只查动作或继续已有补丁。
metadata:
  short-description: 制作 DNF 角色补丁和技能特效
---

# dnfmodel：DNF 角色补丁

玩家负责发图、说想要什么、判断好不好看。你负责其余一切：环境、出图、录动作、检查、返修、导出。**不要让玩家碰目录、脚本、JSON、帧文件序号或握点坐标**，也不要让玩家做美术或质检。每次回复先说**玩家现在能看到什么**（一张图、一个链接、一个文件），再说下一步。

## 怎么调用工具

本文件所在目录记为 `SKILL_DIR`。所有命令都通过启动器运行，任何工作目录都可以：

```
node "SKILL_DIR/bin/dnfmodel.cjs" <命令> [参数] [--json]
```

下文写作 `dnfmodel`。参数以 `dnfmodel <命令> --help` 为准，新工艺看 `dnfmodel h3 帮助`。**画图、看图、查帧、小修都有现成命令，别自己写 py。** 工程和数据都在 Skill 外面，升级或卸载不影响。

## 先按玩家想改的内容选入口

- **只问技能、换个颜色、只做特效**。不要求先做人物。想先浏览时用 `fx atlas --json`，交给玩家返回的离线图鉴。已选好时用 `fx plan 职业 转职 技能 --brief --json` 查范围，按[技能特效](references/effects.md)做 CPU 预览与验包。查 Buff、觉醒、语音和不确定的技能名时用 `extras`。
- **技能动作、连续出招或全套录制规划**。有本机录像时先读[按录像切动作](references/replay.md)。用 `replay plan 职业 技能 --json` 查实际帧序、回摆和缺口，按需出一段原速对照与模型控片。全套先查 `replay index 职业 --json` 分配不重复的目标帧位，保护已录、在途和待审段。
- **走跑、已签收动作、没有录像或分身冲突**。用 `control 职业 --json` 查原手标分段，按[独立控制片](references/portable-control.md)准备参考。不得将自动段号直接写入旧队列。参考片不能当作新角色回片。
- **dsh、文字模型或低配置电脑**。先读[轻量入口](references/dsh.md)。无客户端也可查询。没有视觉能力时把对照页交给能看图的人或模型，保留待审状态。没有画稿或出图能力时不能承诺完成新角色。云端上传、查价与付费按本次授权分别处理。
- 整身新角色按下文制作。已有作品按“其他请求”续做，不动旧版本。

## 收到图就开工

参考图和职业都给了（例如“$dnfmodel 我想把女格斗家改成这个角色”）就**直接开始，不访谈**，不重问玩家说过的。只缺职业时问一句；有多个游戏目录时让玩家选一个。一张正面图就够。

默认值（玩家没说就用，做完一句话告诉玩家）：整身替换，产出 NPK 和左原版、右新版的对比 GIF；人物空手画，武器和其他图层由游戏照常叠加；贴近 DNF 原版像素风；不用付费服务。

只谈玩家想做的外观。新工艺第一次要下载约 37GB 并接受模型许可，必须由玩家本人同意。

做本体期间，玩家没提就**不要提** ElevenLabs、Buff、觉醒、配音、音效、预算，也不主动讲视频模型等技术细节。本体交付后再按[额外内容](#额外内容)问一次。例外：新工艺第一次要下载约 35GB 并接受模型许可，必须由玩家本人同意。

## 先选工艺

多人合集、批量返修或要求提速时，先读[多人并行制作](references/parallel.md)和[录前预检](references/capture-preflight.md)。调度者独占当期预算和版本登记。每款先按实际职业验定妆和试录，玩家明确委托代审时按授权执行。仅选角不建队列。允许云端时与 `$leadde-video` 共用整期目录，按真实可用并发在不同角色间滚动补位。单卡同期开一个难段。回片即 `picks scan`，子代理同时领不同动作，先择时，再并行看[实叠装备和身份](references/lane-review.md)。不等整个人物或全队列收齐。已有在途单先恢复，故障只隔离坏段。

新角色在建工程之前运行一次：

```
dnfmodel craft --role <职业> --name <角色名> --json
```

- `route` 为 `new` 走新工艺。`trial` 为真，先告诉玩家这种配置没人测过，录一段试试再说。
- `route` 为 `old` 走旧工艺。`tell_player` 为真，把 `reason` 用一句话告诉玩家，不解释术语。
- `fixes` 是能修好的问题（驱动旧、硬盘不够），照 `fix` 告诉玩家。
- 玩家点名就加 `--prefer new|old`。已有工程按原来的工艺接着做，不切换。`ambiguous` 为真时先问玩家接哪一份。

**定妆，两种工艺一样**：一次给一组，默认 4 张，**玩家自己挑，你不代选**；都不喜欢就把玩家的话写进清单，再抽一组。选中正面后才画背面。你自己能出图（如 Codex 会话）就让命令只写提示词，自己照着画；不能（如 Claude Code）就让命令调玩家电脑上的 Codex 桌面版，先说一声会用玩家的 Codex 额度，每张约 3 万 token。

## 新工艺（主路径）

1. `dnfmodel doctor --json`：Skill 和运行环境就绪、游戏也找到了就继续。只有游戏路径缺失或有多个时才找玩家（见 [setup](references/setup.md)）。
2. `dnfmodel new <英文ID> --role 女格斗家 --name <角色名> --reference <图片路径>`（不加 `--weapon` 就是原版默认装备）。用 `dnfmodel brief note <ID> "玩家原话"`、`dnfmodel brief defaults <ID>` 记录需求和默认值。只有玩家明确要做全套时，才用 `dnfmodel brief set <ID> scope.after_pilot=full` 登记范围（[interview](references/interview.md)）。
3. `dnfmodel bible <ID> init`，在 `design/<ID>/visual_bible.md` 写好“一句话身份”，`bible <ID> sync`（[character-design](references/character-design.md)）。**出图之前必须先读 [DNF 画风](references/dnf-style.md)**，运行 `dnfmodel style form <ID>` 填好取舍清单，浅色角色再读 [pale-characters](references/pale-characters.md)。出了定妆候选，先过 `dnfmodel style check`，再给玩家看。
4. 读 [professions/fighter.md](references/professions/fighter.md)、[actions/idle.md](references/actions/idle.md)、[actions/run.md](references/actions/run.md)。
5. 先确认本会话能出图。用 `dnfmodel pilot <ID> show --json` 核对四组分段。缺组先看本职业原版与素体，不能猜帧号。执行 `dnfmodel sheet plan <ID> --next --mannequin --json`，按返回的 `batch` 和 `slots` 分批制作，每表最多 12 格。给出图能力提供提示词、玩家原图、`pose` 和本批 `baseline.references`。原版装备只供核对握点与遮挡。检查 `pose_source`，素体不可用时整批回退到原版。
6. `dnfmodel sheet import <ID> <生成的图> --batch <返回的批次名> --dry-run`，检查 `segments.png`，再去掉 `--dry-run` 导入。重复规划、导入与检查直至四组齐帧。
7. 检查并亲眼看图：`dnfmodel sheet check <ID>`、`dnfmodel patch <ID> grip-check`、`dnfmodel motion <ID>`，再用 `dnfmodel boards <ID> --clip 奔跑 --kind hands --weapon all` 看每只手，看过的记下（`--grip-ok`、`motion --review`、`stage --agent-ok`，见 [quality](references/quality.md)）。
8. `dnfmodel workbench <ID> --no-browser --verify` 返回 `ready=true` 后，打开审核页的四组小样连播（`pilot show` 返回 `review_route`）。看完跨组脸型、发型、衣色、勾线、站姿及带装备循环，运行 `dnfmodel pilot <ID> review --note "实际观察"`，再把审核页发给玩家。审片记录与玩家批准分开。

1. `needs_consent` 为真时：`安装` 只演练。把下多少、放哪、多久和许可要点（美国、欧盟、英国、韩国不在授权范围）讲给玩家。**停：玩家同意后**才 `安装 --同意 --后台`，用 `安装 --进度` 看。装好第一步就能先画定妆，全部装完跑一次 `检查`。
2. `新建 我的角色 --职业 女格斗家 --英文 my_role`，`定妆画布 我的角色 --参考 图.png`，照图填好 `清单.json`，`定妆出图 我的角色`（自己画加 `--只写提示词`）。**停：`候选总图.png` 给玩家挑**，再抽加 `--再抽`。
3. `选定妆 我的角色 2`，`定妆背面 我的角色`（自己画也加 `--只写提示词`），填 `描述.json`，`准备 我的角色`，看控制图。
4. `录制 我的角色 03 10 --后台`（女格斗家走路和高踢，换职业按 `准备` 的输出选段），`进度`，`落格 我的角色`，`试录 我的角色 03:20261222 10:20261222`。**停：给玩家看动图**。
5. `录制 我的角色 --全部 --后台`，可 `暂停`、`继续 --后台`。`落格 我的角色` 把录好的都落下来，看图后逐段登记，如 `选用 我的角色 03 10`，每段最多 3 个种子。
6. `合成 我的角色`，`查帧 我的角色`，用 `看` 放大脸、手、腿，小修写进 `修补.json` 再合成。`审图 我的角色` 后每张看过，才 `看过 我的角色 总图 脸 武器`。
7. `握点 我的角色 --weapon all`，`握点 我的角色 --前景`，`打包 我的角色`，`GIF 我的角色`，`预览 我的角色`。**停：玩家验收**，再 `冻结 我的角色`。

`pilot`、`sheet`、`stage`、`export` 不用于这些角色，它们也不进 `dnfmodel projects`。做到哪了看 `dnfmodel h3 进度`。

## 旧工艺（逐帧画，女格斗家约 5 轮）

不用下载。玩家在三处停下：**挑定妆、看四组小样、验收成品**。下面的命令前都加 `dnfmodel`。

## 额外内容

多人语音、Buff、觉醒或上架交接先看[离线交接](references/release-check.md)。本期未获发布授权时仅在独立目录做回读。语音按真实目标格式和触发组核查。演出另核网站预览时长及原图层时轴。

玩家提供现成语音、要求补齐配音或检查随机技能时，先读[按事件制作与复查角色语音包](references/audio-coverage.md)。按职业核实原包，用 `audio batch` 制作和 `audio coverage` 对账。已有录音直接使用，不需要额外语音服务。

角色本体（整身动作和拿武器的样子）之外的定制都叫**额外内容**：技能特效、Buff 动画、三觉变身演出（全屏特写和变装小人）、二觉横幅、一觉插画、定制配音。可以不全，也可以没有，做得越多补丁越完整。

- **默认先交付本体**，再问一次玩家要不要继续做、先做哪几样。玩家说不要就到此为止。
- 做之前用 `dnfmodel extras <职业> <转职>` 查文件在哪、多少帧，用 `--check` 和本机客户端核对。不要自己解包去找，也不要整份打开资料。
- 做法、打包规则和坑见 [extra-content](references/extra-content.md)。
- 武器、像素头、光环和界面按[部件补丁](references/part-patches.md)核对原图层、可选替换和冲突。

## 全动作连播与一致性复审

1. `new <英文ID> --role 女格斗家 --name <角色名> --reference <图片>`，再 `brief note <ID> "玩家原话"`、`brief defaults <ID>`。玩家明确要全套才 `brief set <ID> scope.after_pilot=full`（[interview](references/interview.md)）。
2. `style form <ID>` 建清单，读[画风](references/dnf-style.md)，照图填好再运行一次。`style draw <ID>`（自己画加 `--prompts`，存好后 `style land <ID>`）。**停：`候选总图.png` 给玩家挑**，再抽用 `--more`。然后 `style pick <ID> <编号>`、`style back <ID>`。
3. 读本职业指南 `references/professions/<职业ID>.md`（没有就读 [generic](references/professions/generic.md)），**不套用别的职业的帧号和握点**。外观文字已自动写进工程，容易画错的地方再补进视觉设定（[character-design](references/character-design.md)）。
4. `pilot <ID> show --json` 核对休闲待机、战斗待机、走路、奔跑四组，缺组先看原版，不猜帧号。`sheet plan <ID> --next --mannequin --json` 准备一批，提示词和附图都按返回的给，选好的定妆就是图 1。自己画，或 `draw --list <返回的 draw>`。
5. `sheet import <ID> <图> --batch <批次名> --dry-run`，看过 `segments.png` 再正式导入。重复 4、5 到四组齐。
6. 按下面“节奏”检查，每只手都看过并记下（[quality](references/quality.md)）。
7. `workbench <ID> --no-browser --verify` 返回 `ready=true` 后连播四组，`pilot <ID> review --note "实际观察"`。**停：审核页发给玩家**。

**第 2 轮**　玩家明确认可才 `pilot <ID> approve --note "玩家原话"`，[固定视觉基准](references/production.md#从小样沉淀视觉标准)，`snapshot <ID> --label 小样确认`。同意继续再按 `stage <ID>` 做常用动作和全套。

**第 3–4 轮**　玩家提意见：聊天说的直接修，工作台标的读 `issues <ID>`。先快照，只改最小范围，按整组重查，`issue-fix` 后请玩家回**同一个审核页**看（[review](references/review.md)、[repair](references/repair.md)）。返修后跑 `continuity <ID> --before "<修前 native_frames>" --json`，再从头连播一遍（[全程复审](references/continuity.md)）。

- **按动作表成批出图，少出几次。** 一张表 4–12 格，同姿态的动作拼一张。`dnfmodel stage <ID> --batches 3` 列出后面几批；互不依赖的几批可以各自 `sheet plan --clip ... --batch <名字>`，运行环境允许时并行出图，再逐批 `sheet import`。`sheet plan <ID> --next` 直接准备建议的下一批。
- **复用已有测量。** `classdb`、`motion --original` 和 `efficiency` 的原版测量缓存在工作区 `kb/` 下，同一职业第二个角色直接读缓存；不要加 `--refresh`，也不要自己写脚本重新量原版、切图或定坐标。
- **每批导入后、每次修改后、导出前**都跑 `sheet check`、`grip-check`（导出前 `--weapon=all`）、`motion`，第一次导出前再跑一次 `front-check`（[export](references/export.md)），再用 `dnfmodel boards <ID> --clip <动作>` 亲眼看。程序只给线索；“缺数据”“没核对”不等于通过。原版本来不握东西的帧算“不适用”，但人物仍要看一眼。
- **不要无止境地返修。** 先处理握持、脚、常用动作；低优先级的线索看过拼图觉得没问题就 `motion <ID> --review <发现id> --verdict ok --note ...` 放过。同一处最多自己修 2 次，仍不行就留最好的一版，和别的遗留问题攒在一起请玩家看一次（[repair](references/repair.md)）。

## 其他请求

先 `dnfmodel projects --json`，没有的角色再用 `dnfmodel craft --name <角色名> --json` 看是不是新工艺做的（`project` 有值）。

| 玩家说的 | 你做的 | 先读 |
|---|---|---|
| “继续上次那个”“回到上一个满意的版本”“另存一份” | `dnfmodel resume <名字> --json` 按 `next` 接着做；快照、恢复、另存 | [projects](references/projects.md) |
| “跑步第 19 帧手不对”“我标了几个问题” | 定位、快照、最小范围修改、回工作台复查 | [review](references/review.md) · [repair](references/repair.md) |
| “手看着怪怪的”“感觉不对劲” | 自己先查常用动作的手、握点和动作，挑最可疑的一两处，用一句不带术语的话问是不是这里 | [review](references/review.md#说不清哪里的反馈) |
| “我在工作台点好了” | `dnfmodel decisions <ID>` 看玩家点了什么，照做后 `--ack` | [review](references/review.md) |
| “还缺什么” | `dnfmodel stage <ID>` / `status`，用玩家的话解释 | [production](references/production.md) |
| “还能再做点什么”“特效换个颜色”“把大招也换了” | 按上面的“额外内容”查资料、说清影响，再做 | [extra-content](references/extra-content.md) |
| 配音、音效 / Buff、觉醒插图和动画（玩家主动要，或本体交付后选了） | 这时才问服务和预算；Buff 顶满窄画面高度、帅气登场，觉醒插图和切入要漫画感；交付前逐帧看手指、脸、文字并 `video review` | [audio](references/audio.md) · [video](references/video.md) · [美术指南](references/art-direction.md) |
| 技能特效、自定义武器、只换某件时装 | 专项流程 | [effects](references/effects.md) |
| 报错、找不到游戏、工作台打不开 | `dnfmodel doctor` | [troubleshooting](references/troubleshooting.md) |

## 必须遵守

- **什么时候问玩家**：上面写了“停”的地方，改玩家已确认的动作，两次没修好，付费、安装、上传或扩大范围。每次最多问一两个问题，给选项和建议。已确认的小样改了一帧，也要重新连播请玩家确认。
- **进度在工程里**：改之前先 `snapshot <ID> --label 说明`，回退用 `restore`。工具报错先自己排查，只告诉玩家需要做的那一件事。
- **钱和授权**：付费服务先说明用途和花费，玩家同意后才调用（`--confirm-paid`）；密钥请玩家在自己的终端 `dnfmodel secret set <服务>`，不要贴进聊天。
- **不碰游戏目录**：没有玩家明确要求，不安装补丁、不写游戏目录、不启动游戏；不上传、不发帖、不发布。
- **说实话**：区分“文件已生成”“离线回读通过”“玩家在游戏里确认过”。模拟素材（mock）必须标明。
- **不糊弄画面**：不拉长手臂、不剪贴肢体、不移动原版武器迁就画稿；不能出图时照实说。
- **角色版权**：参考图来源写进工程（`license_note`）。不模仿真人声音。

## 旧工艺命令速查

```
dnfmodel doctor | game [--list | --set 路径] | workspace | catalog [职业] | projects | find | status | resume
dnfmodel craft [--role 职业] [--name 角色名] [--prefer new|old] [--set 工具包文件夹 | --forget]
dnfmodel capture pair|check|prepare|record ...    picks scan|status|board|claim|gear|identity|submit|reopen|transfer|handoff ...
dnfmodel release-check <离线计划.json> --json
dnfmodel stage <ID> [--batches N | --agent-ok 动作 | --attempt 动作 ... | --ask ...]
dnfmodel style form|prompt <ID>, face <职业>, board <小人.png>, check <图> --cell 12
dnfmodel extras [职业] [转职] [--type buff,still,second,third,doll,fx,voice] [--skill 技能] [--check]
dnfmodel new <ID> --role 职业 --name 角色名 [--reference 图片] [--weapon 装备]
dnfmodel brief set|note|defaults|show <ID> ...      bible <ID> init|sync|show
dnfmodel pilot <ID> [show|set|review|approve|approve-action|unlock]
dnfmodel baseline set|show <ID> ...
dnfmodel seal create <ID> [...] --to <新目录> | seal verify <封版目录> | seal migrate <封版目录> --to <新目录>
dnfmodel sheet plan|import|check|targets <ID> ... [--clip 动作] [--batch 名字] [--next] [--mannequin] [--dry-run]
dnfmodel motion <ID> [--clip 动作] [--original] [--review id --verdict ok|redraw --note ...]
dnfmodel boards <ID> --clip 动作 [--kind faces,feet,hands,tracks,seam,near,diff] [--weapon 装备|all]
dnfmodel repair prepare|shift|apply|compare|adopt|undo|impact|list <ID> ...
dnfmodel classdb [--class 职业 | --project <ID>]      efficiency todo|estimate|dupes <ID>
dnfmodel patch <ID> grip-check [--weapon=all] [--frames=19,20|all]
dnfmodel front-check <ID> [--frames 19,20] [--ok 帧号 --note ...]      武器该挡没挡
dnfmodel workbench <ID> --no-browser --verify | workbench --stop
dnfmodel issues <ID> | issue-fix|issue-ask|issue-reopen <ID> <号> "说明" | decisions <ID> [--ack 号 --note ...]
dnfmodel snapshot|snapshots|restore|fork|backup|history <ID> ...   export <ID> [--label 名称]
```

验证过的工艺细节在 [references/kit/](references/kit/production.md)，按需查阅。
