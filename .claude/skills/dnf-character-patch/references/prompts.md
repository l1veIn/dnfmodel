# 母版和动作表

## 母版提示词（`design/<id>/master_prompt.txt`）

参考图 1 定形象。有三视图时优先用它确认翅膀、尾巴和服装在不同角度的连接。新项目用 `pose_ref` 生成灰素模，参考图 2 用 `master-refs` 导出的原版自然垂手站姿。先在接触表确认 `standing_frames`，再用 `measure` 量下巴、肩线、腰、垂手拳头、胯、膝、踝的比例，避开发饰和耳朵对头高的干扰。出图后用 `proportion <名字>` 叠素模回量，再用 `small <名字>` 看原生尺寸的形象和辨识度。

```text
Full-body character art for a 2D action game, used as the appearance master for animation. Draw exactly one figure. <参考图是三视图时加：This is not a turnaround sheet.>

Image 1 is the authority on her design: <发型、脸、服装、配色>. Reproduce this exact design and its overall silhouette.
Image 2 is the gray mannequin for pose and anatomy: <朝向和姿势>. Match the head size, shoulder line, arm and leg lengths, body proportions and joint positions. Take the character design from Image 1.

Keep these large shapes at their full size, as in Image 1:
- <每个标志性大件一行，写明大小和连接位置。手要露在外面，比如 "the drape hangs behind the forearm, and the hand stays bare and visible in front of it">

Simplify only what is inside these shapes, because the game sprite is very small. Keep the silhouette and do not shrink anything to do this:
- <流苏、链子、鳞片网、小褶皱各写成几个大形状>

<要去掉的配饰记录在差异表。武器由游戏独立绘制时，写 Her hands are empty.>

Anatomical landmarks, as fractions from the crown of the head to the soles of the boots. Exclude ears, horns, ornaments and stray hair from the measurement.
- Chin at <实测头高>, shoulder line at <实测肩线>.
- Waist at <实测腰线>, relaxed fists at <实测拳位>, hips at <实测胯位>.
- Knees at <实测膝位>, ankles at <实测踝位>.
- <下摆位置。露出脚，脚步才看得见>

Colors, the same as Image 1, with no added color blocks: <颜色。阴影色和描边色给 RGB，并写 Never <容易偏到的颜色>>.

Style: clean cel shading, flat colors, crisp edges, outlines thick enough to separate shapes when small. No painterly texture, no pixel art.
Fill most of the image height, with everything fully visible and a small margin. Every shape is fully opaque. Background: completely flat uniform medium gray, RGB 128 128 128. No shadow, no floor, no effects, no text.
```

经验：

- 尺寸上限和否定句的约束力远强于“参考图”。写 “no more than 0.14 of her height”，模型就真的画小，参考图拦不住。这种句子只在用户同意收小时才写。
- 但精确比例模型不一定照做：要下巴在 0.15，画成 0.172；要尾鳍宽 0.15，画成 0.107。出图后用 `dev/grid_<名字>.png` 回量，别以为写了就对。想改相对大小，写“比 Image 1 短三分之一”“粗一半”比写绝对比例更有效。
- 头发、头饰、耳朵这些头部大件写“和头的比例同 Image 1”，否则头收小时它们不跟着缩，就成了大头。
- 改动已定稿的母版时，只给母版一张参考图，开头写清“只改这几处，其他一律不变”。用 `master-edit`。
- 给配色也一样：写了 “periwinkle” “dark indigo”，整套配色就换了。想还原就写 “the same as Image 1”，再给实测 RGB。
- 模型给的色相仍可能偏 10° 以上（GPT 龙娘要求 264°，画出 276°）。用 `colors` 量，用 `grade.cool_hue_shift` 后期校正，不用重画。
- 按项目的武器覆盖范围决定手持物。游戏单独叠加的武器留给原武器层，母版双手留空。属于角色造型的手持物如需删改，记入差异表。

定稿时列出和参考图的差异，注明哪些造型保留、简化、改动或移除，附大图、`proportion` 叠图和 `small` 对比。已经定稿的特征照原决定执行。用户授权继续时，记录实际采用的差异。

### 小尺寸清晰度（用户问“原版为什么更清晰”时）

- 用原版骨架的尺寸检查 1:1 精灵。人物站高因职业而异，画大后会在游戏里占更多像素。动作表和修图保留高清源，最终从 HD 一次缩至原生尺寸。原尺寸和放大图都看，确认关键轮廓、手和配饰没有因缩图变得难辨认。
- 格式不是瓶颈：原版人物图层是 IMG V4，每层一个十几色的调色板，ARGB1555（1 位透明）；我们写的是 V2 ARGB8888，颜色和半透明都不受限。
- 原版清晰，是因为手工像素画：整个人约 55 色，深色描边，明暗是大块的，每个像素都是有意放的。高清图缩下来的人物有 160 色左右，很多是平均出来的中间色，看着软。Gemini v05 实测：只调缩小算法（减到 48 色、去孤立像素、改半透明边）看不出明显提升。
- 真正有效的是画风：母版和动作表写明粗深描边、两三档的赛璐璐明暗、高对比、头发分成少数几大缕、少画小饰物。浅色、粉彩、细碎设计的角色缩小后最糊，定母版时就把这个代价告诉用户。

## `identity`（`patch.json` 的 `character.identity`）

一段话写清形象，每张表和每段视频都会用。范例：

> the same tall slim elegant lady, very long straight orange hair, orange flower hair ornament with a black ribbon, high ruffled collar with an orange flower brooch and black cravat, cream capelet, full cream sleeves with frilled cuffs, black corset with gold buttons, floor-length bell gown with a cream center, orange front panel, black side panels, gold trim, orange flower bows and a frilled hem, white lace-up boots. Pale skin. Bare hands.

## 动作表（`design/<id>/pose_sheets.json`）

新项目默认按原动作分表，每个不同姿势占一格。灰素模给身体姿势，母版给角色造型。把原装扮、辫子、鞭子和武器外形留在各自的参考层。持武器先核对真实握点再画。优先精修待机、走跑和普通跳跃的小样，再铺开整套。详见[动作复核顺序](motion_review.md)。

```json
{
 "reload": {
  "frames": [4, 5, 6, 7, 8, 9],
  "cols": 3,
  "size": "16:9",
  "ref_cells": [0, 1, 4, 5],
  "mark_grips": true,
  "clips": {
   "clip_004_009": [
    {"slot": 4, "cell": 0}, {"slot": 5, "cell": 1}, {"slot": 6, "cell": 2},
    {"slot": 7, "cell": 3}, {"slot": 8, "cell": 4}, {"slot": 9, "cell": 5}
   ]
  },
  "motion": "In order, describe the hand placement and reload phase in each cell."
 }
}
```

- `frames`：表里每格的原版帧。可以从不同段取，但一张表内角色最一致，所以连续动作放同一张。
- `size` 和 `cols`：`16:9` 常排 3 列 6 格或 4 列 8 格，`3:2` 可排 3 列 6 格。跨度大的动作可用 2 列并加大 `pad_x`。将多个单帧修补合并到一张修复表可节省生成费用，幅度大或需要独立构图时可单独画。本轮预算以 `cost` 和当前回执为准。
- `pad_x`、`pad_y`：默认 70、24。大翅膀或裙摆可将 `pad_y` 加到 40，修复表可以用 110、50。保留已画表原有取景参数，新增留白用于新表。切表按连通人物归格，跨格线时先核查原画与 HD 裁片。人物碰到整张图像边缘并被截断时，增大留白重画。
- `zoom`：固定切割比例。重新导出原版后，已画好的表要写上当时的值，否则比例会变。没写时按原版大小算。原版身高变了，`ref_cells` 算出的缩放也会跟着变，切完用 `sizes` 复核。
- `mark_grips`：`true` 时参考图的握点上画品红圆点，提示词会要求拳头放到点上。涉及武器贴合的动作表用它，在发图前用真实武器层检查疑似落在刀身、脚或头上的点。即使沿用原版武器图像，只要需要确认握持也要标点。
- `references`：额外参考图（相对项目根目录的路径），排在母版和素模表后面，依次是 Image 3、Image 4……。用户点名要某个旧版的样子时用（Gemini 休闲待机参考 v02 的成品），`motion` 里写明每张图的用途，并强调按 Image 1 的比例画。
- 原版只有轻微、连贯整体摇摆的例外可写 `{"slot": 5, "cell": 4, "from_slot": 4, "micro": "source"}`，复用第 4 帧成品并按原版素模测得的位移摆动（`kit/process.py` 的 `source_micro`）。适用性以原生尺寸连播确认；可见动作变化和呼吸优先画相位或用同底变体。
- `replace`：修复表用，`{"64": 0, "170": 1}` 把第 0、1 格写进这两帧所属的段，不用拆段，大小会自动换算。修复表没有 `clips`。重切原表会盖掉修复，所以用 `sheets-cut`，它最后才切修复表。
- `ref_cells`：选头在上、脚在下、四肢位置容易读的格子，按这些格的缩放系数中位数给整表定尺。避开翻转、倒地和高举手臂等轮廓高度失真的格子。切完用 `sizes` 初查，长发、宽袖和大尾巴影响外框或面积时，以素模比例、脚底和真实握点复核。都不合适时（如滑铲）可写 `head_ref`，用另一张表的头宽推算 `{"sheet": "walk", "ref_head_px": 79, "ref_scale": 0.871, "head_px": 84}`，头宽在显示 2000 宽的图上量。
- `clips`：把格子分给帧。
- `micro`：兼容旧版的局部像素位移，适合已有少量技术校正，如保持头大小、只补跑步某帧腰以下的长度。键是帧号，修复表也能用。数值用 `moving` 或原版对位量取，单位都是游戏像素。
  - `shear`：`[[身高比例, dx], ...]`，这个高度的整行左右移，头发、尾巴会跟着动。脚尖处写 0。
  - `lift`：同样的写法，上下移。
  - `moves`：`[{"poly": [[x, y], ...], "dx": 1, "dy": 0, "feather": 14}]`，只移动多边形内的部分，比如手臂、一缕头发。坐标是这一格画稿的像素。
- `hold`：`true` 时沿用第一帧的位置，用于同底局部合成的表。像素保护由 `holds.json` 指定，例如 `feet` 固定鞋底、`loose` 保身体、`diff` 保留同底变体中连到握点的手臂差异。看原版确定什么动、什么稳。整图各自生成后硬拼会出现裂头、碎边或移位，优先从同一个底图派生，再检查锁定范围和接缝。
- `phase`：旧的微动写法，全身一起摆，幅度固定，待机用它会显得扭曲，新表不要用。
- 每个 `clips` 里的段都要在 `clips.json` 中标 `"sheet": "<表名>"`。

## `motion` 怎么写

`motion` 是唯一按动作写的部分，决定这张表的好坏。

- 写之前看 `sheet-refs` 生成的 `poses_<表名>_marked.png`，上面有格号和握点红圈（这张不会发给模型）。GPT 龙娘 v01 有两次把后手方向写反，白花了重画费。
- 逐格说明：哪格双手在哪、朝哪、哪条腿抬。参考图的姿势模型能看懂，文字用来消除歧义。
- 待机交代围巾的固定点、自然下垂方向和呼吸回位。走跑两半步分别写支撑腿、远手摆向及肩肘连接，避免双手一起向前。普通跳跃写清起跳、腾空与落地的重心变化，保持脸、身形和持握一致。
- 快速翻转或攻击过渡写清朝向、手别、握点和遮挡，给头、四肢和衣袖留足空间。按正常速度看动作是否连贯，略大的单帧无需为等高重画。停留较久的姿势单独细看。
- 写清运动方向和松散物方向。精灵默认朝右。曾经把向右滑铲写成向左，头发就飘反了。
- 让身体带动衣服：“the hem swings forward with the leading leg and each boot steps clearly out from under the hem”。
- 长裙遮腿时，说明步子拉开时裙摆要张开、掀起。
- 要微动就直说哪些部位在两格之间不同：“the hair ends, hem and sleeve flutter a little differently, while her head and body stay in place”。
- 手部任务写具体的手形：“both palms press together upright in front of her chest”。
- 大附件每张表都写一句：多大、从哪长出、朝哪边。修复时写明在图的哪一侧，还要写“绝不能出现在另一侧”。第一遍举手不到位时，把“手臂要够到品红圆点”写在 `motion` 最前面，并写清拳头比头顶高。
- 参考里若仍有原版短裙、靴子或挂饰，写明服装以母版为准。裙长不同时写清裙摆随腿抬起，腿和鞋露在原版的腿脚位置。
- 不同段的 `motion` 常有同样的规则，可以写一段公共文字加到每张表前面（范例 `design/fatfish_whale_maid/write_motions.py`）。留着 `TODO` 的表 `sheet-draw` 会拒绝发送。

固定规则（同一角色、灰底、手要露出、松散物方向）已在工具的提示词模板里，不用重复。

## `clips.json`

```json
{"clips": [
 {"name": "待机", "start": 0, "end": 3, "sheet": "idle"},
 {"name": "上弹", "start": 4, "end": 9, "sheet": "reload"},
 {"name": "翻身倒立", "start": 116, "end": 118, "sheet": "flip", "free_pose": true}
]}
```

`"anchor": "head"`：原版走路或跑步的头与躯干稳定时按头定位，避免逐帧贴鞋底造成上下顶头。原画顶端是角、耳朵或飘发时，调整 `anchor_px` 让定位包含脸。复核支撑脚与腾空帧相位，再决定是否修局部长度。

`"free_pose": true` 用于倒立、空中翻转等最低点不能代表脚底的段，与 `"anchor": "head"` 互斥。只在需要的段上设置，必要时把起跳、空中过渡和落地拆段。`final` 跳过该段的自动落地，`match-sizes` 跳过整段，`fit-scales` 不从该段采样也不为其写入系数。仍要核对初始切表对位、已有缩放设置和最终握点。省略时沿用原有定位逻辑，动作名称和复核分组不会触发改图。

每帧归入一个段，示例只列了部分区间。有 `sheet` 的段走动作表。`name` 显示在对照页上，一个段只归一张表，长动作拆段时给同一动作写相同的 `"action": "动作名"`。工作台按这个字段合并展示。分段优先用现有的用户动作标注，例如 `design/fatfish/action_catalog/manual_motion.json`。

旧项目未填写 `sheet` 的段由 H3 处理，要填写 `motion`，循环段可另写 `loop` 指定参考视频帧数。新项目仅在大幅翻滚、布料展开等连续运动需要视频且握持和逐帧相位允许时，用一段小样验证 H3。全屏三觉切入走独立的连续视频工艺，见 [技能与演出](effects.md)。
