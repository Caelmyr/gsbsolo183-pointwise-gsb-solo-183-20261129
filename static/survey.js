"use strict";

const element = id => document.getElementById(id);
const state = { workspaces: [], captures: [], survey: null, current: null, spots: [], tools: {}, points: [], pixel: null, results: [], active: null, tab: "measure", batch: null };
const labels = {
  minimum_cover:"Required coverage", min_coverage:"Required scale support",
  minimum_support:"Required image support", blue_trace_threshold:"Blue trace-cue threshold",
  half_width_mm:"Sample half-width (mm)", spacing_mm:"Station spacing (mm)",
  min_change:"Minimum crossing contrast", shift_x:"Horizontal shift (px)", shift_y:"Vertical shift (px)",
  second_shift_x:"Second photo horizontal shift (px)", second_shift_y:"Second photo vertical shift (px)",
  overlap_difference:"Overlap light difference", dark_limit:"Maximum groove light",
  lit_floor:"Minimum lit indicator light", panel_cutoff:"Receipt panel light floor", panel_change:"Panel light change", print_floor:"Dark print limit", band_px:"Panel band depth",
  gap_ceiling:"Dark gap light threshold",
  cell_px:"Section cell size (px)", rim_px:"Optical border width (px)", minimum_light:"Minimum original light",
  descriptor:"Image cue", radius:"Sampling radius (px)", gain_limit:"Maximum channel gain",
  max_conflict:"Maximum luminance difference", delta_light:"Luminance change limit",
  footprint_px:"Search footprint (px)", minimum_pixels:"Minimum pixels", reference_area_mm2:"Known area (mm²)",
  magenta_floor:"Copper tone colour cue", cyan_floor:"Cyan contrast", threshold_margin:"Cue ambiguity",
  minimum_clearance_mm:"Minimum image margin (mm)", maximum_blue_trace_cue:"Maximum blue trace cue",
};
const palettes = {
  relief:"linear-gradient(90deg,#1a2632,#315856,#769071,#d2bd83,#fcf0ca)",
  icefire:"linear-gradient(90deg,#0a2953,#61b4de,#f5f6f1,#bb3a45,#5b0a21)",
  gray:"linear-gradient(90deg,#161719,#f8f8f8)",
  moss:"linear-gradient(90deg,#0a181a,#167053,#abc069,#f9efa7)",
};
const tabs = ["measure", "results", "seating", "exchange"];

const fetchJSON = async (url, opts = {}) => {
  const response = await fetch(url, opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request did not complete.");
  return data;
};
const json = (body, method = "POST") => ({ method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
const capURL = (id, suffix) => "/api/captures/" + id + "/" + suffix;
const resURL = (id, suffix = "") => "/api/results/" + id + (suffix ? "/" + suffix : "");
const surveyURL = (suffix = "") => "/api/workspaces/" + state.survey.id + (suffix ? "/" + suffix : "");
const operation = () => element("operation").value;
const op = () => state.tools[operation()];
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const itemLabel = (key) => labels[key] || key.replaceAll("_", " ");
const valueLabel = value => value === null || value === undefined ? "—" : typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "object" ? JSON.stringify(value) : String(value);
const err = error => notice(error.message, true);

function notice(value, error = false) {
  element("notice").textContent = value;
  element("notice").classList.toggle("error", error);
}
function longDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString([], {hour12:false});
}
function option(value, title) {
  const item = make("option", title);
  item.value = value;
  return item;
}
function settings(values) {
  return new URLSearchParams(values).toString();
}
function setTools(tools) {
  state.tools = tools;
  const groups = new Map();
  const options = [];
  for (const [id, tool] of Object.entries(tools)) {
    if (!groups.has(tool.group)) {
      const group = make("optgroup");
      group.label = tool.group;
      groups.set(tool.group, group);
      options.push(group);
    }
    groups.get(tool.group).append(option(id, tool.title));
  }
  const selector = element("operation");
  selector.replaceChildren(...options);
  if (tools["projection-ledger"]) selector.value = "projection-ledger";
}
async function listSurveys() {
  const data = await fetchJSON("/api/workspaces");
  state.workspaces = data.workspaces;
  const picker = element("survey-select");
  picker.replaceChildren(option("", "Choose a survey"), ...data.workspaces.map(item => option(item.id, item.title)));
  if (state.survey) picker.value = state.survey.id;
}
async function loadSurvey(id, selected) {
  const data = await fetchJSON("/api/workspaces/" + id);
  state.survey = data.workspace;
  state.captures = data.captures;
  state.current = null;
  state.active = null;
  state.spots = [];
  element("survey-select").value = id;
  element("survey-title").textContent = data.workspace.title;
  element("survey-location").textContent = data.workspace.location || "Local survey";
  element("upload-capture").disabled = false;
  element("saved-detail").hidden = true;
  resetMarks();
  paintCaptures();
  if (state.captures.length) {
    await selectCapture(state.captures.find(item => item.id === selected) || state.captures[0]);
  } else {
    element("download-native-photo").hidden = true;
    element("figure").hidden = true;
    element("empty-view").hidden = false;
    element("capture-name").textContent = "Receipt viewer";
    element("capture-info").textContent = "Import an original projection or top-tier receipt.";
    updateFields();
  }
  await listFindings();
  remember();
}
function remember() {
  if (state.survey) localStorage.setItem("shimfolio-last", JSON.stringify({survey:state.survey.id,capture:state.current?.id}));
}
function paintCaptures() {
  const current = state.current?.id;
  const list = state.captures.map(item => {
    const button = make("button", undefined, "capture-button");
    button.type = "button";
    button.setAttribute("aria-pressed", String(item.id === current));
    const preview = make("img");
    preview.alt = "";
    preview.loading = "lazy";
    preview.src = capURL(item.id, "view.png") + "?view=original";
    const desc = make("span");
    const name = make("strong", item.measurement.name);
    const timestamp = make("small", item.measurement.captured_at.substring(11,16) + " UTC · " + item.width + "×" + item.height);
    desc.append(name, timestamp);
    button.append(preview, desc);
    button.addEventListener("click", () => selectCapture(item).catch(err));
    return button;
  });
  element("capture-list").replaceChildren(...list);
}
async function selectCapture(item) {
  state.current = item;
  resetMarks();
  paintCaptures();
  element("capture-name").textContent = item.measurement.name;
  const stock = item.measurement.specimen_kind === "unrecorded" ? "" : " · " + item.measurement.specimen_kind;
  const light = item.measurement.light_mode === "unrecorded" ? "" : " · " + item.measurement.light_mode + stock;
  element("capture-info").textContent = longDate(item.measurement.captured_at) + light + " · " + item.measurement.mm_per_pixel + " mm/px · " + Math.round(item.valid_fraction * 100) + "% valid" + (item.measurement.synthetic ? " · Synthetic exercise" : "");

  element("empty-view").hidden = true;
  element("figure").hidden = false;
  updateFields();
  showTab("measure");
  await Promise.all([paintView(), listSpots()]);
  remember();
}
async function paintView() {
  const item = state.current;
  if (!item) return;
  element("download-native-photo").href = capURL(item.id,"data/photo.png");
  element("download-native-photo").hidden = false;
  const view = element("view-style").value;
  const palette = element("palette").value;
  const response = await fetch(capURL(item.id,"view.png") + "?" + settings({view,palette}));
  if (!response.ok) throw new Error("The selected frame could not be displayed.");
  const blob = await response.blob();
  if (state.current?.id !== item.id || view !== element("view-style").value || palette !== element("palette").value) return;
  const image = element("capture-image");
  const fresh = URL.createObjectURL(blob);
  if (image.dataset.blob) URL.revokeObjectURL(image.dataset.blob);
  image.dataset.blob = fresh;
  image.src = fresh;
  const lower = response.headers.get("X-Display-Lower"), upper = response.headers.get("X-Display-Upper");
  element("scale-left").textContent = lower === null ? (view === "support" ? "Detector support" : "Original image") : lower + " luminance";
  element("scale-right").textContent = upper === null ? "" : upper;
  element("gradient").hidden = lower === null;
  element("gradient").style.background = palettes[palette];
  drawOverlay();
}
function resetMarks() {
  state.points = [];
  state.pixel = null;
  element("clear-marks").disabled = true;
  element("save-spot").disabled = true;
  element("point-reading").textContent = "";
  element("marks-status").textContent = "";
  drawOverlay();
}
function drawOverlay() {
  const canvas = element("overlay");
  const active = state.current;
  if (!active) return;
  canvas.width = active.width;
  canvas.height = active.height;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.points.length) return;
  const coords = state.points;
  context.strokeStyle = "#ecf4c2";
  context.fillStyle = "#e9d48d55";
  context.lineWidth = Math.max(1, canvas.width / 450);
  context.beginPath();
  context.moveTo(coords[0][0], coords[0][1]);
  for (const [x,y] of coords.slice(1)) context.lineTo(x,y);
  if (op()?.drawing === "polygon" && coords.length >= 3) {
    context.closePath();
    context.fill();
  }
  context.stroke();
  for (const [x,y] of coords) {
    context.fillStyle = "#faeec7";
    context.beginPath();
    context.arc(x,y,Math.max(2,canvas.width / 200),0,2*Math.PI);
    context.fill();
  }
}
function pointer(event) {
  const bounds = element("overlay").getBoundingClientRect();
  const item = state.current;
  if (!item || !bounds.width || !bounds.height) return null;
  const x = Math.max(0, Math.min(item.width - 1, Math.floor((event.clientX - bounds.left) * item.width / bounds.width)));
  const y = Math.max(0, Math.min(item.height - 1, Math.floor((event.clientY - bounds.top) * item.height / bounds.height)));
  return [x,y];
}
async function pick(event) {
  const item = state.current;
  const mark = pointer(event);
  if (!mark || !item) return;
  state.pixel = mark;
  if (op().drawing !== "none") {
    if ((op().drawing === "pair" && state.points.length === 2) || op().drawing === "point") state.points = [];
    if (state.points.length < 24) state.points.push(mark);
    element("clear-marks").disabled = !state.points.length;
    element("marks-status").textContent = state.points.length + (state.points.length === 1 ? " mark" : " marks");
    drawOverlay();
  }
  await readNativePoint(item,mark);
}
async function readNativePoint(item,mark) {
  const observed = await fetchJSON(capURL(item.id,"read") + "?" + settings({x:mark[0],y:mark[1]}));
  if (state.current?.id !== item.id || state.pixel !== mark) return;
  element("point-reading").textContent = "Pixel " + mark.join(", ") + " · " + (observed.centre_rgb === null ? "Unmeasured" : "RGB " + observed.centre_rgb.join(" / "));
  element("save-spot").disabled = !observed.valid;
}
async function listSpots() {
  const item = state.current;
  if (!item) {
    element("spots").replaceChildren();
    return;
  }
  const data = await fetchJSON(capURL(item.id,"spots"));
  if (state.current?.id !== item.id) return;
  state.spots = data.spots;
  const sheet = element("spot-contact");
  sheet.hidden = !state.spots.length;
  sheet.href = capURL(item.id,"spot-sheet.png");
  element("spots").replaceChildren(...data.spots.map(spot => {
    const marker = make("div", spot.title, "spot-item");
    marker.append(make("small", spot.x + ", " + spot.y + " · " + "RGB " + valueLabel(spot.observed.median_rgb)));
    return marker;
  }));
}
function configureField(key, initial) {
  const label = make("label", itemLabel(key), "field");
  const options = {descriptor:["blue_trace","copper_tone","shade"], model:["translation","rigid","affine"], palette:Object.keys(palettes)};
  const entry = options[key] ? make("select") : make("input");
  if (options[key]) entry.append(...options[key].map(value => option(value,value)));
  if (typeof initial === "number") {
    entry.type = "number";
    entry.step = "any";
  }
  entry.value = initial;
  entry.dataset.parameter = key;
  label.append(entry);
  return label;
}
function updateFields() {
  const tool = op();
  if (!tool) return;
  const instructions = {
    polygon:"Click three or more vertices to draw a measurement area. No marks selects the full frame.",
    line:"Click along the trace to add vertices. No marks uses the suggested line.",
    pair:"Click the two required locations on the image.",
    point:"Choose the measured source pixel.",
    none:"Click a pixel for a RGB reading.",
  };
  element("drawing-instructions").textContent = {
    "projection-ledger":"Mark the detector receipt field and give the original row and column tick addresses.",
    "top-witness":"Choose the actual saved orthographic strips while viewing the independent top-tier receipt.",
    "receipt-row":"Mark the two ends of an original receipt row.",
    "panel-ledger":"Mark two corners of the original coating patch.",
    "panel-repeat":"Choose a saved panel patch or mark another fixed area.",
  }[operation()] || instructions[tool.drawing];
  element("parameter-fields").replaceChildren(...Object.entries(tool.defaults).map(([field, value]) => configureField(field,value)));
  element("advanced").value = "";
  updateSavedOriginalField();
  const examples = {
    overlap: {tiles:[{x:0,y:0},{x:25,y:3}]},
    classify:{training:[{land:"blue_trace",points:[[36,58],[52,58],[52,74],[36,74]]},
                        {land:"copper_tone",points:[[253,58],[272,58],[272,74],[253,74]]}]},
    scale:{references:[{points:[[30,278],[62,278]],length_mm:.64}]},
    "projection-ledger":{points:[[69,57],[402,229]]},
    "top-witness":{},
    "receipt-row":{points:[[104,143],[353,143]],row:143},
    "panel-ledger":{points:[[286,67],[398,97]]},
    "panel-repeat":{points:[[286,67],[398,97]]},
  };
  element("advanced").placeholder = JSON.stringify(examples[operation()] || {});
  configureControlPatches(state.current?.measurement.synthetic && examples[operation()]);
  const others = state.captures.filter(item => item.id !== state.current?.id);
  const extra = element("other-captures");
  if (tool.maximum === 2 && !savedInput[operation()]?.pairOriginal) {
    const choice = make("select");
    choice.id = "secondary";
    choice.append(option("","Choose a capture"), ...others.map(x => option(x.id,x.measurement.name)));
    const label = make("label","Second capture");
    label.append(choice);
    extra.replaceChildren(label);
  } else if (tool.maximum > 2) {
    const listing = make("div", undefined, "check-list");
    for (const item of others) {
      const label = make("label", item.measurement.name, "check");
      const check = make("input");
      check.value = item.id;
      check.type = "checkbox";
      check.className = "timed-choice";
      label.prepend(check);
      listing.append(label);
    }
    extra.replaceChildren(make("p","Additional captures"), listing);
  } else {
    extra.replaceChildren();
  }
  element("preview").disabled = !state.current;
  element("save").disabled = !state.current;
  element("analysis-result").hidden = true;
}
function configureControlPatches(example) {
  const container = element("control-patches");
  container.replaceChildren();
  container.hidden = !example;
  if (!example) return;
  const demo = make("button", "Load exercise positions");
  demo.type = "button";
  demo.addEventListener("click", () => {
    element("advanced").value = JSON.stringify(example,null,2);
    element("clear-marks").click();
    notice("Exercise positions loaded.");
  });
  container.append(demo);
}

const savedInput = {
  "top-witness": {source:"projection-ledger", parameter:"projection_finding", label:"Saved orthographic strips", pairOriginal:true,
    readout:guide => guide.bounds_xyxy.join(", ")},
  "panel-repeat": {source:"panel-ledger", parameter:"panel_finding", label:"Saved receipt panel",
    readout:guide => guide.bounds_xyxy.join(", ")},
};

function updateSavedOriginalField() {
  const config = savedInput[operation()];
  const field = element("saved-original-field");
  field.hidden = !config;
  if (!config) return;
  element("saved-original-label").textContent = config.label;
  const select = element("saved-original");
  const previous = select.value;
  const available = state.results.filter(item => item.operation === config.source && item.report.guidance);
  select.replaceChildren(option("", config.pairOriginal ? "Choose a saved orthographic receipt" : "Use the current outline"), ...available.map(item =>
    option(item.id, item.report.captures[0].name + " · " + config.readout(item.report.guidance))
  ));
  if (available.some(item => item.id === previous)) select.value = previous;
}

function useSavedOriginal(params) {
  const config = savedInput[operation()];
  const id = element("saved-original").value;
  if (!config || !id) return;
  const item = state.results.find(result => result.id === id && result.operation === config.source);
  const source = state.captures.find(capture => capture.id === item?.captures[0]);
  const guide = item?.report.guidance;
  const current = state.current;
  if (!source || !guide || guide.grid[0] !== current.height || guide.grid[1] !== current.width
      || Math.abs(source.measurement.mm_per_pixel/current.measurement.mm_per_pixel-1) > .005
      || source.measurement.orientation !== current.measurement.orientation) {
    throw new Error("Choose a repeat on the same detector grid, pixel spacing and orientation.");
  }
  params[config.parameter] = guide;
  return source.id;
}

function inputForMeasurement(save) {
  const selected = state.current;
  const tool = op();
  if (!selected) throw new Error("Choose a capture first.");
  const captures = [selected.id];
  if (tool.maximum === 2 && element("secondary")?.value) captures.push(element("secondary").value);
  if (tool.maximum > 2) captures.push(...Array.from(document.querySelectorAll(".timed-choice:checked")).map(item => item.value));
  const params = {};
  for (const input of document.querySelectorAll("[data-parameter]")) {
    if (!input.value) continue;
    params[input.dataset.parameter] = input.type === "number" ? Number(input.value) : input.value;
  }
  const custom = element("advanced").value.trim();
  if (custom || ["overlap","classify","scale"].includes(operation())) {
    const advanced = JSON.parse(custom || element("advanced").placeholder);
    if (!advanced || typeof advanced !== "object" || Array.isArray(advanced)) throw new Error("Advanced parameters must be a JSON object.");
    Object.assign(params, advanced);
  }
  if (state.points.length) {
    if (tool.drawing === "pair" && state.points.length !== 2) throw new Error("Mark two locations on the image.");
    if (tool.drawing === "line" && state.points.length < 2) throw new Error("Mark at least two profile points.");
    if (tool.drawing === "polygon" && state.points.length < 3) throw new Error("Mark at least three polygon vertices.");
    if (tool.drawing === "pair") params.markers = state.points;
    else if (tool.drawing === "point") [params.x,params.y] = state.points[0];
    else if (tool.drawing !== "none") params.points = state.points;
  }
  if (savedInput[operation()]) {
    const original = useSavedOriginal(params);
    if (savedInput[operation()].pairOriginal) {
      if (!original) throw new Error("Choose a saved result with its original input.");
      captures.push(original);
    }
  }
  if (captures.length < tool.minimum) throw new Error("Select at least " + tool.minimum + " captures.");
  return { operation:operation(), captures, params, save };
}
function metrics(target, statistics) {
  const stats = make("div",undefined,"metrics");
  for (const [name,value] of Object.entries(statistics || {})) {
    const metric = make("div", undefined, "metric");
    metric.append(make("strong",valueLabel(value)), make("small",itemLabel(name)));
    stats.append(metric);
  }
  target.replaceChildren(stats);
}
function profileChart(item) {
  const values =  item.blue_trace_cue || item.reference_blue_trace_cue || item.luminance;
  if (!Array.isArray(values)) return null;
  const finite = values.filter(x => x !== null);
  if (!finite.length) return null;
  const canvas = make("canvas",undefined,"profile-chart");
  canvas.width = 360;
  canvas.height = 120;
  const draw = canvas.getContext("2d");
  const min = Math.min(...finite), max = Math.max(...finite);
  draw.strokeStyle = "#a9e5ae";
  draw.lineWidth = 1.7;
  draw.beginPath();
  let pen = false;
  for (const [index,value] of values.entries()) {
    if (value === null) {pen = false; continue;}
    const x = 8 + index / Math.max(1, values.length - 1) * 344;
    const y = 109 - (value - min) / Math.max(0.01,max - min) * 98;
    if (!pen) draw.moveTo(x,y);
    else draw.lineTo(x,y);
    pen = true;
  }
  draw.stroke();
  return canvas;
}
function reportData(target, report) {
  const result = [];
  if (report.legend) result.push(make("p",report.legend));
  if (report.decision?.reason) result.push(make("p",report.decision.reason));
  if (report.profile) {
    const profile = profileChart(report.profile);
    if (profile) result.push(profile);
  }
  for (const [key, rows] of Object.entries(report)) {
    if (key === "captures" || !Array.isArray(rows) || !rows.length || Array.isArray(rows[0]) || typeof rows[0] !== "object") continue;
    const detail = make("details",undefined,"data-block");
    const summary = make("summary",itemLabel(key) + " · " + rows.length);
    const content = make("div",undefined,"table-scroll");
    const table = make("table");
    const header = make("tr");
    const cols = Object.keys(rows[0]);
    header.append(...cols.map(name => make("th",itemLabel(name))));
    table.append(header);
    for (const row of rows.slice(0, 120)) {
      const tr = make("tr");
      tr.append(...cols.map(name => make("td",valueLabel(row[name]))));
      table.append(tr);
    }
    content.append(table);
    detail.append(summary,content);
    result.push(detail);
  }
  target.replaceChildren(...result);
}
async function measure(save) {
  const body = inputForMeasurement(save);
  notice(save ? "Saving finding…" : "Measuring…");
  element("save").disabled = element("preview").disabled = true;
  try {
    const response = await fetchJSON(surveyURL("measure"), json(body));
    const report = response.report;
    element("analysis-result").hidden = false;
    element("analysis-title").textContent = report.title;
    metrics(element("analysis-stats"), report.statistics);
    reportData(element("analysis-details"), report);
    notice(save ? "Finding saved." : "Measurement complete.");
    if (save) {
      await listFindings();
      await showFinding(response.id);
      showTab("results");
    }
  } finally {
    element("save").disabled = element("preview").disabled = !state.current;
  }
}
function showTab(key) {
  state.tab = key;
  for (const tab of tabs) {
    element(tab + "-panel").hidden = tab !== key;
    if (tab === key) element(tab + "-tab").setAttribute("aria-current", "page");
    else element(tab + "-tab").removeAttribute("aria-current");
  }
  if (key === "seating" && state.survey) listSeatingPlans().catch(err);
}
async function listFindings() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("results"));
  state.results = data.results;
  element("result-count").textContent = data.results.length || "";
  paintFindings();
  updateSavedOriginalField();
}
function paintFindings() {
  const choices = state.results.map(item => {
    const button = make("button",item.title + (item.review ? " · " + item.review.status : ""));
    button.setAttribute("aria-pressed", String(item.id === state.active?.id));
    button.addEventListener("click", () => showFinding(item.id).catch(err));
    return button;
  });
  element("saved-list").replaceChildren(...choices.length ? choices : [make("p","No findings have been saved.")]);
  element("exchange-items").replaceChildren(...state.results.map(item => {
    const label = make("label",item.title,"check");
    const checkbox = make("input");
    checkbox.type = "checkbox";
    checkbox.value = item.id;
    label.prepend(checkbox);
    return label;
  }));
}
async function showFinding(id) {
  const [data, layers] = await Promise.all([fetchJSON(resURL(id)),fetchJSON(resURL(id,"layers"))]);
  state.active = data;
  element("saved-detail").hidden = false;
  element("saved-title").textContent = data.report.title;
  element("saved-info").textContent = longDate(data.created_at) + " · " + data.report.unit + " · " + data.report.captures.map(cap => cap.name).join(", ");
  element("result-layer").replaceChildren(option("none","Measurements only"), ...layers.layers.map(layer => option(layer,itemLabel(layer))));
  if (layers.layers.includes(data.report.default_layer)) element("result-layer").value = data.report.default_layer;
  element("table-choice").replaceChildren(...data.tables.map(table => option(table,itemLabel(table))));
  element("eligible").textContent = data.review.eligibility.reason;
  element("verify-result").disabled = !data.review.eligibility.eligible;
  element("status-history").replaceChildren(...data.review.history.map(row => make("p",row.status + " · " + row.reviewer + " · " + longDate(row.recorded_at) + (row.note ? " · " + row.note : ""))));
  metrics(element("saved-stats"), data.report.statistics);
  reportData(element("saved-data"), data.report);
  updateEvidenceLinks();
  paintFindings();
}
function updateEvidenceLinks() {
  const id = state.active?.id;
  if (!id) return;
  const layer = element("result-layer").value;
  const selected = {layer};
  element("saved-image").src = resURL(id,"view.png") + "?" + settings(selected);
  element("download-plate").href = resURL(id,"plate.png") + "?" + settings(selected);
  element("download-grid").href = resURL(id,"grid.csv");
  element("download-table").href = resURL(id,"table.csv") + "?" + settings({name:element("table-choice").value});
}
async function review(status) {
  const data = state.active;
  if (!data) return;
  const payload = {
    status, revision:data.review.decision?.revision || 0, reviewer:element("reviewer").value,
    note:element("review-note").value,
  };
  await fetchJSON(resURL(data.id,"review"),json(payload));
  await listFindings();
  await showFinding(data.id);
  notice("Inspection decision saved.");
}
async function saveBundle() {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("exchange"), json({results:ids,include_captures:element("with-original").checked}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"shimfolio-evidence.zip");
}
async function saveDownload(response, name) {
  const anchor = make("a");
  const href = URL.createObjectURL(await response.blob());
  anchor.href = href;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(href),3000);
}
const on = (id,event,handler) => element(id).addEventListener(event,handler);
const click = (id,action) => on(id,"click",() => Promise.resolve().then(action).catch(err));
const submit = (id,action) => on(id,"submit",ev => {ev.preventDefault(); Promise.resolve().then(action).catch(err);});
on("overlay","pointermove",ev => {
  const point = pointer(ev);
  if (point) element("cursor-position").textContent = "x " + point[0] + " · y " + point[1];
});
on("overlay","click",ev => pick(ev).catch(err));
on("capture-image","load",drawOverlay);
on("operation","change",() => {resetMarks(); updateFields();});
on("survey-select","change",ev => {if (ev.target.value) loadSurvey(ev.target.value).catch(err);});
on("view-style","change",() => paintView().catch(err));
on("palette","change",() => paintView().catch(err));
on("result-layer","change",updateEvidenceLinks);
on("table-choice","change",updateEvidenceLinks);
click("clear-marks",resetMarks);
click("open-demo",async () => {
  notice("Opening the receipt set…");
  const survey = await fetchJSON("/api/workspaces/demo",json({}));
  await listSurveys();
  await loadSurvey(survey.id);
  notice("Demo strip ready.");
});
click("new-survey",() => element("survey-dialog").showModal());
click("upload-capture",() => element("upload-dialog").showModal());
click("save-spot",() => element("spot-dialog").showModal());
for (const key of tabs) click(key + "-tab",() => showTab(key));
for (const button of document.querySelectorAll("[data-close]")) button.addEventListener("click",() => element(button.dataset.close).close());
click("preview",() => measure(false));
click("save",() => measure(true));
click("retake-result",() => review("retake"));
click("reproduce-result",async () => {
  if (!state.active) return;
  const data = await fetchJSON(resURL(state.active.id,"reproduce"),json({}));
  notice(data.match ? "The rerun matches the saved report and all measurement planes." : "One or more saved measurements differ from a rerun.", !data.match);
});
click("export-exchange",saveBundle);
click("export-field-sheet",async () => {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("field-sheet.pdf"),json({results:ids}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"shimfolio-field-sheet.pdf");
});
submit("batch-form",async () => {
  if (!state.survey) throw new Error("Open the target survey first.");
  const form = element("batch-form");
  const data = await fetchJSON(surveyURL("intake/preview"),{method:"POST",body:new FormData(form)});
  state.batch = {survey:state.survey.id, file:form.elements.bundle.files[0], checksum:data.checksum};
  element("batch-verification").replaceChildren(
    make("p",data.title + " · " + data.count + " capture(s)"),
    ...data.captures.map(item => make("p",item.name + " · " + item.measured_pixels + " measured pixels"))
  );
  element("batch-commit").disabled = false;
});
click("batch-commit",async () => {
  const form = element("batch-form");
  const batch = state.batch;
  if (!state.survey || !batch || batch.survey !== state.survey.id || batch.file !== form.elements.bundle.files[0]) {
    throw new Error("Preview the selected capture archive in this survey first.");
  }
  const body = new FormData(form);
  body.set("checksum",batch.checksum);
  const data = await fetchJSON(surveyURL("intake/commit"),{method:"POST",body});
  await loadSurvey(state.survey.id);
  element("batch-commit").disabled = true;
  notice(data.previously_imported ? "This capture archive was previously imported." : "Capture archive imported.");
});
submit("survey-form",async () => {
  const form = element("survey-form");
  const survey = await fetchJSON("/api/workspaces",json(Object.fromEntries(new FormData(form))));
  element("survey-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(survey.id);
});
submit("upload-form",async () => {
  if (!state.survey) return;
  const form = element("upload-form");
  const item = await fetchJSON(surveyURL("captures"),{method:"POST",body:new FormData(form)});
  element("upload-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(state.survey.id,item.id);
  notice("Capture saved.");
});
submit("spot-form",async () => {
  if (!state.current || !state.pixel) return;
  const form = element("spot-form");
  const body = Object.fromEntries(new FormData(form));
  [body.x,body.y] = state.pixel;
  await fetchJSON(capURL(state.current.id,"spots"),json(body));
  element("spot-dialog").close();
  form.reset();
  await listSpots();
});
submit("review-form",() => review("verified"));
submit("check-exchange",async () => {
  const form = element("check-exchange");
  const response = await fetchJSON("/api/exchange/verify",{method:"POST",body:new FormData(form)});
  element("restore-exchange").hidden = !response.originals.every(item => item.original_included);
  element("exchange-verification").replaceChildren(
    make("p",response.survey + " · " + response.results.length + " findings · all declared checksums verified."),
    ...response.originals.map(item => make("p",item.name + " · " + (item.original_included ? "Original plane checked" : "Reference only")))
  );
});
click("restore-exchange",async () => {
  const form = element("check-exchange");
  const data = await fetchJSON("/api/exchange/restore",{method:"POST",body:new FormData(form)});
  await listSurveys();
  await loadSurvey(data.survey.id);
  notice("Restored " + data.results + " findings for independent review.");
});
// ---------------------------------------------------------------------------
// Rigid gauge-plate seating and repeat verification
// ---------------------------------------------------------------------------

const seatingState = { preview: null, chosen: null, plan: null };

const SAMPLE_FEET = [
  ["f0", 0, 0, 10, 0], ["f1", 10, 0, 10, 0], ["f2", 10, 10, 10, 0],
  ["f3", 0, 10, 10, 0], ["f4", 10, 5, 10, 0], ["f5", 0, 5, 10, 0],
];
const rowsToText = rows => rows.map(row => row.join(", ")).join("\n");

function numberList(text, name, width) {
  const lines = text.split("\n").map(line => line.trim()).filter(Boolean);
  if (!lines.length) throw new Error("Enter at least one " + name + " row.");
  return lines.map((line, index) => {
    const cells = line.split(",").map(cell => cell.trim());
    if (cells.length !== width) throw new Error(`${name} row ${index + 1} needs ${width} comma-separated values.`);
    return cells;
  });
}

function seatingPayload() {
  const feet = numberList(element("seating-feet").value, "support foot", 5).map(cells => {
    const [id, x, y, lit, missed] = cells;
    const row = { id, position: [Number(x), Number(y)], lit: Number(lit) };
    if (missed !== "") row.missed = Number(missed);
    return row;
  });
  const work_area = numberList(element("seating-work").value, "work-area point", 2)
    .map(cells => [Number(cells[0]), Number(cells[1])]);
  const windows = numberList(element("seating-windows").value, "probe window", 4).map(cells => ({
    id: cells[0], position: [Number(cells[1]), Number(cells[2])], height_limit: Number(cells[3]),
  }));
  const payload = {
    reading_error: Number(element("seating-error").value),
    feet, work_area, windows,
  };
  const thickness = element("seating-shim-thickness").value;
  if (thickness !== "") {
    const allowed = element("seating-shim-feet").value.split(",").map(item => item.trim()).filter(Boolean);
    payload.shim = { thickness: Number(thickness), allowed_feet: allowed };
  }
  return payload;
}

function paintWindowSummary(report) {
  const target = element("seating-window-summary");
  target.replaceChildren(...report.window_summary.map(row => {
    const card = make("div", undefined, "arrangement-card");
    card.append(
      make("h4", `${row.window} · limit ${row.limit}`),
      make("div", `Plate-bottom band ${valueLabel(row.min_plate_bottom)} … ${valueLabel(row.max_plate_bottom)}`),
      make("div", row.guaranteed_usable ? "Guaranteed usable in every explaining pose"
                                        : "Not guaranteed — some explaining pose reaches the limit",
           row.guaranteed_usable ? "verdict-held" : "verdict-inconclusive"),
    );
    return card;
  }));
}

function paintArrangements(report) {
  const target = element("seating-arrangements");
  if (!report.arrangements.length) {
    target.replaceChildren(make("p", "No standing seating arrangement: the work area cannot be carried without penetrating a foot."));
    return;
  }
  target.replaceChildren(...report.arrangements.map((arrangement, index) => {
    const card = make("button", undefined, "arrangement-card");
    card.type = "button";
    card.setAttribute("aria-pressed", String(seatingState.chosen === index));
    const title = (arrangement.shim_foot ? `Shim on ${arrangement.shim_foot} (${arrangement.shim_thickness})` : "No shim")
      + " · " + arrangement.contact_feet.length + " contact feet";
    const kv = make("div", undefined, "kv");
    kv.append(
      make("span", "Contacts: " + arrangement.contact_feet.join(", ")),
      make("span", "Plane z = " + `${arrangement.witness_plane.a}x + ${arrangement.witness_plane.b}y + ${arrangement.witness_plane.c}`),
    );
    const windows = make("div");
    for (const row of arrangement.windows) {
      const line = make("label", undefined, "check");
      const checkbox = make("input");
      checkbox.type = "checkbox";
      checkbox.value = row.window;
      checkbox.checked = row.guaranteed_usable;
      checkbox.disabled = !row.guaranteed_usable;
      line.append(checkbox, `${row.window}: max ${valueLabel(row.max_plate_bottom)} / limit ${row.limit} · `
        + (row.guaranteed_usable ? "guaranteed usable" : "not guaranteed"));
      line.classList.add(row.guaranteed_usable ? "verdict-held" : "verdict-inconclusive");
      windows.append(line);
    }
    card.append(make("h4", title), kv, windows);
    card.addEventListener("click", () => {
      seatingState.chosen = index;
      element("seating-save").disabled = false;
      paintArrangements(report);
    });
    return card;
  }));
}

async function previewSeating() {
  if (!state.survey) throw new Error("Open a survey first.");
  const plan_input = seatingPayload();
  const report = await fetchJSON(surveyURL("seating/preview"), json({ ...plan_input }));
  seatingState.preview = { plan_input, report };
  seatingState.chosen = null;
  element("seating-save").disabled = true;
  element("seating-status").textContent =
    `${report.arrangement_count} standing arrangement(s) · ${report.feet.length} feet · reading error ${report.reading_error}`;
  paintArrangements(report);
  paintWindowSummary(report);
  notice("Seating preview complete.");
}

async function saveSeating() {
  if (!state.survey) throw new Error("Open a survey first.");
  const { plan_input, report } = seatingState.preview || {};
  if (!report || seatingState.chosen === null) throw new Error("Preview and choose a standing arrangement first.");
  const arrangement = report.arrangements[seatingState.chosen];
  const cards = element("seating-arrangements").querySelectorAll(".arrangement-card");
  const checked = cards[seatingState.chosen]?.querySelectorAll("input:checked");
  const kept = Array.from(checked || []).map(input => input.value);
  if (!kept.length) throw new Error("Select at least one guaranteed window to keep.");
  const saved = await fetchJSON(surveyURL("seating"), json({
    title: element("seating-title").value || "Seating plan",
    plan_input,
    selection: { shim_foot: arrangement.shim_foot, contact_feet: arrangement.contact_feet, kept_windows: kept },
  }));
  notice("Seating plan saved.");
  await listSeatingPlans();
  await openSeatingPlan(saved.id);
}

async function listSeatingPlans() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("seating"));
  const target = element("seating-plans");
  target.replaceChildren(...(data.plans.length ? data.plans : [make("p", "No seating plans saved yet.")]).map(plan => {
    const button = make("button", `${plan.title} · ${plan.selection.contact_feet.length} contacts`);
    button.setAttribute("aria-pressed", String(seatingState.plan?.id === plan.id));
    button.addEventListener("click", () => openSeatingPlan(plan.id).catch(err));
    return button;
  }));
}

function tableBlock(rows, columns) {
  if (!rows || !rows.length) return make("p", "—");
  const table = make("table");
  const header = make("tr");
  header.append(...columns.map(name => make("th", itemLabel(name))));
  table.append(header);
  for (const row of rows) {
    const tr = make("tr");
    tr.append(...columns.map(name => make("td", valueLabel(row[name]))));
    table.append(tr);
  }
  const scroll = make("div", undefined, "table-scroll");
  scroll.append(table);
  const detail = make("details", undefined, "data-block");
  detail.append(make("summary", `${rows.length} row(s)`), scroll);
  detail.open = true;
  return detail;
}

async function openSeatingPlan(planId) {
  const plan = await fetchJSON("/api/seating/" + planId);
  seatingState.plan = plan;
  element("seating-detail").hidden = false;
  element("seating-detail-title").textContent = plan.title;
  const sel = plan.selection;
  element("seating-detail-info").textContent =
    `Shim: ${sel.shim_foot || "none"} · contacts: ${sel.contact_feet.join(", ")} · kept windows: ${sel.kept_windows.join(", ")}`;
  element("seating-selection").replaceChildren(
    tableBlock(plan.plan_report.window_summary,
               ["window", "limit", "min_plate_bottom", "max_plate_bottom", "guaranteed_usable"]),
  );
  element("repeat-loading-a").value = rowsToText(plan.plan_input.feet.map(f => [f.id, f.lit, f.missed ?? 0]));
  element("repeat-loading-b").value = rowsToText(plan.plan_input.feet.map(f => [f.id, f.lit, f.missed ?? 0]));
  element("repeat-points").value = plan.plan_input.work_area.map(p => p.join(", ")).join("\n");
  paintRepeatHistory(plan.repeat_checks);
  listSeatingPlans();
}

function verdictClass(status) {
  return "verdict-" + status;
}

function paintRepeatHistory(checks) {
  const target = element("repeat-history");
  target.replaceChildren(...(checks.length ? checks : [make("p", "No repeat checks yet.")]).map(check => {
    const card = make("div", undefined, "arrangement-card");
    card.append(
      make("h4", longDate(check.created_at)),
      make("div", check.report.status + " — " + check.report.reason, verdictClass(check.report.status)),
    );
    return card;
  }));
}

function repeatPayload() {
  const plan = seatingState.plan;
  const parseLoading = text => numberList(text, "repeat loading", 3).map(cells => {
    const row = { id: cells[0], lit: Number(cells[1]) };
    if (cells[2] !== "") row.missed = Number(cells[2]);
    return row;
  });
  return {
    reading_error: Number(element("repeat-error").value),
    swing_limit: Number(element("repeat-swing").value),
    check_points: numberList(element("repeat-points").value, "check point", 2)
      .map(cells => [Number(cells[0]), Number(cells[1])]),
    loadings: [parseLoading(element("repeat-loading-a").value),
               parseLoading(element("repeat-loading-b").value)],
  };
}

async function submitRepeat(event) {
  event.preventDefault();
  const plan = seatingState.plan;
  if (!plan) throw new Error("Open a saved seating plan first.");
  const saved = await fetchJSON(`/api/seating/${plan.id}/repeat`, json(repeatPayload()));
  const report = saved.report;
  const target = element("repeat-result");
  target.replaceChildren(
    make("h4", report.status, verdictClass(report.status)),
    make("p", report.reason),
    tableBlock(report.swing_checks, ["position", "verdict", "swing_limit", "loading_height_bands",
                                     "reloading_difference_band"]),
    tableBlock(report.window_checks, ["window", "limit", "verdict", "per_loading"]),
  );
  plan.repeat_checks = [saved, ...(plan.repeat_checks || [])];
  paintRepeatHistory(plan.repeat_checks);
  notice("Repeat verification recorded as " + report.status + ".");
}

function fillSeatingSample() {
  element("seating-feet").value = rowsToText(SAMPLE_FEET);
  element("seating-work").value = rowsToText([[4.9, 4.9], [5.1, 4.9], [5.1, 5.1], [4.9, 5.1]]);
  element("seating-windows").value = rowsToText([["low-a", 5, 5, 10.5], ["corner", 0, 0, 11]]);
  element("seating-shim-thickness").value = "1";
  element("seating-shim-feet").value = "f0";
}

click("seating-preview", previewSeating);
click("seating-save", saveSeating);
click("seating-sample", fillSeatingSample);
submit("repeat-form", submitRepeat);

async function boot() {
  const toolData = await fetchJSON("/api/tools");
  setTools(toolData.tools);
  updateFields();
  await listSurveys();
  let recent = null;
  try { recent = JSON.parse(localStorage.getItem("shimfolio-last")); } catch {}
  if (recent?.survey && state.workspaces.some(item => item.id === recent.survey)) await loadSurvey(recent.survey,recent.capture);
}
boot().catch(err);
