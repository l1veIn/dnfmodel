/* Skill navigation only; the host owns API requests and the shared player. */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.AniBrowser = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";
  const CATEGORY = {character: "角色动作", effect: "特效", summon: "召唤物 / 对象", weapon: "武器"};
  const B = {role: "gunner_at", mode: "skills", growtype: "all", kind: "active", query: "", category: "",
    roles: [], skills: [], entries: [], total: 0, more: false, notes: [], coverage: null, selectedSkillId: null,
    selectedAnimationId: null, expanded: new Set(), collapsed: new Set(), callbacks: {}, initialized: false, listeners: [], iconErrors: new Map()};
  let searchTimer;
  const nameOf = skill => skill.displayName || skill.name || skill.originalName || "未命名技能";
  const kindOf = skill => ["active", "passive"].includes(skill.kind) ? skill.kind : "unknown";
  const numbers = values => (Array.isArray(values) ? values : []).map(Number).filter(Number.isFinite);
  const commonOf = skill => typeof skill.commonSkill === "boolean" ? skill.commonSkill : numbers(skill.growtypes).includes(0);

  function jobsForRole(role) {
    const jobs = new Map();
    const names = role?.growtypeNames || {};
    for (const [index, value] of Object.entries(names)) {
      if (!Number.isFinite(Number(index))) continue;
      const name = typeof value === "object" ? value.displayName || value.name || value.label : value;
      if (name) jobs.set(String(Number(index)), {id: String(Number(index)), name: String(name)});
    }
    for (const item of role?.jobs || []) {
      const id = item.growtype ?? item.id;
      if (id === null || id === undefined || !Number.isFinite(Number(id))) continue;
      const name = item.displayName || item.name || jobs.get(String(Number(id)))?.name;
      if (name) jobs.set(String(Number(id)), {id: String(Number(id)), name: String(name)});
    }
    return [...jobs.values()].sort((a, b) => Number(a.id) - Number(b.id));
  }

  function membership(skill, growtype) {
    const ids = numbers(skill.growtypes), learned = numbers(skill.learnableGrowtypes), common = commonOf(skill);
    const unknown = !common && !ids.length && !learned.length;
    if (growtype === "all") return "match";
    if (growtype === "unknown") return unknown ? "match" : "none";
    if (unknown) return "unknown";
    return common || ids.includes(Number(growtype)) || learned.includes(Number(growtype)) ? "match" : "none";
  }

  function previewable(skill) {
    if (typeof skill.previewable === "boolean") return skill.previewable;
    return Boolean(skill.animationIds?.length || skill.composition?.primaryAnimationId || skill.composition?.parentAnimationId
      || skill.composition?.phases?.length || skill.composition?.layers?.length || skill.composition?.components?.length);
  }

  function matchesQuery(skill, query) {
    const text = query.trim().toLocaleLowerCase();
    return !text || [skill.displayName, skill.name, skill.originalName, skill.name2, skill.path, skill.skillId]
      .some(value => String(value ?? "").toLocaleLowerCase().includes(text));
  }

  function iconState(skill, failed = false) {
    const icon = skill.icon || {};
    if (icon.empty === true) return {kind: "empty", text: "空图", title: "原包图标为透明占位"};
    if (failed || icon.available === false || skill.iconStatus === "missing")
      return {kind: "missing", text: "缺图", title: failed ? "技能图标读取失败" : "源技能图标缺失或不可读取"};
    if (icon.available === true && skill.iconUrl) return {kind: "image", url: skill.iconUrl};
    return {kind: "unknown", text: "待图", title: "图标元数据尚未就绪"};
  }

  function groupOpen(key, options = {}) {
    return Boolean(options.query?.trim()) || Boolean(options.selected) || Boolean(options.expanded?.has(key))
      || key === "pending" && !options.collapsed?.has(key);
  }

  function groupSkills(skills, filter) {
    const groups = {ready: [], candidate: [], pending: [], unknownMembership: [], unknownKind: []};
    for (const skill of skills) {
      if (skill.role && skill.role !== filter.role || !matchesQuery(skill, filter.query || "")) continue;
      const member = membership(skill, filter.growtype || "all"), kind = kindOf(skill);
      if (member === "none" || filter.kind !== "all" && kind !== "unknown" && kind !== filter.kind) continue;
      if (member === "unknown") groups.unknownMembership.push(skill);
      else if (filter.kind !== "all" && kind === "unknown") groups.unknownKind.push(skill);
      else if (skill.candidate === true || skill.status === "candidate" || skill.presentationStatus === "candidate") groups.candidate.push(skill);
      else if (kind === "passive" || previewable(skill)) groups.ready.push(skill);
      else groups.pending.push(skill);
    }
    if (filter.kind === "all") groups.ready.sort((a, b) => Number(kindOf(a) === "passive") - Number(kindOf(b) === "passive"));
    return groups;
  }

  function state() {
    return {role: B.role, mode: B.mode, growtype: B.growtype, kind: B.kind, query: B.query, category: B.category};
  }
  const $ = id => root.document.getElementById(id);
  const element = (tag, properties = {}, ...children) => {
    const node = Object.assign(root.document.createElement(tag), properties); node.append(...children); return node;
  };
  function listen(node, event, callback) {
    node.addEventListener(event, callback); B.listeners.push(() => node.removeEventListener(event, callback));
  }
  function chip(text, type = "") { return element("span", {className: `skill-chip ${type}`, textContent: text}); }
  function iconFor(skill) {
    const url = skill.iconUrl;
    const slot = element("span", {className: "skill-icon", ariaHidden: "true"});
    function placeholder(status) {
      slot.classList.add("missing", status.kind); slot.title = status.title;
      slot.replaceChildren(element("span", {textContent: status.text}));
    }
    const status = iconState(skill, B.iconErrors.has(url));
    if (status.kind !== "image") { placeholder(status); return slot; }
    const image = element("img", {src: url, alt: "", loading: "lazy", decoding: "async", width: 40, height: 40});
    image.addEventListener("error", () => {
      B.iconErrors.set(url, true);
      while (B.iconErrors.size > 128) B.iconErrors.delete(B.iconErrors.keys().next().value);
      placeholder(iconState(skill, true));
    }, {once: true});
    slot.append(image); return slot;
  }

  function skillButton(skill) {
    const kind = kindOf(skill), canPlay = previewable(skill);
    const text = element("span", {className: "skill-copy"});
    text.append(element("span", {className: "skill-name", textContent: nameOf(skill)}));
    const detail = element("span", {className: "skill-subline"});
    detail.append(chip(kind === "active" ? "主动" : kind === "passive" ? "被动" : "类型未标明", kind));
    if (commonOf(skill)) detail.append(chip("通用"));
    if (skill.requiredLevel !== null && skill.requiredLevel !== undefined) detail.append(element("span", {textContent: `Lv.${skill.requiredLevel}`}));
    if (kind !== "passive") detail.append(element("span", {className: canPlay ? "skill-playable" : "skill-pending",
      textContent: canPlay ? "可预览" : "待还原"}));
    else if (!canPlay) detail.append(element("span", {textContent: "属性技能"}));
    text.append(detail);
    const button = element("button", {type: "button", className: "skill-item",
      title: `${nameOf(skill)}${skill.originalName && skill.originalName !== nameOf(skill) ? `（${skill.originalName}）` : ""}\n技能 ${skill.skillId ?? "—"} · ${skill.path || ""}`}, iconFor(skill), text);
    button.dataset.skillId = skill.id; button.setAttribute("aria-current", String(skill.id === B.selectedSkillId));
    button.addEventListener("click", () => {
      setSelection({skillId: skill.id, animationId: null, reveal: false});
      B.callbacks.onSkillSelect?.(skill, state());
    });
    return button;
  }

  function renderSkills() {
    const groups = groupSkills(B.skills, state()), count = Object.values(groups).reduce((total, items) => total + items.length, 0);
    const nodes = groups.ready.map(skillButton);
    for (const [key, title] of [["candidate", "候选预览"], ["pending", "待还原技能"], ["unknownMembership", "转职归属未标明"], ["unknownKind", "技能类型未标明"]]) {
      const skills = groups[key]; if (!skills.length) continue;
      const details = element("details", {className: "skill-backlog", open: groupOpen(key, {query: B.query, expanded: B.expanded, collapsed: B.collapsed,
        selected: skills.some(skill => skill.id === B.selectedSkillId)})},
        element("summary", {}, element("span", {textContent: title}), element("span", {className: "backlog-count", textContent: String(skills.length)})),
        element("div", {className: "backlog-items"}, ...skills.map(skillButton)));
      details.addEventListener("toggle", () => {
        if (!details.isConnected || B.query.trim()) return;
        if (details.open) { B.expanded.add(key); B.collapsed.delete(key); }
        else { B.expanded.delete(key); B.collapsed.add(key); }
      });
      nodes.push(details);
    }
    if (!count) nodes.push(element("div", {className: "browser-empty"},
      element("strong", {textContent: B.query ? "没有匹配技能" : "此筛选下暂无技能"}),
      element("p", {textContent: "可切换转职、技能类型，或清空搜索。"})));
    $("resourceList").replaceChildren(...nodes);
    const ready = Object.values(groups).flat().filter(skill => kindOf(skill) !== "passive" && previewable(skill)).length;
    $("listCount").textContent = `共 ${count} 个技能 · 可预览 ${ready}`;
    $("loadMore").hidden = true;
    $("catalogNote").textContent = "点击技能即可同步查看原版与补丁；被动技能单独标记。";
  }

  function renderResources() {
    const nodes = []; let group = null;
    for (const entry of B.entries) {
      if (entry.group && entry.group !== group) {
        group = entry.group; nodes.push(element("div", {className: "resource-group", textContent: entry.groupName || entry.group}));
      }
      const button = element("button", {type: "button", className: "resource-item", title: entry.path || ""},
        element("span", {className: "item-line"}, element("span", {className: "item-name", textContent: entry.name || entry.path?.split("/").pop() || "未命名动画"}),
          element("span", {className: `pill ${entry.supported === false ? "warn" : ""}`, textContent: entry.supported === false ? "部分还原" : `${entry.frameCount ?? "?"} 帧`})),
        element("span", {className: "item-path", textContent: `${CATEGORY[entry.category] || "ANI"} · ${entry.path || ""}`}));
      button.dataset.animationId = entry.id; button.setAttribute("aria-current", String(entry.id === B.selectedAnimationId));
      button.addEventListener("click", () => {
        setSelection({skillId: null, animationId: entry.id, reveal: false}); B.callbacks.onAnimationSelect?.(entry, state());
      }); nodes.push(button);
    }
    if (!nodes.length) nodes.push(element("p", {className: "browser-empty muted", textContent: "没有匹配动画。试试其它分类或路径。"}));
    $("resourceList").replaceChildren(...nodes);
    $("listCount").textContent = `已加载 ${B.entries.length} / ${B.total} 个动画`;
    $("loadMore").hidden = !B.more;
    $("catalogNote").textContent = B.category === "summon" ? "含召唤物与有独立动作表的对象；不代表已还原完整技能。" : "辅助查看 ANI、角色动作与对象资源。";
  }

  function renderJobs() {
    const role = B.roles.find(item => item.id === B.role), jobs = jobsForRole(role);
    const unknown = B.skills.filter(skill => membership(skill, "unknown") === "match").length;
    const valid = new Set(["all", ...jobs.map(job => job.id), ...(unknown ? ["unknown"] : [])]);
    if (!valid.has(B.growtype)) B.growtype = "all";
    $("growtype").replaceChildren(element("option", {value: "all", textContent: "全部转职"}),
      ...jobs.map(job => element("option", {value: job.id, textContent: `${job.name}${job.id === "0" ? " · 通用" : ""}`})),
      ...(unknown ? [element("option", {value: "unknown", textContent: `归属未标明（${unknown}）`})] : []));
    $("growtype").value = B.growtype;
  }

  function render() {
    if (!B.initialized) return;
    $("role").value = B.role; $("search").value = B.query;
    $("skillsTab").setAttribute("aria-selected", String(B.mode === "skills"));
    $("resourcesTab").setAttribute("aria-selected", String(B.mode === "resources"));
    $("skillFilters").hidden = B.mode !== "skills"; $("categoryTabs").hidden = B.mode !== "resources";
    $("search").placeholder = B.mode === "skills" ? "搜索技能名称" : "搜索动作或 ANI 路径";
    $("skillKindTabs").querySelectorAll("button").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.kind === B.kind)));
    $("categoryTabs").querySelectorAll("button").forEach(button => { button.disabled = false; button.setAttribute("aria-pressed", String(button.dataset.category === B.category)); });
    renderJobs();
    if (B.mode === "skills") renderSkills(); else renderResources();
  }

  function setMode(mode, notify = false) {
    clearTimeout(searchTimer);
    B.mode = mode === "resources" ? "resources" : "skills"; render();
    if (notify) {
      if (B.callbacks.onModeChange) B.callbacks.onModeChange(B.mode, state());
      else if (B.mode === "resources") B.callbacks.onResourceMode?.(state());
    }
  }

  function setData(data = {}) {
    if (data.role && data.role !== B.role) { B.role = data.role; B.growtype = "all"; B.skills = []; B.entries = []; }
    const roles = data.presentationRoles || data.roles;
    if (roles) B.roles = Array.isArray(roles) ? roles : Object.entries(roles).map(([id, role]) => ({id, ...role}));
    if (data.skills) B.skills = data.skills;
    if (data.entries || data.items) B.entries = data.entries || data.items;
    if (data.total !== undefined) B.total = data.total;
    B.more = data.more ?? B.entries.length < B.total;
    if (data.notes) B.notes = data.notes;
    if (data.presentationCoverage || data.coverage) B.coverage = data.presentationCoverage || data.coverage;
    render();
  }

  function setSelection(selection = {}) {
    const previous = B.selectedSkillId;
    const jobChanged = selection.growtype !== undefined && selection.growtype !== null && String(selection.growtype) !== B.growtype;
    if ("skillId" in selection) B.selectedSkillId = selection.skillId;
    if ("animationId" in selection) B.selectedAnimationId = selection.animationId;
    if (selection.growtype !== undefined && selection.growtype !== null) B.growtype = String(selection.growtype);
    if (!B.initialized) return;
    if (jobChanged) render();
    const selected = B.skills.find(skill => skill.id === B.selectedSkillId);
    if (selection.reveal !== false && selected && previous !== B.selectedSkillId && B.mode === "skills") {
      if (membership(selected, B.growtype) === "none") B.growtype = "all";
      if (B.kind !== "all" && kindOf(selected) !== B.kind) B.kind = "all";
      if (!matchesQuery(selected, B.query)) B.query = "";
      render();
      $("resourceList").querySelector(`[data-skill-id="${CSS.escape(selected.id)}"]`)?.scrollIntoView({block: "nearest"});
    } else $("resourceList").querySelectorAll("[data-skill-id],[data-animation-id]").forEach(button => {
      button.setAttribute("aria-current", String(button.dataset.skillId ? button.dataset.skillId === B.selectedSkillId : button.dataset.animationId === B.selectedAnimationId));
    });
  }

  function init(callbacks = {}) {
    B.callbacks = callbacks;
    if (B.initialized) return API;
    if (!root.document) throw new Error("AniBrowser.init requires a browser document");
    B.initialized = true; B.role = $("role").value || "gunner_at";
    listen($("role"), "change", () => {
      clearTimeout(searchTimer);
      B.role = $("role").value; B.growtype = "all"; B.kind = "active"; B.query = ""; B.category = "";
      B.skills = []; B.entries = []; B.selectedSkillId = null; B.selectedAnimationId = null; render();
      $("listCount").textContent = "读取技能…"; B.callbacks.onRoleChange?.(B.role, state());
    });
    listen($("growtype"), "change", () => { B.growtype = $("growtype").value; render(); B.callbacks.onFilterChange?.(state()); });
    listen($("skillsTab"), "click", () => setMode("skills", true));
    listen($("resourcesTab"), "click", () => setMode("resources", true));
    for (const button of $("skillKindTabs").querySelectorAll("button")) listen(button, "click", () => { B.kind = button.dataset.kind; render(); B.callbacks.onFilterChange?.(state()); });
    for (const button of $("categoryTabs").querySelectorAll("button")) listen(button, "click", () => { B.category = button.dataset.category; render(); B.callbacks.onResourceFilter?.({q: B.query, category: B.category}, state()); });
    listen($("search"), "input", () => {
      B.query = $("search").value.trim(); clearTimeout(searchTimer);
      if (B.mode === "skills") renderSkills();
      else searchTimer = setTimeout(() => B.callbacks.onResourceFilter?.({q: B.query, category: B.category}, state()), 180);
    });
    listen($("loadMore"), "click", () => B.callbacks.onLoadMore?.(state()));
    render(); return API;
  }

  function destroy() { clearTimeout(searchTimer); B.listeners.splice(0).forEach(remove => remove()); B.initialized = false; }
  const API = {init, setData, setSelection, setMode, getState: state, render, destroy,
    jobsForRole, membership, previewable, groupSkills, matchesQuery, iconState, groupOpen};
  return API;
});
