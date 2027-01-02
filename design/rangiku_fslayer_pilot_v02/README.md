# 松本乱菊 v02 · 跑步整身重画

[工作台 v02 跑步](http://127.0.0.1:8800/review#p=rangiku_fslayer_pilot_v02&a=character&u=%E8%B7%91%E6%AD%A5) · [对照 v01](http://127.0.0.1:8800/review#p=rangiku_fslayer_pilot&a=character&u=%E8%B7%91%E6%AD%A5) · [正常速度 GIF](../../output/rangiku_fslayer_pilot_v02/run.gif) · [三分之一速度 GIF](../../output/rangiku_fslayer_pilot_v02/run-slow.gif)

在工作台暂停后切换顶部「配置」，可以在乱菊两个版本之间保留相同跑步帧号。左侧始终使用女鬼剑默认装。取消「叠加原版武器」能够看到袖口、手臂和披巾的完整轮廓。两份 GIF 上排为带太刀全身，下排为空手肩肘放大图，每列依次是原版、v01、v02。

## 这次改变了什么

v01 把同一截前臂贴进不同的袖口。拳头对上了，原来的袖边有时还在，身体也会随伸腿幅度改变大小。v02 为每个姿势绘制完整人物，肩、肘、腕、袖口和腰都来自同一张画。整段采用同一比例和角度。只有待机 4 帧沿用上版。

1. [姿势参考](poses.cjs) 将原版跑步的四个上身相位和两步不同的腿部遮挡画成一张[动作参考图](../../output/rangiku_fslayer_pilot_v02/parts/guide.png)。首要约束是后手、抬肘、头肩、胯和足尖的相对位置。参考点包含人工估计。
2. 使用内置 ImageGen，结合[用户提供的正面图](../rangiku_fslayer_pilot/front.png)和[前一版整身画稿](../../output/rangiku_fslayer_pilot_v01/parts/dash.png)绘制[初稿](../../output/rangiku_fslayer_pilot_v02/parts/key.png)。初稿仍有背景且拳头偏低，整表再画一轮，得到[透明动作表](../../output/rangiku_fslayer_pilot_v02/parts/run.png)。[两轮完整提示词](prompts.json)已保存。
3. [渲染脚本](render.cjs) 按透明轮廓提取 8 个完整人物。先找后手和眼睛，用一轮步态的足底高度估计共同缩放和倾角，再围绕原版逐帧握点整体定位。每帧仅允许沿前臂方向微调，横纵各不超过 0.6 游戏像素。输出[原尺寸透明帧](../../output/rangiku_fslayer_pilot_v02/native_frames)、[空手总览](../../output/rangiku_fslayer_pilot_v02/review.png)和[对齐记录](../../output/rangiku_fslayer_pilot_v02/registration.json)。
4. [对照脚本](compare.cjs) 从本机工作台读取两版人物和原版图集。在 17×17 的握点邻域内，比较空手与带装备的变化，检查握点两侧是否都靠近手。可查看[四种装备的 32 项记录](../../output/rangiku_fslayer_pilot_v02/contacts.json)。像素检查只筛查明显的断开，仍需在空手和带装备两种状态看整个循环。

本次 8 帧原尺寸人物各自连通。与原版对应帧相比，画面第 154、155 帧脚底高 2 像素，其余差异为 0 或 1 像素。跑步姿态更前倾。预览按本地历史 ANI 的 100 毫秒一帧播放。待机的宽袴遮挡仍需要使用[上一版的分层预览](../rangiku_fslayer_pilot/README.md)。没有打包、安装或实机验证。

## 复用

保留本机素材与上一版的 Node 依赖后，从仓库根目录运行。已有透明动作表时无需重新生图。仅重新绘制姿势参考时才需要运行第一行。

```powershell
node design/rangiku_fslayer_pilot_v02/poses.cjs
node design/rangiku_fslayer_pilot_v02/render.cjs
python -B scripts/workbench/open_workbench.py --no-open
node design/rangiku_fslayer_pilot_v02/compare.cjs
```

其他动作可以复用整帧对齐、原图叠加和并排检查。当前检测区域和颜色针对向右跑、裸手、蓝眼睛的乱菊。手套、遮挡、转身等动作需要重新指定识别特征。某个姿势冲突较大时，优先退回那一张完整原画重新绘制，保留其余通过的帧。
