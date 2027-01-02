# 制作流程：定妆 → 小样 → 常用动作 → 全套

这一页只讲旧工艺（逐帧画）。新工艺看 [video-craft.md](video-craft.md)。

先按[全动作连播与返修前后核对](continuity.md)确定计划，修改后须复核完整素材序列、分组循环、角色身份与色盘。审核台使用「全动作连播」。

## 原理（只给你看）

DNF 角色每个动作都是一组逐帧图片。所有转职共用一套“主骨架”（女鬼剑 246 帧、女枪手 143 帧、女法师 174 帧、女格斗家 136 帧……）。补丁把这些帧换成新角色，武器、时装等其他图层由游戏照常叠加。所以每一帧必须：

- 和原版**同一个世界坐标**（500×500 画布，脚底、手的位置一致）；
- 真实透明背景，没有半透明杂点；
- 人物空手，拳头对准原版武器握点（见 [actions/hands.md](actions/hands.md)）。

成品放在 `output/<工程out>/native_frames/0009.png`（文件序号从 0 开始，工作台帧号从 1 开始）。帧数、动作分段、握点都按**这个职业自己的** `clips.json`、`materials/<ID>_source/pilot/index.json` 和 `patch.json` 的 `review_frames`，不要套用别的职业的帧号。

## 省工的三条

- **按组分批出表。** 四组小样可分多张表。新工程每批最多 12 帧，按返回的批次名导入。
- **能并行就并行。** `dnfmodel stage <ID> --batches 3` 列出接下来几批。互不依赖的几批分别 `sheet plan <ID> --clip ... --batch <名字>`（名字不同），运行环境允许时同时出图，图回来后**逐批** `sheet import`。只要下一批时用 `sheet plan <ID> --next`。`dnfmodel efficiency todo <ID>` 说还剩哪些真正要画；`efficiency dupes <ID>` 列出原版重复或近似的帧，只当“可以同一底稿”的建议，不跳过任何姿势。
- **不重测。** 原版测量（`classdb`、`motion --original`、`efficiency`）缓存在工作区 `kb/`，同职业的下一个角色直接复用。不加 `--refresh`，不自己写脚本量原版、切图或定坐标。

## 阶段总览

`dnfmodel stage <ID>` 给出当前阶段、每组动作的四级状态（画好、程序检查、Agent 复核、玩家确认）和下一批建议。`status`、`resume`、工作台和导出读的是同一份记录（`design/<ID>/stage.json`），换会话、重启、恢复快照后都能接着做。

| 阶段 | 做什么 | 谁拍板 | 进入下一阶段的条件 |
|---|---|---|---|
| 定妆 | 画一组正面给玩家挑，再画选中那张的背面 | 玩家挑，你不代选 | `dnfmodel style pick`、`style back` 登记过 |
| 小样 | 休闲待机、战斗待机、走路、奔跑 | Agent 先复审连播，再交玩家 | 玩家认可后执行 `dnfmodel pilot <ID> approve --note "玩家原话"` |
| 等决定 | 小样确认了，但玩家没说之后要不要全套 | 玩家 | 按 brief 的 `scope.after_pilot`：`full` 直接继续，`ask` 问一句，`stop` 停下 |
| 常用动作 | 跳跃和本职业其余高频动作 | Agent 自查自修 | 各组完成并复核 |
| 其余动作 | 按姿势相似度分批画完全部动作 | Agent 自查自修 | 全部帧齐、全部检查过 |
| 全套待看 | 玩家集中看一次全套，提意见 | 玩家 | 玩家要求导出 |
| 已导出 | 见 [export.md](export.md) | | |
| 额外内容（可选） | 特效、Buff、二觉、三觉、插画、配音，见 [extra-content.md](extra-content.md) | 玩家 | 本体交付后问一次，玩家选了才做，做一样看一样 |

**玩家只授权一次。** “满意，继续全套”之后，不要每个动作都找玩家批准。下面这些才单独问玩家：要花钱、要新授权（安装、上传）、扩大范围、两次自动修复仍没解决的地方（见 [repair.md](repair.md)）、改动玩家已确认的动作。用 `dnfmodel stage <ID> --ask paid|auth|scope --note "..."` 记下要问的事，玩家回答后 `--answer <编号> --note "玩家原话"`。

## 第一阶段：定妆和小样

1. 环境检查、建工程、写需求（[setup.md](setup.md)、[interview.md](interview.md)）。图、职业、要求都给了就不访谈。先确认谁来出图：会话自己，还是玩家电脑上的 Codex 桌面版（[setup.md](setup.md#出图能力)）。
2. 定妆（[dnf-style.md](dnf-style.md)）：`dnfmodel style form <ID>` 建清单，照参考图填好再运行一次 → `style draw <ID>` 画 4 张正面 → 把 `候选总图.png` 给玩家挑，不满意就 `style draw <ID> --more` → `style pick <ID> <编号>` → `style back <ID>`。选好的正背面自动成为后面每张动作表的图 1。外观文字也自动写进工程，容易画错的地方再补进视觉设定（[character-design.md](character-design.md)）。
3. 加载职业指南：`references/professions/<职业ID>.md` 有就读它；没有就读 [professions/generic.md](professions/generic.md)，用 `dnfmodel classdb --project <ID>` 和 `dnfmodel motion <ID> --original` 看本机原版每组动作的特点，按通用规则和 `actions/` 动作指南做，并在说明里标“推断”。
4. `dnfmodel pilot <ID> show --json` 看四组、分段和 `group_problem`。缺组先核对原版和素体，不自行猜测。按本工程实际名称或 `patch.json` 中 `motion_rules` 的 `family` 归入 `idle`、`battle_idle`、`walk`、`run`。旧工程沿用既有小样设置。每批运行 `dnfmodel sheet plan <ID> --next --mannequin --json`，按返回的 `batch` 导入，逐批检查。
5. 自查（见 [quality.md](quality.md)）：握点每只手看过、待机脚稳脸稳、跑步两个半周期、远手、头发受力。
6. `dnfmodel workbench <ID> --no-browser --verify` 返回 `ready=true` 后，打开同一端口的 `pilot show` 所给 `review_route`。连播四组，分别看每组首尾和跨组接缝。核对目光、脸宽、标志性配饰、线色、衣边、握点、脚线。按实际观看结果运行 `dnfmodel pilot <ID> review --note "观察与处理"`，再请玩家看。
7. 玩家认可后运行 `dnfmodel pilot <ID> approve --note "玩家原话"`。同意全套才按需写入 `brief set <ID> scope.after_pilot=full`。分组或画面变化要重看。

## 从小样沉淀视觉标准

小样获批后，用 `dnfmodel baseline set <ID> --frame <已确认工作台帧号> --parts all --note "要保持的细节" --confirmed-by "真实确认依据"` 固定头脸、发型、服饰、配色与轮廓。允许从不同获批帧分项更新，例如 `--parts 头脸,发型 --crop x,y,宽,高`。`baseline show <ID> --history --json` 可核对版本、原图摘要与缺项。拼图用于外观，姿势取自目标动作。出表和返修都附上 `baseline.references`，损坏先恢复，不能静默换图。执行 `dnfmodel snapshot <ID> --label 小样确认`，把说明写进 `visual_bible.md` 后同步。

| 标准 | 怎么定 | 后续批次怎么用 |
|---|---|---|
| 身高 | `sheet import` 按原版可见身高的中位数统一缩放，小样帧的身高就是基准。帽子、角、高发髻会让人物被缩小，导入说明会逐帧标出并给出保持格子大小的 `--scale` | `sheet check` 标出和同批、和原版差得多的帧；差很多多半是姿势或比例画错，重画，不单独缩放。两批身高不一致时以玩家确认过的那批为准，用说明里的 `--scale` 重新导入 |
| 头身比 | 下巴、肩、垂手拳头、胯、膝、踝跟随原版骨架，耳朵、呆毛、发饰不算头长（kit/production.md 母版和小样） | 每批看检查图有没有“大头短臂”；Gemini 猫娘 v01–v04 只对齐总身高，拳头够不到握点，v05 按原版骨架比例重画母版才解决（历史记录 gemini_fighter_v05） |
| 脸型、发型 | 小样里玩家认可的画法 | 一句话身份描述每批**原样**复用；短发、马尾长度写明，导入后逐格查有没有长出长发（一个短发角色出过这个问题） |
| 服装、配饰 | 视觉设定从上到下逐件写，标出“一眼认出”的标志 | 每批说明里写大附件的大小、根部、朝向 |
| 配色 | 写色值；DNF 画面偏暗，浅色角色对着暗背景看 | 玩家说“偏灰”“偏粉”就在设定里改色值，并告诉玩家改了哪里（鲸鱼娘玩家觉得“比女枪手和女鬼剑灰”） |
| 常用姿势 | 小样里玩家认可的待机姿势、手型 | 战斗待机、走路的手型和肩线与小样一致 |
| 握持方式 | 小样里每只手怎么握 | 同一类装备用同样的手型；双握点帧每只手分别确认 |
| 推断部分 | 背面、侧面、被挡住的结构 | 玩家确认过的写进“已确认”，之后每批用同一句话描述（见 [actions/front_only.md](actions/front_only.md)） |

`dnfmodel motion` 会把每组、每批的配色、脸、身高和已确认的小样比（`identity`、`batch_drift`、`palette`、`face`、`height`），批次之间画风或身高漂了（差 8% 以上）会报出来。

没有手写职业指南的职业，分段是推断的（clips.json 里 `inferred`）。`sheet plan` 发现一组“待机”在原版里其实是两个姿势时，会按格写明并在注意事项里点出；看原版总图确认后拆开 clips.json 再出表。

玩家确认过的动作还会自动成为风格锚点：之后的 `sheet plan` 会把已确认的小样帧拼成一张图（`anchor.png`），并在提示词里要求“尺寸、配色、线条粗细和像素密度和图 3 完全一致”。出图时把它和角色参考、姿势图一起给模型。

## 第二阶段一：常用动作（Agent 精修）

玩家说“满意，继续全套”（或 brief 里 `scope.after_pilot=full`）后，先做普通跳跃以及这个职业未完成的高频循环，保留已确认的四组。这些动作玩家看得多，按“常用精修”标准做（见各动作指南：[idle](actions/idle.md)、[walk](actions/walk.md)、[run](actions/run.md)、[jump](actions/jump.md)）。

- 每组画完：`sheet check`、`grip-check`、`dnfmodel motion <ID> --clip <动作>`，然后亲自看图。
- 看过整组没问题：`dnfmodel stage <ID> --agent-ok <动作> --note "看到了什么"`；要重画：`--agent-redraw`。
- 自己能修的自己修，每处最多两次（见 [repair.md](repair.md)）。先修握持、脚和一致性；低优先级线索看过没问题就 `motion --review <id> --verdict ok` 放过，不要为了清零告警反复重画。
- 这一批全部做完，**一次性**告诉玩家能看了，不要每组单独请玩家批准，也不用等玩家回复，接着做其余动作；玩家之后提的意见按 [repair.md](repair.md) 处理。
- 职业里找不到战斗待机、走路或普通跳跃这一组时，`stage` 会在“缺口”里写出来，不要猜一组顶上；看总图确认分段（`clips.json`）后再做。

## 第二阶段二：其余动作（按姿势分批）

`dnfmodel stage <ID>` 会列出下一批建议（`--batches N` 控制列几批）。分批原则：

- **按姿势相似度**：站姿、低姿（蹲、伏、矮身）、横向舒展（躺倒、扑出）不放在同一行；一个动作从站到躺的，单独一张表，按行分开。女格斗家样例第 49 帧（站姿）拼进倒地表，切图顺序就错了（女格斗家样例验收）。
- **按动作相位**：起手、蓄力、定格、落地这些停得住的帧优先、细看；快速过渡最后，完整、朝向、握持、不闪跳即可。
- **按格记录精确帧号映射**，不要为了填满表格拆散一个动作，也不要把不连续的帧写成连续（女格斗家样例第 19、25 帧返修被写成“19–25”）。
- 一张表 4–12 格最稳；同一动作分几张表时都用同一份角色参考和锚点图。

各类动作的重点见 [actions/attack.md](actions/attack.md)、长发长裙见 [actions/hair_cloth.md](actions/hair_cloth.md)。

| 优先级 | 动作 | 重点检查 |
|---|---|---|
| 1 常用（精修） | 待机、走路、跑步、普通跳跃 | 角色一致性、身高、肢体连贯、走路不顺拐、跑步摆臂、头发飘带、脚底、握持 |
| 2 常用技能 | 主要攻击、施法、受击、倒地起身 | 完整性、握持、过渡 |
| 3 快速过渡 | 翻转、冲刺、空中位移、一闪而过的帧 | 人物完整、姿势合理、握持准确；比例略差可放过 |
| 4 定格 | 停留较久的姿势（举手、蓄力） | 单帧细看，头顶不被裁、身高不跳 |

全部画完、自查完：`dnfmodel workbench <ID> --no-browser --verify`，请玩家集中看一次全套。

## 一批动作的固定流程

画图由你（会话的出图能力）完成。切图、去背景、缩放、定位、检查由工具完成，**不要自己写临时脚本切图或定坐标**。

```
dnfmodel sheet plan   <ID> [--clip 动作名 ...] [--slots 13-22] [--batch 名字]   准备姿势参考和提示词
（会话自己出图：照这一批的 draw.json 附图，提示词原样交给出图能力，保存结果为 PNG）
dnfmodel draw --list <plan 返回的 draw>   会话不能出图时，调玩家的 Codex 桌面版画，图存成批次文件夹里的 sheet.png
dnfmodel sheet import <ID> <生成的图> --batch 名字 [--dry-run]                   切成帧、对齐、写进工程（先快照）
dnfmodel sheet check  <ID> [--frames 10-13 | --slots 9-12] [--clip 动作名]          检查图和数字（--frames 是工作台帧号，--slots 是文件序号）
dnfmodel patch <ID> grip-check                                                   握点检查
dnfmodel motion <ID> [--clip 动作名]                                             动作检查（脚、头、躯干、走跑、跳跃）
dnfmodel workbench <ID> --no-browser --verify                                    玩家看的审核页
```

### 1. plan：给模型的参考

生成在 `design/<ID>/sheets/<批次>/`：

| 文件 | 用途 |
|---|---|
| `pose_grip.png` | **给模型**：原版姿势，品红点是拳头位置（只画核对过的握点），灰底无字 |
| `pose.png` | 同上不带点 |
| `mannequin_grip.png`、`mannequin.png` | 加了 `--mannequin` 才有：同样姿势的素体灰模，代替上面两张**给模型**，免得抄原版的衣服 |
| `key.png` | **给你看**：带帧号和格子框；两个握点的帧标了 1、2；工具估计、没人核对的握点画成带“?”的空心圈 |
| `anchor.png` | 玩家确认过的小样帧（小样确认后才有），**给模型**当风格锚点 |
| `prompt.md` | 提示词：角色身份、画风、每个动作的规则、背景和排版要求 |
| `draw.json` | 这一批的提示词和附图，按图 1、图 2 的顺序。`dnfmodel draw --list` 用它；选好定妆才有，或工程有 `front.png` |
| `batch.json` | 这批的帧号顺序和排版 |

`sheet plan` 会按原版轮廓把格子分成站姿、腾空、躺姿，不同姿态分行排；`prompt.md` 里每个动作的规则取自 `assets/motion_rules.json`（含职业规则和工程自己的 `motion_rules` 覆盖），帧号按格精确写出（“第 19、25 帧”而不是“19–25”）。它还会提醒：拆开一组动作凑表、往表里塞别的动作、只返修几帧要整组回放——看到“注意”就照做（`--json` 的 `warnings`、`notes`）。

出图时照 `draw.json` 的顺序附图：图 1 **角色参考**（选好的定妆 `design/<ID>/定妆/外观参考.png`，正背面都在；没做定妆的旧工程是 `design/<ID>/front.png`）、图 2 姿势图（`pose_grip.png`，加了 `--mannequin` 就是 `mannequin_grip.png`）、有的话再加 `anchor.png` 和视觉基准。你只需补充规则没写到的：角色自己的大附件、朝向（背对镜头的格）、玩家对动作的原话描述（见各动作指南的“生成提示要点”），不要写出与规则相反的意思。

缺原版握点目标时，plan 会列出没有目标的帧（`no_target`）。先看原版姿势图，用 `dnfmodel sheet targets <ID> --set 9:236,324|262,314`（世界坐标）登记，或 `--none 30-33` 标为不握武器，或 `--detect` 让工具估计（估计值只是线索，见 [actions/hands.md](actions/hands.md)）。

没有手写指南的职业，`dnfmodel new` 记下的握点是工具从原版图层估计的，可能落在膝盖或裙摆上。plan 不把这些点画进 `pose_grip.png`，提示词也不让模型把拳头放上去，这些格子的手照原版姿势画；`warnings` 会列出这些帧，`--json` 的 `targets_estimated` 是它们的帧号。出图前看 `key.png` 上的空心圈和原版：点确实在原版手上，就用 `sheet targets --set <文件序号>:x,y` 登记后重新 plan；手里没拿东西就 `--none`。

### 2. import：从动作表到帧

工具会：去背景和抠图杂点；在不规则网格里找出每个人物，按行和格对应帧号；整张表统一一个缩放（按原版可见身高中位数）；脚底对齐原版地面，水平按轮廓微调；写入前自动快照，原图存 `sheets/<批次>/sources/`；**玩家确认过的动作不会被覆盖**（除非玩家要求重画，`--replace-approved`）。

先 `--dry-run` 看 `segments.png`（每个人物框和对应帧号）和检查图，满意再正式导入。

| 情况 | 怎么做 |
|---|---|
| 人物数和帧数不一致 | 看 `segments.png`。漏画、多画就重出；粘在一起用 `--boxes '[[x0,y0,x1,y1],...]'` |
| 顺序不对（高矮混排时常见） | `--order 12,9,10,11` 按图里从左到右、从上到下写文件序号 |
| 拳头没落在握点 | 看图找拳心（图片像素），`--anchors "9:196,372"`，两只拳 `9:196,372|240,380`，只给第 2 个握点 `9#2:240,380`；`--align grip-feet` 整张表统一缩放（±8% 内）让拳头和脚底同时对上。超出限度说明手臂画得和原版不一样，**重画手臂**，不要拉伸 |
| 某一帧整体偏一点 | `--anchors '{"153":{"dx":2,"dy":-1}}'` |
| 某帧身高和同批差很多 | 多半是姿势或比例跑了，重画这一帧，不要单独缩放（单帧缩放最多 ±10%） |

**不要**用拉伸、扭曲、拼接肢体、复制原版人物来凑完成度。工具只做整体缩放和平移。

### 3. check：每批画完都看

`sheet check` 输出检查图：每帧一行，原版带武器 | 新版带武器 | 新版空手（品红圈是握点，绿线是原版地面）| 握点放大。还列出身高差、脚底高低、半透明杂点、被画布边缘裁切、握点没核对的帧。

**数字只是线索，你必须亲自看检查图**：拳头是否握住、手腕手肘肩膀是否连贯、远手和近手前后关系、头发飘带方向。看过以后：

```
dnfmodel sheet check <ID> --slots 9-12 --grip-ok --note "拳头包住刀柄，肘部连贯"
dnfmodel sheet check <ID> --slots 20 --grip-ok --hand both --note "前拳包住拳套；后拳在胸前，也贴合"
```

`stage` 和问题单写的是工作台帧号（从 1 开始），照抄时用 `--frames`；`--slots` 是文件序号（帧号减 1）。`stage` 的待看提示里有可以直接复制的命令。两个握点的帧必须写 `--hand 1`、`--hand 2` 或 `both`；一只手被挡住看不到时加 `--hidden` 并在 `--note` 写明挡住它的是什么。没看图不要确认。帧一改，之前的确认就作废；像素回到看过的样子时自动认回。

导入被中途关掉时，`status` 和 `stage` 会说“上次导入动作表没做完”，那批帧不算画好。**不用重新出图**：“下一步”里给出了原来那条 `sheet import` 命令，原样再运行一次补完。

## 工程文件（需要深入时）

| 文件 | 内容 |
|---|---|
| `design/<ID>/patch.json` | 工程配置：职业、骨架、装备、输出位置、角色身份、`review_frames` 握点 |
| `design/<ID>/clips.json` | 动作分段；“待辨认”的段要看总图整理，每个原始帧位恰好出现一次 |
| `design/<ID>/brief.json` | 访谈结果、模块选择、玩家原话 |
| `design/<ID>/production.json` | 小样用哪些动作、玩家确认、冻结的动作、握持复核记录 |
| `design/<ID>/stage.json` | 阶段、每组四级状态、自动修复记录、要问玩家的事 |
| `design/<ID>/motion/` | `dnfmodel motion` 的报告和证据图 |
| `design/<ID>/sheets/<批次>/` | 动作表参考、提示词、原图、切分和导入记录、检查图 |
| `design/<ID>/workbench/issues.jsonl` | 工作台问题单 |
| `materials/<ID>_source/` | 原版整理结果、小样参考、原版逐帧 |
| `output/<out>/native_frames/` | 成品帧 |

`dnfmodel patch <ID> <子命令>` 可以调用历史工具（`review-plan`、`check`、`board`、`anim`、`stats` 等）。直接绘制的工程**不要**运行 `sheets-draw`、`resize`、`final`，它们依赖外部收费出图命令和旧的制作记录，`final` 还会重算调色板、覆盖已修好的帧（Gemini 猫娘曾因此让 9 帧已通过的待机变色，历史记录 gemini_fighter_v05）。

## 历史经验

更细的方法（短循环派生、局部重画、改手表、锁脚、比例校正）见 [kit/production.md](kit/production.md)、[kit/prompts.md](kit/prompts.md)、[kit/patch_json.md](kit/patch_json.md)、[kit/acceptance.md](kit/acceptance.md)。它们是在几个做完的工程上验证过的做法，里面的命令用 `dnfmodel patch <ID> ...` 调用，其中依赖外部出图的命令不适用于直接绘制工程。
