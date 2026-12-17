# 工程管理和续作

所有进度都在工作区的文件里，与对话无关。关掉 Codex、换会话、重启电脑、升级 Skill 之后都能接着做。

## 玩家怎么说 → 你怎么做

| 玩家说 | 命令 |
|---|---|
| 打开以前的补丁 / 我做过哪些 | `dnfmodel projects` |
| 继续纲手 / 继续上次那个 | `dnfmodel resume 纲手`（不写名字就取最近改过的工程） |
| 这个补丁还缺什么 | `dnfmodel status <工程>` |
| 我标了几个问题 | `dnfmodel issues <工程>` |
| 另存一份 / 我想再做一个版本 | `dnfmodel fork <工程> <新ID> --name 新名字` |
| 回到上一个满意的版本 | `dnfmodel snapshots <工程>`，选出玩家认可时的那份，`dnfmodel restore <工程> <快照名>` |
| 导出最新版 | `dnfmodel export <工程>`，见 [export.md](export.md) |
| 备份 / 发给自己另一台电脑 | `dnfmodel backup <工程> [--raw]` → `.dnfmodel.zip`，另一台 `dnfmodel import <zip>` |
| 我以前在 dnfmodel 仓库里做的工程 | `dnfmodel import <旧仓库目录> --project <ID>` |

`find`、`status`、`resume` 都接受工程 ID、名字、角色名的一部分（“纲手”“乱菊”）。

## resume 之后

`resume` 给出：当前设计、各模块进度、下一步、未处理的问题单（工作台帧号和文件序号都列出）、最近一次快照和导出。用玩家的话总结：“上次做到 X，现在可以在工作台看 Y，接下来 Z”。然后：

- 有待修问题 → 按 [review.md](review.md) 修。
- 有“已修待复核” → 给玩家审核页链接请他复核。
- 小样未确认 → 开工作台请玩家看。
- 访谈没做完 → `dnfmodel brief next <ID>` 接着问缺的。

## 快照

- `dnfmodel snapshot <工程> --label 说明`：保存成品帧、工程配置和工作台改动（`--raw` 连同原始大图）。存在工作区 `backups/<工程>/`，带 SHA-256 清单。
- **每次批量修改、每次玩家确认一个阶段时都存一份**，标签写清楚（“小样确认”“跑步修好”）。玩家说“回到上一个满意的版本”时，就靠这些标签找。
- `restore` 先自动保存当前状态（`before_restore`），再恢复；问题单、审核记录、历史日志不回退。`--frames-only` 只恢复帧。
- `dnfmodel history <工程>` 看快照、恢复、另存、导出的完整记录。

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
