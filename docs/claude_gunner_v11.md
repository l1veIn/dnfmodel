# Claude 大小姐 v11 · 第 44 帧修复

用户于 2026-11-11 在聊天确认“可以,更新一下打包进游戏吧”，认可当前重画并明确授权打包安装。已于当天 14:12（北京时间）安装完成。

以当前已安装 v10 为底，仅替换工具 slot43（审核台第 44 帧）。新帧保持第 43 帧的较直上身、头高及低位手势，细改手指、发梢与裙褶，不再提前出现第 45 帧的后仰抬手。原画、参考及提示词见 [制作记录](claude_frame44_repair_2026-11-11.md)。

7766 条路径及顺序保持，37 个皮肤路径继续共用同一身体 IMG。其余 142 帧的原始索引头、压缩流、坐标及 RGBA 与 v10 一致，7729 条非皮肤 payload 逐字节不变；滑铲两帧修复、机械技能、一觉、武器和切入图均继承。

- NPK：`output/claude_gunner_v11/A_Claude_FGunner_v11.NPK`
- 压缩发布包：`output/claude_gunner_v11/A_Claude_FGunner_v11.zip`
- 大小：240,668,505 字节，约 229.5 MiB
- SHA256：`393dcc1040fa96ba61b5f7934a899d1490d389beca6ce417fa9e09d951fbac53`
- 构建和独立回读验证：同目录 `validation.json`、`independent_validation.json`
- 对照图与三帧动图：同目录 `preview/comparison.png`、`preview/frames43_44_45.gif`
- 增量打包器：`scripts/package_claude_frame44_v11.py`
- 安装及恢复入口：`scripts/install_claude_frame44_v11.py`

已安装到 `C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2/A_Claude_FGunner_v11.NPK`，文件 SHA 与构建结果一致。游戏目录中只保留人物 v11；旧人物 v10 已备份于 `output/claude_gunner_v11/install_backup/20261111_141258_911381/`，备份 SHA 与原安装文件一致。安装回执为同输出目录 `installation.json`。

退出游戏后，运行该备份目录的 `恢复到v10.cmd` 可回退。卸载则退出游戏后移出 `A_Claude_FGunner_v11.NPK`；不要把两个 Claude 人物包同时放进 ImagePacks2。

安装前后其他 NPK/buff 的文件清单、大小及修改时间保持，其他自定义补丁与 buff 的 SHA 一致。共享界面 v01、Claude 已定版 buff v07 和其他项目继续沿用，没有修改官方包或 Video 文件。安装程序未启动或关闭游戏，第 44 帧尚未实机验证。

本轮仅打包已通过的原画，没有新增生图、视频或 65535/API 调用费用。Claude 娘为民间二创，非 Anthropic 官方形象，原作者及授权未核实，仅自用。
