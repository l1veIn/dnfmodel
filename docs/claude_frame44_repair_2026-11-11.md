# Claude 大小姐第 44 帧重画

用户指出第 44 帧应像原版一样更接近第 43 帧，旧补丁却提前变成第 45 帧的后仰与抬手。用户帧号从 1 开始，本轮目标为工具 slot43 / `0043.png`，属于“俯身蓄力”。

已按官方分层合成的第 43、44、45 帧核对。以已通过第 43 帧 HD 原画为编辑底图，用内置 `image_gen` 重画第 44 帧，保持较直上身、相同头高及低位伸掌，只作手指、发梢和裙褶的细微变化。没有使用 65535/API CLI，未查询余额或产生该服务调用费用；内置工具未提供本次独立计费金额。

提示词：`design/claude_gunner/frame44_repair_prompt_v1.txt`。
配置：`design/claude_gunner/frame44_repair.json`。
生成原画：`output/validation/claude_frame44_repair_2026-11-11/raw/frame44_imagegen_v1.png`。
可复现 stage/apply 入口：`scripts/fix_claude_frame44.py`。

对透明原画按第 43 帧的有效 alpha 外框高度作统一比例归一化，沿用第 43 帧的位置和冻结调色板，输出 500×500 硬 alpha 精灵。没有从已降采样 native 反向放大 HD，没有贴原职业的手。native 可见框为 `[242,219,329,332]`，与第 43 帧一致；鞋底 y332 与官方目标一致，头顶相对官方高 1px，沿用本段已通过的第 43 帧。长裙造型使原版腿部的动作幅度部分被裙身遮挡，此轮不改角色设计。

已更新工作台的 `native_frames/0043.png`、本段 `hd/0043.png` 和 `selection.json` 中 slot43 的来源/定位信息，另新增原先不存在的 `hdfit/0043.png`，避免旧渲染入口读取不一致来源。其余 142 张 native、同段其他 11 行 selection、其他动作与全部 Claude NPK 保持不变。更新前 400 个生产文件的 SHA 清单及备份保存在本轮 validation 目录，范围校验通过。更新后的 selection 标记 native 为权威来源；不要运行全局 `final`，它会覆盖其他已审核局部修复。

目视检查和独立代理复核均通过：新帧保持 43→44 近似、44→45 明显变化的姿态关系；透明边缘无碎点，可见像素为单一连通区域。与第 43 帧的轮廓 IoU 为 0.9696，与第 45 帧为 0.7603。像素指标仅辅助验证姿态关系，不代表人工审美验收。

对照图：`output/validation/claude_frame44_repair_2026-11-11/comparison.png`。
三帧动画：`output/validation/claude_frame44_repair_2026-11-11/frames43_44_45.gif`。
生成输入及成品哈希：同目录 `stage_report.json`。
范围校验：同目录 `stage_validation.json`、`apply_validation.json`、`independent_validation.json`。
工作台实际接口回读：同目录 `workbench_validation.json`；按动作裁切框比对新帧的 alpha 及可见 RGBA 完全一致，来源为 `imagegen_frame44_v1`。

已记录问题 #10，状态为已修待用户复核。此轮仅更新工作台，没有打包、安装或启动游戏，尚未实机验证。游戏内仍使用现有 v10；本轮无卸载操作。Claude 娘为民间二创，非 Anthropic 官方形象，原作者及授权未核实，仅自用。

## 后续认可与安装

用户随后在聊天确认“可以,更新一下打包进游戏吧”，已记录 #10 的用户认可及打包安装授权。2026-11-11 14:12（北京时间）已以 v10 为底构建并安装 [v11](claude_gunner_v11.md)，仅替换 slot43；其余 142 帧及 7729 条非皮肤 payload 保持，独立回读和安装 SHA 校验通过。旧 v10 已备份，可退出游戏后回退。此项仍未启动游戏，实机验证待用户。
