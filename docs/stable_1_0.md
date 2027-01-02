# 三角色补丁稳定版 1.0

> 后续状态（2026-11-11）：当前已安装一觉立绘升级版Claude v15、龙娘v08、鲸鱼娘v07。稳定1.0的三份NPK仍保留供回退；冗余v14 ZIP和旧构建派生文件已按[清理记录](maintenance/output_cleanup_2026-11-11/README.md)退役。下文为冻结当时的历史记录，旧全量freeze校验不代表当前安装状态。

2026-11-11，用户确认当前 Claude 版本可安装并作为稳定版1.0，同时确认龙娘、鲸鱼娘当前版本也定为稳定版，授权清理历史版本。Claude v14已安装；龙娘v07、鲸鱼娘v06保持原安装内容，三套均已核对本地完整包与游戏文件SHA一致。

| 稳定版1.0 | 保留的完整人物包 | 配套buff |
|---|---|---|
| Claude 大小姐 | [A_Claude_FGunner_v14.NPK](../output/claude_gunner_v14/A_Claude_FGunner_v14.NPK) | Claude buff v07 |
| GPT 龙娘 | [A_GPTDragon_FSlayer_v07.NPK](../output/gpt_dragon_slayer_v07/A_GPTDragon_FSlayer_v07.NPK) | 龙娘 buff v05 |
| 鲸鱼娘女仆 | [A_FatfishWhaleMaid_FMage_v06.NPK](../output/fatfish_whale_maid_v06/A_FatfishWhaleMaid_FMage_v06.NPK) | 鲸鱼娘 buff v02 |

三套共同使用共享界面v01。为保持工作台与ANI兼容，NPK内部文件名保留开发版本号，对外发布状态统一为稳定版1.0。工作台按精确包路径显示“稳定版1.0”，不会把同名旧文件或未来候选自动认作稳定版。

## 稳定冻结与恢复

权威清单为 [manifest.json](../output/stable_1_0/manifest.json)，用户定版原话为 [user_acceptance.json](../output/stable_1_0/user_acceptance.json)。563张当前人物帧已逐帧与正式包解码的alpha、可见RGBA核对；15个已装buff目标、共享界面及2242项现役文件的SHA已冻结。核验命令：

```powershell
& 'D:/VideoStudio/comfyUI/install/ComfyUI/ComfyUI/.venv/Scripts/python.exe' scripts/freeze_stable_1_0.py --verify
```

稳定包、当前Claude发布ZIP、全部人物制作源、母版/三视图、原始生图、提示词、已付费视频、最终buff预览/编码源、共享界面、用户导出与审核记录保留。没有新增一份整套NPK副本来命名稳定版，稳定标签和manifest直接绑定当前完整包。

恢复稳定版时先退出游戏，再将表列相应NPK复制回 `ImagePacks2`；每个人物只保留一个版本。buff编码源及15个目标的精确映射在稳定manifest内，共享界面单独列为公共组件。卸载人物则退出游戏后移出对应NPK；buff和共享界面按各自安装记录处理。本轮没有启动或关闭游戏。

## 已执行的历史版本清理

按逐文件清单清理50份旧NPK、旧ZIP和重复人物安装备份，共 **8,152,485,912字节，约7.59 GiB**。其中最后补充发现3份旧命名ZIP；删除前审计全部成员，将5份独有的历史预览/文档（7,258,307字节）单独保留，其余非NPK成员均有现存精确副本。扣除这批保留资料后，逻辑空间净减少约 **7.586 GiB**。只使用已校验的绝对文件路径逐项删除，无递归删除，不整目录删除。全部2242项现役保护SHA保持，删除清单没有游戏路径、官方包、PNG/IMG或视频素材。

- [只读审计与依赖说明](../output/stable_1_0_audit/cleanup_candidates_readonly.json)
- [实际执行计划](../output/stable_1_0_audit/cleanup_plan.json)
- [逐文件删除日志](../output/stable_1_0_audit/deleted_files.jsonl)
- [清理回执](../output/stable_1_0_audit/cleanup_receipt.json)
- [补充ZIP成员审计](../output/stable_1_0_audit/legacy_zip_member_audit.json)、[补充清理回执](../output/stable_1_0_audit/supplemental/cleanup_receipt.json)
- [合并清理汇总](../output/stable_1_0_audit/cleanup_summary.json)
- [独立最终核验](../output/stable_1_0_audit/independent_verification.json)

旧目录中有些仍是现役制作来源，例如Claude的 `output/Claude_Gunner_v02`、Claude buff v05/v06引用源、龙娘buff v02/v04引用源和鲸鱼v01母版，因此这些源目录保留。龙娘现役生产源为 `output/gpt_dragon_slayer_v07`，鲸鱼娘为 `output/fatfish_whale_maid_v06`。ANI版本底座和技能覆盖数据也保留。ZIP内独有的5份历史资料另存于 `output/stable_1_0/retained_legacy_zip_members`。

历史逐版builder、旧版本回退命令及其当时的JSON回执作为记录保留，但相应旧NPK已按用户授权清理，**不再提供旧版本二进制回退或逐版重建**。这些历史命令不应直接重跑；后续人物修订须从稳定manifest保留的三份完整NPK作为新基线。当前稳定版始终能由保留的完整包恢复。详细退役说明见 [legacy_retirement.json](../output/stable_1_0/legacy_retirement.json)。

本次仅安装、冻结与清理，没有新增生图、视频或外部API费用。角色为民间二创形象，作者及授权说明沿用各项目记录，仅自用。
