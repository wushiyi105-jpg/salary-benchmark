const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

const SOURCE_LABEL = { environment: "外部环境", database: "本地保存", default: "默认", none: "未设置" };

async function refresh() {
  const response = await fetch("/api/settings");
  const view = await response.json();
  $("base-url").value = view.base_url || "";
  $("model-name").value = view.model || "";
  $("api-key").value = "";
  $("settings-view").classList.remove("empty");
  const fields = view.fields || {};
  const line = (label, field, value) => `
    <div class="result-line"><b>${label}</b><span>${esc(value || "未设置")} · 来源：${esc(SOURCE_LABEL[field?.source] || field?.source || "未设置")}</span></div>`;
  $("settings-view").innerHTML = `
    ${line("地址", fields.base_url, fields.base_url?.value)}
    ${line("模型", fields.model, fields.model?.value)}
    ${line("生效 Key", fields.api_key, fields.api_key?.masked || "未设置")}
    ${line("保存的 Key", fields.api_key, fields.api_key?.saved_masked || "未设置")}
    ${line("超时", fields.timeout_seconds, `${fields.timeout_seconds?.value || 30} 秒`)}`;
}

async function save() {
  const body = {
    base_url: $("base-url").value.trim(),
    model: $("model-name").value.trim(),
  };
  if ($("api-key").value.trim()) body.api_key = $("api-key").value.trim();
  const response = await fetch("/api/settings", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  $("settings-msg").textContent = response.ok ? "已保存；外部环境非空字段仍优先。" : JSON.stringify(data.detail || data);
  if (response.ok) await refresh();
}

async function probe() {
  $("settings-msg").textContent = "正在试连通…";
  const response = await fetch("/api/settings/probe", { method: "POST" });
  const data = await response.json();
  $("settings-msg").textContent = response.ok
    ? `连通成功，请求 ${data.requests} 次，回复键：${(data.reply_keys || []).join("、")}`
    : `连通失败：${JSON.stringify(data.detail || data)}`;
}

async function clearKey() {
  const response = await fetch("/api/settings", { method: "DELETE" });
  const data = await response.json();
  $("settings-msg").textContent = response.ok
    ? "已清除本地保存的 Key；显式外部环境 Key 不受影响。"
    : JSON.stringify(data.detail || data);
  await refresh();
}

$("save-settings").addEventListener("click", save);
$("probe-settings").addEventListener("click", probe);
$("clear-key").addEventListener("click", clearKey);
refresh();