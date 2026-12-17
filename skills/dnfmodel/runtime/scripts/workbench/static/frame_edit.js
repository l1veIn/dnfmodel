(() => {
  const $ = id => document.getElementById(id);
  const dialog = $("frameEditDialog");
  const canvas = $("frameEditCanvas");
  const scroller = $("frameEditScroller");
  const context = canvas.getContext("2d", { willReadFrequently: true });
  const modes = [...dialog.querySelectorAll("[data-frame-edit-mode]")];
  const arrows = { ArrowLeft: [-1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowRight: [1, 0] };
  let active = null;

  const endpoint = ({ pid, slot }) => `/api/p/${encodeURIComponent(pid)}/frame-edit?slot=${slot}`;
  const hex = rgba => "#" + rgba.slice(0, 3).map(value => value.toString(16).padStart(2, "0")).join("");

  function status(message, error = false) {
    const element = $("frameEditStatus");
    element.textContent = message;
    element.classList.toggle("error", error);
  }

  async function request(session, options) {
    const response = await fetch(endpoint(session), { cache: "no-store", ...options });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      if (response.status === 409) throw new Error("本帧已有较新的保存记录。草稿仍在，重新打开本帧可读取新版。");
      throw new Error(data?.error || `请求失败（${response.status}）`);
    }
    if (!data) throw new Error("审核台返回了无法读取的编辑数据。");
    return data;
  }

  function image(url) {
    return new Promise((resolve, reject) => {
      const element = new Image();
      element.onload = () => resolve(element);
      element.onerror = () => reject(new Error("无法读取本帧的图层。"));
      element.src = url;
    });
  }

  async function layerBitmap(record, width, height) {
    const loaded = await image(record.png);
    const surface = document.createElement("canvas");
    surface.width = width;
    surface.height = height;
    const drawing = surface.getContext("2d", { willReadFrequently: true });
    drawing.drawImage(loaded, 0, 0);
    return { ...record, canvas: surface, context: drawing, base: drawing.getImageData(0, 0, width, height),
      bitmap: drawing.createImageData(width, height), head: record.id === "cap_a" || record.id === "cap_b" };
  }

  function draft(session, payload) {
    const patches = new Map();
    for (const layer of session.layers) {
      const rows = payload.pixels?.[layer.id] || [];
      patches.set(layer.id, new Map(rows.map(([x, y, ...rgba]) => [y * session.width + x, rgba])));
    }
    return { offset: [...(payload.offset || [0, 0])], patches };
  }

  function snapshot(session) {
    return { offset: [...session.offset], patches: new Map([...session.patches].map(([name, values]) => [name, new Map(values)])) };
  }

  function serialized(session) {
    return Object.fromEntries([...session.patches].filter(([, values]) => values.size).map(([name, values]) => [name,
      [...values].sort(([left], [right]) => left - right)
        .map(([key, color]) => [key % session.width, Math.floor(key / session.width), ...color])]));
  }

  const draftKey = session => JSON.stringify([session.offset, serialized(session)]);

  function refreshLayers(session) {
    for (const layer of session.layers) {
      layer.bitmap.data.set(layer.base.data);
      for (const [key, rgba] of session.patches.get(layer.id)) layer.bitmap.data.set(rgba, key * 4);
      layer.context.putImageData(layer.bitmap, 0, 0);
    }
  }

  function layerOffset(session, layer) {
    return layer.head ? session.offset : [0, 0];
  }

  function paintScene(session) {
    context.clearRect(0, 0, session.width, session.height);
    if ($("frameEditSource").value === "original") {
      context.drawImage(session.original, 0, 0);
      return;
    }
    for (const layer of session.layers) context.drawImage(layer.canvas, ...layerOffset(session, layer));
  }

  function refreshTools(session) {
    const original = $("frameEditSource").value === "original";
    for (const button of modes) {
      button.disabled = session.saving || (original && button.dataset.frameEditMode !== "pick");
      button.setAttribute("aria-pressed", String(button.dataset.frameEditMode === session.mode));
    }
    $("frameEditHint").textContent = original ? "在原版上取色，切换回新版后改色。" : "自动选择点中的最上层，选定图层还可以给透明处补像素。";
    $("frameEditLayer").disabled = original || session.saving;
    session.dirty = draftKey(session) !== session.savedKey;
    $("frameEditSave").disabled = session.saving || !session.dirty;
    $("frameEditUndo").disabled = session.saving || !session.history.length;
    $("frameEditReset").disabled = session.saving || (session.offset.every(v => v === 0) && [...session.patches.values()].every(layer => !layer.size));
    $("frameEditClose").disabled = session.saving;
    $("frameEditPrevious").disabled = session.saving;
    $("frameEditNext").disabled = session.saving;
    $("frameEditTools").disabled = session.saving;
  }

  function synchronizeOffset(session) {
    [$("frameEditX").value, $("frameEditY").value] = session.offset;
  }

  function remember(session, before) {
    session.history.push(before);
    if (session.history.length > 40) session.history.shift();
  }

  function restore(session, next) {
    session.offset = next.offset;
    session.patches = next.patches;
    refreshLayers(session);
    synchronizeOffset(session);
    paintScene(session);
    refreshTools(session);
  }

  function undo() {
    const session = active;
    if (session?.ready && !session.saving && session.history.length) {
      restore(session, session.history.pop());
      status("已撤销上一步。");
    }
  }

  function moveHead(dx, dy) {
    const session = active;
    if (!session?.ready || !session.movable || session.saving) return;
    if (!Number.isInteger(dx) || !Number.isInteger(dy)) {
      synchronizeOffset(session);
      status("请输入整数像素位移。", true);
      return;
    }
    if (Math.abs(dx) > session.offsetLimit || Math.abs(dy) > session.offsetLimit) {
      synchronizeOffset(session);
      status("头套位移已超出画布。", true);
      return;
    }
    if (dx === session.offset[0] && dy === session.offset[1]) return;
    remember(session, snapshot(session));
    session.offset = [dx, dy];
    synchronizeOffset(session);
    if ($("frameEditSource").value === "original") $("frameEditSource").value = "new";
    paintScene(session);
    refreshTools(session);
    status("头套位移已修改，保存后应用到审核台。");
  }

  function putZoom(session, center) {
    const scale = Number($("frameEditZoom").value);
    canvas.style.width = `${session.width * scale}px`;
    canvas.style.height = `${session.height * scale}px`;
    const surface = $("frameEditSurface");
    surface.style.setProperty("--frame-edit-zoom", `${scale}px`);
    surface.dataset.grid = String($("frameEditGrid").checked && scale >= 3);
    session.zoom = scale;
    if (center) {
      scroller.scrollLeft = center[0] * scale - scroller.clientWidth / 2;
      scroller.scrollTop = center[1] * scale - scroller.clientHeight / 2;
    }
  }

  function centerScene(session) {
    const data = context.getImageData(0, 0, session.width, session.height).data;
    let minX = session.width, minY = session.height, maxX = -1, maxY = -1;
    for (let i = 3; i < data.length; i += 4) {
      if (!data[i]) continue;
      const key = (i - 3) / 4, x = key % session.width, y = Math.floor(key / session.width);
      minX = Math.min(minX, x); maxX = Math.max(maxX, x);
      minY = Math.min(minY, y); maxY = Math.max(maxY, y);
    }
    putZoom(session, maxX < 0 ? [session.width / 2, session.height / 2] : [(minX + maxX + 1) / 2, (minY + maxY + 1) / 2]);
  }

  function pixelPoint(session, event) {
    const rect = canvas.getBoundingClientRect();
    const x = Math.floor((event.clientX - rect.left) * session.width / rect.width);
    const y = Math.floor((event.clientY - rect.top) * session.height / rect.height);
    return [x, y];
  }

  const inside = (session, [x, y]) => x >= 0 && y >= 0 && x < session.width && y < session.height;

  function toLocal(session, layer, point) {
    const [dx, dy] = layerOffset(session, layer);
    return [point[0] - dx, point[1] - dy];
  }

  function topLayer(session, point) {
    for (let i = session.layers.length - 1; i >= 0; i--) {
      const layer = session.layers[i];
      const local = toLocal(session, layer, point);
      if (inside(session, local) && layer.bitmap.data[(local[1] * session.width + local[0]) * 4 + 3]) return layer;
    }
    return null;
  }

  function colorReadout() {
    $("frameEditColorValue").textContent = `${$("frameEditColor").value.toUpperCase()} · A ${$("frameEditAlpha").value}`;
  }

  function brushColor() {
    const value = $("frameEditColor").value;
    const alpha = Math.max(0, Math.min(255, Math.trunc(Number($("frameEditAlpha").value) || 0)));
    return [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16)).concat(alpha);
  }

  function hover(session, point) {
    if (!inside(session, point)) return;
    const [x, y] = point;
    const rgba = [...context.getImageData(x, y, 1, 1).data];
    const layer = $("frameEditSource").value === "new" ? topLayer(session, point) : null;
    $("frameEditPointer").textContent = `X ${x}  Y ${y} · ${hex(rgba).toUpperCase()} · A ${rgba[3]}${layer ? ` · ${layer.label}` : ""}`;
  }

  function dab(session, point) {
    if (!inside(session, point)) return;
    const stroke = session.stroke;
    const world = point[1] * session.width + point[0];
    if (stroke.seen.has(world)) return;
    stroke.seen.add(world);
    const layer = stroke.layer || topLayer(session, point) || session.layers.find(item => item.id === "coat_a") || session.layers[0];
    const local = toLocal(session, layer, point);
    if (!inside(session, local)) return;
    const [x, y] = local;
    const key = y * session.width + x;
    const i = key * 4;
    const color = stroke.color;
    if (color.every((value, channel) => layer.bitmap.data[i + channel] === value)) return;
    const patches = session.patches.get(layer.id);
    if (color.every((value, channel) => layer.base.data[i + channel] === value)) patches.delete(key);
    else patches.set(key, color);
    layer.bitmap.data.set(color, i);
    layer.context.putImageData(layer.bitmap, 0, 0, x, y, 1, 1);
    stroke.changed = true;
  }

  function drawLine(session, target) {
    let [x, y] = session.stroke.last;
    const [tx, ty] = target;
    const dx = Math.abs(tx - x), dy = -Math.abs(ty - y);
    const sx = x < tx ? 1 : -1, sy = y < ty ? 1 : -1;
    let error = dx + dy;
    while (true) {
      dab(session, [x, y]);
      if (x === tx && y === ty) break;
      const step = 2 * error;
      if (step >= dy) { error += dy; x += sx; }
      if (step <= dx) { error += dx; y += sy; }
    }
    session.stroke.last = target;
    paintScene(session);
  }

  function endStroke(event) {
    const session = active;
    if (!session?.stroke || session.stroke.pointer !== event.pointerId) return;
    const stroke = session.stroke;
    session.stroke = null;
    if (stroke.changed) {
      remember(session, stroke.before);
      refreshTools(session);
      status("已修改像素，保存后应用到审核台。");
    }
  }

  const hasChanges = () => active?.dirty || active?.stroke?.changed;

  function permitsLeaving() {
    return !active?.saving && (!hasChanges() || window.confirm("本帧有未保存的修改。放弃这些修改吗？"));
  }

  function close() {
    if (permitsLeaving()) dialog.close();
  }

  async function save() {
    const session = active;
    if (!session?.ready || session.saving || !session.dirty) return;
    session.saving = true;
    refreshTools(session);
    status("正在保存本帧…");
    try {
      const data = await request(session, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot: session.slot, revision: session.revision, offset: session.offset, pixels: serialized(session) }),
      });
      session.revision = data.revision;
      session.savedKey = draftKey(session);
      status("本帧已保存。");
      try {
        await session.onSaved?.({ slot: session.slot, revision: session.revision });
      } catch {
        status("本帧已保存，审核台预览刷新失败。", true);
      }
    } catch (error) {
      status(error.message || "保存本帧失败。", true);
    } finally {
      session.saving = false;
      refreshTools(session);
    }
  }

  async function open(options, preserveTools = false) {
    if (dialog.open && !preserveTools && !permitsLeaving()) return;
    const mode = preserveTools ? active.mode : "pick";
    const selectedLayer = preserveTools ? $("frameEditLayer").value : "auto";
    active?.loader.abort();
    const session = { ...options, loader: new AbortController(), mode, ready: false, history: [] };
    active = session;
    $("frameEditWorkspace").hidden = true;
    $("frameEditClose").disabled = false;
    $("frameEditPrevious").hidden = $("frameEditNext").hidden = typeof options.getAdjacent !== "function";
    $("frameEditPrevious").disabled = $("frameEditNext").disabled = true;
    const slotLabel = String(options.slot).padStart(3, "0");
    $("frameEditFrame").textContent = [options.groupLabel, `第 ${options.slot + 1} 帧`, `IMG ${slotLabel}`].filter(Boolean).join(" · ");
    $("frameEditSource").value = "new";
    if (!preserveTools) $("frameEditZoom").value = "4";
    status("正在读取本帧与图层…");
    if (!dialog.open) dialog.showModal();
    try {
      const data = await request(session, { signal: session.loader.signal });
      const [layers, original] = await Promise.all([
        Promise.all(data.layers.map(layer => layerBitmap(layer, data.width, data.height))),
        image(data.original),
      ]);
      if (active !== session) return;
      session.width = data.width;
      session.height = data.height;
      session.layers = layers;
      session.original = original;
      session.movable = data.movable_head;
      session.offsetLimit = data.offset_limit ?? Math.min(data.width, data.height) - 1;
      session.revision = data.revision;
      Object.assign(session, draft(session, data));
      session.savedKey = draftKey(session);
      canvas.width = session.width;
      canvas.height = session.height;
      context.imageSmoothingEnabled = false;
      const target = $("frameEditLayer");
      target.replaceChildren(new Option("自动（最上层像素）", "auto"), ...layers.map(layer => new Option(layer.label, layer.id)));
      target.value = [...target.options].some(option => option.value === selectedLayer) ? selectedLayer : "auto";
      $("frameEditHead").hidden = !session.movable;
      for (const axis of [$("frameEditX"), $("frameEditY")]) {
        axis.min = -session.offsetLimit;
        axis.max = session.offsetLimit;
      }
      $("frameEditWorkspace").hidden = false;
      session.ready = true;
      refreshLayers(session);
      synchronizeOffset(session);
      paintScene(session);
      centerScene(session);
      colorReadout();
      refreshTools(session);
      status("左键点或拖动画布。");
      canvas.focus({ preventScroll: true });
    } catch (error) {
      if (active === session) status(error.message || "无法读取本帧。", true);
    }
  }

  function adjacent(delta) {
    const session = active;
    if (!session?.ready || !session.getAdjacent || !permitsLeaving()) return;
    const slot = session.getAdjacent(session.slot, delta);
    if (!Number.isInteger(slot) || slot === session.slot) {
      status(delta < 0 ? "当前已是本动作的首帧。" : "当前已是本动作的末帧。");
      return;
    }
    const { pid, groupLabel, onSaved, getAdjacent } = session;
    open({ pid, slot, groupLabel, onSaved, getAdjacent }, true);
  }

  canvas.addEventListener("pointerdown", event => {
    const session = active;
    if (!session?.ready || session.saving || session.stroke || event.button !== 0) return;
    const point = pixelPoint(session, event);
    if (!inside(session, point)) return;
    event.preventDefault();
    canvas.focus({ preventScroll: true });
    if (session.mode === "pick" || $("frameEditSource").value === "original") {
      const rgba = [...context.getImageData(...point, 1, 1).data];
      $("frameEditColor").value = hex(rgba);
      $("frameEditAlpha").value = rgba[3];
      colorReadout();
      hover(session, point);
      status("已取色。");
      return;
    }
    session.stroke = { pointer: event.pointerId, last: point, seen: new Set(), before: snapshot(session),
      color: session.mode === "erase" ? [0, 0, 0, 0] : brushColor(),
      layer: session.layers.find(layer => layer.id === $("frameEditLayer").value) };
    canvas.setPointerCapture(event.pointerId);
    drawLine(session, point);
    hover(session, point);
  });

  canvas.addEventListener("pointermove", event => {
    const session = active;
    if (!session?.ready) return;
    const point = pixelPoint(session, event);
    if (session.stroke?.pointer === event.pointerId && inside(session, point)) drawLine(session, point);
    hover(session, point);
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(name, endStroke);
  canvas.addEventListener("pointerleave", () => {
    $("frameEditPointer").textContent = "移到画布上查看原生坐标和颜色";
  });

  $("frameEditSave").addEventListener("click", save);
  $("frameEditClose").addEventListener("click", close);
  $("frameEditPrevious").addEventListener("click", () => adjacent(-1));
  $("frameEditNext").addEventListener("click", () => adjacent(1));
  $("frameEditUndo").addEventListener("click", undo);
  $("frameEditReset").addEventListener("click", () => {
    if (!active?.ready || active.saving) return;
    remember(active, snapshot(active));
    restore(active, draft(active, {}));
    status("已恢复本帧的未编辑画面。");
  });
  $("frameEditCenter").addEventListener("click", () => centerScene(active));
  $("frameEditZoom").addEventListener("change", () => {
    const center = [(scroller.scrollLeft + scroller.clientWidth / 2) / active.zoom,
      (scroller.scrollTop + scroller.clientHeight / 2) / active.zoom];
    putZoom(active, center);
  });
  $("frameEditGrid").addEventListener("change", () => putZoom(active));
  $("frameEditSource").addEventListener("change", () => {
    if ($("frameEditSource").value === "original") active.mode = "pick";
    paintScene(active);
    refreshTools(active);
  });
  $("frameEditColor").addEventListener("input", colorReadout);
  $("frameEditAlpha").addEventListener("input", colorReadout);
  for (const button of modes) button.addEventListener("click", () => {
    active.mode = button.dataset.frameEditMode;
    refreshTools(active);
  });
  for (const axis of ["frameEditX", "frameEditY"]) $(axis).addEventListener("change", () =>
    moveHead($("frameEditX").valueAsNumber, $("frameEditY").valueAsNumber));
  for (const button of dialog.querySelectorAll("[data-frame-edit-shift]")) button.addEventListener("click", () => {
    const [dx, dy] = button.dataset.frameEditShift.split(",").map(Number);
    moveHead(active.offset[0] + dx, active.offset[1] + dy);
  });

  dialog.addEventListener("cancel", event => { event.preventDefault(); close(); });
  dialog.addEventListener("close", () => {
    active?.loader.abort();
    active = null;
  });
  dialog.addEventListener("keydown", event => {
    event.stopPropagation();
    if (!active?.ready || active.saving) return;
    if (event.key.toLowerCase() === "s" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); save(); return; }
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName)) return;
    if (event.key.toLowerCase() === "z" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); undo(); return; }
    if (event.target === canvas && active.movable && arrows[event.key]) {
      event.preventDefault();
      const [dx, dy] = arrows[event.key];
      moveHead(active.offset[0] + dx, active.offset[1] + dy);
    }
  });
  window.addEventListener("beforeunload", event => {
    if (dialog.open && hasChanges()) { event.preventDefault(); event.returnValue = ""; }
  });
  window.FrameEdit = { open, isOpen: () => dialog.open };
})();
