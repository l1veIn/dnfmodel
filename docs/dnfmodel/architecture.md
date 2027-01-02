# dnfmodel 架构说明（维护者）

dnfmodel 把仓库里已经验证过的补丁制作工具（`scripts/`、`.claude/skills/dnf-character-patch/`、工作台）包装成一个可以独立安装的 Agent Skill 和 npm 包。原则是**复用成熟实现，只补产品层**：NPK/IMG 读写、原版整理、握点检查、打包回读、工作台审核都沿用原代码。新代码只负责访谈、状态、版本、音频、视频、环境和安装。

## 客户端技能录像

本地 `replay` 工具独立使用 Python 标准库。参考[使用与验收](../../skills/dnfmodel/references/replay.md)。`rep_catalog` 在本机按职业、技能和版本选择一条录像。`rep_trace` 校验大小、CRC32、压缩块边界与时间顺序，处理 1.0 至 1.9 样本中的两类常见绘制记录，先解析资源名和按长度分组的差分记录，再按场景引用提取普通本体帧和特效使用时点。无法确认的绘制命令跳过。录像中的路径仅作标签，图像读取始终由既有职业资料定位。

`rep_motion` 将连续姿势按停顿和窗口切分，用动态规划分配模型时窗。原始时间、重复目标、缺口和录像指纹保存在不同字段。`rep_index` 贪心覆盖目标帧位，保留独立的手标补位与待补清单。`rep_report` 和 `rep_preview` 生成本地覆盖图与原速对照。使用现有 `control_pose` 做 CPU 渲染，回片挑帧按每次出现的时窗取候选。旧版 control 和已签收工程不迁移。

只打包实现、少量人工核对的名称和合成测试。客户端录像、游戏图片、本地索引、视频和服务配置不入包。回归入口为 `tests/test_dnfmodel_replay.py` 及 `tests/test_dnfmodel_rep_*.py`。

## 三个位置

| 名称 | 内容 | 位置 | 由谁写 |
|---|---|---|---|
| TOOL | 程序和说明 | 开发时是仓库根目录；安装后是 `<skill>/runtime` | 安装和升级 |
| WORK | 玩家的工程：`design/ materials/ output/ exports/ backups/ kb/ .local/` | 见下文 | 制作过程 |
| STATE | 运行环境和设置：`venv-<依赖哈希>/`、`python/`、`uv-*/`、`config.json`、`providers.json`、`skill-backups/` | `%LOCALAPPDATA%\dnfmodel`（`DNFMODEL_STATE` 可改） | 启动器和设置命令 |
| 新工艺的数据 | `配置.json`、`工作区/`（角色、录像、成品）、`运行环境/`（Python、ComfyUI、模型，约 38GB） | 名叫 `DNF新工艺工具包` 的文件夹，见下面“新工艺” | `dnfmodel h3` 的命令 |

`scripts/dnfmodel_env.py` 是唯一决定前三个位置的地方，新工艺的数据由 `scripts/dnfmodel/craft.py` 决定。工作区按顺序取：

1. 环境变量 `DNFMODEL_HOME`（或命令行 `--home`）；
2. 开发仓库（TOOL 有 `.git` 和 `design/projects.json`）就用仓库本身，历史工程和 277 个旧脚本照常工作；
3. `STATE/config.json` 的 `workspace`（`dnfmodel workspace --set`）；
4. `~/DNFModel`。

原来写 `ROOT = Path(__file__).parents[2]` 的模块（工作台、kit、`new_character.py`、`dnf_kb.py` 等）改为 `from dnfmodel_env import WORK as ROOT`，读代码和资源的地方用 `TOOL`/`KIT`。游戏路径仍由 `dnf_paths.py` 管理，保存在 `WORK/.local/dnf.json`。

升级只替换 TOOL。卸载删除 Skill 目录，可选清掉 STATE 里的运行环境（`--purge-runtime`），**从不触碰 WORK 和新工艺的数据**。

## 分发形态

```
skills/dnfmodel/                  ← Skills CLI 和 npm 都只发这个目录
  SKILL.md                        路由：按玩家意图指向 references
  agents/openai.yaml              Codex 显示名、默认提示、允许隐式触发
  references/*.md                 分主题的说明（访谈、环境、制作、复查、握点、音频、视频、导出、工程、排查）
  references/kit/*.md             生成：历史工艺文档（来自 .claude/skills/dnf-character-patch/references）
  bin/dnfmodel.cjs                Node 启动器（只用标准库）
  runtime/                        生成：程序白名单副本 + VERSION
  h3/                             新工艺的程序，手写源文件，原样随包：引擎、手册、16 个职业的动作资料
```

`runtime/` 和 `references/kit/` 由 `scripts/build_dnfmodel_skill.py` 从源码按**显式白名单**生成（`SCRIPTS`、`KIT_FILES`、`KIT_DOCS`），不复制整个目录。生成时：

- 统一换行为 LF；
- 扫描用户目录、开发工作区、WeGameApps 的绝对路径和疑似密钥，发现即失败。
- 把 kit 文档里指向仓库其他位置的链接改写成 GitHub 链接；
- 隐藏打包版没有数据支撑的工作台入口（试衣间、ANI 技能台、DNF 资源页）。

`--check` 比对生成结果与源码（文本按 LF 比较，其他文件逐字节）；`npm pack` 的 `prepack` 钩子和 `tests/test_dnfmodel.py` 都会运行它。根目录 `.gitattributes` 让 `package.json`、`README.md` 和 `skills/dnfmodel/` 在任何 `core.autocrlf` 下都检出为 LF，两种检出打出的 tgz 内容一致。`prepack` 依次用 `DNFMODEL_BUILD_PYTHON`、`py -3`、`python`（其他系统 `python3`、`python`）运行构建脚本，找不到 Python 时直接说明，不报成“不一致”。**改了源码要重新生成并提交 `skills/dnfmodel/`**，因为 `npx skills add l1veIn/dnfmodel` 直接从 GitHub 取这个目录。

登记进 `cli.py` 的 `COMMAND_MODULES` 的命令模块会自动随包，辅助模块和 `data/*.json` 要手工加进 `SCRIPTS`。

`h3/` 不经过生成，仓库里只有这一份。只收 `.py .json .txt .md .cmd .ps1 .html` 和 `LICENSE`，单个文件不超过 1MB。顶层只能有 9 项（引擎、手册、职业库、LICENSE、新工艺.cmd、新工艺.py、第三方清单.md、说明.md、配置.示例.json）；以后加顶层文件，要同时写进 `bin/dnfmodel.cjs` 的 `H3_PROGRAM`，否则会被当成玩家的文件，测试会报。

`package.json` 的 `files` 只包含 `skills/dnfmodel/` 里的这些内容、`README.md` 和 `LICENSE`，`bin` 指向启动器。0.6.0 的包约 1.5MB、解开约 5MB、320 个文件左右，其中 h3 约 140 个。模型和 ComfyUI 不随包，玩家同意后才下载。

## 启动器 `bin/dnfmodel.cjs`

- `setup`（无参数时的默认命令）：安装 Skill → 准备 Python → `dnfmodel_cli.py setup`（建工作区、找游戏、doctor）。
- Codex 默认使用 `~/.agents/skills/dnfmodel`，Claude Code 默认使用 `~/.claude/skills/dnfmodel`（`CLAUDE_CONFIG_DIR` 优先）。dsh 可读共享副本，`--agent dsh` 显式安装到专用目录。`--agent all` 沿用 Codex 和 Claude Code 两个目标。
- 安装写 `.dnfmodel-install.json`。目标目录已有**别的** Skill（`name:` 不是 dnfmodel）时拒绝覆盖。升级前把旧版完整复制到 `STATE/skill-backups/<agent>-<版本>-<时间>`，保留最近 3 份；先装到 `.installing` 再改名。
- `rollback` 从最近的备份恢复（恢复前再备份当前版本）。`uninstall` 先备份再删除。
- Python：`DNFMODEL_PYTHON` → 已建好的 `STATE/venv-<hash>` → `py -3.12/-3.13/-3.11` → PATH 里的 python → `STATE/python` 里的托管 Python → 下载 uv 0.12.0（PyPI wheel，校验 wheel 和 uv.exe 的 SHA-256，与原 `get_uv.ps1` 相同），用 `uv python install 3.12` 装到 `STATE/python`。`DNFMODEL_MANAGED_PYTHON=1` 强制走托管路径。venv 按 `requirements-workbench.txt` 的哈希命名，依赖变化自动建新环境。
- pip 用 `--isolated --only-binary=:all:`，镜像只通过 `DNFMODEL_PIP_INDEX_URL` 显式指定。
- 其余命令原样转给 `runtime/scripts/dnfmodel_cli.py`，环境里清掉 `PYTHONHOME`、`PYTHONPATH`、`PATCH_ID`。

## Python 命令层 `scripts/dnfmodel/`

### 0.6 候选版的轻量路径

启动器给 `extras`（不含 `--check`）、`fx atlas`、`fx plan` 和 `control`（不含 `--render`）选现有 Python。CLI 只注册所需命令模块，避免别的模块在解析参数时导入图像库。工具需要 Node 18+ 和 64 位 Python 3.11+。使用 `setup --agent dsh --no-python` 可只装 dsh 专用副本。共享目录已有技能时避免重复安装。严格离线设置和文字模型工作方式见 [dsh](../../skills/dnfmodel/references/dsh.md)。

- `fx.py` 用 `extras.py` 查询 18 个职业、71 个转职的已盘点资源。1,398 条归属记录含重复与推测。单属性只选独用层。历史补充 `data/fx_cases.json` 只保留相对路径、版本、帧数、核对指纹、分类与旧包改动范围。机械师 v08 取自当时的 26 个重画层与 31 个光效层，包含职业目录外的召唤物。女法师四套技能用旧成品成员清单定位。扩充时核对原版，分清共用与推测，不照搬历史工程路径或画稿。
- `fx_color.py` 和 `fx_render.py` 在 CPU 上处理单技能。预览记录绑定配方、候选和保留项、来源及换色结果。导出按 ticket 重建并对账，通过才将 NPK 和回读报告一起提交到工作区。只装入有可见变化的 IMG。不依赖外部视频模型。
- `control.py` 和 `control_pose.py` 用 `data/control/catalog.json` 的动作与自有几何标注，从本机默认装图层构造人偶、远近提示、控制片和时间表。更新职业资料时在维护仓库运行 `scripts/import_control_catalog.py`，传入职业库目录。导入只读取允许的字段和标注常量。使用者无需该目录，随包不含客户端图像、个人工程、模型权重或视频。外部工具包的 `capture prepare/check` 隔离在工作台解释器，`record` 才切换到录制环境。

### 命令索引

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
| `extras.py` + `data/extras/*.json` | 查每个转职的额外内容（特效、Buff、二觉、三觉、插画、语音）在哪、多少帧；`--check` 只读核对客户端。资料由 `scripts/build_extras_data.py <职业库>` 从工具包的盘点结果压缩，只有事实 | `dnf_resources.read_npk` |
| `style.py` + `pixelart.py` + `data/style.json` | 画风：取舍清单、16 职业脸表、底图、提示词，候选图落回 1 倍后按官方统计线把关。量法、落格和工具包的 `tone.py`、`pitch.py`、`clean2.py` 同源，工具包改线时这里要一起改 | numpy、scipy，不读客户端 |
| `occlusion.py` | `front-check`：出包前查全部帧 × 全部武器，找原版被身体挡住、换装后露在身前的武器。两边都用工作台的叠图代码画，把武器换成纯黑、纯白各画一次，差值就是武器露出的地方；放行记录绑定帧指纹 | `workbench/character_preview.py` |
| `migrate.py` | 检查旧工作区，可选为旧工程补 brief | — |
| `craft.py` | 判断新角色走新工艺还是旧工艺，给一句玩家听得懂的话；选、登记、更换新工艺的数据文件夹 | `h3 判断 --json` |
| `h3.py` | `dnfmodel h3 <中文命令 …>`：参数原样交给随包程序，输出实时显示，退出码照传 | `skills/dnfmodel/h3/新工艺.py` |
| `style.py` | 旧工艺的定妆：清单、提示词、4 张正面、候选总图、背面、把关、给动作表用的外观参考 | 直接读 `h3/引擎` 的定妆模板和程序，两种工艺同一份 |
| `draw.py` | 会话不能出图时，调玩家电脑上的 Codex 桌面版画图。每张只画一次，最多 4 张同时画 | — |
| `occlusion.py` | `front-check`：全部帧 × 全部武器，找原版被身体挡住、新人物却露在身前的武器 | 工作台的叠图程序 |
| `plan.py` | 制作计划 `design/<id>/production.json`：小样用哪些动作和帧（记录一次，status、resume、动作表工具、工作台都读它；没记录时按已画完的待机/跑步组推断，不再按第一个含“待机”的名字猜）、玩家是否确认小样、已冻结的动作 | `clips.json`、`materials/<id>_source/pilot/index.json` |
| `sheet.py` | 动作表工艺：`plan` 生成原版姿势参考（灰底、品红握点、带帧号对照）和提示词；`import` 去背景、去杂点和抠图描边、在不规则网格里找人物、整张表统一缩放（按原版可见身高中位数）、脚底对地面并按轮廓微调，或按 Agent 给的拳头位置对握点（`grip-feet` 最多 ±8% 统一缩放），写入前快照、冻结动作不覆盖；`check` 量身高、脚底、半透明杂点并出带武器和握点放大的检查图 | `reference_composite/frames`、`workbench/character_preview.py` 叠武器 |

访谈里“小样之后怎么办”是 `scope.after_pilot`（`full` / `ask` / `stop`）。`brief.modules()` 把“快速体验 + 满意后继续”展开成完整角色的模块；`status.py` 在玩家确认小样前把这些模块显示为“等小样确认”（`waiting`），确认后才进入制作。玩家原话用 `brief note` 保存，`resume --json` 的 `decisions` 带回每个决定的值和来源（user / default / agent），`new` 不会把玩家说过的职业改成 Agent 来源。

音频和视频的模块状态由 `audio.module_status()`、`video.module_status()` 按真实产物判断（已编码的 .bk2、仍存在的已打包 NPK），`status.py` 只汇总。所有可能收费的调用（ElevenLabs、标记为收费的命令模板或 ComfyUI）在任何适配器运行前统一经过 `secrets.require_paid_ok()`：缺 `--confirm-paid` 拒绝；brief 里 `budget.paid=none` 时即使确认也拒绝；`cap` 时按 `costs.jsonl` 估算累计。

工作台新增 `scripts/workbench/product.py`，提供 `/api/projects/<id>/product`（进度、需求、快照、导出、音频、视频）、`/media`（只限该工程 `design/<id>/audio|video` 下的文件）、`/sound`（只限 `sounds/char/*.ogg` 的原版条目）。`dash.js` 在工程页顶部异步加一节“制作内容”，不改原有布局和审核页。服务器仍只监听 127.0.0.1，POST 仍校验 Origin。

语音页（`/#/p/<id>/voice`）由 `scripts/workbench/voices.py` 和 `static/voice.js` 提供，逻辑都在 `audio.py`：`voices()` 给出整页状态，`import_group()` 把一个文件用到多条，`event_groups()` 用 `audio.xml` 的 `RANDOM` 判断哪些变体真的是随机播。接口是 `GET voices` 和 `POST voice-import|voice-undo|voice-revert|voice-process|voice-build|voice-reveal`；`voice-import` 收原始文件内容（上限 20 MB，其他 POST 仍是 200 KB），条目必须在本职业语音目录里。清单的读改写都在 `audio._lock()` 里进行（`plan.locked`，跨线程和进程），所以页面和命令行可以同时改。

## 关键事实（已在本机核实）

- 音效补丁怎么盖过原版：独立文件名、内部路径与原版相同的包放进 `SoundPacks`，2026-12-23 实机确认女法师普攻 `wz_atk_01~03` 被替换成功。其他职业和类别未测。
- 音效在 `SoundPacks/sounds_char_<folder>[_effect|_weapon].npk`，与图片同为 NPK 容器，条目 Ogg Vorbis 44.1 kHz 单声道。`audio.xml` 有约 9 600 条 VOICE、9 万条 EFFECT 映射。PyAV 自带的 vorbis 编码器只支持立体声，单声道走系统 ffmpeg 的 libvorbis。
- 独立文件名、内部路径与原版相同的音效包放进 `SoundPacks` 会盖过原版（用户 2026-12-23 实机确认女法师普攻 `wz_atk_01~03`；其他职业和类别未测）。
- Buff 视频是 Bink 1 带 alpha，470×668、15 fps，用 RAD Video Tools 编码；RAD 编码器是 ANSI 程序，**中文路径会卡住**，`encode_buff.py` 会改到纯英文临时目录编码后再拷回。
- 切入 IMG 帧数必须与原版相同；`video build` 会拒绝帧数不符并给出重新抽帧命令。
- 打包版的 Node 启动器取 Python 自身路径时必须用 `-X utf8`，否则中文用户名下路径会乱码（已修复并测试）。

## 0.5 的小样、基准与封版

- `scripts/new_character.py` 给新工程写入 `pilot_policy=four`。`plan.resolve_four_groups` 用当前职业的整组分段定位休闲待机、战斗待机、走路和奔跑。运动检查保留独立的实际运动类型，例如悬浮跑仍按悬浮判断。缺少依据时返回 `missing_groups` 与 `group_problem`。旧工程不自动改分组。
- `stage` 与 `sheet` 对四组小样、批次上限和玩家同意的后续范围作相同判断。固定画框连播从审核页 `play=pilot` 进入，整套复查使用 `play=all`。`pilot review` 保存观察和帧摘要，`pilot approve` 保存玩家依据。两者都要和当前画面匹配。
- `baseline` 将玩家已认可的视觉参考保存在各设计的 `baseline/versions` 下。`index.json` 指向当前组合。生成、局部返修和审核台读取同一批引用，原图变动不会改写参考。详见[生产流程](../../skills/dnfmodel/references/production.md)。
- `seal` 从当前设计构造独立精简副本，重新解码 NPK，对照含工作台手改的画面。互斥判定使用 NPK 文件名和包内条目。只有交付子目录面向安装，工程含原稿，清单按相对路径校验。迁移目标必须是新目录。`resume` 使用成品和 NPK 摘要判定当前版本，外观签收和玩家实机反馈单独保存。详见[封版与迁移](../../skills/dnfmodel/references/seal.md)。

改动后除 Python 回归，还应执行 `node --test tests/test_dnfmodel_playall.cjs` 和 `npm pack --dry-run --json`。专项视觉夹具与人工标注只在本机验证，不随包分发。

## 改动约定

- 新功能先找现有实现。确定性工作写成程序，判断性工作写进 references。
- 改了 `scripts/` 或 kit：`python scripts/build_dnfmodel_skill.py` 重新生成，跑 `python -m unittest discover -s tests`。
- 新增要随包发布的文件：加进 `build_dnfmodel_skill.py` 的白名单。
- 不把游戏资源、`design/`、`output/`、`kb/`、`.local/`、密钥放进 `skills/dnfmodel/`；`tests/test_dnfmodel.py::BundleTests` 会检查。
