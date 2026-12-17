# 长发、长裙、飘带、披风和尾巴

松散的东西（长发、马尾、长裙、围巾、披风、飘带、尾巴）最能让角色“活”起来，也最容易出错：它们会误导定位、撑大外框、挡住手脚，还会被模型画丢或画成另一种东西。

## 要点

- **根部固定，末端随动。** 围巾、披巾从固定点自然下垂，有动作才随惯性回摆（kit/motion_review.md）。头发动的时候头皮不能跟着动（Gemini 猫娘：玩家说“需要头发动的时候总是把头皮也动了”）。
- **滞后，不领先。** 运动中松散物拖在后面、慢半拍，从不决定头在哪。走跑定位看脸，不看发尾和裙摆。
- **身体带动衣服。** 抬腿时裙摆掀开、露出那条腿和鞋，同时仍盖住臀部；步子拉开时裙摆张开（kit/prompts.md、鲸鱼娘 `design/fatfish_whale_maid/write_motions.py`）。
- **定位用鞋，不用裙摆。** 裙摆可以比靴底低：女枪手滑铲原版前靴最低 y327，裙摆最低 y335（已知，motion_rules.json）。
- **大附件每张表都写一句**：多大、从哪长出、朝哪边；修复时写明在图的哪一侧，并写“绝不能出现在另一侧”（kit/prompts.md）。
- **玩家要的大轮廓不要擅自缩。** 为了小尺寸可读而缩短袖子、翅膀、尾巴会被玩家发现（龙娘 v01：“华丽的袖子没了，尾巴和翅膀变短，颜色变了”，`docs/gpt_dragon_slayer_v02.md`，用户偏好）。代价是外框变宽、遮挡增多，要在小样阶段告诉玩家。
- **外框和面积不是身高。** 长发、宽袖、尾巴、长衣摆会撑大外框和面积，按它们缩放会把人体缩小（Gemini 猫娘约 0.87，`docs/gemini_neutral_pilot_2026-11-13.md`）。
- **身体不动、只有发衣动的段**（滑铲、冲刺、加 Buff）：同一个身体，只让头发、衣摆、尾巴变化（Claude 女枪手滑铲两帧只允许发梢和裙边变化，`docs/claude_slide_repair_2026-11-10.md`；motion_rules.json gunner_at 已知）。

## 常见错误（历史案例）

| 案例 | 错在哪 | 教训 |
|---|---|---|
| 松本乱菊待机 | 四张独立画稿让披巾在第 12 帧突然分叉、尾端下跳 13px | 同一站姿加短节垂带，尾端滞后于肩（`design/rangiku_fslayer_pilot_v03/README.md`，角色个性） |
| Claude 女枪手飞踢第 104 帧 | 保护区把披肩当固定件锁住；玩家：“应该跟着手臂扬起” | 披风受力跟着手臂，只重画披肩部分后通过（`design/claude_gunner/workbench/issues.jsonl`、`docs/claude_gunner_v14.md`） |
| Claude 女枪手长裙走路（视频路线） | 步幅小、像小碎步，加强提示词无效 | 改用逐帧动作表重画摆臂、步幅和裙摆（`docs/claude_gunner_v01.md`、`v02.md`） |
| Claude 女枪手飞踢第 104/105 帧 | 竖直钟形裙遮住腿部动作 | 改为让裙随腿折叠（`docs/claude_gunner_v12.md`，角色个性；第 44 帧则保留了遮挡，两种处理都有） |
| Gemini 猫娘加 Buff | 锁身体时连压在腿上的尾巴一起锁，“像被切帧” | 只锁腰以上，尾巴整条取自同一变体（`docs/gemini_fighter_v05.md`） |
| Gemini 猫娘尾巴 | 玩家要“俏皮一点”的摆动，又嫌“尾巴甩动幅度太大” | 摆幅不超过尾巴本身宽度；旧尾巴压在腿上的像素要一起换掉（`design/gemini_fighter_v05/workbench/issues.jsonl`，用户偏好） |
| 鲸鱼娘第 97–100 帧 | 尾巴长到身前 | 写明朝右时尾巴在左侧（`design/fatfish_whale_maid/write_repairs.py`） |
| 鲸鱼娘落花掌第 67–69 帧、召唤、跳跃平 A | 抬腿位置被尾巴占了；手臂被头发挡住 | 手和袖子要画在头发、尾巴、裙子前面（`docs/fatfish_final_v06.md`、`design/fatfish_whale_maid/patch.json` hands_rule） |
| 鲸鱼娘呆毛 | 玩家：“这四帧可以让呆毛动一下，而且这个动作里呆毛感觉很短” | 沿原形加长并局部轻摆，其余像素不动，一次通过（`design/fatfish_whale_maid/workbench/issues.jsonl`，用户偏好） |
| 松本乱菊（短发） | 只有正面图时，模型在背面和动态姿势里给短发画出长发，写了“Never any long hair”也会出现 | 导入后逐格查发长，发现就单独返修（`design/rangiku_fslayer_v04/repairs_mid.json`，角色个性；风险是共性，推断） |
| 历史宫格和姿势骨架路线 | 尾巴丢失、画成衣服、几乎不动 | 人体骨架不表达尾巴头发，大附件必须在提示词里单独写（`docs/fatfish_research_summary_2026-10-24.md`） |

## 生成提示要点

与 `assets/motion_rules.json` 和 `sheet plan` 的固定提示一致：

- 固定提示已经写了：长发、围巾、袖子、下摆跟随运动，拖在后面、慢一点，从不领先。
- run 规则：头发和布料拖在运动后面，它们从不决定头的位置。
- 职业规则：女枪手滑铲两格身体、脸、靴子完全相同，只有头发、外套和裙子动。
- 你补充说明时：写大附件的大小、根部位置和朝向；长裙写“裙摆随前腿摆动，每只靴子清楚地从裙下迈出”；只要发衣微动就写“the hair ends, hem and sleeve flutter a little differently, while her head and body stay in place”（kit/prompts.md）。

## 检查方法

- 拼图：`dnfmodel boards <ID> --clip <动作> --kind near,seam --frames 12`：看松散物在相邻帧和循环接缝处有没有突然分叉、跳动。看完把判断记下（`motion --review`、`sheet check --grip-ok` 或 `stage --agent-ok`）。
- `dnfmodel motion` 的头和脚轨迹优先取脸和鞋，不取发尾和裙摆；报告里松散物造成的“外框变大”只当线索。
- 工作台原速连播，看松散物是否滞后、是否突然分叉或跳动、根部有没有跟着乱动；首尾接缝处特别看。
- 开关装备看松散物有没有挡住握点（挡住时报告可能显示为“握住了”，见 [hands.md](hands.md)）。

## 返修策略

| 看到的 | 做法 |
|---|---|
| 某一帧飘带分叉、跳动 | 只重画松散物，身体保持 |
| 头发动、头皮跟着动 | 锁头和头皮，只改长发 |
| 尾巴、头发跑到另一侧 | 重画这几格，提示词写明在哪一侧、绝不能在另一侧 |
| 裙摆挡住腿或鞋 | 按动作需要让裙摆张开或折叠，和玩家确认过的设计一致 |
| 外框大但人体比例对 | 保留 |
