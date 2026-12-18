# 配音和音效

**只有玩家选了配音或音效才读这一页、才问相关问题。** 没有配音服务、没有密钥、没装 FFmpeg 都不影响角色制作。

## 游戏里的声音（已在本机客户端核实）

- 位置：`<游戏目录>/SoundPacks/sounds_char_<职业文件夹>[_effect|_weapon].npk`，与图片补丁同一种 NPK 容器。
- 条目路径如 `sounds/char/swordman_f/sw_1atk_01.ogg`。格式 Ogg Vorbis，44.1 kHz，单声道，约 96 kbps。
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
dnfmodel audio process <ID>                   转 44.1 kHz 单声道、去首尾静音、按原版响度匹配、编码 Ogg
dnfmodel audio process <ID> --slot ft_1punch --no-match
dnfmodel audio build <ID>                     打包成 NPK 并回读核对
dnfmodel audio list <ID>
```

**先做样品**：一两条生成、处理后请玩家在工作台工程页试听（原版和新版并排），满意再批量。同一事件有多个变体时变体都要替换，否则游戏会随机播到原版；`media map` 会列出还差哪些变体。

**编码器要真能用。** `dnfmodel doctor --for audio` 和 `audio process` 都会实际编码 0.1 秒的 44.1 kHz 单声道 Ogg Vorbis 来判断，而不是只看有没有装。顺序：环境变量 `DNFMODEL_FFMPEG`、`audio provider --ffmpeg <ffmpeg.exe>` 保存的路径、PATH 里的 ffmpeg、WinGet 的链接目录，都要带 libvorbis；都不行再试 PyAV 自带的 vorbis 编码器（只能出双声道，结果里会注明）。本机测过的 PyAV 会以“实验功能”拒绝编码，所以没有 FFmpeg 时通常是“音频编码还没就绪”。这时请玩家装 FFmpeg（PowerShell 运行 `winget install Gyan.FFmpeg`，或下载 gyan.dev 的 essentials/full 版后用 `audio provider --ffmpeg` 指过去）。缺编码器不影响角色制作，`doctor` 的退出码也不变。

## 说清楚状态

| 状态 | 含义 |
|---|---|
| 已生成 | 有音频文件，还没处理 |
| 已处理 | 格式、响度符合原版，可试听 |
| 已打包 | NPK 里路径与本机客户端一致（自定义路径另列），回读通过。进度页只有 NPK 文件还在时才算完成，未核对的自定义路径不计入 |
| 实机通过 | 玩家装进游戏听过（`ingame_verified`） |

**客户端如何让补丁音效覆盖原版尚未实机验证。** 社区语音补丁通常放进 `SoundPacks`。安装前请玩家备份，进游戏试听后再告诉你结果。mock（模拟）音频只是测试用的提示音，绝不能说成配音。
