const modelUrl = (id) => `/api/models/${encodeURIComponent(id)}`;

export const getModels = () => fetch("/api/models");
export const getStatus = (id) => fetch(`${modelUrl(id)}/status`);
export const getMetrics = () => fetch("/api/metrics");
export const getAutoStart = (id) => fetch(`${modelUrl(id)}/autostart`);

const validationMessages = {
  id: "Identificador: usa hasta 64 letras minúsculas, números, guiones o guiones bajos y empieza con una letra o un número.",
  port: "Puerto: introduce un entero entre 1024 y 65535.",
  model: "Modelo: introduce un identificador con el formato organización/modelo.",
  served_model_name: "Nombre API: usa de 1 a 64 letras, números, puntos, guiones o guiones bajos.",
  gpu_memory_utilization: "Fracción de memoria GPU: introduce un número mayor que 0 y menor o igual a 1.",
  max_model_len: "Contexto máximo: introduce un entero positivo o -1 para el ajuste automático.",
  max_num_seqs: "Secuencias simultáneas: introduce un entero positivo.",
  tool_call_parser: "Analizador de herramientas: introduce un nombre válido para el modelo.",
  cpu_offload_gb: "RAM para pesos: introduce una cantidad positiva de GiB.",
};

export async function requireOk(response, fallback) {
  if (response.ok) return;

  const data = await response.json().catch(() => null);
  const detail = data?.detail;
  const messages = Array.isArray(detail)
    ? detail.map((item) => validationMessages[item?.loc?.[1]]).filter(Boolean)
    : [];
  const message = typeof detail === "string" ? detail.trim() : "";
  throw new Error(messages.join(" ") || message || `${fallback} (HTTP ${response.status}).`);
}

function sendJSON(url, method, value) {
  return fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
}

export const serviceAction = (id, action) =>
  sendJSON(`${modelUrl(id)}/actions`, "POST", { action });
export const createModel = (config) => sendJSON("/api/models", "POST", config);
export const putConfig = (id, config) => sendJSON(modelUrl(id), "PUT", config);
export const deleteModel = (id) => fetch(modelUrl(id), { method: "DELETE" });
export const putAutoStart = (id, enabled) =>
  sendJSON(`${modelUrl(id)}/autostart`, "PUT", { enabled });
