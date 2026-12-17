# 动作制作：小样到全套

## 原理（只给你看）

DNF 角色每个动作都是一组逐帧图片，所有转职共用一套“主骨架”（女鬼剑 246 帧、女枪手 143 帧、女法师 174 帧、女格斗家 136 帧……）。补丁把这些帧换成新角色，武器、时装等其他图层由游戏照常叠加。所以每一帧必须：

- 和原版**同一个世界坐标**（500×500 画布，脚底、手的位置一致）；
- 真实透明背景，没有半透明杂点；
- 人物空手，拳头对准原版武器握点。

成品放在 `output/<工程out>/native_frames/0009.png`（文件序号从 0 开始，工作台帧号从 1 开始）。帧数、动作分段、握点都按**这个职业自己的** `clips.json`、`materials/<ID>_source/pilot/index.json` 和 `patch.json` 的 `review_frames`，不要套用女鬼剑的数字。

## 一批动作的固定流程

画图由你（会话的出图能力）完成。切图、去背景、缩放、定位、检查由工具完成，**不要自己写临时脚本切图或定坐标**。

```
dnfmodel sheet plan   <ID> [--clip 动作名 ...] [--batch 名字]     准备姿势参考和提示词
（用会话出图：把 prompt.md 的内容和两张图交给出图能力，保存结果为 PNG）
dnfmodel sheet import <ID> <生成的图> --batch 名字 [--dry-run]      切成帧、对齐、写进工程（先快照）
dnfmodel sheet check  <ID> [--slots 9-12]                         检查图和数字
dnfmodel patch <ID> grip-check                                    握点检查
dnfmodel workbench <ID> --no-browser --verify                     玩家看的审核页
```

### 1. plan：给模型的参考

不写 `--clip` 时就是小样（第一次会把选定的待机、跑步记进 `design/<ID>/production.json`，status、resume、工作台都用这同一份记录）。小样默认挑最常见的待机和跑步；参考图人物是叉腰站姿就选“叉腰待机”，用 `dnfmodel pilot <ID> set --clip 叉腰待机 --clip 跑步` 定下来。

生成在 `design/<ID>/sheets/<批次>/`：

| 文件 | 用途 |
|---|---|
| `pose_grip.png` | **给模型**：原版姿势，品红点是拳头位置，灰底无字 |
| `pose.png` | 同上不带点（模型把点画出来时改用它，并在提示词里写清握点） |
| `key.png` | **给你看**：带帧号和格子框，核对模型有没有改顺序 |
| `prompt.md` | 提示词：角色设定（来自视觉设定）、画风、每个动作的重点、背景和排版要求 |
| `batch.json` | 这批的帧号顺序和排版 |

出图时同时给模型**角色参考**（`design/<ID>/front.png` 或玩家确认过的小样帧）和 `pose_grip.png`。一张表放 4–12 格最稳；动作多时分几张表，每张都用同一份角色参考，保证跨批次一致。

### 2. import：从动作表到帧

工具会：

- 去掉背景（透明背景直接用，纯色背景自动抠），丢掉近乎透明的杂点，去掉抠图留下的彩色描边（只去服装里没有的颜色）；
- 在不规则网格、不同大小的格子里找出每个人物，按从上到下、从左到右对应帧号；
- 整张表统一一个缩放：按原版各帧的可见身高算中位数，所以同一角色每帧一样高；
- 每帧脚底对齐原版地面，水平方向按轮廓和原版姿势重合度微调；
- 写入前自动快照，原图保存在 `sheets/<批次>/sources/`，记录写进 `placement.json`；
- **玩家确认过的动作不会被覆盖**，除非玩家要求重画（`--replace-approved`）。

先用 `--dry-run` 试切，看 `segments.png`（每个人物框和对应帧号）和检查图，满意再正式导入。

需要你看图判断的情况（工具会报错或标出来）：

| 情况 | 怎么做 |
|---|---|
| 人物数和帧数不一致 | 看 `segments.png`。模型漏画、多画就重出；粘在一起用 `--boxes '[[x0,y0,x1,y1],...]'` 给出每个人物的框 |
| 模型改了顺序 | `--order 12,9,10,11` 按图里从左到右、从上到下写文件序号 |
| 拳头没落在握点 | 看图找到拳头中心（图片像素坐标），`--anchors '{"9":{"hand":[196,372]}}'`。默认 `grip` 让拳头对准握点；`--align grip-feet` 整张表统一缩放（最多 ±8%）让拳头和脚底同时对上。超出限度说明手臂画得和原版不一样，**重画手臂**，不要拉伸 |
| 某一帧整体偏一点 | `--anchors '{"153":{"dx":2,"dy":-1}}'` |
| 某帧身高和同批差很多 | 报告会标出。多半是姿势不对或比例跑了，重画这一帧，不要单独缩放（单帧缩放最多 ±10%） |

**不要**用拉伸、扭曲、拼接肢体、复制原版人物来凑完成度。工具只做整体缩放和平移。

### 3. check：每批画完都看

`sheet check` 输出一张检查图：每帧一行，原版带武器 | 新版带武器 | 新版空手（品红圈是握点，绿线是原版地面）| 两边握点放大。还会列出：

- 身高和原版、和同批其他帧的差异；
- 脚底比原版高或低；
- 半透明杂点（会把工作台的“轮廓高度比”量大）；
- 碰到画布边缘被裁切。

**数字只是线索，你必须亲自看检查图**：拳头是否握住刀柄、手腕手肘肩膀是否连贯、远手和近手前后关系、头发飘带方向。然后 `grip-check`，再开工作台带武器播放。

## 先做小样

1. 环境检查、建工程（见 [setup.md](setup.md)、[character-design.md](character-design.md)），视觉设定先写好。
2. `sheet plan <ID>` → 出图 → `sheet import` → `sheet check` → `grip-check`。
3. `dnfmodel workbench <ID> --no-browser --verify`。返回 `ready=true` 才说明小样能看；只是服务启动了不算。把审核页链接给玩家，说明怎么看（见 [review.md](review.md)）。
4. 玩家说“小样可以”“满意”：`dnfmodel pilot <ID> approve --note "玩家原话"`。这两组动作就此冻结。
5. 小样之后做什么，看 brief：`scope.after_pilot=full`（玩家说过“满意后继续全部动作”）就直接接着做全套，不再问；`ask` 就问玩家；`stop` 就到此为止。`dnfmodel status <ID>` 的“下一步”会按这个条件提示。

默认小样是待机和跑步，因为它们出现最多、最能暴露问题（肩肘连贯、远手后摆、握持、披巾受力）。玩家另有要求时按玩家的来。

## 玩家确认后铺全套

按动作优先级分批，每批一张或几张动作表，用同一份角色参考：

| 优先级 | 动作 | 重点检查 |
|---|---|---|
| 1 常见（精修） | 待机、走路、跑步、普通跳跃 | 角色一致性、身高、肢体连贯、走路不顺拐、跑步摆臂、头发飘带的运动规律、脚底、握持 |
| 2 常用技能 | 主要攻击、施法、受击、倒地起身 | 完整性、握持、过渡 |
| 3 快速过渡 | 翻转、冲刺、空中位移、一闪而过的帧 | 人物完整、姿势合理、握持准确；比例略差可放过，别在这里浪费出图次数 |
| 4 定格 | 停留较久的姿势（举手、蓄力） | 单帧细看，头顶不被裁、身高不跳 |

每批：`sheet plan --clip ...` → 出图 → `sheet import`（自动快照）→ `sheet check` → `grip-check` → 工作台复查 → 告诉玩家这一批能看了。`partial_review` 工程只显示帧齐的动作。

- 玩家通过一个动作：`dnfmodel pilot <ID> approve-action --clip 走路`，之后的批次不会覆盖它。玩家要求重画时才 `unlock` 或加 `--replace-approved`。
- 帧数对不上时先手工恢复动作分段（`clips.json` 里每个原始帧位恰好出现一次），再继续。
- 局部返修（一只手、几帧）：快照 → 只出那几帧的表（`sheet plan --slots 18-21`）→ 导入 → 复查。不要整组重画已经满意的帧。

## 工程文件（需要深入时）

| 文件 | 内容 |
|---|---|
| `design/<ID>/patch.json` | 工程配置：职业、骨架、装备、输出位置、角色身份、`review_frames` 握点 |
| `design/<ID>/clips.json` | 动作分段；“待辨认”的段要看总图整理 |
| `design/<ID>/brief.json` | 访谈结果、模块选择、玩家原话（notes） |
| `design/<ID>/production.json` | 小样用哪些动作、玩家是否确认、已冻结的动作 |
| `design/<ID>/sheets/<批次>/` | 动作表参考、提示词、原图、切分和导入记录、检查图 |
| `design/<ID>/workbench/issues.jsonl` | 工作台问题单 |
| `materials/<ID>_source/` | 原版整理结果、小样参考、`reference_composite/frames` 原版逐帧 |
| `output/<out>/native_frames/` | 成品帧 |

`dnfmodel patch <ID> <子命令>` 可以调用历史工具（`review-plan`、`check`、`board`、`anim`、`stats` 等）。直接绘制的工程**不要**运行 `sheets-draw`、`resize`、`final`，它们依赖外部收费出图命令和旧的制作记录。

## 历史经验

更细的方法（短循环派生、局部重画、改手表、锁脚、比例校正）见 [kit/production.md](kit/production.md)、[kit/prompts.md](kit/prompts.md)、[kit/patch_json.md](kit/patch_json.md)、[kit/acceptance.md](kit/acceptance.md)。它们是在松本乱菊、GPT 龙娘、Claude 女枪手、Gemini 猫娘、Doro 和鲸鱼娘女仆上验证过的做法，里面的命令用 `dnfmodel patch <ID> ...` 调用。
