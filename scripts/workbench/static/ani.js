(function () {
  "use strict";
  const A = window.AniPlayer;
  const P = window.SkillPlayer;
  const V = window.AniViewport;
  const B = window.AniBrowser;
  const $ = id => document.getElementById(id);
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children); return node;
  };
  const ROLE = {
    gunner_at: {name: "女枪手", patch: "Claude 大小姐", source: "claude"},
    swordman_at: {name: "女鬼剑", patch: "GPT 龙娘", source: "dragon"},
    mage: {name: "女法师", patch: "鲸鱼娘女仆", source: "whale"}
  };
  const CATEGORY = {character: "角色动作", effect: "特效", summon: "召唤物 / 对象", weapon: "武器"};
  const S = {
    role: "gunner_at", mode: "skills", category: "", query: "", entries: [], skills: [], scenes: [], sources: [], roles: [],
    total: 0, offset: 0, more: false, catalogToken: 0, selectionToken: 0, currentId: null, skill: null, scene: null, metadataRole: null, names: new Map(),
    root: null, animations: new A.LruCache(64, 16 * 1024 * 1024, false), animationRequests: new Map(), metadata: new Map(), metadataRequests: new Map(), geometryRequests: new Map(), geometryCache: new A.LruCache(64, 12 * 1024 * 1024, false), selectionController: null,
    images: new A.LruCache(96, 16 * 1024 * 1024), tinted: new A.LruCache(96, 8 * 1024 * 1024),
    imageRequests: new Map(), imageErrors: new A.LruCache(128, 128), imageQueue: [], activeImages: 0, imageCancellations: new Set(), prepared: false, warnings: [],
    bounds: [-100, -100, 100, 100], playing: false, time: 0, manualIndex: 0, lastTick: 0, speed: 1,
    overlay: false, lastFrameIndex: -1, lastInspector: "", components: [], composition: null, compositionSpec: null, presentation: null,
    camera: V.camera({fit: true}), fitBounds: null, trace: [], traceSelection: null, traceLimit: 120, markerSignature: "", resourceActor: false,
    revisionInfo: null, visualGeneration: 0, visualController: null, visualRefreshing: false, revisionCheck: null,
    forceRevisionCheck: false, selectionPreparing: false, baseWarnings: [], traceWarnings: []
  };
  let percentInput = null;
  const isDoro = (role = S.role) => role === "mage" && S.compositionSpec?.comparisonSource === "doro";
  const compareSource = (role = S.role) => isDoro(role) ? "doro" : ROLE[role].source;

  async function api(path, query = {}, signal) {
    const response = await fetch(path + "?" + new URLSearchParams(query), {signal});
    const result = await response.json().catch(() => ({error: `HTTP ${response.status}`}));
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    return result;
  }

  const cacheWeight = value => JSON.stringify(value).length * 2;
  const cancelled = () => new DOMException("Selection changed", "AbortError");
  function current(context) { return context.token === S.selectionToken && !context.signal.aborted &&
    (context.visualGeneration === undefined || context.visualGeneration === S.visualGeneration); }
  function releaseSelection() {
    S.selectionController?.abort(); S.selectionController = null;
    S.visualController?.abort(); S.visualController = null; S.visualGeneration++; S.visualRefreshing = false;
    S.selectionPreparing = false; $("refreshVisuals").disabled = false;
    S.baseWarnings = []; S.traceWarnings = [];
    S.graph = null;
    S.composition = null; S.compositionSpec = null;
    S.trace = []; S.traceSelection = null; S.traceLimit = 120; S.markerSignature = ""; S.resourceActor = false;
    $("actorTraceList").replaceChildren(); $("actorTraceSummary").textContent = "人物帧索引清单 · 等待选择";
    $("traceMore").hidden = true; $("traceMessage").textContent = ""; $("traceCopyText").hidden = true;
    $("actorMarkers").replaceChildren(make("span", {className: "small muted", textContent: "人物帧：等待选择"}));
    // Geometry-derived metadata is pinned for the complete current graph,
    // rather than evicted mid-animation. No earlier selection is retained.
    S.metadata.clear(); S.metadataRequests.clear(); S.geometryRequests.clear(); S.animationRequests.clear();
    const queued = S.imageQueue.splice(0);
    for (const job of queued) job.cancel();
    for (const cancel of [...S.imageCancellations]) cancel();
    S.imageRequests.clear();
    $("clock").textContent = "0 / 0 ms"; $("timeline").value = 0; $("frameStrip").replaceChildren();
    $("frameInfo").replaceChildren(make("dt", {textContent: "状态"}), make("dd", {textContent: "等待选择"}));
    $("rawFields").textContent = "—"; $("sourceInfo").textContent = "等待选择技能。"; $("coverageInfo").replaceChildren();
    for (const id of ["officialStatus", "patchedStatus"]) { $(id).textContent = "待选择"; $(id).className = "pill"; }
    for (const id of ["officialMessage", "patchedMessage"]) { $(id).hidden = false; $(id).textContent = "选择技能开始预览"; }
  }

  function issueText(issue) {
    if (issue && typeof issue === "object" && issue.message) return issue.message;
    const text = typeof issue === "string" ? issue : JSON.stringify(issue);
    const known = {
      "state-action-not-whole-skill-runtime": "当前仅关联了状态动作，完整技能流程仍待补齐。",
      "held-duration-is-scenario-not-fixed-engine-time": "持续阶段按演示周期播放，游戏内时长由按键和技能参数决定。",
      "stationary-preview-omits-input-movement": "角色位置固定作对照，未模拟按键移动。",
      "inter-object-order-is-explicit-preview-layer-policy": "跨对象遮挡采用演示层序，尚待游戏核对。",
      "damage-hitbox-synchronization-not-simulated": "此处预览动画，不模拟伤害与碰撞。",
      "packet-facing-transform-unverified": "对象偏移按源默认右朝向演示，反向时的坐标规则尚待核对。",
      "native-cast-number-and-phase-timing-unresolved": "原生施法动作编号与阶段时序仍待补齐。",
      "position-period-and-object-order-are-explicit-scenario-choices": "召唤物位置、周期与层序采用明确的演示设置。",
      "summon-AI-not-simulated": "召唤物按所选动作播放，尚未模拟AI。",
      "native-or-unbound-active-skill": "技能施放入口尚未闭合。",
      "preview-one-cycle-loop-policy": "循环动作默认演示一周期。",
      "requires-Avatar-ap_avatar-appendage; not-normal-Mage-form": "本方案要求Avatar变身形态，不对应普通女法动作。",
      "native-entry-precast-speed-movement-and-exit-not-reconstructed": "原生起手、速度、位移与退出过程尚未还原。",
      "form-ANI-has-source-fixed-images; patch-may-fall-back-to-official": "变身使用固定素材；补丁未覆盖时沿用原版。"
    };
    if (known[text]) return known[text];
    if (text?.startsWith("frame-delay-missing:")) return `源ANI第${text.split(":")[1]}时间步缺少DELAY，未补造配时。`;
    return text;
  }

  function pill(text, kind = "") { return make("span", {className: `pill ${kind}`, textContent: text}); }
  function label(entry) { return entry?.displayName || entry?.name || entry?.groupName || entry?.path?.split("/").pop() || entry?.id || "未命名"; }
  function keyFor(frame, source) {
    return [S.role, source, $("weapon").checked ? "default" : "none", frame.imagePath, frame.imageIndex].join("|");
  }
  function frameQuery(frame, source, context = null) {
    const revision = context?.revisionInfo || S.revisionInfo;
    return {role: S.role, path: frame.imagePath, index: frame.imageIndex, source,
      weapon: $("weapon").checked ? "default" : "none", rev: source === "official" ? revision?.officialRevision || "official" : revision?.revision || "unverified"};
  }

  function cameraSize() {
    const rect = $("officialCanvas").getBoundingClientRect();
    return {width: Math.max(1, rect.width), height: Math.max(1, rect.height)};
  }
  function syncCamera() {
    const size = cameraSize();
    if (S.camera.fit) S.camera = V.fit(S.fitBounds || S.bounds, size.width, size.height);
    if (percentInput) percentInput.sync(S.camera.scale);
    $("zoom").value = Math.log(S.camera.scale) * 100;
    $("fitView").setAttribute("aria-pressed", String(S.camera.fit));
  }
  function fitView() { S.fitBounds = null; S.camera.fit = true; draw(); }
  function zoomCenter(next) {
    const size = cameraSize(); S.camera = V.zoomAt(S.camera, next, size.width, size.height, size.width / 2, size.height / 2); draw();
  }
  function traceEntryFor(item, time) {
    if (S.traceSelection?.trackId === item.instance && S.traceSelection.animationId === item.animation.id && S.traceSelection.aniFrameIndex0 === item.sample.index) return S.traceSelection;
    for (let index = S.trace.length - 1; index >= 0; index--) {
      const entry = S.trace[index];
      if (entry.trackId === item.instance && entry.animationId === item.animation.id && entry.aniFrameIndex0 === item.sample.index && entry.globalTimeMs <= time + .001) return entry;
    }
    return null;
  }
  function seekTrace(entry, updateLink = true) {
    if (!entry || !S.prepared) return;
    S.playing = false; S.time = entry.globalTimeMs; S.traceSelection = entry;
    S.manualIndex = S.composition ? null : entry.aniFrameIndex0;
    if (updateLink) {
      const url = new URL($("deepLink").href, location.href);
      url.searchParams.set("t", String(entry.globalTimeMs)); url.searchParams.set("trace", entry.key);
      history.replaceState(null, "", url); $("deepLink").href = url.pathname + url.search;
    }
    if ($("actorTrace").open) renderActorTrace();
    updateTransport(); draw();
  }
  function moveFrame(delta) {
    if (S.traceSelection) return seekTrace(V.stepTrace(S.trace, S.traceSelection.key, delta));
    if (S.root) selectFrame(A.stepFrame(S.root.timeline, currentSample().index, delta).index);
  }
  function traceUrls(entry) {
    const frame = {imagePath: entry.imgPath, imageIndex: entry.imgIndex0};
    return {ani: "/api/ani/animation?" + new URLSearchParams({id: entry.animationId}),
      ...(entry.imgPath !== null && entry.imgIndex0 !== null ? Object.fromEntries(["official", compareSource()].map(source =>
        [source, "/api/ani/image?" + new URLSearchParams(frameQuery(frame, source))])) : {})};
  }
  async function copyTrace(entry) {
    const url = new URL($("deepLink").href, location.href);
    url.searchParams.set("t", String(entry.globalTimeMs)); url.searchParams.set("trace", entry.key);
    const frame = {imagePath: entry.imgPath, imageIndex: entry.imgIndex0};
    const metadata = Object.fromEntries(["official", compareSource()].map(source => [source, S.metadata.get(keyFor(frame, source)) || null]));
    const source = S.sources.find(item => item.id === entry.sourceId);
    const text = JSON.stringify({role: S.role, skill: S.skill?.id || null, presentation: S.composition?.id || null,
      ...entry, source, urls: traceUrls(entry), location: url.href, metadata}, null, 2);
    try {
      await navigator.clipboard.writeText(text); $("traceMessage").textContent = "已复制人物帧定位、素材索引与来源。";
      $("traceCopyText").hidden = true;
    } catch (_) {
      $("actorTrace").open = true; $("traceCopyText").hidden = false; $("traceCopyText").value = text;
      $("traceCopyText").focus(); $("traceCopyText").select(); $("traceMessage").textContent = "请复制下面的定位文本。";
    }
  }
  function renderActorTrace() {
    if (!$("actorTrace").open) return;
    const nodes = [];
    if (S.skill && S.composition) nodes.push(make("a", {className: "trace-evidence small", textContent: "查看技能来源清单 JSON ↗", target: "_blank", rel: "noopener",
      href: "/api/ani/trace?" + new URLSearchParams({role: S.role, skill: S.skill.id, presentation: S.composition.id})}));
    if (!S.trace.length) nodes.push(make("p", {className: "small muted", textContent: "当前方案没有明确的人物轨；特效和召唤物时间步仍可在右侧查看。"}));
    for (const entry of S.trace.slice(0, S.traceLimit)) {
      const row = make("div", {className: "trace-row"});
      row.setAttribute("aria-current", String(entry.key === S.traceSelection?.key));
      const seek = make("button", {type: "button", className: "trace-seek",
        title: `${entry.aniPath || entry.animationId}\n${entry.imgPath || "此时间步没有IMAGE"}`},
        make("span", {className: "trace-time mono", textContent: `${Math.round(entry.globalTimeMs * 1000) / 1000}ms · ${entry.trackId}${entry.cycle ? ` · 循环${entry.cycle + 1}` : ""}`}),
        make("strong", {textContent: `IMG 0基 ${entry.imgIndex0 ?? "—"} / 工具1基 ${entry.imgIndex1 ?? "—"} · ANI步 ${entry.aniFrameIndex0}`}),
        make("span", {className: "trace-path mono", textContent: entry.aniPath || entry.animationId}));
      seek.addEventListener("click", () => seekTrace(entry));
      const links = make("div", {className: "trace-links"});
      for (const [source, href] of Object.entries(traceUrls(entry))) links.append(make("a", {href, target: "_blank", rel: "noopener", textContent: source === "ani" ? "ANI源" : source === "official" ? "原版IMG" : "补丁IMG"}));
      const copy = make("button", {type: "button", textContent: "复制定位"}); copy.addEventListener("click", () => copyTrace(entry));
      links.append(copy); row.append(seek, links); nodes.push(row);
    }
    $("actorTraceList").replaceChildren(...nodes); $("traceMore").hidden = S.traceLimit >= S.trace.length;
  }
  function prepareActorTrace() {
    const result = V.buildActorTrace(S.composition, S.graph, S.root, S.resourceActor);
    S.trace = result.entries; S.traceWarnings = result.issues; S.warnings.push(...result.issues); S.traceLimit = 120; S.markerSignature = "";
    const unique = new Set(S.trace.filter(entry => entry.imgPath !== null).map(entry => entry.imgPath + "|" + entry.imgIndex0));
    $("actorTraceSummary").textContent = `人物帧索引清单（明示人物轨）· ${S.trace.length} 个时间步 / ${unique.size} 个IMG引用`;
    renderActorTrace();
  }
  function actorMarkers(layers, time) {
    $("actorMarkers").hidden = !$("showActorFrames").checked;
    const actors = V.currentActors(S.composition, layers, S.resourceActor);
    const signature = JSON.stringify([actors.map(item => [item.instance, item.animation.id, item.sample.index, traceEntryFor(item, time)?.key]), S.traceSelection?.key, S.prepared]);
    if (signature === S.markerSignature) return;
    S.markerSignature = signature;
    const nodes = actors.map(item => {
      const frame = item.sample.frame;
      if (item.actorLayerKind === "als") {
        const marker = make("div", {className: "actor-marker actor-marker-als",
          title: `${item.instance}\n${item.animation.path || item.animation.id}\n${frame.imagePath || "无IMAGE"}\n仅实时标记；未生成独立ALS人物时间线或跳帧深链。`},
          make("span", {className: "actor-marker-kind", textContent: "ALS人物层"}),
          make("span", {className: "actor-marker-track", textContent: item.instance}),
          make("strong", {textContent: `IMG 0基 ${frame.imageIndex ?? "—"} · 工具1基 ${frame.imageIndex === null || frame.imageIndex === undefined ? "—" : Number(frame.imageIndex) + 1}`}),
          make("span", {className: "mono", textContent: `ANI步 ${item.sample.index}`}));
        const links = make("span", {className: "trace-links"});
        const urls = traceUrls({animationId: item.animation.id, imgPath: frame.imagePath ?? null, imgIndex0: frame.imageIndex ?? null});
        for (const [source, href] of Object.entries(urls)) links.append(make("a", {href, target: "_blank", rel: "noopener",
          textContent: source === "ani" ? "ANI源" : source === "official" ? "原版IMG" : "补丁IMG"}));
        marker.append(links, make("span", {className: "small muted", textContent: "仅实时标记"}));
        return marker;
      }
      const entry = traceEntryFor(item, time);
      const button = make("button", {type: "button", className: "actor-marker", disabled: !entry,
        title: `${item.instance} · ${item.animation.path || item.animation.id}\n${frame.imagePath || "无IMAGE"}\n点击暂停定位；左右键逐人物时间步`},
        make("span", {className: "actor-marker-track", textContent: item.instance}),
        make("strong", {textContent: `IMG 0基 ${frame.imageIndex ?? "—"} · 工具1基 ${frame.imageIndex === null || frame.imageIndex === undefined ? "—" : Number(frame.imageIndex) + 1}`}),
        make("span", {className: "mono", textContent: `ANI步 ${item.sample.index}`}));
      if (entry) button.addEventListener("click", () => seekTrace(entry)); return button;
    });
    $("actorMarkers").replaceChildren(...(nodes.length ? nodes : [make("span", {className: "small muted", textContent: S.prepared ? "当前时间点没有人物轨" : "人物帧：等待选择"})]));
  }

  function setMode(mode) {
    S.mode = mode;
    if (B) { B.setMode(mode); renderList(); return; }
    $("skillsTab").setAttribute("aria-selected", String(mode === "skills"));
    $("resourcesTab").setAttribute("aria-selected", String(mode === "resources"));
    $("categoryTabs").setAttribute("aria-disabled", String(mode === "skills"));
    $("categoryTabs").querySelectorAll("button").forEach(button => { button.disabled = mode === "skills"; });
    renderList();
  }

  async function loadCatalog(append = false) {
    const token = ++S.catalogToken;
    const offset = append ? S.entries.length : 0;
    $("connection").textContent = "读取本地目录…";
    $("loadMore").disabled = true;
    try {
      const data = await api("/api/ani/catalog", {role: S.role, q: S.query, category: S.category, offset, limit: 120, meta: S.metadataRole === S.role ? 0 : 1});
      if (token !== S.catalogToken) return;
      const entries = data.items || data.entries || [];
      S.entries = append ? [...S.entries, ...entries] : entries;
      S.total = Number(data.total ?? entries.length);
      S.skills = data.skills || S.skills; S.scenes = data.scenes || S.scenes; S.sources = data.sources || S.sources;
      S.roles = data.presentationRoles || data.roles || S.roles;
      if (data.skills || data.scenes) {
        S.metadataRole = S.role;
        S.names.clear();
        for (const scene of S.scenes) for (const component of scene.components || []) {
          if (component.name || component.path || component.uniqueName) S.names.set(component.animationId, component);
        }
      }
      for (const item of S.entries) S.names.set(item.id, item);
      S.more = S.entries.length < S.total;
      $("connection").textContent = data.ready === false ? "目录尚未生成" : `本地只读 · ${ROLE[S.role].name}`;
      $("catalogNote").textContent = (data.notes || []).map(issueText).join(" · ") || "技能来自 PVF 登记；动画目录分组只用于查找。";
      if (data.ready === false) showEmpty("ANI 目录尚未就绪", "尚未发现可读取的目录数据。目录生成后点击“刷新目录”。");
      renderList();
    } catch (error) {
      if (token !== S.catalogToken) return;
      $("connection").textContent = "目录读取失败";
      $("resourceList").replaceChildren(make("p", {className: "browser-note small", textContent: error.message}));
      showEmpty("无法读取 ANI 目录", error.message);
    } finally { if (token === S.catalogToken) $("loadMore").disabled = false; }
  }

  function renderList() {
    if (B) {
      B.setData({role: S.role, roles: S.roles, skills: S.skills, entries: S.entries, total: S.total, more: S.more});
      B.setSelection({skillId: S.skill?.id, animationId: S.currentId});
      return;
    }
    const query = S.query.toLowerCase();
    if (S.mode === "skills") {
      const skills = S.skills.filter(skill => [skill.displayName, skill.name, skill.originalName, skill.path, skill.skillId, skill.skillClass]
        .some(value => String(value || "").toLowerCase().includes(query)));
      $("listCount").textContent = `${skills.length} / ${S.skills.length} 个已登记技能`;
      $("loadMore").hidden = true;
      $("resourceList").replaceChildren(...skills.map(skill => {
        const count = skill.animationIds?.length || 0;
        const button = make("button", {type: "button", className: "resource-item", title: skill.path || skill.id},
          make("span", {className: "item-line"}, make("span", {className: "item-name", textContent: label(skill)}),
            pill(count ? `${count} 个动画` : "关联未还原", count ? "good" : "warn")),
          make("span", {className: "item-path", textContent: `${skill.skillClass || "技能"} · #${skill.skillId ?? "?"} · ${skill.path || ""}`}));
        button.setAttribute("aria-current", String(S.skill?.id === skill.id));
        button.addEventListener("click", () => selectSkill(skill)); return button;
      }));
      if (!skills.length) $("resourceList").append(make("p", {className: "browser-note small muted",
        textContent: S.skills.length ? "没有匹配的登记技能。可切到动画资源搜索路径。" : "尚无可用的技能关联表。可切到动画资源浏览已提取的 ANI。"}));
      return;
    }
    $("listCount").textContent = `已加载 ${S.entries.length} / ${S.total} 个动画`;
    $("loadMore").hidden = !S.more;
    const nodes = []; let previousGroup = null;
    for (const entry of S.entries) {
      if (entry.group !== previousGroup) {
        previousGroup = entry.group;
        if (entry.group) nodes.push(make("div", {className: "resource-group", textContent: entry.groupName || entry.group}));
      }
      const button = make("button", {type: "button", className: "resource-item", title: entry.path || entry.id},
        make("span", {className: "item-line"}, make("span", {className: "item-name", textContent: label(entry)}),
          pill(entry.supported === false ? "有未还原字段" : `${entry.frameCount ?? "?"} 帧`, entry.supported === false ? "warn" : "")),
        make("span", {className: "item-path", textContent: `${CATEGORY[entry.category] || entry.category || "ANI"} · ${entry.durationMs ?? "?"}ms · ${entry.path || entry.id}`}));
      button.setAttribute("aria-current", String(entry.id === S.currentId));
      button.addEventListener("click", () => { S.skill = null; S.scene = null; openAnimation(entry.id, entry); });
      nodes.push(button);
    }
    if (!nodes.length) nodes.push(make("p", {className: "browser-note small muted", textContent: "没有匹配动画，试试其它分类或路径。"}));
    $("resourceList").replaceChildren(...nodes);
  }

  function showEmpty(title, text) {
    $("emptyState").hidden = false; $("emptyTitle").textContent = title; $("emptyText").textContent = text;
  }

  async function selectSkill(skill) {
    S.skill = skill; S.scene = null; S.presentation = null; renderList();
    if (skill.kind === "passive") {
      S.selectionToken++; releaseSelection(); S.root = null; S.prepared = false; S.playing = false; S.currentId = null;
      $("animationTitle").textContent = label(skill); $("animationPath").textContent = "";
      $("selectionKind").textContent = "被动技能"; $("componentsCard").hidden = true;
      showEmpty("被动技能", skill.description || "此技能没有独立的主动施放动作；它对角色或其他技能的效果由游戏运行规则决定。");
      S.warnings = []; renderWarnings(); updateTransport(); draw(); updateSkillLink(); return;
    }
    if (skill.previewable !== false && skill.composition?.tracks?.some(track => track.startMs !== null && track.startMs !== undefined)) {
      S.presentation = skill;
      const first = skill.composition.primaryAnimationId || skill.composition.tracks.find(track => track.startMs !== null)?.animationId;
      if (first) return openAnimation(first, null, true, skill.composition, true);
    }
    // v02 keeps historical binding evidence, including effect-only links. Its
    // explicit presentation decides whether a complete actor view is playable.
    const ids = skill.kind === "active" ? [] : skill.animationIds || [];
    if (!ids.length) S.currentId = null;
    S.components = ids.map(id => ({animationId: id}));
    renderComponents();
    if (ids.length) return openAnimation(ids[0], null, true, null, true);
    else {
      S.selectionToken++; releaseSelection(); S.root = null; S.prepared = false; S.playing = false; S.currentId = null;
      $("animationTitle").textContent = label(skill); $("animationPath").textContent = skill.path || "";
      $("selectionKind").textContent = "SKILL / UNRESOLVED";
      showEmpty("施放组合待补齐", skill.description || "这个技能已登记；当前资料尚未闭合人物动作、创建时间与特效坐标。可在辅助资源中继续查看。");
      $("componentsCard").hidden = true;
      S.warnings = (skill.issues || []).map(issueText); renderWarnings(); updateTransport(); draw(); updateSkillLink();
    }
  }

  function updateSkillLink() {
    const params = new URLSearchParams({role: S.role});
    if (S.skill) params.set("skill", S.skill.id);
    const growtype = $("growtype")?.value;
    if (growtype && growtype !== "all") params.set("growtype", growtype);
    const url = "/ani?" + params;
    history.replaceState(null, "", url); $("deepLink").href = url;
  }

  function renderPresentation() {
    const skill = S.skill, composition = S.composition;
    $("componentsCard").hidden = false;
    $("componentsCard").classList.remove("compact-actions");
    $("componentsTitle").textContent = label(skill);
    const partial = composition.status === "partial" || composition.completeness === "declared-state-and-ALS";
    $("relationshipStatus").textContent = isDoro() ? "Doro · 特效叠层" : composition.scenarioDefaults?.form === "Avatar" ? "Avatar形态"
      : composition.completeness === "conditional-material-preview" ? "条件版素材"
      : composition.completeness === "object-actions-only" ? "召唤物动作"
      : composition.tracks.length > 1 ? "组合演示" : partial ? "动作预览" : "声明组合";
    $("relationshipStatus").className = `pill ${partial ? "warn" : "good"}`;
    $("relationshipNote").textContent = isDoro() ? "原版与橘子附包共用时间轴。可点关键时刻暂停，再逐帧查看。" : composition.scenarioDefaults?.form === "Avatar"
      ? "Avatar变身形态的动作演示；不对应普通女法施放，原生起手和退出过程仍待补齐。"
      : composition.completeness === "conditional-material-preview"
      ? composition.scenarioDefaults?.weaponReference ? "条件强化版素材演示：炮体挂接采用素材参照；原生调度与挂接均待核实。"
        : "条件强化版素材演示：调度入口尚待核实，不代表原版完整施放流程。"
      : composition.completeness === "object-actions-only"
      ? "召唤物动作演示：人物待机作参照；施放过程与召唤物AI尚未还原。"
      : composition.tracks.length === 1 && partial ? "播放已关联的单个动作与特效；完整技能流程待补齐。"
      : composition.scenarioDefaults?.missingDelayPolicy ? "人物、武器与效果对象同步演示；部分配时与持续时长采用预览设置，尚待游戏核对。"
      : composition.scenarioDefaults ? "人物、武器和特效按脚本关系同步演示；持续时间等采用预览设置，完整游戏逻辑仍待核对。"
      : "人物、武器和关联特效共用时间轴；原版和补丁同步播放。";
    $("relationshipNote").title = composition.scenarioDefaults?.description || "";
    const options = (skill.presentationOptions || []).filter(item => item.tracks?.some(track => track.startMs !== null && track.startMs !== undefined));
    const select = make("select", {ariaLabel: "技能演出方案"},
      ...[skill.composition, ...options.filter(item => item.id !== skill.composition?.id)].filter(Boolean).map((item, index) =>
        make("option", {value: item.id, textContent: item.name || (index === 0 ? "默认组合" : `动作 ${index}`)})));
    select.value = composition.id;
    select.addEventListener("change", () => {
      const selected = [skill.composition, ...options].find(item => item?.id === select.value);
      if (selected) openAnimation(selected.primaryAnimationId || selected.tracks[0]?.animationId, null, true, selected, true);
    });
    $("sceneChoices").replaceChildren(...(select.options.length > 1 && composition.completeness !== "object-actions-only" ? [make("label", {className: "field"}, "演出", select)] : []));
    const phases = composition.tracks.filter(track => track.role === "actor");
    const markers = (composition.markers || []).map(marker => {
      const button = make("button", {type: "button", textContent: marker.label, title: `${marker.timeMs} ms`});
      button.addEventListener("click", () => seekTime(marker.timeMs));
      return button;
    });
    $("componentList").replaceChildren(...markers, ...phases.slice(0, 12).map((track, index) => {
      const button = make("button", {type: "button", textContent: composition.completeness === "object-actions-only" ? "人物待机参照" : track.name || track.animation.name || `人物阶段 ${index + 1}`,
        title: `${track.startMs}–${track.endMs} ms`});
      button.addEventListener("click", () => { S.playing = false; S.manualIndex = null; S.traceSelection = null; S.time = track.startMs; updateTransport(); draw(); });
      return button;
    }));
    const summons = skill.summons || [];
    if (summons.length) {
      const groups = new Map([["summon", {label: "查看召唤物动作", aria: "召唤物动作", choices: new Map()}],
        ["bound", {label: "查看已关联对象动作", aria: "已关联对象动作", choices: new Map()}],
        ["material", {label: "对象素材浏览（未确认技能绑定）", aria: "对象素材浏览（未确认技能绑定）", choices: new Map()}]]);
      for (const [summonIndex, summon] of summons.entries()) for (const [actionIndex, action] of (summon.actions || []).entries()) {
        const animationId = action.animationId || action.id;
        if (animationId) {
          const normalized = {...action, animationId};
          const navigation = V.actionNavigation([skill.composition, ...options].filter(Boolean), S.composition, summon, normalized);
          groups.get(navigation.kind).choices.set(`${summonIndex}:${actionIndex}`, {summon, action: normalized, navigation});
        }
      }
      for (const [kind, group] of groups) {
        if (!group.choices.size) continue;
        const actions = make("select", {ariaLabel: group.aria, title: group.label}, make("option", {value: "", textContent: group.label}));
        for (const [key, choice] of group.choices) actions.append(make("option", {value: key,
          textContent: `${choice.summon.name || choice.summon.ownerPath?.split("/").pop() || (kind === "summon" ? "召唤物" : "对象素材")} · ${actionLabel(choice.action)}`}));
        if (kind === "summon" && composition.completeness === "object-actions-only") actions.value = [...group.choices.entries()].find(([, item]) =>
          item.action.name === composition.scenarioDefaults?.objectAction && composition.tracks.some(track => track.role === "summon" && track.animationId === item.action.animationId))?.[0] || "";
        actions.addEventListener("change", async () => {
          const choice = group.choices.get(actions.value); if (!choice) return;
          const animationId = choice.action.animationId, option = choice.navigation.presentation, track = choice.navigation.track;
          if (option) openAnimation(option.primaryAnimationId || option.tracks[0].animationId, null, true, option, true);
          else if (track) { S.time = track.startMs; S.manualIndex = null; S.traceSelection = null; S.playing = true; S.lastTick = performance.now(); updateTransport(); draw(); }
          else {
            S.skill = null; S.scene = null; S.presentation = null; S.components = [];
            const note = kind === "material" ? "单 ANI 素材浏览：该共享对象资源尚未确认属于所选技能，未拼接人物施放组合。"
              : "召唤物单 ANI 动作：只播放所选 ANI 及其 ALS 图层，未拼接人物施放组合。";
            await openAnimation(animationId, {id: animationId, name: `${actionLabel(choice.action)} · 单 ANI 素材`, path: choice.action.path,
              issues: [{message: note}]}, false, null, true);
            if (S.currentId === animationId && !S.composition) $("selectionKind").textContent = "单 ANI 素材";
          }
        });
        $("componentList").append(actions);
      }
    }
  }

  function actionLabel(action) {
    const tag = action.tag || action.name || action.action || "";
    const known = {"waiting motion": "待机", "move motion": "移动", "sit motion": "蹲伏", "damage motion 1": "受击1",
      "damage motion 2": "受击2", "down motion": "倒地", "overturn motion": "起身", "jump motion": "跳跃",
      "attack motion": `攻击${Number(action.index || 0) + 1}`, "etc motion": `额外动作${Number(action.index || 0) + 1}`};
    return known[tag] || action.name || "动作";
  }

  function renderComponents() {
    if (S.composition && S.skill) { renderPresentation(); return; }
    const related = S.scenes.filter(scene => scene.id === S.scene?.id || scene.parentAnimationId === S.currentId
      || scene.components?.some(component => component.animationId === S.currentId));
    const visible = Boolean(S.skill || related.length || S.scene);
    $("componentsCard").hidden = !visible;
    if (!visible) return;
    const scene = S.scene || related.find(item => item.parentAnimationId === S.currentId) || related[0];
    $("componentsCard").classList.toggle("compact-actions", scene?.mode === "action-list" && !S.skill);
    $("componentsTitle").textContent = S.skill ? `${label(S.skill)} · 动画组件` : scene ? label(scene) : "动画组件";
    const layered = scene?.mode === "layer-events";
    $("relationshipStatus").textContent = layered ? "ALS 明确图层关系" : scene?.mode === "action-list" ? "角色 / 召唤物动作表" : scene?.type === "phase-set" ? "分段资源，时序未还原" : "明确引用，时序单独查看";
    $("relationshipStatus").className = `pill ${layered ? "good" : "warn"}`;
    $("relationshipNote").textContent = layered ? "主 ANI 驱动 add / remove；子层从加入时独立计时，按层号叠加。" : "这里只列出已登记的组件。没有完整时间关系的资源不会自动拼成整段技能。";
    function chooseScene(item) {
        S.scene = item; S.components = item.components || [];
        const id = item.parentAnimationId || S.components[0]?.animationId;
        if (id) openAnimation(id, null, true);
    }
    const sceneLabel = item => `${item.mode === "layer-events" ? "组合播放" : item.mode === "action-list" ? "动作选择" : "分段查看"} · ${label(item)}`;
    if (related.length > 6) {
      const select = make("select", {ariaLabel: "关联场景或动作表"}, make("option", {value: "", textContent: `关联场景 / 动作表（${related.length}）`}),
        ...related.map(item => make("option", {value: item.id, textContent: sceneLabel(item)})));
      select.addEventListener("change", () => { const selected = related.find(item => item.id === select.value); if (selected) chooseScene(selected); });
      $("sceneChoices").replaceChildren(select);
    } else $("sceneChoices").replaceChildren(...related.map(item => {
      const button = make("button", {type: "button", textContent: sceneLabel(item)});
      button.addEventListener("click", () => chooseScene(item)); return button;
    }));
    const components = S.skill ? (S.skill.animationIds || []).map(animationId => ({animationId})) : scene?.components || S.components;
    function componentLabel(component, index) {
      const known = S.animations.get(component.animationId) || S.names.get(component.animationId);
      const own = component.name || component.uniqueName || component.path?.split("/").pop();
      return `${component.phase ? component.phase + " · " : ""}${own || known?.name || known?.path?.split("/").pop() || `动画组件 ${index + 1}`}`;
    }
    if (scene?.mode === "action-list" || components.length > 16) {
      const select = make("select", {ariaLabel: "角色或召唤物动作"}, make("option", {value: "", textContent: scene?.mode === "layer-events" ? `查看子图层（${components.length}）` : `选择动作（${components.length}）`}),
        ...components.map((component, index) => make("option", {value: component.animationId, textContent: componentLabel(component, index)})));
      select.value = components.some(component => component.animationId === S.currentId) ? S.currentId : "";
      select.addEventListener("change", () => { if (select.value) openAnimation(select.value, S.names.get(select.value), true); });
      $("componentList").replaceChildren(make("label", {className: "field"}, scene?.mode === "layer-events" ? "图层" : "动作", select)); return;
    }
    $("componentList").replaceChildren(...components.map((component, index) => {
      const known = S.animations.get(component.animationId) || S.names.get(component.animationId);
      const title = componentLabel(component, index);
      const button = make("button", {type: "button", textContent: title, title: component.evidence ? issueText(component.evidence) : title});
      button.setAttribute("aria-current", String(component.animationId === S.currentId));
      button.addEventListener("click", () => openAnimation(component.animationId, known, true)); return button;
    }));
    if (S.skill && layered && scene.components?.length) {
      const select = make("select", {ariaLabel: "查看技能ALS子层"}, make("option", {value: "", textContent: `追踪 ALS 子层（${scene.components.length}）`}),
        ...scene.components.map((component, index) => make("option", {value: component.animationId, textContent: componentLabel(component, index)})));
      select.addEventListener("change", () => { if (select.value) openAnimation(select.value, S.names.get(select.value), true); });
      $("componentList").append(select);
    }
  }

  async function getAnimation(id, context) {
    if (!current(context)) throw cancelled();
    if (S.animations.has(id)) return S.animations.get(id);
    const key = `${context.token}|${id}`;
    if (!S.animationRequests.has(key)) {
      S.animationRequests.set(key, api("/api/ani/animation", {id}, context.signal).then(raw => {
        if (!current(context)) throw cancelled();
        const animation = A.normalizeAnimation(raw.animation || raw);
        S.animations.set(id, animation, cacheWeight(animation)); return animation;
      }).finally(() => S.animationRequests.delete(key)));
    }
    return S.animationRequests.get(key);
  }

  async function getMetadata(frame, source, context) {
    if (!current(context)) throw cancelled();
    const key = keyFor(frame, source);
    const target = context.metadataTarget || S.metadata;
    if (target.has(key)) return target.get(key);
    const query = frameQuery(frame, source, context);
    const requestKey = `${context.token}|${context.visualGeneration ?? "selection"}|${query.rev}|${key}`;
    if (!S.metadataRequests.has(requestKey)) {
      S.metadataRequests.set(requestKey, (frame.imagePath && frame.imageIndex !== null && frame.imageIndex !== undefined
        ? api("/api/ani/frame", query, context.signal) : Promise.resolve({ok: false, diagnostics: ["该时间步没有 IMAGE 引用"]}))
        .catch(error => { if (error.name === "AbortError") throw error; return {ok: false, diagnostics: [error.message]}; }).then(metadata => {
          if (!current(context)) throw cancelled();
          if (metadata.ok !== false) metadata.imageUrl = "/api/ani/image?" + new URLSearchParams(query);
          target.set(key, metadata); return metadata;
        }).finally(() => S.metadataRequests.delete(requestKey)));
    }
    return S.metadataRequests.get(requestKey);
  }

  async function getGeometry(references, context) {
    if (!current(context)) throw cancelled();
    const {frame, source} = references[0];
    const referenceKeys = references.map(item => keyFor(item.frame, item.source));
    const imageQueries = references.map(item => frameQuery(item.frame, item.source, context));
    const query = frameQuery(frame, source, context); delete query.index;
    const key = new URLSearchParams(query).toString();
    const requestKey = `${context.token}|${context.visualGeneration ?? "selection"}|${key}`;
    if (!S.geometryCache.has(key) && !S.geometryRequests.has(requestKey)) {
      S.geometryRequests.set(requestKey, api("/api/ani/geometry", query, context.signal)
        .then(result => { if (!current(context)) throw cancelled(); S.geometryCache.set(key, result, cacheWeight(result)); return result; })
        .finally(() => S.geometryRequests.delete(requestKey)));
    }
    let geometry;
    try { geometry = S.geometryCache.get(key) || await S.geometryRequests.get(requestKey); }
    catch (error) {
      if (!current(context) || error.name === "AbortError") throw cancelled();
      // Older workbench servers retain the frame endpoint. The fallback still
      // limits concurrency and requests each unique path/index only once.
      await pool(references, 4, item => getMetadata(item.frame, item.source, context)); return;
    }
    if (!current(context)) throw cancelled();
    for (const [position, reference] of references.entries()) {
      const index = Number(reference.frame.imageIndex), frame = geometry.frames?.[index];
      const metadata = geometry.ok === false || !frame ? {ok: false, diagnostics: geometry.diagnostics || [`IMG 时间步 ${index} 不在可读范围内`]} :
        {...geometry, ...frame, frames: undefined, index, imageUrl: "/api/ani/image?" + new URLSearchParams(imageQueries[position])};
      (context.metadataTarget || S.metadata).set(referenceKeys[position], metadata);
    }
  }

  async function pool(items, limit, job) {
    let index = 0;
    await Promise.all(Array.from({length: Math.min(limit, items.length)}, async () => {
      while (index < items.length) { const item = items[index++]; await job(item); }
    }));
  }

  async function loadLayerGraph(animation, graph, warnings, context, depth = 0, chain = []) {
    if (!current(context)) throw cancelled();
    if (depth > 8 || chain.includes(animation.id)) { warnings.push("ALS 层出现循环引用或超过 8 层，深层未合成"); return; }
    graph.set(animation.id, animation);
    const ids = [...new Set((animation.layerEvents || [])
      .filter(event => event.type === "add" && event.supported !== false && event.frame >= 0 && event.frame < animation.frames.length)
      .map(event => event.animationId || animation.layerAnimations?.find(layer => layer.uniqueName === event.uniqueName)?.animationId).filter(Boolean))];
    await pool(ids, 4, async id => {
      if (chain.includes(id)) { warnings.push(`ALS 循环引用：${id}`); return; }
      try { await loadLayerGraph(await getAnimation(id, context), graph, warnings, context, depth + 1, [...chain, animation.id]); }
      catch (error) { if (error.name === "AbortError") throw error; warnings.push(`ALS 子动画无法读取 ${id}: ${error.message}`); }
    });
  }

  async function readRevision(role, signal) {
    const source = compareSource(role), controller = new AbortController();
    const abort = () => controller.abort();
    if (signal?.aborted) abort();
    signal?.addEventListener("abort", abort, {once: true});
    let timedOut = false;
    const timeout = setTimeout(() => { timedOut = true; abort(); }, 8000);
    try {
      const response = await fetch("/api/ani/revision?" + new URLSearchParams({role, source}), {signal: controller.signal, cache: "no-store"});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      if (result.role !== role || result.source !== source || typeof result.revision !== "string" || !result.revision || result.revision.length > 256)
        throw new Error("预览版本响应与当前职业不匹配");
      return result;
    } catch (error) {
      if (timedOut && !signal?.aborted) throw new Error("预览版本检查超时");
      throw error;
    } finally { clearTimeout(timeout); signal?.removeEventListener("abort", abort); }
  }
  function visualSource(info) {
    $("previewSource").textContent = info?.unverified ? "补丁预览：版本未核实"
      : info?.source === "doro" ? "补丁预览：Doro 橘子技能附包"
      : info?.workspace?.available ? "补丁预览：工作区最新" : "补丁预览：安装包回退（工作区无草稿）";
    $("previewSource").title = info ? `${info.source} · revision ${info.revision}\n${info.selectionPolicy || ""}` : "";
  }
  async function prepareVisualSnapshot(graph, context, info, progress = () => {}) {
    const metadata = new Map(), visualContext = {...context, revisionInfo: info, metadataTarget: metadata};
    const references = new Map(), sources = ["official", compareSource()];
    for (const item of graph.values()) for (const frame of item.frames) if (frame.imagePath)
      for (const source of sources) references.set(keyFor(frame, source), {frame, source});
    const paths = new Map();
    for (const reference of references.values()) {
      const key = `${reference.source}|${reference.frame.imagePath}`;
      if (!paths.has(key)) paths.set(key, []); paths.get(key).push(reference);
    }
    let done = 0;
    await pool([...paths.values()], 6, async group => {
      if (!current(context)) throw cancelled();
      await getGeometry(group, visualContext); progress(++done, paths.size);
    });
    if (!current(context)) throw cancelled();
    const boxes = [], warnings = []; let missing = 0, covered = 0, fallbacks = 0;
    for (const item of graph.values()) for (const frame of item.frames) for (const source of sources) {
      if (!frame.imagePath) continue;
      const value = metadata.get(keyFor(frame, source));
      boxes.push(A.frameBounds(frame, value));
      if ([true, 1, "1", "linear"].includes(frame.interpolation ?? item.interpolation ?? item.globalFields?.interpolation)) {
        const nextIndex = frame.index === item.timeline.endFrame ? item.timeline.startFrame : (frame.index + 1) % item.frames.length;
        boxes.push(A.interpolationBounds(frame, item.frames[nextIndex], value));
      }
      if (!value || value.ok === false) missing++;
      else if (source !== "official") { if (value.patched) covered++; else fallbacks++; }
      warnings.push(...(value?.diagnostics || []).map(issueText));
    }
    const bounds = S.composition ? P.bounds(S.composition, graph, frame => sources.map(source => metadata.get(keyFor(frame, source)))) : A.unionBounds(boxes);
    return {metadata, bounds, warnings, missing, covered, fallbacks};
  }
  function commitVisualSnapshot(snapshot, info, preserveView) {
    if (preserveView && S.camera.fit && !S.fitBounds) S.fitBounds = [...S.bounds];
    S.metadata = snapshot.metadata; S.bounds = snapshot.bounds; S.revisionInfo = info;
    S.prepared = true; S.lastInspector = ""; S.markerSignature = "";
    S.warnings = [...new Set([...S.baseWarnings, ...S.traceWarnings, ...snapshot.warnings])];
    $("boundsInfo").textContent = `共同 bounds [${S.bounds.map(value => Math.round(value * 100) / 100).join(", ")}]`;
    $("coverageInfo").replaceChildren(pill(`补丁覆盖 ${snapshot.covered} 个引用`, snapshot.covered ? "good" : ""), " ", pill(`沿用原版 ${snapshot.fallbacks}`, ""),
      ...(snapshot.missing ? [" ", pill(`缺失 ${snapshot.missing}`, "bad")] : []));
    visualSource(info); renderWarnings(); renderActorTrace();
  }
  async function refreshVisuals(info) {
    if (!S.graph || !S.root) { S.revisionInfo = info; visualSource(info); return; }
    S.visualController?.abort();
    const controller = new AbortController(), generation = ++S.visualGeneration;
    S.visualController = controller;
    const context = {token: S.selectionToken, signal: controller.signal, visualGeneration: generation}, graph = S.graph, role = S.role;
    const wasPrepared = S.prepared;
    S.visualRefreshing = true; $("refreshVisuals").disabled = true; $("visualUpdateState").textContent = "正在同步工作区素材…";
    try {
      const stable = await V.stableVisualRevision(info,
        revision => prepareVisualSnapshot(graph, context, revision, (done, total) => {
          if (current(context)) $("visualUpdateState").textContent = `正在同步素材 ${done} / ${total}…`;
        }), () => readRevision(role, controller.signal), () => current(context));
      if (!current(context)) return;
      commitVisualSnapshot(stable.snapshot, stable.revisionInfo, true);
      if (!wasPrepared) {
        prepareActorTrace(); renderFrameStrip(); renderComponents();
        S.loadedNote = S.composition ? `${S.composition.tracks.length} 个演出组件 · ${S.composition.durationMs}ms · 双侧共同时钟`
          : `${S.root.frames.length} 个 ANI 时间步 · 视图范围已固定`;
        $("loadingFrames").textContent = S.loadedNote;
      }
      if (S.root.frames.length) $("emptyState").hidden = true;
      $("visualUpdateState").textContent = "预览已同步";
      updateTransport();
    } catch (error) {
      if (current(context) && error.name !== "AbortError") $("visualUpdateState").textContent = `更新未完成，保留当前预览：${error.message}`;
    } finally {
      if (current(context)) {
        S.visualRefreshing = false; S.visualController = null; S.lastTick = performance.now();
        $("refreshVisuals").disabled = false; draw();
      }
    }
  }
  function checkRevision(force = false) {
    if (document.visibilityState !== "visible") return Promise.resolve();
    if (force) S.forceRevisionCheck = true;
    if (S.revisionCheck) return S.revisionCheck;
    if (S.selectionPreparing || S.currentId && !S.graph) return Promise.resolve();
    const token = S.selectionToken, role = S.role, forced = S.forceRevisionCheck;
    S.forceRevisionCheck = false;
    const job = (async () => {
      try {
        const info = await readRevision(role, S.selectionController?.signal);
        if (token !== S.selectionToken || role !== S.role) return;
        if (forced || !V.sameRevision(S.revisionInfo, info)) await refreshVisuals(info);
        else {
          S.revisionInfo = info; visualSource(info);
          $("visualUpdateState").textContent = S.graph ? "预览已同步" : "可自动同步工作区修改";
        }
      } catch (error) {
        if (token === S.selectionToken && role === S.role && error.name !== "AbortError") $("visualUpdateState").textContent = "版本检查失败，保留当前预览；可手动刷新。";
      } finally {
        if (S.revisionCheck === job) S.revisionCheck = null;
        if (S.forceRevisionCheck && document.visibilityState === "visible") queueMicrotask(() => checkRevision());
      }
    })();
    S.revisionCheck = job; return job;
  }

  async function openAnimation(id, entry = null, retainContext = false, presentation = null, autoplay = false) {
    const token = ++S.selectionToken;
    releaseSelection(); S.selectionController = new AbortController();
    const context = {token, signal: S.selectionController.signal};
    S.currentId = id; S.playing = false; S.prepared = false; S.time = 0; S.manualIndex = 0; S.lastFrameIndex = -1;
    S.selectionPreparing = true; $("refreshVisuals").disabled = true;
    S.camera.fit = true; S.fitBounds = null;
    S.root = null; S.warnings = []; S.lastInspector = ""; S.loadedNote = "";
    S.compositionSpec = presentation;
    if (!retainContext) { S.components = []; S.scene = null; }
    // A skill phase keeps its skill/action-list context, but its ALS scene
    // must describe this ANI rather than a previously selected Start phase.
    S.scene = A.sceneForAnimation(S.scenes, S.scene, id);
    $("emptyState").hidden = true; $("animationTitle").textContent = entry ? label(entry) : "读取 ANI…";
    $("animationPath").textContent = entry?.path || id; $("selectionKind").textContent = `${CATEGORY[entry?.category] || "ANIMATION"} / COMPARE`;
    $("loadingFrames").textContent = "读取 ANI 和对应图层…";
    $("officialMessage").textContent = $("patchedMessage").textContent = "读取中…";
    $("officialMessage").hidden = $("patchedMessage").hidden = false;
    updateTransport(); renderList(); draw();
    try {
      const role = S.role;
      let revisionInfo;
      try { revisionInfo = await readRevision(role, context.signal); }
      catch (error) {
        if (!current(context)) throw cancelled();
        revisionInfo = {role, source: compareSource(role), revision: "unverified", officialRevision: "official", unverified: true};
      }
      if (!current(context)) return;
      visualSource(revisionInfo); $("visualUpdateState").textContent = "正在读取预览素材…";
      const animation = await getAnimation(id, context);
      if (token !== S.selectionToken) return;
      S.root = animation;
      S.resourceActor = entry?.category === "character" || /^character\/(?:gunner|swordman|mage)\/(?:at)?animation\//i.test(animation.path || "");
      $("animationTitle").textContent = entry?.name || animation.name || animation.path?.split("/").pop() || id;
      $("animationPath").textContent = animation.path || entry?.path || id;
      $("patchLabel").textContent = isDoro() ? "Doro 橘子版" : ROLE[S.role].patch;
      document.title = `${$("animationTitle").textContent} · ANI 技能台`;
      const url = new URL(location.href), parameters = {role: S.role, id};
      if (S.skill) parameters.skill = S.skill.id;
      if (S.scene) parameters.scene = S.scene.id;
      url.pathname = "/ani"; url.search = new URLSearchParams(parameters); url.hash = "";
      history.replaceState(null, "", url); $("deepLink").href = url.pathname + url.search;
      const graph = new Map(), warnings = [...(entry?.issues || []), ...animation.issues].map(issueText);
      await loadLayerGraph(animation, graph, warnings, context);
      if (presentation) await pool([...new Set((presentation.tracks || []).map(track => track.animationId).filter(Boolean))], 4,
        async animationId => { await loadLayerGraph(await getAnimation(animationId, context), graph, warnings, context); });
      if (token !== S.selectionToken) return;
      S.graph = graph;
      if (presentation) {
        S.composition = P.normalize(presentation, graph);
        if (!S.composition.tracks.length) throw new Error("演出没有已确定时间和坐标的可播放组件");
        warnings.push(...S.composition.issues.map(issueText));
        S.root = {...animation, kind: "skill-presentation", frames: S.composition.frames, timeline: S.composition.timeline};
        $("animationTitle").textContent = label(S.skill);
        $("animationPath").textContent = presentation.name || "人物 · 武器 · 技能组合";
        $("selectionKind").textContent = "技能组合";
        document.title = `${label(S.skill)} · ANI 技能台`;
        const parameters = new URLSearchParams({role: S.role, skill: S.skill.id, presentation: presentation.id});
        const growtype = $("growtype")?.value;
        if (growtype && growtype !== "all") parameters.set("growtype", growtype);
        const href = "/ani?" + parameters;
        history.replaceState(null, "", href); $("deepLink").href = href;
      }
      for (const item of graph.values()) {
        warnings.push(...item.issues.map(issueText));
        if (item.unsupportedTags?.length) warnings.push(`未还原标签 ${item.path}: ${item.unsupportedTags.map(issueText).join("、")}`);
        if (item.layerEvents?.length && item.timeline.loopStartMs > 0) warnings.push("ALS 在非零循环起点跨周期保留实例的规则未核实；当前按父循环时间重放图层事件。");
        if (item.layerEvents?.some(event => event.type === "add" && event.inheritEffects !== false)
            && item.frames.some(frame => frame.rgba.some(value => value !== 255) || frame.blendInfo.operation !== "source-over")) {
          warnings.push("普通 ALS ADD 的父附加效果继承尚未核实；当前子层使用自身 RGBA / 混合。NONE EFFECT ADD 已按独立效果显示。");
        }
      }
      if (!S.root.frames.length) warnings.push("这个 ANI 没有可播放时间步。");
      if (!S.root.timeline.playable) warnings.push("此 ANI 总 DELAY 为 0ms，自动播放已禁用，可逐帧查看每个瞬时时间步。");
      S.baseWarnings = [...new Set(warnings)];
      const stable = await V.stableVisualRevision(revisionInfo,
        info => prepareVisualSnapshot(graph, context, info, (done, total) => {
          if (current(context)) $("loadingFrames").textContent = `固定整段共同视图范围 · 已读取 ${done} / ${total} 个 IMG 几何表`;
        }), () => revisionInfo.unverified ? Promise.resolve(revisionInfo) : readRevision(role, context.signal), () => current(context));
      if (!current(context)) return;
      commitVisualSnapshot(stable.snapshot, stable.revisionInfo, false);
      prepareActorTrace();
      S.loadedNote = S.composition ? `${S.composition.tracks.length} 个演出组件 · ${S.composition.durationMs}ms · 双侧共同时钟`
        : `${animation.frames.length} 个 ANI 时间步 · ${graph.size > 1 ? `${graph.size} 个明确关联动画 · ` : ""}视图范围已固定`;
      $("loadingFrames").textContent = S.loadedNote;
      const source = S.sources.find(item => item.id === animation.sourceId);
      $("sourceInfo").textContent = `${source?.label || animation.sourceId || "PVF 来源未标注"}\n${animation.path || ""}`;
      if (source?.sha256) $("sourceInfo").append(make("p", {className: "mono small", textContent: `PVF SHA256 ${source.sha256}`}));
      if (!S.root.frames.length) showEmpty("这个 ANI 没有可播放时间步", "原始文件可能为空或尚未完成解析，请查看右侧来源和还原说明。");
      $("visualUpdateState").textContent = revisionInfo.unverified ? "版本未核实；连接恢复后自动重试" : "预览已同步";
      $("loop").checked = S.composition ? isDoro() : typeof animation.loop === "boolean" ? animation.loop : true;
      renderFrameStrip(); renderComponents(); renderWarnings(); updateTransport(); draw();
      if (autoplay && S.root.timeline.playable) togglePlay();
    } catch (error) {
      if (token !== S.selectionToken) return;
      $("loadingFrames").textContent = "动画读取失败";
      S.warnings = [error.message]; renderWarnings(); showEmpty("无法读取这个 ANI", error.message);
      $("officialMessage").textContent = $("patchedMessage").textContent = "资源未还原";
    } finally {
      if (token === S.selectionToken) {
        S.selectionPreparing = false; $("refreshVisuals").disabled = false;
        if (S.forceRevisionCheck) queueMicrotask(() => checkRevision());
      }
    }
  }

  function renderWarnings() {
    const messages = [...new Set(S.warnings.map(issueText))];
    $("warningsCard").hidden = !messages.length;
    $("warnings").replaceChildren(...messages.slice(0, 30).map(text => make("li", {textContent: text})));
    if (messages.length > 30) $("warnings").append(make("li", {textContent: `另有 ${messages.length - 30} 条资源诊断；逐帧详情保留对应路径。`}));
  }

  function renderFrameStrip() {
    $("frameStrip").replaceChildren(...(S.root?.frames || []).map((frame, index) => {
      const button = make("button", {type: "button", className: frame.delayMs === 0 ? "instant" : "",
        title: `ANI 帧 ${index} · ${frame.imagePath || "无IMAGE"} #${frame.imageIndex ?? "—"}`},
      String(index), make("span", {textContent: `${frame.delayMs}ms`}));
      button.addEventListener("click", () => selectFrame(index)); return button;
    }));
  }

  function selectFrame(index) {
    if (!S.root) return;
    const selected = A.seekFrame(S.root.timeline, index);
    S.playing = false; S.time = selected.timeMs; S.manualIndex = selected.index; S.traceSelection = null;
    updateTransport(); draw();
  }

  function seekTime(time) {
    if (!S.root || !Number.isFinite(time) || time < 0) return;
    S.playing = false; S.manualIndex = null; S.traceSelection = null;
    S.time = Math.min(time, S.root.timeline.durationMs);
    if (isDoro()) {
      const url = new URL(location.href);
      url.searchParams.set("t", S.time);
      history.replaceState(null, "", url); $("deepLink").href = url.pathname + url.search;
    }
    updateTransport(); draw();
  }

  function currentSample() {
    if (S.root && S.composition) {
      const clock = S.manualIndex === null ? A.frameAt(S.root.timeline, S.time, $("loop").checked)
        : A.seekFrame(S.root.timeline, S.manualIndex);
      const layers = V.selectedLayers(S.composition, S.graph, clock.timeMs, S.traceSelection);
      const primary = layers.find(item => S.composition.tracks.find(track => track.id === item.instance)?.role === "actor") || layers[0];
      return {...(primary?.sample || {}), ...clock, frame: primary?.sample.frame || null,
        animation: primary?.animation, animationFrameIndex: primary?.sample.index, composition: true};
    }
    return S.root ? A.sampleAnimation(S.root, S.time, $("loop").checked, S.manualIndex) : {index: -1, frame: null, timeMs: 0};
  }

  function layersAt(time, manualIndex = null) {
    if (!S.root || !S.prepared) return [];
    if (S.composition) return V.selectedLayers(S.composition, S.graph,
      A.resolveTime(S.root.timeline, time, $("loop").checked).timeMs, S.traceSelection);
    return collectLayers(S.root, time, $("loop").checked, manualIndex);
  }

  function togglePlay() {
    if (!S.root?.timeline.playable || !S.prepared) return;
    if (S.playing) { S.time = currentSample().timeMs; S.playing = false; }
    else {
      if (S.manualIndex !== null) S.time = S.root.timeline.starts[S.manualIndex] || 0;
      if (S.time >= S.root.timeline.durationMs) S.time = 0;
      S.manualIndex = null; S.traceSelection = null; S.playing = true; S.lastTick = performance.now();
    }
    updateTransport(); draw();
  }

  function updateTransport() {
    const enabled = S.prepared && Boolean(S.root?.frames.length);
    for (const id of ["previousFrame", "nextFrame", "restart"]) $(id).disabled = !enabled;
    $("play").disabled = !enabled || !S.root.timeline.playable;
    $("play").textContent = S.playing ? "暂停" : "播放";
    $("timeline").disabled = !enabled || !S.root.timeline.playable;
    $("timeline").max = S.root?.timeline.durationMs || 1;
  }

  function imageFor(metadata) {
    if (!metadata || metadata.ok === false) return null;
    const url = metadata.imageUrl;
    const cached = S.images.get(url); if (cached) return cached;
    if (!S.imageRequests.has(url) && !S.imageErrors.has(url)) {
      const token = S.selectionToken;
      const promise = new Promise((resolve, reject) => {
        S.imageQueue.push({cancel: () => reject(cancelled()), run: () => new Promise(done => {
          const image = new Image(); image.decoding = "async";
          let settled = false, timeout;
          const finish = (error) => {
            if (settled) return; settled = true; clearTimeout(timeout); S.imageCancellations.delete(cancel);
            image.onload = image.onerror = null;
            if (error) { image.src = ""; reject(error); } else resolve(image);
            done();
          };
          const cancel = () => finish(cancelled());
          S.imageCancellations.add(cancel);
          image.onload = () => finish(); image.onerror = () => finish(new Error("PNG 无法读取"));
          timeout = setTimeout(() => finish(new Error("PNG 读取超时")), 30000); image.src = url;
        })});
      }).then(image => { S.images.set(url, image, image.naturalWidth * image.naturalHeight); if (token === S.selectionToken) draw(); })
        .catch(error => { if (error.name !== "AbortError") S.imageErrors.set(url, error.message); if (token === S.selectionToken) draw(); })
        .finally(() => { if (S.imageRequests.get(url) === promise) S.imageRequests.delete(url); });
      S.imageRequests.set(url, promise);
      pumpImages();
    }
    return null;
  }

  function pumpImages() {
    while (S.activeImages < 6 && S.imageQueue.length) {
      S.activeImages++;
      S.imageQueue.shift().run().finally(() => { S.activeImages--; pumpImages(); });
    }
  }

  function layersReady(layers) {
    let ready = true;
    for (const item of layers) for (const source of ["official", compareSource()]) {
      const metadata = S.metadata.get(keyFor(item.sample.frame, source));
      if (metadata?.ok === false || !metadata) continue;
      if (!imageFor(metadata) && !S.imageErrors.has(metadata.imageUrl)) ready = false;
    }
    return ready;
  }

  function tintedImage(image, metadata, rgba) {
    const color = rgba.map(value => Math.round(value));
    if (color.every(value => value === 255)) return image;
    const key = metadata.imageUrl + "|" + color.join(",");
    const cached = S.tinted.get(key); if (cached) return cached;
    const canvas = document.createElement("canvas"); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    const ctx = canvas.getContext("2d", {willReadFrequently: true}); ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
    pixels.data.set(A.tintPixels(pixels.data, color)); ctx.putImageData(pixels, 0, 0);
    return S.tinted.set(key, canvas, canvas.width * canvas.height);
  }

  function collectLayers(animation, time, looping, manualIndex = null, chain = [], instance = "parent") {
    if (chain.includes(animation.id) || chain.length > 8) return [];
    const sample = A.sampleAnimation(animation, time, looping, manualIndex);
    if (!sample.frame) return [];
    const ordered = [{animation, sample, layer: 0, instance}];
    const eventClock = looping && animation.timeline.playable ? sample.timeMs : Math.max(0, time);
    for (const event of A.activeLayers(animation, eventClock, sample.index)) {
      const child = S.graph?.get(event.animationId);
      if (!child) continue;
      ordered.push({child, event, layer: Number(event.layer) || 0});
    }
    ordered.sort((a, b) => a.layer - b.layer);
    const result = [];
    for (const item of ordered) {
      if (item.child) result.push(...collectLayers(item.child, item.event.elapsedMs,
        item.child.loop === true, null, [...chain, animation.id], `${instance}/${item.event.uniqueName}`));
      else result.push(item);
    }
    return result;
  }

  function background(ctx, width, height) {
    const mode = $("background").value;
    ctx.fillStyle = ({dark: "#202329", light: "#dddddd", green: "#28553d"})[mode] || "#30343c";
    ctx.fillRect(0, 0, width, height);
    if (mode === "checker") {
      ctx.fillStyle = "#373c45";
      for (let y = 0; y < height; y += 16) for (let x = 0; x < width; x += 16) if (((x / 16 + y / 16) & 1) === 0) ctx.fillRect(x, y, 16, 16);
    }
  }

  function drawCanvas(canvas, sources, layers) {
    const bounds = canvas.getBoundingClientRect(), width = Math.max(1, bounds.width), height = Math.max(1, bounds.height);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr);
    }
    const ctx = canvas.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); background(ctx, width, height);
    const view = V.view(S.camera, width, height);
    const statuses = [];
    for (const {source, opacity} of sources) {
      let missing = 0, loading = 0, patched = 0, fallback = 0;
      for (const item of layers) {
        const frame = item.sample.frame;
        if (!frame.imagePath) continue; // A declared image-less timing step is not a missing archive resource.
        const metadata = S.metadata.get(keyFor(frame, source));
        if (!metadata || metadata.ok === false) { missing++; continue; }
        if (metadata.patched) patched++; else if (source !== "official") fallback++;
        const image = imageFor(metadata);
        if (!image) { if (S.imageErrors.has(metadata.imageUrl)) missing++; else loading++; continue; }
        A.drawFrame(ctx, tintedImage(image, metadata, frame.rgba), frame, metadata, view, opacity, item.offset);
      }
      statuses.push({source, missing, loading, patched, fallback});
    }
    const ox = view.x, oy = view.y;
    if (ox >= 0 && ox <= width && oy >= 0 && oy <= height) {
      ctx.strokeStyle = "#7fb0ff99"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(ox - 5, oy); ctx.lineTo(ox + 5, oy); ctx.moveTo(ox, oy - 5); ctx.lineTo(ox, oy + 5); ctx.stroke();
    }
    ctx.fillStyle = $("background").value === "light" ? "#545963" : "#a6adba";
    ctx.font = "10px Consolas,monospace"; ctx.fillText(`world 0,0 · ${view.scale.toFixed(2)} px/unit`, 10, height - 10);
    return statuses;
  }

  function displayStatus(id, messageId, status) {
    if (!status) return;
    const node = $(id), message = $(messageId);
    node.textContent = status.missing ? `缺失 ${status.missing} 层` : status.loading ? "加载图像…" : status.source === "official" ? "原版" : status.patched ? `补丁 ${status.patched} 层` : "沿用原版";
    node.className = `pill ${status.missing ? "bad" : status.patched ? "good" : status.fallback ? "warn" : ""}`;
    message.hidden = !status.missing && !status.loading;
    message.textContent = status.missing ? `${status.missing} 个图层资源缺失或尚未还原\n已绘制其余可用图层` : "图像加载中…";
  }

  function inspector(sample, layers) {
    const frame = sample.frame;
    if (!frame) return;
    const official = S.metadata.get(keyFor(frame, "official")), patched = S.metadata.get(keyFor(frame, compareSource()));
    const info = [
      [sample.composition ? "技能时间步" : "时间步", `${sample.index} / ${S.root.frames.length - 1}${sample.interpolated ? " · 线性插值" : ""}`],
      ...(sample.composition ? [["当前动作", sample.animation?.name || sample.animation?.path || ""], ["动作帧", String(sample.animationFrameIndex ?? "—")]] : []),
      ["IMAGE", frame.imagePath || "无图像引用"], ["IMG 帧", `0基 ${frame.imageIndex ?? "—"} / 工具1基 ${frame.imageIndex === null || frame.imageIndex === undefined ? "—" : Number(frame.imageIndex) + 1}`],
      ["DELAY", `${frame.delayMs} ms${frame.delayMissing ? "（预览缺省，原值未确定）" : frame.delayMs === 0 ? "（瞬时帧）" : ""}`],
      ["IMAGE POS", `${frame.x.toFixed(3)}, ${frame.y.toFixed(3)}`],
      ["IMG 偏移", `${official?.x ?? "?"}, ${official?.y ?? "?"}`],
      ["补丁偏移", `${patched?.x ?? "?"}, ${patched?.y ?? "?"}`],
      ["RATE", `${frame.scaleX.toFixed(4)} × ${frame.scaleY.toFixed(4)}`],
      ["ROTATE", `${frame.rawRotation} ${frame.rotationUnit}`],
      ["RGBA", frame.rgba.map(value => Math.round(value)).join(", ")],
      ["FLIP", `${frame.flipX ? "X" : "—"} / ${frame.flipY ? "Y" : "—"}`],
      ["混合", `${frame.blendInfo.raw} → ${frame.blendInfo.operation}`],
      ["活动图层", layers.map(item => isDoro()
        ? `${item.instance}: ANI ${item.sample.index} / IMG ${item.sample.frame?.imageIndex ?? "—"}`
        : `${item.instance}:帧${item.sample.index}`).join(" · ") || "无"],
      ["来源", `${official?.effectiveSource || "official"} / ${patched?.effectiveSource || patched?.source || compareSource()}`]
    ];
    const signature = JSON.stringify(info);
    if (signature === S.lastInspector) return;
    S.lastInspector = signature;
    $("frameInfo").replaceChildren(...info.flatMap(([name, value]) => [make("dt", {textContent: name}), make("dd", {textContent: value})]));
    $("rawFields").textContent = JSON.stringify((sample.animation?.frames[sample.animationFrameIndex] || S.root.frames[sample.index])?.rawFields || {}, null, 2);
  }

  function draw() {
    syncCamera();
    const sample = currentSample();
    const layers = layersAt(S.time, S.manualIndex);
    actorMarkers(layers, sample.timeMs || 0);
    const sources = S.overlay ? [{source: "official", opacity: 1}, {source: compareSource(), opacity: Number($("overlayOpacity").value)}] : [{source: "official", opacity: 1}];
    const official = drawCanvas($("officialCanvas"), sources, layers);
    if (S.prepared) displayStatus("officialStatus", "officialMessage", official[0]);
    if (!S.overlay) {
      const patched = drawCanvas($("patchedCanvas"), [{source: compareSource(), opacity: 1}], layers);
      if (S.prepared) displayStatus("patchedStatus", "patchedMessage", patched[0]);
    } else if (S.prepared && official[1]?.missing) displayStatus("officialStatus", "officialMessage", official[1]);
    if (S.root) {
      $("frameCounter").textContent = `${sample.index + 1} / ${S.root.frames.length}`;
      $("clock").textContent = `${Math.round(sample.timeMs)} / ${S.root.timeline.durationMs} ms`;
      $("timeline").value = sample.timeMs;
      if (sample.index !== S.lastFrameIndex) {
        if (S.lastFrameIndex >= 0) $("frameStrip").children[S.lastFrameIndex]?.setAttribute("aria-current", "false");
        S.lastFrameIndex = sample.index;
        $("frameStrip").children[sample.index]?.setAttribute("aria-current", "true");
      }
      if (sample.frame) inspector(sample, layers);
      // Cache only the current and immediately following images. All-frame
      // metadata supplies stable bounds without retaining whole image sets.
      const next = S.root.frames[Math.min(sample.index + 1, S.root.frames.length - 1)];
      if (S.composition) layersReady(layersAt(S.time + 35));
      else if (next) for (const source of ["official", compareSource()]) imageFor(S.metadata.get(keyFor(next, source)));
    } else $("frameCounter").textContent = "— / —";
  }

  function tick(now) {
    if (S.playing && S.root && !S.visualRefreshing) {
      const targetTime = S.time + Math.max(0, now - S.lastTick) * S.speed;
      const upcoming = layersAt(targetTime);
      if (layersReady(upcoming)) { S.time = targetTime; $("loadingFrames").textContent = S.loadedNote; }
      else $("loadingFrames").textContent = "等待对应图像缓存；两侧时钟同步停留，加载后继续。";
      const state = A.frameAt(S.root.timeline, S.time, $("loop").checked);
      if (state.ended) { S.time = state.timeMs; S.playing = false; updateTransport(); }
      draw();
    }
    S.lastTick = now; requestAnimationFrame(tick);
  }

  $("browseResources").addEventListener("click", () => {
    setMode("resources"); const state = B.getState(); S.query = state.query; S.category = state.category; loadCatalog();
  });
  async function changeRole(role) {
    S.selectionToken++; releaseSelection(); S.role = role; S.skill = null; S.scene = null; S.root = null; S.currentId = null; S.prepared = false; S.playing = false; S.presentation = null; S.compositionSpec = null;
    S.entries = []; S.skills = []; S.scenes = []; S.metadataRole = null; S.names.clear(); S.query = ""; S.category = ""; $("search").value = "";
    $("componentsCard").hidden = true; $("warningsCard").hidden = true; $("emptyState").hidden = true;
    $("animationTitle").textContent = "选择一个技能或动画"; $("animationPath").textContent = "";
    S.revisionInfo = null; $("previewSource").textContent = "补丁预览：读取版本…"; $("visualUpdateState").textContent = "";
    history.replaceState(null, "", "/ani?" + new URLSearchParams({role: S.role}));
    updateTransport(); draw(); await loadCatalog(); checkRevision();
  }
  B.init({
    onRoleChange: changeRole,
    onSkillSelect: skill => selectSkill(skill),
    onAnimationSelect: entry => { S.skill = null; S.scene = null; S.presentation = null; openAnimation(entry.id, entry); },
    onModeChange: (mode, state) => {
      S.mode = mode; S.query = mode === "resources" ? state.q || state.query || "" : "";
      if (mode === "resources") { S.category = state.category || ""; loadCatalog(); }
    },
    onResourceFilter: ({q, category}) => { S.query = q; S.category = category; loadCatalog(); },
    onLoadMore: () => loadCatalog(true),
    onFilterChange: state => {
      const url = new URL(location.href);
      if (state.growtype && state.growtype !== "all") url.searchParams.set("growtype", state.growtype);
      else url.searchParams.delete("growtype");
      history.replaceState(null, "", url); $("deepLink").href = url.pathname + url.search;
    }
  });
  $("reload").addEventListener("click", async () => {
    $("reload").disabled = true;
    const role = S.role;
    try { S.metadataRole = null; await loadCatalog(); if (role === S.role) await checkRevision(true); }
    finally { $("reload").disabled = false; }
  });
  $("refreshVisuals").addEventListener("click", () => checkRevision(true));
  setInterval(() => { if (document.visibilityState === "visible") checkRevision(); }, 2000);
  window.addEventListener("focus", () => checkRevision());
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") checkRevision(); });
  $("play").addEventListener("click", togglePlay);
  $("previousFrame").addEventListener("click", () => moveFrame(-1));
  $("nextFrame").addEventListener("click", () => moveFrame(1));
  $("restart").addEventListener("click", () => selectFrame(0));
  $("timeline").addEventListener("input", () => { S.playing = false; S.manualIndex = null; S.traceSelection = null; S.time = Number($("timeline").value); updateTransport(); draw(); });
  $("speed").addEventListener("change", () => { S.speed = Number($("speed").value); });
  $("loop").addEventListener("change", draw);
  for (const id of ["background", "overlayOpacity", "showActorFrames"]) $(id).addEventListener("input", draw);
  $("zoom").addEventListener("input", () => zoomCenter(Math.exp(Number($("zoom").value) / 100)));
  percentInput = V.bindPercentInput($("zoomPercent"), {readScale: () => S.camera.scale, onScale: zoomCenter});
  $("zoomOut").addEventListener("click", () => zoomCenter(S.camera.scale / Math.SQRT2));
  $("zoomIn").addEventListener("click", () => zoomCenter(S.camera.scale * Math.SQRT2));
  $("fitView").addEventListener("click", fitView);
  $("actualSize").addEventListener("click", () => zoomCenter(1));
  $("actorTrace").addEventListener("toggle", renderActorTrace);
  $("traceMore").addEventListener("click", () => { S.traceLimit += 120; renderActorTrace(); });
  for (const canvas of [$("officialCanvas"), $("patchedCanvas")]) {
    let drag = null;
    canvas.tabIndex = 0; canvas.title = "滚轮以指针为中心缩放；拖动平移；双击适应。两侧同步。";
    canvas.addEventListener("wheel", event => {
      if (!S.prepared || !Number.isFinite(event.deltaY) || !event.deltaY) return;
      event.preventDefault();
      const rect = canvas.getBoundingClientRect();
      S.camera = V.zoomAt(S.camera, V.wheelScale(S.camera, event.deltaY, event.deltaMode, rect.height),
        rect.width, rect.height, event.clientX - rect.left, event.clientY - rect.top); draw();
    }, {passive: false});
    canvas.addEventListener("pointerdown", event => {
      if (!S.prepared || event.button !== 0) return;
      event.preventDefault(); canvas.focus({preventScroll: true});
      drag = {id: event.pointerId, x: event.clientX, y: event.clientY};
      canvas.setPointerCapture(event.pointerId); canvas.classList.add("panning");
    });
    canvas.addEventListener("pointermove", event => {
      if (!drag || drag.id !== event.pointerId) return;
      S.camera = V.pan(S.camera, event.clientX - drag.x, event.clientY - drag.y);
      drag.x = event.clientX; drag.y = event.clientY; draw();
    });
    const endDrag = event => {
      if (drag && drag.id === event.pointerId) {
        drag = null; canvas.classList.remove("panning");
        if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
      }
    };
    canvas.addEventListener("pointerup", endDrag); canvas.addEventListener("pointercancel", endDrag); canvas.addEventListener("lostpointercapture", endDrag);
    canvas.addEventListener("dblclick", event => { if (S.prepared) { event.preventDefault(); fitView(); } });
  }
  $("weapon").addEventListener("change", () => S.currentId && openAnimation(S.currentId, null, true, S.compositionSpec, S.playing));
  function comparisonMode(overlay) {
    S.overlay = overlay; $("stage").classList.toggle("overlay", overlay); $("patchedFigure").hidden = overlay;
    $("overlayField").hidden = !overlay; $("splitMode").setAttribute("aria-pressed", String(!overlay)); $("overlayMode").setAttribute("aria-pressed", String(overlay)); draw();
  }
  $("splitMode").addEventListener("click", () => comparisonMode(false));
  $("overlayMode").addEventListener("click", () => comparisonMode(true));
  document.addEventListener("keydown", event => {
    if (event.target.closest("input,select,textarea,button,a") || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.code === "Space") { event.preventDefault(); togglePlay(); }
    if (S.root && ["ArrowLeft", "ArrowRight", "Home"].includes(event.key)) {
      event.preventDefault(); if (event.key === "Home") selectFrame(0); else moveFrame(event.key === "ArrowLeft" ? -1 : 1);
    }
    if (event.key === "0") { event.preventDefault(); fitView(); }
    if (event.key === "1") { event.preventDefault(); zoomCenter(1); }
  });
  new ResizeObserver(draw).observe($("stage"));
  function restoreTrace(query) {
    const selected = S.trace.find(entry => entry.key === query.get("trace"));
    if (selected) return seekTrace(selected, false);
    const time = query.has("t") ? Number(query.get("t")) : NaN;
    seekTime(time);
  }
  async function init() {
    const query = new URLSearchParams(location.search);
    S.role = ROLE[query.get("role")] ? query.get("role") : "gunner_at"; $("role").value = S.role;
    setMode(query.get("id") ? "resources" : "skills");
    await loadCatalog();
    if (query.has("growtype")) B.setSelection({growtype: query.get("growtype")});
    const wantedSkill = S.skills.find(skill => skill.id === query.get("skill"));
    const wantedScene = S.scenes.find(scene => scene.id === query.get("scene"));
    if (wantedSkill || wantedScene) {
      S.skill = wantedSkill || null; S.scene = wantedScene || null;
      if (wantedSkill) setMode("skills");
      if (wantedSkill && !wantedScene) {
        const option = [wantedSkill.composition, ...(wantedSkill.presentationOptions || [])].find(item => item?.id === query.get("presentation"));
        if (option) await openAnimation(option.primaryAnimationId || option.tracks[0]?.animationId, null, true, option, option.comparisonSource === "doro" && !query.has("t"));
        else await selectSkill(wantedSkill);
        restoreTrace(query); requestAnimationFrame(tick); return;
      }
      const id = query.get("id") || wantedScene?.parentAnimationId || wantedScene?.components?.[0]?.animationId || wantedSkill?.animationIds?.[0];
      if (id) await openAnimation(id, null, true);
      else if (wantedSkill) await selectSkill(wantedSkill);
    }
    else if (query.get("id")) await openAnimation(query.get("id"));
    else if (!S.skills.some(skill => skill.animationIds?.length) && S.entries.length) {
      setMode("resources");
      const first = S.entries.find(entry => entry.frameCount > 1 && entry.durationMs > 0 && entry.supported !== false) || S.entries[0];
      await openAnimation(first.id, first);
    }
    restoreTrace(query);
    // Keep the profession/job picker ready; user chooses the skill to play.
    requestAnimationFrame(tick);
  }
  init();
})();
