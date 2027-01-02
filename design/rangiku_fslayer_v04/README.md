# 女鬼剑 · 松本乱菊 v04

[工作台](http://127.0.0.1:8800/review#p=rangiku_fslayer_v04&a=character&u=叉腰待机) · [37 章连播](../../output/rangiku_fslayer_v04/全动作对照.mp4) · [全部 GIF 和分页图](../../output/rangiku_fslayer_v04/qa/index.md) · [原尺寸透明帧](../../output/rangiku_fslayer_v04/native_frames)

工作台左边为原版，右边为本次绘制的松本乱菊。原版角色图集的 246 个槽位全部覆盖，按外观分成 37 组、60 段。槽号从 0 起算。分组用来查画面，不代表每个游戏技能独立的播放顺序。

## 成品

[松本乱菊 NPK](../../output/rangiku_fslayer_v04/A_Rangiku_FSlayer_v04.NPK) · [全动作左右对比 GIF](../../output/rangiku_fslayer_v04/女鬼剑_松本乱菊_v04_全动作对比.gif) · [打包核验](../../output/rangiku_fslayer_v04/validation.json) · [GIF 时间表](../../output/rangiku_fslayer_v04/qa/gif-export.json)

整套外观覆盖女鬼剑的皮肤、时装和转职附加外观，沿用游戏武器，未制作技能特效或插画。原版武器图层中的单像素细线保留在本项目的预览中。叉腰待机的 9～12 槽保留完整皮肤，并从每组下装中选一个可用的前景图层遮挡刀身。用 NPK 默认皮肤和下装分别叠加太刀、短剑、巨剑、钝器，所得 [984 帧画面](../../output/rangiku_fslayer_v04/qa/check_npk_workbench.json) 和工作台逐像素一致。导出没有写入游戏目录，尚未实机测试。请勿和女鬼剑龙娘 `A_GPTDragon_FSlayer_v08.NPK` 同时启用，两者覆盖的资源重叠。

GIF 循环播放 37.3 秒，左侧原版女鬼剑，右侧松本乱菊，均使用原版太刀。每组共用固定视角，按动作幅度选择两倍或三倍整数放大。走路和跑步按工作台速度各演示两遍，部分短动作放慢，便于比较。画面中的背景和字幕仅用于展示。

## 工作台问题 1～3

[13 帧修正前后慢放](../../output/rangiku_fslayer_v04/qa/issues-1-3.gif) · [改动前的文件与校验值](../../output/rangiku_fslayer_v04/before_issues) · [检查脚本](issues_compare.cjs)

| 问题 | 工作台帧号 | 改动 | 原版与新版 |
| --- | --- | --- | --- |
| 1 举手摊手 | 133～140 | 左臂从画面右肩横过胸前抬起，再向下甩开，最后收拳。重绘袖口、指缝和透明边缘。 | [带太刀对照](../../output/rangiku_fslayer_v04/qa/compare-132.gif) |
| 2 胸前举手 | 186～189 | 低头看向掌心，锁定每帧的发顶和足底。呼吸帧从完整人物轮廓取样，只在握拳附近保留横移。 | [带太刀对照](../../output/rangiku_fslayer_v04/qa/compare-185.gif) |
| 3 翻转 | 111 | 恢复头部比例并补全上方手臂，以两个拳位校准整幅姿势。 | [完整翻转](../../output/rangiku_fslayer_v04/qa/compare-109.gif) · [各图层特写](../../output/rangiku_fslayer_v04/qa/flip-grip.png) |

内置 ImageGen 本轮新增 5 张透明图。提示词和参考路径保存在 [举手](gesture_fix.json)、[短发与收拳](gesture_out_fix.json)、[向下甩手](gesture_sweep.json)、[胸前举手](chest_fix.json)和[翻转](flip_fix.json)。[atlas.cjs](atlas.cjs) 依次应用返修图，最终只替换 13 个角色槽。运行 QA 后用 `node design/rangiku_fslayer_v04/issues_proof.cjs`、`node design/rangiku_fslayer_v04/flip_check.cjs` 和 `node design/rangiku_fslayer_v04/issues_compare.cjs` 更新校对图，检查四帧头部完整性、接触点和其余 233 帧的哈希。

## 走路第 19～22 帧

[工作台走路](http://127.0.0.1:8800/review#p=rangiku_fslayer_v04&a=character&u=走路) · [原版与修正后，带太刀](../../output/rangiku_fslayer_v04/qa/compare-013.gif) · [修正前后，空手三倍慢放](../../output/rangiku_fslayer_v04/qa/walk-slow.gif) · [四帧对照](../../output/rangiku_fslayer_v04/qa/walk-correction.png)

工作台第 19～22 帧对应文件 0018～0021。后半步的远手从腰后摆出，第 21 帧摆到最后，第 22 帧回收。近侧裤腿往后蹬，提跟时盖住支撑腿。持刀手仍按原版握点定位，走路每帧 80 毫秒。修正前的走路帧、原始走路提示词和全部角色帧的 SHA-256 留在 [before_walk](../../output/rangiku_fslayer_v04/before_walk)。

本次用内置 ImageGen 额外生成两张图。先按[四帧返修提示词](walk_fix.json)绘制[四个完整姿势](../../output/rangiku_fslayer_v04/parts/walk_fix.png)，再按[第 22 帧提示词](walk_22_fix.json)更新[抬腿遮挡](../../output/rangiku_fslayer_v04/parts/walk_22_fix.png)。[boards.cjs](boards.cjs) 和 [prompts.json](prompts.json) 已更新下次整组绘制的摆臂说明。运行 QA 后用 `node design/rangiku_fslayer_v04/walk_compare.cjs` 生成慢放和逐帧图，并核对其余 242 张人物帧的文件哈希。

## 预览说明

- 叉腰待机保留 v02 的第 9 槽，四帧共用同一个站姿做呼吸。飘带位于原来腰侧，取消 v03 在手后追加的长布条。预览默认仅在这一组启用宽袴遮挡。v02 跑步八帧保持原文件，渲染后按快照比对。
- [动作时长依据](workbench/ani_reference.json)来自本机历史 ANI。能连续匹配的 209 个槽使用参考时长，未匹配的 37 个槽在工作台按默认速度显示，GIF 按 100 毫秒补齐，时长取整到 10 毫秒。连播视频为便于观看调整了循环次数和极短动作速度，每个动作各占一章。
- 预览支持原版太刀、短剑、巨剑和钝器。依据每套原版装备自己的前、中、后图层合成。按 235 个握点对齐人物，另 11 个槽为探手、躺地和背刀等特殊姿势。装备图层坐标保持原样。用 [校对偏移](contact_shift.json) 调整新角色的手部位置，适应原版手套和裸手轮廓差别。
- [自动检测](../../output/rangiku_fslayer_v04/qa/report.json)核对工作台空手像素、跑步快照、颜色邻域和装备接触。另用 [gaps.cjs](gaps.cjs) 按 8 邻域对比合成图中至少 5 像素的孤立区域，原版已有的特效散点仍会保留。彩色图层的接触不能证明每一处遮挡或每一帧手势都正确。建议重点看翻转、回身高踢和终结。

## 绘制和复用

使用内置 ImageGen，27 张主体表、5 张初次返修表、2 张走路返修图及 5 张工作台问题返修图，共 39 张输出。本次数量不含前期试作，未取得费用回执。生成结果与修复前版本均在 [动作表](../../output/rangiku_fslayer_v04/parts)。主体输入依次为[姿势图](../../output/rangiku_fslayer_v04/refs)、[用户的角色原图](../rangiku_fslayer_pilot/front.png)和 [v02 风格参考](../../output/rangiku_fslayer_pilot_v02/review.png)，使用透明背景。[整套提示词](prompts.json) · [重画九个姿势](retakes.json) · [背身和横斩返修](repairs_mid.json) · [回身和高踢返修](repairs_late.json)

[atlas.cjs](atlas.cjs) 按透明轮廓分离完整角色。[anchors.json](anchors.json) 是 160 像素校对格中的拳心位置，随后在原画上细化。重绘时先对准脚底和拳心，在握点周边平滑分配残余偏差。未将其他帧的前臂拼贴到身体上。保留原版重复姿势，用站姿母帧制作呼吸和抬手停顿。第 173 槽与 169 同姿势，使用同一张成稿。

在工程根目录保留现有参考帧、动作表、试作依赖及工作台，用以下命令复现。工作台启动后从 `qa.cjs` 开始复核和导出。仅重新打包已校验的 PNG 及导出左右对比 GIF 时，执行最后两条命令即可。GIF 校验需要 FFmpeg。新改动涉及握点配置时，需要重新加载该版本的工作进程。

```powershell
python -B design/rangiku_fslayer_v04/workbench_setup.py prepare
node design/rangiku_fslayer_v04/atlas.cjs
node design/rangiku_fslayer_v04/render.cjs
python -B design/rangiku_fslayer_v04/workbench_setup.py register
node design/rangiku_fslayer_v04/qa.cjs
node design/rangiku_fslayer_v04/gaps.cjs
node design/rangiku_fslayer_v04/reel.cjs
python -B design/rangiku_fslayer_v04/export_npk.py
node design/rangiku_fslayer_v04/export_gif.cjs
```

