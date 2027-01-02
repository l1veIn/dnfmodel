# Claude 大小姐 v13 · 第104帧肩袖连接修复

用户指出 v12 第104帧上侧手臂与肩膀衔接不自然。已局部重画工具103的后肩、上臂袖笼和相邻遮挡，更新工作台并生成 v13 候选包。未安装，游戏仍为 v11；用户审美和实机复核待完成。

旧图白色泡袖的近端在后脑蝴蝶结和发根旁消失，与披肩下的肩关节之间缺少可读出的连续上臂。新图将上臂连续接到披肩后侧下缘，形成后肩→上臂→肘→前臂→腕的链路，调整少量挡住肩根的发束与丝带尾部。保留泡袖造型，近肩处略丰厚。

使用内置 `image_gen` 一次局部编辑。为修正生成图画布的轻微变化，按未改动的衣裙特征作统一比例与平移对位；沿用 v12 原身体校准，不重新缩放或移动姿势。只取允许区域内的新肩袖像素，并锁定原尺寸允许区域之外的全部 RGBA。曾尝试过宽的头饰保护范围，会把空白或旧丝带切边带回接缝；最终收窄为脸、手腕、披肩花纹保护，并允许贴近上臂的少量头发/丝带遮挡随之更新，未将中间候选写入生产。

- 第104帧仅 220 个原尺寸像素变化；允许区域外 RGBA 差异为 0。
- 脸、后伸手腕、披肩花纹显式保护区域差异为 0。
- 第105帧和其余142张 native、其他动作及旧 NPK 哈希保持。
- 原画与成品均保留透明背景；native 硬 alpha、单一连通区域，无独立碎点。
- 工作台实际回读与发布 native 的 alpha 和可见 RGBA 一致。

## 产物与校验

以 v12 为底，仅替换工具103。7766路径及顺序、37个skin共享保持；其他142帧的原header、压缩流、坐标和解码RGBA均不变，7729条非皮肤payload逐字节一致。第105帧继续沿用v12，其张手相对原版握拳的可见差异也继续保留。

- NPK：`output/claude_gunner_v13/A_Claude_FGunner_v13.NPK`
- ZIP：`output/claude_gunner_v13/A_Claude_FGunner_v13.zip`
- NPK大小：240,664,524字节，约229.5 MiB
- NPK SHA256：`cc0526fe9a1fee533d095893de41a305ea4bcb9708cbab626f6b09976d8442bd`
- 构建与独立包回读：同目录 `validation.json`、`independent_validation.json`
- 肩部原尺寸放大对照：同目录 `preview/shoulder_closeup.png`
- 肩部原画对照：同目录 `preview/raw_shoulder_comparison.png`
- 整帧对照：同目录 `preview/comparison.png`

## 原画与复现

- 编辑提示词：`design/claude_gunner/flykick_shoulder_prompt_v1.txt`
- 生成图：`output/validation/claude_flykick_shoulder_repair_2026-11-11/raw/frame104_shoulder_v1.png`
- 局部合成配置：`design/claude_gunner/flykick_shoulder_repair.json`
- 生成来源、原始输入/输出与提示词SHA：同validation目录 `generation_record.json`
- stage/apply：`scripts/fix_claude_flykick_shoulder.py`
- 增量打包：`scripts/package_claude_flykick_shoulder_v13.py`
- 独立包校验：`validation/validate_claude_flykick_shoulder_v13.py`

生产只改 native0103、HD0103、hdfit0103 和该段 selection；其他4行 selection 不变。允许/保护/差异mask、更新前备份、stage/apply报告和独立范围验证均在本轮validation目录。native为权威成品，不要运行全局final。

本版尚未安装或实机验证，没有启动或关闭游戏。若手动安装，先退出游戏，把现有人物v11移出并备份，再将v13 NPK放入ImagePacks2；勿将多个Claude人物包并存。退出游戏后移出v13、恢复v11即可回退；卸载则只移出v13。共享界面和buff无需改变。

没有调用65535或外部API；内置生图未提供独立计费金额。Claude娘为民间二创，非Anthropic官方形象，原作者与授权未核实，仅自用。
