# 需求访谈

目标：用最少的来回把“玩家想要什么”写进工程的 brief，后面所有步骤都从 brief 出发。**访谈不是前置关卡。**

这一页的 `brief` 只用于旧工艺的工程。新工艺没有 brief，玩家的要求直接写进定妆 `清单.json` 和 `描述.json`，见 [video-craft.md](video-craft.md)；什么该问、什么不该问两边一样。

## 图、职业、要求都给了：不访谈

玩家第一句就给了参考图、目标职业和想先看什么（“我想把女格斗家改成这个角色，先做待机和跑步给我看看”），先按 SKILL.md 选做法。走旧工艺就直接建工程，然后一次写完（`new` 建好的工程第一次 `brief set/note/defaults` 时会自动补上需求记录，不用 `brief start`，也不要问访谈问题）：

```
dnfmodel brief set <ID> scope.preset=full --source default    只有玩家明说要全套时才用 --source user
dnfmodel brief note <ID> "玩家原话"                原话保存，换会话后 resume 会带回
dnfmodel brief defaults <ID>                       其余按推荐：原版默认装备、DNF 像素风、不用付费服务
```

不问画风、预算、配音、视频、范围档位；一句话告诉玩家用了哪些默认值、随时可以改。只缺职业时问一句（`dnfmodel recommend-class --text "角色特征"` 可以给推荐），并说明共用影响：整身补丁会让这个职业所有转职都变成这个角色，同一职业同时只能装一个整身补丁。

## 信息不全时的节奏

1. 先把已知的写进 brief，只问缺的。每次最多问**一到两个问题**，每题 2–4 个选项并标出推荐。
2. 玩家说“你决定”“都行”“先看看效果”，立刻 `dnfmodel brief defaults <ID>`，不再追问。玩家自己说过的用 `brief set`（来源 user）写进去，推荐值不会覆盖它。
3. 配音、视频、预算放到玩家真的要这些模块时再问。

## 命令

```
dnfmodel brief start <ID> --name 角色名 [--work 作品] [--class 职业]
dnfmodel brief next <ID> --json          下一组该问的问题（已答的自动跳过）
dnfmodel brief set <ID> key=value ...    写入答案；列表用逗号：scope.modules=pilot,voice
dnfmodel brief defaults <ID> [--stage 阶段]   未答问题全部用推荐值
dnfmodel brief modules <ID> --on voice --off showcase   追加或去掉制作内容
dnfmodel brief note <ID> "玩家原话"     保存条件和限制
dnfmodel brief show <ID>
dnfmodel brief drop <ID>                 new 失败、不再做时，把“访谈中”的登记从项目列表去掉（需求记录保留）
dnfmodel estimate <ID>                   工作量和费用估算
```

ID 用简短英文（`my_role`、`red_fighter`），不要用中文或空格。

`new` 建好的工程，`brief set/note/defaults` 第一次运行时自动补上需求记录；还没建工程时才用 `brief start <ID>`（角色名、职业和工程对不上会被拒绝，那是另一个角色，换一个 ID）。

## 问题顺序和要点

| 阶段 | 要问清 | 怎么问 |
|---|---|---|
| 角色 | 是谁、出自哪里 | 通常玩家第一句就说了，不用再问。 |
| 目标职业 | 替换哪个职业 | 运行 `dnfmodel recommend-class --text "角色特征" --gender female` 给出前三名和理由。**必须说清共用影响**：整身补丁装上后，同一职业所有转职都会变成这个角色；同一职业同时只能装一个整身补丁。黑暗武士和男鬼剑、缔造者和女法师按资源索引判断也共用外观，会一起变（没有进游戏确认）。 |
| 替换方式 | 整身替换 / 只换某件时装 / 只换武器 | 默认整身。只换头发、上衣、武器走 [effects.md](effects.md)。 |
| 参考 | 玩家发图 / 本地文件 / 你上网找 / 只有文字 | 一张正面图就够打样，其他角度按设计推断，**不要求三视图**。只有文字时先画一张整身设定图请玩家确认，再拿它当参考图。多套服装时问先做哪套。 |
| 画风 | 贴近原作 / 贴近 DNF 像素风 / Q 版 | 推荐贴近 DNF 原版风格（与其他玩家、装备更协调）。长什么样不用问，画一组定妆给玩家挑（[dnf-style.md](dnf-style.md)）。 |
| 范围 | 快速体验 / 完整角色 / 豪华定制 | 见下表。三档都是**先给玩家看四组高频动作小样，确认后才继续**。选快速体验时再问一句小样之后怎么办（`scope.after_pilot`）。 |
| 重点和预算 | 最在意什么，能否用付费服务、上限多少 | 基础角色不需要任何付费服务，也不需要配置 ElevenLabs 或视频模型。只在范围包含付费可能（配音、视频）时才问预算。玩家说“不用收费服务”记 `budget.paid=none`（来源 user），之后所有付费调用都会被工具拒绝，直到玩家改主意。 |
| 配音 | 服务、语言、音色、台词 | **只有选了配音才问**。见 [audio.md](audio.md)。 |
| 视频 | 已有的视频能力 | **只有选了 Buff 动画、觉醒动画时才问**。见 [video.md](video.md)。 |

### “先做两组”的三种意思，别弄混

玩家只授权两组就只做这两组，按实际范围展示。新工程转入全套前补齐其余小样，在同一画框连播四组并请玩家确认。旧工程沿用原有范围。

| 玩家说 | 写进 brief |
|---|---|
| “先做两组看看，满意了再继续全部动作” | `scope.preset=quick scope.after_pilot=full`（或直接 `scope.preset=full`）。小样确认后**直接接着做全套**，不再问 |
| “先做两组看看效果”（没说之后） | `scope.preset=quick scope.after_pilot=ask`。小样确认后问要不要做全套 |
| “我只要两组看看” | `scope.preset=quick scope.after_pilot=stop` |

`dnfmodel status` 里，全套相关的模块在小样确认前显示“等小样确认”，不是“未选择”。玩家确认小样后运行 `dnfmodel pilot <ID> approve`。

### 三档范围

| 档位 | 包含 | 适合 |
|---|---|---|
| 快速体验 | 定妆、四组高频动作小样 | 想先看看效果；通常半小时到一小时（以 `estimate` 为准） |
| 完整角色 | + 全部动作、武器贴合、NPK 导出、对比 GIF | 想在游戏里用 |
| 豪华定制 | + 自定义武器、Buff 换装图、技能特效、觉醒插图、觉醒动画、配音、音效 | 完整的角色体验 |

每个模块可以单独加减、跳过或之后再做。玩家后来说“加上配音”，就 `brief modules <ID> --on voice`，不要重新访谈。

### 额外内容什么时候问

角色本体之外的技能特效、Buff 动画、三觉变身演出（全屏特写和变装小人）、二觉横幅、一觉插画、定制配音统称**额外内容**，可以不全，也可以没有。默认先交付本体，再问玩家要不要继续做，每次给两三个选项，说清哪些会影响别的转职。

- 玩家一开始就点名要：`brief modules <ID> --on <模块>` 记下，告诉玩家本体确认后再做。
- 玩家没提：访谈里不问，本体交付后问一次。说不要就不再提。
- 要先知道目标转职。整身补丁对整个职业生效，但觉醒、Buff 和大部分特效是按转职分的。

内容和做法见 [extra-content.md](extra-content.md)。

## 估算怎么说

玩家问要多久、花多少时才 `dnfmodel estimate <ID>`：说帧数和批数（参考：旧工艺画完女鬼剑 246 帧约 2 小时 40 分钟；新工艺的录制时间看 `craft --json` 的 `gpu` 和 `job`），哪些用会话自己的能力（不额外收费），哪些是第三方付费（要另外授权）。数字是估算。

## 写入工程

- 访谈结果全部在 `design/<ID>/brief.json`。参考图存到 `design/<ID>/refs/`，正面图也可存为 `design/<ID>/front.png`。
- 角色的外观要点写进视觉设定：`dnfmodel bible <ID> init`，填好后 `bible <ID> sync`。下一步见 [character-design.md](character-design.md)。
