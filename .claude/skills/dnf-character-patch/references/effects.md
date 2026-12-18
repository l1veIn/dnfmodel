# 技能美术、觉醒演出、界面立绘与 Buff

按任务范围盘点主包以外的素材。先确认资源路径、帧号、原生画布和加载范围，再决定画法及验收入口。

指定装备生效、多武器载荷复用、成套特效叠层及分享包逐成员回读见 [指定装备与分享包工艺](targeted_release.md)。

| 内容 | 当前做法 |
|---|---|
| 武器、道具、机器人、召唤物 | 实体按动作表重画，纯光效按需要调色并保留原 alpha；确认枪口、喷口和光效对位 |
| 技能中的人物（如 `awakebody_*`） | 用同一角色母版按原版姿势重画，逐帧对照技能人物与配套光效 |
| 横条、斜带等低运动演出 | 关键帧结合原版遮罩参考，逐帧适配开合及出入场 |
| 全屏连续演出 | 完整画布首帧生成连续视频，抠图并采样至官方帧数，整段播放检查 |
| 一觉静态特写 | 按转职独立创作，显式映射静态 IMG，在完整透明画布摆放，按新边界重算偏移 |
| 创建、转职、二觉界面、PK、冒险团头像 | 跨职业共有 IMG 统一打为共享附加包，显式映射职业帧并保护非目标帧 |
| Buff 视频 | 固定主视觉加局部变化，编码透明 Bink 1，回读后按实际目标文件 SHA 核对安装状态 |

分别记录成包回读、工作台审核、安装文件核对和用户实机确认。实机确认只覆盖用户实际反馈的版本与资源。助手不启动游戏。

## 先摸清资源

- 工作台的 ANI 技能台可用已有来源组合人物、武器、特效和召唤物，并提供 IMG 0 基编号、页面显示用的 1 基帧号及 ANI 时间步。按来源证据区分已关联演出、条件素材和单 ANI 素材。当前国服 `Script.pvf` 尚未解析，历史社区数据的时序、挂接和分支仍须实机核对。本地实现记录见 `docs/ani_workbench_v03.md`。
- 技能特效在 `sprite_character_<职业>_effect*.NPK`，切入图在 `sprite_character_<职业>_effect_cutin.NPK`（已确认十个职业都有）。女枪手的召唤物还在 `sprite_monster_gunner*.NPK`，其他职业这种包很少，要按内部路径搜。
- 职业和技能的对应先查资源索引和已关联 ANI，再用实际 IMG 引用、原图和内部路径交叉核对。把只依据文件名或图像推定的映射写成“推断”。`at` 前缀是定位线索，没有女版分支的资源可能男女共用，按已核实范围汇报影响。
- 按精确路径检查 `(18)`、`(tn)`、`_event` 等变体。逐条核对用途和原数据；同阶段且画面相同的别名可以共用一个载荷，NPK 按载荷去重。

女枪手的统计：253 个包、3968 个 IMG、45722 帧。工具：

```
& $PY scripts/survey_gunner_effects.py          # 解码全部特效包，写 output/gunner_fx_survey/survey_raw.json 和缩略图
& $PY scripts/survey_gunner_effects_report.py   # 可筛选的清单页和 CSV。其中转职和技能名表是手写的
```

## 格式

- 特效 IMG 97% 是 V5（DXT 贴图集），`dnf_resources.ImgArchive` 读不了。`scripts/survey_gunner_effects.py` 里的 `V5` 类可以读，结构见其中注释和 `tools/vendor/ExtractorSharp` 的 `FifthHandler.cs`。
- 替换时写 V2（32 位）即可，帧数和链接帧要和官方一致，道具的 `x`、`y` 也不要动。V5 写回工具还没有。
- V2 比 DXT 占内存多得多，小道具没关系，大图要算账（下表是全部帧按 32 位与官方贴图集的对比）：

| 包 | 官方贴图集 | 32 位 |
|---|---:|---:|
| `flamethrower` | 1MB | 4MB |
| `satelaser` | 6MB | 49MB |
| `atgxstardust` | 102MB | 585MB |
| `atcrimsongarden` | 166MB | 854MB |

- 整包重写大特效和切入图前先考虑这一点。v05 加入 11 套切入图和大招人物帧后，NPK 从 32MB 增至 217MB，大部分是切入图。
- 必须用 `write_shared_npk`（`scripts/gunner_props_build.py` 或 `kit/release.py`）：人物补丁里成千上万个路径是同一张空图，不去重时 v03 是 78MB，去重后 32MB。
- 专属资源可增量并入人物 NPK，跨职业共同加载的界面 IMG 用独立共享包。以冻结且已校验的完整 NPK 为基底，按显式目标修订并回读。核对路径唯一、帧数、链接、画布、偏移、源 PNG 的 alpha 和可见 RGB，以及所有非目标载荷逐字节相同。`scripts/gunner_props_build.py` 的 `BASE` 是历史女枪工具的基包入口，重用前核对版本和输出路径。

## 选模型

以下是女枪样片的历史账单（1:1 除外都是 2K、high 画质）。新批次先查 `s65535.py models`、`pricing`，再看样张和实际回执。

| 模型 | 单价 | 情况 |
|---|---:|---|
| `gpt-image-2` | $0.038，1K、2K 同价 | 道具和机器人吻合度不输 2.6（0.940 对 0.915、0.882 对 0.881、0.916 对 0.918）。默认透明底 |
| `gpt-image-2.6-sunburst-native` | 16:9 $0.20，3:2 $0.29，1:1 2K $0.41，1:1 1K $0.21～0.23 | 发光和层次最好，人物还原最稳 |
| `gemini-nano-banana-2.1` | $0.15 | 吻合度 0.930，偏暗，只出 JPEG |
| `gpt-image-2-eco` | $0.15 | 吻合度 0.893，有杂点，比 `gpt-image-2` 贵还差 |

- **道具和机器人用 `gpt-image-2`，人物用 2.6。** 大小姐 `reload` 表对比：`gpt-image-2` 手的位置接近，但袖子变披风、头发盘起、领子变小。人物只测过这一张。
- 2.6 的 1K 方图每像素最贵，为省钱选它是错的。
- 道具提示词写清它是游戏美术资源，并具体描述形状、材质、配色及要画的部件。先验证代表格，再批量出图。
- 价格表和账单对不上（表写 `gpt-image-2` $0.049，账单 $0.038），以账单为准。
- `gpt-image-2` 不理会洋红底的要求，返回真透明。切图时判断透明通道（`cut_key` 已处理），否则分数会错得离谱，第一轮曾从 0.94 算成 0.62。

## 道具和机器人

工具是 `scripts/gunner_props.py`，配置是 `design/gunner_props/families.json`：

```
& $PY scripts/gunner_props.py plan [family ...]       # 不花钱：帧数、复用、表数
& $PY scripts/gunner_props.py masters [family ...]    # 设计图，看过再继续
& $PY scripts/gunner_props.py sheets [family ...]     # 余额低于 $2 自动停
& $PY scripts/gunner_props.py cut [family ...]
& $PY scripts/gunner_props.py board <family ...>      # 上官方下新画
& $PY scripts/gunner_props.py redo <family> <表号> <版本> "<更正句>"
& $PY scripts/gunner_props_build.py                   # 写回官方帧序、发光调色、合并 NPK
& $PY scripts/gunner_props_preview.py                 # 动图对照页
```

`families.json` 每个 family 是一组外观相同的物件：

| 字段 | 说明 |
|---|---|
| `sources` | `包/IMG`。`ROOT` 是不带后缀的特效包，其他别名见脚本的 `PACKS` |
| `item` | 物件的外观描述，写清每个部件的材质和颜色 |
| `master` | 已有设计图时直接用 |
| `design_from` | 借用另一个 family 的设计图，同系列产品不必各画一张 |
| `person` | 含人物，改用 2.6，一张表最多 9 帧 |
| `original_ids` | 这些帧保留官方原图（如整帧是光效） |
| `recolor_ids` | 这些帧调色，不用新画（如能量条） |

要点：

- 换色不能代替重画：实色道具自动换色发脏发锈，只有发光层适合。
- 先看实际要画多少：形状相同的帧自动复用，单色闪光帧保留原图。女枪手约 1060 帧只需新画约 650 帧。
- 模型会保留格子顺序，但不守间距，所以**按画面空隙分格**（`boxes_from_gaps`），再按轮廓框缩放对位（`fit`），不能按格子坐标切。这一步把 `rolling` 的吻合度从 0.41 提到 0.81。
- 一张表放不下太多大帧。按最大边：40～90px 放 36 格，180px 放 25 格，290px 放 16 格，430px 放 9 格，再大放单帧。
- 只画局部的表要写清，否则模型会补全：步行机的炮管表被画上了身体和腿，要加 `Do not add a hull, do not add legs`。
- 半透明的鬼影帧按官方 alpha 淡化，否则闪现时是实心的。
- 对齐炮口、喷口和能量发射点，保留原版几何、配套图层和动作帧序。实体彩色结构、纯光效和微型碎片分别登记处理方式。
- 洋红在浅色内部渗成粉色时，提高绿色；在边缘时才减红蓝。全部减掉会让奶油色和能量核变灰。
- `np.roll` 对位会把出界的像素绕到对边，形成细小横杠，要清掉。

### Logo

- 14px 的星芒在游戏里只是一个点，要 20px 以上，并放在干净平面上。30px 以下的小件不放 logo，靠配色和发光眼表现。
- 星芒当主标，形状在小尺寸下耐看。文字只上大件。
- `A\` 沿弹体旋转后看着像 “AI”。字形没错，但用户要有这个预期。
- 用了官方标志就只能自用，写进说明。

### 配套发光层

橙色机器人发蓝色激光会不搭。`gunner_props_build.py` 的 `glow` 把 `GLOW_PACKS` 里冷色占比过半的 IMG 按明度映射到橙色。映射用明度，不用最大通道，否则饱和的蓝全变成奶油白。

## 大招人物帧

- 切入图之外，官方人物还藏在特效包里：`awakebody_*`，以及 `dday_body_*`、`add_body_*`。这些帧帧小，和人物表同样处理。
- 文件名不全叫 `awakebody`，要连同看图。`athalo` 属于女医疗，靠里面的 `awakebody_paramedic_0000` 才认出来。
- 吻合度只有 0.5～0.7 是正常的，长裙和紧身轮廓本来就不同。这类帧靠眼睛看 `board`，不靠分数。
- 设计图一定要先看：这是形象第一次摆出大招姿势，错了后面整组都错。
- 大招帧的光效位置沿用官方，人物变宽后可能对不准，告诉用户要看。
- 在工作台核对技能人物、光效、召唤物的组合，并登记真实关联和缺少的运行分支。Claude v08 的机械工厂、RX 系列和斗志机器人可参考 `docs/claude_gunner_v08.md`。Gemini 四转职的 204 帧技能人物见 `docs/gemini_fighter_v01.md`。两者的技术或预览记录按各自版本引用。

## 切入图

### 按演出形式选画法

- **全屏连续演出**用角色首帧生成连续视频，再抠图、采样到官方帧数。看整段的镜头、身份、出入画、透明边缘和节奏。Claude v04/v05 用关键帧加光流做三觉，静帧检查通过后仍收到用户实机问题反馈。v06 的五套 `*_neo` 改为连续视频，记录为离线检查。
- **横条、斜带等以遮罩开合为主的演出**可用完整人物关键帧加官方逐帧遮罩参考，保留各阶段停留和消退。含旧人物轮廓的 alpha 不能当所有新画的固定遮罩。局部裁片可随新构图变化，保留官方全画布、帧序、链接和空帧语义。
- 按转职与觉醒阶段核对精确路径、素材来源和逐段播放结果。龙娘 v06 的二三觉覆盖齐全，五个二觉却复用了三觉源；v07 修成五组独立二觉，同阶段官方 `(18)` 别名继续使用对应演出。见 `docs/walk_and_cutin_repairs_2026-11-10.md`。

### 连续视频的复现入口

以下是 Claude v06 的 65535 Grok 首帧视频实例，五组为 `launcher_neo`、`spitfire_neo`、`mechanic_neo`、`ranger_neo`、`paramedic_neo`。其他项目以审计出的实际路径和范围为准。

工具 `scripts/gunner_cutin_video.py`：

```
& $PY scripts/gunner_cutin_video.py run 1 launcher_neo:0:6 spitfire_neo:4:5    # 名字:关键帧号:秒数，并行提交、收取
& $PY scripts/gunner_cutin_video.py collect <名字> [attempt]                     # 断线或超时后只收取，不重复提交
& $PY scripts/gunner_cutin_video.py cut <名字> [attempt]                         # 抠图、采样到官方帧数、对照图和动图
```

`gunner_props_build.py` 的 `VIDEO_CUTINS` 指定哪些切入图用视频帧。

做法和实测：

- **首帧垫成整张 16:9 画布**（关键帧放到它在画布上的位置，空白处填关键帧自己的洋红）。视频的边就是屏幕的边。第一次直接用关键帧的 3:2 窗口，视频比画布窄，头发摆出去时在屏幕中间切出直边，白花 $1.56。
- 填充色要取关键帧自己的洋红，纯 `255 0 255` 和它略有差别，会留一条色带。
- 此次 1080p 账单为 $0.52 一秒，生成约 30 秒一段。
- 返回 1920×1088，多出的 8 行是画面不是填充，整帧缩放回画布即可，不要裁。
- 洋红底抠图干净，5 套都没有洋红残留。
- 时长按约每秒 8 帧估（23 帧给 3 秒，48 帧给 6 秒），24 fps 视频均匀采样到官方帧数。实际节奏要实机确认。
- 提示词写清动作起止，比如“结尾冲出右侧画面”“结尾后撤下沉”，模型能照做，结尾和官方节奏也对得上。写“锁定镜头”时模型仍会略微推近。
- 每次提交前写 journal，断线后用 `collect` 按任务号取回，不重复提交。

参数如下，摘自 2026-10-22 存档的官方说明（`design/fatfish/grok_walk_v01/evidence/grok-video.json`），动手前重新查 `s65535.py models`、`pricing`，可能已变：

| 模型 | 分辨率 | 比例 | 时长 |
|---|---|---|---|
| `grok-imagine-video-1.5-preview` | 480p、720p、1080p | 1:1、16:9、9:16、4:3、3:4、3:2、2:3 | 1～15 秒 |
| `grok-imagine-video` | 480p、720p | 同上 | 1～15 秒 |

| 模式 | 输入 | 最高分辨率 | 对切入图的意义 |
|---|---|---|---|
| 首帧（`first_frame`） | 一张图 | 1080p，仅 1.5 | **首选**：可直接用 v05 已画好的关键帧（`output/gunner_cutin/<名字>/raw/`），运镜用文字描述，要求不严所以够用 |
| 参考图（`reference`） | 最多 7 张 | 720p | 和首帧互斥 |
| 视频编辑 | 视频，最长 8.7 秒 | 720p，继承原视频 | 也许能跟住官方运镜，没测过。首帧效果不好时再试 |
| 续写 | 2～15 秒视频 | 不可选 | 续写部分 2～10 秒 |

Claude v06 当时的实测与接口记录：

- 三觉切入图的画布是 1067×600，正好约 16:9。720p 已高于它，1080p 只在放大裁切时有余量。
- `s65535.py` 没有视频命令，要自己 POST `/v1/tasks`（`kind: "video"`）。可参考 `scripts/fatfish_grok_walk.py`，它用 `seconds`、`resolution`、`input_mode`、`input_reference` 提交，再轮询结果。
- 账单：`1.5-preview` 720p 4 秒 $1.16，1080p 3 秒 $1.56、5 秒 $2.60、6 秒 $3.12（$0.52 一秒）。**审核不通过扣 $0.02**，和图片被拒免费不同。
- 现有 `kit/video.py` 的 H3 是 512 方形、锁定镜头（提示词写了 `no zoom`），为精灵设计，切入图用不上。
- 曾经的 Grok 样本（女法师走路）当时输入的是 128px 最近邻放大的图，所以不能据此判断它的高清能力。

v06 当时的离线检查：

1. 流畅和人物还原：离线看 5 套都兼顾了。细节有轻微漂移（领子、耳饰、头发变宽）。
2. 透明部分：接口没有 alpha，但洋红底抠图对 `launcher_neo` 后段的小人和能量喷发、`spitfire_neo` 的远景都干净。
3. 时长：按每秒约 8 帧估，**待实机确认**节奏快慢。偏差大时按比例改秒数重做。
4. 内存：全屏帧 32 位写回，v06 的 NPK 约 230MB，**待实机确认**放大招时是否卡顿。

当时调查过的其他模型（未用于 Claude v06，当前供应及价格以 `models` 和 `pricing` 为准）：`seedance-2.0-native`、`seedance-2.5-native`（720p、1080p，按秒计费，表上 $0.8、$1.2 一秒）；`veo-omni-3-1`（固定 8 秒，$0.8～2）；`veo-omni-flash`、`veo-omni-flash-edit`（固定 10 秒，$1～2.8）。

### 拼帧版留下的可复用知识

- 11 套切入图的结构：半身像（`mechanic_neo`）、飞行跟拍（`spitfire_neo`）、斜带（`freyja`、`optimus`）、长条（`stormtrooper`、`crimsonrose`）、全屏特写（`launcher_neo`、`paramedic_neo`、`ranger_neo`）、带故障特效（`coronis`）。`paramedic` 只有 1 帧静图。
- 官方人物出现的帧要逐张看，容易漏：`ranger_neo` 第 21～24 帧、`crimsonrose` 第 4、5 帧都一度留着官方人物。
- 关键帧的参考图不能传另一张关键帧当设计图，模型会跟着它的构图走，特写全画错。女大枪第一轮因此白花 $1.6。
- 关键帧要选人物最完整的一帧再放大，不要选被屏幕切掉的一帧再缩小，否则切口会露在屏幕中间。
- 切入图的帧矩形可以和官方不同（`x`、`y`、宽高按新画的范围），画布不变。按官方矩形裁会切掉新画多出的部分。v05 就是这样写的，实测没有因此提出问题。

## 断网和重试

提交前写 journal，记录任务、来源与实际回执。下载中断时优先按回执任务号收取。若任务号缺失，查 `s65535.py tasks --page-size 100`，按提交时间及输入定位，同提示词的多个结果用本地哈希核对。确认原任务失败或未提交再重试，避免重复付费。

## 换一个职业要改什么

这些脚本还没有参数化，是按女枪手写的。先复制，再改开头的常量：

| 脚本 | 要改的 |
|---|---|
| `survey_gunner_effects.py` | `OUT`、`EXTRA`，以及 `main` 里的包名前缀 |
| `survey_gunner_effects_report.py` | `KNOWN`、`REDRAW` 和优先级名单 |
| `gunner_props.py` | `CFG`、`WORK`、`STYLE`、`IDENTITY`、`PACKS`，以及 `source_key` 的包名前缀，提示词里的设计语言 |
| `gunner_props_build.py` | `OUT`、`BASE`、`NPK_NAME`、`FX`、`GLOW_PACKS`、`CUTINS`（不含切入图时设为空），颜色 `STOPS` |

## 一觉静态立绘

- 查 `sprite_interface_skillcutscene.NPK` 的 `sprite/interface/skillcutscene/<前缀><转职>.img`。女枪手前缀 `atgunner_`，女鬼剑 `ghostf_`，女法师 `mage_`，其他见 `scripts/workbench/categories.py` 的 `PREFIXES`。按转职列出普通、`_event`、`(tn)` 等实际静态路径白名单。逐条核官方帧数，按用途核对跨职业同名和同目录动画。
- 按官方整幅透明画布制作和预览。一觉漫画升级的画布是 415×339，高清原画等比缩放、居中贴底。旧版对照按其原 x/y 还原到整画布。新图用 `frame_mode: canvas`、`allow_geometry_change: true`、`fit_to_canvas: false`，按 alpha 裁片重算新 x/y。再叠旧裁片偏移会错位。
- 固定基包 SHA，对显式静态路径运行签名 stage 和增量打包。实际解包检查完整画布的 alpha、可见 RGB、裁片坐标和非目标载荷。漫画升级的 14 幅图覆盖 30 条静态路径，鲸鱼娘的 `mage_hecate.img` 47 帧动画另计。映射、验证和安装证据见 `output/awakening_manga_upgrade_v01/README.md`。

```
& $PY scripts/package_hero_illustrations.py <overlay_config.json> --stage
& $PY scripts/package_hero_illustrations.py <overlay_config.json> --package
```

## 共享界面与冒险团头像

- 创建角色大图在 `sprite/interface2/charactercreatever2/characterillust/<职业>.img`，冒险团头像在 `sprite/interface2/adventurer2020/neo_<职业>_<转职>.img`，头像画布为 121×90。按实际帧槽和原版构图适配各类别。
- 转职大图 `classchange/classchange_cha/classchange_cha.img`、体验转职 `classchange/experienceclassillust.img`、二觉界面 `awakening2/awakening_cha/awakening2_cha.img`、PK 特写 `powerwar_rvr/assault/character_cut/character_cut.img` 共用整张 IMG。上述路径均相对于 `sprite/interface2/`。把各项目的目标帧合并到同一共享附加 NPK。各人物包分别写同一 IMG 时，后加载的一包会覆盖前包的其他职业帧。
- 用完整原版接触表核实职业与 0 基帧号。目标帧按白名单替换，保留画布、帧槽、空帧和链接语义。对非目标帧逐项比对索引和压缩载荷。更新已有共享包时继承已交付职业；同一套共享资源安装只保留一个版本。
- 头像可复用同角色干净主图，做开眼、开眼微动、半闭、闭眼四个关键帧。按各 IMG 的原帧数铺开静止段和一至两次短眨眼，首尾回到静止相位。保留官方 ANI，实际循环以用户实机为准。
- 共享 v01 实例见 `docs/interface_portraits_v01.md`，映射是 `design/interface_portraits_v01/mapping_v01.json`。Gemini v01 做过含女格斗目标的共享 v02 本地候选。工作台登记在 `design/workbench_addons.json`，替换覆盖按实际包路径与项目白名单计算，安装另核实际 SHA。下列是 v01 的复现入口，新构建另选配置和输出。

```
& $PY scripts/inspect_interface_portraits_v01.py all
& $PY scripts/build_interface_portraits_v01.py design/interface_portraits_v01/build_v01.json --stage
& $PY scripts/build_interface_portraits_v01.py design/interface_portraits_v01/build_v01.json --package
```

查资源用途可检索 `kb/sources/colg/imagepacks2_index_2026-09-21.txt` 的 `npk_note`。Buff 变身外观可能在时装 neck 部件的 T 图层。剧情对话资源按实际副本路径核实，NPC 头像常见于 `sprite/contents/<年份>/<副本>/ui/dialogue`。

## Buff 立绘视频

### 画面、资源路径与交付

Buff 是窄画面里的帅气登场：人物从画面底边顶到上边（头顶贴近上边，下半身可以被底边截断），身体和手臂收在宽度里，用竖向姿势；正面或四分之三侧面、镜头略仰，脸、表情和标志服饰清楚。节奏是登场、亮相（停留最久）、定格，眨眼、发梢、衣饰微动和前后景光效作为独立变化。觉醒插图和切入要有漫画感：粗细变化的黑色手绘描边、手绘漫画分格框、集中线或速度线和网点、高对比赛璐璐明暗。交付前逐帧看手指、脸、肢体和文字。详见 dnfmodel Skill 的 `references/art-direction.md`。输出透明 PNG 和预览，分别看一次性播放的首尾、表情和透明边缘。

游戏目标在 `Video\Character\`，以当前客户端文件名和项目目标清单为准。

- `Cutscene_buf\` 是各转职的常规 Buff，例 `06_gunner_F_buf_meca.bk2`。目标与原文件哈希索引见 `kb/curated/buff_videos.json`。`Cutscene_buf_add\` 是时装 Buff，`Cutscene_rage\` 是觉醒视频，按本轮资源范围分别登记。
- 官方视频实测文件头是 `Neople Video Stream`。测试过的社区透明替换成品是 Bink 1（`BIKi`，yuva420p，无声），安装时沿用官方目标的 `.bk2` 文件名。470×668、15fps、19 帧约 1.3 秒是项目成功复现的预设。社区原片也有 800×668 样本，按实际目标和确认的构图选择。找隐藏成品用 `rg --files --no-ignore --hidden`，公开视频录屏 GIF 的帧率不能反推成品帧率。
- 在项目目录保留源 PNG、透明 MOV 或 WebP、Bink 成片和编码报告。用 `design/<配置>/workbench/buff.json` 登记源预览与 Bink 回读。文件安装前等用户退出游戏，按目标清单备份原视频，经授权覆盖后逐条核 SHA，记录时间和回退路径。助手不启动游戏。
- 查询当前状态时逐条计算游戏目录实际 SHA，和登记成片及安装前的原文件 SHA 比较。报告匹配补丁、匹配原文件、其他内容或缺失的目标。更新可能复原 Buff，历史安装回执只说明当时写入。Claude v07 曾获用户实机认可，范围见 `output/claude_buff_v07/user_acceptance.json`。前三角色重装回执在 `output/buff_reinstall_2026-11-12/`，Gemini v01 的四目标和实机状态见 `output/gemini_buff_v01/installation.json`。同一资产的技术回读、用户审美、当前安装和实机分别取证。

### 透明 Bink 1 编码和回读

本机 RAD Video Tools 位于 `tools/downloads/rad_video_tools_2026-10-28/bin/radvideo64.exe`。RAD 编码器是 ANSI 程序，输入或输出路径含中文、全角字符时会卡在错误框直到超时；`scripts/encode_buff.py` 会自动改到纯英文临时目录编码再拷回，自己调用时也要避开中文路径。2026-11-09 下载归档 SHA1 为 `93d2ec216865979065bfb01916007c3dc01cb905`，当时程序 Epic Games 签名有效。ffmpeg 用于解码核对。

```
& $PY scripts/encode_buff.py design/claude_gunner/buff_v07.json
& $PY scripts/encode_buff.py design/claude_gunner/buff_v07.json --verify-only
```

编码使用显式 PNG 清单、`/Bink1 /Alpha /ForceFrameRate15 /NoSound /DataRate1000000 /CPUs4 /AutoClose`。`/DataRateByQuality` 只支持 Bink 2，Bink 1 使用会停在错误框，隐藏运行表现为超时。复核已有成片用 `--verify-only`。编码报告记录程序及源 SHA、实际参数、解码尺寸、帧数、帧率、alpha、音频和有损误差。透明 MOV 按 RGBA 无损核对，Bink 按可见 RGB 和 alpha 误差核对，再在工作台播放回读 PNG/WebP 看透明边缘和动效。

### Claude 早期试作与可复用入口

- v03 单张动作表用 `& $PY scripts/buff_portrait.py design/claude_gunner/buff_v03.json <原始动作表.png>`。当时等分画格会在换行横跳约 21px，统一缩放、固定脚底锚点校正后约 0.117px。透明 PNG 转 PyAV 显式用 `VideoFrame.from_ndarray(..., format='rgba')`，避免 `from_image` 丢 alpha。输出在 `output/claude_buff_v03/preview/`。
- v04 大半身主视觉入口是 `& $PY scripts/build_buff_hero.py design/claude_gunner/buff_v04.json <主视觉.png>`。v05 用 `scripts/build_buff_alive.py` 和 `design/claude_gunner/buff_v05.json` 复用构图，以半闭、闭眼和局部发衣微位移做 19 帧。零基 7/8/9 分别是半闭、闭眼、半闭。零位移区、边缘和 MOV 回读见 `output/validation/buff_v05_visual_qa/`。这版 Bink 的可见 RGB MAE 为 3.2614/255，alpha MAE 为 0.10874/255。
- v07 在 v05 动作上叠中央展开、同步光轨和徽记，构建入口是 `scripts/build_buff_center.py`，配置 `design/claude_gunner/buff_v07.json`。已通过的源帧、成片和清单保持冻结，修订另起版本。

