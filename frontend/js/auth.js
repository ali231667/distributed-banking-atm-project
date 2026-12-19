// Login page logic. The API endpoint and stored session fields are unchanged.
const accountInput = document.getElementById("account");
const pinInput = document.getElementById("pin");
const atmIdDisplay = document.getElementById("atmIdDisplay");

const atmId = getAtmId();
document.getElementById("atm_id").value = atmId;
atmIdDisplay.value = atmId;

if (sessionStorage.getItem("token")) location.href = "dashboard.html";

document.querySelectorAll(".demo-account").forEach((button) => {
  button.addEventListener("click", () => {
    accountInput.value = button.dataset.account;
    pinInput.value = button.dataset.pin;
    accountInput.focus();
  });
});

document.getElementById("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("msg");
  const acct = accountInput.value.trim();
  const pin = pinInput.value;
  const atm = document.getElementById("atm_id").value.trim();

  if (!/^\d{4,10}$/.test(acct)) {
    return showMsg(msg, false, "Account number must be 4 to 10 digits.");
  }
  if (!/^\d{4}$/.test(pin)) {
    return showMsg(msg, false, "PIN must be exactly 4 digits.");
  }
  if (!/^[A-Za-z0-9_-]{1,32}$/.test(atm)) {
    return showMsg(msg, false, "Invalid ATM ID.");
  }

  sessionStorage.setItem("atm_id", atm);
  const r = await withLoading(document.getElementById("loginBtn"),
    () => api("/api/login", { method: "POST", body: { account_number: acct, pin } }));

  if (!r.ok) return showMsg(msg, false, r.message);

  sessionStorage.setItem("token", r.data.token);
  sessionStorage.setItem("name", r.data.name);
  sessionStorage.setItem("account", r.data.account_number);
  location.href = "dashboard.html";
});
