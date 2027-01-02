# 多角色并发录制与逐段挑帧

适用新工艺整身、多角色、同一人物不同衣装、多个转职的变装段。以下命令由制作方执行。按当前用户明确授权推进，只有选角或估算时只读已有资料。离线检查不需要云端账号，不能用往期授权给新一期上传或付费。

## 分工与放行

- 协调者维护唯一角色表、预算和正式版本。每款一个不重复的工程名，记录角色、职业、共享骨架、具体转职、参考授权、签收图散列、版本、关键特征、已通过的试录和本期委托范围。用表内明确版本，禁按姓名、目录排序、修改时间或进程环境猜选。发单前核工程内职业、段号、格位和备料。换骨架或外观要换工程号。
- 每人先过 [录前检查](capture-preflight.md)。选走路和一段能暴露问题的动作，核控片全部停姿、侧背方向、转体与末势，按本期授权由玩家或受托者连播复看。每个角色单独放行。首个拼法未通过时只冻结相关方案。
- 多个子代理并行，明确每人可写的角色、段或审核项。可用三个复核人时先各自领不同的 `timing`，收到首个通过段就分流到 `gear` 与 `identity`。一个人临时卡住，其他人继续领已就绪段。高风险段换人交叉复看。子代理不改订单、公共台账、他人目录、录制种子和正式包。只由协调者选用、合并和发布。
- 启动前确立同一个整期专用绝对目录 `$pool`。本期所有 Leadde 批次、云卡占用票、收件、挑帧均在这个目录里。不同主题独立建池，禁止同时用多个池绕开同一账户的并发和预算。多个主题要共享账户时由同一个协调者扣除其他实际占用。续做必须接原池。

## 让云端、单卡和 CPU 同时工作

1. 云端使用本机已安装的 `$leadde-video`，读其 `references/production.md`。先用 `batch.py summary --pool` 对账，逐段排除已录、占用、在途、已拆待审、已通过和仅参考。批次放在池的直接子目录。试一组只备一组。常规同人同一版优先三栏，宽动作按实测可改两栏，通过审批的正背参考可拼。跨角色交错发不同单，单条不混定妆。余段和风险段按实际边距、动作和回片质量分流。
2. 上传查价需当期素材及用途许可，生成需当期支付范围和预算。按该技能 `batch.py pool` 一次接多批，单个调度进程滚动补空位。按实际可用额度和服务状态调整在途窗口。没有额度证据时先一单，通过后只用已授权且确有需要的订单逐步增加并观察吞吐，按回片目录和 timeline 分开计提交、受理、状态观测、回片及每分钟可用动作段，遇限流停新增，优先回收原编号。历史在途峰值、代理数和服务同时运行数分开记。
3. 另一进程用 `dnfmodel capture record` 带同一 `--pool`，一块 GPU 一次一段，优先最长和已知难段。云卡共用工程名与两位段号的占用票。不要在混排时另跑全量录制或手删占用。换文案、背面、取景、控片或定妆时重新签名。试录、待审与合格段保持原样。
4. 提交前即可另启下方 CPU 收件命令。云端每回一片写 `批次/回片/单号.json`，单卡完成后写 `slots` 的 received 回执。备料与回执含本机路径，仅供内部。收件端只读，独立拆片、并行出图，单栏出错不影响其他栏。监听秒数是本轮观察时长，续跑同一命令可恢复。所有云端和本地任务结束后再扫一次并对账。检查异常与待审数，不能把收件进程结束当全期结束。

~~~powershell
dnfmodel picks scan --pool $pool --toolkit $kit --workers 3 --watch 600 --json
dnfmodel picks status --pool $pool --json
dnfmodel picks board --pool $pool --json
~~~

`$kit` 为已核实的新工艺工具包根目录。默认从已安装的 leadde-video 调用拆栏，可用 `--splitter` 指定可信的 triples.py。缺分栏能力就只处理本机回执。board 按当前记录生成可搜索的本机审核页，复核后重跑刷新。候选页只给制作组，不能作为正式版上传。CPU 线程数和云端在途窗口独立，按内存、解码吞吐和显卡负载调整。已入库的建议按原片、控片、任务和图版散列验证后复用。`--retry` 只复算未成功的离线候选。三种特例按 Leadde 技能分流。正式动作结束后才出现空白，核末势后用 triples.py split --tail。整幅原片放得下但三倍预裁窗口太小，用 --fixed。双栏或三栏的鞋尖越过名义分隔线时，先按 recover-lanes.md 查整条都空的竖带，只有可分离的才指定新分界。固定窗口重取后用 --use-split 指定新检查目录并加 --retry，按原片和清单摘要匹配。旧 held.json 只留作故障历史，当前以 status 和 error 为准。返回 2 时看 errors 和 held，检查原片与当前任务，禁止为消红批量重录。

## 子代理领取、复核与交接

`$agent` 是稳定的复核人编号。领取返回 `id`、`claim` 和 `proposal`，每个领取号只用一次。领取失败看 status，避免空转。要复看某段可加 `--id $id`。从每次领取结果分别读取 id 和 claim。需要指定相同段就显式传 --id，不能拿上一次的编号猜下一段。相同的 --role、--agent、--id 可找回中断的领取号。只给自己独立目录写证据。原代理中断时从该工序的 `status` 确认归属，核实已经停工再交还，勿按时间强抢。

~~~powershell
dnfmodel picks claim --pool $pool --role timing --agent $agent --json
dnfmodel picks submit --pool $pool --agent $agent --claim $claim --result ok --note $observation --proof $timingBoard --json
dnfmodel picks claim --pool $pool --role gear --id $id --agent $gearAgent --json
dnfmodel picks gear --pool $pool --id $id --toolkit $kit --python $kitPython --json
dnfmodel picks claim --pool $pool --role identity --id $id --agent $identityAgent --json
dnfmodel picks identity --pool $pool --id $id --json
dnfmodel picks submit --pool $pool --agent $gearAgent --claim $gearClaim --result ok --note $gearNote --proof $gearJson --json
dnfmodel picks submit --pool $pool --agent $identityAgent --claim $identityClaim --result ok --note $identityNote --proof $identityJson --json
dnfmodel picks handoff --pool $pool --id $id --json
~~~

- **timing**。读建议文件和同目录 timing.png。每行从左至右为原版控片、时窗中点、建议时点和最多三个备选，格号与视频时点都从 0 计。只取 `spans[first:first+n]` 的正式格，允许从预热、后续同一循环寻找正确姿势。遮挡、颜色、发型和握点须另查。查抬脚、反手、起跳、峰值、接地、收招及末首。选其他时点要在提交时传 `--times 23,34,…` 全段绝对时点，同来源严格递增。外部跨片或重绘单列来源和格位，不能伪称原片连续。
- **gear**。择时通过后，按当前时点单独复算工具包候选，传有 PyAV、NumPy、SciPy、Pillow、scikit-learn 的工具包解释器。只处理可信的本机工具包及原版缓存。每格每种武器并排看原版、空手、无前景和 FRONT，放大核对所有握点。含沿用格，必须按资源实际顺序看。输出 gear.json 和对应图，作为 `--proof`。每次用新目录，不改工程。此处为候选，最终 EL.1 调色、实际前景和复装仍要重看。变装的异形画布、原图层时轴和独立兵器走 [复核要点](lane-review.md)，不强套常规 500 方。
- **identity**。按已选时点看原片、正背面与邻格连播。用 identity 生成前格、相邻时点、选中帧和后格的原片对照，打开 identity.png 审看，提交本段 identity.json。检查脸、头发、衣摆、配饰、肢体数、同框人数、遮挡与脚底。装备和外观两人分别用各自的领取号执行相同 `submit` 命令。记录看到的对象与问题，不能复制一套结论批量通过。
- **异常处理**。交还未做完的单项用 `submit --result release --note ...`。需重选用 `recut`，待没有人在处理时 `picks reopen --pool $pool --id $id --note ...`，旧复核进历史，重新选时后重看装备与外观。先核原始整幅和可恢复的窗口，再核相邻时点和第二轮循环。确认原片真缺动作才提交 `rerecord`，协调者用 `picks transfer --pool $pool --id $id --proof $evidence --note $reason` 仅归档这一段的已收票，再用新种子重录。held 的技术故障要先排查，不能直接当成缺动作。订单不明或在途不可移交。
- **入库**。三项复核通过才导出 handoff。它只读出签收时点与依据，不自动选用。按 `slot` 合入原工具包真实时间轴。先择时，再核整身位移，最后按新坐标追溯原片取色。合成前按散列核对手中时点、帧和版本。交付前对成品做全武器连播、[语音及发布回读](release-check.md)。逐人记录实际耗时、采用、重取、返录和花费，保持原片、选帧、证据与成品可追溯。
