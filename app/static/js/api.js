/* API 클라이언트, 실시간 SSE, 모달 및 공통 한국어 포맷 유틸리티 */
window.AppState = {
  user: null,
  meta: null,
  currentView: "dashboard",
  sse: null,
  refreshTimer: null,
};

function esc(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(message, type = "info") {
  const box = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => { el.remove(); }, 4200);
}

async function api(path, options = {}) {
  const opts = {
    method: options.method || "GET",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    credentials: "same-origin",
  };
  if (options.body !== undefined) {
    opts.body = typeof options.body === "string" ? options.body : JSON.stringify(options.body);
  }
  const resp = await fetch(path, opts);
  const text = await resp.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch (_) { data = { raw: text }; }
  if (!resp.ok) {
    const err = new Error(data.error || `요청 실패 (${resp.status})`);
    err.status = resp.status;
    err.code = data.code || "error";
    if (resp.status === 401 && !path.startsWith("/api/auth/")) {
      window.showAuthScreen();
    }
    throw err;
  }
  return data;
}

function openModal(title, bodyHtml, onMount) {
  document.getElementById("modal-title").textContent = title;
  const body = document.getElementById("modal-body");
  body.innerHTML = bodyHtml;
  document.getElementById("modal-backdrop").classList.remove("hidden");
  if (typeof onMount === "function") onMount(body);
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

function statusBadge(status) {
  const map = {
    "확정": "badge-confirmed",
    "최종 확정": "badge-confirmed",
    "완료": "badge-done",
    "확인 필요": "badge-warn",
    "임시등록": "badge-warn",
    "초안": "badge-warn",
    "수정 요청": "badge-danger",
    "미배정": "badge-danger",
    "미정": "badge-warn",
    "변경": "badge-changed",
    "검토 중": "badge-info",
    "제출 완료": "badge-info",
    "예정": "badge-info",
    "작성 중": "badge-muted",
    "작성 전": "badge-muted",
    "취소": "badge-muted",
    "휴강": "badge-danger",
  };
  return `<span class="badge ${map[status] || "badge-muted"}">${esc(status || "-")}</span>`;
}

function formatLocalYMD(dateObj) {
  const y = dateObj.getFullYear();
  const m = String(dateObj.getMonth() + 1).padStart(2, "0");
  const d = String(dateObj.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function todayLocalYMD() {
  return formatLocalYMD(new Date());
}

function formatKstDateHeader() {
  const now = new Date();
  const days = ["일", "월", "화", "수", "목", "금", "토"];
  return `${now.getFullYear()}년 ${String(now.getMonth() + 1).padStart(2, "0")}월 ${String(now.getDate()).padStart(2, "0")}일 (${days[now.getDay()]})`;
}

function userSelectOptions(selectedId = "", includeEmpty = true, emptyLabel = "미정", shortLabel = false) {
  const users = (window.AppState.meta && window.AppState.meta.users) || [];
  let out = includeEmpty ? `<option value="">${esc(emptyLabel)}</option>` : "";
  for (const u of users) {
    const sel = String(u.id) === String(selectedId) ? "selected" : "";
    const txt = shortLabel ? `${u.name} ${u.title}` : `${u.name} ${u.title} (${u.department_name || ""})`;
    out += `<option value="${u.id}" ${sel}>${esc(txt)}</option>`;
  }
  return out;
}

function deptSelectOptions(selectedId = "", includeEmpty = false) {
  const depts = (window.AppState.meta && window.AppState.meta.departments) || [];
  let out = includeEmpty ? `<option value="">전체 부서</option>` : "";
  for (const d of depts) {
    const sel = String(d.id) === String(selectedId) ? "selected" : "";
    out += `<option value="${d.id}" ${sel}>${esc(d.name)}</option>`;
  }
  return out;
}

function mtypeSelectOptions(selectedId = "", includeEmpty = false) {
  const types = (window.AppState.meta && window.AppState.meta.ministry_types) || [];
  let out = includeEmpty ? `<option value="">전체 사역 유형</option>` : "";
  for (const t of types) {
    const sel = String(t.id) === String(selectedId) ? "selected" : "";
    out += `<option value="${t.id}" ${sel}>${esc(t.name)}</option>`;
  }
  return out;
}

function formatMentionsHtml(str) {
  return esc(str).replace(/@([가-힣A-Za-z0-9_]{2,10})/g, '<span class="mention-chip">@$1</span>');
}

function copyTextToClipboard(text, label = "카카오톡 공유자료") {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => toast(`${label}가 클립보드에 복사되었습니다.`, "success")).catch(() => _fallbackCopy(text, label));
  } else {
    _fallbackCopy(text, label);
  }
}

function _fallbackCopy(text, label) {
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
  toast(`${label}가 복사되었습니다.`, "success");
}

/* 전역 @콜아웃(@멘션) 자동완성: 모든 textarea 및 .mentionable input에서 '@' 입력 시 교역자 목록 팝업 */
(function initGlobalMentionAutocomplete() {
  let dropdown = null;
  let activeEl = null;
  let mentionStart = -1;

  function closeDrop() {
    if (dropdown) { dropdown.remove(); dropdown = null; }
    activeEl = null;
    mentionStart = -1;
  }

  document.addEventListener("input", (e) => {
    const el = e.target;
    if (!el || (el.tagName !== "TEXTAREA" && !(el.tagName === "INPUT" && el.type === "text"))) return;
    const users = (window.AppState.meta && window.AppState.meta.users) || [];
    if (!users.length) return;
    const pos = el.selectionStart || 0;
    const before = el.value.slice(0, pos);
    const m = before.match(/(?:^|\s)@([가-힣A-Za-z0-9_]*)$/);
    if (!m) { closeDrop(); return; }

    const query = m[1] || "";
    const matches = users.filter((u) => !query || u.name.includes(query) || (u.department_name || "").includes(query));
    if (!matches.length) { closeDrop(); return; }

    activeEl = el;
    mentionStart = pos - query.length - 1;
    if (!dropdown) {
      dropdown = document.createElement("div");
      dropdown.className = "mention-dropdown";
      document.body.appendChild(dropdown);
    }
    const rect = el.getBoundingClientRect();
    const dropH = Math.min(220, matches.length * 36 + 10);
    const placeAbove = (rect.bottom + dropH + 12 > window.innerHeight) && (rect.top > dropH + 12);
    dropdown.style.left = `${Math.min(rect.left + 12, window.innerWidth - 220)}px`;
    dropdown.style.top = placeAbove ? `${Math.max(8, rect.top - dropH - 4)}px` : `${Math.min(rect.bottom + 4, window.innerHeight - dropH - 8)}px`;
    dropdown.innerHTML = matches.map((u, i) => `
      <div class="mention-opt ${i === 0 ? "active" : ""}" data-mname="${esc(u.name)}">
        <strong>@${esc(u.name)}</strong>
        <span style="font-size:11.5px;color:var(--text-muted)">${esc(u.title)} · ${esc(u.department_name || "")}</span>
      </div>`).join("");
    dropdown.querySelectorAll(".mention-opt").forEach((opt) => {
      opt.onmousedown = (ev) => {
        ev.preventDefault();
        const name = opt.dataset.mname;
        const val = activeEl.value;
        const after = val.slice(activeEl.selectionStart || 0);
        const inserted = `@${name} `;
        activeEl.value = val.slice(0, mentionStart) + inserted + after;
        const nextPos = mentionStart + inserted.length;
        activeEl.setSelectionRange(nextPos, nextPos);
        activeEl.focus();
        closeDrop();
      };
    });
  });

  document.addEventListener("keydown", (e) => {
    if (!dropdown) return;
    if (e.key === "Escape") closeDrop();
    if (e.key === "Enter" || e.key === "Tab") {
      const first = dropdown.querySelector(".mention-opt");
      if (first) { e.preventDefault(); first.dispatchEvent(new MouseEvent("mousedown")); }
    }
  });
  document.addEventListener("click", (e) => {
    if (dropdown && !dropdown.contains(e.target) && e.target !== activeEl) closeDrop();
  });
})();

function connectSSE() {
  if (window.AppState.sse) {
    window.AppState.sse.close();
  }
  const dot = document.getElementById("sse-dot");
  const label = document.getElementById("sse-label");
  const es = new EventSource("/api/stream");
  es.onopen = () => {
    if (dot) dot.classList.remove("offline");
    if (label) label.textContent = "실시간 동기화 연결됨";
  };
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "connected") return;
      // Avoid interrupting users who currently have an edit modal open
      const modalOpen = !document.getElementById("modal-backdrop").classList.contains("hidden");
      if (!modalOpen && !["reports", "cuesheets"].includes(window.AppState.currentView)) {
        clearTimeout(window.AppState.refreshTimer);
        window.AppState.refreshTimer = setTimeout(() => {
          window.renderCurrentView(true);
          window.loadNotifications();
        }, 350);
      } else {
        window.loadNotifications();
      }
    } catch (_) {}
  };
  es.onerror = () => {
    if (dot) dot.classList.add("offline");
    if (label) label.textContent = "재연결 대기 중...";
  };
  window.AppState.sse = es;
}
