<!-- 由 scripts/build_dnfmodel_skill.py 生成，源文件 .claude/skills/dnf-character-patch/references/production.md -->
# 人物动作制作参考

从[主流程](https://github.com/l1veIn/dnfmodel/blob/main/.claude/skills/dnf-character-patch/SKILL.md)按阶段进入本页。生成提示词和动作表字段见[提示词与表结构](prompts.md)，补丁项目字段见[配置说明](patch_json.md)，交接前走[验收清单](acceptance.md)。

## 原版盘点和分段

玩家从一张图开始时，先走仓库根目录 AGENTS.md 的流程。新角色建项会完成下述资源核验、建项、合成、分段和登记所需的主要步骤。新工程按完整动作审小样，先交待机与跑步的工作台链接。下列命令供其他职业和需要更细控制的场景使用。

```powershell
& $PY $K survey swordman atequipment
& $PY $K init <新项目ID> swordman atequipment sg --weapon=katana --stem=<A_包名前缀>
& $PY $K <新项目ID> composites
& $PY $K <新项目ID> repeats
```

以上是女鬼剑的参数示例。命令中的尖括号是占位，执行前换成实际值。资源库职业名用 `swordman_at`、`gunner_at`、`mage` 等写法。用 `scripts/dnf_kb.py class <职业>` 找装备、职业附加外观、技能包和切入，用 `draw <职业>` 查图层深度。`init` 生成初稿，缺 z 值时会退回猜测，须看 `contact_all.png`。女鬼剑白袜曾被猜测顺序压到皮肤下，默认帽也可能盖住整张脸；女法师曾在去拖影时丢鞋。看起来缺肢时先查官方原始图层。官方不同骨架例如女鬼剑 222 帧的路径不做透明覆盖。皮肤包和装扮包都要盘点，见打包阶段的异骨架核对。武器层在人物工作台是检查用叠图，实际前后遮挡还需实机核对。

- 女格斗可用 `survey fighter equipment`，`init <项目ID> fighter equipment ft --weapon=knuckle` 会先给出 `arm_end`，按实盘改为 `weapon_center`，核对选中的原武器层与参考配置。`patch.json.weapon` 控制对齐参考，多武器切换另配 `design/<项目ID>/workbench/character_preview.json`。本地 Gemini 参考为 `design/gemini_fighter_v05/patch.json` 及同目录的 `workbench/character_preview.json`。
- 按动作写 `clips.json`，同一动作拆成几张表时赋同一个 `action`。每个主骨架帧槽只归一段，保留原编号。启用 `pose_ref` 时，动作图和对齐用灰素模，审核继续保留完整原版合成。
- `repeats` 给出候选，确认动作语义与武器握点适合后才写 `reuse.json`。复用成品也保留目标帧槽。看起来重复但握点不同，先核对真实武器和误识别，例如龙娘握点落到刀尖拖光。
- 在 `design/projects.json` 登记项目、所有 `designs`、`current` 和 `npk` 前缀。重开设计目录时保留工作台问题单及已有的资产、Buff 配置，并更新项目关联。非生成 journal 统计的确认费用可写入 `costs`。

参考 [资源库](https://github.com/l1veIn/dnfmodel/blob/main/kb/README.md) · [早期整身替换和叠层](https://github.com/l1veIn/dnfmodel/blob/main/docs/fatfish_research_summary_2026-10-24.md#完整-npk-的叠层问题与-v02-修复)

## 母版和小样

```powershell
& $PY $K <项目ID> measure
& $PY $K <项目ID> master-refs
& $PY $K <项目ID> master-draw <母版名>
& $PY $K <项目ID> proportion <母版名>
& $PY $K <项目ID> small <母版名>
```

- `standing_frames` 取原版自然垂手站姿，`init` 给的 `[0, 3]` 只是初值。灰素模的下巴、肩、垂手拳头、胯、膝、踝作为读数基准，耳朵和呆毛不算头长。提示词数字只是输入，按叠图和原尺寸小图复测实画。总身高相同也可能是大头短臂，尤其影响高踢和举拳。
- `master-refs` 会读取 `character.reference_image`。只有文字设定时，先按其制作或选定一张可追溯的整身概念图，填好参考路径与来源。已有三视图就用来核对服装大轮廓和身份色。把保留、简化、改动、去掉的特征写进差异表，请用户确认造型。只修一个设计点时可用 `master-edit <新名> <来源名>`，把已选母版作为唯一图像参考。大附件需要在样片留足边距。
- 优先做待机、走路、跑步、普通跳跃和代表性握持样片。按[动作复核顺序](motion_review.md)在游戏尺寸叠原版武器连播，精修脸和身形、远手后摆、支撑脚、起落衔接与附件惯性，确认后再排剩余动作。跑步和翻转可能同为每帧 100 毫秒，按动作用途和实际停留时间分配精力。
- 对照暗背景下的配色。浅色或低饱和角色按样片调 `grade`、`ink`、`sheet_style`。深底浅纹先看是否需要 `clean_whites`。
- 少量小样只在样片配置中加入要试的表与依赖，用 `final <段ID> ...` 生成对应 native 帧，再用 `board`、`anim`、`grips` 按实际已有的帧位出对照。只渲几个动作时，全量 `check` 会列出待切段。开启 `partial_review` 的项目可直接在工作台复核整组完成的小样。旧项目用单独的小样分段配置。`final` 指定段时，派生、锁定、复用和过审快照仍按项目配置运行，样片使用独立输出并只配置样片可得到的组和源帧。
- 开始付费前读 `cost` 并结合样片估算。历史价格仅作量级参考。批量用 `sheets-draw --budget=<美元>`，按同一项目顺序运行，避免多个绘制进程同时写 `parts/journal.json`。失败见 journal 的 `error`，不因反复失败继续消耗预算。

母版比例实例见本地 Gemini 记录 `docs/gemini_fighter_v05.md`。 [造型差异造成的返工](https://github.com/l1veIn/dnfmodel/blob/main/docs/gpt_dragon_slayer_v02.md)

## 动作表和局部修复

### 出表和定位

```powershell
& $PY $K <项目ID> sheet-refs <表名>
& $PY $K <项目ID> sheet-draw <表名>
& $PY $K <项目ID> sheet-cut <表名>
```

- 表按动作分，以格子接近姿势的宽高比为准。逐格写朝向、前后肢体、哪只手动和松散物的方向。先看生成的参考和 `poses_<表名>_marked.png`。灰素模保留前后肢体的明暗，尽量不让原版辫子、衣摆或拖光进入姿态依据。
- `sheet-cut` 按完整人物归属格子，保留边距。碰到整张表边缘或日志有裁切警告时逐帧检查，确实缺像素才扩大 `pad_x`、`pad_y` 再画。缺脚、缺拳先沿原版图层、生图原图、HD 裁片、native 检查。更换参考合成前若要重切旧表，保存旧表用的 `zoom`。所有修复完成后从高清源缩到游戏尺寸，避免反复缩放。
- 粗查同表与相邻表的比例。原版头、躯干稳的走跑段可设 `"anchor": "head"`；头顶有角或飘发时扩大 `anchor_px` 让脸参与。少数帧腿短先判断是下半身局部问题还是全表尺度问题。必要时只修腰以下，避免整帧缩放引起头大小跳变。
- `stats` 的高度比和 `sizes` 的面积换算只用于找异常。快速翻转、飞跃和攻击过渡中，人物完整、握点正确且连播无明显闪跳时，保留略大的单帧。遇到倒立时手比脚低等情况，可在 [`clips.json`](prompts.md#clipsjson) 单独标记该段 `"free_pose": true`，避免自动落地移走已经对准的手。
- 直立姿势的握点呈现整表系统性偏差时，可在 `final` 后运行 `fit-scales`。它会把修正系数乘到原系数上，**直接写入 `frame_scales.json`**，采样和写入都跳过 `free_pose` 段、`keep_frames` 和 `hand_fixes.json` 登记的槽。先保存旧系数，检查差异和整段 `clip_scales.json`，避免重复缩放。确认后依次执行 `resize`、`final`。`resize` 会重算受影响段内的定位，连相邻帧一起检查。
- 极少数动作表难表现的大幅翻滚或布料展开，可试短段 H3，用 `video-gen`、`video-pick`、`unfreeze` 选帧和去僵帧。仅在直立视频段整体偏高时考虑 `match-sizes`，它会改写符合条件的视频段的选片记录，跳过 `free_pose` 段。调整后重跑 `final`。人物的历史视频试验见[早期大肥鱼复盘](https://github.com/l1veIn/dnfmodel/blob/main/docs/fatfish_research_summary_2026-10-24.md)。

### 握点和局部重画

1. 生成前用 `hands targets.png` 和有 `mark_grips` 的参考图，把圆点与原武器叠看。手枪常用 `visible_skin`，长柄或太刀常用 `arm_end`，手套挡肤色时用真实柄缺口校核 `grip_fallback` / `grip_gap`。拳套、指虎等用 `weapon_center`，组合武器块找拳心，`b/c` 不能直接按左右手解释。后背非持握刀、刀身交点、脚上的假点写入 `hand_overrides.json` 的 `ignore`，错误握点用 `grip` 校正。双持需要看两个点。
2. 用母版和实画表的手部 RGB 校准 `skin_rule`；颜色接近时才考虑 `graft_hands`。长武器默认用原画手。女法师较淡肤色曾让 62 帧握杖动作只识别到 6 帧。法杖柄原留给手的空隙、太刀按原身形挖掉的遮挡区，需要分别检查手宽和武器层；后者若要按新长裙重做，先确认涉及的武器范围。
3. 握点、足点和露底像素用于找问题。先看原尺寸下的肢体轮廓和遮挡。只有一两像素的边缘缺口时，回到干净原稿，沿原线条用该角色自己的颜色逐像素修边。腕、肘、腿、鞋或袖的结构错位时，局部重绘这段形体，保留正确的脸、头饰和躯干。用 `handfix-refs`、`handfix-draw`、`handfix-apply` 制作改手表，姿势或朝向错则用带 `replace` 的修复表重画。重画处关闭对应自动贴合，旧改手表覆盖新修复时给旧条目设 `skip`。允许整身刚性平移和出图时整帧一次等比缩小。局部拉伸、挤压、网格变形与按原皮蒙版自动扩色属于旧做法。
4. 贴回高清源时用对齐脚底**前**的 `offset_before_ground`。`final` 默认依原版轮廓底部校正位置，`free_pose` 段跳过这一步，仍需核对握点。重复对齐在 Gemini 骑乘中曾造成约 13 像素偏移。`sheets-cut` 会重建 `hd/`，重切后按顺序补跑改手表、骨架和派生生成。日志中的手部偏差在锁定前采集，最终以应用锁定后的成品叠武器为准。

### 短循环和派生

| 原版实际怎么动 | 当前方法 |
|---|---|
| 脚踩实，身体在动 | 锁脚踝以下（`holds.json` 的 `feet`）；原版仅轻微整身摆动时，用一格成品加 `from_slot` 与 `"micro": "source"`，按对应原版位移生成。停顿从 `moving` 确认动区。 |
| 身体稳定，仅衣发或尾巴动 | 同一底图生成局部变体，再用 `loose` 锁人体。按需要加 `head_lock` 保护脸和头皮；尾巴经过腿时检查旧尾残留和接缝，必要时调整自由区或用 `free_nonskin_below`。 |
| 身体几乎不动，仅一只或两只手臂发力 | 用同底变体，逐帧给本帧握点，按需要用 `diff` 保留与握点附近连接的差异；动区可分离时也可用 `rig-*` 只驱动手臂。核对前后臂、肘方向、喇叭袖和举拳时的脸部遮挡。 |
| 全身连续小幅变化 | 先同表画 2–3 个透视清楚的关键帧，再用改手表变体按帧指定 `from`，从父帧派生，逐格写动作变化和本帧握点。Gemini 骑乘击打定版采用这条路线。 |

`holds.json` 的局部锁定优先搭配同底派生。`head` 有接缝风险，仅在局部头位明确并用最终游戏尺寸验证时采用。Gemini 跪姿终修复用了邻近父帧的头并禁用了头旁举拳的自动拉伸。整身 `phase`、无原版依据的像素摆动和硬拼独立画面是历史试验。有关具体字段，读项目配置和 `scripts/kit/holds.py`、`scripts/kit/handfix.py`、`scripts/kit/rig.py` 的文件说明。

## 合成和工作台复核

```powershell
& $PY $K <项目ID> check
& $PY $K <项目ID> final
& $PY $K <项目ID> board all.png 0-40 12
& $PY $K <项目ID> hands closeup.png 6-35
& $PY $K <项目ID> grips grip.png 13-22
& $PY $K <项目ID> anim walk.gif 13-22
```

`check` 要看输出中的缺帧、重复分段、缺选片与旧段目录，退出码不能单独证明通过。专项流程直接输出 PNG 时，用项目校验核对帧槽、透明度、快照和装备，免走选片步骤。`review-plan` 只读查看复核顺序，`moving` 看原版动区，`colors` 查色偏。按正常节奏看连续相位、原尺寸可读性和包外武器。真实原版重复帧允许静止。

按 [README 的本地启动说明](https://github.com/l1veIn/dnfmodel/blob/main/README.md) 准备环境，在仓库根目录运行 `& '.\打开补丁工作台.cmd' --no-browser`，用实际返回的本机地址。从项目审核页逐组对比，核对该页的项目、候选版本、问题定位和实际读取的帧。人物工作帧来自当前配置的产物目录，附加资源通常读候选 NPK 或独立配置。若已准备 ANI 数据，技能台可从工作区、已安装或官方回退来源取帧，用于对照。新帧不显示先查配置的 `version` / `out`、问题事件的版本和浏览器刷新。原版与新版一起抖时先查图集裁框和缓存。

- `issues` 显示待修项和两套编号。用户从 1 起算，CLI 与问题单 `frames` 从 0 起算。ANI 页面另有显示帧号和时间步。动手前把相邻帧也对上，例如 Claude 用户第 44 帧对应工具 43。
- 聊天反馈首次提出且没有编号时，先在工作台建立对应问题。`issue-note <编号> "说明"` 给已有问题加附注。修完后刷新并验证工作台实际读取的是候选的帧版本，复核受影响及相邻帧，再用 `issue-fix <编号> "已做的修改"`。用户确认后记录通过，技术检查通过仍可处于待用户复核。
- 通过即把已认可的 `native_frames` 复制到独立快照，保持时间戳，填进 `keep_frames.from` 和 `frames`。遗漏时可从已安装的匹配版本 NPK 回取原帧。新修复存进 `hd/` 或配置，`final` 对未锁帧重算调色板，直接修 native 的临时像素也会被覆盖。
- 新项目在 `design/projects.json` 登记，沿用共享工作台审核页和问题单。快速动作先连播，细看蓄力、定格、收招及发现异常的帧。局部修复对照原版、修前和修后，确认未动区域的像素、脸和附件轮廓以及相邻帧衔接。历史项目的 `review-page` 和 `review.json` 可用 `scripts/workbench/issues.py <项目ID> import-review` 导入。

[工作台设计](https://github.com/l1veIn/dnfmodel/blob/main/docs/workbench_design.md) · [技能特效对照](targeted_release.md#技能特效按演出验收)

## 打包安装和交付

| 场景 | 出包方法 |
|---|---|
| 新人物基础包 | `build` 输出人物 NPK、回读记录、对照页及开发 ZIP。说明文件按 `docs/<out>.md` 命名，需要时先写好再构建。 |
| 完整成品重做人形 | 提升版本与输出目录，必要时另建设计目录并继承问题单，用 `build-over <经过核对的完整 NPK>` 替换主骨架皮肤条目并校验继承。需要全部新 native 帧。先核对帧槽、部件和继承资源的角色身份，新造型不兼容的切入或技能人物按约定另做。 |
| 冻结旧包仅修少量帧或静态目标 | 从已验证的完整包走专项增量，明确路径和帧槽白名单。Claude、龙娘早期直接修 native 的冻结成品沿这条路径继续修。全量 `final` 会覆盖那时的专项修订。本地 Claude 单帧增量记录见 `docs/claude_gunner_v11.md`，使用实际保留的基包与新输出，旧版本命令只作案例。共享界面和静态一觉入口见 [附加资产](effects.md)。 |

- 基础人物包要逐路径查包内无已识别的异骨架装扮。通用 `build` 从皮肤包帧数推断异骨架，可能漏掉只出现在装扮包的不同骨架。女格斗早期曾在基础包构建后按清单去除 87 条异骨架装扮再回读。遇到类似情况，先根据各部件盘点建立明确排除名单，在独立输出里修正成包并验证名单全数缺席。本地 Gemini v01 记录见 `docs/gemini_fighter_v01.md`。
- 回读实际成包，检查路径、帧槽、坐标、alpha 与可见 RGBA。继承项核对 payload，稳定基包和成包分别记 SHA-256。只留一个目标人物版安装，保留旧包或已认可稳定包供回退。安装前游戏退出且收到授权；同版本覆盖先归档现有文件。安装后比较实际路径和 SHA，记录回执，以及待用户验证的时序、遮挡、触发、混合与分支。
- 分享包以本轮确认并回读的候选组件为准，其中放 `ImagePacks2/<NPK>`、纳入交付的 `Video/Character/Cutscene_buf/*.bk2`、带 UTF-8 BOM 与 CRLF 的 `使用说明.txt`。实际 ZIP 核对成员清单、重复路径、CRC 和安装文件 SHA。每个 Buff 成员绑定本次确认的成片 SHA，并从 ZIP 取件解码回读。游戏更新可能复原已安装的 Buff，若从当前安装取材先重算游戏目录的 SHA。说明范围、安装、卸载或回退、授权来源和实机状态。全屏多帧切入影响包体和运行内存，分类核算按唯一 payload 偏移去重。 [分享包回读步骤](targeted_release.md#buff-成片与分享包回读)
- 交付时列出候选或发布版本、对照页、审核与安装证据、实际费用、已知限制和回退入口。工作台通过、文件哈希一致和用户实机观察各自有独立证据。

本地回读与回退实例见 `docs/stable_1_0.md`，Gemini 分享包范围见 `docs/gemini_fighter_v05.md`。
