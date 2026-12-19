// Admin dashboard. Poll the existing endpoints every two seconds.
let timer = null;
let knownTransactionIds = new Set();

async function adminLogin(key) {
  sessionStorage.setItem("admin_key", key);
  return api("/api/admin/login", { method: "POST", admin: true });
}

function showDashboard() {
  document.getElementById("loginBox").style.display = "none";
  document.getElementById("dash").style.display = "grid";
  refresh();
  timer = setInterval(refresh, 2000);
}

function resultBadge(status) {
  if (status === "SUCCESS") return '<span class="badge success">SUCCESS</span>';
  if (status === "FAILED") return '<span class="badge error">REJECTED</span>';
  return '<span class="badge warning">' + esc(status) + '</span>';
}

async function refresh() {
  const [statsResult, transactionsResult] = await Promise.all([
    api("/api/admin/stats", { admin: true }),
    api("/api/admin/transactions", { admin: true })
  ]);

  if (!statsResult.ok) {
    const serverMsg = document.getElementById("serverMsg");
    serverMsg.className = "msg err";
    serverMsg.textContent = statsResult.message;
    if (statsResult._status === 401) {
      clearInterval(timer);
      sessionStorage.removeItem("admin_key");
      location.reload();
    }
    return;
  }

  document.getElementById("serverMsg").className = "msg";
  const data = statsResult.data;

  document.getElementById("status").innerHTML =
    '<span class="status-dot"></span>' + esc(data.status);
  document.getElementById("atmCount").textContent = data.connected_atms;
  document.getElementById("activeThreads").textContent =
    data.active_threads ?? 0;
  document.getElementById("total").textContent = data.transactions.total;
  document.getElementById("uptime").textContent =
    data.uptime_seconds + " s";
  document.getElementById("uptimeValue").textContent =
    data.uptime_seconds + " s";
  document.getElementById("transactionsPerSecond").textContent =
    Number(data.transactions_per_second || 0).toFixed(2);
  document.getElementById("success").textContent =
    data.transactions.success;
  document.getElementById("failed").textContent =
    data.transactions.failed;

  document.getElementById("atmList").innerHTML = data.atms.length
    ? data.atms.map((atm) => `<tr>
        <td>${esc(atm.atm_id)}</td>
        <td><span class="badge ${atm.connected ? "success" : "warning"}">${atm.connected ? "CONNECTED" : "IDLE"}</span></td>
        <td>${esc(atm.address || "-")}</td>
        <td>${esc(atm.connected_since || "-")}</td>
        <td>${esc(atm.last_seen)}</td>
      </tr>`).join("")
    : '<tr><td colspan="5">No ATMs have connected.</td></tr>';

  document.getElementById("activity").textContent =
    (data.activity || []).map((item) =>
      `${item.time}  ${item.event}`).join("\n");

  const lockData = data.locks || { active: [], waiting: [] };
  const activeLocks = lockData.active || [];
  const waitingLocks = lockData.waiting || [];
  document.getElementById("lockedCount").textContent = activeLocks.length;

  if (!activeLocks.length && !waitingLocks.length) {
    document.getElementById("lockList").innerHTML =
      '<div class="lock-owner">No active account locks.</div>';
  } else {
    const activeMarkup = activeLocks.map((lock) => `<div class="lock-item">
      <div><strong>${esc(lock.account)}</strong><div class="lock-owner">ACTIVE</div></div>
      <div class="lock-owner">${esc(lock.owner)}</div>
    </div>`).join("");
    const waitingMarkup = waitingLocks.map((lock) => `<div class="lock-item">
      <div><strong>${esc(lock.account)}</strong><div class="lock-owner">WAITING</div></div>
      <div class="lock-owner">${esc((lock.owners || []).join(", "))}</div>
    </div>`).join("");
    document.getElementById("lockList").innerHTML =
      activeMarkup + waitingMarkup;
  }

  if (transactionsResult.ok) {
    const transactions = transactionsResult.data.transactions || [];
    const newestIds = new Set(transactions.map((tx) => tx.txn_id));
    document.getElementById("txns").innerHTML = transactions.length
      ? transactions.map((tx) => {
          const isNew = knownTransactionIds.size &&
            !knownTransactionIds.has(tx.txn_id);
          return `<tr class="${isNew ? "new-row" : ""}">
            <td>#${esc(tx.txn_id)}</td>
            <td>${esc(tx.timestamp)}</td>
            <td>${esc(tx.atm_id)}</td>
            <td>${esc(tx.txn_type)}</td>
            <td>${tx.source_account ?? "-"}</td>
            <td>${tx.dest_account ?? "-"}</td>
            <td>${rs(tx.amount)}</td>
            <td>${resultBadge(tx.status)}</td>
          </tr>`;
        }).join("")
      : '<tr><td colspan="8">No transactions yet.</td></tr>';
    knownTransactionIds = newestIds;
  } else {
    document.getElementById("txns").innerHTML =
      `<tr><td colspan="8">${esc(transactionsResult.message)}</td></tr>`;
  }
}

document.getElementById("adminForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const msg = document.getElementById("msg");
  const r = await withLoading(
    document.getElementById("adminBtn"),
    () => adminLogin(document.getElementById("key").value)
  );
  if (!r.ok) {
    sessionStorage.removeItem("admin_key");
    return showMsg(msg, false, r.message);
  }
  showDashboard();
});

if (sessionStorage.getItem("admin_key")) {
  adminLogin(sessionStorage.getItem("admin_key")).then((r) => {
    if (r.ok) showDashboard();
    else sessionStorage.removeItem("admin_key");
  });
}
