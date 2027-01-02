# Claude 大小姐 v10 · 滑铲修复

用户于 2026-11-11 在聊天中确认滑铲候选“可以的”，并授权打包更新游戏。

v10 以当前已安装 v09 为底，仅替换人物工具帧 82–83（审核台第 83–84 帧）。两帧共用固定身体，只有发梢和裙边变化；原版动作高度 58px、头顶 y278 和裙底 y335 保持，前靴最低 y326 与原版相差 1px。

包中 7766 条路径与顺序保持；37 个皮肤路径共用更新后的身体 IMG。其余 141 帧原始索引头、压缩数据、坐标和 RGBA 全部保持，7729 条非皮肤 payload 与 v09 逐字节一致，机械技能、一觉立绘、武器和切入图均继承。

- NPK：`output/claude_gunner_v10/A_Claude_FGunner_v10.NPK`
- 大小：240,668,415 字节（约 229.5 MiB）
- SHA256：`6301df336a8e6fc61fec3deb20184dc331f567016caa5789700677338c68da1e`
- 构建/独立验证：同目录 `validation.json`、`independent_validation.json`
- 预览：同目录 `preview/slide.gif`、`preview/comparison.png`
- 制作说明与原画来源：`docs/claude_slide_repair_2026-11-10.md`

已安装到 `C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2/A_Claude_FGunner_v10.NPK`，安装回执为同输出目录的 `installation.json`。游戏内只保留 Claude v10；旧 v09 已校验备份于 `install_backup/20261111_000732_739769/`。退出游戏后运行该目录的 `恢复到v09.cmd` 可回退。

安装前后其他 NPK/buff 的文件清单、大小和修改时间保持；其他项目补丁与 buff 的 SHA 校验一致。没有启动或关闭游戏，没有修改官方包或 Video 文件。新滑铲尚未实机验证。共享界面 v01、已定版 Claude buff v07 独立保持。

制作使用一次内置 image_gen，没有本轮 65535 余额调用。Claude 娘为民间二创，非 Anthropic 官方形象，原作者/授权未核实，仅自用。

卸载：退出游戏后移出本次 v10 NPK；不要把 v09 和 v10 同时放入游戏目录。
