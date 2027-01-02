# Claude 大小姐 v12 · 第 104、105 帧重画

用户要求修正这两帧的原版姿势与尺寸，并再出一个版本。已更新工作台并以 v11 为底生成 v12 候选 NPK 和 ZIP；本轮没有替换游戏文件，游戏仍安装 v11。问题 #11 为已修待用户复核，没有代用户记录认可。

第 104 帧（工具 103）恢复低伏撑地、后伸臂、前腿折收和后腿伸展。第 105 帧（工具 104）恢复前后腿屈收、肩背转动及后伸臂。完整长裙、橙发、花饰、黑金与奶油色服装保留，让衣裙跟随腿部动作折叠，不再用竖直钟形裙遮住整段动作。

同坐标原尺寸外框如下，包含头发、衣裙与手靴，不代表人体等比缩放量：

| 用户帧 | 原版宽×高 | v11 宽×高 | v12 宽×高 |
|---|---:|---:|---:|
| 104 | 115×65 | 111×101 | 117×67 |
| 105 | 88×77 | 103×98 | 83×78 |

以眼部、靴端和第 104 帧手腕等解剖位置作统一比例及平移校准，不按完整裙摆外框强行拉伸。锚点最大残差分别为 3.49px、2.87px。第 105 帧后伸手为张手，原版近似握拳，手指投影更远、手势略低；独立复核认为不阻碍本候选发布，但这是可见差异，不声称逐像素复刻。长裙仍遮挡部分后膝细节，动态手感与配时需用户实际检查。

包中 7766 条路径及顺序保持，37 个皮肤路径共用更新身体；仅修改工具 103/104，其余 141 帧原始索引头、压缩流、坐标及解码 RGBA 全部保持，7729 条非皮肤 payload 与 v11 逐字节一致。第 44 帧、滑铲、机械技能、一觉、武器和切入图均继承。

- NPK：`output/claude_gunner_v12/A_Claude_FGunner_v12.NPK`
- ZIP：`output/claude_gunner_v12/A_Claude_FGunner_v12.zip`
- NPK 大小：240,664,568 字节，约 229.5 MiB
- NPK SHA256：`0cbfde193769e71edf90aa2e4b546fc8809e64a8f63a5ef7d15edfbdba2a437e`
- 构建及独立包回读：同目录 `validation.json`、`independent_validation.json`
- 对照：同目录 `preview/comparison.png`、`preview/frames104_105.gif`
- 前后衔接：同目录 `preview/context_frames103_108.png`、`preview/context_frames103_108.gif`

## 制作来源及重现

采用内置 `image_gen` 逐帧绘制，没有外部 CLI/API 或 65535 调用。初次包含游戏皮肤底层的参考被工具拒绝；之后全部改用完整着装原图与抽象关节图，完成两帧各三轮，均选 v3。透明 PNG 的 alpha=0 区域可能有隐藏 RGB 背景，合成和缩放使用预乘 alpha，不把隐藏像素当作背景光晕保留到成品。

- 原画：`output/validation/claude_flykick_repair_2026-11-11/raw/frame104_v3.png`、`frame105_v3.png`
- 每轮原画、输入参考和提示词 SHA：同目录 `generation_record.json`
- 完整提示词：`design/claude_gunner/flykick_frame104_prompt_v1.txt` 至 `v3.txt`，以及 `flykick_frame105_prompt_v1.txt` 至 `v3.txt`
- 拟合配置：`design/claude_gunner/flykick_repair.json`
- stage/apply：`scripts/fix_claude_flykick.py`
- 增量打包：`scripts/package_claude_flykick_v12.py`
- 独立包校验：`validation/validate_claude_flykick_v12.py`

生产只改变两张 native、两张 HD、一份 selection，并新增两张 hdfit；其他 141 张 native、同段其他三行 selection、所有旧 NPK（含游戏 v11）均通过 SHA 保护。工作台实际回读两帧的 alpha 和可见 RGBA 与生产 native 一致。生产备份、范围校验和独立视觉报告在本轮 validation 目录。

native 成品为权威来源；不要运行全局 `final`，它会覆盖其他已经审核的局部修复。本版用户审美复核和实机验证尚未完成，没有启动或关闭游戏。

## 安装、回退和卸载

本版尚未安装。需要手动安装时先退出游戏，将 `ImagePacks2/A_Claude_FGunner_v11.NPK` 移出并备份，再放入 v12 NPK；不要让两个 Claude 人物包并存。其他项目、共享界面及 buff 无需改动。

回退时退出游戏，移出 v12 并恢复备份的 v11。卸载则退出游戏后移走 v12 NPK。既有 v11 的 v10 备份与恢复命令保持不变。

本次使用内置生图，工具未提供单次独立计费金额；没有新增 65535/视频/API 调用费用。Claude 娘为民间二创，非 Anthropic 官方形象，原作者及授权未核实，仅自用。
