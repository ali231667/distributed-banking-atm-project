// Shared helpers used by every page.
function getAtmId() {
  let id = sessionStorage.getItem("atm_id");
  if (!id) { id = "WEB-" + Math.floor(1000 + Math.random() * 9000); sessionStorage.setItem("atm_id", id); }
  return id;
}

async function api(path, { method = "GET", body, admin = false } = {}) {
  const headers = { "Content-Type": "application/json", "X-ATM-ID": getAtmId() };
  const token = sessionStorage.getItem("token");
  if (token) headers["Authorization"] = "Bearer " + token;
  if (admin) headers["X-Admin-Key"] = sessionStorage.getItem("admin_key") || "";
  let res;
  try {
    res = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch (e) {
    return { ok: false, message: "Cannot reach the gateway. Is FastAPI running on this address?", _status: 0 };
  }
  let data;
  try { data = await res.json(); } catch (e) { return { ok: false, message: "Unexpected server response.", _status: res.status }; }
  if (data.detail && !data.message) data = { ok: false, message: "Invalid input." };
  data._status = res.status;
  return data;
}

function rs(n) { return "Rs. " + Number(n).toLocaleString("en-US"); }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

function showMsg(el, ok, text) { el.className = "msg " + (ok ? "ok" : "err"); el.textContent = text; }

// Disable a button and show a spinner while an async action runs.
async function withLoading(btn, fn) {
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Processing...';
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = original; }
}

function badge(status) { return `<span class="badge ${status === "SUCCESS" ? "ok" : "bad"}">${esc(status)}</span>`; }
