# 环境检查和首次运行

玩家不应该需要知道 Python、依赖或目录。你来跑检查，只把结论和需要玩家做的一件事告诉他。

## 检查

```
dnfmodel doctor --json                 基本检查
dnfmodel doctor --for audio            还要做配音或音效时
dnfmodel doctor --for video            还要做 Buff/觉醒动画时
dnfmodel doctor --project <ID>         按这个工程选了的模块检查
```

退出码：0 就绪，2 游戏路径待定，3 运行环境有问题。首次运行会在 `%LOCALAPPDATA%\dnfmodel` 准备 Python 和依赖（约 90 MB，需联网，之后离线可用）。命令在沙箱里被拦时，说明需要联网下载依赖，请求权限后重试。

可选能力（配音服务、视频工具、Bink 编码器）缺失只影响对应模块，不阻塞角色制作。没选配音就不要提 ElevenLabs，没选视频就不要提视频模型。

## 游戏客户端

- 检查会自动搜常见安装位置（WeGame、腾讯游戏目录、各盘符）。
- **找到一个**：直接用，告诉玩家用的是哪个。
- **找到多个**：`dnfmodel game --list --json` 列出来让玩家选，然后 `dnfmodel game --set <路径>`。
- **一个都没找到**：请玩家打开 WeGame → 地下城与勇士 → 设置（齿轮）→ 游戏目录 → 打开目录，把资源管理器地址栏的路径复制给你。玩家给的路径可以是游戏根目录或 `ImagePacks2`，`dnfmodel game --set <路径>` 会验证并保存。
- 环境变量 `DNF_IMAGEPACKS2` 与保存的路径冲突时，向玩家说明两边各是什么，按玩家的选择只在本次命令里处理。
- 没有客户端也可以先做访谈、视觉设定和动作规划，但**不能把猜测当成原版资源**。

## 目录

| 位置 | 内容 | 升级或卸载 Skill 时 |
|---|---|---|
| Skill 目录（`~/.agents/skills/dnfmodel` 等） | 说明和程序 | 替换 |
| `%LOCALAPPDATA%\dnfmodel` | Python 环境、配置、密钥设置、旧版备份 | 保留 |
| 工作区（默认 `~/DNFModel`） | 工程、素材、成品、导出、快照 | **永不删除** |

`dnfmodel workspace` 看工作区；`dnfmodel workspace --set D:\我的补丁` 换位置（不搬文件，只是指向）。支持中文和空格路径。

## 出图能力

基础角色用**当前 Agent 会话自己的**看图和出图能力（Codex 的图像生成、Claude 能看图等）。程序检测不到这一项，你要自己确认：

- 能出图：先出一张试试，确认可用再向玩家承诺。
- 不能出图：照实说。可以先完成访谈、视觉设定、动作规划和逐帧提示词，玩家换到能出图的环境继续（工程会保存进度）。
- 不要为了出图去调用玩家没授权的第三方付费接口。项目里的 `DNF_IMAGE_CLI` 是玩家自己配置的外部出图命令，只在玩家明确要求并同意费用时使用。

## 安装方式（给玩家或排查用）

两条路线装出来的 Skill 一样，前提和升级、回退的方式不同：

| | npm 路线 `npx -y dnfmodel` | Skills CLI 路线 `npx -y skills add l1veIn/dnfmodel --skill dnfmodel -g -a codex -y` |
|---|---|---|
| 需要 | Node.js 18 以上 | Node.js 22.20 以上（skills 1.11.0 的要求）和 **Git**（从 GitHub 克隆）。没有 Git 会报 `spawn git ENOENT` |
| 装到哪 | Codex `~/.agents/skills/dnfmodel`、Claude Code `~/.claude/skills/dnfmodel`（自动识别，`--agent` 可指定） | `-a codex` 时 `~/.agents/skills/dnfmodel` |
| 运行环境 | 安装时就准备 Python 和依赖并检查 | 第一次运行 dnfmodel 命令时才准备 |
| 升级 | `npx -y dnfmodel@latest`：替换前先把旧版复制到 `%LOCALAPPDATA%\dnfmodel\skill-backups` | 重跑 `skills add`：直接覆盖文件夹，Skills CLI 自己不备份 |
| 回退 | `npx -y dnfmodel rollback`（Claude Code 加 `--agent claude`） | 同左（需要 Node 18 以上），或 `node ~/.agents/skills/dnfmodel/bin/dnfmodel.cjs rollback` |
| 卸载 | `npx -y dnfmodel uninstall` | `npx -y skills remove dnfmodel -g`（让 Skills CLI 自己的登记也删掉）；用 `dnfmodel uninstall` 也能删文件，但 `skills list` 仍会显示它 |

回退靠启动器保存的副本：每个版本**第一次在这台电脑上运行任何 dnfmodel 命令时**，启动器会把它复制一份到 `skill-backups`（每个 Agent 最多保留 3 个不同版本）。所以用 `skills add` 升级后也能回退到之前用过的版本；装上后一次都没运行过的版本没有副本，这时用 `npx -y dnfmodel@<版本号> setup` 装回指定版本。回退只处理上面两个全局目录，项目内的 `.agents/skills` 不管。启动器不改 Skills CLI 的登记文件（`~/.agents/.skill-lock.json`），所以用启动器回退后，`skills list` 显示的版本号可能还是新版本，以 `dnfmodel where` 为准。

- 卸载：`npx -y dnfmodel uninstall`，工作区保留。
