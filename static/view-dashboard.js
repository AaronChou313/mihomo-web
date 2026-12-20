/* Dashboard view — faithful FlClash Bento layout */
(() => {
  const M = window.MihomoWeb;
  const { state, esc, fmtBytes, fmtSpeedParts, fmtDuration, api, toast, setTab, refreshCurrent } = M;

  function sparklineSvg(history, key) {
    const pts = (history || []).slice(-32).map(x => Number(x[key] || 0));
    while (pts.length < 2) pts.unshift(0);
    const max = Math.max(1024, ...pts);
    const w = 320, h = 64;
    const coords = pts.map((v, i) => {
      const x = (i / (pts.length - 1)) * w;
      const y = h - 6 - (v / max) * (h - 14);
      return [x, y];
    });
    const line = coords.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const area = `${line} L${w},${h} L0,${h} Z`;
    const gid = `grad-${key}`;
    return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#3b82f6" stop-opacity="0.32"/>
          <stop offset="100%" stop-color="#3b82f6" stop-opacity="0.01"/>
        </linearGradient>
      </defs>
      <path d="${area}" fill="url(#${gid})"/>
      <path d="${line}" fill="none" stroke="#3b82f6" stroke-width="2" stroke-linejoin="round"/>
    </svg>`;
  }

  function renderDashboard(root) {
    const d = state.overview;
    if (!d) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">仪表盘</h1></div><div class="card">正在连接 Mihomo 内核…</div>`;
      return;
    }
    if (d.error) {
      root.innerHTML = `<div class="card">无法读取内核状态 · ${esc(d.error)}</div>`;
      return;
    }
    const tel = d.telemetry || {};
    const up = fmtSpeedParts(tel.up_bps);
    const dn = fmtSpeedParts(tel.down_bps);
    const upPeak = fmtSpeedParts(tel.up_peak);
    const dnPeak = fmtSpeedParts(tel.down_peak);
    const exit = d.running ? d.exit || {} : {};
    const prof = d.active_profile || {};
    const counts = d.counts || {};
    const memTotal = (tel.mem_app || 0) + (tel.mem_core || 0);
    const appPct = memTotal ? Math.round(((tel.mem_app || 0) / memTotal) * 100) : 50;
    const svcs = d.running ? d.services || [] : [];
    const serviceLabel = s => {
      if (s.status === "google_challenge") return "异常流量验证";
      if (s.status === "rate_limited") return "请求过多";
      if (s.status === "redirect") return "重定向";
      if (s.status === "region_restricted") return "地区受限";
      if (s.status === "timeout") return "超时";
      if (s.ms == null) return "连接失败";
      return (s.ok ? "" : "HTTP " + s.code + " · ") + s.ms + " ms";
    };
    const groups = d.visible_groups || [];

    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">仪表盘</h1>
        <div class="header-actions">
          <button class="icon-btn ${d.running ? "good" : ""}" id="btnProbeAll" title="立即探测出口与服务延迟">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>
          </button>
        </div>
      </div>

      <div class="bento-grid">
        <!-- Row 1: Hero Status + Upload + Download -->
        <section class="card span-6 hero-card">
          <div class="hero-left">
            <div class="card-head" style="margin-bottom:0">
              <div class="card-label">
                <span>状态</span>
                <span class="status-pill ${d.running ? "on" : "off"}"><i class="status-dot"></i>${d.running ? "运行中" : "已停止"}</span>
              </div>
            </div>
            <div class="exit-row">
              <div class="country-badge">${esc(exit.country || "—")}</div>
              <div style="min-width:0">
                <div class="exit-ip">${esc(exit.ip || (d.running ? (exit.checked_at ? "未获取到出口 IP" : "探测中…") : "未连接"))}</div>
                <div class="tag-row">
                  <span class="mini-tag">${esc(exit.city || "出口")}</span>
                  <span class="mini-tag good">端口 :${esc(d.mixed_port)}</span>
                </div>
              </div>
            </div>
            <div class="hero-meta">
              <div class="meta-kv"><small>运行时长</small><strong>${d.external ? "外部内核" : fmtDuration(d.uptime_sec)}</strong></div>
              <div class="meta-kv"><small>组织</small><strong>${esc((exit.org || "—").replace(/^AS\d+\s*/, ""))}</strong></div>
            </div>
          </div>
          <button class="power-btn ${d.running ? "" : "stopped"}" id="btnPower" title="${d.running ? "停止 Mihomo" : "启动 Mihomo"}">
            ${d.running
              ? '<svg width="26" height="26" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1.5"/><rect x="14" y="5" width="4" height="14" rx="1.5"/></svg>'
              : '<svg width="26" height="26" viewBox="0 0 24 24" fill="currentColor"><polygon points="7,5 19,12 7,19"/></svg>'}
          </button>
        </section>

        <section class="card span-3 speed-card">
          <div>
            <div class="card-head">
              <span class="card-label">↑ 上传</span>
              <span class="card-sub">峰值 ${upPeak.val} ${upPeak.unit}</span>
            </div>
            <div class="speed-val">${up.val}<small>${up.unit}</small></div>
            <div class="card-sub" style="margin-top:4px">累计 ${fmtBytes(tel.up_total)}</div>
          </div>
          <div class="sparkline-wrap">${sparklineSvg(tel.history, "up")}</div>
        </section>

        <section class="card span-3 speed-card">
          <div>
            <div class="card-head">
              <span class="card-label">↓ 下载</span>
              <span class="card-sub">峰值 ${dnPeak.val} ${dnPeak.unit}</span>
            </div>
            <div class="speed-val">${dn.val}<small>${dn.unit}</small></div>
            <div class="card-sub" style="margin-top:4px">累计 ${fmtBytes(tel.down_total)}</div>
          </div>
          <div class="sparkline-wrap">${sparklineSvg(tel.history, "down")}</div>
        </section>

        <!-- Row 2: Mode Bar + System Proxy + TUN -->
        <section class="card span-6 mode-card">
          <span class="card-label" style="white-space:nowrap">出站</span>
          <div class="mode-segments">
            ${[["rule", "规则"], ["global", "全局"], ["direct", "直连"]].map(([m, label]) => `
              <button class="mode-btn ${d.mode === m ? "active" : ""}" data-mode="${m}">${label}</button>
            `).join("")}
          </div>
        </section>

        <section class="card span-3 toggle-card">
          <div class="toggle-left">
            <span class="toggle-icon">⇄</span>
            <div><strong style="font-size:14px">系统代理</strong><div class="card-sub">127.0.0.1:${esc(d.mixed_port)}</div></div>
          </div>
          <button class="switch ${d.system_proxy ? "on" : ""}" id="swSystemProxy" aria-label="系统代理"></button>
        </section>

        <section class="card span-3 toggle-card">
          <div class="toggle-left">
            <span class="toggle-icon">🛡</span>
            <div><strong style="font-size:14px">虚拟网卡</strong><div class="card-sub">${esc(d.tun_device || "utun")}</div></div>
          </div>
          <button class="switch ${d.tun_enabled ? "on" : ""}" id="swTun" aria-label="虚拟网卡"></button>
        </section>

        <!-- Row 3: Intranet IP + Profile + Service Status + Memory -->
        <section class="card span-3">
          <div class="card-head">
            <span class="card-label">内网 IP</span>
            <button class="icon-btn" style="width:28px;height:28px" id="btnCopyIp" title="复制地址">⧉</button>
          </div>
          <div class="big-mono">${esc(d.lan_host)}</div>
          <div class="inline-row">
            <div><div style="font-size:12.5px;font-weight:500">局域网代理</div><div class="card-sub">${d.allow_lan ? "已开启" : "已关闭"}</div></div>
            <button class="switch ${d.allow_lan ? "on" : ""}" id="swLan" aria-label="局域网代理"></button>
          </div>
        </section>

        <section class="card span-3">
          <div class="card-head">
            <span class="card-label">配置</span>
            <div style="display:flex;gap:6px">
              <button class="icon-btn" style="width:28px;height:28px" id="btnRefreshActive" title="立即更新当前订阅">↻</button>
              <button class="icon-btn" style="width:28px;height:28px" id="btnGoProfiles" title="管理配置">›</button>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px">
            <strong style="font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(prof.name || "未激活")}</strong>
            <span class="card-sub">${prof.remote ? "远程" : "本地"}</span>
          </div>
          <div class="tri-stats">
            <div><strong>${counts.groups || 0}</strong><small>策略组</small></div>
            <div><strong>${counts.proxies || 0}</strong><small>代理</small></div>
            <div><strong>${counts.rules || 0}</strong><small>规则</small></div>
          </div>
        </section>

        <section class="card span-3">
          <div class="card-head">
            <span class="card-label">服务状态</span>
            <button class="icon-btn" style="width:28px;height:28px" id="btnProbeSvc" title="重新探测">↻</button>
          </div>
          <div class="svc-list">
            ${svcs.length ? svcs.map(s => `
              <div class="svc-pill">
                <span><i class="svc-dot" style="background:${s.ok ? "var(--good)" : ["region_restricted","google_challenge","rate_limited","redirect"].includes(s.status) ? "var(--warn)" : "var(--bad)"}"></i>${esc(s.name)}</span>
                <span class="card-sub">${esc(serviceLabel(s))}</span>
              </div>
            `).join("") : `<div class="card-sub">${d.running ? "正在探测常用服务…" : "内核已停止"}</div>`}
          </div>
        </section>

        <section class="card span-3">
          <div class="card-head"><span class="card-label">内存信息</span></div>
          <div class="big-mono">${fmtBytes(memTotal)}</div>
          <div class="mem-bar">
            <div class="mem-app" style="width:${appPct}%"></div>
            <div class="mem-core" style="width:${100 - appPct}%"></div>
          </div>
          <div class="mem-legend">
            <span>● 应用 ${fmtBytes(tel.mem_app)}</span>
            <span>● 内核 ${fmtBytes(tel.mem_core)}</span>
          </div>
        </section>

        <!-- Row 4: Stats Banner + Group Shortcuts -->
        <section class="card span-6" style="cursor:pointer" id="cardGoRequests">
          <div class="stat-banner">
            <div><strong>${counts.connections || 0}</strong><small>实时连接</small></div>
            <div><strong>${counts.recent_requests || 0}</strong><small>最近请求</small></div>
            <div><strong>${counts.rules || 0}</strong><small>规则条目</small></div>
          </div>
        </section>

        <section class="card span-6">
          <div class="card-head">
            <span class="card-label">策略组</span>
            <button class="icon-btn" style="width:28px;height:28px" id="btnGoProxies" title="进入代理页">›</button>
          </div>
          <div class="group-shortcuts">
            <div><strong style="font-size:28px;font-variant-numeric:tabular-nums">${groups.length}</strong> <span class="card-sub">个可见组</span></div>
            <div class="group-circles">
              ${groups.map(g => `<button class="group-circle" data-jump-group="${esc(g.name)}" title="${esc(g.name)} → ${esc(g.current)}">${esc(g.name.slice(0, 1))}</button>`).join("")}
            </div>
          </div>
        </section>
      </div>
    `;

    if (d.external) {
      const power = document.getElementById("btnPower");
      power.disabled = true;
      power.title = "外部内核由原服务管理";
    }
    if (!d.settings_supported || !d.running) {
      for (const id of ["swSystemProxy","swTun","swLan"]) {
        const button = document.getElementById(id);
        button.disabled = true;
        button.title = d.running ? "由原服务或操作系统管理" : "请先启动内核";
      }
    }
    for (const id of ["btnProbeAll","btnProbeSvc"]) {
      const btn = document.getElementById(id);
      btn.disabled = !d.running || !!state.busy.probe;
      if (state.busy.probe) btn.innerHTML = '<span class="probe-spinner">↻</span>';
    }
    if (state.busy.control) root.querySelectorAll("#btnPower,.switch,[data-mode]").forEach(btn => btn.disabled = true);
    if (!d.running) root.querySelectorAll("[data-mode]").forEach(btn => btn.disabled = true);
    async function control(path, method, body, message) {
      if (state.busy.control) return;
      state.busy.control = true;
      M.render();
      try {
        await api(path, {method, body});
        await refreshCurrent(true);
        toast(message);
      } catch (e) { toast(e.message, true); }
      finally {
        state.busy.control = false;
        if (state.tab === "dashboard") M.render();
      }
    }
    document.getElementById("btnPower").onclick = () =>
      control(d.running ? "/engine/stop" : "/engine/start", "POST", undefined, d.running ? "Mihomo 已停止" : "Mihomo 已启动");
    for (const [id,key,current,label] of [
      ["swSystemProxy","system_proxy",d.system_proxy,"系统代理"],
      ["swTun","tun_enable",d.tun_enabled,"虚拟网卡"],
      ["swLan","allow_lan",d.allow_lan,"局域网代理"]
    ]) {
      const button = document.getElementById(id);
      button.setAttribute("aria-pressed",String(!!current));
      button.onclick = () => control("/settings","PATCH",{[key]:!current},label + (current ? "已关闭" : "已开启"));
    }
    root.querySelectorAll("[data-mode]").forEach(btn => {
      btn.onclick = () => control("/mode","PUT",{mode:btn.dataset.mode},"出站模式已切换为 " + btn.textContent);
    });

    document.getElementById("btnCopyIp").onclick = async () => {
      const address = `${d.lan_host}:${d.mixed_port}`;
      try {
        await navigator.clipboard.writeText(address);
        toast(`已复制 ${address}`);
      } catch { toast(`无法写入剪贴板，请手动复制 ${address}`,true); }
    };

    const doProbe = async () => {
      if (state.busy.probe) return;
      state.busy.probe = true;
      M.render();
      toast("正在探测出口 IP 与服务延迟…");
      try {
        const result = await api("/probe", { method: "POST", timeout: 20000 });
        if (state.overview) Object.assign(state.overview,result);
        const count = result.services.filter(s => s.ms != null).length;
        toast(`探测完成，${count}/${result.services.length} 个服务有响应${result.exit.ip ? "" : "，出口 IP 获取失败"}`, !count);
      } catch (e) { toast(e.message, true); }
      finally { state.busy.probe = false; if (state.tab === "dashboard") M.render(); }
    };
    document.getElementById("btnProbeAll").onclick = doProbe;
    document.getElementById("btnProbeSvc").onclick = doProbe;

    document.getElementById("btnRefreshActive").onclick = async () => {
      if (!prof.id || !prof.remote) return toast("当前配置不是远程订阅", true);
      toast("正在刷新订阅…");
      try {
        const result = await api(`/profiles/${encodeURIComponent(prof.id)}/refresh`, { method: "POST" });
        await refreshCurrent(true);
        toast(result.changed ? "订阅已更新并热加载" : "订阅已检查，内容无变化");
      } catch (e) { toast(e.message, true); }
    };

    document.getElementById("btnGoProfiles").onclick = () => setTab("profiles");
    document.getElementById("btnGoProxies").onclick = () => setTab("proxies");
    document.getElementById("cardGoRequests").onclick = () => setTab("requests");
    document.querySelectorAll("[data-jump-group]").forEach(btn => {
      btn.onclick = () => setTab("proxies", { group: btn.dataset.jumpGroup });
    });
  }

  M.registerView("dashboard", renderDashboard);
})();
