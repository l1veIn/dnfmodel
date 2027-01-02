# 配音和音效

现成台词批量选配、特殊采样率、左右声道、多段技能及漏配复查，走[按事件制作与复查角色语音包](audio-coverage.md)。以下单条流程不能代替按事件复核。

**只有玩家选了配音或音效才读这一页、才问相关问题。** 选句子、时长、响度和声音来源的规矩见[额外内容](extra-content.md#配音)。没有配音服务、没有密钥、没装 FFmpeg 都不影响角色制作。

## 游戏里的声音（已在本机客户端核实）

- 位置：`<游戏目录>/SoundPacks/sounds_char_<职业文件夹>[_effect|_weapon].npk`，与图片补丁同一种 NPK 容器。
- 条目路径如 `sounds/char/swordman_f/sw_1atk_01.ogg`。用原版包内每条 Ogg Vorbis 的实际采样率和声道数。曾遇到 22.05 kHz 的独白和立体声的技能，同一职业也不保证一致。
- `<游戏目录>/audio.xml` 把游戏事件映射到文件（语音约 9600 条、音效约 9 万条），同一事件常有 `_01`、`_02` 多个随机变体。
- 职业文件夹：女鬼剑 `swordman_f`、女法师 `wizard`、男法师 `wizard_m`、男格斗 `fighter_m`、女枪手 `gunner_f`、女圣职 `priest_f` 等，按工程职业自动对应。

## 先给玩家看对照表

```
dnfmodel media map <ID>                          本职业的声音分四组，列出已替换和还差的变体
dnfmodel media map <ID> --group hurt --json      只看一组：voice 语音、attack_sfx 攻击音效、skill_sfx 技能音效、hurt 受击音效
dnfmodel audio catalog <ID> --category voice     按细分类别列原版条目（普攻、技能语音、受击、死亡、觉醒、Buff；技能音效、命中音效、武器）
dnfmodel audio catalog --class swordman_at --json
```

四组是按文件名和 `audio.xml` 标签推断的，不是官方分类，给玩家看时这样说：**语音**是角色喊话；**攻击音效**是武器挥动、普攻出手和打中敌人的声音；**技能音效**是技能特效声；**受击音效**是角色挨打时的叫声和受击声。对照表只列本工程职业目录里的条目；工程里别的职业或客户端里没有的路径单独列在“未核对”，不算完成。没有客户端时 `media map` 直接说明无法列出，不会猜。

## 跟玩家确认

1. 要配哪些（建议先挑 3–5 条：普攻、受击、觉醒、Buff），用原作台词还是新写。
2. 声音从哪来：
   - **玩家自己的音频文件**（推荐先问有没有）：先 `dnfmodel media probe <文件>` 看格式，再导入。
   - **玩家自己录**（不花钱、手上也没有文件时）：请玩家用手机或电脑录一句，安静的地方、离麦克风一拳远，说清楚想在什么时候喊（例如“普攻第一下”）。收到后照“玩家自己的文件”导入，工具会调成原版的音量和格式。原版一个事件常有几个随机版本（普攻 3 条），只换一条时有时还会播到原版声音，最好每个版本各录一句。
   - **ElevenLabs**（付费）：只用玩家账户里有授权的音色。**不模仿真人声音**，不克隆未授权的声优。
   - **本机或其他工具**：任意命令行工具，配置成命令模板。
3. 语言、情绪、语速。
4. 付费服务先说清用途、大约字数或次数和估计费用，玩家同意后再调用。玩家说过不用付费服务（`budget.paid=none`）时，`brief next` 把免费的来源排在前面、ElevenLabs 放在最后，不要再推荐它。

## 玩家自己的文件

```
dnfmodel media probe <文件>                                   格式、声道、时长，还需要做什么
dnfmodel audio import <ID> <文件> --slot ft_1punch            写文件名、标签或完整路径都行
dnfmodel audio import <ID> <文件> --slot sounds/char/fighter/ft_1punch.ogg
```

- WAV、MP3、Ogg、FLAC、M4A 等 PyAV 能解码的都能直接导入。读不出来的格式：有 FFmpeg 时先自动转成 WAV（原文件的副本和转换结果都保留）；没有 FFmpeg 时停下并告诉玩家两条路：在原软件里另存为 WAV/MP3，或在 PowerShell 运行 `winget install Gyan.FFmpeg`。
- 每次导入都存一份新文件（同一秒连续导入会加序号），不覆盖工程里已有的素材，也不改动玩家的原文件。

**路径先核对。** `--slot` 写文件名或标签时从本机客户端的职业音效里查；写完整路径时也要在本机 `SoundPacks` 里找到，否则拒绝。`sounds/char/<目录>/` 下的路径还要是本工程职业的目录，别的职业的路径也拒绝，提示里写明本工程是哪个职业。玩家确实要放自定义路径或改别的职业的声音，或者本机没有客户端，才加 `--custom-path`：清单里记为 `path_verified: false`，`target_problem` 写原因，**不算这个模块完成**，`audio build` 也要再加 `--custom-path` 才会打包，结果里的 `unverified_paths` 列出这些条目。不要把这种包说成“已替换原版”。

同一个文件要用到几条时把 `--slot` 写几次，例如普攻的三个随机版本：`--slot wz_atk_01 --slot wz_atk_02 --slot wz_atk_03`。

## 工作台的语音页

玩家想自己挑、自己换时，打开工作台工程页，点“语音”（地址 `/#/p/<ID>/voice`）。页面列出本职业的全部语音，可以按分类、转职、文件名和“只看已替换的组”筛选；每条能听原版、拖入或选择文件替换、听新版、还原、撤销；“一键处理并打包”相当于 `audio process` 加 `audio build`，然后显示包的位置。页面和这里的命令改的是同一份 `design/<工程>/audio/manifest.json`，可以交替使用；玩家切回窗口时页面会重新读取。

- 上传限 20 MB、120 秒，只接受本工程职业的语音路径，文件只写进这个工程。程序不写游戏目录，包由玩家自己放进 `SoundPacks`。
- “随机 3 选 1”来自客户端 `audio.xml` 的随机组，要整组都换，否则还会播到原版。“2 条，不是随机”只是编号相同（例如 `wz_ac_battlemage_01/02`），可能先后播放，不要直接用同一个文件盖过去。`media map` 的 `random` 字段是同一个判断。
- 觉醒按文件名分转职和阶段：`_ac_` 一次、`_aq2_` 二次、`_aq3_` 三次觉醒，是推断，没有在游戏里核对播放时机。普攻、受击、死亡等基础动作的语音由所有转职共用，换一条全部转职都会变，要先告诉玩家。

## 替换和撤销

同一条声音再导入或再生成就是替换，之前的版本进历史，文件都留着：

```
dnfmodel media undo <ID> ft_1punch         这一条换回上一个版本（第一次导入的撤销后就是原版声音）
dnfmodel media undo <ID> --audio           撤销最近一次音频替换
dnfmodel media revert <ID> ft_1punch       这一条恢复游戏原版声音（替换文件保留，可再 undo 回来）
dnfmodel media history <ID>                替换、恢复、撤销的记录
```

撤销或恢复后，已打包的音效包会移到 `output/<工程>/audio/old/`（不删除，导出时不再带上）；剩下的音频都处理好时自动按现在的内容重新打包，否则提示先 `audio process`。处理好的文件按声音和来源分开存放，撤销回旧版本不用重新处理。

## 配置服务（密钥不进聊天）

```
dnfmodel audio provider --set elevenlabs --voice <voice_id>
dnfmodel secret status
dnfmodel audio voices
```

请玩家**在自己的终端**运行 `dnfmodel secret set elevenlabs`（输入时不显示，存入 Windows 凭据管理器），或设置环境变量 `ELEVENLABS_API_KEY`。不要让玩家把密钥发在聊天里，也不要写进工程文件。没有密钥时调用会在发请求前停下并说明怎么设置，没有费用记录。设置 `DNFMODEL_SECRET_STORE=off` 可以只认环境变量、不读系统凭据管理器（共用电脑、测试时用）。

本机工具：`dnfmodel audio provider --set command --command "mytts --text {text} --voice {voice} --out {out}"`。`{out}` 总是以 `.wav` 结尾。这个工具要花钱时加 `--paid`，取消用 `--free`。工具找不到、超时、退出码不为 0、写出的不是能读的音频，都只给一句原因，不登记到工程。

## 费用：授权、估价、上限、记录

**收费检查是统一的。** ElevenLabs，以及用 `audio provider --paid` 标记的命令工具，在建立连接、读取密钥或启动进程之前都要过同一道检查：

- 没有 `--confirm-paid` 一律拒绝。
- 需求记录里 `budget.paid` 是 `none`（“不用付费服务”）时，即使加了 `--confirm-paid` 也拒绝。玩家亲口改主意后才运行 `dnfmodel brief set <ID> budget.paid=ask`，不要替玩家改。
- **估价**：调用时给 `--estimate-usd <美元>`；或者让玩家按服务商当前价格存一个单价，以后自动估算：`dnfmodel media price audio elevenlabs --usd-per-1k-chars <美元>`（也有 `--usd-per-call`、`--usd-per-second`）。本工具不内置任何价格。
- `budget.paid=cap` 时，本次估算加上 `costs.jsonl` 里已记录的估算超过 `budget.cap_usd` 就在调用前拒绝。设了上限却既没给估算也没存单价，同样拒绝；确实无法估价、玩家明确同意这一次不估价时才加 `--confirm-no-estimate`，结果里注明未核对上限。
- 每次付费调用都记一行（成功或失败、尝试次数、估算和估算依据）。`dnfmodel media costs <ID>` 给玩家看合计；失败的调用单独列出，不计入合计，是否收费以服务商账单为准。

```
dnfmodel audio generate <ID> --slot ft_1punch --text "台词" --provider elevenlabs --voice <voice_id> --confirm-paid --estimate-usd 0.02
dnfmodel media price audio elevenlabs --usd-per-1k-chars 0.3
dnfmodel media costs <ID>
```

**失败和重试。** 每次请求有超时；超时、连接中断、429（太频繁）和 5xx 会按设置有限次重试（默认 2 次，间隔翻倍，服务给了 Retry-After 就按它等）；400/401/402/403/404/422 不重试，直接说原因（密钥无效、额度不足、音色未授权等）。服务返回的不是音频（空内容、JSON 报错）算失败，不会存成文件。最后的提示会说尝试了几次、没有生成文件、工程没有改动。错误内容里如果带出密钥会被遮掉。

```
dnfmodel media net audio --retries 2 --timeout 120 --backoff 2
```

以上由离线替身测试验证（本机假服务、计数命令、可控失败的替身），没有调用过真实付费服务，也没有用过真实密钥。

## 制作

```
dnfmodel audio generate <ID> --slot ft_1punch --text "金属刀刃划破空气" --mode sfx --seconds 1.2 --provider mock
dnfmodel audio process <ID>                   去首尾静音、按原版响度及每条原声格式编码 Ogg
dnfmodel audio process <ID> --slot ft_1punch --no-match
dnfmodel audio build <ID>                     打包成 NPK 并回读核对
dnfmodel audio list <ID>
```

**先做样品**：一两条生成、处理后请玩家在工作台工程页试听（原版和新版并排），满意再批量。同一事件有多个变体时变体都要替换，否则游戏会随机播到原版；`media map` 会列出还差哪些变体。

**先试编码，再核对目标。** `dnfmodel doctor --for audio` 和 `audio process` 用 0.1 秒的测试声检查编码器。44.1 kHz 单声道只用于分析和试编码。即使带 `--no-match` 关闭响度匹配，正式输出仍读取每个原槽的格式，双声道按原声相对电平分配。处理结果的 `target_format_verified=false` 表示没有可核对的原声格式，不能据此声称游戏兼容。批量语音、延迟和多段技能优先走 [audio batch](audio-coverage.md)。

先查 `DNFMODEL_FFMPEG`、`audio provider --ffmpeg <ffmpeg.exe>` 保存的路径、PATH 和 WinGet 链接目录。优先用带 libvorbis 的 FFmpeg。PyAV 自带编码器只能编码部分声道组合，无法保留目标格式时会停止。它和批量制作的 numpy、scipy、soundfile、soxr 是不同依赖，分开在实际使用的 Python 解释器里验证。已有合适环境时直接复用，无需安装到用户的全局 Python。

## 说清楚状态

| 状态 | 含义 |
|---|---|
| 已生成 | 有音频文件，还没处理 |
| 已处理 | 格式、响度符合原版，可试听 |
| 已打包 | NPK 里路径与本机客户端一致（自定义路径另列），回读通过。进度页只有 NPK 文件还在时才算完成，未核对的自定义路径不计入 |
| 实机通过 | 玩家装进游戏听过（`ingame_verified`） |

**补丁包怎么盖过原版。** 用户 2026-12-23 实机确认：新增独立文件名的包（内部路径与原版相同）放入 `SoundPacks`，女法师普攻 `wz_atk_01~03` 被替换成功。其他职业和类别未测，不要说成都验证过。请玩家退出游戏后自己复制进去，不覆盖原文件，拿走就恢复原版；进游戏试听后把结果告诉你。mock（模拟）音频只是测试用的提示音，绝不能说成配音。
