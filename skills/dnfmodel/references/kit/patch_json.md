<!-- 由 scripts/build_dnfmodel_skill.py 生成，源文件 .claude/skills/dnf-character-patch/references/patch_json.md -->
# patch.json 字段

位于 `design/<id>/patch.json`。新项目参考 `design/gemini_fighter_v05/patch.json` 的灰素模和拳套配置。左轮和旧版配置见 `design/claude_gunner/patch.json`。

| 字段 | 说明 |
|---|---|
| `title` | 对照页和说明的标题，如 `女枪手 · Claude 大小姐` |
| `version` | 版本号，决定 NPK 文件名 `<npk_stem>_v02.NPK`。低于它的旧版在安装时移出游戏目录 |
| `class`, `equipment` | 决定包名 `sprite_character_<class>_<equipment>_*` |
| `frames` | 主骨架原版帧数，`survey` 给出。重复画稿仍保留原编号和槽位，其他骨架留在包外 |
| `materials` | `materials/` 下的目录，放合成帧 |
| `out` | `output/` 下的产物目录，每个版本一个 |
| `master` | `parts/raw/` 下选定的母版文件 |
| `npk_stem` | 以 `A_` 开头，排在官方包之后才能生效 |
| `body` | 皮肤层，如 `skin/sg_body0000` |
| `composite_order` | 合成原版参考图的图层，从后到前。只影响参考图和审核页里原版的颜色，不影响轮廓、对齐和握点。`init` 按资源库里的游戏 z 值排序（`scripts/dnf_kb.py draw <职业>` 可查）；资源库没有某层的 z 值时才是猜的。2026-11-08 之前建的补丁（龙娘、大小姐、鲸鱼娘女仆）用的是旧的猜测顺序 |
| `figure_layers` | 算身体轮廓的图层，不含头发、帽子，否则会影响选帧和对齐 |
| `cover_layers` | 盖住皮肤的衣服图层，`visible_skin` 模式用来找露出的手 |
| `weapon` | 涉及武器贴合时配原版武器层，例如 `{"kind": "rev", "label": "左轮", "layers": ["gg_rev0000b", "gg_rev0000c"]}`。挥砍特效 `x` 层不用于找握点。所选图层帧数至少为 `frames`（女法师短杖 `a`、`b` 只有 155 帧，用 `c`、`d`），`init` 优先选帧数足够的层，若没有匹配项会退回原列表，需人工核对。武器贴合不在项目范围内时可省略 |
| `hand_detect` | `visible_skin`、`arm_end` 或 `weapon_center`。拳套、指虎这类包在拳头外面的武器用 `weapon_center`，露出的皮肤常是手腕，实际拳心要对着武器块中心。见 [主流程](https://github.com/l1veIn/dnfmodel/blob/main/.claude/skills/dnf-character-patch/SKILL.md) |
| `grips_per_frame` | `arm_end` 模式下每帧握几处，默认 1 |
| `grip_fallback` | `arm_end` 模式下皮肤找不到手时（手套、袖子盖住），改用刀柄和人物的接触点当握点，默认 false |
| `grip_gap` | 配合 `grip_fallback`：刀柄和护手之间的缺口（原版手套遮住的部分）才是握点；离握点超过 12px 的手不移动，避免拽错手。默认 false |
| `graft_hands` | 是否把原版手部像素贴到最上层，默认 true |
| `skin_rule` | 查找手部肤色的阈值。用动作表里的手取样，肤色和衣料接近时分开检查。淡肤色配淡紫阴影时可加 `"blue_below_green": true` |
| `standing_frames` | `[起, 止]`，手臂自然下垂的站姿帧，用于量身材和指定母版姿势。按接触表确认 `init` 初值 `[0, 3]`，例如女法师用 `[12, 13]`，Gemini 用 `[109, 109]` |
| `height_ratio` | 母版和动作表定尺参考，默认 0.98。开 `pose_ref` 时为带发型、耳朵等附件的成品总高除以灰素模总高。不开时与原版参考比较，例如 GPT 龙娘含角用 1.02。身体比例用 `proportion` 逐点复核。快速过渡的外框高度允许变化，避免按此值逐帧压缩 |
| `video_margin` | 使用 H3 的段才用。按左、上、右、下给长发、裙摆和运动范围留白 |
| `most_move` | 手臂最多拉伸多少 px，默认 18，超过会保留原画并报 `too far`。小幅偏差才适合修正，约 10–12px 已值得放大复核。动作轮廓或手臂结构不对时用改手表（`handfix-*`）重画，避免拖歪头和脚 |
| `grade` | 默认 `{"contrast": 1.22, "saturation": 1.32}`，沿用早期视频调色。对照母版和原生尺寸调数值，浅色服装容易被默认增益推得过浓。`cool_hue_shift` 转动紫色调（240–300°），如 `-14`，皮肤不受影响。`"clean_whites": true` 提亮偏灰的白色（围裙、荷叶边），阴影偏淡冷蓝，暖色皮肤不动。也可传 `{"max_s", "min_v", "lift", "keep_s", "tint"}` 微调。鲸鱼娘曾因统一降到 1.08/1.05 显灰，恢复增益配合 `clean_whites` 后改善 |
| `ink` | 轮廓外缘混入的颜色 `[R, G, B]`，默认藏青 `[16, 18, 46]`。要和角色描边同色 |
| `sheet_style` | 动作表提示词的 Style 句，默认要求粗描边和饱和色。浅色、低饱和的角色要改写 |
| `preview_box` | 对照页裁切框，省略时按全部帧自动算 |
| `character` | `name`、`reference_image`、`identity`、`hands_rule`；`extra_references` 是母版额外发送的参考图路径列表（如原画） |
| `license_note` | 形象来源和授权说明，写进安装说明 |
| `pose_ref` | 新项目用身体和必要鞋层生成灰素模，例如 `{"layers": ["skin/ft_body0000", "shoes/ft_shoes0000a", "shoes/ft_shoes0000b"], "gray": true}`。用于母版比例、动作表姿势参考和切表对位，排除会误导模型的辫子、鞭子和衣摆。`holds.json` 的 `loose` 等模式也用它当身体轮廓 |
| `keep_frames` | `{"from": "output/<快照>/native_frames", "frames": [0, 1, 32]}` 指向独立的审核快照。每轮通过后把通过的 native 帧复制进去并登记工具帧号。`final` 调色、对位、贴手和锁定完成后按字节恢复快照，保留修改时间 |
| `motion_review.actions` | 可选，按动作名指定复核组，例如 `{"跃起": "core", "胸前举手": "standard", "翻转": "fast"}`。只影响复核顺序和重点。普通跳跃按常用动作精修。配置层级和检查方法见[动作复核顺序](motion_review.md) |

定位选项 `free_pose` 放在 [`clips.json` 对应段](prompts.md#clipsjson)。需要避免按轮廓底部自动落地时，单独设置 `"free_pose": true`，与 `"anchor": "head"` 互斥。默认沿用原定位。运行 `fit-scales` 会直接更新 `frame_scales.json`，采样和写入均跳过 `free_pose` 段、`keep_frames` 和 `hand_fixes.json` 登记的槽，旧系数仍需核查。

局部修复的持久输入放在动作表、`hand_fixes.json`、`holds.json` 或 HD 源帧里。以前只手改 `native_frames/` 的冻结版本，应以现有完整 NPK 增量构建，旧全量 `final` 会覆盖这类修补。需要保留已有非人物资产时用 `build-over <完整基包>` 或对应的专项增量打包入口。
