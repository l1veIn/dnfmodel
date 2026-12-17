# 第二轮独立验收记录（0.2.0 候选）

## 第一次：候选 67b096e

- 执行者：新开的 Agent，不继承开发上下文，只拿到验收说明、候选包和三张真实素材（玩家的乱菊正面图、上一轮会话生成的 pilot.png 和 idle-fix.png）。
- 被测物：`dnfmodel-0.2.0.tgz`，sha256 `46ddff75fd39d4119593036dbc81ef92ec880bc1eb7f1e0a578af17428384c55`，117 个文件，从 `git archive 67b096e` 的干净目录打包。
- 报告和全部日志：`D:\DNF 验收 67b096e\验收报告.md`、`D:\DNF 验收 67b096e\logs\`。
- 环境：
  - 四个模拟用户，每人一套隔离的 `USERPROFILE/HOME/APPDATA/LOCALAPPDATA/TEMP/npm_config_cache/CODEX_HOME`，路径带中文和空格。
  - PATH 里只有一份干净的 Node 和 Windows 系统目录；skills 路线另加 Git。
  - 设了 `DNFMODEL_MANAGED_PYTHON=1`，所以 uv 和 Python 3.12.13 由启动器自己下载，没用开发机上的。

### 结论：可以交给 Codex 复验

| 层级 | 结果 |
|---|---|
| ① 程序和命令能跑 | 通过：npm 路线（本机模拟源上跑 `npx -y dnfmodel`）、skills add 路线、冷启动纯 JSON、两条路线的升级/回退/卸载（玩家工程哈希不变） |
| ② 用现成画稿打包 | 通过：乱菊 246 帧导出 10189 条目（含 skin、growtype），杀掉工作台后冷启动、切四种武器、提问题、再导出，服务一直在线（上一轮的 P0 没有复现） |
| ③ 一张新图做成完整新角色 | 只到 12 帧小样：用真实生成的动作表走完了提单、修复、复核、确认、快照恢复；其余 234 帧需要出图能力，导出被正确拒绝 |

Codex 能在普通文件夹里找到项目级的 Skill，只问了一个带推荐选项的问题。它真的生成了图片，因为用的是本机已登录的 Codex 账号，这不算额外的收费服务。但它跑的第一条命令在默认的只读沙箱里直接崩溃（下面的 D2）。

### 发现的问题和处理

| # | 问题 | 处理 | 回归测试 |
|---|---|---|---|
| D1 | `sheet import --help` 崩溃（帮助文字里的 `%`） | 转义；并逐个渲染全部子命令的帮助页 | `CliRobustnessTests.test_every_help_page_renders`（修复前失败） |
| D2 | 工作区不可写时任何命令都抛堆栈，Codex 只读沙箱的第一条命令就遇到 | 所有文件系统错误转成中文说明，退出码 3；工作区不可写时直接说明需要写权限或换位置 | `test_unwritable_workspace_is_explained`（修复前失败） |
| D3 | 拳头在另一侧、刀柄落在围巾上，握点检查却 `flagged: []` | 实测握点附近的轮廓重合度分不开好坏：错的 0.62–0.70，对的 0.45–0.86，所以**没有做假的检测**。改成如实记录：不带拳头位置导入的帧标记为“握点没核对”。status/resume 在请玩家看小样之前先要求核对；`sheet check` 和导出清单也会列出这些帧。只有两种方式能消掉标记：带 `--anchors` 重导，或者 `sheet check --grip-ok --note "看到了什么"`（不写说明会被拒绝）。`grip-check` 的输出也写明了它判断不了的情况 | `test_frames_imported_without_a_fist_stay_unchecked_until_someone_looks` |
| D4 | 环境变量路径无效时，没提已保存的位置和本机找到的客户端，还让玩家重发路径 | 仍然不会悄悄换位置。说明里会列出可用的位置，告诉 Agent 只在本次命令里去掉或改正这个变量 | `test_bad_override_names_the_saved_and_found_clients` |
| D5 | resume 里没有参考图，来源也标成了推荐值 | status/resume 返回 `references`；`new --reference` 记为玩家提供（user） | `test_reference_image_comes_back_with_resume` |
| D6 | 只做小样时 status 说可以导出，导出却拒绝 | 改为说明小样随时可以看；要装进游戏得画完全部帧，并给出继续的方法 | `test_pilot_only_does_not_promise_an_export` |
| D7 | `doctor --for audio` 没就绪也退出 0 | 明确问某项能力而它没就绪时退出 4；不带 `--for` 的 doctor 仍不受可选能力影响 | `test_focused_doctor_fails_when_the_asked_capability_is_missing` |
| D8 | ComfyUI 返回 500 时抛堆栈 | HTTP 错误和连接失败都转成中文说明 | `test_comfyui_error_is_a_message_not_a_traceback` |
| D9 | “下一步：下一步：”、issue-fix 打印字典、PNG 显示“None 秒”、卸载输出英文 `removed`、安装说明标题重复版本号、提示里写死“发给 Codex” | 逐项改为中文和中性的说法 | `test_pilot_only_does_not_promise_an_export` 检查了重复的“下一步” |
| D10 | 启动器回退或卸载后，Skills CLI 的登记文件没更新 | 启动器不改其他工具的登记文件；文档写明 skills 路线卸载用 `npx skills remove dnfmodel -g`，版本以 `dnfmodel where` 为准 | 文档 |
| 观察 | 导出文件夹里的 validation.json 带本机路径，分享会暴露用户名 | 导出时把工作区、游戏、工具、用户目录换成占位名 | `test_3_export_with_all_frames` 检查导出文本里没有本机路径 |
| 观察 | 导出时没提醒还没解决的问题单 | 提醒写进 manifest 的 `issues` 和 notes，但不阻止导出 | 同上 |
| 观察 | 覆盖已确认的动作后仍显示“已确认” | 重画后解除冻结，下一步是请玩家再看一遍，`approve-action` 之后才恢复 | `test_approved_actions_are_protected` |

### 没处理的观察

- 旧工程乱菊导出的对比 GIF 两边都没有武器。新工程会不会叠装备，这次没验证。
- Python 依赖没有锁版本（`Pillow>=10` 等）。
- 包里的 `prepack` 脚本引用了 `scripts/`，这只影响开发者。README 末尾链接的 `docs/` 在 npm 页面上打不开。

### 验收中的偏差（验收 Agent 自己报告）

- 前期几条命令把真实环境里的 `ELEVENLABS_API_KEY` 带进了模拟环境。发现后已过滤，相关测试重做。没有请求发到 ElevenLabs。
- Codex 那一步用了真实 profile 的登录，它生成的图片在 Codex 自己的目录里。

## 修复后的复核

见下一节（修复提交和新的候选包）。
