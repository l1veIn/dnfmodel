# 环境检查和首次运行

玩家不应该需要知道 Python、依赖或目录。你来跑检查，只告诉玩家结论和需要做的那一件事。

## 检查

```
dnfmodel doctor --json                 基本检查（新角色第一步，只跑这一条）
dnfmodel doctor --for audio|video      玩家要配音、音效或 Buff/觉醒动画时才查
dnfmodel doctor --project <ID>         按这个工程选了的模块检查
```

退出码：0 就绪，2 游戏路径待定，3 运行环境有问题。doctor 会分开说“Skill 和运行环境”与“游戏客户端”两件事：前者就绪、后者也找到了就直接建工程，**不要再向玩家确认环境**；只有游戏没找到或有多个时才找玩家（见下）。首次运行会在 `%LOCALAPPDATA%\dnfmodel` 准备 Python 和依赖（约 90 MB，需联网），命令在沙箱里被拦时请求联网权限后重试。

配音服务、视频工具、Bink 编码器缺失只影响对应模块，不阻塞角色制作；玩家没要这些就不要提。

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

基础角色用**当前 Agent 会话自己的**出图能力（如 Codex 的图像生成），程序检测不到，你自己确认：

- 能出图：主动用它，按动作表整张生成（一张表 4–12 格），不要逐帧出图。先确认真能出图（已经出过或先试一张），再向玩家承诺。
- 不能出图：照实说。先完成设定、动作规划和逐帧提示词，玩家换到能出图的环境继续（工程会保存进度）。
- 不要为了出图调用玩家没授权的第三方付费接口。`DNF_IMAGE_CLI` 是玩家自己配置的外部出图命令，只在玩家明确要求并同意费用时使用。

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
