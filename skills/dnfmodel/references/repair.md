# 返修：改最少的地方，留后路

不管问题是你自查发现的、程序报的，还是玩家说的，都按这一页处理。玩家的两种反馈（聊天说、工作台标）怎么读，见 [review.md](review.md)。

## 先定位，再定级

1. **对上帧号。** 工作台帧号从 1 开始，文件序号 = 帧号 − 1（第 19–22 帧是 `0018.png`–`0021.png`）。记录时两种都写。
2. **对照原版和相邻帧**，确认问题和原因。两侧（原版和新版）都异常，先查素材、分段、切图边界、图层顺序和工作台缓存，不是画稿问题就不重画：龙娘终结第 245 帧“拳头不完整”其实是切图上边界裁掉了，原画完整（历史记录 action_repairs_2026-11-10）。
3. **定级**（下表），选最小的一级。
4. **留后路**：`repair adopt` 和 `sheet import` 写入前都会自动快照；一次要改很多帧时，另外手动存一份带说明的：`dnfmodel snapshot <ID> --label 修跑步19前`。

## 三级返修

一帧一张返修单（`dnfmodel repair`）。返修单里的图都是**候选**，不碰成品帧；采用时才写入，写入前自动快照并另存原文件，所以能精确撤销。`--frame` 写工作台帧号（玩家说的“第 19 帧”），`--slot` 写文件序号。

| 级别 | 什么时候用 | 命令 | 不要做 |
|---|---|---|---|
| **一级 整帧微调** | 整个人偏了几像素（手、脚、头一起偏）、整体大小差一点 | `dnfmodel repair shift <ID> --frame 19 --dy -2 [--dx 1] [--scale 1.02]`，或 `--auto` 让脚底对齐原版。只做整体平移和等比缩放（±10% 内），报告脚底、头顶和握点的变化 | 只为让握点对上而平移整人、掩盖单手错误 |
| **二级 局部修复** | 脚和头都对，只有一只手、一条胳膊、鞋、一缕头发、飘带不对 | `dnfmodel repair prepare <ID> --frame 19 --part 前手 [--issue 1] [--region x,y,宽,高]` 生成修复包（裁图、掩码、提示词）→ 用会话出图 → `dnfmodel repair apply <ID> <返修单> --candidate 生成的图.png`。只有掩码内的像素会合进帧，掩码外逐字节不变 | 拉长手臂、从别帧剪贴手臂、局部变形、按原皮自动扩色 |
| **三级 整帧重画** | 朝向、手别、动作语义、肩肘走向、头身比错；局部修过两次仍不对 | `dnfmodel repair prepare <ID> --frame 19 --whole` → 出图 → `repair apply <ID> <返修单> --candidate 图.png --whole`，会和前后帧比较连续性和角色一致性。一组都要重画时用 `sheet plan --slots ...` 出整张表 | 为凑完成度复制原版人物 |

`--part` 写部位（前手、后手、手、腕、袖、手臂、鞋、腿、头发、发饰、飘带、脸……），身体分区有客户端时取自原版图层，没有时按高度带估计，报告会说明用的是哪种。修改范围也可以看图后用 `--region` 直接给（500×500 世界坐标）。
前手、后手（左手、右手同理）只有在这一帧知道两只手的位置时才分得出。只记了一个握点时，工具不会猜它是哪只手，会拒绝建单。这时先看图，用 `dnfmodel motion <ID> --points 19:back_hand=x,y`（19 是文件序号，即第 20 帧）标出要修的那只手，或者用 `--region`，或者用 `--issue` 带上玩家的标记。不要拿另一只手的握点代替。

`prepare` 报 ⚠（玩家标的点不在人物身上、或在返修范围外）时，“下一步”不会让你出图：先核对玩家指的是哪里，看不出来就 `dnfmodel issue-ask` 问玩家。用不上的返修单用 `dnfmodel repair drop <ID> <返修单> --reason "原因"` 作废：文件留着，列表里显示“作废”，不能再导入候选，画面不变。已经采用的要先 `repair undo` 再作废。

历史上局部变形、拉伸、拼头都被退回过：龙娘 v05 用局部变形修呼吸和挥臂，玩家说“人物都错位了，这几帧修坏了”，v06 真正重画后全部通过（历史记录 action_redraw_2026-11-10）；Gemini 猫娘拼头“头直接裂开了”（历史记录 gemini_fighter_v05）；Claude 女枪手 12–15px 拉手造成扭曲（历史工程 claude_gunner 的 workbench/issues.jsonl）。

修复时提示词的经验：

- 只改一个设计点时，只给一张参考（当前帧或已通过的相邻帧），开头写清“只改这几处，其他一律不变”（kit/prompts.md）。Claude 女枪手第 44 帧以更接近的已通过第 43 帧为底，一次改成（历史记录 claude_frame44_repair_2026-11-11）。
- 第一遍手臂没够到时，把“手臂要够到品红圆点”写在最前面（鲸鱼娘，历史工程 fatfish_whale_maid 的 write_repairs.py）。
- 玩家对动作的描述原话逐肢写进提示词（Gemini 肩撞，历史工程 gemini_fighter_v05 的 workbench/issues.jsonl）。

## 影响范围

改一帧可能影响：同一动作的相邻帧（衔接）、循环首尾、共用身体的帧、其他装备下的握持，以及这一帧里问题以外的部位。

- `apply` 和 `shift` 会报告变化像素数、按部位的变化、范围内外的变化和握点距离，并出一张拼图。**没有自动告警也要看拼图。**
- `dnfmodel repair impact <ID> --job <返修单> [--cand c1]` 看某个候选的影响；`--snapshot <快照名>` 或 `--before <帧文件夹>` 和以前的版本比，可加 `--frame 19 --part 前手` 指明本来要改的地方，范围外的变化会被标出来。
- `dnfmodel boards <ID> --clip <动作> --kind diff,near --frames 19 [--before <快照>]` 出修改前后和相邻帧的拼图。
- 修完连同前后各一个姿势、循环接缝一起播放；在空手、默认装备和外形差别最大的装备下各看一遍（赤燕第 19 帧：拳套对了，东方棍不对）。
- 确认原问题以外的身体区域没有意外变化，而不只是确认其余帧没变。
- 帧改了以后，这一组的检查和确认自动作废，`dnfmodel stage <ID>` 会显示要重查的组；按完整动作组重跑 `sheet check`、`grip-check`、`motion`。
- 不要重跑会覆盖全部帧的旧工具（`final`、`resize`）：Gemini 猫娘一次 `final` 让 9 帧已通过的待机变了色（历史记录 gemini_fighter_v05）。

## 候选：比较、采用、撤销

```
dnfmodel repair compare <ID> <返修单> [c1 c2 ...]     几个候选和修前、原版并排比
dnfmodel repair adopt   <ID> <返修单> <候选>           采用：先快照，另存原文件，再写入
dnfmodel repair undo    <ID> <返修单>                 撤销上一次采用，逐字节回到采用前
dnfmodel repair rollback <ID> <返修单>                回到返修单建立时的画面
dnfmodel repair list    <ID> [返修单]                 所有返修单和状态
```

- **更好才采用**，不如原稿就不用。赤燕跑步试过一份重绘，臂展不合适，没有采用（赤燕验收报告）；鲸鱼娘跳跃平 A 新一轮比原版高约 20px，退回上一轮（历史记录 fatfish_final_v06）。
- 有告警但看过拼图认为没问题：`adopt ... --accept-warnings "看到了什么"`。
- **玩家确认过的动作**里的帧，采用要加 `--allow-approved --reason "玩家原话"`，之后这个动作要请玩家再看一遍。没有玩家要求不要动已确认的动作。
- 用动作表批量重画时（`sheet import`），同样先 `--dry-run` 看检查图；不满意用 `dnfmodel restore <ID> <修改前的快照>` 回退（`--frames-only` 只恢复画面）。

## 自动修复最多两次

同一处（动作 + 帧 + 检查项）你自己最多修两次。每次都记下来：

```
dnfmodel stage <ID> --attempt 跑步 --frames 19 --check grip --score 0.6 --candidate <这次的候选图>
dnfmodel stage <ID> --attempt 跑步 --frames 19 --check grip --score 0.9 --fixed
```

- 注意编号：`stage --frames` 用工作台帧号（从 1 开始），`sheet --slots` 用文件序号（从 0 开始）。上例第 19 帧对应 `--slots 18`。
- 每次的候选会复制保存，留最好的一版。
- 两次都没解决（第三次 `--attempt` 会被拒绝）：留着最好的一版，**和别的没解决的地方攒在一起，请玩家看一次**，说明试过什么、各版差在哪。不要无限重试，也不要为了重试花钱。
- 玩家说“再试试”：`dnfmodel stage <ID> --more-tries <KEY> --note "玩家原话"`，这一处再给两次。
- 修好了但不是靠记录的那次：`dnfmodel stage <ID> --resolve <KEY>`。
- 要花钱、要新授权、要扩大范围，是单独的玩家决定：`dnfmodel stage <ID> --ask paid|auth|scope --note "..."`。

## 玩家给了具体修法

照做，但先核对：

- “80 帧不对，直接复制 79 就行”：人物层取相邻帧，武器层仍是本帧的原版，复制后看握点（Doro、小咕嘎，历史工程 doro_panda_ivory 的 workbench/issues.jsonl）。
- “实在不行就用 230 帧代替 231 吧”：玩家主动允许才复用（龙娘，历史工程 gpt_dragon_slayer_v03 的 workbench/issues.jsonl）。
- “直接参考 v4”：把旧版作为参考图，只改玩家要改的部分。

## 改完以后

1. `sheet check`、`grip-check`、`motion` 按完整动作组重查。
2. 工作台刷新，确认页面读到的是新帧。
3. 有问题单的：`dnfmodel issue-fix <ID> <单号> "改了什么"`，标“已修待复核”。**通过与否由玩家决定**，你不替玩家点通过。
4. 告诉玩家改了哪几帧（工作台帧号）、回同一个审核页看。
