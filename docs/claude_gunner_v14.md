# Claude 大小姐 v14 · 第104帧披肩随抬臂扬起

**后续状态：本版已由用户认可，于2026-11-11安装并定为稳定版1.0。** 当前安装、稳定冻结与历史清理以 [稳定版1.0](stable_1_0.md) 为准；下文保留本版制作候选时的过程和校验含义。

用户纠正：带 Claude 花徽的披肩应当跟着手臂扬起。v13只修肩袖连接，同时固定了花徽布面，遗漏了披肩本身的受力和翻折。本版按这项纠正重画抬臂侧肩片，工作台已更新并生成v14候选；未安装，游戏仍v11，待用户审美复核及实机验证。

带花徽的外侧肩片向左上抬起，搭在抬起的泡袖外侧，金边有自由翻卷和背面阴影。花徽随布面上移、斜转和透视收窄；旧低垂的花徽片已移除，露出下方衣袖和衣褶。领口胸前花扣保持固定，另一侧靠支撑手臂的披肩继续下垂，整体仍是柔软披肩。原尺寸下斜面花徽比原来的大正面图案识别性弱，属于这次布面转向的可见代价。

采用一次内置image_gen局部编辑，保持原身体缩放和位置，仅整合披肩、附近肩袖与相邻发束。前轮的cape_flower保护已取消；本轮单独保护的是胸前领口花扣，与肩上移动的花徽区分开。原尺寸577像素变化，允许区域外RGBA差0；脸、后手腕、下半身和支撑臂保护差0。第105帧及142其他native、同段另外4行selection和所有旧NPK均保持。工作台实际回读的新帧alpha及可见RGBA与生产native一致。

## 产物

- NPK：`output/claude_gunner_v14/A_Claude_FGunner_v14.NPK`
- ZIP：`output/claude_gunner_v14/A_Claude_FGunner_v14.zip`
- NPK大小：240,664,566字节，约229.5 MiB
- NPK SHA256：`1e1a0058e069ed01a3d8ac2b0150169a8eb4257de19594ab52d4470b2fe4f6a0`
- 构建/独立回读：同目录 `validation.json`、`independent_validation.json`
- 原画布面对照：同目录 `preview/raw_cape_comparison.png`
- 原尺寸放大对照：同目录 `preview/cape_closeup.png`
- 整帧对照：同目录 `preview/comparison.png`

以v13为底只替换工具103（用户104）。其他142帧原header、压缩流、坐标和解码RGBA不变，7729条非skin payload逐字节保持；7766路径顺序与37skin共用关系保持。第105帧继续沿用v12/v13，已有的张手差异保持。

## 来源与复现

- 提示词：`design/claude_gunner/flykick_cape_prompt_v1.txt`
- 生成原画：`output/validation/claude_flykick_cape_repair_2026-11-11/raw/frame104_cape_v1.png`
- 输入、输出、提示词SHA及生成方式：同validation目录 `generation_record.json`
- 局部整合配置：`design/claude_gunner/flykick_cape_repair.json`
- stage/apply：`scripts/fix_claude_flykick_cape.py`
- 增量打包：`scripts/package_claude_flykick_cape_v14.py`
- 独立回读：`validation/validate_claude_flykick_cape_v14.py`

原画、native和HD基底在本轮before目录冻结，所有允许/保护/差异mask及独立范围验证保留。只使用统一缩放和平移对位，原身体校准不变，没有重跑全局final。native为权威成品，不要运行全局final。

本版未安装，没有启停游戏。安装时先退出游戏，备份并移出当前Claude人物v11，再放入v14 NPK，勿并存多个人物版本。回退则退出游戏后移出v14、恢复v11；卸载只需移出v14。其他项目、共享界面、buff及Video文件保持。

没有65535或外部API调用，内置生图未提供独立计费金额。Claude娘为民间二创，非Anthropic官方形象，作者及授权未核实，仅自用。
