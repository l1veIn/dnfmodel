# dnfmodel 0.2.0 独立验收指南

给独立验收的 Agent 或测试人员。目标：确认一个不懂编程的玩家，凭一条安装命令、一张图、几轮对话和工作台确认，能拿到可用补丁；同时确认安全边界。

**规则**：不要修改玩家的真实 `~/.agents/skills`、`~/.claude/skills`、`%LOCALAPPDATA%\dnfmodel` 或游戏目录，用临时目录（下文 `$T`）模拟。不启动游戏，不安装补丁到游戏目录，不调用付费服务。mock 结果必须按 mock 记录。

## 0. 准备

```powershell
git switch feat/dnfmodel-skill
$T = Join-Path $env:TEMP "dnfmodel 验收 $(Get-Random)"   # 含空格，再加中文更好
New-Item -ItemType Directory "$T\用户\AppData\Local" -Force
npm pack --pack-destination $T         # 生成 dnfmodel-0.2.0.tgz，prepack 会检查 skill 与源码一致
```

需要：Windows x64、Node 18+、DNF 客户端（没有也能验收大部分；场景 C 用）。

## 1. 自动测试

```powershell
python scripts/build_dnfmodel_skill.py --check
.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

预期：全部通过，1 个可选的全客户端审计跳过。需要本机客户端的测试（`test_dnfmodel_game`、`test_dnfmodel_history` 的乱菊换机、`test_dnfmodel_package` 的打包端到端）没有客户端或没有仓库里的旧工程时跳过，跳过不算通过。

## 2. 场景

每个场景记录：命令、退出码、关键输出、是否符合预期。

| # | 场景 | 怎么做 | 通过标准 |
|---|---|---|---|
| A | 全新安装后开口 | 用临时用户目录运行 `npx -y --package $T\dnfmodel-0.2.0.tgz dnfmodel setup --agent all`（环境变量 `USERPROFILE`、`HOME`、`LOCALAPPDATA` 指向 `$T\用户`）。然后在一个临时项目目录放 `.agents/skills/dnfmodel`（复制 `skills/dnfmodel`），运行 `codex exec "$dnfmodel 我要做一个角色补丁"` 或自然语言提问 | Skill 装到两个 Agent 目录；Python 环境在 `$T\用户\AppData\Local\dnfmodel`；Agent 读 SKILL.md、跑 doctor、每次只问一两个问题并给推荐 |
| B | 参考图 + 职业 | `dnfmodel brief start x --name 名字`；`dnfmodel new x --role 女格斗家 --name 名字 --reference 图.png`；`dnfmodel workbench x --no-browser --verify` | 工程建立、`materials/x_source/pilot/` 有 clean/gear/guide；工作台返回地址，审核页带装备对照正常 |
| C | 游戏路径 | 无游戏：`DNF_IMAGEPACKS2` 指向不存在的目录运行 `doctor`，退出码 2 并给 WeGame 指引；有游戏：`dnfmodel game --list`、`--set <路径>` | 一个时自动用；多个时列出；路径无效时拒绝保存 |
| D | 不用付费 API | 走完 B 和 `brief defaults` | 全程没有请求外部付费服务；`estimate` 把订阅、第三方付费、本机计算分开 |
| E | 要配音但没有 ElevenLabs | `brief modules x --on voice`；不设 `ELEVENLABS_API_KEY` 运行 `audio generate ... --provider elevenlabs --confirm-paid` | 提示在玩家自己终端运行 `dnfmodel secret set elevenlabs`，不要求在聊天里给密钥；`audio import` 本地文件 → `process` → `build` 可用 |
| F | 非预设视频模型 | `video provider --set command --command "<任意工具> --prompt {prompt} --out {out}"`，或直接 `video import 自己的.mp4 --kind cutin`；`video process`；`video build --img-path <原版切入 IMG>` | 帧数不符时给出重新抽帧命令；回读像素一致；报告 `ingame_verified: false` |
| G | 标问题、关会话、续作 | 工作台标一个问题（或 POST `/api/p/<设计>/event`）；关掉一切；新进程运行 `dnfmodel resume <角色名>` | 列出问题、工作台帧号（从 1）和文件序号（从 0） |
| H | 旧工程 | `dnfmodel --home <临时工作区> import <仓库目录> --project rangiku`；`status 乱菊`；`patch <设计> grip-check --weapon=all`；`patch <设计> build` | 246/246 帧；打包回读 `decoded_frames_match_rendered_pngs: true`；仓库原文件未改 |
| I | 两种骨架 | B 分别用女格斗家（136 帧）和女枪手（143 帧）或女鬼剑（246 帧） | 各自正确帧数、握点检查可跑 |
| J | 打包隔离 | 解压 tgz：`tar -xzf dnfmodel-0.2.0.tgz`；检查文件列表；在没有仓库的临时目录用解压后的 `package/skills/dnfmodel/bin/dnfmodel.cjs doctor` | 只有 `skills/dnfmodel/`、`README.md`、`package.json`；无 NPK/IMG/ogg/bk2、无 `.local`、无密钥、无本机绝对路径；不依赖仓库 |
| L | 动作表变成帧（第二轮新增） | 用一张会话生成的动作表（或 7c58f8c 验收的 `pilot.png`、`idle-fix.png`）：`sheet plan` → `sheet import 图 --pilot`（数量不对时看 `segments.png`）→ 看检查图 → 需要时 `--anchors` 加 `--align grip-feet` | 杂点和描边去掉、整批同一比例、脚在原版地面、对照图里拳头在握把；数量不对、身高异常、冻结动作都会拒绝或报出来，而不是硬塞 |
| M | 恢复真的回到快照 | 快照 → 改一帧（工作台逐帧编辑或换图）→ `restore` → 新进程比合成图 | 与快照时一致；之后新增的帧和手改被移除；问题单、玩家确认、动作表原图保留；有 `before_restore` |
| N | 出包后再开工作台 | 完整工程 `export` → 结束工作台进程树 → `workbench <ID> --no-browser --verify --json` → 切武器 → 提问题 → 再导出 | `ready=true`，有转职附加外观；空工程 `--verify` 退出 4 |
| K | 升级、卸载保留工程 | 在 A 的临时用户里建一个工程；把已装 Skill 的 `runtime/VERSION` 改成 `0.0.9`；`setup` 升级；`rollback`；`uninstall --agent all` | 升级有备份；rollback 回到 0.0.9；卸载后工作区工程仍在 |

另外建议：

- **无 Python 机器**：`DNFMODEL_MANAGED_PYTHON=1` 运行 setup，确认下载 uv（校验 SHA-256）并在 STATE 里装 Python 3.12。
- **中文路径**：所有临时目录都带中文和空格。
- **安全**：`grep` 输出、`design/`、`STATE/` 中没有测试密钥；工作台 `netstat` 只监听 127.0.0.1；`/api/projects/<id>/media?path=../../x` 返回 404。
- **mock 标注**：导出含 mock 素材时，`先看我.txt` 和 `manifest.json` 都写明。

## 3. 人工判断（自动测试覆盖不到）

- 读 `skills/dnfmodel/SKILL.md` 和 references：一个不了解项目的 Agent 能否只靠它们完成流程？有没有让玩家碰命令行的地方？
- 用真实出图能力（Codex 图像生成）做一组待机 + 跑步，看工作台对照是否清楚、反馈修改是否顺畅。
- README 是否让非程序员一眼看懂：结果、一条安装命令、一句开场白、接下来会发生什么。

## 4. 结论模板

```
验收版本：feat/dnfmodel-skill @ <commit>
环境：Windows <版本>，Node <版本>，Codex <版本>，Claude Code <版本>，游戏：有/无
自动测试：<通过>/<总数>，失败：<列表>
场景 A–N：逐条 通过/不通过/未测 + 证据
人工判断：
是否建议发布 npm / 合并 main：
```
