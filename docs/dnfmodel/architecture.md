# dnfmodel 架构说明（维护者）

dnfmodel 把仓库里已经验证过的补丁制作工具（`scripts/`、`.claude/skills/dnf-character-patch/`、工作台）包装成一个可以独立安装的 Agent Skill 和 npm 包。原则是**复用成熟实现，只补产品层**：NPK/IMG 读写、原版整理、握点检查、打包回读、工作台审核都沿用原代码。新代码只负责访谈、状态、版本、音频、视频、环境和安装。

## 三个位置

| 名称 | 内容 | 位置 | 由谁写 |
|---|---|---|---|
| TOOL | 程序和说明 | 开发时是仓库根目录；安装后是 `<skill>/runtime` | 安装和升级 |
| WORK | 玩家的工程：`design/ materials/ output/ exports/ backups/ kb/ .local/` | 见下文 | 制作过程 |
| STATE | 运行环境和设置：`venv-<依赖哈希>/`、`python/`、`uv-*/`、`config.json`、`providers.json`、`skill-backups/` | `%LOCALAPPDATA%\dnfmodel`（`DNFMODEL_STATE` 可改） | 启动器和设置命令 |

`scripts/dnfmodel_env.py` 是唯一决定这三个位置的地方。工作区按顺序取：

1. 环境变量 `DNFMODEL_HOME`（或命令行 `--home`）；
2. 开发仓库（TOOL 有 `.git` 和 `design/projects.json`）就用仓库本身，历史工程和 277 个旧脚本照常工作；
3. `STATE/config.json` 的 `workspace`（`dnfmodel workspace --set`）；
4. `~/DNFModel`。

原来写 `ROOT = Path(__file__).parents[2]` 的模块（工作台、kit、`new_character.py`、`dnf_kb.py` 等）改为 `from dnfmodel_env import WORK as ROOT`，读代码和资源的地方用 `TOOL`/`KIT`。游戏路径仍由 `dnf_paths.py` 管理，保存在 `WORK/.local/dnf.json`。

升级只替换 TOOL。卸载删除 Skill 目录，可选清掉 STATE 里的运行环境（`--purge-runtime`），**从不触碰 WORK**。

## 分发形态

```
skills/dnfmodel/                  ← Skills CLI 和 npm 都只发这个目录
  SKILL.md                        路由：按玩家意图指向 references
  agents/openai.yaml              Codex 显示名、默认提示、允许隐式触发
  references/*.md                 分主题的说明（访谈、环境、制作、复查、握点、音频、视频、导出、工程、排查）
  references/kit/*.md             生成：历史工艺文档（来自 .claude/skills/dnf-character-patch/references）
  bin/dnfmodel.cjs                Node 启动器（只用标准库）
  runtime/                        生成：程序白名单副本 + VERSION
```

`runtime/` 和 `references/kit/` 由 `scripts/build_dnfmodel_skill.py` 从源码按**显式白名单**生成（`SCRIPTS`、`KIT_FILES`、`KIT_DOCS`），不复制整个目录。生成时：

- 统一换行为 LF；
- 扫描本机路径（`C:\Users\…`、`D:\dnfmodel…`、`WeGameApps` 绝对路径）和疑似密钥，发现即失败；
- 把 kit 文档里指向仓库其他位置的链接改写成 GitHub 链接；
- 隐藏打包版没有数据支撑的工作台入口（试衣间、ANI 技能台、DNF 资源页）。

`--check` 比对生成结果与源码（文本按 LF 比较，其他文件逐字节）；`npm pack` 的 `prepack` 钩子和 `tests/test_dnfmodel.py` 都会运行它。根目录 `.gitattributes` 让 `package.json`、`README.md` 和 `skills/dnfmodel/` 在任何 `core.autocrlf` 下都检出为 LF，两种检出打出的 tgz 内容一致。`prepack` 依次用 `DNFMODEL_BUILD_PYTHON`、`py -3`、`python`（其他系统 `python3`、`python`）运行构建脚本，找不到 Python 时直接说明，不报成“不一致”。**改了源码要重新生成并提交 `skills/dnfmodel/`**，因为 `npx skills add l1veIn/dnfmodel` 直接从 GitHub 取这个目录。

`package.json` 的 `files` 只包含 `skills/dnfmodel/` 和 `README.md`，`bin` 指向启动器。

## 启动器 `bin/dnfmodel.cjs`

- `setup`（无参数时的默认命令）：安装 Skill → 准备 Python → `dnfmodel_cli.py setup`（建工作区、找游戏、doctor）。
- 安装位置：Codex `~/.agents/skills/dnfmodel`，Claude Code `~/.claude/skills/dnfmodel`（`CLAUDE_CONFIG_DIR` 优先）。按已有目录或命令自动识别，`--agent codex|claude|all|none` 指定。
- 安装写 `.dnfmodel-install.json`。目标目录已有**别的** Skill（`name:` 不是 dnfmodel）时拒绝覆盖。升级前把旧版完整复制到 `STATE/skill-backups/<agent>-<版本>-<时间>`，保留最近 3 份；先装到 `.installing` 再改名。
- `rollback` 从最近的备份恢复（恢复前再备份当前版本）。`uninstall` 先备份再删除。
- Python：`DNFMODEL_PYTHON` → 已建好的 `STATE/venv-<hash>` → `py -3.12/-3.13/-3.11` → PATH 里的 python → `STATE/python` 里的托管 Python → 下载 uv 0.12.0（PyPI wheel，校验 wheel 和 uv.exe 的 SHA-256，与原 `get_uv.ps1` 相同），用 `uv python install 3.12` 装到 `STATE/python`。`DNFMODEL_MANAGED_PYTHON=1` 强制走托管路径。venv 按 `requirements-workbench.txt` 的哈希命名，依赖变化自动建新环境。
- pip 用 `--isolated --only-binary=:all:`，镜像只通过 `DNFMODEL_PIP_INDEX_URL` 显式指定。
- 其余命令原样转给 `runtime/scripts/dnfmodel_cli.py`，环境里清掉 `PYTHONHOME`、`PYTHONPATH`、`PATCH_ID`。

## Python 命令层 `scripts/dnfmodel/`

| 模块 | 职责 | 复用 |
|---|---|---|
| `cli.py` | 全部子命令，`--json` 输出供 Agent 读取 | — |
| `common.py` | 注册表、工程解析（ID/名字/角色名模糊匹配）、原子写 JSON | `design/projects.json` 原格式 |
| `brief.py` + `data/interview.json` | 分阶段访谈、推荐值、“你决定”、模块开关、职业推荐、估算 | `character_catalog.py` 读本机职业 |
| `bible.py` | 视觉设定 md，同步“一句话身份”到 `patch.json.character.identity` | 出图提示词原本就读这个字段 |
| `status.py` | 从文件推算每个模块的进度和下一步 | `issues.replay`、`progress.versions`、握点报告 |
| `history.py` | 快照（带 SHA 清单）、恢复（先自动快照，问题单不回退）、另存、备份 zip、导入（永不覆盖） | — |
| `export.py` | 缺帧检查 → 过期则补跑 `grip-check --weapon=all` → `patch.py build` → 复制到 `exports/` 并写清单 | `kit/release.py` |
| `doctor.py` | 核心检查 + 只在选了音频/视频时检查对应能力 | `dnf_paths` |
| `secrets.py` | 密钥：环境变量 → Windows 凭据管理器（ctypes）→ keyring；只报状态不输出值 | — |
| `audio.py` | 原版音效目录、导入、生成（mock/ElevenLabs/命令模板）、处理（44.1 kHz 单声道、去静音、按原版响度）、打包回读 | `dnf_resources.read_npk/write_npk` |
| `video.py` | 分镜和提示词、导入、生成（mock/命令模板/本机 ComfyUI）、抠像裁切重采样、切入/插图打 V2 IMG 并逐像素回读、Buff 暂存并调 RAD 编码 | `dnf_resources.write_v2`、`encode_buff.py` |
| `migrate.py` | 检查旧工作区，可选为旧工程补 brief | — |
| `plan.py` | 制作计划 `design/<id>/production.json`：小样用哪些动作和帧（记录一次，status、resume、动作表工具、工作台都读它；没记录时按已画完的待机/跑步组推断，不再按第一个含“待机”的名字猜）、玩家是否确认小样、已冻结的动作 | `clips.json`、`materials/<id>_source/pilot/index.json` |
| `sheet.py` | 动作表工艺：`plan` 生成原版姿势参考（灰底、品红握点、带帧号对照）和提示词；`import` 去背景、去杂点和抠图描边、在不规则网格里找人物、整张表统一缩放（按原版可见身高中位数）、脚底对地面并按轮廓微调，或按 Agent 给的拳头位置对握点（`grip-feet` 最多 ±8% 统一缩放），写入前快照、冻结动作不覆盖；`check` 量身高、脚底、半透明杂点并出带武器和握点放大的检查图 | `reference_composite/frames`、`workbench/character_preview.py` 叠武器 |

访谈里“小样之后怎么办”是 `scope.after_pilot`（`full` / `ask` / `stop`）。`brief.modules()` 把“快速体验 + 满意后继续”展开成完整角色的模块；`status.py` 在玩家确认小样前把这些模块显示为“等小样确认”（`waiting`），确认后才进入制作。玩家原话用 `brief note` 保存，`resume --json` 的 `decisions` 带回每个决定的值和来源（user / default / agent），`new` 不会把玩家说过的职业改成 Agent 来源。

音频和视频的模块状态由 `audio.module_status()`、`video.module_status()` 按真实产物判断（已编码的 .bk2、仍存在的已打包 NPK），`status.py` 只汇总。所有可能收费的调用（ElevenLabs、标记为收费的命令模板或 ComfyUI）在任何适配器运行前统一经过 `secrets.require_paid_ok()`：缺 `--confirm-paid` 拒绝；brief 里 `budget.paid=none` 时即使确认也拒绝；`cap` 时按 `costs.jsonl` 估算累计。

工作台新增 `scripts/workbench/product.py`，提供 `/api/projects/<id>/product`（进度、需求、快照、导出、音频、视频）、`/media`（只限该工程 `design/<id>/audio|video` 下的文件）、`/sound`（只限 `sounds/char/*.ogg` 的原版条目）。`dash.js` 在工程页顶部异步加一节“制作内容”，不改原有布局和审核页。服务器仍只监听 127.0.0.1，POST 仍校验 Origin。

## 关键事实（已在本机核实）

- 音效在 `SoundPacks/sounds_char_<folder>[_effect|_weapon].npk`，与图片同为 NPK 容器，条目 Ogg Vorbis 44.1 kHz 单声道。`audio.xml` 有约 9 600 条 VOICE、9 万条 EFFECT 映射。PyAV 自带的 vorbis 编码器只支持立体声，单声道走系统 ffmpeg 的 libvorbis。
- Buff 视频是 Bink 1 带 alpha，470×668、15 fps，用 RAD Video Tools 编码；RAD 编码器是 ANSI 程序，**中文路径会卡住**，`encode_buff.py` 会改到纯英文临时目录编码后再拷回。
- 切入 IMG 帧数必须与原版相同；`video build` 会拒绝帧数不符并给出重新抽帧命令。
- 打包版的 Node 启动器取 Python 自身路径时必须用 `-X utf8`，否则中文用户名下路径会乱码（已修复并测试）。

## 改动约定

- 新功能先找现有实现。确定性工作写成程序，判断性工作写进 references。
- 改了 `scripts/` 或 kit：`python scripts/build_dnfmodel_skill.py` 重新生成，跑 `python -m unittest discover -s tests`。
- 新增要随包发布的文件：加进 `build_dnfmodel_skill.py` 的白名单。
- 不把游戏资源、`design/`、`output/`、`kb/`、`.local/`、密钥放进 `skills/dnfmodel/`；`tests/test_dnfmodel.py::BundleTests` 会检查。
