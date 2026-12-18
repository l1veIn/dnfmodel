# 工程管理和续作

所有进度都在工作区的文件里，与对话无关。关掉 Codex、换会话、重启电脑、升级 Skill 之后都能接着做。

## 玩家怎么说 → 你怎么做

| 玩家说 | 命令 |
|---|---|
| 打开以前的补丁 / 我做过哪些 | `dnfmodel projects` |
| 继续纲手 / 继续上次那个 | `dnfmodel resume 纲手`（不写名字就取最近改过的工程） |
| 这个补丁还缺什么 | `dnfmodel status <工程>`；要看每组动作的检查和确认状态用 `dnfmodel stage <工程>` |
| 我标了几个问题 | `dnfmodel issues <工程>` |
| 另存一份 / 我想再做一个版本 | `dnfmodel fork <工程> <新ID> --name 新名字` |
| 回到上一个满意的版本 | `dnfmodel snapshots <工程>`，选出玩家认可时的那份，`dnfmodel restore <工程> <快照名>` |
| 恢复被中途关掉 | `status` / `stage` 会提示“上次恢复没做完”。下一次 `restore` 会先把它补回原样；也可以单独运行 `dnfmodel restore <工程> --recover` |
| 导出最新版 | `dnfmodel export <工程>`，见 [export.md](export.md) |
| 备份 / 换电脑 | `dnfmodel backup <工程>`（完整备份，含快照）→ `.dnfmodel.zip`，另一台 `dnfmodel import <zip>` |
| 发一份给朋友 / 只要能接着做 | `dnfmodel backup <工程> --light`（精简导出，不含快照），对方 `dnfmodel import <zip>` |
| 我以前在 dnfmodel 仓库里做的工程 | `dnfmodel import <旧仓库目录> --project <ID>`；不写 `--project` 就导入登记表里的全部工程 |

`find`、`status`、`resume` 都接受工程 ID、名字、角色名的一部分（“纲手”“乱菊”）。一个名字对上好几个工程时（两个“赤燕”），`resume` 和 `status` 的第一行会写“注意：有 N 个看起来一样的工程……”，`--json` 里 `ambiguous: true`，`picked.candidates` 列出每个工程画了多少帧、在哪个阶段。这时先用玩家听得懂的话问是哪一个（“全套那个还是小样那个？”），确认后用工程 ID 接着做。给的是工程 ID 时不会有这个提醒。

## resume 之后

`resume` 给出：当前设计、各模块进度、下一步、玩家的决定和原话（`decisions`：职业、画风、范围、小样之后怎么办、付费，每项带来源）、小样用哪些动作和是否已确认（`pilot`）、待修和待复核的问题单（工作台帧号和文件序号都列出）、最近一次快照和导出。用玩家的话总结：“上次做到 X，现在可以在工作台看 Y，接下来 Z”。然后：

- 玩家在工作台点过按钮（未读决定）→ `dnfmodel decisions <ID>`，照做后 `--ack`，见 [review.md](review.md)。
- 有待修问题 → 按 [review.md](review.md) 修。
- 有“已修待复核” → 给玩家审核页链接，请玩家复核。
- 小样未确认 → 开工作台请玩家看。
- 访谈没做完 → `dnfmodel brief next <ID>` 接着问缺的。

## 快照

- `dnfmodel snapshot <工程> --label 说明`：保存当前设计的全部受管理文件，存在工作区 `backups/<工程>/`，带 SHA-256 清单：
  - `design/<设计>/` 整个文件夹：工程配置、需求、提示词、工作台手改（`workbench/frame_edits/`）、音频和视频素材；
  - `output/<out>/native_frames/` 成品帧，`output/<out>/layers/` 分层图；
  - `workbench/frame_edit.json` 指向的图层目录（在工作区别处也算）；
  - `--raw` 另带 `output/<out>/parts/` 原始大图。
  - 不含：`*.log`、`node_modules`、游戏导出的原版素材（`materials/`，可重新生成）、打包结果和预览（可重新 build）。
- **每次批量修改、每次玩家确认一个阶段时都存一份**，标签写清楚（“小样确认”“跑步修好”）。玩家说“回到上一个满意的版本”时，就靠这些标签找。同一标签有多份时取最新的一份；同一秒存的快照也按先后区分。
- `restore <工程> <快照名或标签>`：先自动保存当前状态（`before_restore`），再把上面这些文件夹**精确**恢复成快照时的样子：改过的放回，快照之后新增的帧、图层、手改和文件会移除（都在 `before_restore` 里，可以再恢复回来）。空白小样的快照恢复后，之后画的帧也会移除。问题单、审核记录、历史日志（`workbench/issues.jsonl`、`workbench/gates.jsonl`、`history.jsonl`）、玩家的确认和冻结（`production.json`）、生成的动作表原图和导入记录（`sheets/`）不回退，工作区里其他文件不动。
- 恢复先把文件准备好再一起换入；中途失败（常见是工作台或看图软件正打开某张图）会全部放回恢复前的样子并报错，关掉占用的程序再试。
- `--frames-only` 只恢复画面：成品帧、分层图和工作台手改，配置和提示词不动。
- `dnfmodel history <工程>` 看快照、恢复、另存、导出的完整记录。

## 备份、换电脑、导入旧工程

| | 完整备份（默认） | 精简导出 `--light` |
|---|---|---|
| 设计文件夹、成品帧、分层图、手改、问题单 | 有 | 有 |
| 原始大图 `parts/` | 有 | 加 `--raw` 才有 |
| 全部快照 `backups/<工程>/` | 有，换机后 `snapshots`、`restore` 照常用 | 没有 |
| 打包结果、预览 GIF | 有 | 没有（重新 build） |
| 游戏导出的原版参考 `materials/` | 没有 | 没有 |

- 导入前会先检查全部文件，再开始写入。同名工程已存在时跳过，绝不覆盖。目标位置已有不同内容的文件时，这个工程整个跳过并说明原因。
- 中途中断（断电、关窗口）后**再运行一次同样的 import** 即可接着完成：已经复制且内容一致的文件直接沿用。
- 只有登记、没有设计文件夹的工程（如已归档的早期试验）会跳过并说明原因，其他工程照常导入。
- 从旧仓库目录导入时，旧工作区里有的快照（`backups/<工程>/`）、原版素材（`materials/`）和 `frame_edit.json` 指向的图层也一起复制。
- 原版参考帧来自游戏文件，备份 ZIP 里没有。导入后如果缺失且本机已设置游戏路径，会自动重新生成；否则输出里会写明下一步：`dnfmodel game` 确认游戏路径，再 `dnfmodel patch <设计> composites`。生成好以后握点检查、审核页才能对照原版。不想自动生成就加 `--no-rebuild`。
- `--no-builds` 导入旧仓库时不带打包结果。

## 工作区

```
<工作区>/
  design/<ID>/        需求、设定、工程配置、问题单、音频和视频素材
  materials/<ID>_source/   原版整理结果、小样参考
  output/<out>/       成品帧、打包结果、检查报告
  exports/<ID>/       每次导出的交付文件夹
  backups/<ID>/       快照和备份
  .local/dnf.json     本机游戏路径
```

一个工程可以有多个设计（`designs`，例如 v01 → v02 重做），`current` 指向当前那个。旧工程（没有 brief）照常可用；`dnfmodel migrate` 检查工作区，`--write-briefs` 给旧工程补需求记录，不改动其他文件。
