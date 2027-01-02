# 布丁酱离线交接与复核

`dnfmodel release-check <plan.json> --json` 只读本地输入。无 `batch` 时只返回报告。给出全新的英文小写批号，才在工作区 `.local/release-check/<batch>/` 输出副本。不联网，不发单，不写游戏、本地站点目录或已签收文件。各组可用不同批号并行，最后由协调者合并。失败的目录只供排查，须有 `report.json` 才可交接。

按需保留以下四块，每次至少指定一块。路径相对计划文件，也可用本机绝对路径。使用实际签收版本，不用最大序号或修改时间。下列字段中示例散列都要换成实际 SHA-256。

```json
{
  "batch": "team_a_r02",
  "voices": [
    {
      "id": "actor01",
      "package": "signed/voice.npk",
      "classes": ["swordman", "darkknight"],
      "labels": "signed/逐条回读.json",
      "index": "signed/试听索引.json",
      "preserved": "signed/preserved.json"
    }
  ],
  "previews": [
    {
      "id": "actor01_awake",
      "source": "web/完整演出.webp",
      "preview": "web/预压.webp",
      "indices": [0,2,3,4],
      "keyframes": [2,3],
      "fix_timing": true
    }
  ],
  "watch": {"snapshot/version.json": "已签收的文件散列"},
  "catalog": {
    "before": "snapshot/official.json",
    "after": "staged/catalog.json",
    "add": ["actor01"],
    "voice_only": ["existing02"],
    "metrics_before": "snapshot/metrics.json",
    "metrics_after": "staged/metrics.json"
  }
}
```

## 语音分两步交接

1. 填 `id` 与 `package`，推荐同时给出 `sha256`。按包内路径核对 [audio coverage](audio-coverage.md)，共用外观的独立职业填在 `classes` 中。未显式指定时尝试读取试听索引的 `classes`。缺失则只验证包内和试听之间的一致性，报告中 `coverage_checked=false`，不能作为对照游戏的依据。指定 `classes` 时默认使用本机原版，可指定 `game` 指向另存的原版目录。不提供保留依据文件时删掉 `preserved`。已启动但缺段的组、格式不符、意外路径、重复及台词冲突都会中止。未涉及的技能仍以原声播放，查看 `complete`、`missing`、`missing_candidates`、`review_groups` 后明确覆盖范围。
2. 标签按指定的 `labels` 或同目录的 `逐条回读.json`、`voice_labels.json`、`manifest.json` 查找。前者为数组，其余格式用 `lines`，每行含 `path`、`label`、`transcript`。可给出 `index` 或同目录 `试听索引.json` 的 `clips`，每条含 `targets`、`sha256`、`label`、`transcript`。两份都有时按路径相互核对。重复音频显示联动的动作名和数量，目标路径全部保留。正式移交使用 `input/<id>/voice.npk` 及同目录的精简标签，禁止上传批次报告、源路径和原录音。
3. 声源在每行填 `speaker_status`，整套均已核听也可在该语音对象上指定。行级记录优先。出现 `speaker_review` 要回听，单靠文件名不能确认为本人。对同一录音的两种发声描述或复听后的台词修订，在该语音对象里加入 `"captions":{"实际音频散列":{"from":["（发力）","（短促发声）"],"to":"（短促发声）","reason":"原录音与两处连听确认同一声" }}`。原文集合、散列或依据缺一项都不采纳。原脚本及制作记录保持原样。
4. 若另装了布丁酱发布技能，按它的手册在独立目录离线预排。dnfmodel 自身不含该发布工具。拿到结果后，再给该语音对象加入 `manifest` 指向 `dist_cdn/voices/<id>/manifest.json` 及 `bundle` 指向同目录的 `bundle.npk`，去掉批号重查。比对实际试听文件、台词、目标展开和复装后各路径的字节。共享条目与重排会改变外层摘要，外层分别按自己的记录核对，不要求两个容器摘要相同。

## 网页时间轴

- `source` 与 `preview` 都是动画 WebP。完整演出与预压片由同一签收稿导出。全部索引从零开始，按试压片顺序逐个填写对应的原片帧。没抽帧可省 `indices`。用 `source_sha256` 与 `preview_sha256` 固定对应文件。实际画面是否对应由复核人核对，不能仅凭时间吻合认定动作相同。
- 强制保留首尾。另把拔刀、翻转、命中、回握、定格等实际需要展示的原片帧写入 `keyframes`。漏掉关键姿势或末格就回原片重选，不能延长上一个姿势顶替。网页动画与游戏原始帧分开。
- 按相邻保留点间所有原时长求和。比如 67、66、67、66、300 毫秒保留第 0、2、4 格，应为 133、133、300 毫秒。仅在有新批号且 `fix_timing=true` 时修订 WebP 的 ANMF 时长，输出 `web/<id>.webp`，重解码逐帧比对像素、画布和循环。此处不重新编码画面。正式压缩后再比一次，避免二次抽帧。

## 增量与同时修改

- `watch` 的路径到摘要映射应覆盖两个版本的目录与指标、客户端版本、适配器、优化器和入口页。可直接读布丁酱预排报告的 `watch`。命令开始、结束各读一遍。正式写入之前重跑一次，任何漂移都按新的官方目录重合，保留其他人的草稿。
- `catalog` 比较两份官方快照。已存在条目的顺序、指标、口令及未授权字段不得修改。新增由 `add` 明列，必须显示 `verified_ingame=false`，只补语音的旧条目仅允许 `voice_pack` 变化。实际新增与名单不一致时停止。指标文件可成对提供，未提供时 `metrics_checked=false`。主站的社区附加条目单独核对，不混入官方源。
- 已上线语音更新时，给 `manifest_url` 新的版本文件名，并从旧目录更新一次。只改字幕时 `catalog_hash` 可能不变，仍用旧地址会读到缓存。未改的音频与下载包沿用原地址，已改动的下载包用新的 `bundle_url`。
- 这是离线核查。只有已有授权才可进入发布流程。上架后独立核对两个下载源的目录与每份新增资源。实机结论仍需实际运行记录。
