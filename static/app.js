let currentReport = null;
let currentZoom = 1;
let pollTimer = null;
let lastDiagnostics = null;
let currentFeedback = { heardLive: "unknown", heardInRecording: "unknown" };

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(el._t);
  el._t = setTimeout(() => {
    el.style.display = "none";
  }, 3200);
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

async function loadDiagnostics() {
  try {
    const diag = await apiJson("/api/diagnostics");
    lastDiagnostics = diag;
    renderDiagnostics(diag);
  } catch (err) {
    showToast("Failed to load PC diagnostics: " + err.message);
  }
}

function renderDiagnostics(diag) {
  const renderDevs = (diag.wasapi && diag.wasapi.renderDevices) || [];
  const defaultDev = renderDevs.find((d) => d.isDefault) || renderDevs[0];

  const headerEl = document.getElementById("headerDevice");
  if (defaultDev) {
    headerEl.textContent = `Default Output: ${defaultDev.name} • ${defaultDev.sampleRate} Hz • ${defaultDev.channels}ch • Period ${defaultDev.defaultPeriodMs} ms`;
  } else {
    headerEl.textContent = "No active Windows output audio device detected";
  }

  const sel = document.getElementById("renderDeviceSelect");
  const prevVal = sel.value;
  sel.innerHTML = "";
  for (const d of renderDevs) {
    const opt = document.createElement("option");
    opt.value = d.id;
    opt.textContent = `${d.name}${d.isDefault ? " (Default)" : ""} — ${d.sampleRate} Hz`;
    sel.appendChild(opt);
  }
  if (prevVal && renderDevs.some((d) => d.id === prevVal)) {
    sel.value = prevVal;
  }

  // Risk flags
  const flags = diag.riskFlags || [];
  document.getElementById("riskCountBadge").textContent = `${flags.length} found`;
  const rc = document.getElementById("riskFlagsContainer");
  if (!flags.length) {
    rc.innerHTML = `<div class="muted">No obvious configuration warnings detected.</div>`;
  } else {
    rc.innerHTML = flags
      .map(
        (f) => `
      <div class="risk-item risk-${escapeHtml(f.severity)}">
        <div style="font-weight:700; margin-bottom:3px;">${escapeHtml(f.title)}</div>
        <div class="muted">${escapeHtml(f.detail)}</div>
      </div>`
      )
      .join("");
  }

  // System summary
  const sys = diag.system || {};
  const power = diag.powerPlan || {};
  const fx = diag.audioEnhancements || {};
  const pciMsi = diag.pciAudioMsi || [];
  const legacyMsiCount = pciMsi.filter((c) => c.msiSupported === 0).length;
  const msiText = !pciMsi.length
    ? "Not detected"
    : legacyMsiCount > 0
    ? `<span style="color:#f59e0b; font-weight:700;">OFF / Legacy IRQ (${legacyMsiCount} of ${pciMsi.length})</span>`
    : `<span style="color:#10b981; font-weight:700;">ON (${pciMsi.length} controller${pciMsi.length > 1 ? "s" : ""})</span>`;
  const codecPower = diag.codecPower || [];
  const sleepyCount = codecPower.filter((c) => c.aggressiveSleep).length;
  const codecSleepText = !codecPower.length
    ? "N/A"
    : sleepyCount > 0
    ? `<span style="color:#f59e0b; font-weight:700;">D3 Sleep ON (${sleepyCount})</span>`
    : `<span style="color:#10b981;">Disabled / Normal</span>`;

  document.getElementById("sysSummary").innerHTML = `
    <div class="k">Windows</div><div>${escapeHtml((diag.os && diag.os.platform) || "")}</div>
    <div class="k">Power Plan</div><div>${escapeHtml(power.name || "Unknown")}</div>
    <div class="k">Enhancements</div><div>${escapeHtml(fx.note || "Unknown")}</div>
    <div class="k">PCI Audio MSI</div><div>${msiText}</div>
    <div class="k">Codec Sleep</div><div>${codecSleepText}</div>
    <div class="k">CPU / RAM</div><div>${sys.cpuPercent ?? 0}% CPU (${sys.cpuCoresLogical ?? 0} threads) • ${sys.ramUsedPercent ?? 0}% of ${sys.ramTotalGb ?? 0} GB</div>
  `;

  // Drivers list
  const drivers = diag.drivers || [];
  document.getElementById("driverCount").textContent = String(drivers.length);
  document.getElementById("driversList").innerHTML = drivers
    .map(
      (d) => `
    <div style="padding:6px 0; border-bottom:1px solid #1d283d;">
      <div style="font-weight:600;">${escapeHtml(d.name)}</div>
      <div class="muted">${escapeHtml(d.provider)} • v${escapeHtml(d.version)} • ${escapeHtml(d.date)}</div>
    </div>`
    )
    .join("");
}

async function loadRecordings() {
  try {
    const data = await apiJson("/api/recordings");
    const list = data.recordings || [];
    document.getElementById("recCountLabel").textContent = String(list.length);
    const container = document.getElementById("recordingsList");
    if (!list.length) {
      container.innerHTML = `<div class="muted">No recordings yet. Click "Record Output Audio" or "Run 8s Clean Tone Test".</div>`;
      return;
    }
    container.innerHTML = list
      .map((r) => {
        const badgeCls =
          r.status === "critical"
            ? "badge-red"
            : r.status === "warning"
            ? "badge-amber"
            : r.status === "hardware_suspect"
            ? "badge-purple"
            : "badge-green";
        const isActive = currentReport && currentReport.id === r.id ? "active" : "";
        const glitches = (r.counts && r.counts.waveformTotal) || 0;
        return `
        <div class="rec-item ${isActive}" onclick="openRecording('${escapeHtml(r.id)}')">
          <div class="rec-top">
            <span>${escapeHtml(r.label)}</span>
            <span class="badge ${badgeCls}">${escapeHtml(r.status)}</span>
          </div>
          <div class="rec-meta">
            ${r.durationSec}s • ${glitches} wave glitch(es) • max gap ${r.maxPacketGapMs} ms
          </div>
          <div class="rec-meta" style="display:flex; justify-content:space-between; align-items:center;">
            <span>${escapeHtml((r.createdAt || "").replace("T", " "))}</span>
            <button class="btn btn-sm" style="padding:2px 7px;" onclick="deleteRecording(event, '${escapeHtml(r.id)}')">Delete</button>
          </div>
        </div>`;
      })
      .join("");
  } catch (err) {
    showToast("Could not load recordings: " + err.message);
  }
}

async function openRecording(recId) {
  try {
    const report = await apiJson(`/api/recordings/${encodeURIComponent(recId)}`);
    renderReport(report);
    loadRecordings();
  } catch (err) {
    showToast("Failed to open recording: " + err.message);
  }
}

async function deleteRecording(ev, recId) {
  ev.stopPropagation();
  try {
    await apiJson(`/api/recordings/${encodeURIComponent(recId)}`, { method: "DELETE" });
    if (currentReport && currentReport.id === recId) {
      currentReport = null;
      document.getElementById("analysisSection").style.display = "none";
      document.getElementById("fixesSection").style.display = "none";
      document.getElementById("analysisEmpty").style.display = "block";
    }
    loadRecordings();
    showToast("Recording deleted.");
  } catch (err) {
    showToast("Delete failed: " + err.message);
  }
}

function setButtonsBusy(busy) {
  document.getElementById("btnRecordLoopback").disabled = busy;
  document.getElementById("btnRecordTone").disabled = busy;
  document.getElementById("btnRecordMic").disabled = busy;
}

async function startRecording(mode, toneHz = 0, overrideDuration = null) {
  const durationSec = overrideDuration || parseFloat(document.getElementById("durationSelect").value || "15");
  const deviceId = mode === "loopback" ? document.getElementById("renderDeviceSelect").value : "";
  const label = document.getElementById("labelInput").value.trim();

  try {
    setButtonsBusy(true);
    await apiJson("/api/record/start", {
      method: "POST",
      body: JSON.stringify({ mode, deviceId, durationSec, toneHz, label }),
    });
    document.getElementById("recordingBanner").classList.add("active");
    document.getElementById("recStatusTitle").textContent =
      toneHz > 0
        ? `Playing & recording clean ${toneHz} Hz test tone...`
        : mode === "loopback"
        ? "Recording Windows audio output — play your video now!"
        : "Recording microphone input...";
    pollRecordingStatus();
  } catch (err) {
    setButtonsBusy(false);
    showToast("Could not start recording: " + err.message);
  }
}

async function stopRecording() {
  try {
    await apiJson("/api/record/stop", { method: "POST", body: "{}" });
    document.getElementById("recStatusTitle").textContent = "Stopping capture & analyzing audio...";
  } catch (err) {
    showToast("Stop error: " + err.message);
  }
}

function pollRecordingStatus() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    try {
      const st = await apiJson("/api/record/status");
      const pct = Math.min(100, Math.round((st.elapsedSec / Math.max(1, st.durationSec)) * 100));
      document.getElementById("recProgressFill").style.width = pct + "%";
      document.getElementById("recStatusSub").textContent = `${st.elapsedSec.toFixed(1)}s / ${st.durationSec}s`;

      if (st.state === "recording") {
        pollRecordingStatus();
        return;
      }
      if (st.state === "analyzing") {
        document.getElementById("recStatusTitle").textContent = "Analyzing waveform, dropouts, 'puf' pops & latency...";
        document.getElementById("recProgressFill").style.width = "100%";
        pollRecordingStatus();
        return;
      }

      document.getElementById("recordingBanner").classList.remove("active");
      setButtonsBusy(false);

      if (st.state === "done" && st.report) {
        renderReport(st.report);
        loadRecordings();
        showToast("Recording analyzed! Review your diagnosis below.");
      } else if (st.state === "error") {
        showToast("Capture error: " + (st.error || "Unknown error"));
      }
    } catch (err) {
      document.getElementById("recordingBanner").classList.remove("active");
      setButtonsBusy(false);
      showToast("Status error: " + err.message);
    }
  }, 300);
}

function renderReport(report) {
  currentReport = report;
  currentFeedback = {
    heardLive: (report.userFeedback && report.userFeedback.heardLive) || "unknown",
    heardInRecording: (report.userFeedback && report.userFeedback.heardInRecording) || "unknown",
  };

  document.getElementById("analysisEmpty").style.display = "none";
  document.getElementById("analysisSection").style.display = "block";
  document.getElementById("fixesSection").style.display = "block";

  const sum = report.summary || {};
  const tel = report.telemetry || {};
  const diag = report.diagnosis || {};
  const counts = sum.counts || {};

  document.getElementById("reportTitle").textContent = report.label || report.id;
  document.getElementById("reportMeta").textContent = `${tel.deviceName || ""} • ${sum.sampleRate} Hz • ${sum.durationSec}s`;

  // Feedback button highlights
  document.getElementById("fbLiveYes").classList.toggle("btn-pill-active", currentFeedback.heardLive === "yes");
  document.getElementById("fbLiveNo").classList.toggle("btn-pill-active", currentFeedback.heardLive === "no");
  document.getElementById("fbRecYes").classList.toggle("btn-pill-active", currentFeedback.heardInRecording === "yes");
  document.getElementById("fbRecNo").classList.toggle("btn-pill-active", currentFeedback.heardInRecording === "no");

  // Diagnosis Banner
  const statusMap = {
    critical: { cls: "diag-critical", badge: "badge-red", label: "GLITCHES DETECTED IN OUTPUT" },
    warning: { cls: "diag-warning", badge: "badge-amber", label: "TIMING / AUDIO WARNING" },
    hardware_suspect: { cls: "diag-hardware_suspect", badge: "badge-purple", label: "DOWNSTREAM HARDWARE / DRIVER BUFFER" },
    clean: { cls: "diag-clean", badge: "badge-green", label: "DIGITAL STREAM CLEAN" },
    no_audio: { cls: "diag-no_audio", badge: "badge-blue", label: "NO AUDIO PLAYED" },
  };
  const sm = statusMap[diag.status] || statusMap.clean;
  const banner = document.getElementById("diagBanner");
  banner.className = `diag-banner ${sm.cls}`;
  banner.innerHTML = `
    <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
      <span class="badge ${sm.badge}">${sm.label}</span>
      <span class="muted">Suspected Area: <strong style="color:#fff;">${escapeHtml(diag.whereIsProblem || "")}</strong></span>
      <span class="muted">• Confidence: ${escapeHtml(diag.confidence || "")}</span>
    </div>
    <div class="diag-headline">${escapeHtml(diag.headline || "")}</div>
    <ul class="evidence-list">
      ${(diag.evidence || []).map((e) => `<li>${escapeHtml(e)}</li>`).join("")}
    </ul>
  `;

  // Metrics strip
  const pufClicks = (counts.pufThumps || 0) + (counts.clicks || 0) + (counts.toneGlitches || 0);
  document.getElementById("metricsGrid").innerHTML = `
    <div class="metric">
      <div class="m-label">Dropouts / Gaps</div>
      <div class="m-val" style="color:${counts.dropouts > 0 ? "#ef4444" : "#10b981"}">${counts.dropouts || 0}</div>
    </div>
    <div class="metric">
      <div class="m-label">Puf / Click / Tone</div>
      <div class="m-val" style="color:${pufClicks > 0 ? "#f97316" : "#10b981"}">${pufClicks}</div>
    </div>
    <div class="metric">
      <div class="m-label">Max Packet Gap</div>
      <div class="m-val" style="color:${sum.maxPacketGapMs >= 45 ? "#a855f7" : "#e6edf7"}">${sum.maxPacketGapMs || 0} ms</div>
    </div>
    <div class="metric">
      <div class="m-label">Max OS Stall</div>
      <div class="m-val" style="color:${sum.maxTimerJitterMs >= 15 ? "#facc15" : "#e6edf7"}">${sum.maxTimerJitterMs || 0} ms</div>
    </div>
    <div class="metric">
      <div class="m-label">WASAPI Errors</div>
      <div class="m-val" style="color:${counts.wasapiDiscontinuities > 0 ? "#ef4444" : "#10b981"}">${counts.wasapiDiscontinuities || 0}</div>
    </div>
    <div class="metric">
      <div class="m-label">Active Sound</div>
      <div class="m-val">${sum.activeAudioPercent ?? 0}%</div>
    </div>
  `;

  // Audio player
  const player = document.getElementById("audioPlayer");
  player.src = `/api/recordings/${encodeURIComponent(report.id)}/audio?t=${Date.now()}`;
  player.ontimeupdate = () => drawWaveform();

  // Waveform canvas
  drawWaveform();

  // Events table
  const events = report.events || [];
  const tbody = document.getElementById("eventsBody");
  if (!events.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted" style="text-align:center; padding:18px;">No dropouts, pops, or timing stalls detected in this recording.</td></tr>`;
  } else {
    tbody.innerHTML = events
      .map((ev) => {
        const badgeCls =
          ev.type === "dropout" || ev.type === "tone_glitch"
            ? "badge-red"
            : ev.type === "puf_thump" || ev.type === "click_discontinuity"
            ? "badge-amber"
            : ev.type === "timer_stall"
            ? "badge-amber"
            : "badge-purple";
        const durStr = ev.valueMs ? `${ev.valueMs} ms` : `${ev.durationMs || 0} ms`;
        return `
        <tr>
          <td><strong>${ev.timeSec.toFixed(2)}s</strong></td>
          <td><span class="badge ${badgeCls}">${escapeHtml(ev.label || ev.type)}</span></td>
          <td>${escapeHtml(durStr)}</td>
          <td>${escapeHtml(ev.detail || "")}</td>
          <td><button class="btn btn-sm" onclick="jumpAndPlay(${ev.timeSec})">Play</button></td>
        </tr>`;
      })
      .join("");
  }

  // Fixes
  const fixes = diag.fixes || [];
  document.getElementById("fixesContainer").innerHTML = fixes
    .map(
      (fx) => `
    <div class="fix-card">
      <div class="fix-header">
        <div>
          <span class="badge badge-blue">${escapeHtml(fx.priority || "Fix")}</span>
          <h4>${escapeHtml(fx.title || "")}</h4>
          <div class="muted">${escapeHtml(fx.why || "")}</div>
        </div>
        ${
          fx.action
            ? `<button class="btn btn-sm btn-primary" onclick="handleFixAction('${escapeHtml(fx.action)}')">${escapeHtml(
                fx.actionLabel || "Open"
              )}</button>`
            : ""
        }
      </div>
      <ol>
        ${(fx.steps || []).map((st) => `<li>${escapeHtml(st)}</li>`).join("")}
      </ol>
    </div>`
    )
    .join("");
}

function setZoom(z) {
  currentZoom = z;
  drawWaveform();
}

function drawWaveform() {
  if (!currentReport) return;
  const canvas = document.getElementById("waveCanvas");
  const wrap = document.getElementById("waveScroll");
  const baseW = Math.max(600, wrap.clientWidth - 4);
  const w = Math.round(baseW * currentZoom);
  const h = 170;
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;

  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#080c14";
  ctx.fillRect(0, 0, w, h);

  const mid = h / 2;
  // Center line
  ctx.strokeStyle = "#1e293b";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, mid);
  ctx.lineTo(w, mid);
  ctx.stroke();

  const bins = currentReport.waveform || [];
  const dur = Math.max(0.1, (currentReport.summary && currentReport.summary.durationSec) || 1);

  // Time grid lines
  ctx.fillStyle = "#64748b";
  ctx.font = "10px Segoe UI, sans-serif";
  const stepSec = dur <= 10 ? 1 : dur <= 25 ? 2 : 5;
  for (let s = 0; s <= dur; s += stepSec) {
    const x = (s / dur) * w;
    ctx.strokeStyle = "#131c2e";
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
    ctx.stroke();
    ctx.fillText(s + "s", x + 3, h - 5);
  }

  // Draw waveform peaks & RMS
  if (bins.length > 0) {
    const colW = w / bins.length;
    for (let i = 0; i < bins.length; i++) {
      const b = bins[i];
      const x = i * colW;
      const yMax = mid - b.max * (mid - 14);
      const yMin = mid - b.min * (mid - 14);
      ctx.fillStyle = "rgba(56, 189, 248, 0.35)";
      ctx.fillRect(x, yMax, Math.max(1, colW), Math.max(1, yMin - yMax));

      const rmsH = b.rms * (mid - 14);
      ctx.fillStyle = "#38bdf8";
      ctx.fillRect(x, mid - rmsH, Math.max(1, colW), Math.max(1, rmsH * 2));
    }
  }

  // Draw event markers
  const events = currentReport.events || [];
  const colorMap = {
    dropout: "#ef4444",
    tone_glitch: "#ef4444",
    puf_thump: "#f97316",
    click_discontinuity: "#f97316",
    wasapi_discontinuity: "#a855f7",
    packet_gap: "#a855f7",
    timestamp_error: "#a855f7",
    device_pos_jump: "#a855f7",
    timer_stall: "#facc15",
    clipping: "#ec4899",
  };
  for (const ev of events) {
    const x = (ev.timeSec / dur) * w;
    const color = colorMap[ev.type] || "#f43f5e";
    ctx.strokeStyle = color;
    ctx.lineWidth = ev.type === "timer_stall" ? 1.5 : 2;
    ctx.beginPath();
    ctx.moveTo(x, 4);
    ctx.lineTo(x, h - 16);
    ctx.stroke();

    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, 8, 3.5, 0, Math.PI * 2);
    ctx.fill();
  }

  // Draw playhead
  const player = document.getElementById("audioPlayer");
  if (player && !isNaN(player.currentTime) && dur > 0) {
    const px = (player.currentTime / dur) * w;
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(px, 0);
    ctx.lineTo(px, h);
    ctx.stroke();
  }
}

function jumpAndPlay(timeSec) {
  const player = document.getElementById("audioPlayer");
  const target = Math.max(0, timeSec - 0.5);
  player.currentTime = target;
  player.play().catch(() => {});
  drawWaveform();
}

document.addEventListener("DOMContentLoaded", () => {
  const canvas = document.getElementById("waveCanvas");
  canvas.addEventListener("click", (e) => {
    if (!currentReport) return;
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const dur = (currentReport.summary && currentReport.summary.durationSec) || 0;
    const player = document.getElementById("audioPlayer");
    player.currentTime = ratio * dur;
    player.play().catch(() => {});
    drawWaveform();
  });

  window.addEventListener("resize", () => drawWaveform());
  loadDiagnostics();
  loadRecordings();
});

async function submitFeedback(which, val) {
  if (!currentReport) return;
  if (which === "live") currentFeedback.heardLive = val;
  if (which === "rec") currentFeedback.heardInRecording = val;
  try {
    const updated = await apiJson(`/api/recordings/${encodeURIComponent(currentReport.id)}/feedback`, {
      method: "POST",
      body: JSON.stringify(currentFeedback),
    });
    renderReport(updated);
    loadRecordings();
    showToast("Diagnosis updated with your listening feedback!");
  } catch (err) {
    showToast("Feedback error: " + err.message);
  }
}

async function runWinAction(actionName) {
  try {
    const res = await apiJson("/api/action", {
      method: "POST",
      body: JSON.stringify({ action: actionName }),
    });
    showToast(res.message || "Action executed.");
  } catch (err) {
    showToast("Action failed: " + err.message);
  }
}

function handleFixAction(actionName) {
  if (actionName === "run_tone_test") {
    window.scrollTo({ top: 0, behavior: "smooth" });
    startRecording("loopback", 440, 8);
  } else {
    runWinAction(actionName);
  }
}
