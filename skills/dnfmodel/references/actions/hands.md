# 手：握持手、空手、双持和特殊装备

武器不画进人物。游戏把原版武器叠在原版的握点上，所以人物的拳头必须落在**原版的握点**，装备永远不动。本页讲怎么看、怎么画、怎么查手。各类武器的报告读法见 [weapon-grip.md](../weapon-grip.md)。

## 两套记录，别混

| 记录什么 | 存在哪 | 状态 |
|---|---|---|
| **原版**这一帧把武器握在哪（目标） | `patch.json` 的 `review_frames` | `set` 有握点（1 个或 2 个）· `none` 这帧不握东西 · `unknown` 没登记 |
| 目标点从哪来 | 同上 `grip_source` | `reference` 人工核对 · `agent` Agent 看图登记 · `estimated` / `detected` 工具估计 · `candidate` 候选未确认 |
| **新画稿**的每只手有没有人看过 | `production.json` 的 `grip_review`（绑定帧的内容） | `anchored` 导入时按 Agent 读出的拳心对齐 · `looked` 看过带武器的对照并写了看到什么 · `unverified` 没人看过 |

- 估计点（`estimated`/`detected`/`candidate`）可能落在袖子、腿、刀尖拖光上，**只能当线索**，不能直接拿来对齐或拉手臂。先看原版姿势图核对，再用 `dnfmodel sheet targets <ID> --set 9:236,324|262,314` 登记（世界坐标，两个点用 `|` 隔开），确定不握东西用 `--none 30-33`，想让工具先估一遍用 `--detect`。
- 两个握点按记录顺序编号 1、2，**不等于左手、右手**。哪只手握哪个点要看图。
- 帧改过以后，之前的 `anchored`/`looked` 自动作废，回到 `unverified`。
- 缺目标点时导入会说“缺的是原版的握点目标，不是拳头位置”。这时先登记目标，不要反复给拳头坐标（赤燕验收：给了拳头、缺原版目标，默认模式退回按轮廓放置，`output/accept-2d67b08-0024/anchor-default.json`、`anchor-try.json`）。

## 要点

- **每只手单独看。** 一只手的对齐或确认对另一只手不算数。双拳职业（女格斗家）多数姿势两只拳头各有一个握点（`assets/motion_rules.json` 的 fighter 说明，已知）。赤燕 136 帧里有 99 帧是多点帧，需要人看两只手（赤燕验收报告）。
- **游戏只固定每帧拳套的位置，不规定是哪只手。** Gemini 猫娘交换左右手就做出了左右拳交替，不用改武器（`docs/gemini_fighter_v05.md`）。哪只手在哪个点，以原版画面和动作语义为准。
- **工程必须配了武器才能查手。** Gemini 猫娘 v01–v03 没配武器、提示词写“不拿武器”、审核页也不叠武器，握持错误一直没被发现（`docs/gemini_fighter_v04.md`）。`dnfmodel new` 建的工程会配默认装备，审核前确认工作台能切装备。
- **按手、腕、袖、肘、肩的顺序查**，用同一套原版的真实坐标。握点对了但肩肘走向错，仍然要重画。
- **空手侧和持握侧分开处理。** 持握手被原版握点限制，走跑时优先调整空手侧和肩髋关系（kit/motion_review.md）。
- **没有可见握点的帧**（背刀、收刀、空手手势、完全被身体挡住）登记为 `none`，只查人物完整，不在袖口或腿上找握点。
- **两个握点里只有一只手被挡住**：不要整帧标 `none`（会丢掉另一只手）。另一只手照常确认；被挡的那只用 `dnfmodel sheet check <ID> --slots 20 --grip-ok --hand 2 --hidden --note "第 2 只手被躯干挡住，看不到握持，手腕走向和原版一致"`，写明是什么挡住了它。`hidden` 表示“Agent 看过、这只手看不到”，不算核对通过，也不算没核对；帧重画后要重看。女鬼剑 246 帧预设里有 11 个这样的特殊姿势（motion_rules.json swordman_at，已知）。

## 各类装备

| 情况 | 要点 |
|---|---|
| 单手（短剑、手枪、太刀） | 一个握点，看拳心包住柄。手套盖住肤色时用柄的缺口判断 |
| 双手长柄（巨剑、长枪、东方棍） | 两只手可能都在柄上，分别跟到手肘 |
| 双持（双枪） | 两个握点都要对。女枪手双枪姿势按可见皮肤检测，每只手单独核对（motion_rules.json gunner_at，已知） |
| 拳套、指虎、爪、臂铠 | 握点在拳心。图层名 `b/c` 可能属于同一只拳，不能从层名推左右手（kit/acceptance.md，Gemini 猫娘） |
| 法杖 | 原版杖柄给手留了缝，手宽要合适；淡肤色会让检测漏掉握杖帧（女法师 62 帧握杖动作只识别到 6 帧，kit/production.md） |
| 形状差别大的多种装备 | 都切过去看一遍：Gemini 审核要切拳套、臂铠、爪、指虎、东方棍（kit/acceptance.md） |

## 常见错误（历史案例）

| 案例 | 错在哪 | 教训 |
|---|---|---|
| 赤燕待机（女格斗家） | 拳头从拳套下面露出来 | 重画待机，并用 `--anchors` 按拳心对齐，切拳套对照复看（赤燕验收报告） |
| 赤燕奔跑第 19 帧，换东方棍 | 靠前的手比棍柄高；默认装备下看不出 | 导出前切到外形差别大的装备复看；只重画这一格，再按拳套、东方棍、空手回放前后帧（赤燕验收报告） |
| 赤燕全套 1,088 次组合 0 告警 | `grip-check` 只量握点附近有没有像素接触，看不出握住的是不是拳头、是哪只手 | **“0 告警”不等于两只手都贴合**；多点帧必须看图 |
| 松本乱菊走路第 19–22 帧 | 持刀手对了，另一只手仍向前摆 | 单查握点会漏掉顺拐，空手慢放追远手（kit/motion_review.md） |
| 龙娘 | 握点落到刀尖拖光上 | 估计点先核对再用（kit/production.md） |
| 龙娘背刀站第 232–235 帧（女鬼剑） | 刀在身前、握刀手被遮挡，却按握点去贴刀柄；玩家：“这个动作不需要手部握刀” | 原版无可见握持的帧登记 `none`（`design/gpt_dragon_slayer_v03/hand_overrides.json`） |
| 龙娘 v01 | 把原版的手嫁接到新画上，像戴了橙色手套，跑步帧腰上多一块橙斑 | 不嫁接原版的手，手由新画稿自己画（`docs/gpt_dragon_slayer_v01.md`） |
| Claude 女枪手自动贴枪 | 弯臂、贴原版手像素、12–15px 拉手，造成裙身重影、扭曲、旧脸侧皮肤混入 | 不拉手臂；姿势不对就重画（`design/claude_gunner/workbench/issues.jsonl`） |
| 鲸鱼娘第 94 帧（女法师） | 脚挡住手，握点标在脚上，模型把脚画成了拳头 | 假握点会把别的部位画成拳；背后的杖碰巧挨着手也不算握点，这些帧登记 `none`（`docs/fatfish_whale_maid_v01.md`） |
| 鲸鱼娘举手帧 | 手臂没举到位，原版杖柄留给手的缺口露出来，杖像断成几截 | 修复表开头写“Her arm must reach all the way to each magenta dot”（`design/fatfish_whale_maid/write_repairs.py`） |
| Gemini 猫娘高踢第 66 帧 | 三种参考都把第二只拳画偏约 25px | 重画该姿势，不拉局部手臂凑武器（`docs/gemini_neutral_pilot_2026-11-13.md`） |
| Gemini 猫娘第 9、16 帧 | 掌心位置对了，但画成下垂张开的手，原版是握拳 | 位置对不等于手形对，握拳、腕方向也要看（同上） |

## 生成提示要点

与 `assets/motion_rules.json` 一致：

- 每个动作的提示里都有“拳头在点上”：攻击 “Each fist or hand on its dot”，战斗待机 “both fists stay up in front where the dots are, moving with the bounce”，其他 “hands on the dots”。
- `sheet plan` 的提示词已固定写“品红点是空拳的位置，游戏把武器画进拳里，不画武器和道具”。不要另加武器描述。
- 双握点帧在 `key.png` 上标了 1、2，你写补充说明时按画面描述“前面的手”“后面的手”，不要写左手右手。
- 第一遍举手不到位时，把“手臂要够到品红圆点”写在动作说明最前面（kit/prompts.md）。

## 检查方法

- 拼图：`dnfmodel boards <ID> --clip <动作> --kind hands`：全组每只手（握点或职业手点）放大，原版在上、新版在下，有客户端时带武器。看完把判断记下（`motion --review`、`sheet check --grip-ok` 或 `stage --agent-ok`）。
1. `dnfmodel sheet import ... --dry-run` 看 `segments.png` 和检查图，再正式导入。拳头偏了：在动作表上找拳心，`--anchors "9:196,372|240,380"` 加 `--align grip-feet`；超出 ±8% 说明手臂画得不对，重画。
2. `dnfmodel sheet check <ID> --slots 9-12` 看检查图：原版带武器 | 新版带武器 | 新版空手 | 握点放大。
3. `dnfmodel patch <ID> grip-check`（导出前 `--weapon=all`）。看 `flagged`、`manual`；`missing` 导出前必须为空。
4. 亲眼看过后再确认：`dnfmodel sheet check <ID> --slots 9-12 --grip-ok --hand both --note "两只拳都包住拳套，肘部连贯"`。两个握点的帧必须写 `--hand 1`、`--hand 2` 或 `both`，`--note` 写两只手各自看到了什么。没看图不要确认。
5. 工作台开关装备连播常用动作和玩家点名的帧。

## 返修策略

| 看到的 | 做法 |
|---|---|
| 整个人偏了几像素，手和脚一起偏 | 一级：`dnfmodel repair shift <ID> --frame 10 --dx 2 --dy -1`，或重新导入时 `--anchors '{"9":{"dx":2,"dy":-1}}'` |
| 拳头差一点，手臂走向对 | 重新导入时给拳心 `--anchors` + `--align grip-feet` |
| 脚和头都对，只有手腕或前臂偏 | 二级：`dnfmodel repair prepare <ID> --frame 10 --part 前手`，从正确的肩侧重画肩、肘、手，袖口连贯 |
| 手别、透视或肩肘方向错 | 三级：`repair prepare ... --whole` 整帧重画这一格 |
| 原版目标点本身错（落在袖子、刀尖） | 修 `review_frames`（`sheet targets --set` 或 `--none`），不改画稿 |

不要：拉长手臂、从别的帧剪贴手臂、移动装备迁就画稿、只为让检查通过而平移整人掩盖单手错误。更多见 [repair.md](../repair.md)。
