/* 수원성교회 청년공동체 (2027 UBUNTU) — CSS Design Awards Editorial Router & Controls */

const VIEW_TITLES = {
  dashboard: "대시보드",
  calendar: "통합 일정",
  "my-ministry": "나의 사역",
  sermons: "설교 일정",
  assignments: "사역 분장 · 예배위원",
  cuesheets: "예배 큐시트 · 공유자료",
  ads: "광고관리",
  office: "공동 행정실",
  reports: "주간보고",
  education: "양육 과정",
  projects: "행사 및 프로젝트",
  "staff-events": "교역자 일정",
  announcements: "공지사항",
  documents: "자료실",
  assistant: "AI 목회 비서",
  search: "통합 검색",
  admin: "설정 · 권한 관리",
};

function mountStaticIcons() {
  const sSlot = document.getElementById("search-icon-slot");
  if (sSlot && window.Icons) sSlot.innerHTML = Icons.search();
  const bSlot = document.getElementById("bell-icon-slot");
  if (bSlot && window.Icons) bSlot.innerHTML = Icons.bell();
}

function setDrawerOpen(open) {
  const drawer = document.getElementById("sidebar");
  const backdrop = document.getElementById("cssda-drawer-backdrop");
  if (drawer) drawer.classList.toggle("open", open);
  if (backdrop) backdrop.classList.toggle("hidden", !open);
}

window.showAuthScreen = async function () {
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("auth-screen").classList.remove("hidden");
  try {
    const demo = await api("/api/auth/demo-accounts");
    const box = document.getElementById("demo-accounts-box");
    const list = document.getElementById("demo-accounts-list");
    if (demo.demo_enabled && demo.accounts.length) {
      box.classList.remove("hidden");
      list.innerHTML = demo.accounts.map((a) => `
        <button type="button" class="demo-btn" data-email="${esc(a.email)}">
          <span class="demo-sq-avatar">${esc((a.name || "?").slice(0, 1))}</span>
          <div class="demo-btn-copy">
            <strong>${esc(a.name)} ${esc(a.title)}</strong>
            <span>${esc(a.role_label)}</span>
          </div>
          <span class="demo-btn-arrow">→</span>
        </button>`).join("");
      list.querySelectorAll(".demo-btn").forEach((btn) => {
        btn.onclick = () => {
          document.getElementById("login-email").value = btn.dataset.email;
          document.getElementById("login-password").value = "suwon2026!";
          document.getElementById("login-form").requestSubmit();
        };
      });
    }
  } catch (_) {}
};

window.loadNotifications = async function () {
  try {
    const res = await api("/api/notifications");
    const badge = document.getElementById("notif-badge");
    if (badge) badge.classList.toggle("hidden", !(res.unread_count > 0));
    const panel = document.getElementById("notif-panel");
    panel.innerHTML = `
      <div style="padding:12px 14px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;background:#E2DED1;">
        <strong style="font-size:12px;letter-spacing:0.08em;">NOTIFICATIONS (${res.unread_count})</strong>
        <button class="btn btn-xs btn-ghost" id="btn-read-all-notifs">모두 읽음</button>
      </div>
      ${(res.notifications || []).map((n) => `
        <div class="notif-item ${n.is_read ? "" : "unread"}" data-nid="${n.id}" data-link="${esc(n.link_hash)}">
          <div><strong>${esc(n.title)}</strong></div>
          <div style="color:var(--text-secondary);margin-top:2px;">${esc(n.body)}</div>
          <div style="font-size:11px;color:var(--muted);margin-top:3px;">${esc(n.created_at.slice(0, 16))}</div>
        </div>`).join("") || `<div class="empty-state">새로운 알림이 없습니다.</div>`}`;
    const readAll = panel.querySelector("#btn-read-all-notifs");
    if (readAll) {
      readAll.onclick = async (e) => {
        e.stopPropagation();
        await api("/api/notifications/read-all", { method: "POST" });
        window.loadNotifications();
      };
    }
    panel.querySelectorAll(".notif-item").forEach((el) => {
      el.onclick = async () => {
        await api(`/api/notifications/${el.dataset.nid}/read`, { method: "POST" });
        panel.classList.add("hidden");
        location.hash = el.dataset.link || "#dashboard";
        window.loadNotifications();
      };
    });
  } catch (_) {}
};

window.renderCurrentView = async function (silent = false) {
  if (!window.AppState.user) return;
  const rawHash = (location.hash || "#dashboard").replace(/^#/, "");
  const viewName = rawHash.split("?")[0] || "dashboard";
  window.AppState.currentView = viewName;

  const titleEl = document.getElementById("topbar-view-title");
  if (titleEl) titleEl.textContent = VIEW_TITLES[viewName] || "수원성교회 청년공동체";

  document.querySelectorAll(".cssda-drawer .nav-item, .header-center .top-nav-link").forEach((a) => {
    a.classList.toggle("active", a.dataset.view === viewName);
  });
  setDrawerOpen(false);

  const main = document.getElementById("main-content");
  if (!silent) main.innerHTML = `<div class="loading-box">LOADING...</div>`;

  const handler = window.Views[viewName] || window.Views.dashboard;
  try {
    await handler(main);
    if (!silent) window.scrollTo({ top: 0, behavior: "instant" });
  } catch (err) {
    main.innerHTML = `<div class="alert alert-danger">화면을 불러오는 중 오류가 발생했습니다: ${esc(err.message)}</div>`;
  }
};

function resetViewStates() {
  if (window.ReportState) window.ReportState.selectedId = null;
  if (window.CueState) window.CueState.selectedId = null;
  if (window.AiState) window.AiState.latestResult = null;
}

async function initAuthenticatedApp() {
  const meta = await api("/api/meta");
  resetViewStates();
  window.AppState.meta = meta;
  window.AppState.user = meta.user;

  document.getElementById("auth-screen").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");

  const shortTitle = (meta.user.title || "").split("(")[0].trim();
  document.getElementById("topbar-user-avatar").innerHTML = `<span class="cssda-user-sq">${esc((meta.user.name || "?").slice(0, 1))}</span>`;
  document.getElementById("topbar-user-name").textContent = `${meta.user.name} ${shortTitle}`;
  document.getElementById("dd-user-full").textContent = `${meta.user.name} ${meta.user.title}`;
  document.getElementById("dd-user-role").textContent = `${meta.user.role_label} · ${meta.user.department_name || ""}`;

  const isAdmin = ["system_admin", "lead_pastor"].includes(meta.user.role);
  document.querySelectorAll(".admin-only").forEach((el) => el.classList.toggle("hidden", !isAdmin));
  const demoMini = document.getElementById("demo-badge-mini");
  if (demoMini && meta.church_profile && meta.church_profile.demo_mode_banner) {
    demoMini.classList.remove("hidden");
  }

  mountStaticIcons();
  connectSSE();
  window.loadNotifications();
  window.renderCurrentView();
}

document.addEventListener("DOMContentLoaded", async () => {
  mountStaticIcons();

  document.querySelectorAll(".auth-tab").forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll(".auth-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const target = tab.dataset.authTab;
      document.getElementById("login-form").classList.toggle("hidden", target !== "login");
      document.getElementById("invite-form").classList.toggle("hidden", target !== "invite");
    };
  });

  document.getElementById("login-form").onsubmit = async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("login-error");
    errBox.classList.add("hidden");
    try {
      await api("/api/auth/login", {
        method: "POST",
        body: {
          email: document.getElementById("login-email").value,
          password: document.getElementById("login-password").value,
        },
      });
      await initAuthenticatedApp();
      toast("수원성교회 청년공동체 워크스페이스에 로그인되었습니다.", "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    }
  };

  document.getElementById("invite-form").onsubmit = async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("invite-error");
    errBox.classList.add("hidden");
    try {
      await api("/api/auth/accept-invite", {
        method: "POST",
        body: {
          token: document.getElementById("inv-token").value,
          name: document.getElementById("inv-name").value,
          password: document.getElementById("inv-password").value,
        },
      });
      await initAuthenticatedApp();
      toast("초대 가입이 완료되었습니다.", "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    }
  };

  document.getElementById("btn-logout").onclick = async () => {
    await api("/api/auth/logout", { method: "POST" });
    if (window.AppState.sse) window.AppState.sse.close();
    resetViewStates();
    window.AppState.user = null;
    document.getElementById("user-dropdown").classList.add("hidden");
    window.showAuthScreen();
  };

  // CSSDA Hamburger Drawer Controls
  document.getElementById("btn-cssda-menu").onclick = () => {
    const isOpen = document.getElementById("sidebar").classList.contains("open");
    setDrawerOpen(!isOpen);
  };
  document.getElementById("btn-drawer-close").onclick = () => setDrawerOpen(false);
  document.getElementById("cssda-drawer-backdrop").onclick = () => setDrawerOpen(false);

  // CSSDA Search Bar Toggle + Cmd+K
  const searchBar = document.getElementById("cssda-search-bar");
  const searchInp = document.getElementById("global-search-input");
  const toggleSearch = (forceOpen = null) => {
    const open = forceOpen !== null ? forceOpen : searchBar.classList.contains("hidden");
    searchBar.classList.toggle("hidden", !open);
    if (open && searchInp) searchInp.focus();
  };
  document.getElementById("btn-search-toggle").onclick = (e) => { e.stopPropagation(); toggleSearch(); };
  document.getElementById("btn-search-close").onclick = () => toggleSearch(false);

  document.getElementById("global-search-form").onsubmit = (e) => {
    e.preventDefault();
    window.SearchState.query = searchInp.value.trim();
    toggleSearch(false);
    location.hash = "#search";
    window.renderCurrentView();
  };

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      toggleSearch(true);
    } else if (e.key === "Escape") {
      toggleSearch(false);
      setDrawerOpen(false);
    }
  });

  document.getElementById("btn-notif").onclick = (e) => {
    e.stopPropagation();
    document.getElementById("user-dropdown").classList.add("hidden");
    document.getElementById("notif-panel").classList.toggle("hidden");
  };
  document.getElementById("btn-user-menu").onclick = (e) => {
    e.stopPropagation();
    document.getElementById("notif-panel").classList.add("hidden");
    document.getElementById("user-dropdown").classList.toggle("hidden");
  };
  document.addEventListener("click", () => {
    document.getElementById("notif-panel").classList.add("hidden");
    document.getElementById("user-dropdown").classList.add("hidden");
  });

  document.getElementById("btn-scroll-top").onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
  document.getElementById("mobile-more-btn").onclick = () => setDrawerOpen(true);
  document.getElementById("mobile-quick-btn").onclick = () => {
    openModal("빠른 등록", `
      <div style="display:grid;gap:10px;">
        <button class="btn btn-primary btn-block" onclick="closeModal();openEventModal()">+ 새 사역 일정 등록</button>
        <button class="btn btn-green btn-block" onclick="closeModal();location.hash='#assistant'">카카오톡 공지 AI 분석</button>
        <button class="btn btn-outline btn-block" onclick="closeModal();window.OfficeState.tab='vehicles';location.hash='#office'">차량 사용 캘린더 예약</button>
      </div>`);
  };

  document.getElementById("modal-close").onclick = closeModal;
  document.getElementById("modal-backdrop").onclick = (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  };

  window.addEventListener("hashchange", () => window.renderCurrentView());

  try {
    await initAuthenticatedApp();
  } catch (_) {
    window.showAuthScreen();
  }
});
