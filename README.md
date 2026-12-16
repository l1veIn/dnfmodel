# DNF 补丁工作室

《地下城与勇士》角色外观补丁的制作工具和本地工作台。可以按职业整体换角，也可以只替换指定时装、武器和技能特效。工作台把原版与改版放在同一帧里，方便核对动作、遮挡、握持和像素边缘。

[制作流程](.claude/skills/dnf-character-patch/SKILL.md) · [验收清单](.claude/skills/dnf-character-patch/references/acceptance.md) · [资源库说明](kb/README.md)

## 从一张图开始

第一次用，点 GitHub 的 **Code → Download ZIP**，把压缩包完整解压。在 Codex 打开同时看得到 `AGENTS.md`、`scripts` 和 `打开补丁工作台.cmd` 的文件夹。需要 Windows x64、本机 DNF 客户端，以及能看图、出图和操作本地文件的 Codex 会话。首次准备环境可能联网。

| 你做什么 | 可以直接这样说 |
|---|---|
| 发图，先试两组 | 把这张图做成女鬼剑，其他角度你来补。先做待机和跑步，打开工作台，左原版右新版，都带同一把武器。 |
| 看小样 | 这段跑起来袖子和胳膊分开了。把肩到手一起改，保留人物长相。 |
| 满意了再做全部 | 跑步就用这版，补全剩下的动作，做完打开工作台给我逐组看。 |
| 标点或直接说 | 我标好了，帮我看一下。走路第 19～22 帧，后面那只手应该摆回身后。 |
| 导出 | 把修改带进去，导出 NPK 和左右对比 GIF，先别安装。 |

新建其他角色时换掉职业名，告诉 Codex 另开项目。找不到游戏或装了多份时，把 WeGame 中实际游戏目录的地址粘进聊天框。多种外观可以保留各自的工程，覆盖同一套身体的成品要分开使用。详见[新手先看](新手先看.txt)。

## 项目示例

| 案例 | 制作范围 |
| --- | --- |
| **女鬼剑 · 松本乱菊** | 一张正面图起步，先做待机和跑步，复核走路顺拐、披巾和握点后导出 246 帧整身外观。见[复核案例](.claude/skills/dnf-character-patch/references/motion_review.md)。 |
| **女法师 · 小咕嘎** | 雪人和胖萌熊猫装扮替换。用原版身体动作承接新头套，调整企鹅配色、围巾和脚掌，配漫画 Buff。 |
| **女法师 · Doro** | 指定像素头与上衣替换，保留原动作。在奶白三档阴影上补简笔画描边，另做橘子技能和可独立安装的一袋橘子武器。 |
| **女鬼剑 · GPT 龙娘** | 整身重绘，沿用原骨架帧位，另做觉醒演出。 |
| **女枪手 · Claude 大小姐** | 整体换角，含机械技能、召唤物和觉醒立绘。 |
| **女法师 · 鲸鱼娘女仆** | 整体换角，补齐走路遮挡和待机循环。 |

项目登记与工作台入口见 [design/projects.json](design/projects.json)。打包回读、动态对照和实机表现分别记录，便于定位问题和回退。

## 单独看工作台

单独看项目可双击「打开补丁工作台.cmd」。首次会检查 Python、准备项目依赖并寻找 DNF，可能联网下载。Windows x64 没有合适的 Python 时，会尝试用校验过的 uv 在项目里准备 Python。下载受阻时，把错误信息交给 Codex。浏览器地址以启动器实际输出为准。

### 给 Codex 和维护者

- 操作顺序与命令见 [AGENTS.md](AGENTS.md)。在根目录用 `& '.\打开补丁工作台.cmd' --check` 检查环境，`--no-browser` 返回实际工作台地址。缺游戏时仍可打开项目总览。已准备好运行环境后，`DNF_WORKBENCH_OFFLINE=1` 可禁止启动阶段下载。
- 游戏路径优先级为本次指定、环境变量 `DNF_IMAGEPACKS2`、本地设置 `.local/dnf.json`、常见安装位置。多个候选由玩家选一个。可用 `--game "D:\示例\DNF" --check` 保存有效路径，切换后重开。只需游戏根目录或 ImagePacks2，不用改源码。
- 先用 `scripts/character_catalog.py` 识别本机资源，新工程用 `scripts/new_character.py <新ID> --role 女法师 --name 角色名`。每个角色独立登记。16 套骨架有常用动作参考，其中女鬼剑、女法师、女格斗、女枪手有整套历史分段名。其他分段需要 Codex 根据总图确认。部分职业依赖已核实版本的客户端 Oodle 组件。内置生图由 Codex 会话执行。可选的旧外部绘图工具需自行配置 `DNF_IMAGE_CLI` 并确认计费。只做小样时，审核台会显示已完成的动作。
- 运行 `python scripts/package_starter.py` 生成空项目角色工作台 ZIP。包内没有游戏资源、本机工程、聊天记录、虚拟环境或个人设置。试衣间与历史技能数据另备。
- 用 `.\.venv\Scripts\python.exe scripts/dnf_kb.py scan` 扫描本地 NPK。时装名称、图层顺序和整套搭配需要本地目录数据，准备后再运行同一脚本的 `import`。来源和查询命令见 [资源库说明](kb/README.md)。
- 人物、Buff 和技能效果的预览依赖各项目的本地构建产物。每个项目的配置与资源入口见 [制作流程](.claude/skills/dnf-character-patch/SKILL.md)。

## 工作台

| 入口 | 用途 |
| --- | --- |
| `/` | 查看项目、阶段与本地构建版本。 |
| `/review#p=<配置>` | 逐帧比较原版与改版，标记问题并复核修改。 |
| `/#/studio` | 按游戏图层顺序试衣和持武器，可取色、改色、逐帧修像素，并从当前穿戴导出小补丁。 |
| `/#/game/<职业>` | 浏览本地技能特效、觉醒立绘和 Buff 演出，核对覆盖到的资源。 |

人物审核页可按「常用精修」「常规复核」「快速动作」筛选，再叠加审核状态和搜索。先看待机、走跑和普通跳跃。「带武器并排复看」恢复全身对照和参考节奏，保留所选武器。快速动作可点右侧停留帧定位，紫色短线标出对应缩略图。分组只用于安排复核，原始帧序、问题记录和通过状态保持独立。

绘制前可运行 `python .claude/skills/dnf-character-patch/scripts/patch.py <项目ID> review-plan` 查看同一份计划。动作重名、跨阶段或命名有歧义时，见[动作复核指南](.claude/skills/dnf-character-patch/references/motion_review.md)。工作台的结构与数据入口见 [工作台设计](docs/workbench_design.md)。技能的历史 ANI 叠层预览和现行客户端实测使用各自的验收记录。具体检查项见 [技能特效和演出](.claude/skills/dnf-character-patch/references/effects.md)。

## 制作路线

**整身替换**从原版骨架和动作起步。先做站立、走路、跑步和握武器小样，通过原尺寸对照后再展开全套动作。**指定装扮**先核对实际 IMG、帧槽与绘制顺序，能复用原身体动作时，优先在原像素上改头套、上衣和细节。

角色、可选武器与 Buff 分组件交付。出包时核对 NPK 内部路径和帧槽，再从最终 ZIP 回读实际交付的 NPK 与视频。

- [指定装扮的头套、身体和围巾](.claude/skills/dnf-character-patch/references/costume_layers.md)
- [指定资源、可选武器与分享包](.claude/skills/dnf-character-patch/references/targeted_release.md)

## 仓库目录

| 位置 | 内容 |
| --- | --- |
| [`.claude/skills/dnf-character-patch/`](.claude/skills/dnf-character-patch/) | 制作流程、验收清单和补丁构建脚本。 |
| [`scripts/`](scripts/) | NPK/IMG 读写、资源索引、工作台和构建工具。 |
| [`design/`](design/) | 项目配置、动作分段和审核记录。 |
| [`docs/`](docs/) · [`validation/`](validation/) | 研究、制作记录和验证脚本。 |
| [`kb/`](kb/) | 资源库说明和维护的名称映射。SQLite 索引与来源数据保存在本地。 |

官方客户端资源、第三方下载、生成母版、NPK、发布 ZIP 和本地数据库在各自的本地目录保存。仓库目前未附通用代码许可证。游戏资源和社区作品的权利归相应权利人。

反馈时附上职业、装备名、动作或技能、补丁版本和可复现的步骤。 [GitHub Issues](https://github.com/l1veIn/dnfmodel/issues)
