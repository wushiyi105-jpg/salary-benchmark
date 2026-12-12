const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

async function refresh() {
  const response = await fetch("/api/settings");
  const view = await response.json();
  $("base-url").value = view.base_url || "";
  $("model-name").value = view.model || "";
  $("api-key").value = "";
  $("settings-view").classList.remove("empty");
  $("settings-view").innerHTML = `
    <div class="result-line"><b>地址</b><span>${esc(view.base_url || "未设置")}</span></div>
    <div class="result-line"><b>模型</b><span>${esc(view.model || "未设置")}</span></div>
    <div class="result-line"><b>Key</b><span>${esc(view.key_masked || "未设置")}</span></div>
    <div class="result-line"><b>来源</b><span>${esc(view.source || "database")}</span></div>`;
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
  $("settings-msg").textContent = response.ok ? "已保存，Web 与 CLI 同时生效。" : JSON.stringify(data.detail || data);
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
  $("settings-msg").textContent = response.ok ? "Key 已清除。" : JSON.stringify(data.detail || data);
  await refresh();
}

$("save-settings").addEventListener("click", save);
$("probe-settings").addEventListener("click", probe);
$("clear-key").addEventListener("click", clearKey);
refresh();
