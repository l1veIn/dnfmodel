# 松本乱菊 · 女鬼剑动作小样 v01

[工作台 · 叉腰待机](http://127.0.0.1:8800/review#p=rangiku_fslayer_pilot&a=character&u=%E5%8F%89%E8%85%B0%E5%BE%85%E6%9C%BA) · [工作台 · 跑步](http://127.0.0.1:8800/review#p=rangiku_fslayer_pilot&a=character&u=%E8%B7%91%E6%AD%A5) · [太刀同帧对比 GIF（含握点特写）](../../output/rangiku_fslayer_pilot_v01/Rangiku-compare.gif)

工作台左侧是女鬼剑默认装，右侧是松本乱菊。两边使用同一帧号和原版武器坐标。默认显示太刀，可切换短剑、巨剑、钝器或关闭武器。点「握点特写」同步放大手部，再点一次回到全身。按空格暂停或继续，用 ← 和 → 逐帧检查。工作台显示的帧号比 IMG 帧槽大 1。

原版武器图层已经给原版双腿留出空白。待机时，单层皮肤的宽袴中间会露出一小段刀身。勾选「宽袴分层预览」可看宽袴位于后段刀身前方的效果。此开关只改变新版待机的绘制顺序。太刀对比 GIF 采用该分层效果，先播待机 2 轮，再播跑步 4 轮，单轮共 6.2 秒。下半部分按每帧握点放大 9 倍。

以下两份独立人物 GIF 不含装备。

[像素场景 GIF](../../output/rangiku_fslayer_pilot_v01/Rangiku.gif) · [高清素底 GIF](../../output/rangiku_fslayer_pilot_v01/Rangiku-detail.gif) · [十二帧对照](../../output/rangiku_fslayer_pilot_v01/review.png) · [逐帧检查](../../output/rangiku_fslayer_pilot_v01/qa.txt)

## 造型与绘图

本次以用户上传的 [正面原图](front.png) 定造型。保留短金发、粉色披巾、黑色宽袴、白腰结、金色副官章、白足袋和木屐。根据女鬼剑动作补画侧面、两片袴腿交叠、披巾掠过后背的样子。查阅过 [动画官网角色页](https://bleach-anime.com/character/) 和[早期前后设定图索引](https://www.pinterest.com/pin/bleach-rangiku-matsumoto--57420963969172440/)，没有使用网上图片作为帧素材。用户提供角色原图，授权范围未核实。仅供本地试作。

使用内置 imagegen 绘制和调整透明动作表、手臂与场景。完整提示词见 [第一轮](prompts.json)、[补画与场景](finish_prompts.json) 和 [手臂修正](arms_prompt.txt)。文件保存在 [parts](../../output/rangiku_fslayer_pilot_v01/parts)。

| 生成文件 | 参考图顺序 | 用途 |
| --- | --- | --- |
| idle.png | front.png、idle_guide.png | 待机初稿 |
| run.png | front.png、dash_guide.png | 跑步初稿 |
| dash.png | run.png、dash_guide.png | 跑步定稿，强化前后腿遮挡 |
| stay.png | idle.png、dash.png | 待机定稿，头朝右 |
| [arms.png](../../output/rangiku_fslayer_pilot_v01/parts/arms.png) | arm-guide.png | 重画待机和跑步的后侧前臂与握拳，逐帧按原版握点定位 |
| terrace.png | 无 | 预览专用背景 |

## 帧与播放

[透明精灵目录](../../output/rangiku_fslayer_pilot_v01/native_frames) 使用 500×500 世界坐标，文件名按零起算的 IMG 帧槽。以下时序取自本地社区历史 ANI 数据 beenee_86_fantasy_b0fa6c23，未实机验证。

| 动作 | 帧槽 | 帧时长（毫秒） | 动画偏移 |
| --- | --- | --- | --- |
| [叉腰待机](../../output/ani_workbench_v01/animations/ani_05d0d28baaa8e0b321916b5a.json) | 9–12 | 800、200、300、200 | −248、−379 |
| [跑步](../../output/ani_workbench_v01/animations/ani_c0cf1d1b52fca07f4bf50245.json) | 151–158 | 每帧 100 | −248、−376 |

共 12 秒，待机 8 轮，跑步 15 轮。像素预览将游戏尺寸放大 4 倍，使用共用调色板、轮廓锐化、眼部像素定位和待机下摆定帧。素底预览直接使用高清动作稿。已核对 12 帧外框上下缘，均与原版相应帧一致。回读两个 GIF 后确认均为 120 帧、每帧 100 毫秒、无限循环。素底版左右半幅各自按原周期重复，像素一致。

[渲染脚本](render.cjs) 用独立手臂画稿和随动作摆动的宽袖补齐手与腰之间的空隙。[逐帧握点和时长](patch.json) 与 [武器及遮挡设置](workbench/character_preview.json) 由工作台读取。已比对原版和新版共 12 帧的空手、太刀、短剑、巨剑、钝器画面。装备没有画进人物精灵。仅供这两组动作的本地审核，尚未打包、安装或实机验证。场景、地影和落花仅用于展示。

## 本机复现

保留上述本地动作表和场景，安装 Node.js 依赖后可重复渲染，无需重新生图。由仓库根目录执行以下命令。

```powershell
$project = 'design/rangiku_fslayer_pilot'
$outputDir = 'output/rangiku_fslayer_pilot_v01'
npm.cmd ci --prefix $project --ignore-scripts --no-audit --no-fund
node "$project/render.cjs"
python -B scripts/workbench/open_workbench.py --no-open
node "$project/compare.cjs"
python -B "$project/verify.py" "$outputDir/Rangiku.gif" "$outputDir/Rangiku-detail.gif" "$outputDir/Rangiku-compare.gif"
```

`compare.cjs` 从本机 8800 端口读取审核台图集。导出对照 GIF 需要工作台已启动且本地原版素材可用。

