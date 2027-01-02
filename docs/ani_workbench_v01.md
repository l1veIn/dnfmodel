# 三职业 ANI 技能工作台

目标：在本地补丁工作台中浏览女枪手、女鬼剑、女法师的 ANI 动画、技能资源及可追踪的召唤物动作，以同一时钟、坐标原点对比官方和对应角色补丁。入口为 `/ani`，项目页和主导航均提供链接。

## 当前交付与覆盖

2026-11-11，本地 ANI 技能台已接入 **36,716 段 ANI、683 项真实登记技能、4,800 组场景**。使用历史社区 PVF 的声明数据，不宣称覆盖现代国服全部技能、全部原生引擎行为或所有新素材。角色可检索源登记的各转职技能，不限于女机械一类。

| 角色 | ANI总数 | 本体动作 | 特效 | 召唤物/对象动作 | 可完整解析且非空 | 登记技能 | 已证注册绑定 | 仅导航候选 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude · 女枪手 `gunner_at` | 6,857 | 180 | 5,995 | 682 | 6,852 | 197 | 17 | 69 |
| 龙娘 · 女鬼剑 `swordman_at` | 17,928 | 779 | 15,353 | 1,796 | 17,913 | 237 | 78 | 45 |
| 鲸鱼 · 女法师 `mage` | 11,931 | 1,844 | 9,229 | 858 | 11,899 | 249 | 21 | 85 |
| 合计 | 36,716 | 2,803 | 30,577 | 3,336 | 36,664 | 683 | 116 | 199 |

“可完整解析且非空”只指文件解析，不等于现代素材都能命中或完整游戏效果已还原。683项均来自实际职业LST登记，再读取对应SKL的中文名、技能ID、skill class和growtype；未确认动画关联的记录不会消失。116项注册绑定要求职业匹配、`pushState`第五参数为实际登记的非负技能ID、注册脚本的动作索引可闭合至CHR零起算的`[etc motion]`或实际draw-only创建引用；状态ID不冒作技能ID，`-1`、动态表达式和越界索引不猜。条件分支保留为可选动作，标记`registered-state`、`partial-timeline`，不把几段资源强行串成完整技能。

另199项只提供同名资源导航候选，明确标注没有证实技能绑定，不计入116项。剩余登记继续显示未还原。4,800组场景包括4,031份同名ALS组合、571组CHR/MOB/OBJ动作列表、116组已登记NUT动作列表，以及82组只按名称组织的阶段资源集；阶段资源集不冒称自动游戏场景。

## 播放规则

播放时间步来自 ANI，保留重复 IMG 帧号、每帧毫秒 DELAY、IMAGE POS、缩放、旋转、颜色、翻转、混合及循环信息。IMG 使用其自己的索引和偏移；原版、补丁共享视野，不逐帧居中或用 IMG 顺序推断动画。浮点缩放/旋转从原始二进制偏移精确读取，避免上游显示文本只保留两位小数；二进制缩放`1=1倍`，负值保留镜像，旋转为弧度。默认人物模板解析`%04d -> 0000`，按已有Avatar Studio `as_layer.z`默认服装及实际默认武器层序合成。这是已知穿戴合成，不代表全部武器动画已经独立分类或游戏内所有动态遮挡已验证。

配套的同名 `.ani.als` 提供子动画声明与加入/移除事件。父动画帧号转换为触发时间，子动画从加入时刻运行自己的时钟；同一 ANI 的不同命名实例单独播放。只有显式时序和图层证据才成为自动组合；名称相似的起手/循环/收尾保留为阶段资源集。

播放器按声明做位置、缩放、弧度旋转和RGBA线性插值，RGB与alpha真实相乘，翻转标记可与负缩放叠加；`LINEARDODGE`使用加色。0毫秒帧保留供手动步进，重复IMG仍保留独立时间步。两来源采用同一播放时钟和整段共同bounds，不因当前帧大小变化自动缩放。

普通`add/remove`保留原图层号；`none effect add`作为真实加入事件处理，并明确不继承父附加效果，子动画使用自身颜色/混合。目录共保留21,556个ALS事件，其中12,147个为`none effect add`。157个负帧号或超出父帧范围的事件保留原文，但标`supported:false`、`timeMs:null`并禁用，避免误当0时刻触发。尚未确认的ALS标签、子资源缺失、复杂有限/嵌套循环等继续显示诊断，不能将忽略的字段写成正常复刻。

角色类标识为 `gunner_at`、`swordman_at`、`mage`，补丁对应 `claude`、`dragon`、`whale`。技能登记来自源 PVF 的 LST/SKL，不能确认动画关联的技能仍显示为未还原。男女共享目录、对象所属未确定、未知视觉标签、缺失的现代素材均保留诊断。

召唤物/对象入口按实际MOB或多动作OBJ的owner文件组织待机、移动、攻击、受击等动作。RX-78有`monster/gunner/robot/rx78.mob`动作引用；拦截机工厂有`sparrowfactory.obj`的8条`[etc motion]`。这些文件与动作关系可核实，但共享枪手目录不自动变成女机械独占；独立被动对象也不全等于召唤生物，未闭合的技能归属继续标候选。

后端优先读取对应已安装的完整人物补丁包；没有可用安装包时使用最新正式完整本地构建。补丁没有覆盖的IMG回退官方，并返回`patched:false/fallback:true`。只允许目录实际引用的路径和有效帧号，不悄悄截到最近的索引。默认模板、官方/项目来源、共享和回退状态随预览保留诊断；可选OpenCC用于简体显示与搜索，同时保留源名称和编码。

## 数据与边界

目录及规范化动画写入 `output/ani_workbench_v01/`，`catalog.json`只放摘要，`animations/<id>.json`逐条懒载。ID包含来源、角色和规范化路径，共享动画跨角色不会互相覆盖。`binding_evidence.json`保留技能登记、注册脚本、源码行号、CHR索引与条件分支；`dependencies.json`保留对象引用链。目录/API分页，不一次解码全库PNG。浏览器跨选择动画缓存限64项/16MiB估算权重，几何表限64项/12MiB；图像限96项/16×1024²像素（约64MiB RGBA），tint限48项/8×1024²像素（约32MiB RGBA），图像错误128条。v02核查更正了此前将像素权重误标为字节的说明；浏览器对象与GPU额外开销另计。当前图的完整元数据单独持有，切换后释放，旧选择的请求取消并禁止回填。后端PNG缓存限128项/24MiB，NPK读取缓存限4项/64MiB。

本次全量来源为[“86幻境”社区PVF](https://been.ee/p/0-0-0-76/)，文件592,060,501字节、版本字段66282、目录1,023,733条，SHA-256为`b0fa6c23f771824c755785534e4ed623b0fd9279afe6f35ba09445c5d6a370bc`。它不是官方原始或现代国服基线；页面版本陈述与直链修改时间不一致，原始来源/下载信息随样本保存于`output/research/pvf_samples/beenee_86_fantasy_2026-11-11/provenance.json`。输入只读，不替换当前游戏PVF。

先前llnut样本343,377条目录、15份女枪手ANI与8个当前IMG匹配记录继续保留为早期探针，见[PVF调查](pvf_workbench_assessment_2026-11-11.md)。它不与本轮全量来源混为一份，也不回写旧审核记录。本机现代国服PVF由公开TS后端试开时仍报`Invalid PVF GUID length:1551569989`，本轮没有把这一失败写成读取成功。

ANI/ALS 的声明播放与完整技能运行不是同一层。按键保持、攻速、角色位移、目标位置、创建条件、召唤物 AI 和引擎内置状态仍需要相应脚本或运行证据。界面分别显示资源播放和已确认组合，不把缺失行为用任意坐标补齐。

当前仍诊断的具体项包括`create draw only object`等未知视觉标签、有限或嵌套的`loopRepeatRaw`、普通ADD遇到非中性父附加效果的继承细节、非零loopStart跨周期的子实例保留规则，以及默认武器在游戏中的动态遮挡。不能因为ANI本体可读就把这些运行规则当成已验证。

参考实现为固定提交 `277ff5c2b188d7a265c51a716766f86a5bead3f7` 的公开 PVF TypeScript 只读后端；格式说明参考 [ANI 标签](https://github.com/heihuo000/DNF-PVF-file-Reference/blob/main/ANI文件知识库/标签参考.md)及[附带原始 ALS 注释样例](https://github.com/heihuo000/DNF-PVF-file-Reference/blob/main/参考资料/sample(官方注释)/sample.ani.als)。本仓库不依赖该项目的未公开 native 后端。

## 实现与验证

实现入口：数据构建`scripts/build_ani_workbench_catalog.cjs`，全量数据检查`scripts/ani_catalog_validate.py`；后端`scripts/workbench/ani.py`，前端`ani.html/ani.js/ani_player.js/ani.css`。本轮只读历史PVF和官方资源，不重新画人物、不改现有生产帧、不修改游戏PVF或NPK。

已完成的验证：

- 前端播放器23项断言通过（含长时间浏览的缓存压力、超大单项和阶段场景错配），后端10项断言通过，分别见`validation/test_ani_player.cjs`、`validation/test_ani_workbench.py`。
- 全量数据校验通过：36,716份动画、423,893个时间步；ID唯一、角色一致、所有技能/场景/ALS子引用存在、变换值为有效数值；157个越界事件已明确禁用。报告为`output/ani_workbench_v01/validation.json`，绑定当前目录和构建器SHA。
- 后端另做43项HTTP检查：1,126个默认avatar帧的bounds无裁切；三人物已装补丁实际payload的可见RGBA/alpha一致；RX/工厂与三个映射技能的ALS父/子资源可读取。独立记录为`output/validation/ani_workbench_v01/independent_backend_review.json`。

真实浏览器已完成三职业技能画面、简体技能搜索、ALS活动子层、滑铲播放到结束与前后逐帧、并排/叠加模式、默认武器开关、工厂出现动作、RX移动动作及快速角色切换检查。最后修复了技能阶段切换保留旧ALS上下文的问题：起手/循环/收尾现在分别使用自身ALS，错误上下文的深链也会归一化。最终页面控制台error为0，1280×720下双画布并排且互不遮挡。缺失的现代素材仍显示警告，例如等离子及疾影斩的部分旧版效果引用；没有把只显示可用子层写成完整技能复刻。

正式服务已重启并保持运行于`http://127.0.0.1:8800/ani`，独立8801预览已停止；只停止了确认属于本项目的旧主服务，没有启停游戏。记录为`output/validation/ani_workbench_v01/browser_qa.json`、`production_http_smoke.json`，截图为`ani_workbench_comparison.jpg`。游戏PVF与4个已装项目NPK的SHA、大小、mtime均与基线一致，见`protected_game_final.json`。这些是播放器、数据、本地HTTP和浏览器技术验证，不是用户审美或游戏实机认可。

可直接复核的真实登记技能：

- [女枪手232 · 等离子起手与ALS](http://127.0.0.1:8800/ani?role=gunner_at&skill=skill_8d3c58f26c12d6c6984f4ecb&scene=als_67535aa4fd5d3b005f00eedb&id=ani_b031c483fe5cb8dfa931e34e)
- [女鬼剑145 · 疾影斩与ALS](http://127.0.0.1:8800/ani?role=swordman_at&skill=skill_55fdede2e27e45054314a418&scene=als_0f48e656dd6c430bbb466b01&id=ani_aee59989970fef26803146b9)
- [女法师249 · 元素之幕射出与ALS](http://127.0.0.1:8800/ani?role=mage&skill=skill_f579bd20f13394c0bab054d2&scene=als_387e328cdc4a7f353770cac9&id=ani_d101ce9d1694c5f9e367a511)
- [拦截机工厂OBJ动作组](http://127.0.0.1:8800/ani?role=gunner_at&scene=scene_8513bf4ee7cb4971a69099f8&id=ani_69bbeadc2b30e89f877ac308)
- [RX-78 MOB动作组](http://127.0.0.1:8800/ani?role=gunner_at&scene=scene_89aed655a0e1d41a84702b35&id=ani_079ebd953d937ac5a523acf1)
