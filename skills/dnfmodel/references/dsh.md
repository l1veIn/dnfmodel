# 用 dsh 和文字模型做第一份补丁

玩家可以直接说「我想把驭剑士的雷鸣千军破改成金色，只改火属性。先让我看看效果。」下面的命令由 Agent 执行。只查资料不需要建角色工程、找游戏目录或询问显卡。

## 在 dsh 里找到技能

已启用默认文件系统技能目录的 dsh 能读取 `~/.agents/skills/dnfmodel`。已有这一份时直接加载。需要独立安装时用当前版本的启动器执行 `setup --agent dsh --no-python`。这一步只安装技能，默认放在 `~/.dsh/skills/dnfmodel`，设置过 `DSH_HOME` 则放在它的 `skills/dnfmodel` 目录。

- 在加载的技能目录里定位 `bin/dnfmodel.cjs`。下文的 `dnfmodel` 代表 `node "SKILL_DIR/bin/dnfmodel.cjs"`，不要依赖当前工作目录或全局命令。
- 专用副本用 `rollback --agent dsh` 和 `uninstall --agent dsh` 管理。`--agent all` 保持原有范围，只操作 Codex 和 Claude Code。卸载专用副本后，dsh 仍可能读到共享副本。
- 名字冲突时查看实际加载的路径。默认先查项目的 `.dsh/skills`、`.agents/skills`，再查自定义目录、用户 dsh 目录和共享目录。共享目录可能由 `DSH_AGENTS_HOME` 指定。自定义配置关闭默认目录时，使用已安装启动器的绝对路径。文字模型需要宿主允许读文件和执行命令。

## 先给一个小而明确的结果

用玩家的本机录像查动作时，按[录像分段](replay.md)执行。 `dnfmodel replay plan 女鬼剑 雷鸣千军破 --json` 只需 Python 标准库，先看推荐段、起止时间与缺口。全职业索引只取目标职业需要的部分，避免把完整清单传给模型。渲染时用 `--render`，把返回的动作对照页交给玩家。

已有 Node 18+ 和 64 位 Python 3.11+ 的电脑，在技能就绪后可以离线执行下列查询，无需客户端、显卡或图像库。缺少 Python 时启动器可能尝试下载运行环境。需要严格离线时设置 `DNFMODEL_OFFLINE=1` 并使用现有解释器。

```
dnfmodel fx atlas --json
dnfmodel extras 女鬼剑 驭剑士 --type fx --json
dnfmodel fx plan 女鬼剑 驭剑士 雷鸣千军破 --element 火 --brief --json
dnfmodel control 弓箭手 02 --json
```

只按问题选一条执行。玩家想自己挑时给出 `atlas` 的网页链接。计划里读 `候选层`、`保留`、`暂停原因`、`提示`，不要向玩家粘贴整份 JSON。当前索引的例子可以这样答复。

> 雷鸣千军破有 46 层，火属性独用 4 层，涉及 45 个帧位。其余 42 层会保留。接下来可以用本机原版做金色对照。

若 `暂停原因` 非空，先解释影响。例如女机械的 RX-78 可能与男机械共用。不要为了让命令成功自行放开共用范围或采信推测。

## 从计划到回读

玩家要看对比时再使用本机客户端和工作台依赖。正常启动器会按需准备图像和视频库。换色、导出、检查和制作动作参考均可用 CPU。

启用 `DNFMODEL_OFFLINE=1` 后，启动器只查现有 Python 环境，不运行 uv、pip 或下载程序。预览、导出、`extras --check` 和 `control --render` 需要已装好 Pillow、NumPy、SciPy、PyAV 的解释器。在本机找到完整环境后用 `DNFMODEL_PYTHON` 指向它的可执行文件。若缺依赖，启动器会停止，仍可继续上面的纯文字查询。这个开关控制启动器准备运行环境，调用第三方服务另需玩家授权。

```
dnfmodel fx preview 女鬼剑 驭剑士 雷鸣千军破 --element 火 --map "橙>金,红>金" --json
dnfmodel fx build "<本次预览返回的 ticket>" --json
```

先展示 `preview` 对照页，按玩家要求决定是否导出。仅能处理文字的模型可以核对图层范围、保留项和回读记录，不能声称目检通过。核对原始游戏资源时使用 `extras --check`。若本机版本与记录不一致，先说明差异。

整身换装另看[动作控制片](portable-control.md)。控制片提供动作参考，制作新人物画面仍需要可用画稿、回片或获授权的生成能力。不要自动上传、查价、付费、安装游戏补丁或启动游戏。
