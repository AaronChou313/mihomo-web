/* Profiles & Tools views */
(() => {
  const M = window.MihomoWeb;
  const { state, esc, fmtBytes, fmtAgo, api, toast, openModal, closeModal, render, refreshCurrent } = M;

  function openProfileModal(existing = null) {
    openModal(`
      <h2 style="font-size:18px;margin-bottom:16px">${existing ? "编辑配置" : "导入订阅 / 配置"}</h2>
      <div class="form-field"><label>名称</label><input id="pfName" value="${esc(existing?.name || "")}" placeholder="例如：My subscription" /></div>
      <div class="form-field"><label>订阅地址（可选）</label><input id="pfUrl" value="${esc(existing?.url || "")}" placeholder="https://example.org/profile.yaml" /></div>
      <div class="form-field"><label>YAML 内容（留空则自动拉取上方订阅）</label><textarea id="pfText" rows="7" placeholder="粘贴标准 Clash / Mihomo YAML…"></textarea></div>
      <div style="display:flex;justify-content:flex-end;gap:8px">
        <button class="pill-btn" id="pfCancel">取消</button>
        <button class="pill-btn primary" id="pfSave">保存</button>
      </div>
    `);
    document.getElementById("pfCancel").onclick = closeModal;
    document.getElementById("pfSave").onclick = async () => {
      const body = {
        name: document.getElementById("pfName").value.trim(),
        url: document.getElementById("pfUrl").value.trim(),
        text: document.getElementById("pfText").value.trim() || null,
      };
      const save = document.getElementById("pfSave");
      save.disabled = true;
      try {
        toast("正在校验并保存配置…");
        if (existing) {
          await api(`/profiles/${encodeURIComponent(existing.id)}`, { method: "PUT", body });
        } else {
          await api("/profiles", { method: "POST", body });
        }
        closeModal();
        state.profiles = await api("/profiles");
        render();
        toast("配置已保存");
      } catch (e) { toast(e.message, true); }
      finally { save.disabled = false; }
    };
  }

  function renderProfiles(root) {
    const data = state.profiles;
    if (!data) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">配置</h1></div><div class="card">正在加载配置列表…</div>`;
      return;
    }
    if (data.external) {
      root.innerHTML = `<div class="page-header"><h1 class="page-title">外部订阅</h1></div>
        <p class="card-sub">由原服务管理。这里显示内核报告的代理提供方，更新订阅请使用原服务。</p>
        <div class="profile-grid">${data.providers.map(p => `<section class="card profile-card"><strong>${esc(p.name)}</strong>
        <div class="card-sub">${p.count} 个节点 · ${esc(p.updated || "无更新时间")}</div></section>`).join("") || "暂无提供方"}</div>`;
      return;
    }
    const items = data.items || [];
    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">配置</h1>
        <div class="header-actions">
          <button class="icon-btn" id="btnRefreshAll" title="更新全部远程订阅">↻</button>
          <button class="icon-btn primary" style="background:var(--accent);color:#fff" id="btnAddProfile" title="添加配置">＋</button>
        </div>
      </div>

      <div class="profile-grid">
        ${items.map(p => {
          const u = p.usage || {};
          const used = (u.upload || 0) + (u.download || 0);
          const quotaText = u.total ? `${fmtBytes(used)} / ${fmtBytes(u.total)}` : (p.remote ? "远程订阅" : "本地文件");
          const expText = u.expire ? new Date(u.expire * 1000).toISOString().slice(0, 10) : "";
          return `<section class="card profile-card ${p.active ? "active" : ""}" data-activate="${esc(p.id)}">
            <div>
              <div class="card-head" style="margin-bottom:6px">
                <strong style="font-size:15px">${esc(p.name)}</strong>
                <div style="display:flex;align-items:center;gap:6px">
                  ${expText ? `<span class="mini-tag" style="background:var(--accent-soft);color:var(--accent)">${expText}</span>` : ""}
                  <span class="card-sub">${fmtAgo(p.updated)}</span>
                  ${p.active ? '<span class="proxy-check" style="position:static">✓</span>' : ""}
                </div>
              </div>
              <div class="card-sub">${quotaText} · ${p.counts?.groups || 0} 组 / ${p.counts?.proxies || 0} 节点 / ${p.counts?.rules || 0} 规则</div>
            </div>
            <div class="profile-actions">
              ${p.remote ? `<button class="pill-btn" data-act="refresh" data-id="${esc(p.id)}">更新</button>` : ""}
              <button class="pill-btn" data-act="edit" data-id="${esc(p.id)}">编辑</button>
              <a class="pill-btn" href="/api/profiles/${encodeURIComponent(p.id)}/download" download>导出</a>
              ${!p.active ? `<button class="pill-btn danger" data-act="del" data-id="${esc(p.id)}">删除</button>` : ""}
            </div>
          </section>`;
        }).join("")}
      </div>
    `;

    document.getElementById("btnAddProfile").onclick = () => openProfileModal(null);
    document.getElementById("btnRefreshAll").onclick = async () => {
      toast("正在批量刷新远程订阅…");
      try {
        const batch = await api("/profiles/refresh-all", { method: "POST" });
        state.profiles = await api("/profiles");
        render();
        const failed = batch.results.filter(r => !r.ok).length; toast(failed ? `有 ${failed} 个订阅刷新失败` : "全部远程订阅已刷新", !!failed);
      } catch (e) { toast(e.message, true); }
    };

    document.querySelectorAll("[data-activate]").forEach(card => {
      card.onclick = async e => {
        if (e.target.closest("button,a")) return;
        const id = card.dataset.activate;
        if (items.find(x => x.id === id)?.active) return;
        toast("正在切换配置…");
        try {
          await api(`/profiles/${encodeURIComponent(id)}/activate`, { method: "POST" });
          state.profiles = await api("/profiles");
          state.overview = null;
          state.proxies = null;
          render();
          toast("配置已切换并生效");
        } catch (err) { toast(err.message, true); }
      };
    });

    document.querySelectorAll("[data-act]").forEach(btn => {
      btn.onclick = async e => {
        e.stopPropagation();
        const { act, id } = btn.dataset;
        const prof = items.find(x => x.id === id);
        try {
          if (act === "refresh") {
            toast("正在刷新订阅…");
            await api(`/profiles/${encodeURIComponent(id)}/refresh`, { method: "POST" });
            state.profiles = await api("/profiles");
            render();
            toast("订阅已刷新");
          } else if (act === "edit") {
            const full = await api(`/profiles/${encodeURIComponent(id)}`);
            openProfileModal(full);
            if (!full.remote) document.getElementById("pfText").value = full.source;
          } else if (act === "del") {
            await api(`/profiles/${encodeURIComponent(id)}`, { method: "DELETE" });
            state.profiles = await api("/profiles");
            render();
            toast("已删除配置");
          }
        } catch (err) { toast(err.message, true); }
      };
    });
  }

  function renderTools(root) {
    const q = (state.ruleSearch || "").trim().toLowerCase();
    const rules = (state.rules || []).filter(r =>
      !q || (r.payload || "").toLowerCase().includes(q) || (r.proxy || "").toLowerCase().includes(q) || (r.type || "").toLowerCase().includes(q)
    );

    root.innerHTML = `
      <div class="page-header">
        <h1 class="page-title">工具</h1>
        <div class="header-actions">
          <button class="pill-btn" id="btnRestartKernel">重启内核</button>
          <button class="pill-btn danger" id="btnFlushConn">清理全部连接</button>
        </div>
      </div>

      <div class="group-tabs">
        <button class="pill-btn ${state.toolTab === "rules" ? "active" : ""}" data-tt="rules">分流规则 (${(state.rules || []).length})</button>
        <button class="pill-btn ${state.toolTab === "logs" ? "active" : ""}" data-tt="logs">实时日志 (${(state.logs || []).length})</button>
      </div>

      ${state.toolTab === "rules" ? `
        <section class="card">
          <div class="card-head">
            <span class="card-label">当前生效规则</span>
            <input class="search-input" id="ruleSearch" placeholder="搜索域名 / 策略…" value="${esc(state.ruleSearch)}" />
          </div>
          <div style="overflow-x:auto;max-height:calc(100vh - 280px);overflow-y:auto">
            <table class="data-table">
              <thead><tr><th>#</th><th>类型</th><th>匹配内容</th><th>目标策略</th><th>命中</th></tr></thead>
              <tbody>
                ${rules.map((r, i) => `
                  <tr>
                    <td class="card-sub">${r.index ?? i}</td>
                    <td><span class="mini-tag">${esc(r.type)}</span></td>
                    <td style="font-family:var(--mono)">${esc(r.payload || "—")}</td>
                    <td><strong>${esc(r.proxy)}</strong></td>
                    <td class="card-sub">${r.extra?.hitCount ?? 0}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </section>
      ` : `
        <section class="card">
          <div class="card-head"><span class="card-label">Mihomo 运行日志（最新 250 条）</span></div>
          <div class="log-box">
            ${(state.logs || []).slice().reverse().map(l => `
              <div><span style="color:${l.type === "error" ? "var(--bad)" : l.type === "warning" ? "var(--warn)" : "var(--accent)"}">${esc(l.type)}</span> ${esc(l.payload)}</div>
            `).join("") || '<span class="card-sub">等待新日志…</span>'}
          </div>
        </section>
      `}
    `;

    document.querySelectorAll("[data-tt]").forEach(btn => {
      btn.onclick = () => { state.toolTab = btn.dataset.tt; refreshCurrent(true); };
    });
    const rs = document.getElementById("ruleSearch");
    if (rs) rs.oninput = e => { state.ruleSearch = e.target.value; render(); };

    document.getElementById("btnRestartKernel").hidden = !!state.overview?.external;
    document.getElementById("btnRestartKernel").onclick = async () => {
      toast("正在重启 Mihomo 内核…");
      try {
        await api("/engine/restart", { method: "POST" });
        state.overview = null;
        toast("内核重启完成");
      } catch (e) { toast(e.message, true); }
    };
    document.getElementById("btnFlushConn").onclick = async () => {
      try {
        await api("/connections", { method: "DELETE" });
        toast("已清理全部连接");
      } catch (e) { toast(e.message, true); }
    };
  }

  M.registerView("profiles", renderProfiles);
  M.registerView("tools", renderTools);
})();
