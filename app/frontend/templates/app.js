(function () {
  "use strict";

  const API = {
    dashboard: "/api/v1/dashboard/summary",
    order: (id) => `/api/v1/orders/${id}`,
    orderStatus: (id) => `/api/v1/orders/${id}/status`,
    callOutcome: (id) => `/api/v1/orders/${id}/call-outcome`,
    resetDemo: "/api/v1/orders/reset-demo",
    webhookStore: (platform) =>
      `/api/webhooks/store?platform=${encodeURIComponent(platform)}`,
    webhookCsv: "/api/webhooks/store/csv",
    whatsappIn: "/api/whatsapp/incoming",
    sweepAnti: "/api/v1/workers/run-anti-ghosting",
    sweepFallback: "/api/v1/workers/run-fallback-escalation",
  };

  const EGYPT_PHONE_RE = /^01[0125][0-9]{8}$/;
  const state = {
    orders: [],
    selectedOrderId: null,
    selectedOrderPhone: null,
    selectedOrderStoreId: null,
    filter: "",
    dashboardLoading: false,
  };

  const $ = (id) => document.getElementById(id);
  const escapeHtml = (str) =>
    str
      ? String(str).replace(
          /[&<>"']/g,
          (ch) =>
            ({
              "&": "&amp;",
              "<": "&lt;",
              ">": "&gt;",
              '"': "&quot;",
              "'": "&#39;",
            })[ch],
        )
      : "";
  const icon = (name, cls = "") =>
    `<svg class="icon ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

  async function safeFetch(url, options = {}) {
    const opts = {
      ...options,
      headers: {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
      },
    };
    try {
      const res = await fetch(url, opts);
      let data = null;
      if (res.headers.get("content-type")?.includes("application/json")) {
        try {
          data = await res.json();
        } catch {}
      }
      if (!res.ok)
        throw new Error(data?.message || data?.detail || `HTTP ${res.status}`);
      return data;
    } catch (err) {
      if (err.name === "TypeError") throw new Error("تعذر الاتصال بالخادم");
      throw err;
    }
  }

  function showToast(message, type = "info") {
    const container = $("toastContainer");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.innerHTML = `
      ${icon(type === "success" ? "check-circle" : type === "error" ? "alert-circle" : "info", "toast-icon")}
      <div style="flex:1;">${escapeHtml(message)}</div>
      <button class="btn btn-icon" style="width:22px;height:22px;padding:0;border:none;background:transparent;" onclick="this.parentElement.remove()">${icon("x", "icon-sm")}</button>
    `;
    container.appendChild(el);
    setTimeout(() => el.remove(), 5000);
  }

  function withLoading(btn, fn) {
    return async (...args) => {
      if (!btn || btn.classList.contains("loading")) return;
      btn.classList.add("loading");
      btn.disabled = true;
      const originalHTML = btn.innerHTML;
      btn.innerHTML = `<span class="spinner"></span>`;
      try {
        return await fn(...args);
      } finally {
        btn.classList.remove("loading");
        btn.disabled = false;
        btn.innerHTML = originalHTML;
      }
    };
  }

  // ============================================================
  // THEME LOGIC (FIXED)
  // ============================================================
  function initTheme() {
    const saved = localStorage.getItem("theme");
    if (saved === "light") {
      document.documentElement.classList.add("light");
      if ($("themeIcon")) $("themeIcon").setAttribute("href", "#i-sun");
    } else {
      document.documentElement.classList.remove("light");
      if ($("themeIcon")) $("themeIcon").setAttribute("href", "#i-moon");
    }
  }

  function toggleTheme() {
    const isLight = document.documentElement.classList.toggle("light");
    localStorage.setItem("theme", isLight ? "light" : "dark");
    if ($("themeIcon"))
      $("themeIcon").setAttribute("href", isLight ? "#i-sun" : "#i-moon");
  }

  // ============================================================
  // RENDERING
  // ============================================================
  function renderKPIs(metrics) {
    if (!metrics) return;
    $("kpiTotalOrders").textContent = metrics.total_orders ?? 0;
    $("kpiPipelineValue").textContent =
      `${metrics.total_pipeline_value ?? 0} ج.م سلات نشطة`;
    $("kpiConfirmRate").textContent =
      `${metrics.confirmation_rate_percent ?? 0}%`;
    $("kpiConfirmedRev").textContent =
      `${metrics.confirmed_revenue ?? 0} ج.م مبيعات`;
    $("kpiUpsellCount").textContent = metrics.upsell_orders_count ?? 0;
    $("kpiManualCount").textContent =
      metrics.status_breakdown?.MANUAL_CALL || 0;

    const rb = metrics.risk_breakdown || {};
    $("riskHighCount").textContent = rb.HIGH ?? 0;
    $("riskMediumCount").textContent = rb.MEDIUM ?? 0;
    $("riskLowCount").textContent = rb.LOW ?? 0;
    $("riskAvgScore").textContent = metrics.avg_risk_score ?? 0;
  }

  function riskBadgeHtml(order) {
    if (!order.risk_level) return '<span class="risk-badge risk-NONE">—</span>';
    return `<span class="risk-badge risk-${escapeHtml(order.risk_level)}">${escapeHtml(order.risk_level)} · ${escapeHtml(order.risk_score)}</span>`;
  }

  function renderOrdersTable() {
    const tbody = $("ordersTableBody");
    if (!tbody) return;

    let filtered = state.orders;
    if (state.filter.startsWith("risk:")) {
      filtered = filtered.filter((o) => o.risk_level === state.filter.slice(5));
    } else if (state.filter) {
      filtered = filtered.filter((o) => o.status === state.filter);
    }

    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:30px;color:var(--text-muted);">لا توجد طلبات مطابقة</td></tr>`;
      return;
    }

    tbody.innerHTML = filtered
      .map((o) => {
        const selected = o.id === state.selectedOrderId ? "selected" : "";
        return `
        <tr data-order-id="${o.id}" data-phone="${escapeHtml(o.customer_phone)}" data-store-id="${escapeHtml(o.store_order_id)}" class="${selected}">
          <td class="mono">#${o.id}</td>
          <td class="mono" style="color:var(--accent-cyan); font-weight:600;">${escapeHtml(o.store_order_id)}</td>
          <td><strong>${escapeHtml(o.customer_name)}</strong><br><span class="mono" style="color:var(--text-muted);font-size:0.72rem;">${escapeHtml(o.customer_phone)}</span></td>
          <td>${escapeHtml(o.products_summary)}</td>
          <td class="mono" style="font-weight:700; color:var(--accent-cyan);">${escapeHtml(o.total_amount)} EGP</td>
          <td><span class="chip" style="cursor:default;">${escapeHtml(o.platform)}</span></td>
          <td>${riskBadgeHtml(o)}</td>
          <td><span class="status-badge st-${escapeHtml(o.status)}">${escapeHtml(o.status)}</span></td>
          <td>
            <select onchange="window.handleStatusChange(this, ${o.id})" style="padding:6px;font-size:0.72rem;border-radius:6px; width:auto; min-width:130px;">
              <option value="">تغيير الحالة...</option>
              <option value="CONFIRMED">CONFIRMED</option>
              <option value="MANUAL_CALL">MANUAL_CALL</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
          </td>
        </tr>
      `;
      })
      .join("");
  }

  window.handleStatusChange = async (select, orderId) => {
    if (!select.value) return;
    try {
      await safeFetch(API.orderStatus(orderId), {
        method: "PATCH",
        body: JSON.stringify({ status: select.value }),
      });
      showToast(`تم تحديث الطلب #${orderId}`, "success");
      await loadDashboard();
    } catch (err) {
      showToast(err.message, "error");
      select.value = "";
    }
  };

  // ============================================================
  // DATA LOADING
  // ============================================================
  async function loadDashboard() {
    if (state.dashboardLoading) return;
    state.dashboardLoading = true;
    try {
      const data = await safeFetch(API.dashboard);
      if (!data) return;

      if (data.openwa_profile) {
        $("engineBadge").textContent =
          `OpenWA · ${data.openwa_profile.engine || "Running"}`;
      }

      renderKPIs(data.metrics);
      state.orders = data.orders || [];
      renderOrdersTable();

      if (!state.selectedOrderId && state.orders.length) {
        selectOrder(
          state.orders[0].id,
          state.orders[0].customer_phone,
          state.orders[0].store_order_id,
        );
      }
    } catch (err) {
      showToast(`خطأ: ${err.message}`, "error");
    } finally {
      state.dashboardLoading = false;
    }
  }

  // ============================================================
  // ACTIONS
  // ============================================================
  async function selectOrder(id, phone, storeId) {
    state.selectedOrderId = id;
    state.selectedOrderPhone = phone;
    state.selectedOrderStoreId = storeId;
    $("activeOrderBadge").textContent = `الطلب: ${storeId}`;
    renderOrdersTable();

    const box = $("chatHistoryBox");
    box.innerHTML = `<div style="display:flex;justify-content:center;padding:30px;"><div class="spinner"></div></div>`;

    try {
      const data = await safeFetch(API.order(id));
      if (!data) return;

      box.innerHTML = (data.chat_history || [])
        .map(
          (m) => `
        <div class="bubble ${m.sender_type === "user" ? "bubble-user" : "bubble-bot"}">
          <div class="bubble-meta">${icon(m.sender_type === "user" ? "user" : "bot")} ${escapeHtml(m.sender_type === "user" ? "العميل" : "الذكاء الاصطناعي")}</div>
          <div>${escapeHtml(m.message_text)}</div>
        </div>
      `,
        )
        .join("");
      box.scrollTop = box.scrollHeight;
    } catch (err) {
      showToast("تعذر تحميل المحادثة", "error");
    }
  }

  async function sendSimulatedCustomerTurn() {
    if (!state.selectedOrderPhone) return showToast("اختر طلباً", "warn");
    const input = $("chatInput");
    const text = input.value.trim() || "أكد الأوردر";
    if (!text) return;
    input.value = "";

    // Optimistic UI
    const box = $("chatHistoryBox");
    box.innerHTML += `
      <div class="bubble bubble-user">
        <div class="bubble-meta">${icon("user")} العميل</div>
        <div>${escapeHtml(text)}</div>
      </div>
    `;
    box.scrollTop = box.scrollHeight;

    try {
      await safeFetch(API.whatsappIn, {
        method: "POST",
        body: JSON.stringify({
          event: "message.received",
          data: {
            id: `sim-${Date.now()}`,
            chatId: `${state.selectedOrderPhone}@c.us`,
            body: text,
            type: "chat",
            fromMe: false,
          },
        }),
      });
      await loadDashboard(); // Reload to get AI response
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ============================================================
  // INITIALIZATION
  // ============================================================
  function bindAll() {
    $("btnSweep6h")?.addEventListener(
      "click",
      withLoading($("btnSweep6h"), () =>
        fetch(`${API.sweepAnti}?simulate_hours=0`, { method: "POST" }).then(
          () => loadDashboard(),
        ),
      ),
    );
    $("btnSim6h")?.addEventListener(
      "click",
      withLoading($("btnSim6h"), () =>
        fetch(`${API.sweepAnti}?simulate_hours=7`, { method: "POST" }).then(
          () => loadDashboard(),
        ),
      ),
    );
    $("btnSweep24h")?.addEventListener(
      "click",
      withLoading($("btnSweep24h"), () =>
        fetch(`${API.sweepFallback}?simulate_hours=0`, { method: "POST" }).then(
          () => loadDashboard(),
        ),
      ),
    );
    $("btnSim24h")?.addEventListener(
      "click",
      withLoading($("btnSim24h"), () =>
        fetch(`${API.sweepFallback}?simulate_hours=25`, {
          method: "POST",
        }).then(() => loadDashboard()),
      ),
    );

    $("btnReset")?.addEventListener(
      "click",
      withLoading($("btnReset"), async () => {
        if (!confirm("سيتم مسح جميع الطلبات التجريبية. هل أنت متأكد؟")) return;
        await fetch(API.resetDemo, { method: "POST" });
        state.selectedOrderId = null;
        $("chatHistoryBox").innerHTML =
          `<div class="empty-state">تم تصفير التجارب</div>`;
        loadDashboard();
      }),
    );

    $("btnTheme")?.addEventListener("click", toggleTheme);

    $("btnSendText")?.addEventListener("click", sendSimulatedCustomerTurn);
    $("chatInput")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendSimulatedCustomerTurn();
      }
    });

    // Quick prompts
    document.querySelectorAll(".chip-prompt").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("chatInput").value = chip.dataset.prompt || "";
        sendSimulatedCustomerTurn();
      });
    });

    $("ordersTableBody")?.addEventListener("click", (e) => {
      const row = e.target.closest("tr[data-order-id]");
      if (row && !e.target.closest("select")) {
        selectOrder(
          row.dataset.orderId,
          row.dataset.phone,
          row.dataset.storeId,
        );
      }
    });

    $("filterChips")?.addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip || chip.classList.contains("chip-prompt")) return;
      state.filter = chip.dataset.filter || "";
      document
        .querySelectorAll("#filterChips .chip")
        .forEach((c) => c.classList.toggle("active", c === chip));
      renderOrdersTable();
    });
  }

  function init() {
    initTheme();
    bindAll();
    loadDashboard();
  }

  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();
