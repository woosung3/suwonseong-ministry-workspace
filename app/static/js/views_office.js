/* Section 28: 공동 행정실 (#office) — 공동 업무시트/즐겨찾기, 차량사용신청, 공간예약, 비품대여 */
window.Views = window.Views || {};
window.OfficeState = {
  tab: "resources",
  vMode: "month", // "month" | "week" | "list"
  vAnchor: todayLocalYMD(),
  vFilterVehicleId: "",
};

const VEHICLE_COLORS = ["#2A3B28", "#C86A4B", "#4A5D73", "#9C7A3C", "#7A4F6B", "#4D6B53"];
function getVehicleColor(vehicles, vehicleId) {
  const idx = vehicles.findIndex((v) => Number(v.id) === Number(vehicleId));
  return VEHICLE_COLORS[(idx >= 0 ? idx : 0) % VEHICLE_COLORS.length];
}
function hmToMin(hm) {
  const [h, m] = (hm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}
function minToHm(mins) {
  const clamped = Math.max(0, Math.min(23 * 60 + 59, mins));
  return `${String(Math.floor(clamped / 60)).padStart(2, "0")}:${String(clamped % 60).padStart(2, "0")}`;
}
function getActiveVehicleBookingsForDay(bookings, isoDate, vehicleIdFilter) {
  return (bookings || [])
    .filter((b) => {
      if (b.approval_status === "취소") return false;
      if (vehicleIdFilter && Number(b.vehicle_id) !== Number(vehicleIdFilter)) return false;
      const sd = (b.start_datetime || "").slice(0, 10);
      const ed = (b.end_datetime || "").slice(0, 10);
      return sd <= isoDate && ed >= isoDate;
    })
    .sort((a, b) => (a.start_datetime || "").localeCompare(b.start_datetime || ""));
}
function formatVehicleDayTimeRange(b, isoDate) {
  const sd = (b.start_datetime || "").slice(0, 10);
  const st = (b.start_datetime || "").slice(11, 16) || "00:00";
  const ed = (b.end_datetime || "").slice(0, 10);
  const et = (b.end_datetime || "").slice(11, 16) || "23:59";
  if (sd === isoDate && ed === isoDate) return `${st}~${et}`;
  if (sd === isoDate && ed > isoDate) return `${st}~ (→${ed.slice(5)} ${et})`;
  if (sd < isoDate && ed === isoDate) return `~${et} 반납`;
  return `종일 (~${ed.slice(5)} ${et})`;
}
function computeDayVehicleAvailability(bookings, vehicleId, isoDate) {
  const dayList = getActiveVehicleBookingsForDay(bookings, isoDate, vehicleId);
  const busy = dayList.map((b) => {
    const sd = b.start_datetime.slice(0, 10);
    const ed = b.end_datetime.slice(0, 10);
    const sMin = sd < isoDate ? 0 : hmToMin(b.start_datetime.slice(11, 16));
    const eMin = ed > isoDate ? 24 * 60 : hmToMin(b.end_datetime.slice(11, 16));
    return { start: sMin, end: eMin, booking: b };
  }).sort((a, b) => a.start - b.start);

  // Merge overlapping busy spans and compute free gaps within 06:00~22:00
  const merged = [];
  busy.forEach((iv) => {
    if (!merged.length || iv.start > merged[merged.length - 1].end) merged.push({ start: iv.start, end: iv.end });
    else merged[merged.length - 1].end = Math.max(merged[merged.length - 1].end, iv.end);
  });

  const DAY_START = 6 * 60;
  const DAY_END = 22 * 60;
  const freeSlots = [];
  let cursor = DAY_START;
  merged.forEach((iv) => {
    const segStart = Math.max(DAY_START, iv.start);
    const segEnd = Math.min(DAY_END, iv.end);
    if (segStart > cursor && segStart - cursor >= 30) {
      freeSlots.push({ start: minToHm(cursor), end: minToHm(segStart) });
    }
    cursor = Math.max(cursor, segEnd);
  });
  if (DAY_END > cursor && DAY_END - cursor >= 30) {
    freeSlots.push({ start: minToHm(cursor), end: minToHm(DAY_END) });
  }

  // Suggest next bookable start right after the last booking that ends before 22:00
  let suggestedStart = "09:00";
  let suggestedEnd = "11:00";
  if (merged.length > 0) {
    const afterLast = merged[merged.length - 1].end;
    if (afterLast <= 21 * 60) {
      suggestedStart = minToHm(afterLast);
      suggestedEnd = minToHm(Math.min(22 * 60, afterLast + 120));
    } else if (freeSlots.length > 0) {
      suggestedStart = freeSlots[0].start;
      suggestedEnd = minToHm(Math.min(hmToMin(freeSlots[0].end), hmToMin(freeSlots[0].start) + 120));
    }
  }
  return { dayList, freeSlots, suggestedStart, suggestedEnd, isFullDayBusy: freeSlots.length === 0 && merged.length > 0 };
}

window.Views.office = async function (container) {
  const validTabs = ["resources", "vehicles", "spaces", "equipment"];
  const tab = validTabs.includes(window.OfficeState.tab) ? window.OfficeState.tab : "resources";
  const isAdmin = ["system_admin", "lead_pastor"].includes(window.AppState.user.role);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>공동 행정실 · 공동 업무시트 통합</h2>
        <p class="page-subtitle">기존 Google Sheets·Docs·NAS 원본을 유지하면서 차량·공간·비품 예약을 한곳에서 관리합니다.</p>
      </div>
    </div>
    <div class="toolbar">
      <div class="pill-tabs">
        ${[
          ["resources", "공동 업무시트 · 링크"],
          ["vehicles", "차량사용신청"],
          ["spaces", "공간 사용 신청"],
          ["equipment", "비품 · 장비 대여"],
        ].map(([k, lbl]) => `<button class="pill-tab ${tab === k ? "active" : ""}" onclick="window.OfficeState.tab='${k}';renderCurrentView()">${lbl}</button>`).join("")}
      </div>
    </div>
    <div id="office-tab-body"><div class="loading-box">불러오는 중...</div></div>`;

  const body = container.querySelector("#office-tab-body");

  // -----------------------------------------------------------------------
  // TAB 1: 공동 업무시트 & 외부 링크 (관리자 노코드 CRUD + 개인 즐겨찾기 ★)
  // -----------------------------------------------------------------------
  if (tab === "resources") {
    const data = await api("/api/office/resources");
    body.innerHTML = `
      <div class="panel">
        <div class="panel-header">
          <h3>공동 업무시트 · NAS · 외부 업무 링크 (${data.resources.length}개)</h3>
          ${isAdmin ? `<button class="btn btn-sm btn-primary" id="btn-add-res">+ 새 시트/링크 등록</button>` : ""}
        </div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>★</th><th>유형</th><th>자료명 / 설명</th><th>연동 방식</th><th>홈 고정</th><th>원본 열기</th>${isAdmin ? "<th></th>" : ""}</tr></thead>
            <tbody>
              ${data.resources.map((r) => `
                <tr>
                  <td><button class="btn btn-xs btn-ghost" data-fav="${r.id}" data-cur="${r.is_favorite ? 1 : 0}" title="개인 즐겨찾기">${r.is_favorite ? "★" : "☆"}</button></td>
                  <td class="nowrap"><span class="badge badge-info">${esc(r.resource_type)}</span></td>
                  <td><strong>${esc(r.title)}</strong><div style="font-size:12px;color:var(--text-muted)">${esc(r.description || "")}</div></td>
                  <td class="nowrap"><span class="badge badge-muted">${r.integration_mode === "link" ? "원본 링크" : (r.integration_mode === "embed" ? "내부 표시" : "Sheets API")}</span></td>
                  <td class="nowrap">${r.is_home_pinned ? `<span class="badge badge-confirmed">홈 바로가기</span>` : "-"}</td>
                  <td class="nowrap">${r.url ? `<a class="btn btn-xs btn-green" href="${esc(r.url)}" target="_blank" rel="noopener" data-open-res="${r.id}">원본 열기 ↗</a>` : `<span class="badge badge-warn">URL 미등록</span>`}</td>
                  ${isAdmin ? `<td class="nowrap"><button class="btn btn-xs btn-outline" data-edit-res='${JSON.stringify(r).replace(/'/g, "&#39;")}'>수정</button></td>` : ""}
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>`;

    const openResModal = (ex = null) => openModal(ex ? "공동 업무시트 수정" : "새 공동 업무시트 / 링크 등록", `
      <form id="res-form">
        <div class="form-row">
          <div class="form-group"><label>자료명 *</label><input name="title" required value="${esc(ex ? ex.title : "")}" placeholder="예: 차량사용신청 구글시트"></div>
          <div class="form-group"><label>자료 유형</label>
            <select name="resource_type">${["Google Sheets", "Google Docs", "Google Forms", "Google Drive", "NAS", "외부 링크"].map((t) => `<option ${ex && ex.resource_type === t ? "selected" : ""}>${t}</option>`).join("")}</select>
          </div>
        </div>
        <div class="form-group"><label>URL (기존 문서 권한 유지 — 전체 인터넷 공개로 바꾸지 마세요)</label><input name="url" type="url" value="${esc(ex ? ex.url : "")}" placeholder="https://docs.google.com/spreadsheets/..."></div>
        <div class="form-group"><label>설명</label><input name="description" value="${esc(ex ? ex.description : "")}"></div>
        <div class="form-row-3">
          <div class="form-group"><label>표시 순서</label><input name="sort_order" type="number" value="${ex ? ex.sort_order : 100}"></div>
          <div class="form-group"><label>접근 권한</label>
            <select name="visibility"><option value="public_staff" ${!ex || ex.visibility === "public_staff" ? "selected" : ""}>전체 교역자</option><option value="department" ${ex && ex.visibility === "department" ? "selected" : ""}>부서 한정</option><option value="admin_only" ${ex && ex.visibility === "admin_only" ? "selected" : ""}>관리자/총괄</option></select>
          </div>
          <div class="form-group" style="padding-top:22px;"><label class="inline-check"><input type="checkbox" name="is_home_pinned" ${ex && ex.is_home_pinned ? "checked" : ""}> 홈 바로가기 고정</label></div>
        </div>
        <div class="modal-actions"><button type="button" class="btn btn-outline" onclick="closeModal()">취소</button><button class="btn btn-primary" type="submit">저장</button></div>
      </form>`, (root) => {
      root.querySelector("#res-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const payload = { ...Object.fromEntries(fd.entries()), sort_order: Number(fd.get("sort_order") || 100), is_home_pinned: !!fd.get("is_home_pinned") };
        if (ex) await api(`/api/office/resources/${ex.id}`, { method: "PUT", body: payload });
        else await api("/api/office/resources", { method: "POST", body: payload });
        closeModal(); toast("공동 업무시트가 저장되었습니다.", "success"); window.renderCurrentView(true);
      };
    });

    if (isAdmin) {
      body.querySelector("#btn-add-res").onclick = () => openResModal(null);
      body.querySelectorAll("[data-edit-res]").forEach((b) => { b.onclick = () => openResModal(JSON.parse(b.dataset.editRes)); });
    }
    body.querySelectorAll("[data-fav]").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/office/resources/${b.dataset.fav}/pref`, { method: "POST", body: { is_favorite: b.dataset.cur !== "1" } });
        window.renderCurrentView(true);
      };
    });
    body.querySelectorAll("[data-open-res]").forEach((a) => {
      a.onclick = () => { api(`/api/office/resources/${a.dataset.openRes}/pref`, { method: "POST", body: { mark_opened: true } }).catch(() => {}); };
    });
  }

  // -----------------------------------------------------------------------
  // TAB 2: 차량사용신청 (캘린더 중심 UX · 종료시간 명시 · 빈 시간 바로 이어서 예약)
  // -----------------------------------------------------------------------
  else if (tab === "vehicles") {
    const data = await api("/api/office/vehicles");
    const vehicles = data.vehicles || [];
    const bookings = data.bookings || [];
    const st = window.OfficeState;
    const todayStr = todayLocalYMD();
    const anchor = new Date((st.vAnchor || todayStr) + "T00:00:00");
    const filterVid = st.vFilterVehicleId || "";

    const openVehicleBookingModal = (preset = {}) => {
      const defVehId = preset.vehicle_id || filterVid || (vehicles[0] ? vehicles[0].id : "");
      const defDate = preset.date || st.vAnchor || todayStr;
      const availInit = defVehId ? computeDayVehicleAvailability(bookings, defVehId, defDate) : { suggestedStart: "09:00", suggestedEnd: "11:00" };
      const initStart = preset.start_datetime || `${defDate}T${preset.start_time || availInit.suggestedStart}`;
      const initEnd = preset.end_datetime || `${defDate}T${preset.end_time || availInit.suggestedEnd}`;

      openModal("차량 사용 신청 (빈 시간 확인 후 바로 예약)", `
        <div id="vbook-avail-box" class="vcal-avail-box"></div>
        <form id="vbook-form">
          <div class="form-row">
            <div class="form-group"><label>신청 차량 *</label>
              <select name="vehicle_id" required>
                ${vehicles.map((v) => `<option value="${v.id}" ${String(v.id) === String(defVehId) ? "selected" : ""} ${v.is_available ? "" : "disabled"}>${esc(v.name)} (${v.capacity}인승)${v.is_available ? "" : " [정비/중지]"}</option>`).join("")}
              </select>
            </div>
            <div class="form-group"><label>운전자 *</label><input name="driver_name" required value="${esc(window.AppState.user.name)}"></div>
          </div>
          <div class="form-row">
            <div class="form-group"><label>시작 일시 *</label><input name="start_datetime" type="datetime-local" required value="${esc(initStart)}"></div>
            <div class="form-group"><label>종료 예정 일시 *</label><input name="end_datetime" type="datetime-local" required value="${esc(initEnd)}"></div>
          </div>
          <div class="form-row-3">
            <div class="form-group"><label>사용 목적 *</label><input name="purpose" required placeholder="예: 수련회 사전 답사"></div>
            <div class="form-group"><label>목적지</label><input name="destination" placeholder="예: 양평 수련원"></div>
            <div class="form-group"><label>탑승 인원</label><input name="passenger_count" type="number" min="1" value="4"></div>
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-outline" onclick="closeModal()">취소</button>
            <button class="btn btn-primary" type="submit">차량 예약 확정 (통합 일정 연동)</button>
          </div>
        </form>`, (root) => {
        const form = root.querySelector("#vbook-form");
        const availBox = root.querySelector("#vbook-avail-box");
        const selVeh = form.querySelector("[name='vehicle_id']");
        const inpStart = form.querySelector("[name='start_datetime']");
        const inpEnd = form.querySelector("[name='end_datetime']");

        const refreshAvail = () => {
          const vid = selVeh.value;
          const vObj = vehicles.find((v) => String(v.id) === String(vid));
          const selDate = (inpStart.value || defDate).slice(0, 10);
          const av = computeDayVehicleAvailability(bookings, vid, selDate);
          const curStartNorm = (inpStart.value || "").replace("T", " ").slice(0, 16);
          const curEndNorm = (inpEnd.value || "").replace("T", " ").slice(0, 16);
          const overlap = (bookings || []).find((b) =>
            b.approval_status !== "취소" &&
            String(b.vehicle_id) === String(vid) &&
            curStartNorm && curEndNorm &&
            b.start_datetime < curEndNorm && b.end_datetime > curStartNorm
          );

          availBox.innerHTML = `
            <div class="vcal-avail-title">
              <span>${esc(selDate)} · ${esc(vObj ? vObj.name : "차량")} 예약 현황</span>
              <span class="badge ${av.dayList.length ? "badge-info" : "badge-confirmed"}">${av.dayList.length ? `기존 예약 ${av.dayList.length}건` : "종일 비어 있음"}</span>
            </div>
            ${av.dayList.length ? av.dayList.map((b) => `
              <div class="vcal-booked-row">
                <span><strong>${esc(formatVehicleDayTimeRange(b, selDate))}</strong> · ${esc(b.requester_name)} (${esc(b.purpose)})</span>
                <span class="badge badge-muted">${esc(b.approval_status)}</span>
              </div>`).join("") : `<div style="color:var(--text-secondary);font-size:12px;">이 날짜에 예약된 일정이 없습니다. 원하는 시간을 자유롭게 선택하세요.</div>`}
            <div class="vcal-free-slots">
              ${av.freeSlots.length ? `<span style="font-size:11.5px;color:var(--text-muted);align-self:center;">빈 시간 바로 채우기:</span>` + av.freeSlots.map((slot) => `
                <button type="button" class="vcal-free-btn" data-fill-start="${slot.start}" data-fill-end="${slot.end}">+ ${slot.start}~${slot.end} 가능</button>`).join("") : `<span style="font-size:11.5px;color:var(--red);font-weight:700;">해당 날짜의 주간 시간대(06:00~22:00)가 모두 예약되어 있습니다.</span>`}
            </div>
            ${overlap ? `<div class="vcal-conflict-banner">⚠️ 기존 예약(${esc(overlap.start_datetime.slice(11, 16))}~${esc(overlap.end_datetime.slice(11, 16))}, ${esc(overlap.requester_name)})과 시간이 겹칩니다. 종료 시각(${esc(overlap.end_datetime.slice(11, 16))}) 이후로 선택해 주세요.</div>` : ""}`;

          availBox.querySelectorAll("[data-fill-start]").forEach((btn) => {
            btn.onclick = () => {
              const sHm = btn.dataset.fillStart;
              const maxEndMin = hmToMin(btn.dataset.fillEnd);
              const targetEndHm = minToHm(Math.min(maxEndMin, hmToMin(sHm) + 120));
              inpStart.value = `${selDate}T${sHm}`;
              inpEnd.value = `${selDate}T${targetEndHm}`;
              refreshAvail();
            };
          });
        };

        selVeh.onchange = refreshAvail;
        inpStart.onchange = refreshAvail;
        inpEnd.onchange = refreshAvail;
        refreshAvail();

        form.onsubmit = async (e) => {
          e.preventDefault();
          try {
            const res = await api("/api/office/vehicle-bookings", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
            closeModal();
            toast(res.warnings && res.warnings.length ? `신청 완료 (경고: ${res.warnings[0]})` : "차량 예약이 완료되어 캘린더에 반영되었습니다.", "success");
            window.renderCurrentView(true);
          } catch (err) { toast(err.message, "error"); }
        };
      });
    };

    const openVehicleBookingDetailModal = (b) => {
      const endDate = (b.end_datetime || "").slice(0, 10);
      const endHm = (b.end_datetime || "").slice(11, 16) || "12:00";
      const nextEndHm = minToHm(Math.min(22 * 60, hmToMin(endHm) + 120));
      const canFollow = hmToMin(endHm) < 21 * 60 + 30;
      openModal(`차량 예약 상세 · ${b.vehicle_name}`, `
        <div style="display:grid;gap:10px;font-size:13.5px;">
          <div style="background:#FAF8F4;border:1px solid var(--border);border-radius:12px;padding:12px 14px;">
            <div style="font-size:11.5px;color:var(--text-muted);font-weight:700;">사용 일시 (시작 ~ 종료)</div>
            <div style="font-size:16px;font-weight:800;color:var(--text);margin-top:3px;">${esc(b.start_datetime)} ~ ${esc(b.end_datetime)}</div>
          </div>
          <div class="grid-2" style="gap:10px;">
            <div><span style="color:var(--text-muted);font-size:12px;">신청자 / 운전자</span><div><strong>${esc(b.requester_name)}</strong> / ${esc(b.driver_name)}</div></div>
            <div><span style="color:var(--text-muted);font-size:12px;">상태 / 탑승 인원</span><div>${statusBadge(b.approval_status)} · ${b.passenger_count}명</div></div>
            <div><span style="color:var(--text-muted);font-size:12px;">사용 목적</span><div><strong>${esc(b.purpose)}</strong></div></div>
            <div><span style="color:var(--text-muted);font-size:12px;">목적지</span><div>${esc(b.destination || "-")}</div></div>
          </div>
          <div class="modal-actions" style="justify-content:space-between;flex-wrap:wrap;">
            <div style="display:flex;gap:6px;">
              ${b.approval_status !== "취소" && !b.is_returned ? `<button class="btn btn-sm btn-green" id="vd-ret">반납 확인</button><button class="btn btn-sm btn-outline" id="vd-cancel">예약 취소</button>` : (b.is_returned ? `<span class="badge badge-confirmed">반납완료</span>` : "")}
            </div>
            <div style="display:flex;gap:6px;">
              ${canFollow && b.approval_status !== "취소" ? `<button class="btn btn-sm btn-primary" id="vd-follow">${esc(endHm)} 이후 바로 이어서 예약 →</button>` : ""}
              <button class="btn btn-sm btn-outline" onclick="closeModal()">닫기</button>
            </div>
          </div>
        </div>`, (root) => {
        const btnFollow = root.querySelector("#vd-follow");
        if (btnFollow) {
          btnFollow.onclick = () => {
            closeModal();
            openVehicleBookingModal({
              vehicle_id: b.vehicle_id,
              date: endDate,
              start_datetime: `${endDate}T${endHm}`,
              end_datetime: `${endDate}T${nextEndHm}`,
            });
          };
        }
        const btnRet = root.querySelector("#vd-ret");
        if (btnRet) btnRet.onclick = async () => { await api(`/api/office/vehicle-bookings/${b.id}`, { method: "PUT", body: { is_returned: true } }); closeModal(); toast("반납 처리되었습니다.", "success"); window.renderCurrentView(true); };
        const btnCancel = root.querySelector("#vd-cancel");
        if (btnCancel) btnCancel.onclick = async () => { await api(`/api/office/vehicle-bookings/${b.id}`, { method: "PUT", body: { approval_status: "취소" } }); closeModal(); toast("차량 예약이 취소되었습니다.", "info"); window.renderCurrentView(true); };
      });
    };

    // Build range label & calendar body
    let rangeLabel = "";
    let calContentHtml = "";

    if (st.vMode === "month") {
      rangeLabel = `${anchor.getFullYear()}년 ${anchor.getMonth() + 1}월 차량 예약 캘린더`;
      const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      const startOffset = (first.getDay() + 6) % 7;
      const cells = [];
      const monthActiveBookings = [];

      for (let i = 0; i < 42; i++) {
        const d = new Date(anchor.getFullYear(), anchor.getMonth(), 1 - startOffset + i);
        const iso = formatLocalYMD(d);
        const isOther = d.getMonth() !== anchor.getMonth();
        const dayBookings = getActiveVehicleBookingsForDay(bookings, iso, filterVid);
        if (!isOther && dayBookings.length) monthActiveBookings.push({ iso, weekday: ["주일", "월", "화", "수", "목", "금", "토"][d.getDay()], items: dayBookings });

        const targetVehId = filterVid || (vehicles[0] ? vehicles[0].id : "");
        const av = targetVehId ? computeDayVehicleAvailability(bookings, targetVehId, iso) : null;
        const nextHint = dayBookings.length && av && !av.isFullDayBusy && av.suggestedStart !== "09:00"
          ? `<div class="vcal-next-hint" data-quick-follow="${iso}" data-quick-time="${av.suggestedStart}" data-quick-end="${av.suggestedEnd}">+ ${av.suggestedStart}~ 예약 가능</div>`
          : "";

        cells.push(`
          <div class="cal-cell vcal-cell ${isOther ? "other-month" : ""} ${iso === todayStr ? "today" : ""}" data-vday="${iso}">
            <div class="cal-day-num">
              <span>${d.getDate()}</span>
              <button type="button" class="btn-icon" style="font-size:13px;padding:0 3px;" title="${iso} 차량 예약" data-vday-add="${iso}">+</button>
            </div>
            ${dayBookings.map((b) => `
              <div class="vcal-chip" style="background:${getVehicleColor(vehicles, b.vehicle_id)}"
                   data-vbooking-id="${b.id}"
                   title="${esc(b.vehicle_name)} · ${esc(b.start_datetime)}~${esc(b.end_datetime)} · ${esc(b.requester_name)} (${esc(b.purpose)})">
                <span class="vcal-chip-time">${esc(formatVehicleDayTimeRange(b, iso))}</span>
                <span class="vcal-chip-meta">${esc(b.requester_name)} · ${esc(b.vehicle_name.replace("[예시] ", ""))}</span>
              </div>`).join("")}
            ${nextHint}
          </div>`);
      }

      const mobileAgenda = `
        <div class="mobile-agenda-list hidden" style="border-top:1px solid var(--border);padding:12px;">
          <div style="font-weight:800;color:var(--text);margin-bottom:8px;font-size:13.5px;">이번 달 차량 예약 일정 (종료 시간 확인 후 바로 예약)</div>
          ${monthActiveBookings.map((grp) => `
            <div style="margin-bottom:10px;">
              <div style="font-size:12px;font-weight:800;color:var(--text-secondary);margin-bottom:4px;">${esc(grp.iso)} (${esc(grp.weekday)})</div>
              ${grp.items.map((b) => `
                <div style="padding:8px 10px;border:1px solid var(--border);border-left:4px solid ${getVehicleColor(vehicles, b.vehicle_id)};border-radius:8px;margin-bottom:5px;background:#fff;cursor:pointer;" data-vbooking-id="${b.id}">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                    <strong>${esc(formatVehicleDayTimeRange(b, grp.iso))}</strong>
                    <span class="badge badge-muted">${esc(b.vehicle_name.replace("[예시] ", ""))}</span>
                  </div>
                  <div style="font-size:12.5px;margin-top:2px;">${esc(b.purpose)} · ${esc(b.requester_name)}</div>
                </div>`).join("")}
            </div>`).join("") || `<div class="empty-state">이번 달 등록된 차량 예약이 없습니다. 날짜를 눌러 바로 신청해 보세요.</div>`}
        </div>`;

      calContentHtml = `
        <div class="cal-grid">
          ${["월", "화", "수", "목", "금", "토", "주일"].map((d) => `<div class="cal-dow">${d}</div>`).join("")}
          ${cells.join("")}
        </div>${mobileAgenda}`;
    } else if (st.vMode === "week") {
      const dow = (anchor.getDay() + 6) % 7;
      const mon = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - dow);
      const weekDays = [];
      const dayLabels = ["월", "화", "수", "목", "금", "토", "주일"];
      for (let i = 0; i < 7; i++) {
        const d = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + i);
        weekDays.push({ iso: formatLocalYMD(d), label: `${d.getMonth() + 1}/${d.getDate()}(${dayLabels[i]})` });
      }
      rangeLabel = `${weekDays[0].iso} ~ ${weekDays[6].iso} 주간 차량별 시간표`;
      const visibleVehs = filterVid ? vehicles.filter((v) => String(v.id) === String(filterVid)) : vehicles;

      calContentHtml = `
        <div class="table-wrap">
          <table class="vcal-week-table">
            <thead>
              <tr>
                <th style="text-align:left;padding-left:14px;">차량</th>
                ${weekDays.map((wd) => `<th class="${wd.iso === todayStr ? "is-today" : ""}">${esc(wd.label)}</th>`).join("")}
              </tr>
            </thead>
            <tbody>
              ${visibleVehs.map((v) => `
                <tr>
                  <td class="veh-col">
                    <div style="display:flex;align-items:center;gap:6px;">
                      <span class="vcal-dot" style="background:${getVehicleColor(vehicles, v.id)}"></span>
                      <strong>${esc(v.name)}</strong>
                    </div>
                    <div style="font-size:11.5px;color:var(--text-muted);margin-top:3px;">${v.capacity}인승 · ${v.is_available ? "사용 가능" : "정비/중지"}</div>
                  </td>
                  ${weekDays.map((wd) => {
                    const av = computeDayVehicleAvailability(bookings, v.id, wd.iso);
                    return `<td>
                      ${av.dayList.map((b) => `
                        <div class="vcal-chip" style="background:${getVehicleColor(vehicles, v.id)}" data-vbooking-id="${b.id}">
                          <span class="vcal-chip-time">${esc(formatVehicleDayTimeRange(b, wd.iso))}</span>
                          <span class="vcal-chip-meta">${esc(b.requester_name)} · ${esc(b.purpose)}</span>
                        </div>`).join("")}
                      ${v.is_available && !av.isFullDayBusy ? `<button type="button" class="vcal-slot-add" data-wadd-veh="${v.id}" data-wadd-date="${wd.iso}" data-wadd-start="${av.suggestedStart}" data-wadd-end="${av.suggestedEnd}">${av.dayList.length ? `+ ${av.suggestedStart}~ 이어서` : "+ 빈 날 예약"}</button>` : ""}
                    </td>`;
                  }).join("")}
                </tr>`).join("")}
            </tbody>
          </table>
        </div>`;
    } else {
      rangeLabel = `전체 차량 예약 및 반납 목록 (${bookings.length}건)`;
      const listFiltered = filterVid ? bookings.filter((b) => String(b.vehicle_id) === String(filterVid)) : bookings;
      calContentHtml = `
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>차량</th><th>사용 일시 (시작 ~ 종료)</th><th>신청자 / 운전자</th><th>목적 / 목적지</th><th>인원</th><th>상태</th><th>관리</th></tr></thead>
            <tbody>
              ${listFiltered.map((b) => `
                <tr class="${b.approval_status === "취소" ? "row-cancelled" : ""}">
                  <td class="nowrap"><span class="vcal-dot" style="background:${getVehicleColor(vehicles, b.vehicle_id)};margin-right:6px;"></span><strong>${esc(b.vehicle_name)}</strong></td>
                  <td class="nowrap"><strong>${esc(b.start_datetime)} ~ ${esc(b.end_datetime)}</strong></td>
                  <td class="nowrap">${esc(b.requester_name)} / ${esc(b.driver_name)}</td>
                  <td><strong>${esc(b.purpose)}</strong> (${esc(b.destination || "-")})</td>
                  <td class="nowrap">${b.passenger_count}명</td>
                  <td class="nowrap">${statusBadge(b.approval_status)}</td>
                  <td class="nowrap">
                    ${b.approval_status !== "취소" && !b.is_returned ? `<button class="btn btn-xs btn-green" data-vret="${b.id}">반납 확인</button> <button class="btn btn-xs btn-ghost" data-vcancel="${b.id}">취소</button>` : (b.is_returned ? `<span class="badge badge-confirmed">반납완료</span>` : "-")}
                  </td>
                </tr>`).join("") || `<tr><td colspan="7" class="empty-state">등록된 차량 예약이 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    }

    body.innerHTML = `
      <div class="vcal-legend">
        <button class="vcal-veh-pill ${!filterVid ? "active" : ""}" data-vfilter="">전체 차량 (${vehicles.length}대)</button>
        ${vehicles.map((v) => `
          <button class="vcal-veh-pill ${String(filterVid) === String(v.id) ? "active" : ""}" data-vfilter="${v.id}">
            <span class="vcal-dot" style="background:${getVehicleColor(vehicles, v.id)}"></span>
            <span>${esc(v.name)}</span>
            <span class="vcal-sub">${v.capacity}인승${v.is_available ? "" : " · 정비"}</span>
          </button>`).join("")}
        ${isAdmin ? `<button class="btn btn-xs btn-outline" id="btn-add-veh" style="margin-left:auto;">+ 차량 추가</button>` : ""}
      </div>

      <div class="panel">
        <div class="panel-header">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <h3>${esc(rangeLabel)}</h3>
            <div style="display:inline-flex;gap:4px;">
              <button class="btn btn-xs btn-outline" id="vcal-prev">◀</button>
              <button class="btn btn-xs btn-outline" id="vcal-today">오늘</button>
              <button class="btn btn-xs btn-outline" id="vcal-next">▶</button>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <div class="pill-tabs">
              ${[["month", "월간 캘린더"], ["week", "주간 차량별 시간표"], ["list", "예약 목록"]].map(([k, lbl]) => `
                <button class="pill-tab ${st.vMode === k ? "active" : ""}" data-vmode="${k}">${lbl}</button>`).join("")}
            </div>
            <button class="btn btn-sm btn-primary" id="btn-open-vbook">+ 차량 예약 신청</button>
          </div>
        </div>
        <div style="padding:8px 18px;background:#FAF8F4;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-secondary);">
          💡 캘린더에 <strong>시작~종료 시각</strong>이 함께 표시됩니다. 빈 날짜를 누르거나 예약 칩을 눌러 <strong>종료 직후 시간</strong>으로 바로 이어서 예약할 수 있습니다.
        </div>
        <div class="panel-body flush">${calContentHtml}</div>
      </div>`;

    // Bind controls
    body.querySelectorAll("[data-vfilter]").forEach((b) => {
      b.onclick = () => { st.vFilterVehicleId = b.dataset.vfilter; window.renderCurrentView(true); };
    });
    body.querySelectorAll("[data-vmode]").forEach((b) => {
      b.onclick = () => { st.vMode = b.dataset.vmode; window.renderCurrentView(true); };
    });
    body.querySelector("#btn-open-vbook").onclick = () => openVehicleBookingModal({});

    const shiftAnchor = (dir) => {
      const d = new Date((st.vAnchor || todayStr) + "T00:00:00");
      if (st.vMode === "week") d.setDate(d.getDate() + dir * 7);
      else d.setMonth(d.getMonth() + dir);
      st.vAnchor = formatLocalYMD(d);
      window.renderCurrentView(true);
    };
    body.querySelector("#vcal-prev").onclick = () => shiftAnchor(-1);
    body.querySelector("#vcal-next").onclick = () => shiftAnchor(1);
    body.querySelector("#vcal-today").onclick = () => { st.vAnchor = todayStr; window.renderCurrentView(true); };

    // Bind calendar cell clicks & quick-follow buttons
    body.querySelectorAll("[data-vbooking-id]").forEach((el) => {
      el.onclick = (e) => {
        e.stopPropagation();
        const b = bookings.find((x) => String(x.id) === String(el.dataset.vbookingId));
        if (b) openVehicleBookingDetailModal(b);
      };
    });
    body.querySelectorAll("[data-quick-follow]").forEach((el) => {
      el.onclick = (e) => {
        e.stopPropagation();
        openVehicleBookingModal({
          date: el.dataset.quickFollow,
          start_time: el.dataset.quickTime,
          end_time: el.dataset.quickEnd,
        });
      };
    });
    body.querySelectorAll("[data-vday-add]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        openVehicleBookingModal({ date: btn.dataset.vdayAdd });
      };
    });
    body.querySelectorAll("[data-vday]").forEach((cell) => {
      cell.onclick = () => openVehicleBookingModal({ date: cell.dataset.vday });
    });
    body.querySelectorAll("[data-wadd-veh]").forEach((btn) => {
      btn.onclick = () => openVehicleBookingModal({
        vehicle_id: btn.dataset.waddVeh,
        date: btn.dataset.waddDate,
        start_time: btn.dataset.waddStart,
        end_time: btn.dataset.waddEnd,
      });
    });

    // List view quick actions
    body.querySelectorAll("[data-vret]").forEach((b) => { b.onclick = async () => { await api(`/api/office/vehicle-bookings/${b.dataset.vret}`, { method: "PUT", body: { is_returned: true } }); toast("반납 처리되었습니다.", "success"); window.renderCurrentView(true); }; });
    body.querySelectorAll("[data-vcancel]").forEach((b) => { b.onclick = async () => { await api(`/api/office/vehicle-bookings/${b.dataset.vcancel}`, { method: "PUT", body: { approval_status: "취소" } }); toast("차량 예약이 취소되었습니다.", "info"); window.renderCurrentView(true); }; });

    if (isAdmin) {
      const btnAddVeh = body.querySelector("#btn-add-veh");
      if (btnAddVeh) {
        btnAddVeh.onclick = () => openModal("교회 차량 등록", `
          <form id="v-new-form">
            <div class="form-row"><div class="form-group"><label>차량명 *</label><input name="name" required placeholder="예: 교회 2호 스타리아"></div><div class="form-group"><label>차량번호</label><input name="plate_number" placeholder="예: 12가 3456"></div></div>
            <div class="form-row-3"><div class="form-group"><label>탑승 정원</label><input name="capacity" type="number" value="11"></div><div class="form-group"><label>차량 유형</label><input name="vehicle_type" value="승합차"></div><div class="form-group"><label>승인 방식</label><select name="approval_mode"><option value="instant">즉시 확정</option><option value="approval">관리자 승인</option></select></div></div>
            <div class="modal-actions"><button type="button" class="btn btn-outline" onclick="closeModal()">취소</button><button class="btn btn-primary" type="submit">차량 등록</button></div>
          </form>`, (root) => {
          root.querySelector("#v-new-form").onsubmit = async (e) => { e.preventDefault(); await api("/api/office/vehicles", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) }); closeModal(); toast("새 차량이 등록되었습니다.", "success"); window.renderCurrentView(true); };
        });
      }
    }
  }

  // -----------------------------------------------------------------------
  // TAB 3: 공간 사용 신청 (예배·양육 공식 일정과 자동 충돌 검사!)
  // -----------------------------------------------------------------------
  else if (tab === "spaces") {
    const data = await api("/api/office/spaces");
    body.innerHTML = `
      <div class="grid-2">
        <div class="panel">
          <div class="panel-header"><h3>등록 공간 (${data.spaces.length}곳)</h3></div>
          <div class="panel-body flush">
            <table class="data-table">
              <thead><tr><th>공간명</th><th>위치</th><th>수용</th><th>구비 장비</th></tr></thead>
              <tbody>${data.spaces.map((s) => `<tr><td class="nowrap"><strong>${esc(s.name)}</strong></td><td>${esc(s.floor_location)}</td><td class="nowrap">${s.capacity}명</td><td style="font-size:12px;">${esc(s.equipment_notes)}</td></tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
        <div class="panel">
          <div class="panel-header"><h3>공간 사용 신청 (예배·양육 일정 중복 자동 차단)</h3></div>
          <div class="panel-body">
            <form id="sbook-form">
              <div class="form-row">
                <div class="form-group"><label>공간 *</label><select name="space_id">${data.spaces.map((s) => `<option value="${s.id}">${esc(s.name)} (${s.capacity}명)</option>`).join("")}</select></div>
                <div class="form-group"><label>사용 날짜 *</label><input name="booking_date" type="date" required value="${todayLocalYMD()}"></div>
              </div>
              <div class="form-row">
                <div class="form-group"><label>시작 시각 *</label><input name="start_time" type="time" required value="15:00"></div>
                <div class="form-group"><label>종료 시각 *</label><input name="end_time" type="time" required value="17:00"></div>
              </div>
              <div class="form-group"><label>사용 목적 *</label><input name="purpose" required placeholder="예: 드림공동체 순장 모임"></div>
              <button class="btn btn-primary btn-block" type="submit">공간 예약 신청</button>
            </form>
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-header"><h3>공간 예약 목록 (${data.bookings.length}건)</h3></div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>날짜</th><th>시간</th><th>공간</th><th>사용 목적</th><th>신청자</th><th>상태</th></tr></thead>
            <tbody>${data.bookings.map((b) => `<tr><td class="nowrap">${esc(b.booking_date)}</td><td class="nowrap">${esc(b.start_time)}~${esc(b.end_time)}</td><td class="nowrap"><strong>${esc(b.space_name)}</strong></td><td>${esc(b.purpose)}</td><td class="nowrap">${esc(b.requester_name)}</td><td class="nowrap">${statusBadge(b.approval_status)}</td></tr>`).join("") || `<tr><td colspan="6" class="empty-state">등록된 공간 예약이 없습니다.</td></tr>`}</tbody>
          </table>
        </div>
      </div>`;
    body.querySelector("#sbook-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/office/space-bookings", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
        toast("공간 예약이 완료되었습니다.", "success"); window.renderCurrentView(true);
      } catch (err) { toast(err.message, "error"); }
    };
  }

  // -----------------------------------------------------------------------
  // TAB 4: 비품 · 장비 대여 (잔여 수량 기반 중복 방지)
  // -----------------------------------------------------------------------
  else if (tab === "equipment") {
    const data = await api("/api/office/equipment");
    body.innerHTML = `
      <div class="grid-2">
        <div class="panel">
          <div class="panel-header"><h3>보유 비품·장비 현황</h3></div>
          <div class="panel-body flush">
            <table class="data-table">
              <thead><tr><th>비품명</th><th>보유 / 오늘 가용</th><th>보관 장소</th></tr></thead>
              <tbody>${data.equipment.map((e) => `<tr><td><strong>${esc(e.name)}</strong></td><td class="nowrap">${e.total_qty}개 / <strong style="color:var(--green)">${e.available_today}개 가용</strong></td><td>${esc(e.storage_location)}</td></tr>`).join("")}</tbody>
            </table>
          </div>
        </div>
        <div class="panel">
          <div class="panel-header"><h3>비품 대여 신청</h3></div>
          <div class="panel-body">
            <form id="eloan-form">
              <div class="form-row">
                <div class="form-group"><label>비품 선택 *</label><select name="equipment_id">${data.equipment.map((e) => `<option value="${e.id}">${esc(e.name)} (가용 ${e.available_today}개)</option>`).join("")}</select></div>
                <div class="form-group"><label>수량 *</label><input name="quantity" type="number" min="1" value="1" required></div>
              </div>
              <div class="form-row">
                <div class="form-group"><label>대여일 *</label><input name="start_date" type="date" required value="${todayLocalYMD()}"></div>
                <div class="form-group"><label>반납 예정일 *</label><input name="end_date" type="date" required value="${todayLocalYMD()}"></div>
              </div>
              <div class="form-group"><label>사용 목적 *</label><input name="purpose" required placeholder="예: 카이로스 워십 진행"></div>
              <button class="btn btn-primary btn-block" type="submit">비품 대여 신청</button>
            </form>
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-header"><h3>대여 및 반납 내역 (${data.loans.length}건)</h3></div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>비품명</th><th>수량</th><th>대여 기간</th><th>신청자</th><th>사용 목적</th><th>상태</th><th></th></tr></thead>
            <tbody>${data.loans.map((l) => `<tr><td><strong>${esc(l.equipment_name)}</strong></td><td>${l.quantity}개</td><td class="nowrap">${esc(l.start_date)}~${esc(l.end_date)}</td><td class="nowrap">${esc(l.requester_name)}</td><td>${esc(l.purpose)}</td><td>${statusBadge(l.status)}</td><td>${l.status === "대여 중" ? `<button class="btn btn-xs btn-green" data-eret="${l.id}">반납 완료</button>` : "-"}</td></tr>`).join("") || `<tr><td colspan="7" class="empty-state">대여 내역이 없습니다.</td></tr>`}</tbody>
          </table>
        </div>
      </div>`;
    body.querySelector("#eloan-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/office/equipment-loans", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
        toast("비품 대여 신청이 완료되었습니다.", "success"); window.renderCurrentView(true);
      } catch (err) { toast(err.message, "error"); }
    };
    body.querySelectorAll("[data-eret]").forEach((b) => { b.onclick = async () => { await api(`/api/office/equipment-loans/${b.dataset.eret}`, { method: "PUT", body: { status: "반납 완료" } }); toast("반납 완료 처리되었습니다.", "success"); window.renderCurrentView(true); }; });
  }

  // -----------------------------------------------------------------------
  // TAB 5: 관리자 노코드 맞춤 신청서 빌더 & 제출 내역
  // -----------------------------------------------------------------------
  else if (tab === "forms") {
    const data = await api("/api/office/forms");
    body.innerHTML = `
      <div class="panel">
        <div class="panel-header">
          <h3>맞춤형 행정 신청서 (${data.forms.length}종)</h3>
          ${isAdmin ? `<button class="btn btn-sm btn-primary" id="btn-new-form">+ 새 신청서 직접 만들기 (노코드)</button>` : ""}
        </div>
        <div class="panel-body">
          <div class="grid-2">
            ${data.forms.map((f) => `
              <div style="border:1px solid var(--border-strong);border-radius:8px;padding:12px;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong>${esc(f.title)}</strong>
                  <span class="badge badge-info">${esc(f.category)}</span>
                </div>
                <div style="font-size:12px;color:var(--text-muted);margin:4px 0 10px;">${esc(f.description || "")} (항목 ${f.fields.length}개)</div>
                <button class="btn btn-sm btn-green" data-open-form='${JSON.stringify(f).replace(/'/g, "&#39;")}'>신청서 작성하기</button>
              </div>`).join("")}
          </div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-header"><h3>신청서 제출 내역 (${data.submissions.length}건)</h3></div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>신청서</th><th>신청자</th><th>제출 내용</th><th>상태</th>${isAdmin ? "<th>관리</th>" : ""}</tr></thead>
            <tbody>
              ${data.submissions.map((s) => `
                <tr>
                  <td class="nowrap"><strong>${esc(s.form_title)}</strong></td>
                  <td class="nowrap">${esc(s.submitter_name)} ${esc(s.submitter_title)}</td>
                  <td style="font-size:12px;">${Object.entries(s.answers || {}).map(([k, v]) => `<strong>${esc(k)}</strong>: ${esc(v)}`).join(" · ")}</td>
                  <td class="nowrap">${statusBadge(s.status)}</td>
                  ${isAdmin ? `<td class="nowrap">${s.status === "승인 대기" ? `<button class="btn btn-xs btn-green" data-sub-st="${s.id}" data-val="승인">승인</button> <button class="btn btn-xs btn-danger" data-sub-st="${s.id}" data-val="반려">반려</button>` : "-"}</td>` : ""}
                </tr>`).join("") || `<tr><td colspan="5" class="empty-state">제출된 신청서가 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>`;

    body.querySelectorAll("[data-open-form]").forEach((btn) => {
      btn.onclick = () => {
        const f = JSON.parse(btn.dataset.openForm);
        openModal(f.title, `
          <form id="dyn-sub-form">
            ${f.fields.map((fld) => {
              const req = fld.required ? "required" : "";
              let inp = `<input name="${esc(fld.label)}" type="text" ${req}>`;
              if (fld.type === "textarea") inp = `<textarea name="${esc(fld.label)}" ${req}></textarea>`;
              else if (fld.type === "date") inp = `<input name="${esc(fld.label)}" type="date" ${req}>`;
              else if (fld.type === "time") inp = `<input name="${esc(fld.label)}" type="time" ${req}>`;
              else if (fld.type === "number") inp = `<input name="${esc(fld.label)}" type="number" ${req}>`;
              else if (fld.type === "select") inp = `<select name="${esc(fld.label)}" ${req}>${(fld.options || []).map((o) => `<option>${esc(o)}</option>`).join("")}</select>`;
              else if (fld.type === "user") inp = `<select name="${esc(fld.label)}">${userSelectOptions("", true, "선택 안함", true)}</select>`;
              return `<div class="form-group"><label>${esc(fld.label)} ${fld.required ? "*" : ""}</label>${inp}</div>`;
            }).join("")}
            <div class="modal-actions"><button type="button" class="btn btn-outline" onclick="closeModal()">취소</button><button class="btn btn-primary" type="submit">신청서 제출</button></div>
          </form>`, (root) => {
          root.querySelector("#dyn-sub-form").onsubmit = async (e) => {
            e.preventDefault();
            await api(`/api/office/forms/${f.id}/submit`, { method: "POST", body: { answers: Object.fromEntries(new FormData(e.target).entries()) } });
            closeModal(); toast("신청서가 제출되었습니다.", "success"); window.renderCurrentView(true);
          };
        });
      };
    });

    if (isAdmin) {
      body.querySelector("#btn-new-form").onclick = () => openModal("새 맞춤형 행정 신청서 만들기 (노코드)", `
        <form id="cf-builder-form">
          <div class="form-row"><div class="form-group"><label>신청서 제목 *</label><input name="title" required placeholder="예: 지출결의서 신청"></div><div class="form-group"><label>분류</label><input name="category" value="재정·행정"></div></div>
          <div class="form-group"><label>설명</label><input name="description" placeholder="간단한 안내 문구"></div>
          <div class="form-group"><label>입력 항목 목록 (한 줄에 하나씩: 항목명 | 유형[text,textarea,date,time,number,select] | 선택지)</label>
            <textarea name="fields_lines" style="min-height:110px;">집행일자 | date
사용 항목 | text
금액(원) | number
지출 구분 | select | 사역비,식비,행사비,기타
세부 내역 | textarea</textarea>
          </div>
          <label class="inline-check"><input type="checkbox" name="requires_approval" checked> 관리자/총괄 승인 절차 사용</label>
          <div class="modal-actions"><button type="button" class="btn btn-outline" onclick="closeModal()">취소</button><button class="btn btn-primary" type="submit">신청서 생성</button></div>
        </form>`, (root) => {
        root.querySelector("#cf-builder-form").onsubmit = async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const fields = fd.get("fields_lines").split("\n").map((ln) => ln.trim()).filter(Boolean).map((ln, i) => {
            const parts = ln.split("|").map((x) => x.trim());
            return { key: `f${i + 1}`, label: parts[0], type: parts[1] || "text", required: i < 2, options: parts[2] ? parts[2].split(",").map((x) => x.trim()) : [] };
          });
          await api("/api/office/forms", { method: "POST", body: { title: fd.get("title"), category: fd.get("category"), description: fd.get("description"), requires_approval: !!fd.get("requires_approval"), fields } });
          closeModal(); toast("새 맞춤 신청서가 생성되었습니다.", "success"); window.renderCurrentView(true);
        };
      });
      body.querySelectorAll("[data-sub-st]").forEach((b) => {
        b.onclick = async () => { await api(`/api/office/submissions/${b.dataset.subSt}`, { method: "PUT", body: { status: b.dataset.val } }); toast(`신청서가 '${b.dataset.val}' 처리되었습니다.`, "success"); window.renderCurrentView(true); };
      });
    }
  }
};
