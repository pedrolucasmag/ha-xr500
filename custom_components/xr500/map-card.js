// Map of the robot for the dashboard: rooms, areas, points, walls, editing, schedule and past cleanings.
// Places are in cells of the robot's map; robot.py checks everything again before sending.
// All texts are in translations/, under "common" and "exceptions"; here only their names appear.
const COLORS = ["#5b8def", "#f2a65a", "#5fbf8f", "#c77dcf", "#e5c04b", "#4fc1c9", "#e57373", "#9a8cf0", "#8fbf5a", "#d98cb3"];
const MODES = [["rooms", "mdi:floor-plan"], ["area", "mdi:selection-drag"], ["spot", "mdi:crosshairs-gps"], ["no_go", "mdi:cancel"],
  ["wall", "mdi:wall"], ["edit", "mdi:pencil-ruler"], ["schedule", "mdi:calendar-clock"], ["history", "mdi:history"]];
const PANELS = { rooms: "panelRooms", area: "panelArea", spot: "panelSpot", no_go: "panelNoGo", wall: "panelWall", edit: "panelEdit", schedule: "panelSchedule", history: "panelHistory" };
const SUCTION = [[1, "suction_low"], [2, "suction_normal"], [3, "suction_high"]], WATER = [[0, "water_none"], [1, "water_low"], [2, "water_medium"], [3, "water_high"]];
const KINDS = [[0, "no_entry"], [1, "no_vacuum"], [2, "no_mop"]], KIND_COLORS = ["#e5484d", "#f2a65a", "#4f8ff7"];
const TIMES = [[1, "once"], [2, "twice"]], SVG = "http://www.w3.org/2000/svg", SMALLEST = 6, CLOSEST = 14;

const fill = (node, props, children) => {
  for (const [key, value] of Object.entries(props || {})) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value" || key === "disabled") node[key] = value;
    else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
};
const h = (tag, props, ...children) => fill(document.createElement(tag), props, children);
const s = (tag, props, ...children) => fill(document.createElementNS(SVG, tag), props, children);
const icon = (name) => h("ha-icon", { icon: name });
const copy = (value) => JSON.parse(JSON.stringify(value));

const CSS = `
ha-card{overflow:hidden;padding:12px}
.map{position:relative;border-radius:12px;background:var(--secondary-background-color);overflow:hidden}
svg{display:block;width:100%;max-height:70vh;pointer-events:none}
.map{touch-action:pan-y;cursor:grab;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
.map.still{touch-action:none}
image{image-rendering:pixelated}
text{font-family:var(--ha-font-family-body,Roboto,sans-serif);font-weight:600;fill:#fff;stroke:#1b2028;paint-order:stroke;text-anchor:middle;pointer-events:none}
dialog{padding:0;border:0;margin:0;width:100vw;height:100dvh;max-width:none;max-height:none;background:var(--card-background-color)}
dialog ha-card{display:flex;flex-direction:column;height:100%;box-sizing:border-box;border:0;border-radius:0;padding:max(12px,env(safe-area-inset-top)) 12px max(12px,env(safe-area-inset-bottom))}
dialog .map{flex:1;min-height:0}
dialog svg{height:100%;max-height:none;aspect-ratio:auto!important}
dialog .panel{overflow:auto;flex:none;height:46%}
.zoom{display:flex;gap:6px;margin-top:8px}
.modes{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:10px 0}
button{font:inherit;font-size:14px;color:var(--primary-text-color);background:var(--secondary-background-color);border:0;border-radius:10px;padding:8px 10px;min-height:40px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px}
button:disabled{opacity:.45;cursor:default}
button:focus-visible,input:focus-visible{outline:2px solid var(--primary-color);outline-offset:1px}
.modes button{flex-direction:column;gap:2px;font-size:12px;padding:6px 2px}
button.on{background:var(--primary-color);color:var(--text-primary-color,#fff)}
button.go{background:var(--primary-color);color:var(--text-primary-color,#fff);flex:1}
button.bad{color:var(--error-color)}
.zoom button{flex:1;padding:4px;min-height:40px}
.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px}
.row>span{min-width:62px;color:var(--secondary-text-color);font-size:14px}
.note{color:var(--secondary-text-color);font-size:14px;margin:4px 0}
.msg{margin-top:8px;font-size:14px}.msg.err{color:var(--error-color)}
input{font:inherit;color:var(--primary-text-color);background:var(--secondary-background-color);border:0;border-radius:10px;padding:8px 10px;min-height:24px;flex:1;min-width:110px}
.list{max-height:300px;overflow:auto;margin-top:6px}
.item{display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--divider-color)}
.item>div{flex:1;min-width:0;font-size:14px}.item small{display:block;color:var(--secondary-text-color)}
`;

class XR500Map extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.mode = "rooms"; this.picked = []; this.boxes = []; this.point = null; this.line = null; this.draft = null; this.dirty = false;
    this.kind = 0; this.times = 1; this.edit = "join"; this.past = null; this.form = null; this.plan = null; this.message = null;
    this.busy = false; this.view = null; this.pointers = new Map(); this.lastTap = null;
  }

  setConfig(config) { this.config = config; }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  set hass(hass) {
    this._hass = hass;
    const seen = (this.config.watch || []).map((id) => hass.states[id] && hass.states[id].last_updated).join();
    if (seen !== this.seen) { this.seen = seen; this.load(); }
  }

  connectedCallback() {
    this.timer = setInterval(() => this.load(), 30000);
    if (this._hass) this.load();
  }
  disconnectedCallback() { clearInterval(this.timer); if (this.dialog && this.dialog.open) this.dialog.close(); }

  // ---------- language ----------
  t(key, values) { return (this.localize && this.localize(`component.xr500.common.${key}`, values)) || key; }
  get language() { return (this._hass.locale && this._hass.locale.language) || this._hass.language || "en"; }
  list(names) { return new Intl.ListFormat(this.language, { type: "conjunction" }).format(names); }
  day(i, width) { return new Intl.DateTimeFormat(this.language, { weekday: width, timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, 1 + i))); }  // 0 is Monday
  explain(err) {
    return (err.translation_key && this.localize && this.localize(`component.${err.translation_domain}.exceptions.${err.translation_key}.message`, err.translation_placeholders || {})) || err.message || this.t("failed");
  }
  async words() {  // Home Assistant gives them in the user's language, and in English when that one is missing
    if (this.wordsOf === this._hass.language) return;
    const language = this._hass.language;
    await this._hass.loadBackendTranslation("common", "xr500");
    this.localize = await this._hass.loadBackendTranslation("exceptions", "xr500");
    this.wordsOf = language;
  }

  async load() {
    if (this.loading || !this._hass) return;
    this.loading = true;
    try { await this.words(); } catch (err) { console.warn("xr500: texts not loaded", err); }
    try {
      this.data = await this._hass.callWS({ type: "xr500/map" });
      this.problem = null;
      const rooms = new Set((this.data.map ? this.data.map.rooms : []).map((r) => r.id));
      this.picked = this.ordering && !this.dirty ? this.savedOrder() : this.picked.filter((id) => rooms.has(id));
    } catch (err) {
      this.problem = err.message ? this.explain(err) : this.t("no_home_assistant");
    }
    this.loading = false;
    this.render();
  }

  get map() { return this.past ? this.past.map : this.data && this.data.map; }
  get ordering() { return this.mode === "edit" && this.edit === "order"; }
  savedOrder() {  // the order kept in the robot, for cleaning the whole house
    return (this.data && this.data.map ? this.data.map.rooms : []).filter((r) => r.order).sort((a, b) => a.order - b.order).map((r) => r.id);
  }
  openOrder() { this.mode = "edit"; this.edit = "order"; this.picked = this.savedOrder(); this.line = this.form = this.message = null; this.dirty = false; this.render(true); }
  room(id) {
    const room = this.data.map && this.data.map.rooms.find((r) => r.id === id);
    return room && room.name ? room.name : this.t("room", { number: id });
  }

  async run(service, data, done, domain = "xr500") {
    if (this.busy) return false;
    this.busy = true; this.message = { text: this.t("sending") }; this.render(true);
    const from = this.robotState;
    let worked = false;
    try {
      await this._hass.callService(domain, service, data);
      this.message = { text: this.t(done), from }; worked = true;
    } catch (err) {
      this.message = { text: this.explain(err), bad: true };
    }
    this.busy = false;
    if (worked) { this.boxes = []; this.point = this.line = this.form = null; this.dirty = false; this.draft = null; }
    this.render(true);
    await this.load();
    return worked;
  }

  setMode(mode) {
    if (this.dirty && !confirm(this.t("discard"))) return;
    if (mode === "edit" && this.edit === "order") { this.openOrder(); return; }
    this.mode = mode; this.picked = []; this.boxes = []; this.point = this.line = this.past = this.form = this.plan = this.message = null;
    this.draft = null; this.dirty = false;
    this.render(true);
  }

  // ---------- map ----------
  picture(map) {
    if (this.pictureOf === map.cells) return this.pictureUrl;
    const cells = Uint8Array.from(atob(map.cells), (c) => c.charCodeAt(0));
    const canvas = document.createElement("canvas");
    canvas.width = map.w; canvas.height = map.h;
    const pen = canvas.getContext("2d"), pixels = pen.createImageData(map.w, map.h);
    cells.forEach((v, i) => {
      if (v === 255) return;
      const color = v === 244 ? "#8a93a3" : v < 240 && v % 4 === 0 ? COLORS[(v / 4) % COLORS.length] : "#39424f";
      pixels.data.set([1, 3, 5].map((k) => parseInt(color.slice(k, k + 2), 16)).concat(255), i * 4);
    });
    pen.putImageData(pixels, 0, 0);
    this.cells = cells; this.pictureOf = map.cells; this.pictureUrl = canvas.toDataURL();
    return this.pictureUrl;
  }

  drawMap() {
    const map = this.map, holder = this.shadowRoot.querySelector(".map");
    if (!holder) return;
    holder.style.display = map ? "" : "none";
    if (!map) return;
    const svg = this.svg;
    svg.style.aspectRatio = `${map.w} / ${map.h}`;
    if (this.viewOf !== (this.past || null)) { this.viewOf = this.past || null; this.view = null; }  // another map: show all of it
    this.keepInside();
    const k = this.pixel;  // cells for one pixel of the screen
    svg.setAttribute("viewBox", this.view.join(" "));
    holder.classList.toggle("still", this.zoomed || this.full || this.shapes().length > 0);
    const parts = [s("image", { href: this.picture(map), x: map.x, y: map.y, width: map.w, height: map.h, preserveAspectRatio: "none" })];
    if (!this.past && this.picked.length) parts.push(this.shade(map));
    if (map.path.length > 2) parts.push(s("polyline", { points: map.path.join(" "), fill: "none", stroke: "#fff", "stroke-opacity": 0.8, "stroke-width": 1.4 * k, "stroke-linejoin": "round" }));
    const areas = this.past ? [] : this.mode === "no_go" && this.draft ? this.draft : this.data.areas || [];
    const walls = this.past ? [] : this.mode === "wall" && this.draft ? this.draft : this.data.walls || [];
    const box = (b, color, label) => [
      s("rect", { x: Math.min(b[0], b[2]), y: Math.min(b[1], b[3]), width: Math.abs(b[2] - b[0]), height: Math.abs(b[3] - b[1]), fill: color, "fill-opacity": 0.3, stroke: color, "stroke-width": 2 * k }),
      label ? s("text", { x: (b[0] + b[2]) / 2, y: (b[1] + b[3]) / 2, "font-size": 12 * k, "stroke-width": 3 * k, "dominant-baseline": "central" }, label) : null];
    const wall = (l, color) => s("line", { x1: l[0], y1: l[1], x2: l[2], y2: l[3], stroke: color, "stroke-width": 4 * k, "stroke-linecap": "round" });
    areas.forEach((a, i) => parts.push(...box(a.area, KIND_COLORS[a.kind] || KIND_COLORS[0], this.mode === "no_go" ? String(i + 1) : "")));
    walls.forEach((l, i) => {
      parts.push(wall(l, "#e5484d"));
      if (this.mode === "wall") parts.push(s("text", { x: (l[0] + l[2]) / 2, y: (l[1] + l[3]) / 2 - 6 * k, "font-size": 12 * k, "stroke-width": 3 * k }, String(i + 1)));
    });
    this.boxes.forEach((b, i) => parts.push(...box(b, "#1f6feb", String(i + 1))));
    if (this.line) parts.push(wall(this.line, "#ffd43b"));
    this.shapes().forEach((b) => this.corners(b).forEach(([i, j]) => parts.push(s("circle", { cx: b[i], cy: b[j], r: 8 * k, fill: "#fff", stroke: "#1b2028", "stroke-width": 2 * k }))));
    const dot = (x, y, color) => s("circle", { cx: x, cy: y, r: 6 * k, fill: color, stroke: "#fff", "stroke-width": 2 * k });
    if (map.dock) parts.push(dot(map.dock[0], map.dock[1], "#2e9e4f"));
    if (map.path.length > 1 && (this.past || !this.data.docked)) parts.push(dot(map.path[map.path.length - 2], map.path[map.path.length - 1], "#1f6feb"));
    if (this.point) parts.push(dot(this.point[0], this.point[1], "#e5484d"));
    const turns = this.mode === "edit" && this.edit === "split" ? [] : this.picked.length || this.mode !== "rooms" ? this.picked : this.savedOrder();
    for (const spot of map.rooms) {
      // A label at the edge of the map would be cut.
      const half = Math.min(37 * k, this.view[2] / 2), room = { ...spot, x: Math.min(map.x + map.w - half, Math.max(map.x + half, spot.x)) };
      const name = this.past ? room.name || String(room.id) : this.room(room.id), turn = turns.indexOf(room.id);
      parts.push(s("text", { x: room.x, y: room.y, "font-size": 13 * k, "stroke-width": 3.5 * k }, turn >= 0 && !this.past ? `${turn + 1}. ${name}` : name));
      if (!this.past && (this.mode === "rooms" || (this.mode === "edit" && this.edit === "join")) && room.set.length) parts.push(this.badges(room, k));
    }
    svg.replaceChildren(...parts);
  }

  badges(room, k) {  // suction, water and number of times, like in the app
    const [suction, water, , times] = room.set, size = 11 * k, y = room.y + 5 * k;
    const bars = (x, count, color) => [0, 1, 2].map((i) => s("rect", { x: x + i * 3.2 * k, y: y + size * 0.72 - (i + 1) * 2.2 * k, width: 2.4 * k, height: (i + 1) * 2.2 * k, fill: i < count ? color : "#fff", "fill-opacity": i < count ? 1 : 0.3 }));
    const wide = 70 * k, x = room.x - wide / 2;
    const fan = s("path", { d: "M12 11a1 1 0 1 0 1 1 1 1 0 0 0-1-1m.5-9c4.5 0 4.6 3.6 2.2 4.7a3.4 3.4 0 0 0-1.3 1.6 3.4 3.4 0 0 1 1.7 1.1c3.7-1.8 7-1 7 2.6 0 4.5-3.6 4.6-4.7 2.2a3.4 3.4 0 0 0-1.6-1.3 3.4 3.4 0 0 1-1.1 1.7c1.9 3.7 1 7.4-2.7 7.4-4.5 0-4.5-3.6-2.2-4.7a3.4 3.4 0 0 0 1.3-1.6 3.4 3.4 0 0 1-1.7-1.1C5.700 16.400 2 15.500 2 12c0-4.5 3.6-4.6 4.7-2.2a3.4 3.4 0 0 0 1.6 1.3 3.4 3.4 0 0 1 1.1-1.7C7.500 5.700 8.500 2 12.500 2Z", fill: "#fff", transform: `translate(${x + 4 * k} ${y}) scale(${size / 24})` });
    const drop = s("path", { d: "M12 20a6 6 0 0 1-6-6c0-4 6-10.700 6-10.7S18 10 18 14a6 6 0 0 1-6 6Z", fill: "#7cc4ff", transform: `translate(${x + 28 * k} ${y}) scale(${size / 24})` });
    return s("g", { "pointer-events": "none" },
      s("rect", { x, y: y - 2 * k, width: wide, height: 15 * k, rx: 7 * k, fill: "#1b2028", "fill-opacity": 0.75 }),
      fan, ...bars(x + 16 * k, suction, "#fff"), drop, ...bars(x + 40 * k, water, "#7cc4ff"),
      s("text", { x: x + 60 * k, y: y + 9 * k, "font-size": 10 * k, "stroke-width": 0 }, `×${times || 1}`));
  }

  shade(map) {  // darkens the rooms that are not chosen
    const key = `${map.cells.length}|${this.pictureOf === map.cells}|${this.picked}`;
    if (this.shadeKey !== key || this.shadeOf !== map.cells) {
      const canvas = document.createElement("canvas");
      canvas.width = map.w; canvas.height = map.h;
      const pen = canvas.getContext("2d"), pixels = pen.createImageData(map.w, map.h);
      this.cells.forEach((v, i) => { if (v !== 255 && !(v < 240 && v % 4 === 0 && this.picked.includes(v / 4))) pixels.data.set([16, 20, 28, 150], i * 4); });
      pen.putImageData(pixels, 0, 0);
      this.shadeKey = key; this.shadeOf = map.cells; this.shadeUrl = canvas.toDataURL();
    }
    return s("image", { href: this.shadeUrl, x: map.x, y: map.y, width: map.w, height: map.h, preserveAspectRatio: "none" });
  }

  // ---------- fingers and mouse ----------
  place(event) {
    const matrix = this.svg.getScreenCTM().inverse(), at = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix), map = this.map;
    const round = (v, low, size) => Math.round(Math.min(low + size, Math.max(low, v)) * 10) / 10;
    return [round(at.x, map.x, map.w), round(at.y, map.y, map.h)];
  }

  // The part of the map on screen always has the shape of the screen area, so places and pixels convert with one number.
  whole() {
    const map = this.map, area = this.svg.getBoundingClientRect(), shape = area.width && area.height ? area.width / area.height : map.w / map.h;
    const w = Math.max(map.w, map.h * shape), height = w / shape;
    return [map.x + (map.w - w) / 2, map.y + (map.h - height) / 2, w, height];
  }
  get pixel() { return this.view[2] / (this.svg.getBoundingClientRect().width || 400); }
  get zoomed() { return this.view[2] < this.whole()[2] * 0.99; }
  get full() { return !!(this.dialog && this.dialog.open); }

  keepInside() {
    const [x, y, w, height] = this.whole(), view = this.view || [x, y, w, height], wide = Math.min(w, Math.max(w / CLOSEST, view[2])), high = (wide * height) / w;
    this.view = [Math.min(x + w - wide, Math.max(x, view[0])), Math.min(y + height - high, Math.max(y, view[1])), wide, high];
  }

  inView(client) {  // like place(), also outside the map
    const area = this.svg.getBoundingClientRect(), [x, y, w, height] = this.view;
    return [x + ((client[0] - area.left) / area.width) * w, y + ((client[1] - area.top) / area.height) * height];
  }

  show(wide, spot, client) {  // `wide` cells across, with `spot` of the map under `client` on the screen
    const area = this.svg.getBoundingClientRect(), whole = this.whole(), w = Math.min(whole[2], Math.max(whole[2] / CLOSEST, wide)), height = (w * whole[3]) / whole[2];
    this.view = [spot[0] - ((client[0] - area.left) / area.width) * w, spot[1] - ((client[1] - area.top) / area.height) * height, w, height];
    this.drawMap();
  }

  zoom(factor, client) {
    if (!this.map) return;
    const area = this.svg.getBoundingClientRect(), at = client || [area.left + area.width / 2, area.top + area.height / 2];
    this.show(this.view[2] * factor, this.inView(at), at);
  }

  wheel(event) {  // zoomed out all the way, the wheel moves the page as usual
    if (!this.map || (event.deltaY > 0 && !this.zoomed && !event.ctrlKey)) return;
    event.preventDefault();
    this.zoom(Math.exp(Math.max(-60, Math.min(60, event.deltaY)) * (event.ctrlKey ? 0.01 : 0.004)), [event.clientX, event.clientY]);
  }

  toggleFull() {
    if (this.full) { this.dialog.close(); return; }
    this.dialog.append(this.card); this.dialog.showModal(); this.view = null; this.fullButton.setAttribute("aria-label", this.t("leave_full_screen"));
    this.fullButton.firstChild.setAttribute("icon", "mdi:fullscreen-exit"); this.drawMap();
  }
  leaveFull() {
    this.shadowRoot.append(this.card); this.view = null; this.fullButton.setAttribute("aria-label", this.t("full_screen"));
    this.fullButton.firstChild.setAttribute("icon", "mdi:fullscreen"); this.drawMap();
  }

  // ---------- what is drawn: areas and walls can be moved, and pulled by the corners ----------
  shapes() {
    if (this.past || !this.data) return [];
    if (this.mode === "area") return this.boxes;
    if (this.mode === "no_go") return (this.draft || this.data.areas || []).map((a) => a.area);
    if (this.mode === "wall") return this.draft || this.data.walls || [];
    return this.line ? [this.line] : [];
  }
  corners() { return this.mode === "area" || this.mode === "no_go" ? [[0, 1], [2, 1], [2, 3], [0, 3]] : [[0, 1], [2, 3]]; }

  grab(place) {
    if (this.mode === "spot") return null;
    const list = this.shapes(), near = 26 * this.pixel, boxes = this.mode === "area" || this.mode === "no_go";
    let best = null, least = near;
    list.forEach((b, n) => this.corners().forEach(([i, j]) => {
      const far = Math.hypot(b[i] - place[0], b[j] - place[1]);
      if (far < least) { best = { n, i, j }; least = far; }
    }));
    if (best) return best;
    for (let n = list.length - 1; n >= 0; n--) {
      const [a, b, c, d] = list[n], long = (c - a) ** 2 + (d - b) ** 2 || 1, t = Math.max(0, Math.min(1, ((place[0] - a) * (c - a) + (place[1] - b) * (d - b)) / long));
      if (boxes ? place[0] > Math.min(a, c) && place[0] < Math.max(a, c) && place[1] > Math.min(b, d) && place[1] < Math.max(b, d)
        : Math.hypot(a + t * (c - a) - place[0], b + t * (d - b) - place[1]) < near) return { n };
    }
    return null;
  }

  reshape(grabbed, place) {
    if (!grabbed.before) {
      if (["no_go", "wall"].includes(this.mode)) { this.startDraft(this.mode === "no_go" ? this.data.areas : this.data.walls); grabbed.clean = !this.dirty; this.dirty = true; }
      grabbed.before = [...this.shapes()[grabbed.n]];
    }
    const shape = this.shapes()[grabbed.n], old = grabbed.before, map = this.map;
    if (grabbed.i !== undefined) {  // the corner keeps its distance to the finger, so it can be seen
      const keep = (v, low, size) => Math.round(Math.min(low + size, Math.max(low, v)) * 10) / 10;
      shape[grabbed.i] = keep(old[grabbed.i] + place[0] - this.drag.start[0], map.x, map.w);
      shape[grabbed.j] = keep(old[grabbed.j] + place[1] - this.drag.start[1], map.y, map.h);
      return;
    }
    const step = (from, low, size, i) => Math.min(low + size - Math.max(old[i], old[i + 2]), Math.max(low - Math.min(old[i], old[i + 2]), from));
    const dx = step(place[0] - this.drag.start[0], map.x, map.w, 0), dy = step(place[1] - this.drag.start[1], map.y, map.h, 1);
    [dx, dy, dx, dy].forEach((move, i) => { shape[i] = Math.round((old[i] + move) * 10) / 10; });
  }

  putBack(grabbed) {
    if (!grabbed || !grabbed.before) return;
    grabbed.before.forEach((v, i) => { this.shapes()[grabbed.n][i] = v; });
    if (grabbed.clean) this.dirty = false;
  }

  tooSmall([a, b, c, d]) {
    const wide = Math.abs(c - a), high = Math.abs(d - b);
    if (this.mode === "area" || this.mode === "no_go") return wide < SMALLEST || high < SMALLEST ? this.t("area_too_small") : "";
    return Math.hypot(wide, high) < SMALLEST ? this.t("line_too_short") : "";
  }

  // ---------- one finger moves what it is on, or the map; two always zoom and move the map ----------
  down(event) {
    if (!this.map || (event.pointerType === "mouse" && event.button)) return;
    this.pointers.set(event.pointerId, [event.clientX, event.clientY]);
    this.touch.setPointerCapture(event.pointerId);
    if (this.pointers.size === 2) {
      if (this.drag) this.putBack(this.drag.grabbed);
      this.drag = null;
      const { center, apart } = this.fingers();
      this.pinch = { apart, wide: this.view[2], spot: this.inView(center) };
      this.drawMap();
      return;
    }
    if (this.pointers.size > 2) return;
    const start = this.place(event);
    this.drag = { start, screen: [event.clientX, event.clientY], spot: this.inView([event.clientX, event.clientY]), grabbed: this.busy ? null : this.grab(start), moved: false };
  }

  fingers() {
    const [a, b] = [...this.pointers.values()];
    return { center: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], apart: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1 };
  }

  move(event) {
    if (!this.pointers.has(event.pointerId)) return;
    this.pointers.set(event.pointerId, [event.clientX, event.clientY]);
    if (this.pinch && this.pointers.size >= 2) {
      const { center, apart } = this.fingers();
      this.show((this.pinch.wide * this.pinch.apart) / apart, this.pinch.spot, center);
      return;
    }
    const drag = this.drag;
    if (!drag) return;
    if (Math.hypot(event.clientX - drag.screen[0], event.clientY - drag.screen[1]) > 8) drag.moved = true;
    if (!drag.moved) return;
    if (drag.grabbed) this.reshape(drag.grabbed, this.place(event));
    else if (this.zoomed) { this.show(this.view[2], drag.spot, [event.clientX, event.clientY]); return; }
    else return;
    this.drawMap();
  }

  up(event, cancelled) {
    if (!this.pointers.delete(event.pointerId)) return;
    this.pinch = null;
    const drag = this.drag;
    this.drag = null;
    if (!drag) return;
    if (cancelled) { this.putBack(drag.grabbed); this.drawMap(); return; }
    if (drag.moved) {
      this.lastTap = null;
      if (drag.grabbed) {
        const problem = this.tooSmall(this.shapes()[drag.grabbed.n]);
        this.message = problem ? { text: problem, bad: true } : null;
        if (problem) this.putBack(drag.grabbed);
      } else return;
    } else {
      const last = this.lastTap, twice = last && event.timeStamp - last.time < 350 && Math.hypot(drag.screen[0] - last.at[0], drag.screen[1] - last.at[1]) < 30;
      this.lastTap = twice ? null : { time: event.timeStamp, at: drag.screen };
      if (!this.busy && !this.past && !drag.grabbed) this.tap(drag.start);  // the second tap undoes the first one on a room
      if (twice) this.zoom(this.view[2] <= this.whole()[2] / 6 ? CLOSEST : 0.45, drag.screen);
    }
    this.render(true);
  }

  roomAt(x, y) {  // the closest one: a finger often lands on a wall or on a piece of furniture
    const map = this.map;
    let best = null, least = 37;
    for (let dy = -6; dy <= 6; dy++) for (let dx = -6; dx <= 6; dx++) {
      const far = dx * dx + dy * dy, cx = x + dx, cy = y + dy;
      if (far >= least || cx < 0 || cy < 0 || cx >= map.w || cy >= map.h) continue;
      const value = this.cells[cy * map.w + cx];
      if (value < 240 && value % 4 === 0 && map.rooms.some((r) => r.id === value / 4)) { best = value / 4; least = far; }
    }
    return best;
  }

  tap(place) {
    if (this.mode === "spot") { this.point = place; return; }
    if (!["rooms", "edit"].includes(this.mode)) return;
    const id = this.roomAt(Math.floor(place[0] - this.map.x), Math.floor(place[1] - this.map.y));
    if (id === null) return;
    const most = this.mode === "rooms" || this.ordering ? 60 : 2;
    this.form = null;
    if (this.mode === "edit" && this.edit === "split") {  // a second tap must not lose the line
      if (this.picked[0] !== id) { this.picked = [id]; this.line = this.across(id); }
      return;
    }
    this.picked = this.picked.includes(id) ? this.picked.filter((r) => r !== id) : [...this.picked, id].slice(-most);
    if (this.ordering) this.dirty = String(this.picked) !== String(this.savedOrder());
  }

  across(id) {  // a line through the middle of the room, over its shorter side and a little beyond the walls
    const map = this.map, xs = [], ys = [], spot = map.rooms.find((r) => r.id === id);
    this.cells.forEach((v, i) => { if (v === id * 4) { xs.push(i % map.w); ys.push(Math.floor(i / map.w)); } });
    const ends = (list) => list.reduce(([a, b], v) => [Math.min(a, v), Math.max(b, v)], [Infinity, -Infinity]);
    const [left, right] = ends(xs), [top, bottom] = ends(ys), col = Math.floor(spot.x - map.x), row = Math.floor(spot.y - map.y);
    if (right - left >= bottom - top) {
      const [a, b] = ends(ys.filter((_, i) => xs[i] === col));
      return [spot.x, Math.max(map.y, map.y + a - 4), spot.x, Math.min(map.y + map.h, map.y + b + 5)];
    }
    const [a, b] = ends(xs.filter((_, i) => ys[i] === row));
    return [Math.max(map.x, map.x + a - 4), spot.y, Math.min(map.x + map.w, map.x + b + 5), spot.y];
  }

  add() {  // a new area or wall in the middle of what is on screen
    const map = this.map, [x, y, w, height] = this.view, wall = this.mode === "wall", n = this.shapes().length % 4;
    const wide = Math.min(map.w, Math.max(2 * SMALLEST, w * (wall ? 0.4 : 0.28))), high = wall ? 0 : Math.min(map.h, wide * 0.8), step = n * w * 0.04;
    const left = Math.min(map.x + map.w - wide, Math.max(map.x, x + (w - wide) / 2 + step)), top = Math.min(map.y + map.h - high, Math.max(map.y, y + (height - high) / 2 + step));
    const shape = [left, top, left + wide, top + high].map((v) => Math.round(v * 10) / 10);
    this.message = null;
    if (this.mode === "area") this.boxes = [...this.boxes, shape].slice(-5);
    else if (this.startDraft(wall ? this.data.walls : this.data.areas)) { this.draft.push(wall ? shape : { kind: this.kind, area: shape }); this.dirty = true; }
    this.render(true);
  }

  startDraft(current) {
    if (!current) { this.message = { text: this.t("limits_not_known"), bad: true }; return false; }
    if (!this.draft) this.draft = copy(current);
    return true;
  }

  // ---------- buttons ----------
  choice(label, options, value, set) {
    return h("div", { class: "row" }, label ? h("span", {}, this.t(label)) : null, options.map(([v, text]) =>
      h("button", { class: v === value ? "on" : "", "aria-pressed": String(v === value), onclick: () => { set(v); this.render(true); } }, this.t(text))));
  }
  go(key, name, action, disabled, extra) { return this.button(this.t(key), name, action, disabled, extra); }
  button(text, name, action, disabled, extra = "go") { return h("button", { class: extra, disabled: this.busy || !!disabled, onclick: action }, icon(name), text); }

  // What the robot is doing, from the vacuum entity: the main button follows it.
  get robotState() { const state = this._hass && this._hass.states[this.config.vacuum]; return state ? state.state : ""; }
  mainButtons(order) {
    const send = (key, name, service, done, extra) => this.go(key, name, () => this.run(service, { entity_id: this.config.vacuum }, done, "vacuum"), false, extra);
    const back = () => send("to_dock", "mdi:home-import-outline", "return_to_base", "going_to_dock", "");
    if (this.robotState === "cleaning") return [send("pause", "mdi:pause", "pause", "pause_sent"), back()];
    if (this.robotState === "paused") return [send("continue", "mdi:play", "start", "cleaning_starts"), back()];
    return [send("clean_all", "mdi:play", "start", "cleaning_starts"),
      this.go(order.length ? "change_order" : "choose_order", "mdi:sort-numeric-ascending", () => this.openOrder(), false, "")];
  }

  panelRooms() {
    const { picked } = this, names = this.list(picked.map((id) => this.room(id))), order = this.savedOrder();
    if (!picked.length) return [h("p", { class: "note" }, this.t("choose_rooms")),
      h("div", { class: "row" }, this.mainButtons(order)),
      h("p", { class: "note" }, order.length ? this.t("house_order", { rooms: this.inOrder(order) }) : this.t("no_house_order"))];
    const out = [this.choice("passes", TIMES, this.times, (v) => { this.times = v; }), h("div", { class: "row" },
      this.button(this.t("clean_these", { rooms: names }), "mdi:broom", () => this.run("clean_rooms", { rooms: picked, times: this.times }, "cleaning_starts")))];
    if (picked.length === 1) out.push(...this.roomForm(picked[0]));
    return out;
  }

  inOrder(rooms) { return rooms.map((id, i) => `${i + 1}. ${this.room(id)}`).join(", "); }

  panelOrder() {
    const { picked } = this, saved = this.savedOrder(), left = this.data.map.rooms.length - picked.length;
    return [h("p", { class: "note" }, this.t("order_help")),
      picked.length ? h("p", { class: "note" }, this.inOrder(picked)) : null,
      picked.length && left ? h("p", { class: "note" }, left === 1 ? this.t("without_number_one") : this.t("without_number", { count: left })) : null,
      h("div", { class: "row" }, this.go("save_order", "mdi:content-save", () => this.run("set_room_order", { rooms: picked }, "order_saved"), !this.dirty || !picked.length),
        this.go("start_again", "mdi:restart", () => { this.picked = []; this.dirty = saved.length > 0; this.message = null; this.render(true); }, !picked.length, "")),
      saved.length ? h("div", { class: "row" }, this.go("remove_order", "mdi:delete", () => confirm(this.t("remove_order_ask")) && this.run("set_room_order", { rooms: [] }, "order_removed"), false, "bad")) : null];
  }

  roomForm(id) {
    const room = this.data.map.rooms.find((r) => r.id === id);
    if (!this.form || this.form.id !== id) this.form = { id, name: room.name || "", suction: room.set[0] || 2, water: room.set.length ? room.set[1] : 2, times: room.set[3] || 1 };
    const form = this.form;
    return [h("p", { class: "note" }, this.t("room_settings")), h("div", { class: "row" }, h("span", {}, this.t("name")), h("input", { value: form.name, maxlength: 19, placeholder: this.t("room", { number: id }), "aria-label": this.t("room_name"), oninput: (e) => { form.name = e.target.value; } })),
      this.choice("suction", SUCTION, form.suction, (v) => { form.suction = v; }), this.choice("water", WATER, form.water, (v) => { form.water = v; }),
      this.choice("times", TIMES, form.times, (v) => { form.times = v; }),
      h("div", { class: "row" }, this.go("save_room", "mdi:content-save", () => {
        const data = { room: id, suction: form.suction, water: form.water, times: form.times };
        if (form.name.trim() && form.name.trim() !== room.name) data.name = form.name.trim();
        this.run("set_room", data, "settings_saved");
      }, false, ""))];
  }

  panelArea() {
    return [h("p", { class: "note" }, this.t("area_help")),
      h("div", { class: "row" }, this.go("add_area", "mdi:plus", () => this.add(), this.boxes.length >= 5, "")), this.choice("passes", TIMES, this.times, (v) => { this.times = v; }),
      h("div", { class: "row" }, this.go("clean_areas", "mdi:broom", () => this.run("clean_areas", { areas: this.boxes, times: this.times }, "cleaning_starts"), !this.boxes.length),
        this.go("undo", "mdi:undo", () => { this.boxes.pop(); this.render(true); }, !this.boxes.length, ""))];
  }

  panelSpot() {
    return [h("p", { class: "note" }, this.t("spot_help")),
      h("div", { class: "row" }, this.go("clean_here", "mdi:crosshairs-gps", () => this.run("clean_spot", { x: this.point[0], y: this.point[1] }, "on_the_way"), !this.point))];
  }

  panelLimits(current, text, more, describe, save) {
    const list = this.draft || current;
    if (!list) return [h("p", { class: "note" }, this.t("limits_not_known"))];
    return [h("p", { class: "note" }, this.t(text)), h("div", { class: "row" }, this.go(more, "mdi:plus", () => this.add(), list.length >= 10, "")), h("div", { class: "list" }, list.map((item, i) => h("div", { class: "item" }, h("div", {}, `${i + 1}. ${describe(item)}`),
      h("button", { class: "bad", "aria-label": this.t("remove_item", { number: i + 1 }), onclick: () => { this.startDraft(current); this.draft.splice(i, 1); this.dirty = true; this.render(true); } }, icon("mdi:delete"))))),
      h("div", { class: "row" }, this.go("save_in_robot", "mdi:content-save", save, !this.dirty),
        this.go("undo", "mdi:undo", () => { this.draft = null; this.dirty = false; this.render(true); }, !this.dirty, ""))];
  }

  panelNoGo() {
    return [this.choice("", KINDS, this.kind, (v) => { this.kind = v; }), ...this.panelLimits(this.data.areas, "area_help", "add_area",
      (a) => this.t((KINDS[a.kind] || KINDS[0])[1]), () => this.run("set_no_go_areas", { areas: this.draft }, "areas_saved"))];
  }

  panelWall() {
    return this.panelLimits(this.data.walls, "wall_help", "add_wall",
      (l) => this.t("wall_of", { meters: ((Math.hypot(l[2] - l[0], l[3] - l[1]) * this.map.cell) / 100).toLocaleString(this.language, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) }), () => this.run("set_walls", { walls: this.draft }, "walls_saved"));
  }

  panelEdit() {
    const { picked } = this, join = this.edit === "join", names = picked.map((id) => this.room(id));
    const warning = this.t("map_warning");
    return [this.choice("", [["join", "join_rooms"], ["split", "split_room"], ["order", "order"]], this.edit, (v) => {
      if (v === this.edit || (this.dirty && !confirm(this.t("discard")))) return;
      this.edit = v; this.dirty = false; this.line = this.message = null; this.picked = this.ordering ? this.savedOrder() : [];
    }), ...(this.ordering ? this.panelOrder() : [
      h("p", { class: "note" }, join ? this.t("join_help") : picked.length ? this.t("split_help") : this.t("split_choose")),
      this.data.docked ? null : h("p", { class: "note" }, this.t("needs_dock")),
      h("div", { class: "row" }, join
        ? this.go("join", "mdi:set-merge", () => confirm(`${this.t("join_ask", { rooms: this.list(names) })} ${warning}`) && this.run("join_rooms", { rooms: picked }, "rooms_joined"), picked.length !== 2 || !this.data.docked)
        : this.go("split", "mdi:set-split", () => confirm(`${this.t("split_ask", { room: names[0] })} ${warning}`) && this.run("split_room", { room: picked[0], line: this.line }, "room_split"), !this.line || !picked.length || !this.data.docked))])];
  }

  panelSchedule() {
    const plans = this.data.schedule, save = (list, text) => this.run("set_schedule", { schedule: list }, text), plan = this.plan;
    const out = [h("div", { class: "list" }, plans.map((p, i) => h("div", { class: "item" },
      h("div", {}, `${p.time} · ${p.days.length === 7 ? this.t("every_day") : p.days.map((d) => this.day(d, "short")).join(", ")}`, h("small", {}, p.rooms.length ? p.rooms.map((id) => this.room(id)).join(", ") + (p.times > 1 ? ` · ${this.t("twice")}` : "") : this.t("whole_house"))),
      h("button", { class: p.enabled ? "on" : "", "aria-pressed": String(p.enabled), disabled: this.busy, onclick: () => save(plans.map((q, j) => (j === i ? { ...q, enabled: !q.enabled } : q)), "schedule_saved") }, this.t(p.enabled ? "is_on" : "is_off")),
      h("button", { class: "bad", "aria-label": this.t("delete_time"), disabled: this.busy, onclick: () => confirm(this.t("delete_time_ask", { time: p.time })) && save(plans.filter((_, j) => j !== i), "time_deleted") }, icon("mdi:delete")))))];
    if (!plan) return [plans.length ? null : h("p", { class: "note" }, this.t("no_schedule")), ...out,
      h("div", { class: "row" }, this.go("new_time", "mdi:plus", () => { this.plan = { time: "09:00", days: [], rooms: [], times: 1, enabled: true }; this.message = null; this.render(true); }))];
    const toggle = (list, v) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
    return [...out, h("div", { class: "row" }, h("span", {}, this.t("time")), h("input", { type: "time", value: plan.time, "aria-label": this.t("time"), oninput: (e) => { plan.time = e.target.value; } })),
      h("div", { class: "row" }, [0, 1, 2, 3, 4, 5, 6].map((i) => h("button", { class: plan.days.includes(i) ? "on" : "", "aria-label": this.day(i, "long"), "aria-pressed": String(plan.days.includes(i)), onclick: () => { plan.days = toggle(plan.days, i).sort(); this.render(true); } }, this.day(i, "narrow")))),
      h("p", { class: "note" }, this.t("no_room_whole_house")),
      h("div", { class: "row" }, (this.data.map ? this.data.map.rooms : []).map((r) => h("button", { class: plan.rooms.includes(r.id) ? "on" : "", "aria-pressed": String(plan.rooms.includes(r.id)), onclick: () => { plan.rooms = toggle(plan.rooms, r.id); this.render(true); } }, plan.rooms.includes(r.id) ? `${plan.rooms.indexOf(r.id) + 1}. ${this.room(r.id)}` : this.room(r.id)))),
      plan.rooms.length ? this.choice("passes", TIMES, plan.times, (v) => { plan.times = v; }) : null,
      h("div", { class: "row" }, this.go("save_time", "mdi:content-save", async () => {
        if (!plan.days.length || !plan.time) { this.message = { text: this.t("choose_time_day"), bad: true }; this.render(true); return; }
        if (await save([...plans, plan], "time_saved")) { this.plan = null; this.render(true); }
      }), this.go("cancel", "mdi:close", () => { this.plan = null; this.render(true); }, false, ""))];
  }

  panelHistory() {
    const when = (t) => new Date(t * 1000).toLocaleString(this.language, { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" });
    const list = this.data.history, open = async (item) => {
      this.busy = true; this.message = { text: this.t("fetching_map") }; this.render(true);
      try { this.past = { ...(await this._hass.callWS({ type: "xr500/map", record: item.id })), item }; this.message = null; }
      catch (err) { this.message = { text: this.explain(err), bad: true }; }
      this.busy = false; this.render(true);
    };
    if (!list.length) return [h("p", { class: "note" }, this.t("no_history"))];
    return [this.past ? h("div", { class: "row" }, this.go("back_to_map", "mdi:arrow-left", () => { this.past = null; this.render(true); })) : h("p", { class: "note" }, this.t("history_help")),
      h("div", { class: "list" }, list.map((c) => h("div", { class: "item" }, h("div", {}, when(c.time), h("small", {}, this.t("cleaned", { area: c.m2, minutes: c.minutes }))),
        h("button", { class: this.past && this.past.item.id === c.id ? "on" : "", disabled: this.busy, onclick: () => open(c) }, this.t("see")))))];
  }

  render(force) {
    if (this.message && "from" in this.message && this.message.from !== this.robotState) this.message = null;  // it did what was asked
    const root = this.shadowRoot;
    if (!this.svg) {
      this.svg = s("svg", { role: "img" });
      this.touch = h("div", { class: "map", onpointerdown: (e) => this.down(e), onpointermove: (e) => this.move(e), onpointerup: (e) => this.up(e), onpointercancel: (e) => this.up(e, true) }, this.svg);
      // While two fingers are on the map, or it is zoomed, the page must stay still.
      this.touch.addEventListener("touchmove", (e) => { if (e.cancelable && (e.touches.length > 1 || this.pinch || this.touch.classList.contains("still"))) e.preventDefault(); }, { passive: false });
      for (const name of ["gesturestart", "gesturechange"]) this.touch.addEventListener(name, (e) => e.preventDefault());  // iPhone: the page itself must not zoom
      this.touch.addEventListener("wheel", (e) => this.wheel(e), { passive: false });
      this.panel = h("div", { class: "panel" });
      this.fullButton = h("button", { onclick: () => this.toggleFull() }, icon("mdi:fullscreen"));
      this.card = h("ha-card", {}, this.touch, h("div", { class: "zoom" }, this.fullButton,
        this.closer = h("button", { onclick: () => this.zoom(0.6) }, icon("mdi:plus")), this.farther = h("button", { onclick: () => this.zoom(1 / 0.6) }, icon("mdi:minus"))), this.panel);
      this.dialog = h("dialog", { onclose: () => this.leaveFull() });
      root.append(h("style", {}, CSS), this.dialog, this.card);
      new ResizeObserver(() => { if (this.data && this.map && !this.drag && !this.pinch) this.drawMap(); }).observe(this.svg);
    }
    for (const [node, key] of [[this.svg, "map_label"], [this.dialog, "map_label"], [this.closer, "zoom_in"], [this.farther, "zoom_out"], [this.fullButton, this.full ? "leave_full_screen" : "full_screen"]]) node.setAttribute("aria-label", this.t(key));
    if (!this.data) { this.panel.replaceChildren(h("p", { class: this.problem ? "msg err" : "note" }, this.problem || this.t("loading"))); return; }
    if (!this.drag && !this.pinch) this.drawMap();
    // New data must not take away the field being typed in or the place in a list.
    if (!force && (root.activeElement && root.activeElement.tagName === "INPUT")) return;
    const list = this.panel.querySelector(".list"), scroll = list ? list.scrollTop : 0;
    const needsMap = !["schedule", "history"].includes(this.mode) && !this.data.map;
    const body = needsMap ? [h("p", { class: "note" }, this.t("no_map_yet"))] : this[PANELS[this.mode]]();
    this.panel.replaceChildren(h("div", { class: "modes" }, MODES.map(([id, name]) => h("button", { class: id === this.mode ? "on" : "", "aria-pressed": String(id === this.mode), disabled: this.busy, onclick: () => this.setMode(id) }, icon(name), this.t(`mode_${id}`)))),
      this.data.finding_place && !this.past ? h("p", { class: "note", role: "status" }, this.t("finding_place")) : "",
      ...body.filter(Boolean), ...(this.message || this.problem ? [h("div", { class: `msg${this.problem || this.message.bad ? " err" : ""}`, role: "status" }, this.problem || this.message.text)] : []));
    const now = this.panel.querySelector(".list");
    if (now) now.scrollTop = scroll;
  }
}

customElements.get("xr500-map") || customElements.define("xr500-map", XR500Map);
