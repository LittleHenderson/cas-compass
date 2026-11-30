/* milestone_lab.js -- Interactive M0-M8 Milestone Test Suite & Sandbox inside HELM UI. */
(function () {
  "use strict";
  var stripEl = document.getElementById("msStrip");
  var benchEl = document.getElementById("msBench");
  var runAllBtn = document.getElementById("msRunAllBtn");
  var downloadBtn = document.getElementById("msDownloadBtn");
  if (!stripEl || !benchEl || !runAllBtn) return;

  var catalog = [];
  var selectedId = "M0";
  var lastSuiteReport = null;
  var runCache = {};
  var tryCache = {};
  var m5Grid = null;

  function makeEmptyGrid() {
    var g = [];
    for (var y = 0; y < 16; y++) {
      var row = [];
      for (var x = 0; x < 16; x++) row.push(0);
      g.push(row);
    }
    return g;
  }

  function presetSpriteGrid(name) {
    var g = makeEmptyGrid();
    function put(y, x, v) { if (y >= 0 && y < 16 && x >= 0 && x < 16) g[y][x] = Math.max(g[y][x], v); }
    if (name === "carrot") {
      for (var y = 4; y < 14; y++) { var h = Math.max(0, Math.round((14 - y) * 0.35)); for (var x = 8 - h; x <= 8 + h; x++) put(y, x, 0.95); }
      [6, 8, 10].forEach(function (x) { put(2, x, 0.6); put(3, x, 0.6); });
    } else if (name === "parsnip") {
      for (var y2 = 3; y2 < 15; y2++) { var h2 = y2 < 6 ? 3 : (y2 < 9 ? 2 : 1); for (var x2 = 8 - h2; x2 <= 8 + h2; x2++) put(y2, x2, y2 < 8 ? 0.85 : 0.7); }
      put(2, 8, 0.75);
    } else if (name === "apple") {
      for (var y3 = 4; y3 < 13; y3++) for (var x3 = 4; x3 < 13; x3++) if ((y3 - 8) * (y3 - 8) + (x3 - 8) * (x3 - 8) <= 18) put(y3, x3, 0.95);
      put(2, 8, 0.7); put(3, 8, 0.8);
    } else if (name === "star") {
      for (var i = 2; i < 14; i++) { put(i, 8, 0.95); put(8, i, 0.95); }
      for (var d = -3; d <= 3; d++) { put(8 + d, 8 + d, 0.85); put(8 + d, 8 - d, 0.85); }
    } else {
      for (var y4 = 2; y4 < 7; y4++) for (var x4 = 8 - (y4 - 1); x4 <= 8 + (y4 - 1); x4++) put(y4, x4, 0.95);
      for (var y5 = 7; y5 < 14; y5++) for (var x5 = 4; x5 < 13; x5++) put(y5, x5, (y5 >= 10 && x5 >= 7 && x5 <= 9) ? 0.25 : 0.85);
    }
    return g;
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function apiJson(url, body) {
    var opt = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : { method: "GET" };
    return fetch(url, opt).then(function (r) { return r.json(); });
  }

  function renderStrip() {
    stripEl.innerHTML = "";
    catalog.forEach(function (item) {
      var res = runCache[item.id];
      var mark = res ? (res.passed ? "\ud83d\udfe9" : res.color || "\ud83d\udfe8") : item.color;
      var st = res ? (res.passed ? "PASS (" + res.elapsed_ms + " ms)" : "CHECK") : item.claim_status;
      var btn = el("button", "ms-pill" + (item.id === selectedId ? " active" : ""));
      btn.type = "button";
      btn.setAttribute("data-mid", item.id);
      var top = el("div", "ms-pill-top");
      top.appendChild(el("span", null, item.id));
      top.appendChild(el("span", null, mark));
      btn.appendChild(top);
      btn.appendChild(el("div", "ms-pill-st", st));
      btn.addEventListener("click", function () {
        selectedId = item.id;
        renderStrip();
        renderBench();
      });
      stripEl.appendChild(btn);
    });
  }

  function drawGridToCanvas(cv, grid) {
    var ctx = cv.getContext("2d");
    var cell = cv.width / 16;
    ctx.clearRect(0, 0, cv.width, cv.height);
    for (var y = 0; y < 16; y++) {
      for (var x = 0; x < 16; x++) {
        var v = Math.max(0, Math.min(1, grid[y][x]));
        var shade = Math.round(v * 240);
        ctx.fillStyle = v > 0.05 ? ("rgb(" + shade + "," + Math.min(255, shade + 20) + ",255)") : "#11161f";
        ctx.fillRect(x * cell, y * cell, cell - 1, cell - 1);
      }
    }
  }

  function drawSwarmTrajectory(cv, traj) {
    var ctx = cv.getContext("2d");
    var w = cv.width, h = cv.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#101620"; ctx.fillRect(0, 0, w, h);
    var cx = w / 2, cy = h / 2, scale = 1.65;
    // Geofence circle r=50
    ctx.strokeStyle = "#d2b06e"; ctx.lineWidth = 1.5; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.arc(cx, cy, 50 * scale, 0, Math.PI * 2); ctx.stroke();
    ctx.setLineDash([]);
    // Waypoint (30,25)
    ctx.fillStyle = "#5598e7";
    ctx.beginPath(); ctx.arc(cx + 30 * scale, cy - 25 * scale, 4, 0, Math.PI * 2); ctx.fill();
    // Home (0,0)
    ctx.fillStyle = "#48bb78";
    ctx.beginPath(); ctx.arc(cx, cy, 4, 0, Math.PI * 2); ctx.fill();
    if (!traj || !traj.length) return;
    ctx.strokeStyle = "#68d391"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(cx, cy);
    traj.forEach(function (pt) {
      ctx.lineTo(cx + pt.x * scale, cy - pt.y * scale);
    });
    ctx.stroke();
  }

  function buildTryForm(item, container) {
    var form = el("div", "ms-try-box");
    form.appendChild(el("h3", null, "Try " + item.id + " Yourself"));

    var chips = el("div", "chips");
    var currentPayload = Object.assign({}, (item.presets[0] && item.presets[0].payload) || {});

    var customArea = el("div", "ms-try-grid");
    var outPre = el("pre", "ms-out", "Pick a preset or adjust inputs below, then press Run " + item.id + " Test.");
    var extraViz = el("div");

    function executeTry(pl) {
      outPre.textContent = "Running " + item.id + " sandbox...";
      apiJson("/api/milestones/try", { milestone: item.id, payload: pl }).then(function (resp) {
        if (!resp.ok) { outPre.textContent = "Error: " + (resp.error || "failed"); return; }
        tryCache[item.id] = resp.result;
        outPre.textContent = JSON.stringify(resp.result, null, 2);
        if (item.id === "M7" && resp.result.mission) {
          var svCv = extraViz.querySelector("canvas");
          if (svCv) drawSwarmTrajectory(svCv, resp.result.mission.trajectory);
        }
      });
    }

    (item.presets || []).forEach(function (pr) {
      var b = el("button", "chip", pr.label);
      b.type = "button";
      b.addEventListener("click", function () {
        currentPayload = Object.assign({}, pr.payload);
        if (item.id === "M5" && pr.payload.sprite) {
          m5Grid = presetSpriteGrid(pr.payload.sprite);
          currentPayload.grid = m5Grid;
          var cv5 = extraViz.querySelector("canvas");
          if (cv5) drawGridToCanvas(cv5, m5Grid);
        }
        executeTry(currentPayload);
      });
      chips.appendChild(b);
    });
    form.appendChild(chips);

    // Tailored interactive inputs per milestone
    if (item.id === "M5") {
      if (!m5Grid) m5Grid = presetSpriteGrid("carrot");
      currentPayload.grid = m5Grid;
      var row5 = el("div", "ms-canvas-row");
      var cv5 = el("canvas", "ms-canvas");
      cv5.width = 160; cv5.height = 160;
      drawGridToCanvas(cv5, m5Grid);
      var painting = false;
      function paintAt(ev) {
        var r = cv5.getBoundingClientRect();
        var x = Math.floor(((ev.clientX - r.left) / r.width) * 16);
        var y = Math.floor(((ev.clientY - r.top) / r.height) * 16);
        if (x >= 0 && x < 16 && y >= 0 && y < 16) {
          m5Grid[y][x] = 0.95;
          drawGridToCanvas(cv5, m5Grid);
        }
      }
      cv5.addEventListener("mousedown", function (e) { painting = true; paintAt(e); });
      cv5.addEventListener("mousemove", function (e) { if (painting) paintAt(e); });
      window.addEventListener("mouseup", function () { painting = false; });
      row5.appendChild(cv5);
      var ctrl5 = el("div", "ms-try-grid");
      var fLbl = el("label", "ms-field"); fLbl.textContent = "User Tells HELM:";
      var inpLbl = el("input"); inpLbl.value = currentPayload.user_said || "parsnip";
      fLbl.appendChild(inpLbl); ctrl5.appendChild(fLbl);
      var fSpr = el("label", "ms-field"); fSpr.textContent = "Load Sprite Preset:";
      var selSpr = el("select");
      ["carrot", "parsnip", "apple", "star", "house"].forEach(function (nm) {
        var o = el("option", null, nm); o.value = nm; selSpr.appendChild(o);
      });
      selSpr.addEventListener("change", function () {
        m5Grid = presetSpriteGrid(selSpr.value);
        drawGridToCanvas(cv5, m5Grid);
      });
      fSpr.appendChild(selSpr); ctrl5.appendChild(fSpr);
      var clrBtn = el("button", "btn", "Clear 16x16 Pad"); clrBtn.type = "button";
      clrBtn.addEventListener("click", function () { m5Grid = makeEmptyGrid(); drawGridToCanvas(cv5, m5Grid); });
      ctrl5.appendChild(clrBtn);
      row5.appendChild(ctrl5);
      extraViz.appendChild(row5);
      var go5 = el("button", "btn", "Inspect Picture & Weigh Evidence"); go5.type = "button";
      go5.addEventListener("click", function () {
        executeTry({ grid: m5Grid, user_said: inpLbl.value.trim(), mode: "weigh" });
      });
      form.appendChild(extraViz);
      form.appendChild(go5);
    } else if (item.id === "M7") {
      var cv7 = el("canvas", "ms-canvas");
      cv7.width = 220; cv7.height = 200;
      extraViz.appendChild(cv7);
      drawSwarmTrajectory(cv7, []);
      var fWx = el("label", "ms-field"); fWx.textContent = "Wind X";
      var iWx = el("input"); iWx.type = "number"; iWx.step = "0.5"; iWx.value = String(currentPayload.wind_x || 1.5);
      fWx.appendChild(iWx); customArea.appendChild(fWx);
      var fSp = el("label", "ms-field"); fSp.textContent = "GPS Spoof Step (blank=none)";
      var iSp = el("input"); iSp.value = currentPayload.gps_spoof_step ? String(currentPayload.gps_spoof_step) : "8";
      fSp.appendChild(iSp); customArea.appendChild(fSp);
      form.appendChild(extraViz);
      form.appendChild(customArea);
      var go7 = el("button", "btn", "Run Flight Simulation"); go7.type = "button";
      go7.addEventListener("click", function () {
        executeTry({
          wind_x: Number(iWx.value || 0),
          wind_y: -1.0,
          gps_spoof_step: iSp.value.trim() ? Number(iSp.value.trim()) : null,
          actuator_stall_step: null,
        });
      });
      form.appendChild(go7);
    } else if (item.id === "M8") {
      var fBf = el("label", "ms-field"); fBf.textContent = "Inject SRAM Bit-Flip";
      var iBf = el("select"); [["true", "Yes (test CRC32 lock)"], ["false", "No (clean Q15)"]].forEach(function (kv) { var o = el("option", null, kv[1]); o.value = kv[0]; iBf.appendChild(o); });
      fBf.appendChild(iBf); customArea.appendChild(fBf);
      form.appendChild(customArea);
      var go8 = el("button", "btn", "Run Q15 HIL Bench"); go8.type = "button";
      go8.addEventListener("click", function () {
        executeTry({ inject_bitflip: iBf.value === "true", inject_brownout: true, inject_watchdog: true });
      });
      form.appendChild(go8);
    } else {
      var fJson = el("label", "ms-field"); fJson.textContent = "Custom JSON Input Payload";
      var ta = el("textarea"); ta.rows = 3; ta.value = JSON.stringify(currentPayload);
      fJson.appendChild(ta); customArea.appendChild(fJson);
      form.appendChild(customArea);
      var goGen = el("button", "btn", "Run Custom Input on " + item.id); goGen.type = "button";
      goGen.addEventListener("click", function () {
        try { executeTry(JSON.parse(ta.value)); } catch (err) { outPre.textContent = "Invalid JSON: " + err.message; }
      });
      form.appendChild(goGen);
    }

    if (tryCache[item.id]) outPre.textContent = JSON.stringify(tryCache[item.id], null, 2);
    form.appendChild(outPre);
    container.appendChild(form);
  }

  function renderBench() {
    var item = catalog.filter(function (c) { return c.id === selectedId; })[0];
    if (!item) return;
    benchEl.innerHTML = "";
    benchEl.appendChild(el("h2", null, item.id + " — " + item.title));
    benchEl.appendChild(el("p", null, item.plain));

    var meta = el("div", "ms-meta");
    var res = runCache[item.id];
    var statusBadge = el("span", "ms-badge " + (res ? (res.passed ? "pass" : "warn") : ""),
      (res ? (res.passed ? "\ud83d\udfe9 PASS" : (res.color + " " + res.claim_status)) : (item.color + " " + item.claim_status)));
    meta.appendChild(statusBadge);
    meta.appendChild(el("span", "ms-badge", "Switch: " + item.switch));
    meta.appendChild(el("span", "ms-badge", "Ceiling: " + item.claim_ceiling));
    benchEl.appendChild(meta);

    var runBtn = el("button", "btn", "Run Sealed Benchmark (" + item.id + ")");
    runBtn.type = "button";
    runBtn.addEventListener("click", function () {
      runBtn.disabled = true; runBtn.textContent = "Running " + item.id + "...";
      apiJson("/api/milestones/run", { milestone: item.id }).then(function (resp) {
        if (resp.ok && resp.result) runCache[item.id] = resp.result;
        renderStrip();
        renderBench();
      });
    });
    benchEl.appendChild(runBtn);

    if (res && res.checks) {
      var tbl = el("table", "ms-checks");
      var hdr = el("tr"); hdr.appendChild(el("th", null, "Assertion")); hdr.appendChild(el("th", null, "Result")); tbl.appendChild(hdr);
      Object.keys(res.checks).forEach(function (k) {
        var tr = el("tr");
        tr.appendChild(el("td", null, k));
        tr.appendChild(el("td", null, res.checks[k] ? "PASS" : "FAIL"));
        tbl.appendChild(tr);
      });
      benchEl.appendChild(tbl);
      if (res.receipt_sha256) {
        benchEl.appendChild(el("div", "muted", "Receipt SHA-256: " + res.receipt_sha256));
      }
    }

    buildTryForm(item, benchEl);
  }

  runAllBtn.addEventListener("click", function () {
    runAllBtn.disabled = true; runAllBtn.textContent = "Running M0-M8...";
    apiJson("/api/milestones/run", { milestone: "ALL" }).then(function (resp) {
      runAllBtn.disabled = false; runAllBtn.textContent = "Run Full M0\u2013M8 Suite";
      if (resp.ok && resp.report) {
        lastSuiteReport = resp.report;
        Object.keys(resp.report.results || {}).forEach(function (k) { runCache[k] = resp.report.results[k]; });
        downloadBtn.disabled = false;
        renderStrip();
        renderBench();
      }
    });
  });

  downloadBtn.addEventListener("click", function () {
    if (!lastSuiteReport) return;
    var blob = new Blob([JSON.stringify(lastSuiteReport, null, 2)], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "helm_m0_m8_receipt_" + (lastSuiteReport.bundle_sha256 || "out").slice(0, 10) + ".json";
    a.click();
  });

  apiJson("/api/milestones").then(function (data) {
    if (data && data.ok) {
      catalog = data.catalog || [];
      if (data.latest_report && data.latest_report.results) {
        lastSuiteReport = data.latest_report;
        Object.keys(data.latest_report.results).forEach(function (k) { runCache[k] = data.latest_report.results[k]; });
        downloadBtn.disabled = false;
      }
      renderStrip();
      renderBench();
    }
  }).catch(function () {
    benchEl.textContent = "Could not load Milestone Lab API.";
  });
})();
