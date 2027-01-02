# 女格斗家改 Gemini v01

Gemini 是用户提供的紫发猫娘形象。此项目把女格斗家主骨架与四转职相关人物演出、界面立绘和部分技能光效替换为同一角色，交付状态为本地审核候选；未安装、未启动游戏、未实机验证。

人物动作使用 136 帧主骨架，17 张主动作表和 2 张局部修复表，共 19 张；36 个分段在审核台归为 26 组动作。待机 0–3、战斗待机 4–8、走路 9–16、奔跑 17–24 先按当前官方脸部贴图测量真实位移，再在最终游戏尺寸锁定同一脸部及躯干区域。休闲待机整双靴子固定；战斗待机固定脚底接触区，保留原版膝踝和呼吸运动。其余停留动作另按当前官方源逐组审计静止区域。各组实际像素指标与最终源文件 SHA 见 `output/gemini_fighter_v01/stability/stability_report.json` 和 `output/gemini_fighter_v01/hold_stability/`。稳定区域的相等校验不代表完整动作已经通过用户审美或实机验收。

参考图的猫耳、双发髻、呆毛、长发与粉紫发梢、异色瞳、星形发饰、露肩露腰上衣、宽袖、短裙、长后摆、臀后蓬松猫尾与白靴均保留。细链、细金线、星饰内部和密集褶皱合并为小尺寸可读色块，没有主动去掉或缩小标志性大轮廓。

## 交付范围

| 内容 | 制作方式 |
|---|---|
| 136 帧人物与全部主骨架时装覆盖 | 原版姿势动作表重绘，统一调色，最终尺寸稳定区处理 |
| 四转职 buff 动画 | 独立主视觉、真实三态眨眼、根部固定衣发微动、中央展开竖带、Gemini 四角星与 Google 四色光轨 |
| 四组三觉切入 | 连续视频生成后按官方帧数采样；柔道重复变体与 lexy/lucy 补图一并覆盖 |
| 四组二觉切入 | 四种独立构图关键立绘与官方遮罩 |
| 一觉特写 | 女格斗家九条专属路径；不覆盖蓝拳等含 infighter 字样的其他职业 |
| 204 帧技能人物 | 散打、气功、柔道、街霸四套 awakebody，按原版姿势重绘 |
| 创建角色与四冒险团头像 | Gemini 角色立绘及近景头像 |
| 转职、二觉、PK 共享立绘 | 基于现有三角色共享包保留其他人物，只修改女格斗家对应帧 |
| 部分技能光效 | 气功波 4 条、念气罩 2 条、念花 4 条、极强下段踢 5 条、螺旋彗星落 3 条、毒雾 4 条发光层映射为紫色，共 22 条 IMG |

最终精确 IMG 数量、包体积、SHA 和回读验证以 `output/gemini_fighter_v01/release_manifest.json` 为准。它只在全部人物帧、附加人物帧和视频覆盖包完成后生成，不能把中间 `partial` 包视为成品。

## 审核入口

- [Gemini 项目](http://127.0.0.1:8800/#/p/gemini)
- [逐帧人物与附加资源审核](http://127.0.0.1:8800/review#p=gemini_fighter)
- [buff 动画](http://127.0.0.1:8800/#/p/gemini/buff/portrait)
- [共享界面对应帧原版与新版对照](http://127.0.0.1:8800/output/gemini_fighter_v01/release_shared/preview/index.html)

基础动作优先看待机、战斗待机、走路、奔跑，继而检查所有拳踢、跳跃、倒地、投掷和技能动作。切入视频需连续播放；静态帧板不能证明运动连续。工作台的“原版”来自当前官方资源，动作播放时序仍是工程预览，不能等同现代国服 ANI 运行。

## 包文件与共享界面

`output/gemini_fighter_v01/A_Gemini_FFighter_v01.NPK` 是本项目人物、技能人物、切入、独立立绘与技能光效主包。它排除现有共享界面的全部路径，避免与共享包竞争同一 IMG。

`output/gemini_fighter_v01/release_shared/A_AI_InterfacePortraits_v02.NPK` 是完整共享界面替换候选。它继承当前共享 v01 的全部条目，除四张共享 IMG 里女格斗家对应帧外，其他条目逐字节保留；四张 IMG 的其他人物像素、几何、link 和压缩图块单独验证。审核期间 v01 继续关联已安装的三个项目，v02 仅作为 Gemini 的本地附加包候选；这项登记不代表安装。

最终 `output/gemini_fighter_v01.zip` 包含两份 NPK、四转职 buff 文件、说明与验证清单。审核后再执行安装：先退出游戏；主 NPK 放入 `ImagePacks2`；共享 v02 替换旧共享 v01，不能同时放两版；覆盖四个官方 buff 视频前必须先备份。当前包不包含自动覆盖游戏文件的脚本。

回退时退出游戏，移走 Gemini 主 NPK，将共享 v02 移走并恢复现有 v01，再把四个 buff 文件恢复安装前备份。其他三个人物 NPK 无需更改。

## 验证与实际限制

最终合包回读包括：包内路径无重复；所有源 IMG 字节与覆盖包一致；人物 136 帧 alpha 与可见 RGBA 和最终 native PNG 完全相同；其他骨架仍留官方；共享包非目标人物不变；ZIP 内每个文件的 SHA 与源文件相同。

女格斗的皮肤包全部是 136 帧，不能据此推断其他时装也只有一种骨架。本项目额外排除 87 条其他帧数的时装 IMG：161 帧 78 条、144 帧 5 条、201 帧 2 条、137 帧 2 条，均保留官方外观。最终主包逐条确认不含这些路径，剔除清单记录在角色基底审计和最终 manifest；39 条皮肤路径仍完整使用 Gemini 的 136 帧主骨架。

本项目保留官方独立武器，武器与人物的实际遮挡需实机确认。没有 `at` 前缀不能证明发光层仅女格斗使用，少量光效可能影响男格斗。三觉遵守官方帧矩形，个别画面最外侧发梢与能量边缘会在原矩形之外；主角色脸和手保留，具体边界比例见视频覆盖 manifest。原游戏的时序、混合方式与演出位置未修改，离线预览不能代替最终实机测试。

四段 1080p 三觉视频回执各 $1.56，共 **$6.24**。人物与立绘使用内置生图工具，未调用 65535 图片接口；内置工具的额度不计入该外部账户的扣费数字。全部提示词和原始生成源保存在项目输出目录。

形象为民间二创，原作者与授权未核实；Google/Gemini 元素仅个人自用，不发布、不商用。

## 可重现命令

初次生产用 `scripts/normalize_gemini_sheets.py` 按实际行隙把内置生成的原始动作表重排进等格布局，原件保存在 `parts/original_builtin_sheets/`；它只平移已有画格并对整表统一缩放，不补绘缺失像素。`scripts/size_gemini_actions.py` 仅在尚未应用比例校正的 fresh native 结果上测量跨表面积并记录目标，不能在已校正的成品上反复计算。当前比例已保存为 `design/gemini_fighter/clip_scales.json`，常规重建直接使用这份记录。

```powershell
$geminiPy = 'D:/VideoStudio/comfyUI/install/ComfyUI/ComfyUI/.venv/Scripts/python.exe'
& $geminiPy .claude/skills/dnf-character-patch/scripts/patch.py gemini_fighter sheets-cut
& $geminiPy .claude/skills/dnf-character-patch/scripts/patch.py gemini_fighter final
& $geminiPy scripts/build_gemini_repair_scales.py --apply --refresh-baseline
& $geminiPy scripts/build_gemini_stability.py --apply --refresh-baseline
& $geminiPy scripts/build_gemini_holds.py --apply --refresh-baseline
& $geminiPy scripts/build_gemini_release.py --build-base
& $geminiPy scripts/build_gemini_release.py
& $geminiPy scripts/build_gemini_release.py --http-check
```

`--build-base` 前必须已完成所有动作的 `final`。再次运行 `final` 会覆盖稳定区修复，必须重新执行稳定阶段再重建候选。

## 体积与理论解码量

人物完整 NPK：121,873,855 字节（116.23 MiB）；共享界面 v02：245,644,683 字节（234.27 MiB）。最终 ZIP：341,498,855 字节（325.68 MiB）。

所有切入 IMG 中非 link 帧的 `Σ width × height × 4` 为：

| 范围 | RGBA8 理论总量 |
|---|---:|
| 四套二觉 | 66,102,928 字节（63.04 MiB） |
| 三觉与柔道变体/补图 | 230,149,560 字节（219.49 MiB） |
| 全路径合计 | 296,252,488 字节（282.53 MiB） |

若只按独立 IMG payload 去重计数，合计 268,083,688 字节（255.66 MiB）。这些是逐帧图像全部以 RGBA8 同时展开的理论量，**不是实测游戏峰值内存**；游戏可能分批读取、共享、释放或上传资源。每张 IMG 的明细保存在 release_manifest.json。
