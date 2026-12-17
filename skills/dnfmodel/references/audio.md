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
   - **玩家自己的音频文件**（推荐先问有没有）：`dnfmodel audio import <ID> 文件 --slot <官方路径>`
   - **ElevenLabs**（付费）：只用玩家账户里有授权的音色。**不模仿真人声音**，不克隆未授权的声优。
   - **本机或其他工具**：任意命令行工具，配置成命令模板。
3. 语言、情绪、语速。
4. 付费服务先说清用途和大约字数或次数，玩家同意后再调用。

## 配置服务（密钥不进聊天）

```
dnfmodel audio provider --set elevenlabs --voice <voice_id>
dnfmodel secret status
```

请玩家**在自己的终端**运行 `dnfmodel secret set elevenlabs`（输入时不显示，存入 Windows 凭据管理器），或设置环境变量 `ELEVENLABS_API_KEY`。不要让玩家把密钥发在聊天里，也不要写进工程文件。`dnfmodel audio voices` 列出账户里可用的音色。

本机工具：`dnfmodel audio provider --set command --command "mytts --text {text} --voice {voice} --out {out}"`。

## 制作

```
dnfmodel audio generate <ID> --slot sounds/char/swordman_f/sw_1atk_01.ogg --text "台词" [--provider elevenlabs --confirm-paid]
dnfmodel audio generate <ID> --slot ... --text "金属刀刃划破空气" --mode sfx --seconds 1.2 ...
dnfmodel audio process <ID> [--slot ...]      转 44.1 kHz 单声道、去首尾静音、按原版响度匹配、编码 Ogg
dnfmodel audio build <ID>                     打包成 NPK 并回读核对
dnfmodel audio list <ID>
```

**先做样品**：一两条生成、处理后请玩家在工作台工程页试听（原版和新版并排），满意再批量。同一事件有多个变体时，变体都要替换，否则游戏会随机播到原版。

单声道 Ogg 需要系统里有带 libvorbis 的 ffmpeg；没有时退回立体声编码并在结果里注明。

## 说清楚状态

| 状态 | 含义 |
|---|---|
| 已生成 | 有音频文件，还没处理 |
| 已处理 | 格式、响度符合原版，可试听 |
| 已打包 | NPK 里路径与官方一致，回读通过 |
| 实机通过 | 玩家装进游戏听过（`ingame_verified`） |

**客户端如何让补丁音效覆盖原版尚未实机验证。** 社区语音补丁通常放进 `SoundPacks`。安装前请玩家备份，进游戏试听后再告诉你结果。mock（模拟）音频只是测试用的提示音，绝不能说成配音。
