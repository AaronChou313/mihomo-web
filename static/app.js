/* Core state, API helper, router & shared formatters */
window.MihomoWeb = (() => {
  const state = {
    tab: (location.hash.slice(1) || "dashboard"),
    overview: null,
    proxies: null,
    selectedGroup: null,
    proxySearch: "",
    proxySort: "default",
    showHiddenGroups: false,
    connections: null,
    reqTab: "active",
    reqSearch: "",
    reqDetailTab: "timeline",
    selectedConnId: null,
    profiles: null,
    rules: null,
    logs: [],
    ruleSearch: "",
    toolTab: "rules",
    busy: {},
  };

  const views = {};

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function fmtBytes(n) {
    if (n == null || Number.isNaN(n)) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let v = Number(n), i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)) + " " + units[i];
  }

  function fmtSpeedParts(bps) {
    const units = ["B/s", "KB/s", "MB/s", "GB/s"];
    let v = Number(bps || 0), i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return { val: v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : (i === 0 ? v.toFixed(0) : v.toFixed(2)), unit: units[i] };
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60), r = s % 60;
    const pad = x => String(x).padStart(2, "0");
    return d > 0 ? `${d}d ${pad(h)}:${pad(m)}:${pad(r)}` : `${pad(h)}:${pad(m)}:${pad(r)}`;
  }

  function fmtAgo(ts) {
    if (!ts) return "未更新";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (diff < 60) return "刚刚";
    if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
    return `${Math.floor(diff / 86400)} 天前`;
  }

  function toast(msg, isErr = false) {
    const stack = document.getElementById("toastStack");
    const el = document.createElement("div");
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3200);
  }

  async function api(path, opts = {}) {
    const init = { method: opts.method || "GET", headers: {"X-Mihomo-Web":"mihomo"} };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    init.signal = AbortSignal.timeout(opts.timeout || 120000);
    const resp = await fetch("/api" + path, init);
    if (opts.onRow && resp.ok) {
      if (!resp.headers.get("content-type")?.includes("application/x-ndjson")) throw new Error("测速接口版本不匹配，请刷新页面");
      const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      while (true) {
        const {done,value} = await reader.read();
        if (done) break;
        const lines = (pending + value).split("\n");
        pending = lines.pop();
        for (const line of lines) if (line) opts.onRow(JSON.parse(line));
      }
      if (pending.trim()) opts.onRow(JSON.parse(pending));
      return;
    }
    const data = resp.headers.get("content-type")?.includes("application/json") ? await resp.json() : null;
    if (!resp.ok) {
      const detail = data?.detail;
      throw new Error(Array.isArray(detail) ? detail.map(e => e.msg).join("，") : detail || `请求失败 (${resp.status})`);
    }
    return data;
  }

  function openModal(html) {
    const bg = document.getElementById("modalBackdrop");
    document.getElementById("modalBox").innerHTML = html;
    bg.classList.remove("hidden");
  }

  function closeModal() {
    document.getElementById("modalBackdrop").classList.add("hidden");
  }

  function registerView(name, fn) {
    views[name] = fn;
  }

  function setTab(tab, opts = {}) {
    if (!Object.hasOwn(views,tab)) tab = "dashboard";
    if (state.tab !== tab) document.querySelector(".main-area").scrollTop = 0;
    state.tab = tab;
    if (opts.group) state.selectedGroup = opts.group;
    location.hash = "#" + tab;
    document.querySelectorAll(".nav-item, .mnav-item").forEach(b => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    render();
    refreshCurrent(true);
  }

  document.addEventListener("compositionstart", () => { state.composing = true; });
  document.addEventListener("compositionend", () => {
    state.composing = false;
    if (document.activeElement?.matches(".search-input")) render();
  });

  function render() {
    if (state.composing) return;
    const root = document.getElementById("viewRoot");
    const focus = document.activeElement;
    const search = focus?.matches("#viewRoot input.search-input") ? [focus.id, focus.selectionStart, focus.selectionEnd] : null;
    const scroll = [...root.querySelectorAll(".req-list,.log-box")].map(e => [e.className,e.scrollTop]);
    if (Object.hasOwn(views,state.tab)) views[state.tab](root);
    for (const [name, y] of scroll) {
      const el = root.getElementsByClassName(name)[0];
      if (el) el.scrollTop = y;
    }
    if (search) {
      const input = document.getElementById(search[0]);
      input?.focus({preventScroll:true});
      input?.setSelectionRange(search[1],search[2]);
    }
    if (state.overview?.version) {
      document.getElementById("sidebarVersion").textContent = "Mihomo " + state.overview.version;
    }
  }

  async function refreshCurrent(force = false) {
    try {
      if (state.tab === "dashboard") {
        if (force || !state.overview?.counts) {
          state.overview = await api("/overview");
        } else {
          const tel = await api("/telemetry");
          state.overview.telemetry = tel;
          state.overview.counts.connections = tel.connections;
          state.overview.counts.recent_requests = tel.recent_requests;
        }
      } else if (state.tab === "proxies") {
        if (force || !state.proxies) state.proxies = await api("/proxies");
      } else if (state.tab === "requests") {
        state.connections = await api("/connections");
      } else if (state.tab === "profiles") {
        if (force || !state.profiles) state.profiles = await api("/profiles");
      } else if (state.tab === "tools") {
        if (state.toolTab === "rules" && (force || !state.rules)) {
          state.rules = (await api("/rules")).rules || [];
        } else if (state.toolTab === "logs") {
          state.logs = (await api("/logs")).logs || [];
        }
      }
      render();
    } catch (e) {
      if (force) {
        toast(e.message,true);
        const root = document.getElementById("viewRoot");
        if (!root.querySelector("button")) {
          root.innerHTML = `<div class="card">${esc(e.message)} <button class="pill-btn" id="retryLoad">重试</button></div>`;
          document.getElementById("retryLoad").onclick = () => refreshCurrent(true);
        }
      }
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("toggleSidebarBtn").onclick = () => {
      document.getElementById("appShell").classList.toggle("collapsed");
    };
    document.getElementById("modalBackdrop").onclick = e => {
      if (e.target.id === "modalBackdrop") closeModal();
    };
    document.querySelectorAll(".nav-item, .mnav-item").forEach(btn => {
      btn.onclick = () => setTab(btn.dataset.tab);
    });
    window.addEventListener("hashchange", () => {
      const t = location.hash.slice(1) || "dashboard";
      if (t !== state.tab && views[t]) setTab(t);
    });
    setTab(state.tab);
    setInterval(() => {
      if (document.hidden || document.activeElement?.matches("input, textarea")) return;
      if (state.tab === "dashboard" || state.tab === "requests" || (state.tab === "tools" && state.toolTab === "logs")) {
        refreshCurrent(false);
      }
    }, 2000);
    setInterval(() => {
      if (!document.hidden && state.tab === "dashboard") refreshCurrent(true);
    }, 12000);
  });

  return { state, esc, fmtBytes, fmtSpeedParts, fmtDuration, fmtAgo, toast, api, openModal, closeModal, registerView, setTab, render, refreshCurrent };
})();
