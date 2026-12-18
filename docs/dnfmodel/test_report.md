# dnfmodel 测试报告

## 第二轮（0.2.0 候选，2026-12-17）

开发机：Windows 11 Pro 10.0.26300 x64，Node v24.18.1 / npm 12.0.2，Python 3.12.10，DNF 客户端在 `C:\WeGameApps\地下城与勇士：创新世纪`。没有启动游戏，没有写游戏目录，没有调用付费服务；收费相关测试都用本机替身服务器并统计请求数。

```
python scripts/build_dnfmodel_skill.py --check      与源码一致（99 个生成文件），没有多余文件
python -X utf8 -m unittest discover -s tests -v     Ran 135 tests in 264.6s — OK (skipped=1)
```

| 文件 | 数量 | 本轮 | 说明 |
|---|---|---|---|
| test_bootstrap | 8 | 改 1 | 一直失败的那项是测试本身的问题：Agent 终端设置了 `NoDefaultCurrentDirectoryInExePath=1`，裸文件名调用 cmd 找不到当前目录的启动器；改用 `.\` 后通过 |
| test_character_catalog | 5 | — | 1 项跳过：可选的全客户端逐层解码审计（`DNF_FULL_CLIENT_AUDIT`） |
| test_clean_dashboard、test_dnf_paths、test_grip_check、test_img_decode、test_package_starter | 26 | 加 1 | 原有；test_dnf_paths 加环境变量冲突的说明 |
| test_dnfmodel | 22 | 改 | 音频测试改用 `--custom-path`；缺密钥测试改为指向不通的本机地址 |
| test_dnfmodel_game | 4 | 改 | 用本机客户端：两种骨架、工作台问题单、导出（导出文本不含本机路径、写明未解决的问题单）、旧工程 |
| **test_dnfmodel_flow** | 20 | 新 | 小样记录与推断、工作台首页一致、确认门槛、“满意后做全套”与“只做小样”、职业来源、估时、复核提示；动作表 plan/import/check（含验收的真实 pilot.png）、冻结、锚点、杂点、风格锚点、恢复保留原图和确认 |
| **test_dnfmodel_history** | 14 | 新 | 精确恢复（新进程比合成图）、分层工程、零帧快照、注入失败回滚、文件占用回滚、只恢复画面、另存、批量导入重试、不覆盖、空 designs、Doro 编辑器、完整/轻量备份换机、乱菊带快照换机、同秒快照 |
| **test_dnfmodel_media** | 22 | 新 | 收费确认（ComfyUI、command、配音命令：未确认 0 请求 0 子进程）、`budget.paid=none` 优先、上限、三种 `video import`、无 FFmpeg 体检、输出扩展名、音效路径、模块状态 |
| **test_dnfmodel_package** | 14 | 新 | 运行时导入闭包、附加外观读取失败仍能审人物、空工程 verify 退出 4、首次 JSON 干净、skills add 后回退、备份上限、发行清单探针、打包安装后导出→重启→切武器→提问题→再导出 |

独立验收（见 round2_acceptance.md）发现的 D1–D10 修完后新增 8 个回归测试：帮助页、不可写工作区、握点没核对、只做小样、参考图、问到的能力没就绪、ComfyUI 报错、环境变量冲突；另有 3 个测试加了检查。

第一次全量运行时有 2 项失败：我在测试进行中改了 `scripts/workbench/progress.py`，prepack 发现发行包与源码不一致而拒绝打包（这正是它该做的）。重新生成后全量再跑，结果如上。

候选包 `output/dnfmodel-0.2.0-候选-4534c58/dnfmodel-0.2.0.tgz`（sha256 `29afb006…ae435552`）。独立验收记录见 [round2_acceptance.md](round2_acceptance.md)。

---

## 第一轮（0.1.0）


日期：2026-12-17。分支 `feat/dnfmodel-skill`。所有结果都是本次在开发机上实际运行得到的。

**说明**：“占位帧”是 `tests/placeholder_frames.py` 生成的洋红剪影（原版轮廓 + 白色横条），“mock”是测试用提示音或彩色动画。它们只证明流程能跑通，**不代表真实绘制、真实配音或游戏内效果**。本次没有启动游戏，没有把任何文件放进游戏目录，没有调用任何付费服务。

## 环境

| 项 | 值 |
|---|---|
| 系统 | Windows 11 Pro 10.0.26300 x64 |
| Node / npm | v24.18.1 / 12.0.2 |
| Python | 开发环境 3.12.10（`.venv`：Pillow 13.0.0、NumPy 2.5.5、SciPy 1.18.1、PyAV 19.1.0）；托管安装测试得到 3.12.13 |
| DNF 客户端 | `C:\WeGameApps\地下城与勇士：创新世纪`（路径含中文和全角冒号） |
| 其他 | ffmpeg（WinGet，含 libvorbis）；RAD Video Tools（本机，未随包） |
| Agent | Codex CLI 0.130.0（本机，无法读取用户配置，见下）与 `npx @openai/codex@0.178.0`；Claude Code（本机 `claude`） |

## 自动测试

```
.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
Ran 62 tests in 72.9s — FAILED (failures=1, skipped=1)
```

| 文件 | 数量 | 结果 |
|---|---|---|
| 原有测试（bootstrap、catalog、dashboard、dnf_paths、grip_check、img_decode、package_starter） | 38 | 37 通过、1 跳过（可选全量审计）；`test_offline_empty_path_and_corrupt_cached_uv` 失败 |
| `tests/test_dnfmodel.py`（不需要游戏） | 20 | 全部通过 |
| `tests/test_dnfmodel_game.py`（需要本机客户端） | 4 | 全部通过 |

唯一失败项在改动前的基线上就失败（基线：38 个测试，1 失败 1 跳过），是旧 `打开补丁工作台.cmd` 在 `PATH` 为空时的返回码，与本次改动无关。

`test_dnfmodel.py` 覆盖：访谈（不重复问已知答案、每次 ≤2 题、“你决定”用推荐值、没选配音就不问配音）、职业推荐和共用说明、估算区分付费服务、快照/恢复（问题单保留、自动 before_restore）、另存、备份 zip、导入不覆盖、按角色名找工程、迁移空跑不写文件、视觉设定同步、音频本地导入→处理（44.1 kHz 单声道 Vorbis、去静音）→打包回读、付费服务需要 `--confirm-paid` 且未确认前不发请求、密钥不出现在任何输出和文件里（用本机 mock HTTP 服务器）、缺密钥时给终端指引、mock 标注、视频无模型时出分镜提示词、mock 视频抠像和规格（19 帧 470×668 15 fps、背景透明）、缺编码器时停在“等待编码器”、ComfyUI 拒绝非本机地址、doctor 只在选了音频时检查 ElevenLabs、工作区结构、Skill 与源码一致、SKILL.md 链接有效、包内无私有文件、启动器安装/升级/回退/卸载（伪造用户目录）、拒绝覆盖别的同名 Skill。

`test_dnfmodel_game.py` 覆盖：在中文临时工作区为女格斗家（136 帧）和女枪手（143 帧）建工程、写小样占位帧、握点检查无 flagged；启动工作台，通过 API 提交问题单，新进程 `resume` 读出问题（帧号从 1、序号从 0），快照、`issue-fix`；女枪手全部占位帧导出（NPK 解码与成品逐像素一致、GIF、清单）；从开发仓库导入松本乱菊工程到临时工作区，`grip-check --weapon=all` 和 `build` 通过，仓库原文件不变。

## 验收场景

| # | 场景 | 结果 | 证据 |
|---|---|---|---|
| A | 全新安装 → Codex 开口 | 通过 | 伪造用户目录 `干净 用户`：`npx -y --package dnfmodel-0.1.0.tgz dnfmodel setup --agent all`，Skill 装到 `.agents/skills` 和 `.claude/skills`，pip 装好依赖，doctor 全绿。Codex 0.178.0 `$dnfmodel 我要做一个角色补丁`：读 SKILL.md 和 5 个 references，运行启动器，回答“已找到客户端……先告诉我两件事”，给推荐并说明共用职业影响 |
| A' | 自然语言触发 | 通过 | Codex：“我想把火影里的纲手做成 DNF 女格斗家的外观补丁……”→“我会优先使用项目自带的 dnfmodel 技能” |
| A'' | Claude Code `/dnfmodel` | 通过 | `claude -p "/dnfmodel 我要做一个角色补丁"`：6 轮，跑环境检查，问角色和参考图（A/B/C 选项 + 推荐），如实说明本会话没有免费出图能力 |
| A''' | Skills CLI 安装 | 通过 | `npx -y skills add D:/dnfmodel --skill dnfmodel -g -a codex -y`（伪造用户目录 `技能 用户`）→ 复制含 runtime 的完整目录；首次 doctor 自动建环境 |
| A'''' | 无 Python | 通过 | `DNFMODEL_MANAGED_PYTHON=1`：下载 uv 0.12.0 并校验 → `uv python install 3.12`（3.12.13）→ venv → 依赖 → doctor 通过 |
| B | 参考图 + 职业 → 小样工作台 | 通过（占位帧） | `new tsunade --role 女格斗家` 8 秒建好；小样参考 clean/gear/guide；`workbench --verify`：“5 组动作可看，带装备对照 正常” |
| C | 游戏路径 | 通过 | 自动找到客户端；`game --set` 无效路径拒绝（退出码 2），有效路径保存到工作区 `.local/dnf.json`；`DNF_IMAGEPACKS2` 无效时 doctor 退出码 2 并给 WeGame 指引 |
| D | 不用付费 API | 通过 | 访谈、建工程、小样、握点、工作台、导出全程没有外部请求（除首次安装 PyPI） |
| E | 要配音但没 ElevenLabs | 通过 | 缺密钥时提示 `dnfmodel secret set elevenlabs`；本地文件导入→处理→打包回读一致；mock 生成→处理（libvorbis，响度 -13.5 dB 对原版 -13.6 dB）→打包 |
| F | 非预设视频模型 | 通过（mock） | 命令模板/ComfyUI 通道可配置；mock 切入 48 帧→按提示 `--frames 29`→V2 IMG 打包，回读 29 帧像素一致；mock Buff 19 帧用本机 RAD 编码，解码回读 alpha 误差 0.0 |
| G | 标问题、关闭、续作 | 通过 | 见 game 测试 2 |
| H | 旧工程 | 通过 | 松本乱菊导入临时工作区，246/246 帧，握点和打包通过；开发仓库里 8 个历史工程 `projects`/`status`/`resume` 正常读出 |
| I | 两种骨架 | 通过 | 女格斗家 136、女枪手 143、女鬼剑 246（Skill 安装副本建工程） |
| J | npm pack 隔离 | 通过 | 见下节 |
| K | 升级/卸载保留工程 | 通过 | 启动器测试：0.0.9→0.1.0 升级有备份，rollback 回 0.0.9，uninstall 后工作区工程仍在 |

## npm pack

```
npm pack --dry-run --json      # prepack 先运行 build_dnfmodel_skill.py --check
name dnfmodel  version 0.1.0  files 114  size 447 755 B  unpacked 1 401 036 B
白名单外文件：无
.npk/.img/.ogg/.bk2/__pycache__/.pyc/dnf.json/providers/.env：无
```

解压 tgz 后扫描绝对路径：只有示例文字（`D:\示例\DNF`、`D:\我的补丁`）和游戏常见安装目录名（`WeGameApps`），没有开发机路径、账号或密钥。用解压后的包在伪造用户目录完成安装和建工程，不依赖仓库、`.venv` 或开发机配置。

## 测试中发现并修复的问题

| 问题 | 影响 | 修复 |
|---|---|---|
| 启动器取 Python 路径时按系统代码页输出，Node 按 UTF-8 解析 | 用户名或路径含中文时无法建环境 | 探测命令加 `-X utf8` |
| RAD 编码器在中文路径下卡住（ANSI 程序） | 中文工作区无法编码 Buff | 在纯英文临时目录编码后拷回，编码器路径用 8.3 短路径 |
| 工作台 `/sound` 找不到条目时断开连接 | 页面播放器报错 | 转为 404 |
| 升级备份用旧安装标记里的版本号命名 | rollback 后版本显示错 | 以 `runtime/VERSION` 为准 |
| 同一秒两次快照报错 | 快速连续修改时失败 | 自动加序号 |
| `new` 遇到访谈阶段的登记会拒绝 | 访谈后无法建工程 | 允许填充同 ID 的访谈登记 |
| 视频提示词带出 `TODO` 占位身份 | 提示词质量 | 跳过占位，改用视觉设定 |
| 状态把“还有访谈问题”排在制作前面 | 下一步提示误导 | 工程建好后优先提示制作，其余问题用到时再问 |
| `npm pack --json` 被 prepack 输出污染 | 打包报告无法解析 | prepack 输出改到 stderr |

## 没有测的

- 真实出图、真实绘制全套动作（依赖会话出图能力，历史工程是证据）。
- 真实 ElevenLabs 调用、真实云端视频生成、真实 ComfyUI 工作流。
- 任何游戏内效果（音效补丁加载、新 Buff/切入在游戏里的显示）。
- 从 GitHub 远端安装（分支未推送；用本地路径和 tgz 代替）。
- 本机 Codex 0.130.0：因用户 `config.toml` 的取值和默认模型不被该版本支持而无法运行，改用 0.178.0 测试。
