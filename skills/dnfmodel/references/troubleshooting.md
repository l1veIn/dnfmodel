# 排查

先跑 `dnfmodel doctor --json`，按结果处理。自己能解决的自己解决，只告诉玩家需要做的那一件事。

| 现象 | 原因和处理 |
|---|---|
| 首次运行很久、下载失败 | 正在准备 Python 和依赖（约 90 MB）。在沙箱里需要联网权限；网络访问不了 PyPI 时，可设置环境变量 `DNFMODEL_PIP_INDEX_URL` 指向玩家信任的镜像后重试。失败后重跑会接着装。 |
| 找不到 Python | 启动器会下载校验过的 uv 并在 `%LOCALAPPDATA%\dnfmodel` 里装 Python 3.12，不改系统。离线环境请玩家装 64 位 Python 3.12。 |
| 退出码 2：游戏路径待定 | 见 [setup.md](setup.md) 的“游戏客户端”。 |
| 退出码 3：运行环境有问题 | 看 doctor 的 ✗ 项。依赖坏了可以删掉 `%LOCALAPPDATA%\dnfmodel\venv-*` 后重跑，工程不受影响。 |
| 工作区不可写 | `dnfmodel workspace --set <可写目录>`。不要把工作区放在游戏目录或 Program Files。 |
| 工作台打不开 | `dnfmodel workbench <ID> --no-browser --verify` 会返回实际端口；端口被占用会换一个。只监听 127.0.0.1，别的设备打不开是正常的。 |
| 升级后工作台输出“旧版工作台还开着” | 升级前打开的工作台不会被复用（它缺新版的简洁视图）。能证明是本工作区开的（有本工作区的关闭口令）就自动关掉换新版（`restarted`）；证明不了就不碰它，在别的端口另开新版（`old_workbench`，里面的 `how` 是关掉旧的办法）。只把新地址给玩家，再把 `how` 用玩家听得懂的话转告。 |
| `workbench --verify` 退出码 4 | 工作台已启动（`reachable: true`），但还没有可以给玩家看的动作（`ready: false`），原因在 `reason`。常见是小样还没画完一组动作，先把帧补齐再核对，别把链接当成小样发给玩家。退出码 0 才表示可以交小样。 |
| 审核页顶部或 `--verify` 的 `problems` 出现“……没能读出来” | 导出的补丁里某类附加外观（转职附加外观、皮肤等）读取失败，人物动作照常可以复核。看工程的 `design/<ID>/workbench/worker.log`，把原因告诉玩家时只说哪部分暂时看不到。 |
| 审核页没有动作 | `partial_review` 工程只显示帧齐的动作；检查 `native_frames` 里对应文件是否齐全。 |
| 工作台看不到装备 | 工程缺 `workbench/character_preview.json`，用 `dnfmodel new` 建的工程会自动生成。 |
| 帧号对不上 | 工作台帧号从 1 开始，文件序号和 IMG 索引从 0 开始。 |
| 游戏更新后补丁失效 | 原版资源变了。`dnfmodel catalog <职业>` 重新核对帧数，帧数变了需要重新分段。 |
| 音效不生效 | 确认包放在 `SoundPacks`（不是 `ImagePacks2`）、放之前退出了游戏，并且同一事件的随机变体都换了。目前只实机确认过女法师普攻，见 [audio.md](audio.md)。 |
| Bink 编码器缺失 | Buff 动画需要 RAD Video Tools，见 [video.md](video.md)。其他工作不受影响。 |
| 中文路径乱码 | 所有命令都按 UTF-8 运行。如果你自己写 PowerShell 命令，路径用单引号。 |
| 升级后工程不见了 | 工程在工作区，不在 Skill 目录。`dnfmodel workspace` 看位置；`dnfmodel projects` 列出。 |
| 想回到旧版 Skill | `npx -y dnfmodel rollback`，或 `npx -y dnfmodel@<版本> setup`。只有在这台电脑上运行过的版本才有备份，见 [setup.md](setup.md) 的“安装方式”。 |
| `--json` 命令第一次运行时输出里混着安装信息 | 不应发生：准备环境的进度都写到标准错误，标准输出只有命令结果。若仍出现，说明用的是旧版启动器，先升级。 |

## 绝不为省事做的事

- 关闭安全检查、覆盖已有工程、删除玩家文件。
- 从别的目录拷虚拟环境或别人的账号配置。
- 改用玩家没授权的外部付费服务。
- 启动游戏、写游戏目录（除非玩家明确要求安装）。
