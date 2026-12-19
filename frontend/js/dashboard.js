// Customer dashboard. API calls and existing element IDs remain unchanged.
if (!sessionStorage.getItem("token")) location.href = "login.html";

let currentBalance = 0;

document.getElementById("who").textContent = sessionStorage.getItem("name") || "Customer";
document.getElementById("acct").textContent = sessionStorage.getItem("account") || "----";
document.getElementById("atm").textContent = getAtmId();

const actionTitles = {
  overview: "Overview",
  deposit: "Deposit",
  withdraw: "Withdraw",
  transfer: "Transfer",
  statement: "Statement"
};

function showAction(action) {
  document.querySelectorAll(".side-nav button[data-action]").forEach((button) => {
    button.classList.toggle("active", button.dataset.action === action);
  });
  document.querySelectorAll(".action-view").forEach((view) => {
    view.classList.toggle("active", view.dataset.view === action);
  });
  document.getElementById("actionTitle").textContent = actionTitles[action] || "Overview";
  if (action === "statement") loadStatement();
}

document.querySelectorAll(".side-nav button[data-action]").forEach((button) => {
  button.addEventListener("click", () => showAction(button.dataset.action));
});

function sessionExpired(r) {
  if (r._status === 401) {
    sessionStorage.removeItem("token");
    showAlert(false, r.message || "Your session has expired. Please sign in again.");
    setTimeout(() => location.href = "login.html", 1800);
    return true;
  }
  return false;
}

function showAlert(success, text) {
  const alert = document.getElementById("globalMsg");
  alert.className = "alert-banner " + (success ? "success" : "error");
  alert.textContent = text;
}

async function refreshBalance() {
  const r = await api("/api/balance");
  if (sessionExpired(r)) return;
  if (!r.ok) {
    showAlert(false, r.message);
    return;
  }
  currentBalance = r.data.balance;
  document.getElementById("balance").textContent = rs(r.data.balance);
  document.getElementById("refreshStatus").textContent = "PKR";
  return r.data.balance;
}

function amountOf(form) {
  const value = form.querySelector("[name=amount]").value.trim();
  if (!/^\d+$/.test(value) || Number(value) < 1) {
    return { error: "Enter a whole-number amount greater than zero." };
  }
  if (!Number.isSafeInteger(Number(value)) || Number(value) > 1000000) {
    return { error: "Amount must be a whole number between 1 and 1,000,000 rupees." };
  }
  return { amount: Number(value) };
}

function wireForm(formId, path, buildBody) {
  const form = document.getElementById(formId);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = buildBody(form);
    if (body.error) {
      showAlert(false, body.error);
      return;
    }
    const r = await withLoading(form.querySelector("button"), () =>
      api(path, { method: "POST", body }));
    if (sessionExpired(r)) return;
    if (!r.ok) {
      showAlert(false, r.code === "FUNDS" ? "Insufficient balance." : r.message);
      await loadStatement();
      return;
    }
    showAlert(true, r.message + " New balance: " + rs(r.data.balance));
    currentBalance = r.data.balance;
    document.getElementById("balance").textContent = rs(r.data.balance);
    form.reset();
    await loadStatement();
  });
}

wireForm("depositForm", "/api/deposit", amountOf);
wireForm("withdrawForm", "/api/withdraw", (form) => {
  const amount = amountOf(form);
  if (amount.error) return amount;
  if (amount.amount > currentBalance) {
    return { error: "Insufficient balance." };
  }
  return amount;
});
wireForm("transferForm", "/api/transfer", (form) => {
  const amount = amountOf(form);
  if (amount.error) return amount;
  const destination = form.querySelector("[name=dest]").value.trim();
  if (!/^\d{4,10}$/.test(destination)) {
    return { error: "Destination account must be 4 to 10 digits." };
  }
  if (destination === sessionStorage.getItem("account")) {
    return { error: "Destination account must be different from the source account." };
  }
  if (amount.amount > currentBalance) {
    return { error: "Insufficient balance." };
  }
  return { dest_account: destination, amount: amount.amount };
});

function reverseBalance(t, balance, accountNumber) {
  if (t.status !== "SUCCESS") return balance;
  const account = Number(accountNumber);
  if (t.txn_type === "DEPOSIT") return balance - t.amount;
  if (t.txn_type === "WITHDRAW") return balance + t.amount;
  if (t.txn_type === "TRANSFER") {
    if (t.source_account === account) return balance + t.amount;
    if (t.dest_account === account) return balance - t.amount;
  }
  return balance;
}

async function loadStatement() {
  const body = document.getElementById("stmtBody");
  body.innerHTML = '<tr><td colspan="6">Loading transactions...</td></tr>';

  const statementResult = await api("/api/statement");

  if (sessionExpired(statementResult)) return;
  if (!statementResult.ok) {
    body.innerHTML = `<tr><td colspan="6">${esc(statementResult.message)}</td></tr>`;
    return;
  }

  currentBalance = statementResult.data.balance;
  document.getElementById("balance").textContent = rs(statementResult.data.balance);

  const rows = statementResult.data.transactions;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="6">No transactions yet.</td></tr>';
    return;
  }

  const accountNumber = Number(sessionStorage.getItem("account"));
  let running = statementResult.data.balance;
  const balances = new Map();
  for (const t of rows) {
    balances.set(t.txn_id, running);
    running = reverseBalance(t, running, accountNumber);
  }

  body.innerHTML = rows.map((t) => {
    const credit = t.direction === "CREDIT";
    const debit = t.direction === "DEBIT";
    const amountClass = credit ? "amount-credit" : debit ? "amount-debit" : "";
    const amountSign = credit ? "+" : debit ? "-" : "";
    const resultClass = t.status === "SUCCESS" ? "success" : "error";
    return `<tr>
      <td>${esc(t.timestamp)}</td>
      <td>${esc(t.atm_id)}</td>
      <td>${esc(t.txn_type)}</td>
      <td class="${amountClass}">${amountSign}${rs(t.amount)}</td>
      <td><span class="badge ${resultClass}">${esc(t.status)}</span></td>
      <td>${balances.has(t.txn_id) ? rs(balances.get(t.txn_id)) : "-"}</td>
    </tr>`;
  }).join("");
}

document.getElementById("logoutBtn").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  sessionStorage.removeItem("token");
  location.href = "login.html";
});

document.getElementById("refreshBtn").addEventListener("click", refreshBalance);
refreshBalance();
loadStatement();
