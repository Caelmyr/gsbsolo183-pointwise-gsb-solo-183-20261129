"use strict";

/* Repeatable sliding-tile stage ledger for the Receipt panel repeat tab.
   The physical rules live in the Python engine; this file only edits cards,
   calls the planning/verification endpoints and renders the adopted push
   sequence and repair verdicts. */

(function () {
  const el = id => document.getElementById(id);
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };

  const slideState = {
    cabinets: [], cabinet: null, orders: [], order: null,
    plan: null, selected: null, findings: [], repairs: [], photos: [], activeFindingId: null,
  };

  const api = {
    async get(url) {
      const response = await fetch(url);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "The slide request failed.");
      return data;
    },
    async post(url, body) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "The slide request failed.");
      return data;
    },
  };

  const status = (node, message, error = false) => {
    node.textContent = message;
    node.classList.toggle("error", !!error);
  };

  const option = (value, label) => {
    const item = make("option", label);
    item.value = value || "";
    return item;
  };

  const parseJson = (node, label) => {
    const raw = node.value.trim();
    if (!raw) throw new Error(`Paste the ${label} JSON first.`);
    try {
      return JSON.parse(raw);
    } catch (exc) {
      throw new Error(`${label} JSON is not parseable: ${exc.message}`);
    }
  };

  const SURVEY = () => window.state && window.state.survey ? window.state.survey.id : null;

  const SAMPLE_CABINET = {
    title: "Dual-shunt sample cabinet",
    seats: [
      { seat: "L1", role: "inlet", plate: ["L1"] },
      { seat: "L2", role: "lane", plate: ["L2"] },
      { seat: "L3", role: "inner-end", plate: ["L3"] },
      { seat: "R1", role: "inlet", plate: ["R1"] },
      { seat: "R2", role: "lane", plate: ["R2"] },
      { seat: "R3", role: "inner-end", plate: ["R3"] },
      { seat: "LS", role: "siding", plate: ["LS"] },
      { seat: "RS", role: "siding", plate: ["RS"] },
    ],
    runs: [
      { ends: ["L1", "L2"], kind: "lane", open: true },
      { ends: ["L2", "L3"], kind: "lane", open: true },
      { ends: ["R1", "R2"], kind: "lane", open: true },
      { ends: ["R2", "R3"], kind: "lane", open: true },
      { ends: ["L1", "R1"], kind: "bridge", open: true },
      { ends: ["LS", "L2"], kind: "siding", open: false },
      { ends: ["RS", "R2"], kind: "siding", open: true },
    ],
  };

  const SAMPLE_ORDER = {
    tiles: ["A", "B", "C", "D", "E", "F", "G"],
    facing: [
      { seat: "L1", tile: null }, { seat: "L2", tile: "A" }, { seat: "L3", tile: "B" },
      { seat: "R1", tile: "C" }, { seat: "R2", tile: "D" }, { seat: "R3", tile: "E" },
      { seat: "LS", tile: "F" }, { seat: "RS", tile: "G" },
    ],
    scenes: [{ name: "Scene 1", wants: [{ seat: "L2", tile: "A" }] }],
  };

  async function loadCabinets() {
    const survey = SURVEY();
    if (!survey) return;
    const data = await api.get(`/api/workspaces/${survey}/slide/cabinets`);
    slideState.cabinets = data.cabinets;
    const select = el("slide-cabinet-select");
    select.replaceChildren(option("", "Choose a cabinet"), ...data.cabinets.map(item => option(item.id, item.title)));
    if (slideState.cabinet && data.cabinets.some(item => item.id === slideState.cabinet.id)) {
      select.value = slideState.cabinet.id;
    }
  }

  async function chooseCabinet(id) {
    if (!id) {
      slideState.cabinet = null;
      slideState.orders = [];
      el("slide-order-select").replaceChildren(option("", "Save a cabinet first"));
      return;
    }
    const data = await api.get(`/api/slide/cabinets/${id}`);
    slideState.cabinet = data.cabinet;
    el("slide-cabinet-json").value = JSON.stringify(data.model, null, 2);
    await loadOrders();
  }

  async function loadOrders() {
    if (!slideState.cabinet) return;
    const data = await api.get(`/api/slide/cabinets/${slideState.cabinet.id}/orders`);
    slideState.orders = data.orders;
    const select = el("slide-order-select");
    select.replaceChildren(option("", "Choose a work order"), ...data.orders.map(item =>
      option(item.id, `${item.label} · ${item.summary.scene_count} scene(s) · empty at ${item.summary.start_empty}`)));
  }

  async function chooseOrder(id) {
    if (!id) {
      slideState.order = null;
      return;
    }
    const data = await api.get(`/api/slide/orders/${id}`);
    slideState.order = data.order;
    slideState.findings = data.findings;
    slideState.repairs = data.repairs;
    el("slide-order-json").value = JSON.stringify(data.model, null, 2);
    el("slide-plan-status").textContent = "";
    slideState.plan = null;
    slideState.selected = null;
    renderSolutionPicker();
    renderFindings();
    renderRepairPicker();
    renderRepairDetail();
  }

  function renderSolutionPicker() {
    const select = el("slide-solution-select");
    const plan = slideState.plan;
    if (!plan || !plan.solutions.length) {
      select.replaceChildren(option("", "Plan performances first"));
      el("slide-solution-detail").replaceChildren();
      return;
    }
    select.replaceChildren(...plan.solutions.map((solution, index) =>
      option(String(index), `Bill ${index + 1} · ${solution.completed_count} scene(s) · ${solution.move_count} pushes · ${solution.completed_scenes.join(", ") || "no scene"}`)));
    renderSolutionDetail();
  }

  function renderSolutionDetail() {
    const target = el("slide-solution-detail");
    target.replaceChildren();
    const plan = slideState.plan;
    if (!plan || !plan.solutions.length) return;
    const index = Number(el("slide-solution-select").value || 0);
    const solution = plan.solutions[index];
    slideState.selected = solution;
    const head = make("div", undefined, "metrics");
    head.append(
      metric(solution.move_count, "pushes"),
      metric(solution.completed_count, "complete scenes"),
      metric(solution.empty_returns ? "Yes" : "No", "empty seat returns"),
    );
    target.append(head);
    const scenes = make("div", undefined, "data-block");
    for (const scene of solution.scenes) {
      const row = make("p", `${scene.complete ? "✓" : "✗"} ${scene.name}${scene.complete ? "" : ` — missing ${scene.missing.map(req => `${req.tile}@${req.seat}`).join(", ")}`}`);
      row.classList.toggle("error", !scene.complete);
      scenes.append(row);
    }
    target.append(scenes);
    const steps = make("details", undefined, "data-block");
    steps.append(make("summary", `Every push (${solution.move_count})`));
    const table = make("table");
    table.append(make("tr"));
    table.querySelector("tr").append(make("th", "Step"), make("th", "Tile"), make("th", "From"), make("th", "To"), make("th", "New empty"));
    for (const move of solution.moves) {
      const row = make("tr");
      row.append(make("td", String(move.step ?? "")), make("td", move.tile), make("td", move.from), make("td", move.to), make("td", move.empty ?? move.to));
      table.append(row);
    }
    steps.append(table);
    target.append(steps);
    const finalLayout = make("details", undefined, "data-block");
    finalLayout.append(make("summary", "Final facing"));
    const layout = make("table");
    for (const row of solution.final_facing) {
      const tr = make("tr");
      tr.append(make("td", row.seat), make("td", row.tile === null ? "empty" : row.tile));
      layout.append(tr);
    }
    finalLayout.append(layout);
    target.append(finalLayout);
  }

  const metric = (value, label) => {
    const node = make("div", undefined, "metric");
    node.append(make("strong", String(value)), make("small", label));
    return node;
  };

  function renderFindings() {
    const target = el("slide-findings");
    target.replaceChildren();
    if (!slideState.findings.length) {
      target.append(make("p", "No saved findings for this work order."));
      el("slide-verify-finding").disabled = true;
      return;
    }
    for (const finding of slideState.findings) {
      const card = make("button", undefined, "finding-card");
      card.type = "button";
      card.setAttribute("aria-pressed", String(slideState.activeFindingId === finding.id));
      card.append(make("strong", `${finding.label} · ${finding.status}`));
      card.append(make("small", `${finding.moves.length} pushes · empty returns to ${finding.final_empty} · ${finding.promises.scenes.join(", ") || "no promised scene"}`));
      if (finding.report.rejection) card.append(make("p", finding.report.rejection, "error"));
      card.addEventListener("click", () => {
        slideState.activeFindingId = finding.id;
        el("slide-verify-finding").disabled = finding.status !== "verified";
        renderFindings();
      });
      target.append(card);
    }
  }

  function renderRepairPicker() {
    const select = el("slide-repair-select");
    select.replaceChildren(option("", "Choose a repair"), ...slideState.repairs.map(item =>
      option(item.id, `${item.label} · ${item.status}`)));
  }

  const verdictLabel = {
    verified: "Verified — legal pushes deliver every promised scene.",
    rejected: "Rejected — no physical arrangement or legal push sequence holds.",
    pending: "Mixed or unproven — physical arrangements exist but legality is not fully established.",
    "photo-conflict": "Photo conflict — the re-photographs do not form one original tile set.",
  };

  function renderRepairDetail() {
    const target = el("slide-repair-detail");
    target.replaceChildren();
    const id = el("slide-repair-select").value;
    const repair = slideState.repairs.find(item => item.id === id);
    if (!repair) return;
    target.append(make("p", verdictLabel[repair.status] || repair.status, repair.status === "rejected" || repair.status === "photo-conflict" ? "error" : ""));
    target.append(make("p", repair.explanation.reason));
    if (repair.inventory) {
      const inventory = make("p", `Inventory: same tile set ${repair.inventory.same_tile_set ? "yes" : "no"}, one empty seat ${repair.inventory.single_empty_seat ? "yes" : "no"}. ${repair.inventory.note}`);
      target.append(inventory);
    }
    if (repair.verification) {
      const v = repair.verification;
      const list = make("details");
      list.append(make("summary", v.claim_evaluated
        ? `Legal push claim · ${v.steps ? v.steps.length : 0} pushes replayed`
        : `Inventory-only return · ${v.arrangement_count} compatible arrangement(s)`));
      const rows = [
        ["Explains re-photographs", v.explains_photographs],
        ["Reachable by legal pushes", v.reachable],
        ["Empty seat returns home", v.empty_returned],
        ["All promised scenes kept", v.promises_kept],
      ];
      for (const [label, value] of rows) {
        if (value === undefined) continue;
        list.append(make("p", `${label}: ${value ? "yes" : "no"}`, value ? "" : "error"));
      }
      if (v.replay_error) list.append(make("p", v.replay_error, "error"));
      if (v.explanation_reason) list.append(make("p", v.explanation_reason));
      if (Array.isArray(v.scene_results)) {
        for (const scene of v.scene_results) {
          list.append(make("p", `${scene.complete ? "✓" : "✗"} ${scene.name}`, scene.complete ? "" : "error"));
        }
      }
      target.append(list);
    }
  }

  function renderPhotos() {
    const target = el("slide-photo-list");
    target.replaceChildren(...slideState.photos.map(photo => {
      const node = make("div", undefined, "spot-item");
      node.append(make("strong", photo.measurement.name), make("small", `${photo.width}×${photo.height}`));
      return node;
    }));
  }

  async function saveCabinet() {
    const survey = SURVEY();
    if (!survey) throw new Error("Open a survey first.");
    const cabinet = parseJson(el("slide-cabinet-json"), "cabinet card");
    const saved = await api.post(`/api/workspaces/${survey}/slide/cabinets`, { cabinet });
    status(el("slide-cabinet-status"), `Cabinet “${saved.title}” saved.`);
    await loadCabinets();
    el("slide-cabinet-select").value = saved.id;
    await chooseCabinet(saved.id);
  }

  async function saveOrder() {
    if (!slideState.cabinet) throw new Error("Save or choose a cabinet first.");
    const order = parseJson(el("slide-order-json"), "work order");
    const label = el("slide-order-label").value.trim() || "Slide work order";
    const saved = await api.post(`/api/slide/cabinets/${slideState.cabinet.id}/orders`, { label, order });
    status(el("slide-order-status"), `Work order “${saved.label}” saved.`);
    await loadOrders();
    el("slide-order-select").value = saved.id;
    await chooseOrder(saved.id);
  }

  async function planOrder() {
    if (!slideState.order) throw new Error("Choose a work order first.");
    status(el("slide-plan-status"), "Planning legal performances…");
    const data = await api.post(`/api/slide/orders/${slideState.order.id}/plan`, {});
    slideState.plan = data;
    renderSolutionPicker();
    if (!data.solutions.length) {
      status(el("slide-plan-status"), "No homecoming performance found in the search budget.", true);
      return;
    }
    status(el("slide-plan-status"),
      `${data.solutions.length} performable bill(s); at most ${data.maximum_completed} scene(s) complete; ${data.states_visited} states searched.`);
  }

  async function saveFinding() {
    if (!slideState.order || !slideState.selected) throw new Error("Plan and choose a performance first.");
    const label = el("slide-finding-label").value.trim() || "Adopted performance";
    const saved = await api.post(`/api/slide/orders/${slideState.order.id}/findings`, { label, solution: slideState.selected });
    status(el("slide-plan-status"), `Saved finding “${saved.label}” as ${saved.status}.`);
    slideState.activeFindingId = saved.id;
    el("slide-verify-finding").disabled = saved.status !== "verified";
    await chooseOrder(slideState.order.id);
    el("slide-verify-finding").disabled = saved.status !== "verified";
  }

  async function verifyFinding() {
    if (!slideState.activeFindingId) throw new Error("Choose a saved finding first.");
    const finding = slideState.findings.find(item => item.id === slideState.activeFindingId);
    if (!finding) throw new Error("The chosen finding no longer exists.");
    const data = await api.post(`/api/slide/findings/${finding.id}/verify`, {});
    status(el("slide-plan-status"), `Finding verified: ${data.verification.steps.length} legal pushes, promises kept ${data.verification.promises_kept ? "yes" : "no"}.`);
    await chooseOrder(slideState.order.id);
  }

  async function submitRepair() {
    if (!slideState.order) throw new Error("Choose a work order first.");
    const cards = parseJson(el("slide-repair-json"), "repair re-photograph");
    const label = el("slide-repair-label").value.trim() || "Repair intake";
    const movesRaw = el("slide-repair-moves").value.trim();
    const body = { label, cards };
    if (movesRaw) body.moves = JSON.parse(movesRaw);
    const data = await api.post(`/api/slide/orders/${slideState.order.id}/repairs`, body);
    status(el("slide-repair-status"), `Repair intake recorded as ${data.verdict_text}.`, data.verdict === "rejected" || data.verdict === "photo-conflict");
    await chooseOrder(slideState.order.id);
    el("slide-repair-select").value = data.repair.id;
    renderRepairDetail();
  }

  async function importPhoto(form) {
    const survey = SURVEY();
    if (!survey) throw new Error("Open a survey first.");
    const response = await fetch(`/api/workspaces/${survey}/captures`, { method: "POST", body: new FormData(form) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The photo could not be imported.");
    slideState.photos.unshift(data);
    renderPhotos();
    form.reset();
  }

  function wire() {
    el("slide-sample-cabinet").addEventListener("click", () => {
      el("slide-cabinet-json").value = JSON.stringify(SAMPLE_CABINET, null, 2);
    });
    el("slide-sample-order").addEventListener("click", () => {
      el("slide-order-json").value = JSON.stringify(SAMPLE_ORDER, null, 2);
    });
    el("slide-save-cabinet").addEventListener("click", () => Promise.resolve().then(saveCabinet).catch(exc => status(el("slide-cabinet-status"), exc.message, true)));
    el("slide-save-order").addEventListener("click", () => Promise.resolve().then(saveOrder).catch(exc => status(el("slide-order-status"), exc.message, true)));
    el("slide-cabinet-select").addEventListener("change", event => chooseCabinet(event.target.value).catch(exc => status(el("slide-cabinet-status"), exc.message, true)));
    el("slide-order-select").addEventListener("change", event => chooseOrder(event.target.value).catch(exc => status(el("slide-order-status"), exc.message, true)));
    el("slide-plan").addEventListener("click", () => Promise.resolve().then(planOrder).catch(exc => status(el("slide-plan-status"), exc.message, true)));
    el("slide-solution-select").addEventListener("change", renderSolutionDetail);
    el("slide-save-finding").addEventListener("click", () => Promise.resolve().then(saveFinding).catch(exc => status(el("slide-plan-status"), exc.message, true)));
    el("slide-verify-finding").addEventListener("click", () => Promise.resolve().then(verifyFinding).catch(exc => status(el("slide-plan-status"), exc.message, true)));
    el("slide-save-repair").addEventListener("click", () => Promise.resolve().then(submitRepair).catch(exc => status(el("slide-repair-status"), exc.message, true)));
    el("slide-repair-select").addEventListener("change", renderRepairDetail);
    el("slide-photo-form").addEventListener("submit", event => {
      event.preventDefault();
      Promise.resolve().then(() => importPhoto(event.target)).catch(exc => alert(exc.message));
    });
  }

  window.slideLedger = { loadCabinets, loadOrders, chooseOrder };
  document.addEventListener("DOMContentLoaded", wire);
})();
