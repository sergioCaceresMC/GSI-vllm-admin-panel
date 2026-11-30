import {
  createModel,
  deleteModel,
  getAutoStart,
  getMetrics,
  getModels,
  getStatus,
  putAutoStart,
  putConfig,
  requireOk,
  serviceAction,
} from "./api.js?v=5";

const field = (id) => document.getElementById(id);
const selector = field("model-select");
const modelIdField = field("model-id");
const portField = field("model-port");
const autoStart = field("autostart");
const configMessage = field("config-message");
const serviceMessage = field("service-message");
const toolChoice = field("enable_auto_tool_choice");
const toolParser = field("tool_call_parser");
const memoryMode = field("memory_mode");
const offload = field("cpu_offload_gb");
const serviceButtons = document.querySelectorAll("[data-service-action]");
const configFields = field("config-fields");

const stateLabels = {
  ready: "Modelo disponible",
  starting: "Cargando modelo",
  stopped: "Servicio detenido",
  stopping: "Deteniendo servicio",
  failed: "El servicio ha fallado",
  error: "Error consultando el estado",
};

const models = new Map();
const states = new Map();
let selectedId = "";
let creating = false;
let busy = false;
let autoStartKnown = false;
let selectionVersion = 0;

function drawStatus() {
  const status = field("status");
  const state = states.get(selectedId);
  status.dataset.state = state ?? "";
  const text = creating ? "Nuevo modelo" : stateLabels[state] ?? "Consultando…";
  if (status.textContent !== text) status.textContent = text;

  for (const option of selector.options) {
    const model = models.get(option.value);
    if (!model) continue;
    const label = stateLabels[states.get(model.id)] ?? "Consultando…";
    option.textContent = `${model.served_model_name} (${model.id}) · ${model.port} · ${label}`;
  }
}

async function pollStates() {
  await Promise.all(Array.from(models.keys(), async (id) => {
    try {
      const response = await getStatus(id);
      await requireOk(response, "No se pudo consultar el estado");
      if (models.has(id)) states.set(id, (await response.json()).state);
    } catch {
      if (models.has(id)) states.set(id, "error");
    }
  }));
  drawStatus();
  setTimeout(pollStates, 3000);
}

async function updateMetrics() {
  try {
    const response = await getMetrics();

    if (!response.ok) {
      throw new Error("No se pudieron obtener las métricas");
    }

    const data = await response.json();

    document.getElementById("cpu").textContent = data.cpu;

    document.getElementById("ram").textContent =
      `${data.ram.used_gb} / ${data.ram.total_gb} GB (${data.ram.percent}%)`;

    if (data.gpu) {
      document.getElementById("gpu-name").textContent = data.gpu.name;
      document.getElementById("gpu-util").textContent =
        data.gpu.utilization;

      document.getElementById("vram").textContent =
        `${data.gpu.memory_used} / ${data.gpu.memory_total} MiB`;

      document.getElementById("gpu-temp").textContent =
        data.gpu.temperature;
    }
  } catch (error) {
    console.error("Error de monitorización:", error);
  }
}

function updateFields() {
  toolParser.disabled = toolChoice.value !== "true";
  offload.disabled = memoryMode.value !== "vram_ram";
  field("ram-offload-field").hidden = offload.disabled;
}

function updateControls() {
  const hasModel = models.has(selectedId);
  configFields.disabled = busy || (!hasModel && !creating);
  selector.disabled = busy || models.size === 0;
  field("new-model").disabled = busy;
  for (const button of serviceButtons) button.disabled = busy || !hasModel;
  autoStart.disabled = busy || !hasModel || !autoStartKnown;
  field("save-config").disabled = busy || (!hasModel && !creating);
  field("apply-config").disabled = busy || (!hasModel && !creating);
  field("apply-config").textContent = creating ? "Guardar e iniciar" : "Guardar y reiniciar";
  field("delete-model").hidden = !hasModel || selectedId === "default";
  field("delete-model").disabled = busy;
  field("model-id-field").hidden = !creating;
  portField.readOnly = selectedId === "default";
}

function renderSelector() {
  const placeholder = new Option("Selecciona un modelo", "", false, creating);
  placeholder.disabled = true;
  selector.replaceChildren(placeholder);
  for (const id of models.keys()) selector.add(new Option("", id));
  selector.value = selectedId;
  drawStatus();
}

function populateConfig(config) {
  for (const name of ["model", "served_model_name", "gpu_memory_utilization",
    "max_model_len", "max_num_seqs"]) {
    field(name).value = config[name] ?? "";
  }
  modelIdField.value = "";
  portField.value = config.port ?? "";
  toolChoice.value = String(config.enable_auto_tool_choice ?? "");
  toolParser.value = config.tool_call_parser ?? "";
  memoryMode.value = config.memory_mode ?? "vram";
  offload.value = config.cpu_offload_gb ?? "";
  updateFields();
}

async function loadAutoStart(id, version) {
  try {
    const response = await getAutoStart(id);
    await requireOk(response, "No se pudo consultar el inicio automático");
    const data = await response.json();
    if (version === selectionVersion) {
      autoStart.checked = data.enabled;
      autoStartKnown = true;
    }
  } catch (error) {
    if (version === selectionVersion) serviceMessage.textContent = error.message;
  } finally {
    updateControls();
  }
}

function selectModel(id) {
  selectionVersion += 1;
  selectedId = id;
  creating = !id;
  autoStartKnown = false;
  autoStart.checked = false;
  configMessage.textContent = "";
  serviceMessage.textContent = "";
  populateConfig(models.get(id) ?? {});
  renderSelector();
  updateControls();
  if (id) loadAutoStart(id, selectionVersion);
  else modelIdField.focus();
}

function readConfig() {
  return {
    model: field("model").value.trim(),
    served_model_name: field("served_model_name").value.trim(),
    gpu_memory_utilization: field("gpu_memory_utilization").valueAsNumber,
    max_model_len: field("max_model_len").valueAsNumber,
    max_num_seqs: field("max_num_seqs").valueAsNumber,
    auto_start: models.get(selectedId)?.auto_start ?? false,
    enable_auto_tool_choice: toolChoice.value === "" ? null : toolChoice.value === "true",
    tool_call_parser: toolChoice.value === "true" ? toolParser.value.trim() || null : null,
    memory_mode: memoryMode.value,
    cpu_offload_gb: memoryMode.value === "vram_ram" ? offload.valueAsNumber : null,
    ...(selectedId === "default" ? {} : { port: portField.valueAsNumber }),
  };
}

async function runOperation(message, operation) {
  if (busy) return;
  busy = true;
  message.textContent = "";
  updateControls();
  try {
    await operation();
  } catch (error) {
    message.textContent = error.message;
  } finally {
    busy = false;
    updateControls();
  }
}

async function control(id, command) {
  const response = await serviceAction(id, command);
  await requireOk(response, "No se pudo controlar el servicio");
  states.set(id, (await response.json()).state);
  drawStatus();
}

function saveConfig(restart) {
  runOperation(configMessage, async () => {
    const config = readConfig();
    const isNew = creating;
    const response = isNew
      ? await createModel({ ...config, id: modelIdField.value.trim() })
      : await putConfig(selectedId, config);
    await requireOk(response, "No se pudo guardar la configuración");
    const saved = await response.json();
    models.set(saved.id, saved);
    selectModel(saved.id);

    configMessage.textContent = isNew
      ? "Modelo registrado."
      : "Configuración guardada. Reinicia el modelo para aplicarla.";
    if (restart) {
      try {
        await control(saved.id, isNew ? "start" : "restart");
        configMessage.textContent = "Configuración guardada. Orden enviada a systemd.";
      } catch (error) {
        throw new Error(`Configuración guardada. ${error.message}`);
      }
    }
  });
}

field("new-model").addEventListener("click", () => selectModel(""));
selector.addEventListener("change", () => selectModel(selector.value));
toolChoice.addEventListener("change", updateFields);
memoryMode.addEventListener("change", updateFields);
field("save-config").addEventListener("click", () => saveConfig(false));
field("apply-config").addEventListener("click", () => saveConfig(true));

field("delete-model").addEventListener("click", () => {
  const id = selectedId;
  if (!confirm(`¿Eliminar el modelo «${id}» del panel?`)) return;
  runOperation(configMessage, async () => {
    const response = await deleteModel(id);
    await requireOk(response, "No se pudo eliminar el modelo");
    models.delete(id);
    states.delete(id);
    selectModel("default");
    configMessage.textContent = "Modelo eliminado.";
  });
});

autoStart.addEventListener("change", () => {
  const enabled = autoStart.checked;
  runOperation(serviceMessage, async () => {
    try {
      const response = await putAutoStart(selectedId, enabled);
      await requireOk(response, "No se pudo actualizar el inicio automático");
      autoStart.checked = (await response.json()).enabled;
    } catch (error) {
      autoStart.checked = !enabled;
      throw error;
    }
  });
});

for (const button of serviceButtons) {
  button.addEventListener("click", () => {
    runOperation(serviceMessage, () => control(selectedId, button.dataset.serviceAction));
  });
}

updateControls();
updateMetrics();
setInterval(updateMetrics, 3000);

runOperation(serviceMessage, async () => {
  const response = await getModels();
  await requireOk(response, "No se pudo consultar el catálogo");
  for (const model of await response.json()) models.set(model.id, model);
  selectModel("default");
  pollStates();
});
