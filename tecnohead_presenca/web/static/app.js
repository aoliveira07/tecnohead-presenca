const state = {
  associations: [],
  entities: { inputs: [], outputs: [] },
  editingId: null,
  poll: null,
};

const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>'"]/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[char]));

async function api(path, options = {}) {
  const response = await fetch(`api/${path}`, { headers: { "Content-Type": "application/json" }, ...options });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
  return payload;
}

function showToast(message, error = false) {
  const toast = $("toast"); toast.textContent = message; toast.className = `toast show${error ? " error" : ""}`;
  window.clearTimeout(showToast.timer); showToast.timer = window.setTimeout(() => { toast.className = "toast"; }, 3500);
}

function stateLabel(value) {
  const labels = { on: "Ativo", off: "Desligado", unknown: "Desconhecido", unavailable: "Indisponível" };
  return labels[value] || value || "Indisponível";
}

function phaseClass(association) {
  if (association.phase === "motion") return "motion";
  if (association.phase === "waiting") return "waiting";
  if (association.phase === "resting") return "resting";
  if (association.phase === "outside_schedule") return "outside_schedule";
  return "unavailable";
}

function phaseText(association) {
  if (association.phase === "waiting") return `${association.phase_label} · ${association.remaining_seconds}s`;
  return association.phase_label;
}

function scheduleText(association) {
  return association.schedule_enabled ? `⏰ ${association.schedule_start}–${association.schedule_end}` : "⟳ O dia todo";
}

function entityById(id, kind) {
  return (kind === "input" ? state.entities.inputs : state.entities.outputs).find((entity) => entity.entity_id === id);
}

function renderEntitySelect(kind) {
  const search = $(kind === "input" ? "input-search" : "output-search").value.trim().toLowerCase();
  const select = $(kind === "input" ? "input-entity" : "output-entity");
  const selected = select.value;
  const entities = kind === "input" ? state.entities.inputs : state.entities.outputs;
  const filtered = entities.filter((entity) => `${entity.friendly_name} ${entity.entity_id} ${entity.state}`.toLowerCase().includes(search));
  select.innerHTML = filtered.map((entity) => `<option value="${escapeHtml(entity.entity_id)}" ${entity.entity_id === selected ? "selected" : ""}>${escapeHtml(entity.friendly_name)} · ${escapeHtml(entity.entity_id)} · ${escapeHtml(stateLabel(entity.state))}</option>`).join("");
  if (selected && filtered.some((entity) => entity.entity_id === selected)) select.value = selected;
  renderSelectionNote(kind);
}

function renderSelectionNote(kind) {
  const select = $(kind === "input" ? "input-entity" : "output-entity");
  const note = $(kind === "input" ? "input-selection-note" : "output-selection-note");
  const entity = entityById(select.value, kind);
  note.innerHTML = entity ? `<strong>${escapeHtml(entity.friendly_name)}</strong> · <code>${escapeHtml(entity.entity_id)}</code> · estado: <b>${escapeHtml(stateLabel(entity.state))}</b>` : "Selecione uma entidade para ver o estado ao vivo.";
}

function renderAssociations() {
  const grid = $("association-grid");
  const list = state.associations;
  $("association-count").textContent = `${list.length} ${list.length === 1 ? "associação" : "associações"}`;
  $("active-count").textContent = `${list.filter((item) => item.phase === "motion").length} em movimento`;
  $("empty-state").classList.toggle("hidden", list.length > 0);
  grid.innerHTML = list.map((item) => {
    const input = entityById(item.input_entity_id, "input");
    const output = entityById(item.output_entity_id, "output");
    const outputState = state.outputStates?.[item.output_entity_id] || output?.state || "unknown";
    const command = item.output_status?.command;
    const commandLabel = item.last_error ? `Falha: ${item.last_error}` : command?.status === "confirmed" ? "Retorno confirmado pelo HA" : command?.status === "sent" || command?.status === "waiting_for_state" ? "Comando enviado · aguardando retorno" : "Motor no backend";
    return `<article class="association-card ${item.enabled ? "" : "paused"}">
      <div class="card-top"><div><p class="card-kicker">${item.enabled ? "ASSOCIAÇÃO ATIVA" : "PAUSADA"}</p><h3>${escapeHtml(item.name)}</h3></div><span class="phase-badge ${phaseClass(item)}"><i></i>${escapeHtml(phaseText(item))}</span></div>
      <div class="route"><div class="route-node"><span class="node-icon">⌁</span><div><small>Entrada</small><strong>${escapeHtml(input?.friendly_name || item.input_entity_id)}</strong><code>${escapeHtml(item.input_entity_id)}</code><em>Estado · ${escapeHtml(stateLabel(item.input_state))}</em></div></div><div class="route-line"></div><div class="route-node"><span class="node-icon output">◉</span><div><small>Saída</small><strong>${escapeHtml(output?.friendly_name || item.output_entity_id)}</strong><code>${escapeHtml(item.output_entity_id)}</code><em>Retorno HA · ${escapeHtml(stateLabel(outputState))}</em></div></div></div>
      <div class="card-bottom"><div class="card-chips"><span class="delay-chip">⏱ ${item.delay_seconds}s após repouso</span><span class="schedule-chip">${escapeHtml(scheduleText(item))}</span></div><span class="command-state">${escapeHtml(commandLabel)}</span></div>
      <div class="card-actions"><button class="button button-quiet small" data-action="edit" data-id="${escapeHtml(item.id)}">Editar</button><button class="button button-quiet small" data-action="toggle" data-id="${escapeHtml(item.id)}">${item.enabled ? "Pausar" : "Retomar"}</button><button class="button button-danger small" data-action="delete" data-id="${escapeHtml(item.id)}">Excluir</button></div>
    </article>`;
  }).join("");
}

function renderConnection(status) {
  const available = !!status.ha?.available;
  $("connection-dot").className = `connection-dot ${available ? "online" : "offline"}`;
  $("connection-label").textContent = available ? "Home Assistant conectado" : "Home Assistant indisponível";
  $("version-label").textContent = `TecnoHead Presença · v${status.app_version || "—"}`;
}

async function loadEntities(refresh = false) {
  state.entities = await api(`entities${refresh ? "?refresh=true" : ""}`);
  renderEntitySelect("input"); renderEntitySelect("output"); renderAssociations();
}

async function loadStatus() {
  const status = await api("status");
  state.associations = status.associations || [];
  state.outputStates = Object.fromEntries((status.outputs || []).map((item) => [item.entity_id, item.state]));
  renderConnection(status); renderAssociations();
}

async function refreshAll(force = false) {
  try { await Promise.all([loadStatus(), loadEntities(force)]); }
  catch (error) { renderConnection({ ha: { available: false }, app_version: "—" }); showToast(error.message, true); }
}

function resetForm() {
  state.editingId = null; $("association-id").value = ""; $("form-title").textContent = "Nova associação"; $("cancel-edit").classList.add("hidden"); $("save-button").textContent = "Salvar associação";
  $("association-name").value = ""; $("delay-seconds").value = "30"; $("association-enabled").checked = true; $("schedule-enabled").checked = false; $("schedule-start").value = "18:00"; $("schedule-end").value = "05:00"; $("input-search").value = ""; $("output-search").value = "";
  $("input-entity").value = ""; $("output-entity").value = ""; $("form-message").textContent = ""; renderEntitySelect("input"); renderEntitySelect("output");
  updateScheduleSettings();
}

function beginEdit(id) {
  const item = state.associations.find((association) => association.id === id); if (!item) return;
  state.editingId = id; $("association-id").value = id; $("form-title").textContent = "Editar associação"; $("cancel-edit").classList.remove("hidden"); $("save-button").textContent = "Salvar alterações";
  $("association-name").value = item.name; $("delay-seconds").value = item.delay_seconds; $("association-enabled").checked = item.enabled; $("schedule-enabled").checked = !!item.schedule_enabled; $("schedule-start").value = String(item.schedule_start || "18:00").slice(0, 5); $("schedule-end").value = String(item.schedule_end || "05:00").slice(0, 5); $("input-entity").value = item.input_entity_id; $("output-entity").value = item.output_entity_id;
  document.querySelector("#nova").scrollIntoView({ behavior: "smooth", block: "start" }); renderEntitySelect("input"); renderEntitySelect("output");
  updateScheduleSettings();
}

function updateScheduleSettings() {
  $("schedule-settings").classList.toggle("hidden", !$("schedule-enabled").checked);
}

async function submitForm(event) {
  event.preventDefault(); const message = $("form-message"); message.textContent = "Salvando no backend…";
  const payload = { name: $("association-name").value.trim(), input_entity_id: $("input-entity").value, output_entity_id: $("output-entity").value, delay_seconds: Number($("delay-seconds").value), enabled: $("association-enabled").checked, schedule_enabled: $("schedule-enabled").checked, schedule_start: $("schedule-start").value, schedule_end: $("schedule-end").value };
  try { await api(state.editingId ? `associations/${encodeURIComponent(state.editingId)}` : "associations", { method: state.editingId ? "PUT" : "POST", body: JSON.stringify(payload) }); showToast(state.editingId ? "Associação atualizada" : "Associação criada"); resetForm(); await refreshAll(false); document.querySelector("#painel").scrollIntoView({ behavior: "smooth" }); }
  catch (error) { message.textContent = error.message; showToast(error.message, true); }
}

async function cardAction(action, id) {
  try {
    if (action === "edit") { beginEdit(id); return; }
    if (action === "delete") { if (!window.confirm("Excluir esta associação?")) return; await api(`associations/${encodeURIComponent(id)}`, { method: "DELETE" }); showToast("Associação excluída"); }
    if (action === "toggle") { const item = state.associations.find((association) => association.id === id); await api(`associations/${encodeURIComponent(id)}/${item?.enabled ? "pause" : "resume"}`, { method: "POST" }); showToast(item?.enabled ? "Associação pausada" : "Associação retomada"); }
    await refreshAll(false);
  } catch (error) { showToast(error.message, true); }
}

$("association-form").addEventListener("submit", submitForm);
$("cancel-edit").addEventListener("click", resetForm);
$("refresh-button").addEventListener("click", () => refreshAll(true));
$("input-search").addEventListener("input", () => renderEntitySelect("input"));
$("output-search").addEventListener("input", () => renderEntitySelect("output"));
$("schedule-enabled").addEventListener("change", updateScheduleSettings);
$("input-entity").addEventListener("change", () => renderSelectionNote("input"));
$("output-entity").addEventListener("change", () => renderSelectionNote("output"));
$("association-grid").addEventListener("click", (event) => { const button = event.target.closest("button[data-action]"); if (button) cardAction(button.dataset.action, button.dataset.id); });
document.querySelectorAll(".nav-link").forEach((link) => link.addEventListener("click", () => { document.querySelectorAll(".nav-link").forEach((item) => item.classList.remove("active")); link.classList.add("active"); }));

refreshAll(true);
state.poll = window.setInterval(() => loadStatus().catch(() => {}), 3000);

