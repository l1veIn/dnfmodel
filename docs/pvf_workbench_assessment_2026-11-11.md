# PVF AI Agent Workbench 与技能自动组合调查

日期：2026-11-11。目标是核实能否从 PVF 取得角色、武器、技能特效的帧序、时长、局部偏移与挂接关系，减少补丁工作台的手动组合。本轮只调查和提取数据，不修改原工作台功能或任何游戏资源。

实际小样已成功：从一份有来源的历史社区 PVF 读取 **343,377 条目录**，提取 20 个文件，其中 **15 份二进制 ANI 全部完整解析**；7 个固定技能 IMG 加默认人物 `0000` 共 **8 个 IMG**，均在当前官方的 2 个 NPK 中找到，所引用帧号全部在范围内。

滑铲也得到直接证据：女枪手 `dashattack.ani` 有 **8 个时间步，交替复用工具帧 82/83 这两张绘图**；不是 8 张不同图。其 IMAGE POS 均为 `(-238, -327)`，DELAY 声明序列为 `220,60,60,60,80,80,80,80`，原始合计 `720`。这是历史文件的声明值，不视作当前国服实机时长。

机器可读摘要：`output/research/pvf_reader_probe/llnut_female_flamethrower/summary.json`；逐帧数据与当前 NPK 匹配证据：同目录 `frame_tables.json`。

## 已确认的结论

该项目能作为**标准旧版 PVF 的读取和资料提取底座**，有真实二进制 ANI 解码器，并非只有 AI 检索。但公开实现不是游戏动作/技能播放器，也没有提供“全技能实际屏幕坐标”导出功能。将提取结果用于本工作台，仍须实现动画播放语义、父子对象变换、技能事件和缺失行为的明确边界。

本机现国服 `Script.pvf` 已实际使用公开 TypeScript 只读后端试开，结果为：

```text
Invalid PVF GUID length: 1551569989
```

这证明**该公开后端不能直接读取这份文件**；不能据此断言所有 PVF 都不可读，也不能替未审计的 native 后端宣称成功或失败。文件头不符合本实现要求的标准 PVF 封装；本轮没有推断其具体加密方案，更没有修改、解包或加载游戏程序。

## 审查对象与来源

- 仓库：[Qswhisper/PVF-Ai-Agent-Workbench](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench)。
- 固定提交：`277ff5c2b188d7a265c51a716766f86a5bead3f7`。
- 本地只读 checkout：`output/research/pvf_ai_agent_workbench/`。
- 公开源码副本：`output/research/pvf_workbench_code_snippets/`。
- 本轮自有探针和报告：`output/research/pvf_reader_probe/`。

审查覆盖 `tools/pvf-bridge/fallback/` 的全部五个 TypeScript 文件。未执行仓库的 `workbench.bat`、server/native bridge、随包 Node 或预编译 `.node`；没有安装 npm 包或其他依赖。

| 能力 | 源码证据 | 对本工作台的意义与限制 |
| --- | --- | --- |
| 标准 PVF 目录与内容解密 | [ReadonlyPvfSession.open/readDecrypted](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/tools/pvf-bridge/fallback/pvf-readonly-backend.ts#L160-L262)，[codec.decrypt](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/tools/pvf-bridge/fallback/codec.ts#L46-L55) | 读取 GUID 长度、版本、目录长度、校验及条目，按标准块算法解密并校验；未看到现代客户端外层封装处理。 |
| 二进制 ANI | [inspectBinaryAni](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/tools/pvf-bridge/fallback/ani.ts#L14-L220) | 可取得帧数、IMG 路径/帧号、每帧 IMAGE POS、DELAY、缩放、旋转、RGBA、翻转、图形混合等；只支持枚举的格式分支。 |
| ACT 等 PVF token 脚本 | [readFile](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/tools/pvf-bridge/fallback/pvf-readonly-backend.ts#L348-L383)，[decompileScript](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/tools/pvf-bridge/fallback/script.ts#L187-L247) | 将标签和数值转为文本，便于追踪动作/引用；没有 ACT 行为解释器。 |
| NUT/Squirrel | 同一 `readFile` 的纯文本分支 | `.nut` 通常按文本读取；不执行脚本，不提供 Squirrel VM。若遇编译字节码或混淆，不能将乱码当成已解码源码。 |
| 父子对象、局部坐标、图层线索 | [NUT API 边界词典](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/knowledge-pack/dictionaries/nut-runtime-api-boundary.zh-CN.md#L136-L150) | 可沿目标脚本追踪 draw-only 创建、父对象、局部 XYZ、绘制层与速度；知识目录是定位线索，不是本机版本的实际执行证据。 |
| native 后端 | [README 的源码公开范围](https://github.com/Qswhisper/PVF-Ai-Agent-Workbench/blob/277ff5c2b188d7a265c51a716766f86a5bead3f7/README.md#L33-L35) | 只有预编译 Windows `.node`，完整 Rust 源码和锁文件未公开；本轮不执行。 |

ANI 的未知 tag 会返回 `null`；备用后端保留二进制，而不是猜测文本。解析器还返回 `fullyConsumed`。上游 `decompileBinaryAni()` 没有强制检查此值，因此本轮探针只将 `fullyConsumed === true` 的二进制 ANI 当成完整反编译成功，部分解析仅留原始字节与警告。

## 可审计的只读运行路径

本机已有系统 Node `v24.18.1`，`process.features.typescript === "strip"`，无需安装 TypeScript 运行器。探针 `output/research/pvf_reader_probe/probe.cjs` 直接加载五个已逐行审查的源码文件；每次运行先校验固定 SHA-256，再限制后续 `require` 只能加载这些文件和 `crypto/fs/path` 三个内建模块。

后端源文件只通过 `fs.promises.open(sourcePath, "r")` 打开 PVF；无网络、子进程或 native 调用。后端修改/保存/导入/导出 API 都硬阻断。为了保存调查证据，**自有探针**可把 `readFile(..., {rawContent:true})` 返回的原始字节、解码文本和 JSON 写入独立 probe 子目录；没有调用被阻断的 `extractEntries`，没有赋予写 PVF 的权限。

运行时另用 Node `--permission`：仅放行源码、探针和指定 PVF 的读取，写权限仅给 probe 目录；不开放 addons、child process、worker 或 inspector。Node 此版本的权限机制不宣称封锁网络，网络边界来自完整依赖审查和模块加载白名单。

示例（在仓库根运行，`$samplePvf` 换为已核实的样本文件）：

```powershell
$probeRoot = 'D:\dnfmodel\output\research\pvf_reader_probe'
$fallbackRoot = 'D:\dnfmodel\output\research\pvf_ai_agent_workbench\tools\pvf-bridge\fallback'
$samplePvf = 'D:\dnfmodel\output\research\pvf_samples\Script.pvf'
node --permission "--allow-fs-read=$probeRoot" "--allow-fs-read=$fallbackRoot" `
  "--allow-fs-read=$samplePvf" "--allow-fs-write=$probeRoot" `
  "$probeRoot\probe.cjs" --pvf $samplePvf --encoding Cn `
  --filter 'atgunner|gunner.*(flame|laser|slide|robot)' --out old_pvf_inventory
```

实际目录检索后，使用精确路径重复 `--read '<pvf内部路径>'`。探针保存完整目录 `entries.json`、过滤目录 `matches.json`、提取的 `.bin/.txt` 和 `report.json`。不执行导出的 ACT 或 NUT。

## 现国服文件实际读取结果

- 文件：`C:/WeGameApps/地下城与勇士：创新世纪/Script.pvf`。
- 字节数：`850311651`。
- 前 16 字节：`45147b5c3d0007bd08fdb9f4eb4cad77`。
- 公开后端将前四字节读为 GUID 长度 `1551569989`，超过源码允许的 `1024`，立即失败。
- 此次失败发生在目录解密之前，未读取或反编译内部资源。
- 执行前后文件大小和修改时间保持不变；Node 读权限未包括任何源文件写入权限。
- 机器报告：`output/research/pvf_reader_probe/current_cn_header/report.json`。
- 运行环境验证：`output/research/pvf_reader_probe/health/report.json`。

## 旧版样本与经典技能数据

实际使用的样本来自 [llnut/dnf 的模板 Script.tgz](https://github.com/llnut/dnf/blob/ffa59f2c597978d77aa1ba379f7d17913d298c20/build/dnf_data/home/template/init/Script.tgz)，固定仓库提交 `ffa59f2c597978d77aa1ba379f7d17913d298c20`。它是历史社区模板，未认定为官方原版或任何当前国服版本。

- 压缩包：`90,619,916` 字节；SHA-256 `8b9a509dea0ad9110879b35b9a56c1d867b4001614a6c97a589709b73556168e`。
- 解出的唯一普通文件：`output/research/pvf_samples/alternative_llnut/Script.pvf`，`184,480,473` 字节。
- PVF SHA-256：`8b63b14d5a495d3212d95c85dfa78e95957af67aacda73dc4c8bba9d74afcb32`。
- 标准头 GUID 长度 `36`，版本字段 `66282`；目录校验及实际提取文件校验通过，读取到 `343,377` 个条目。
- 来源、下载头、归档成员与哈希：`output/research/pvf_samples/alternative_llnut/provenance.json`。

性别由实际 owner 闭合：`character/gunner/atgunner.chr` 的 `[job]` 为 `[at gunner]`，`[dashattack motion]` 指向 `ATAnimation/DashAttack.ani`；女性动作的实际目录为 **`character/gunner/atanimation/`**。没有把 `character/gunner/animation/` 的普通男枪手动作拿来冒充女性数据。技能参数读取 `skill/atgunnerskill.lst` 和 `skill/atgunner/flamethrower.skl`，后者英文 `name2` 为 `M-3 Flame Thrower`。

| ANI（路径前缀见逐帧表） | 时间步 | DELAY 原始合计 | 声明的 IMAGE POS |
| --- | ---: | ---: | --- |
| 女枪手 `atanimation/dashattack.ani` | 8 | 720 | 全部 `(-238,-327)`；IMG 号 `82,83,82,83,82,83,82,83` |
| 女枪手 `atanimation/stay.ani` | 14 | 3450 | 全部 `(-238,-327)` |
| 女枪手 `atanimation/subweaponfrontrapid1.ani` | 6 | 400 | 全部 `(-238,-327)` |
| 女枪手 `atanimation/subweaponfrontrapid2.ani` | 2 | 200 | 全部 `(-238,-327)` |
| 喷火器 `atfire_start.ani` | 6 | 360 | `(-148,-155)` |
| 喷火器 `atfire_loop.ani` | 8 | 480 | `(-149,-154)` |
| 喷火器 `atfire_end.ani` | 6 | 360 | `(-147,-155)` |
| 喷火器 `atfrontrapid1a.ani` | 6 | 400 | X `-258..-260`，Y `-324..-325` |
| 喷火器 `atfrontrapid1b.ani` | 5 | 350 | X `-258..-260`，Y `-316..-324` |
| 喷火器 `atfrontrapid2a.ani` | 2 | 200 | `(-261,-325)` |
| 喷火器 `atfrontrapid2b.ani` | 2 | 200 | `(-261,-325)`；两帧图片路径为空，保留为空帧 |
| 喷火器 `body_glow_woman.ani` | 2 | 200 | `(-35,-274)`；明确 `LINEARDODGE` |
| 喷火器 `weapon_glow.ani` | 2 | 200 | `(-29,-276)`；明确 `LINEARDODGE`，可能男女共享 |

还读取了女枪手基础射击及滑铲 PVP ANI，使本次完整解析 ANI 总数为 15。**没有从缺省字段补造混合、图层或循环语义**；上述 DELAY 保留整数原值，未找到足以在本轮认定单位的权威格式证据，因此不擅加“毫秒”标签。原始值合计也不代表完整技能运行时长，例如基础射击存在 `10000` 的长保持帧，喷火循环的重复次数仍由状态机决定。实际技能 `.skl` 的说明也表明，按住攻击可持续喷火，松开或到达上限后停止，收招延迟随喷火持续时间变化；不能把三个 ANI 的 `360/480/360` 相加后当成完整技能的固定实机时长。

当前资源核对直接回读官方 NPK 索引，不只信任缓存 KB：

- `sprite_character_gunner_atequipment_avatar_skin.NPK`：`sprite/character/gunner/atequipment/avatar/skin/gg_body0000.img`，当前 V4、143 帧。历史 ANI 使用 `%04d` 模板，本轮仅显式取默认 `0000` 验证；实际穿戴的时装编号仍是运行时选择。
- `sprite_character_gunner_effect_flamethrower.NPK`：`fire_start.img`、`fire_loop.img`、`fire_end.img`、`atflamethrowerguna.img`、`atflamethrowergunb.img`、`body_glow_woman.img`、`weapon_glow.img`，当前均为 V5，引用帧号全部有效。

这里的 8/8 是**路径与帧号范围匹配**，不是历史和现代像素内容一致、完整时序一致或技能场景还原成功。

挂接链未闭合：本次读取的 `sqr/character/atgunner_load_state.nut` 仅加载 `atgunner_common.nut`，后者是共用回调，没有喷火器的创建/挂接事件；`.chr` 和 `.skl` 也不足以给出全部父子对象原点、状态转移和最终层级。未将 NPC/怪物 ACT 混作玩家技能 ACT。逐帧表及摘要将父对象原点、创建事件、最终绘制层级明确记为未知，没有虚构静态挂接坐标。保存的 UTF-8 解码文本可正常读取中文，`.chr` 和 `.skl` 均没有 U+FFFD 替换字符；早期终端显示乱码经检查是控制台编码问题，不是保存的解码文本损坏。

第二份备用样本已下载到 `output/research/pvf_samples/beenee_86_fantasy_2026-11-11/Script.pvf`，`592,060,501` 字节，SHA-256 `b0fa6c23f771824c755785534e4ed623b0fd9279afe6f35ba09445c5d6a370bc`。来源 [been.ee 的“86 幻境”页面](https://been.ee/p/0-0-0-76/)，页面版本陈述与直链修改时间不一致，均已留在同目录 provenance/source_notes。**本轮未用解析器打开第二份文件**，只保留为有来源的社区备用样本，不写成解析成功。

## 对后续接入的边界

可优先从明确的静态部分入手：IMG 自带偏移 + ANI 图片偏移/帧序/时长/混合 + 脚本中固定的父子局部坐标与创建事件。对动态追踪目标、状态分支、速度倍率、循环、网络对象、随机数和客户端原生实现，必须保留未知项；不能静默补成固定坐标。

同名经典技能的历史数据可用于研究播放结构与建立候选模板，不能不经核对覆盖现代国服资源。每条候选应绑定来源 PVF SHA、内部文件、原始字段、解析器版本、IMG 路径/帧数匹配结果和仍缺的语义。本轮不改工作台、游戏 PVF 或 NPK，也不以静态数据宣称已还原实机时序。
