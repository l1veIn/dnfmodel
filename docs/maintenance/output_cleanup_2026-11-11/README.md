# 2026-11-11 当前交付与大体积清理

用户要求清理约19GB的output，并将分享包简化为补丁文件和复制使用说明。

本轮已删除19,278份过期派生文件，移除1,465个空目录。output文件大小合计从18,908,764,162字节降至11,114,864,234字节；按NTFS最后一条硬链接移除核算，独立文件数据减少7,637,197,526字节，约7.11GiB。没有把已有硬链接的重复路径当作重复数据虚报。

保留43,948份当前文件的前后SHA校验通过，包含当前工程、当前/稳定回退NPK、原始素材、当前buff和共享界面。没有写入游戏目录。工作台当前人物、一觉、buff和共享界面图像读取检查通过。

## 保留与退役

- 当前继续修图来源仍是Claude_Gunner_v02、gpt_dragon_slayer_v07、fatfish_whale_maid_v06中的parts、clips、native_frames，旧目录名不代表废弃。
- 当前成品为Claude v15、龙娘v08、鲸鱼娘v07；稳定1.0的v14/v07/v06 NPK仍保留供回退。
- 付费原视频、原始生图、母版和246份疑似唯一来源保留。
- 退役旧版本拟合帧/预览、旧Fatfish试验成品、构建stage、视频采样及UI历史冻结副本。旧v14 ZIP的11个成员均已有完整相同副本，因此删除冗余ZIP，稳定NPK不受影响。
- 历史freeze/安装/审核JSON保持原样，它们描述当时状态；其中已经退役的派生路径不再作为当前可运行性的校验依据。需要改图时从当前工程和原始素材生成新版本，不重跑缺少旧派生文件的历史构建命令。
- 三个workbench/buff.json只登记当前portrait，旧登记原文保存在retired_workbench_buff_registrations.json。

## 分享

[当前分享目录说明](../../../output/share_awaken_manga_2026-11-11/dist/使用说明.txt)。目录只留四个ZIP和一份总使用说明；每人物ZIP仅含ImagePacks2下的NPK、Video/Character/Cutscene_buf下五个已命名BK2和使用说明.txt，公共UI仅NPK和使用说明。无安装/卸载/校验脚本、清单或预览。

## 验证记录

- [精确退役计划](retirement_plan.json)
- [执行与空间统计](execution_receipt.json)
- [当前保护基线](current_protected_baseline.json)
- [当前运行验证](runtime_validation.json)

运行报告另记录旧buff安装回执指向C盘旧工作区而显示stale的既有元数据警告；源帧、成片及游戏内现役文件完整。未启动游戏进行实机测试。
