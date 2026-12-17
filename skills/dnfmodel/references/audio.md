# 配音和音效

**只有玩家选了配音或音效才读这一页、才问相关问题。**

## 游戏里的声音（已在本机客户端核实）

- 位置：`<游戏目录>/SoundPacks/sounds_char_<职业文件夹>[_effect|_weapon].npk`，与图片补丁同一种 NPK 容器。
- 条目路径如 `sounds/char/swordman_f/sw_1atk_01.ogg`。格式 Ogg Vorbis，44.1 kHz，单声道，约 96 kbps。
- `<游戏目录>/audio.xml` 把游戏事件映射到文件（语音约 9600 条、音效约 9 万条），同一事件常有 `_01`、`_02` 多个随机变体。
- 职业文件夹：女鬼剑 `swordman_f`、女法师 `wizard`、男法师 `wizard_m`、男格斗 `fighter_m`、女枪手 `gunner_f`、女圣职 `priest_f` 等。`dnfmodel audio catalog` 会自动对应。

```
dnfmodel audio catalog --class swordman_at           按类别列出原版条目
dnfmodel audio catalog <ID> --category voice --json  当前工程职业的语音条目
```

类别：普通攻击、技能语音、受击、死亡、觉醒、Buff（以上为语音），技能音效、命中音效、武器挥动与命中（以上为音效）。

## 跟玩家确认

1. 要配哪些（建议先挑 3–5 条：普攻、受击、觉醒、Buff），用原作台词还是新写。
2. 声音从哪来：
   - **玩家自己的音频文件**（推荐先问有没有）：`dnfmodel audio import <ID> 文件 --slot <官方路径或文件名>`
   - **ElevenLabs**（付费）：只用玩家账户里有授权的音色。**不模仿真人声音**，不克隆未授权的声优。
   - **本机或其他工具**：任意命令行工具，配置成命令模板。
3. 语言、情绪、语速。
4. 付费服务先说清用途和大约字数或次数，玩家同意后再调用。

**收费检查是统一的。** ElevenLabs，以及用 `audio provider --paid` 标记的命令工具，在建立连接、读取密钥或启动进程之前都要过同一道检查：

- 没有 `--confirm-paid` 一律拒绝。
- 需求记录里 `budget.paid` 是 `none`（“不用付费服务”）时，即使加了 `--confirm-paid` 也拒绝。玩家亲口改主意后才运行 `dnfmodel brief set <ID> budget.paid=ask`，不要替玩家改。
- `budget.paid=cap` 时，`--estimate-usd <美元>` 会和 `design/<ID>/costs.jsonl` 里已记录的估算相加，超过 `budget.cap_usd` 就拒绝。设了上限却不给估算也在调用前拒绝：先按服务商价格估算（如字符数×单价）告诉玩家。确实无法估价、玩家明确同意这一次不估价时才加 `--confirm-no-estimate`，结果里注明未核对上限。
- 估算只是记录，实际以服务商账单为准。

以上由离线替身测试验证（本机假服务和计数命令），没有调用过真实付费服务。

## 配置服务（密钥不进聊天）

```
dnfmodel audio provider --set elevenlabs --voice <voice_id>
dnfmodel secret status
```

请玩家**在自己的终端**运行 `dnfmodel secret set elevenlabs`（输入时不显示，存入 Windows 凭据管理器），或设置环境变量 `ELEVENLABS_API_KEY`。不要让玩家把密钥发在聊天里，也不要写进工程文件。`dnfmodel audio voices` 列出账户里可用的音色。

本机工具：`dnfmodel audio provider --set command --command "mytts --text {text} --voice {voice} --out {out}"`。`{out}` 总是以 `.wav` 结尾，ffmpeg 一类按扩展名选格式的工具可以直接用。这个工具要花钱时加 `--paid`，取消用 `--free`。

## 制作

```
dnfmodel audio generate <ID> --slot sounds/char/swordman_f/sw_1atk_01.ogg --text "台词" [--provider elevenlabs --confirm-paid]
dnfmodel audio generate <ID> --slot ... --text "金属刀刃划破空气" --mode sfx --seconds 1.2 ...
dnfmodel audio process <ID> [--slot ...]      转 44.1 kHz 单声道、去首尾静音、按原版响度匹配、编码 Ogg
dnfmodel audio build <ID>                     打包成 NPK 并回读核对
dnfmodel audio list <ID>
```

**路径先核对。** `--slot` 写文件名或标签时从本机客户端的职业音效里查；写完整路径时也要在本机 `SoundPacks` 里找到，否则拒绝，因为替换一个游戏里没有的路径不会有任何效果。`sounds/char/<目录>/` 下的路径还要是本工程职业的目录（女枪 `gunner_f`、女鬼剑 `swordman_f`），别的职业的路径也拒绝，提示里写明本工程是哪个职业。玩家确实要放自定义路径或改别的职业的声音，或者本机没有客户端，才加 `--custom-path`：清单里记为 `path_verified: false`，`target_problem` 写原因，**不算这个模块完成**，`audio build` 也要再加 `--custom-path` 才会打包，结果里的 `unverified_paths` 列出这些条目。不要把这种包说成“已替换原版”。

导入和生成的音频各存一份新文件（同名或同一秒会自动加序号），不会覆盖已有素材，也不改动玩家的原文件。处理后的文件按完整路径存放，`x.ogg` 和 `effect/x.ogg` 不会互相覆盖。

**先做样品**：一两条生成、处理后请玩家在工作台工程页试听（原版和新版并排），满意再批量。同一事件有多个变体时，变体都要替换，否则游戏会随机播到原版。

**编码器要真能用。** `dnfmodel doctor --for audio` 和 `audio process` 都会实际编码 0.1 秒的 44.1 kHz 单声道 Ogg Vorbis 来判断，而不是只看有没有装。顺序：环境变量 `DNFMODEL_FFMPEG`、`audio provider --ffmpeg <ffmpeg.exe>` 保存的路径、PATH 里的 ffmpeg、WinGet 的链接目录，都要带 libvorbis；都不行再试 PyAV 自带的 vorbis 编码器（只能出双声道，结果里会注明）。本机测过的 PyAV 19.1.0 会以“实验功能”拒绝编码，所以没有 FFmpeg 时通常是“音频编码还没就绪”。这时请玩家装 FFmpeg（PowerShell 运行 `winget install Gyan.FFmpeg`，或下载 gyan.dev 的 essentials/full 版后用 `audio provider --ffmpeg` 指过去）。缺编码器不影响角色制作，`doctor` 的退出码也不变。

## 说清楚状态

| 状态 | 含义 |
|---|---|
| 已生成 | 有音频文件，还没处理 |
| 已处理 | 格式、响度符合原版，可试听 |
| 已打包 | NPK 里路径与本机客户端一致（自定义路径另列），回读通过。进度页只有 NPK 文件还在时才算完成，未核对的自定义路径不计入 |
| 实机通过 | 玩家装进游戏听过（`ingame_verified`） |

**客户端如何让补丁音效覆盖原版尚未实机验证。** 社区语音补丁通常放进 `SoundPacks`。安装前请玩家备份，进游戏试听后再告诉你结果。mock（模拟）音频只是测试用的提示音，绝不能说成配音。
