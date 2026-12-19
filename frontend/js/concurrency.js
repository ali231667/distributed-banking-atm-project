// Concurrency demo page. Calls remain on the existing isolated demo endpoints.
const out = document.getElementById("out");

function timelineLane(name, useLocks, waits) {
  return `<div class="thread-lane">
    <div class="thread-lane-label">${esc(name)}</div>
    <div class="thread-timeline">
      <div class="timeline-block timeline-read" style="flex:2">READ</div>
      <div class="timeline-block timeline-compute" style="flex:${useLocks ? "3" : "2"}">COMPUTE</div>
      ${waits ? '<div class="timeline-block timeline-wait" style="flex:2">WAIT</div>' : ""}
      <div class="timeline-block timeline-write" style="flex:2">WRITE</div>
    </div>
  </div>`;
}

function lostUpdateCard(r) {
  const difference = r.final_balance - r.expected_balance;
  const safe = r.correct;
  return `<article class="lab-card">
    <h2>${r.use_locks ? "With locks" : "Without locks"}</h2>
    <p class="lab-description">
      Initial ${rs(r.initial_balance)}; ATM-1 withdraws Rs. 2,000; ATM-2 withdraws Rs. 3,000.
    </p>
    ${timelineLane("Thread 1", r.use_locks, false)}
    ${timelineLane("Thread 2", r.use_locks, r.use_locks)}
    <div class="lab-result-row">
      <div><span>Expected balance</span><strong>${rs(r.expected_balance)}</strong></div>
      <div><span>Actual balance</span><strong>${rs(r.final_balance)}</strong></div>
      <div class="difference ${safe ? "ok" : "bad"}">
        <span>Difference</span>
        <strong>${difference === 0 ? "Rs. 0" : rs(Math.abs(difference)) + " lost"}</strong>
      </div>
    </div>
  </article>`;
}

function deadlockDiagram() {
  return `
    <svg class="deadlock-svg" viewBox="0 0 560 220" role="img" aria-label="Opposite account transfers showing circular wait">
      <rect x="30" y="36" width="150" height="56" rx="8" fill="#FFFFFF" stroke="#E3E6EB"/>
      <rect x="380" y="128" width="150" height="56" rx="8" fill="#FFFFFF" stroke="#E3E6EB"/>
      <text x="105" y="58" text-anchor="middle" fill="#1C2430" font-size="14" font-family="Public Sans">Account A</text>
      <text x="105" y="78" text-anchor="middle" fill="#5F6B7A" font-size="12" font-family="Public Sans">1001</text>
      <text x="455" y="150" text-anchor="middle" fill="#1C2430" font-size="14" font-family="Public Sans">Account B</text>
      <text x="455" y="170" text-anchor="middle" fill="#5F6B7A" font-size="12" font-family="Public Sans">1002</text>
      <defs>
        <marker id="arrowRed" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" fill="#C5303B"/>
        </marker>
      </defs>
      <path d="M180 64 C270 64 290 156 380 156" fill="none" stroke="#C5303B" stroke-width="2" marker-end="url(#arrowRed)"/>
      <path d="M380 156 C290 156 270 64 180 64" fill="none" stroke="#C5303B" stroke-width="2" marker-end="url(#arrowRed)"/>
      <rect x="225" y="96" width="110" height="34" rx="8" fill="#FDECEE" stroke="#F2C8CC"/>
      <text x="280" y="118" text-anchor="middle" fill="#C5303B" font-size="12" font-family="Public Sans" font-weight="700">CIRCULAR WAIT</text>
    </svg>`;
}

function orderedDiagram() {
  return `
    <svg class="deadlock-svg" viewBox="0 0 560 220" role="img" aria-label="Ordered locking account transfers completing">
      <rect x="30" y="82" width="150" height="56" rx="8" fill="#FFFFFF" stroke="#E3E6EB"/>
      <rect x="380" y="82" width="150" height="56" rx="8" fill="#FFFFFF" stroke="#E3E6EB"/>
      <text x="105" y="104" text-anchor="middle" fill="#1C2430" font-size="14" font-family="Public Sans">Account A</text>
      <text x="105" y="124" text-anchor="middle" fill="#5F6B7A" font-size="12" font-family="Public Sans">1001 - lock 1</text>
      <text x="455" y="104" text-anchor="middle" fill="#1C2430" font-size="14" font-family="Public Sans">Account B</text>
      <text x="455" y="124" text-anchor="middle" fill="#5F6B7A" font-size="12" font-family="Public Sans">1002 - lock 2</text>
      <defs>
        <marker id="arrowBlue" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" fill="#0B57D0"/>
        </marker>
      </defs>
      <path d="M180 110 C260 110 300 110 380 110" fill="none" stroke="#0B57D0" stroke-width="2" marker-end="url(#arrowBlue)"/>
      <circle cx="220" cy="110" r="13" fill="#EDF4FF" stroke="#0B57D0"/>
      <text x="220" y="114" text-anchor="middle" fill="#0B57D0" font-size="12" font-weight="700" font-family="Public Sans">1</text>
      <circle cx="340" cy="110" r="13" fill="#EDF4FF" stroke="#0B57D0"/>
      <text x="340" y="114" text-anchor="middle" fill="#0B57D0" font-size="12" font-weight="700" font-family="Public Sans">2</text>
    </svg>`;
}

async function runLostUpdate(button) {
  await withLoading(button, async () => {
    out.innerHTML = '<div class="lab-card"><h2>Running test...</h2></div>';
    const results = await Promise.all([
      api("/api/demo/lost-update?use_locks=false", { method: "POST" }),
      api("/api/demo/lost-update?use_locks=true", { method: "POST" })
    ]);
    const failed = results.find((r) => !r.ok);
    if (failed) {
      out.innerHTML = `<div class="alert-banner error">${esc(failed.message)}</div>`;
      return;
    }
    out.innerHTML = `<div class="lost-update-grid">
      ${lostUpdateCard(results[0].data)}
      ${lostUpdateCard(results[1].data)}
    </div>`;
  });
}

async function runDeadlock(button) {
  await withLoading(button, async () => {
    out.innerHTML = '<div class="lab-card"><h2>Running transfer test...</h2></div>';
    const results = await Promise.all([
      api("/api/demo/deadlock?ordered=false", { method: "POST" }),
      api("/api/demo/deadlock?ordered=true", { method: "POST" })
    ]);
    const failed = results.find((r) => !r.ok);
    if (failed) {
      out.innerHTML = `<div class="alert-banner error">${esc(failed.message)}</div>`;
      return;
    }
    const unordered = results[0].data;
    const ordered = results[1].data;
    out.innerHTML = `<section class="deadlock-section">
      <h2>Deadlock prevention</h2>
      <div class="deadlock-grid">
        <article class="deadlock-card">
          <h3>Without ordered locks</h3>
          ${deadlockDiagram()}
          <div class="lab-result-row">
            <div><span>Status</span><strong class="amount-debit">${unordered.deadlocked ? "Circular wait" : "Recovered"}</strong></div>
            <div><span>Account 1001</span><strong>${rs(unordered.balances["1001"])}</strong></div>
            <div><span>Account 1002</span><strong>${rs(unordered.balances["1002"])}</strong></div>
          </div>
        </article>
        <article class="deadlock-card">
          <h3>With ordered locks</h3>
          ${orderedDiagram()}
          <div class="lab-result-row">
            <div><span>Status</span><strong class="amount-credit">Completed</strong></div>
            <div><span>Account 1001</span><strong>${rs(ordered.balances["1001"])}</strong></div>
            <div><span>Account 1002</span><strong>${rs(ordered.balances["1002"])}</strong></div>
          </div>
        </article>
      </div>
    </section>`;
  });
}

document.getElementById("lostBtn").addEventListener("click", (event) =>
  runLostUpdate(event.currentTarget));
document.getElementById("deadBtn").addEventListener("click", (event) =>
  runDeadlock(event.currentTarget));
