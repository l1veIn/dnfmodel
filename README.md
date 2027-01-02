# dnfmodel · DNF 角色外观与技能特效制作工艺

`dnfmodel` 是面向 **[布丁酱 PuddingChan](https://budingjiang.com)** 与开源引擎 **[pudding-mcp](https://github.com/l1veIn/pudding-mcp)** 打造的官方 **DNF 补丁制作工艺（Craft）**。

> **职责分工**
> - **[pudding-mcp](https://github.com/l1veIn/pudding-mcp)**：负责 DNF 世界知识查询（职业、动作帧、武器与技能资源）、补丁库检索下载、布丁云算力调度与一键投稿。
> - **`dnfmodel`（本仓库）**：专注补丁**制作流水线**——从一张角色参考图或技能改色想法出发，引导 AI 完成定妆、动作小样/试录、全套生成、握点与前景质检，直到导出可直接安装的 NPK 与对比 GIF。

## 这套工艺能做什么

| 制作场景 | 直接对 AI 助手说 | 运行条件 |
|---|---|---|
| 技能特效换色 / 改色 | “把驭剑士雷鸣千军破的光属性改成金色，其他属性别动，先看对比。” | 本机 DNF 客户端 + CPU，满意后导出 NPK |
| 角色整身外观（本地显卡） | 拖入一张角色图：“我想把女格斗家改成这个角色，先出定妆和小样。” | 本机 DNF 客户端 + NVIDIA 12GB+ 显存（RTX 20 系及以上） |
| 角色整身外观（无高配显卡） | 同上，发图并说明目标职业 | 按需调用 **布丁云** 算力，或改走逐张绘制路径 |
| 录像辅助切段与动作控制片 | “按普通版雷鸣千军破的实际出招顺序，切出动作并生成参考控制片。” | 本机 DNF 客户端 + 技能录像（[详见说明](skills/dnfmodel/references/replay.md)） |

## 怎么用（推荐：布丁酱 + pudding-mcp）

1. **下载布丁酱**：前往官网 **[budingjiang.com](https://budingjiang.com)** 下载免安装绿色单文件 `布丁酱.exe`（Windows x64）。
2. **4 步引导一键配好**：打开布丁酱「创作中心」，一键安装并接入开源 **[pudding-mcp](https://github.com/l1veIn/pudding-mcp)**（自动识别 Codex、Claude Code、Cursor、Antigravity、Gemini CLI、DeepSeek Harness 等 8 大 AI 助手），并在「工艺商店」一键安装官方 **`dnfmodel`** 工艺。
3. **发图开工**：重启一次 AI 助手，拖入角色参考图或描述想改的技能，直接说：

```
把这张角色图做成 DNF 女格斗家外观补丁，先通过 pudding_craft 读取本机工艺，出四组动作小样给我看看！
```

4. **看图拍板与导出**：整身制作中途只需确认四次——**选定妆（4 选 1）→ 看试录/四组小样 → 验收对比成品 → 导出 NPK**。哪里不对直接说（例如“跑步时左手握点偏了”），满意后即可在布丁酱「稿件管理」或通过 MCP 一键投稿分享。

<details>
<summary>高级用法：不使用布丁酱，独立命令行安装</summary>

如果只需要脱离布丁酱单独调用本仓库工艺，可在支持终端命令的 AI 助手中运行：

```
npx -y dnfmodel
```

升级：`npx -y dnfmodel@latest` · 回退：`npx -y dnfmodel rollback` · 卸载：`npx -y dnfmodel uninstall`

</details>

## 我的电脑行不行

工艺会自动检测你的本机配置，选择最合适的制作路线：

| 本机配置 | 推荐路线 |
|---|---|
| Windows + NVIDIA 12GB+ 显存（RTX 20 系或更新）+ 32GB 内存 + 50GB 可用空间 | 本机照原版动作直录并落成像素（MiniMax H3，首次约下载 37GB 模型，整套约 1–2 小时） |
| 轻薄本 / 无独显 / 显存不足 | 技能改色直接 CPU 本地完成；整身角色可通过布丁酱内置 **布丁云** 按次调用云端生图与动作视频，或走逐张绘制路线 |

## 注意事项

- **仅改外观，不改数值**：本工艺只生成标准外观/特效 NPK 补丁，不修改游戏机制与数值；通过布丁酱可随时一键安装或还原。
- **不会私自改游戏或扣费**：所有下载、云端用点与写入操作均需你明确确认。
- **AI 生成标注与模型许可**：公开发布 AI 生成补丁时请如实注明。本地录动作所用的 MiniMax H3 模型许可**不包括美国、欧盟、英国和韩国**，下载前会展示许可要点，经你同意后才会下载。
- **离线检查与实机确认**：工艺内置握点、前景遮挡与原版对比复核，但最终表现仍建议进游戏实机确认。

---

许可：[MIT](LICENSE)。本仓库不附带任何游戏资源；补丁涉及的游戏素材与角色形象归各自权利人所有。

[布丁酱官网](https://budingjiang.com) · [pudding-mcp 开源仓库](https://github.com/l1veIn/pudding-mcp) · [架构说明](docs/dnfmodel/architecture.md) · [已知限制](docs/dnfmodel/limitations.md) · [验收指南](docs/dnfmodel/acceptance.md) · [历史测试报告](https://github.com/l1veIn/dnfmodel/blob/main/docs/dnfmodel/test_report.md)
