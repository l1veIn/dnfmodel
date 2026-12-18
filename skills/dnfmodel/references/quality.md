# 质量检查：程序量、Agent 看、玩家定

每组动作有四级状态，分开记录，各自绑定帧的内容（`dnfmodel stage <ID>` 查看）：

| 级别 | 谁做 | 怎么记 | 意思 |
|---|---|---|---|
| 画好 | 工具 | 帧文件齐了 | 只说明有图 |
| 程序检查 | 工具 | `grip-check` 报告、`dnfmodel motion` 报告 | 量过了，给出**线索** |
| Agent 复核 | 你 | `stage --agent-ok/--agent-redraw`、`motion --review`、`sheet check --grip-ok` | 你亲眼看过，写了看到什么 |
| 玩家确认 | 玩家 | `pilot approve`、`pilot approve-action` | 玩家说好 |

**不要把低一级说成高一级。** 对玩家说话时也分开：“画好了，我自己检查过，请你看一下”不等于“已经通过”。

## 分工

### 程序：测量，不判断

| 命令 | 查什么 | 读法 |
|---|---|---|
| `dnfmodel sheet check <ID> [--slots ...]` | 身高差、脚底高低、杂点、被裁切、握点没核对 | 每帧一行的检查图，必须亲自看 |
| `dnfmodel patch <ID> grip-check`（导出前 `--weapon=all`；玩家点名的帧加 `--frames=19,20`） | 握点附近人物像素和装备像素的接触 | `flagged` 待看、`manual` 特殊帧、`missing` 缺帧。图名 `f019_file0018_<装备>.png`：玩家说的第 19 帧，文件 `native_frames/0018.png`。没告警的帧默认不出图，`--frames` 为每件装备各画一张到 `look/`。见 [weapon-grip.md](weapon-grip.md) |
| `dnfmodel motion <ID> [--clip 动作]` | 按职业原版量：脚（`feet_planted`、`support`、`heel_lift` 抬跟被锁死、两脚被拉平）；头和躯干节奏（`head_rhythm`、`torso_rhythm`，既查漂也查僵）；走跑（`half_cycles`、`arm_swing`、`far_arm` 远手丢失、`feet_alternate`、`support_side`、`torso_lean`）；跳跃（`jump_phases`、`jump_order`）；单帧（`jumps`、`flash` 闪跳、`region_jump` 局部突变、`hold` 定格在抖、`order` 某格像另一格）；完整（`integrity` 断开、被格子裁切）；人物一致性（`palette`、`colors`、`face`、`height`，跨组 `identity`、跨批 `batch_drift`，都和已确认的小样比）；循环接缝（`seam`）；整组平移（`absolute`） | 每条发现有预期、实际、置信度、优先级（high/normal/low）、建议和对应拼图；分“问题”和“线索”。顺拐（`same_side`）和肩肘腕连贯（`arm_chain`）要手部点，没有就列为“要 Agent 看图” |
| `dnfmodel motion <ID> --original` | 原版每组动作的特点（不需要画稿） | 动手画之前看 |
| `dnfmodel boards <ID> --clip 动作 --kind faces,feet,hands,tracks,seam,near,diff [--weapon 装备\|all]` | 不判断，只把一组动作拼成一张图：全组的脸、脚底线、每只手放大、头/躯干/脚轨迹、循环接缝、问题帧和相邻帧、修改前后；`--weapon` 让双手图叠上工作台的那件装备（all 每件一张），每帧都画 | 给你看图用，每张图附一份要看什么的清单 |
| `dnfmodel patch <ID> review-plan` | 动作分组（常用精修、常规复核、快速动作）和快速动作里停留 ≥200 毫秒的帧 | 决定精修深度 |

程序的阈值来自少数案例，是**试验建议**（`motion_rules.json` 的 `thresholds.trial`），不是硬门槛。原版本身的抬跟、透视高差、浮空都是正常的。

### Agent：看图判断

程序量不出来、必须你看的：

- 拳头是不是真的握住（衣袖、头发、围巾盖住握点一样会“通过”）、两只手分别看（见 [actions/hands.md](actions/hands.md)）；
- 张开的手（攻击、施法、受击）在原始大图上数手指：五根、没有粘连或多指，缩小后看不出也要在大图上查一次；
- 手形（握拳还是张掌）、手腕方向、肩肘连贯、远手近手前后层次；
- 朝向、背对还是面对镜头、左右不对称的配饰在哪侧（见 [actions/front_only.md](actions/front_only.md)）；
- 脸、发型、服装、配色和小样一致，没有长出不该有的长发、尾巴没跑到身前；
- 游戏尺寸下读得清：高清图正常，缩小后可能读成扁头、半张脸（Gemini 猫娘，历史记录 gemini_fighter_v05）；
- 连播：静态帧好看不等于连播能用（鲸鱼娘、龙娘多次验证，历史记录 fatfish_research_summary_2026-10-24、历史记录 action_repairs_2026-11-10）。

看完写下来：

```
dnfmodel motion <ID> --review <发现id> --verdict ok|redraw --note "看到了什么"
dnfmodel sheet check <ID> --slots 20 --grip-ok --hand both --note "两只拳各自看到了什么"
dnfmodel sheet check <ID> --slots 20 --grip-ok --hand 2 --hidden --note "第 2 只手被躯干挡住，看不到"
dnfmodel stage <ID> --agent-ok 走路 --note "空手慢放两遍，远手每步都摆到身后，脚不滑"
dnfmodel stage <ID> --agent-redraw 跑步 --note "第 19 帧前手比棍柄高"
```

“Agent 复核”要在程序检查**跑过当前画面之后**才算数（`stage` 显示“等程序检查”时先跑检查）；`--agent-ok` 要写看到了什么，帧没画齐会被拒绝。一组也可以不写 `--agent-ok`：该组每条 `motion` 发现都 `--review ok`、每个要看的握点帧都 `--grip-ok`，同样算复核过。

新画稿是单层图，量不到脸和鞋、分不出哪只手时，`motion` 会说“缺数据”或“要看图”。可以在拼图上读几个关键点补给它：`dnfmodel motion <ID> --points "9:head=250,283;feet=232,385|257,380;hands=262,314|236,324"`（世界坐标，多帧用 `/` 隔开；还可写 `soles=`、`shoulders=`、`elbows=`）。读不准就别填，直接看图判断。

推荐顺序：导入或返修后 `motion` → 先处理 high 优先级 → 每条发现看它附的拼图（或 `dnfmodel boards --clip`）→ `--review` 记下判断。记录绑定帧像素，重画后自动失效。

**别为清零告警返工。** low、normal 的线索看过拼图觉得没问题就 `--review <id> --verdict ok --note "看到了什么"`，不重画。真要修的同一处最多两次（[repair.md](repair.md)），剩下的攒起来交给玩家看一次。

### 玩家：判断好不好看

玩家只看工作台，说喜不喜欢、哪里不对。**不要让玩家标坐标、看工程文件、读报告。** 什么时候请玩家看：

- 小样（待机、跑步）做好并自查过；
- 常用动作（战斗待机、走路、普通跳跃）一批全部做完并自查过——一次性请玩家看；
- 全套做完并自查过；
- 两次自动修复都没解决的地方，攒在一起看一次（见 [repair.md](repair.md)）；
- 改动了玩家已确认的动作，请玩家重新看。

## 缺数据不等于通过

- `motion` 的“缺数据”、`grip-check` 的 `manual`、握点 `unknown`、手的 `unverified`，都是**还没检查**，不能当通过，也不能对玩家说“检查通过”。
- 原版这一帧本来不握东西（登记为 `none`，见 [actions/hands.md](actions/hands.md)）时握持算“不适用”，不需要也不能 `--grip-ok`；但人物完整、手形和动作仍要你看一眼再 `stage --agent-ok`。“不适用”和“未知”“被挡住”“抛出武器”是不同的记录，不要混用，也不要为了解锁编一个假握点。还没登记的帧（`stage` 会说“没有握点记录”）先用 `sheet targets <ID> --none <帧>`、`--set` 或 `--detect` 登记，再看；原版武器还在、只是手里没拿（抛出、脱手）的帧仍要逐帧 `sheet check --grip-ok --note "看到了什么"`。
- “0 告警”不等于对：赤燕全套 1,088 次组合 0 告警，但 99 帧有两只手要人看，导出后切东方棍还发现第 19 帧手偏高（赤燕验收报告）。
- 数值全过也可能被退回：龙娘 v05 25 项检查全过，仍有 6 条被玩家退回（历史记录 action_repairs_2026-11-10）。
- 打包回读一致、稳定区像素不变，都不代表动作对：Gemini 猫娘玩家叠上武器后撤回了走路、受击的通过（历史记录 gemini_fighter_v01、历史记录 gemini_neutral_pilot_2026-11-13）。
- `status` 里的一行汇总（如“武器贴合：已完成”）不能代替逐帧看：它看的是最新报告有没有告警，不代表每只手都有人看过。以 `stage` 的“Agent 复核”和你自己的 `--grip-ok` 记录为准。
- 一个检查有了结果不代表另一个也过了：离线校验、工作台播放、游戏实机三者各自独立（历史记录 fatfish_final_v06）。导出后对玩家说“离线打包和回读校验通过，游戏里的效果请你进游戏看”。

## 检查失效和重查

- 帧一改，这一组的程序检查、Agent 复核、玩家确认都自动作废（只影响这一组，别的组照旧有效）。`stage` 会显示“要再看”。
- 恢复快照后，`stage` 会说哪些组受影响；恢复回某次检查时的同样像素，那次记录重新算数。
- **导入、重画后、导出前，按完整动作组重查，包括本批以外的相邻帧。** 修一帧要连同前后姿势回放，并确认原问题以外的身体区域没有意外变化，而不只是确认其余帧没变（赤燕验收交接文档）。
- 规则版本、装备或分段变了，检查也要重跑。
- 页面显示和画稿不一致时（改了没变化、原版新版一起抖），先排除工作台缓存和帧框问题，再判断画面（历史记录 gemini_fighter_v05、kit/acceptance.md）。

## 每个阶段交出去之前

| 阶段 | 至少做到 |
|---|---|
| 交小样 | `sheet check` 看过；`grip-check` 跑过，每个握点帧每只手 `--grip-ok` 或修好；`motion` 的问题都看过；`workbench --verify` 返回 `ready=true` |
| 常用动作交玩家 | 同上，每组 `stage --agent-ok`；走路、跑步空手慢放看过远手；跳跃分阶段看过 |
| 全套交玩家 | `stage` 里每组至少到“Agent 复核”；`grip-check --weapon=all` 跑过，外形差别大的装备切换看过常用动作和停留帧 |
| 导出 | `missing` 为空；有“已修待复核”的问题写进说明；告诉玩家哪些还没人看过 |
