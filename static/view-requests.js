/* Requests / Connections view — FlClash dual-pane timeline inspector */
(() => {
  const M = window.MihomoWeb;
  const { state, esc, fmtBytes, fmtSpeedParts, fmtDuration, api, toast, render, refreshCurrent } = M;

  function minuteLabel(iso) {
    if (!iso) return "刚刚";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "刚刚";
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  function connAgeSec(c) {
    if (!c.start) return 0;
    const t0 = new Date(c.start).getTime();
    const t1 = c.active ? Date.now() : (c.closed_at ? c.closed_at * 1000 : Date.now());
    return Math.max(0, Math.floor((t1 - t0) / 1000));
  }

  function renderRequests(root) {
    const data = state.connections;
    if (!data) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">请求</h1></div><div class="card">正在加载实时连接…</div>`;
      return;
    }
    const listRaw = state.reqTab === "active" ? (data.active || []) : (data.recent || []);
    const q = (state.reqSearch || "").trim().toLowerCase();
    const list = q ? listRaw.filter(c =>
      (c.host || "").toLowerCase().includes(q) ||
      (c.process || "").toLowerCase().includes(q) ||
      (c.node || "").toLowerCase().includes(q) ||
      (c.group || "").toLowerCase().includes(q)
    ) : listRaw;

    if (!state.selectedConnId || !list.some(c => c.id === state.selectedConnId)) {
      state.selectedConnId = list[0]?.id || null;
    }
    const sel = list.find(c => c.id === state.selectedConnId) || null;

    // Group by minute
    const buckets = [];
    let lastMin = null;
    for (const c of list) {
      const m = minuteLabel(c.start);
      if (m !== lastMin) { buckets.push({ min: m, items: [] }); lastMin = m; }
      buckets[buckets.length - 1].items.push(c);
    }

    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">请求</h1>
        <div class="header-actions">
          <input class="search-input" id="reqSearch" placeholder="过滤域名 / 进程 / 节点…" value="${esc(state.reqSearch)}" />
          <button class="pill-btn danger" id="btnCloseAll" title="断开全部活跃连接">全部断开</button>
        </div>
      </div>

      <div class="split-pane">
        <div>
          <div class="group-tabs" style="margin-bottom:12px">
            <button class="pill-btn ${state.reqTab === "active" ? "active" : ""}" data-req-tab="active">活跃连接 (${(data.active || []).length})</button>
            <button class="pill-btn ${state.reqTab === "recent" ? "active" : ""}" data-req-tab="recent">最近请求 (${(data.recent || []).length})</button>
          </div>
          <div class="req-list">
            ${buckets.length ? buckets.map(b => `
              <div class="req-time-group">${esc(b.min)} · ${b.items.length}</div>
              ${b.items.map(c => {
                const sp = fmtSpeedParts((c.up_rate || 0) + (c.down_rate || 0));
                return `<button class="req-item ${c.id === state.selectedConnId ? "selected" : ""}" data-conn-id="${esc(c.id)}">
                  <div style="min-width:0">
                    <div class="req-host">${esc(c.host)}</div>
                    <div class="req-sub">
                      <span class="req-badge">${esc(c.group || c.node)}</span>
                      <span>${fmtDuration(connAgeSec(c))}</span>
                      ${c.process ? `<span>· ${esc(c.process)}</span>` : ""}
                    </div>
                  </div>
                  <div class="req-right">
                    <strong>${c.active ? `${sp.val} ${sp.unit}` : "已关闭"}</strong>
                    <small>${fmtBytes((c.upload || 0) + (c.download || 0))}</small>
                  </div>
                </button>`;
              }).join("")}
            `).join("") : '<div class="card">暂无匹配连接</div>'}
          </div>
        </div>

        <section class="card">
          ${sel ? `
            <div class="card-head">
              <div style="min-width:0">
                <strong style="font-size:16px;word-break:break-all">${esc(sel.host)}</strong>
                <div class="card-sub" style="margin-top:3px">
                  ${sel.process ? esc(sel.process) + " · " : ""}${esc(sel.node)} · ${sel.active ? "活动 " : "持续 "}${fmtDuration(connAgeSec(sel))}
                </div>
              </div>
              ${sel.active ? `<button class="icon-btn" id="btnCloseOne" title="断开此连接" style="color:var(--bad)">⊘</button>` : ""}
            </div>
            <div class="group-tabs" style="margin-bottom:8px">
              <button class="pill-btn ${state.reqDetailTab === "timeline" ? "active" : ""}" data-dt="timeline">时间线</button>
              <button class="pill-btn ${state.reqDetailTab === "info" ? "active" : ""}" data-dt="info">信息</button>
            </div>
            ${state.reqDetailTab === "timeline" ? `
              <div class="timeline">
                <div class="tl-step">
                  <strong>${esc(sel.rule || "MATCH")}${sel.rule_payload ? "," + esc(sel.rule_payload) : ""}</strong>
                  <small>规则命中 → ${esc(sel.group || "DIRECT")}</small>
                </div>
                <div class="tl-step">
                  <strong>${esc(sel.node)}</strong>
                  <small>策略链：${esc((sel.chains || []).slice().reverse().join(" → "))}</small>
                </div>
                <div class="tl-step">
                  <strong>${esc(sel.network)} ${esc(sel.host)}:${esc(sel.port)}</strong>
                  <small>目标 IP：${esc(sel.dest_ip || "—")} · 入站：${esc(sel.type || "—")}</small>
                </div>
                <div class="tl-step ${sel.active ? "live" : ""}">
                  <strong>${sel.active ? "活动" : "已结束"} · ${fmtDuration(connAgeSec(sel))}</strong>
                  <small>下载 ${fmtBytes(sel.download)} · 上传 ${fmtBytes(sel.upload)}</small>
                </div>
              </div>
            ` : `
              <table class="data-table" style="margin-top:8px">
                <tr><th>主机</th><td style="word-break:break-all">${esc(sel.host)}:${esc(sel.port)}</td></tr>
                <tr><th>进程</th><td>${esc(sel.process || "—")}</td></tr>
                <tr><th>源地址</th><td class="mono">${esc(sel.source_ip || "—")}</td></tr>
                <tr><th>目标 IP</th><td class="mono">${esc(sel.dest_ip || "—")}</td></tr>
                <tr><th>协议 / 入站</th><td>${esc(sel.network)} / ${esc(sel.type || "—")}</td></tr>
                <tr><th>规则</th><td>${esc(sel.rule)} ${esc(sel.rule_payload)}</td></tr>
                <tr><th>策略链</th><td>${esc((sel.chains || []).slice().reverse().join(" → "))}</td></tr>
                <tr><th>流量</th><td>↑ ${fmtBytes(sel.upload)} / ↓ ${fmtBytes(sel.download)}</td></tr>
              </table>
            `}
          ` : '<div class="card-sub">点击左侧连接查看路由时间线与详细信息</div>'}
        </section>
      </div>
    `;

    document.getElementById("reqSearch").oninput = e => { state.reqSearch = e.target.value; render(); };
    document.querySelectorAll("[data-req-tab]").forEach(btn => {
      btn.onclick = () => { state.reqTab = btn.dataset.reqTab; render(); };
    });
    document.querySelectorAll("[data-dt]").forEach(btn => {
      btn.onclick = () => { state.reqDetailTab = btn.dataset.dt; render(); };
    });
    document.querySelectorAll("[data-conn-id]").forEach(btn => {
      btn.onclick = () => { state.selectedConnId = btn.dataset.connId; render(); };
    });
    document.getElementById("btnCloseAll").onclick = async () => {
      try {
        await api("/connections", { method: "DELETE" });
        await refreshCurrent(true);
        toast("已断开全部连接");
      } catch (e) { toast(e.message, true); }
    };
    const closeOne = document.getElementById("btnCloseOne");
    if (closeOne && sel) {
      closeOne.onclick = async () => {
        try {
          await api(`/connections/${encodeURIComponent(sel.id)}`, { method: "DELETE" });
          await refreshCurrent(true);
          toast("连接已断开");
        } catch (e) { toast(e.message, true); }
      };
    }
  }

  M.registerView("requests", renderRequests);
})();
