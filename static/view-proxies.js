/* Proxies view — FlClash pill group tabs + multi-column node grid */
(() => {
  const M = window.MihomoWeb;
  const { state, esc, api, toast, render } = M;

  const pending = new Map();
  const queue = [];
  const batches = new Set();
  const builtins = new Set(["Direct", "Reject", "RejectDrop", "Pass", "PassRule", "Compatible"]);
  let active = 0;

  function allNodes() {
    return Object.entries(state.proxies.nodes).filter(([,node]) => !builtins.has(node.type)).map(([name]) => name);
  }

  // An automatic group card represents its current exit. Test shared exits once.
  function target(name) {
    const seen = new Set();
    while (!seen.has(name)) {
      seen.add(name);
      const group = state.proxies.groups.find(g => g.name === name);
      if (!group?.current) break;
      name = group.current;
    }
    return name;
  }

  function paint(button) {
    const name = button.dataset.testNode;
    const key = target(name);
    const item = state.proxies.nodes[key] || state.proxies.groups.find(g => g.name === key);
    const busy = pending.has(key);
    const label = item?.error || delayText(item?.delay);
    if (builtins.has(item?.type)) {
      button.disabled = true;
      button.textContent = item.type === "Direct" ? "直连" : "内置策略";
      button.className = "proxy-delay builtin";
      return;
    }
    button.disabled = busy;
    button.className = "proxy-delay " + (busy ? "measuring" : delayClass(item?.delay));
    button.setAttribute("aria-label", name + (busy ? " 测速中" : " · " + label + "，点击测速"));
    button.title = busy ? "测速中" : item?.reason || "点击单独测速";
    if (busy) button.innerHTML = '<span class="node-spinner" aria-hidden="true"></span>';
    else button.textContent = label;
  }

  function updateCards(key) {
    if (state.tab !== "proxies" || !state.proxies) return;
    for (const button of document.querySelectorAll("[data-test-node]")) {
      if (target(button.dataset.testNode) === key) paint(button);
    }
  }

  async function run({name, resolve}) {
    active++;
    let delay = 0, reason = "";
    try {
      const row = await api("/proxies/delay", {method:"POST", body:{name}, timeout:15000});
      delay = row.delay || 0;
      reason = row.error || "";
    } catch (e) {
      reason = e.name === "TimeoutError" ? "超时" : e.message;
    } finally {
      const item = state.proxies?.nodes[name] || state.proxies?.groups.find(g => g.name === name);
      if (item) Object.assign(item, {delay, reason, error: reason && reason !== "超时" ? "测速失败" : ""});
      pending.delete(name);
      active--;
      resolve({delay, reason});
      updateCards(name);
      pump();
    }
  }

  function pump() {
    while (active < 5 && queue.length) run(queue.shift());
  }

  function enqueue(name) {
    if (!pending.has(name)) {
      const promise = new Promise(resolve => queue.push({name, resolve}));
      pending.set(name, promise);
      updateCards(name);
    }
    return pending.get(name);
  }

  function syncButtons() {
    if (state.tab !== "proxies") return;
    const all = batches.has(null);
    const group = document.getElementById("btnGroupDelay");
    const every = document.getElementById("btnAllDelay");
    if (group) group.disabled = all || batches.has(state.selectedGroup);
    if (every) every.disabled = all;
  }

  async function measureGroup(group) {
    const id = group?.name ?? null;
    if (batches.has(null) || batches.has(id)) return;
    const nodes = state.proxies.nodes;
    const names = group ? [...new Set(group.nodes.map(target))].filter(n => nodes[n] && !builtins.has(nodes[n].type)) : allNodes();
    if (!names.length) return toast("没有可测速的节点", true);
    batches.add(id);
    syncButtons();
    const tasks = names.map(enqueue);
    pump();
    const rows = await Promise.all(tasks);
    batches.delete(id);
    syncButtons();
    if (!pending.size && state.tab === "proxies" && state.proxySort === "delay" && !state.composing) render();
    const failed = rows.filter(r => r.reason && r.reason !== "超时");
    if (failed.length) toast(`${failed.length} 个节点测速失败 · ${failed[0].reason}`, true);
  }

  async function measureOne(name) {
    const task = enqueue(target(name));
    pump();
    const {reason} = await task;
    if (reason && reason !== "超时") toast(reason,true);
    if (!pending.size && state.tab === "proxies" && state.proxySort === "delay" && !state.composing) render();
  }

  function delayClass(ms) {
    if (ms == null) return "delay-none";
    if (ms === 0) return "delay-bad";
    if (ms < 300) return "delay-good";
    if (ms < 800) return "delay-warn";
    return "delay-bad";
  }

  function delayText(ms) {
    if (ms == null) return "未测速";
    if (ms === 0) return "超时";
    return ms + " ms";
  }

  function renderProxies(root) {
    const data = state.proxies;
    if (!data) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">代理</h1></div><div class="card">正在加载策略组与节点…</div>`;
      return;
    }
    const allGroups = data.groups || [];
    const groups = allGroups.filter(g => state.showHiddenGroups || !g.hidden);
    const catalog = {name:"全部节点", nodes:allNodes(), type:"catalog"};
    if (catalog.nodes.length) groups.push(catalog);
    if (!groups.length) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">代理</h1></div><div class="card">${data.stopped ? '内核已停止，请在仪表盘启动。' : '当前没有可用策略组'}</div>`;
      return;
    }
    if (!state.selectedGroup || !groups.some(g => g.name === state.selectedGroup)) {
      state.selectedGroup = groups[0].name;
    }
    const group = groups.find(g => g.name === state.selectedGroup) || groups[0];
    const groupMap = Object.fromEntries(allGroups.map(g => [g.name, g]));
    const nodesMap = data.nodes || {};
    const q = (state.proxySearch || "").trim().toLowerCase();

    let items = (group.nodes || []).map(name => {
      const subGroup = groupMap[name];
      const leaf = nodesMap[target(name)];
      let delay = leaf?.delay ?? subGroup?.delay;
      let subtitle = leaf ? leaf.type : (subGroup ? `${subGroup.type}(${subGroup.current || "—"})` : name);
      if (delay == null && subGroup && subGroup.current && nodesMap[subGroup.current]) {
        delay = nodesMap[subGroup.current].delay;
      }
      return { name, subtitle, delay, isGroup: !!subGroup, selected: group.current === name };
    });

    if (q) items = items.filter(it => it.name.toLowerCase().includes(q) || it.subtitle.toLowerCase().includes(q));
    if (state.proxySort === "delay") {
      items = [...items].sort((a, b) => {
        if (a.isGroup !== b.isGroup) return a.isGroup ? -1 : 1;
        const da = (a.delay && a.delay > 0) ? a.delay : 999999;
        const db = (b.delay && b.delay > 0) ? b.delay : 999999;
        return da - db;
      });
    }

    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">代理</h1>
        <div class="header-actions proxy-actions">
          <input class="search-input" id="proxySearch" placeholder="搜索节点…" value="${esc(state.proxySearch)}" />
          <button class="pill-btn primary" id="btnGroupDelay" title="测速当前分组的节点"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M14 2 4 14h7l-1 8 10-12h-7z"/></svg>本组测速</button>
          <button class="pill-btn" id="btnAllDelay" title="测速全部分组的节点，共用节点只测一次"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M3 18a10 10 0 1 1 18 0M12 14l5-6"/><circle cx="12" cy="14" r="1.5"/></svg>全部测速</button>
          <button class="pill-btn ${state.proxySort === "delay" ? "active" : ""}" id="btnSortDelay">${state.proxySort === "delay" ? "按延迟" : "默认排序"}</button>
          <button class="pill-btn ${state.showHiddenGroups ? "active" : ""}" id="btnToggleHidden" title="显示底层自动组">${state.showHiddenGroups ? "含自动组" : "精简视图"}</button>
        </div>
      </div>

      <div class="group-tabs">
        ${groups.map(g => `
          <button class="pill-btn ${g.name === group.name ? "active" : ""}" data-group="${esc(g.name)}">${esc(g.name)}</button>
        `).join("")}
      </div>

      ${!items.length ? '<p class="card-sub">没有匹配的节点，请更换搜索词。</p>' : ""}
      <div class="proxy-grid">
        ${items.map(it => `
          <div class="proxy-card ${it.selected ? "selected" : ""}" data-select-node="${esc(it.name)}">
            ${it.selected ? '<span class="proxy-check">✓</span>' : ""}
            <div class="proxy-name" title="${esc(it.name)}">${esc(it.name)}</div>
            <div class="proxy-meta">
              <div class="proxy-type" title="${esc(it.subtitle)}">${esc(it.subtitle)}</div>
              <button class="proxy-delay" data-test-node="${esc(it.name)}"></button>
            </div>
          </div>
        `).join("")}
      </div>
    `;

    const search = document.getElementById("proxySearch");
    search.oninput = e => { state.proxySearch = e.target.value; render(); };

    document.querySelectorAll("[data-group]").forEach(btn => {
      btn.onclick = () => { state.selectedGroup = btn.dataset.group; state.proxySearch = ""; render(); };
    });

    document.getElementById("btnSortDelay").onclick = () => {
      state.proxySort = state.proxySort === "delay" ? "default" : "delay";
      render();
    };
    document.getElementById("btnToggleHidden").onclick = () => {
      state.showHiddenGroups = !state.showHiddenGroups;
      render();
    };

    const groupButton = document.getElementById("btnGroupDelay");
    groupButton.hidden = group === catalog;
    groupButton.onclick = () => measureGroup(group);

    document.getElementById("btnAllDelay").onclick = () => measureGroup(null);
    syncButtons();

    document.querySelectorAll("[data-select-node]").forEach(card => {
      card.onclick = async e => {
        if (e.target.closest("[data-test-node]")) return;
        const node = card.dataset.selectNode;
        if (group === catalog) return measureOne(node);
        if (group.type !== "Selector") return toast("自动组不支持手动固定节点，请在上层可见组切换", true);
        try {
          await api("/proxies/select", { method: "PUT", body: { group: group.name, node } });
          state.proxies = await api("/proxies");
          render();
          toast(`${group.name} → ${node}`);
        } catch (err) { toast(err.message, true); }
      };
    });

    document.querySelectorAll("[data-test-node]").forEach(el => {
      paint(el);
      el.onclick = e => {
        e.stopPropagation();
        measureOne(el.dataset.testNode);
      };
    });
  }

  M.registerView("proxies", renderProxies);
})();
