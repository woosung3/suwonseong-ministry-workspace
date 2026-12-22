/* 핵심 화면: 대시보드, 통합 캘린더, 나의 사역, 설교 일정, 사역 분장 */
window.Views = window.Views || {};

// =========================================================================
// Event Create / Edit Modal (Shared across Dashboard, Calendar, Staff Events)
// =========================================================================
window.openEventModal = function (existing = null, defaults = {}) {
  const isEdit = !!existing;
  const defaultType = (window.AppState.meta && window.AppState.meta.ministry_types || []).find((m) => m.name === "부서회의" || m.name === "기타");
  const ev = existing || {
    title: defaults.title || "",
    start_date: defaults.start_date || todayLocalYMD(),
    end_date: defaults.end_date || defaults.start_date || todayLocalYMD(),
    start_time: defaults.start_time || "",
    end_time: defaults.end_time || "",
    is_all_day: defaults.is_all_day || 0,
    relative_time_note: defaults.relative_time_note || "",
    location: defaults.location || "",
    location_confirmed: defaults.location_confirmed !== undefined ? defaults.location_confirmed : 1,
    ministry_type_id: defaults.ministry_type_id || (defaultType ? defaultType.id : ""),
    department_id: defaults.department_id || (window.AppState.user && window.AppState.user.department_id) || "",
    lead_user_id: defaults.lead_user_id || (window.AppState.user && window.AppState.user.id) || "",
    status: defaults.status || "예정",
    visibility: defaults.visibility || "public_staff",
    preparation_notes: defaults.preparation_notes || "",
    cancel_reason: "",
    dinner_meta: {},
  };

  const isRecurring = isEdit && ev.recurrence_id;
  const html = `
    <form id="event-modal-form">
      ${isEdit ? `<div class="alert alert-info" style="font-size:12px;">고유번호: <strong>${esc(ev.event_code)}</strong> · 버전 v${ev.version} · 최종수정: ${esc(ev.updated_by_name || "-")} (${esc((ev.updated_at || "").slice(0, 16))})</div>` : ""}
      ${isRecurring ? `
        <div class="alert alert-warn">
          <strong>반복 일정 수정 범위 선택</strong> (기준일: ${esc(ev.occurrence_date || ev.start_date)})<br>
          <label class="inline-check" style="margin-right:12px;"><input type="radio" name="rec_scope" value="only_this" checked> 이번 일정만 수정</label>
          <label class="inline-check" style="margin-right:12px;"><input type="radio" name="rec_scope" value="this_and_future"> 이번 일정과 이후 수정</label>
          <label class="inline-check"><input type="radio" name="rec_scope" value="all"> 전체 반복 일정 수정</label>
        </div>` : ""}
      <div class="form-group">
        <label>일정명 *</label>
        <input name="title" type="text" required value="${esc(ev.title)}" placeholder="예: 카이로스 워십, 청년부 소그룹 모임">
      </div>
      <div class="form-row-3">
        <div class="form-group">
          <label>사역 유형</label>
          <select name="ministry_type_id">${mtypeSelectOptions(ev.ministry_type_id)}</select>
        </div>
        <div class="form-group">
          <label>주관 부서</label>
          <select name="department_id">${deptSelectOptions(ev.department_id)}</select>
        </div>
        <div class="form-group">
          <label>확정 상태</label>
          <select name="status">
            ${["임시등록", "확인 필요", "예정", "확정", "변경", "취소", "완료"].map((s) => `<option value="${s}" ${ev.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
      </div>
      <div class="form-row">
        <div class="form-group"><label>시작일 *</label><input name="start_date" type="date" required value="${esc(ev.start_date)}"></div>
        <div class="form-group"><label>종료일 *</label><input name="end_date" type="date" required value="${esc(ev.end_date || ev.start_date)}"></div>
      </div>
      <div class="form-row-3">
        <div class="form-group"><label>시작 시간</label><input name="start_time" type="time" value="${esc(ev.start_time || "")}"></div>
        <div class="form-group"><label>종료 시간</label><input name="end_time" type="time" value="${esc(ev.end_time || "")}"></div>
        <div class="form-group">
          <label>상대 시각 메모</label>
          <input name="relative_time_note" type="text" value="${esc(ev.relative_time_note || "")}" placeholder="예: 예배 종료 후">
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>장소 <label class="inline-check" style="margin-left:8px;font-weight:400;"><input type="checkbox" name="location_confirmed" ${ev.location_confirmed ? "checked" : ""}> 장소 확정</label></label>
          <input name="location" type="text" value="${esc(ev.location || "")}" placeholder="미정이면 비워두세요">
        </div>
        <div class="form-group">
          <label>담당 교역자</label>
          <select name="lead_user_id">${userSelectOptions(ev.lead_user_id || "")}</select>
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>공개 범위</label>
          <select name="visibility">
            <option value="public_staff" ${ev.visibility === "public_staff" ? "selected" : ""}>전체 교역자 공개</option>
            <option value="department" ${ev.visibility === "department" ? "selected" : ""}>담당 부서 공개</option>
            <option value="busy_only" ${ev.visibility === "busy_only" ? "selected" : ""}>업무 부재만 공유 (휴가/출장)</option>
            <option value="private" ${ev.visibility === "private" ? "selected" : ""}>개인 비공개</option>
            <option value="restricted" ${ev.visibility === "restricted" ? "selected" : ""}>제한 열람 (심방·민감 기록)</option>
          </select>
        </div>
        <div class="form-group">
          <label>종일 일정 / 반복 설정</label>
          <div style="display:flex;gap:10px;align-items:center;padding-top:6px;">
            <label class="inline-check"><input type="checkbox" name="is_all_day" ${ev.is_all_day ? "checked" : ""}> 종일</label>
            ${!isEdit ? `<select name="recurrence_freq" style="width:auto;">
              <option value="">반복 없음</option>
              <option value="WEEKLY">매주 반복</option>
              <option value="DAILY">매일 반복</option>
              <option value="MONTHLY">매월 반복</option>
            </select>` : ""}
          </div>
        </div>
      </div>
      <div class="form-group">
        <label>준비사항 및 메모 <small style="color:var(--green);font-weight:400;">(@이름 입력 시 교역자 자동완성 및 대시보드·알림 자동 호출)</small></label>
        <textarea name="preparation_notes" placeholder="예: 음향 점검 19:00 @박종일, 찬양 리허설 @이보슬">${esc(ev.preparation_notes || "")}</textarea>
      </div>
      ${isEdit ? `
        <div class="form-group">
          <label>변경/취소 사유 (변경 이력에 기록됩니다)</label>
          <input name="reason" type="text" value="" placeholder="변경 또는 취소 시 사유 입력">
        </div>` : ""}
      <div id="ev-modal-error" class="alert alert-danger hidden"></div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">취소</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "변경사항 저장" : "일정 등록"}</button>
      </div>
    </form>`;

  openModal(isEdit ? "일정 상세 및 수정" : "새 사역 일정 등록", html, (root) => {
    root.querySelector("#event-modal-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const payload = {
        title: fd.get("title"),
        ministry_type_id: fd.get("ministry_type_id") ? Number(fd.get("ministry_type_id")) : null,
        department_id: fd.get("department_id") ? Number(fd.get("department_id")) : null,
        status: fd.get("status"),
        start_date: fd.get("start_date"),
        end_date: fd.get("end_date") || fd.get("start_date"),
        start_time: fd.get("start_time") || null,
        end_time: fd.get("end_time") || null,
        relative_time_note: fd.get("relative_time_note") || "",
        location: fd.get("location") || "",
        location_confirmed: fd.get("location_confirmed") ? 1 : 0,
        lead_user_id: fd.get("lead_user_id") ? Number(fd.get("lead_user_id")) : null,
        visibility: fd.get("visibility"),
        is_all_day: fd.get("is_all_day") ? 1 : 0,
        preparation_notes: fd.get("preparation_notes") || "",
        reason: fd.get("reason") || "",
      };
      if (payload.status === "취소") payload.cancel_reason = payload.reason || "일정 취소";
      if (!isEdit && fd.get("recurrence_freq")) {
        payload.recurrence = { freq: fd.get("recurrence_freq"), interval_val: 1 };
      }
      if (isEdit) {
        payload.version = ev.version;
        if (isRecurring) {
          payload.scope = fd.get("rec_scope") || "all";
          payload.occurrence_date = ev.occurrence_date || ev.start_date;
        }
      }
      try {
        const res = isEdit
          ? await api(`/api/events/${ev.id}`, { method: "PUT", body: payload })
          : await api("/api/events", { method: "POST", body: payload });
        closeModal();
        if (res.conflicts && res.conflicts.length > 0) {
          toast(`저장 완료 (중복 경고: ${res.conflicts[0].message})`, "error");
        } else {
          toast(isEdit ? "일정이 수정되어 관련 화면에 반영되었습니다." : "새 일정이 등록되었습니다.", "success");
        }
        window.renderCurrentView(true);
      } catch (err) {
        const box = root.querySelector("#ev-modal-error");
        box.textContent = err.message;
        box.classList.remove("hidden");
      }
    });
  });
};

// =========================================================================
// 1. Main Dashboard (#dashboard) — Exact CSS Design Awards (cssdesignawards.com) Layout
// =========================================================================
window.Views.dashboard = async function (container) {
  const [data, resData] = await Promise.all([api("/api/dashboard"), api("/api/office/resources")]);
  const my = data.my_summary;
  const user = window.AppState.user;
  const shortTitle = (user.title || "").split("(")[0].trim();
  const firstUpcoming = (my.upcoming || [])[0];
  const unreadyWorship = (data.worship_prep || []).filter((w) => !w.sermon_title_ready || w.preacher === "미정" || w.broadcast === "미정").length;
  const pinnedLinks = (resData.home_pinned || []).concat((resData.favorites || []).filter((f) => !f.is_home_pinned));
  const nasLink = pinnedLinks.find((l) => l.url && l.resource_type === "NAS");
  const timelineEvents = data.today_events.length ? data.today_events : data.week_events.filter((e) => e.status !== "취소").slice(0, 6);
  const timelineHeading = data.today_events.length ? "TODAY'S TIMELINE" : "THIS WEEK'S SCHEDULE";

  const monthsEn = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const dParts = (data.today || "").split("-");
  const dateCssda = dParts.length === 3 ? `${dParts[0]} ${monthsEn[Number(dParts[1]) - 1] || ""} ${dParts[2]}` : data.today;

  const roster = (window.AppState.meta && window.AppState.meta.users) || [];
  const nextSundayWorship = (data.worship_prep || []).find((w) => w.weekday_kr === "일") || (data.worship_prep || [])[0];

  container.innerHTML = `
    <!-- EXACT CSSDA .home-wotd OVERLAPPING HERO -->
    <section class="home-wotd">
      <div class="home-wotd__wrapper">
        <h1 class="home-wotd__date">MINISTRY BRIEFING · ${esc(dateCssda)} (${esc(data.weekday_kr)})</h1>

        <div class="home-wotd__middle">
          <div class="home-wotd__thumbnail">
            <img src="/img/ubuntu-banner-2027.jpg?v=202707" alt="2027 수원성 청년공동체 UBUNTU 우리가 답이다">
          </div>

          <div class="home-wotd__side">
            <div class="cssda-seal" aria-hidden="true">
              <svg width="114" height="114" viewBox="0 0 120 120">
                <defs><path id="heroSealPath" d="M 60,60 m -42,0 a 42,42 0 1,1 84,0 a 42,42 0 1,1 -84,0"/></defs>
                <circle cx="60" cy="60" r="56" fill="none" stroke="#282828" stroke-width="1.2"/>
                <text font-size="8.4" font-weight="700" letter-spacing="2.6" fill="#282828">
                  <textPath href="#heroSealPath" startOffset="4%">SUWONSUNG YOUTH · 2027 UBUNTU ·</textPath>
                </text>
                <line x1="42" y1="49" x2="78" y2="49" stroke="#282828" stroke-width="1"/>
                <text x="60" y="63" text-anchor="middle" font-size="10.5" font-weight="800" letter-spacing="1.6" fill="#282828">UBUNTU</text>
                <line x1="42" y1="69" x2="78" y2="69" stroke="#282828" stroke-width="1"/>
              </svg>
            </div>
            <h3 class="home-wotd__title">안녕하세요, ${esc(user.name)} ${esc(shortTitle)}님</h3>
            <h4 class="home-wotd__subtitle">수원성교회 청년공동체</h4>
            <div class="home-wotd__meta">—<br>WEEK ${esc(data.week_start.slice(5))} – ${esc(data.week_end.slice(5))}</div>
          </div>
        </div>
      </div>

      <div class="home-wotd__scores">
        <div class="home-wotd__scores-top">
          <p class="home-wotd__desc">
            그의 안에서 건물마다 서로 연결하여 주 안에서 성전이 되어 가고 — 이번 주 청년공동체 교역자 공동 사역 현황과 예배 준비 브리핑입니다.
          </p>
          <div class="judge-row">
            ${roster.slice(0, 7).map((u) => `
              <div class="single-judge" onclick="window.CalState.userId='${u.id}';location.hash='#calendar'">
                ${esc(u.name)}
                <span class="single-judge__tooltip">${esc(u.name)} ${esc(u.title)}</span>
              </div>`).join("")}
          </div>
        </div>

        <div class="home-wotd__scores-bottom">
          <div class="vote-col" onclick="location.hash='#my-ministry'">
            <div class="vote-ring">${Icons.user()}</div>
            <div class="vote-cat">MY MINISTRY</div>
            <div class="vote-score"><strong>${firstUpcoming ? (firstUpcoming.days_left === 0 ? "TODAY" : `D-${firstUpcoming.days_left}`) : "CLEAR"}</strong><small>예정 ${my.upcoming.length}건</small></div>
          </div>

          <div class="vote-col" onclick="location.hash='#sermons'">
            <div class="vote-ring">${Icons.book()}</div>
            <div class="vote-cat">WORSHIP PREP</div>
            <div class="vote-score"><strong>${data.worship_prep.length}건</strong><small>${unreadyWorship ? `미확정 ${unreadyWorship}` : "준비완료"}</small></div>
          </div>

          <div class="vote-col" onclick="location.hash='#reports'">
            <div class="vote-ring">${Icons.file()}</div>
            <div class="vote-cat">WEEKLY REPORT</div>
            <div class="vote-score"><strong>${esc(my.weekly_report ? my.weekly_report.status : "작성 전")}</strong><small>심방 ${data.visitation_count_this_week}건</small></div>
          </div>

          <div class="vote-summary" onclick="location.hash='#sermons'">
            <div class="vote-summary-num">${data.attention_items.length}건</div>
            <div class="vote-summary-cat">ACTION NEEDED</div>
          </div>
        </div>
      </div>
    </section>

    <!-- EXACT CSSDA 3-COLUMN SHARP EDITORIAL WORKSPACE GRID -->
    <section class="cssda-section">
      <div class="cssda-section-head">
        <a href="#calendar" class="cust-btn cust-btn-section">MINISTRY WORKSPACE →</a>
        <div style="display:flex;gap:18px;flex-wrap:wrap;">
          <button class="cust-btn" onclick="location.hash='#assistant'">카톡 공지 AI →</button>
          <button class="cust-btn" onclick="location.hash='#cuesheets'">큐시트 · 공유자료 →</button>
        </div>
      </div>

      <div class="projects-grid">
        <!-- 01. 차량사용신청 -->
        <article class="single-project" onclick="window.OfficeState.tab='vehicles';location.hash='#office'">
          <div class="single-project__thumb">
            <div class="swiss-preview paper">
              <div class="sp-top"><span>01 · VEHICLE CALENDAR</span><span>LIVE</span></div>
              <div class="sp-big">차량사용신청</div>
              <div class="sp-mini-cal">
                <span></span><span class="hit"></span><span></span><span class="lilac"></span><span></span><span></span><span></span>
                <span></span><span></span><span class="hit"></span><span class="lilac"></span><span></span><span></span><span></span>
              </div>
              <div class="sp-bars"><div class="sp-bar-row accent"><span>시작~종료 시간 확인 · 바로 이어서 예약</span><span>→</span></div></div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>VEHICLE RESERVATION</span><span>↗</span></div>
              <div class="overlay-cta">OPEN CALENDAR →</div>
              <div class="overlay-bottom">종료 시각 기준 빈 시간 자동 채우기 · 중복 예약 DB 차단</div>
            </div>
          </div>
          <h3 class="single-project__title">차량사용신청 · 캘린더 예약</h3>
          <div class="single-project__scores"><span>CAL</span> · <span>WEEKLY</span> · <span>ANTI-CONFLICT</span> | <strong>OFFICE</strong></div>
        </article>

        <!-- 02. 예배 큐시트 · 공유자료 -->
        <article class="single-project" onclick="location.hash='#cuesheets'">
          <div class="single-project__thumb">
            <div class="swiss-preview dark">
              <div class="sp-top"><span>02 · SUNDAY CUESHEET</span><span>13:30</span></div>
              <div class="sp-big">예배 큐시트 · 주보</div>
              <div class="sp-bars">
                <div class="sp-bar-row"><span>13:30 예배로 초청 · 찬양 · 설교</span><span>84 MIN</span></div>
                <div class="sp-bar-row accent"><span>주보 · 영상자막 · 예배준비방 5종 복사</span><span>14:54</span></div>
              </div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>WORSHIP CUESHEET</span><span>↗</span></div>
              <div class="overlay-cta">VIEW CUESHEET →</div>
              <div class="overlay-bottom">16순서 시간 자동계산 · 14개 자동검수 · 카톡 공유자료</div>
            </div>
          </div>
          <h3 class="single-project__title">예배 큐시트 · 5종 공유자료</h3>
          <div class="single-project__scores"><span>16 STEPS</span> · <span>AUTO TIME</span> · <span>5 PACKS</span> | <strong>${nextSundayWorship ? esc(nextSundayWorship.date.slice(5)) : "SUNDAY"}</strong></div>
        </article>

        <!-- 03. 주간보고서 -->
        <article class="single-project" onclick="location.hash='#reports'">
          <div class="single-project__thumb">
            <div class="swiss-preview">
              <div class="sp-top"><span>03 · WEEKLY REPORT</span><span>${esc(my.weekly_report ? my.weekly_report.status : "작성 전")}</span></div>
              <div class="sp-big">청년공동체 주간보고</div>
              <div class="sp-bars">
                <div class="sp-bar-row"><span>드림 · 비전 · 미션 · 행정 · 새가족</span><span>출석·헌금</span></div>
                <div class="sp-bar-row accent"><span>수요일 담임목사님 A4 인쇄 보고서</span><span>A4 PRINT</span></div>
              </div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>WEEKLY REPORT</span><span>↗</span></div>
              <div class="overlay-cta">OPEN REPORT →</div>
              <div class="overlay-bottom">확정본 스냅샷 보존 · 미완료 업무 이월 · Word/인쇄 출력</div>
            </div>
          </div>
          <h3 class="single-project__title">주간보고서 · 담임목사님 보고</h3>
          <div class="single-project__scores"><span>ATTENDANCE</span> · <span>OFFERING</span> · <span>A4</span> | <strong>${esc(my.weekly_report ? my.weekly_report.status : "DRAFT")}</strong></div>
        </article>

        <!-- 04. 설교 일정표 -->
        <article class="single-project" onclick="location.hash='#sermons'">
          <div class="single-project__thumb">
            <div class="swiss-preview lilac">
              <div class="sp-top"><span>04 · SERMON SCHEDULE</span><span>HWP SYNC</span></div>
              <div class="sp-big">설교 일정 · 예배위원</div>
              <div class="sp-bars">
                <div class="sp-bar-row"><span>이번 주 예배 · 새벽 · 카이로스</span><span>${data.worship_prep.length}건</span></div>
                <div class="sp-bar-row"><span>한글(.hwp) 설교표 업로드 · 자동 검증</span><span>2027 Q1</span></div>
              </div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>SERMON & ROSTER</span><span>↗</span></div>
              <div class="overlay-cta">VIEW SCHEDULE →</div>
              <div class="overlay-bottom">교역자별 설교 횟수 · 월별 예배위원 카톡 복붙 일괄 입력</div>
            </div>
          </div>
          <h3 class="single-project__title">설교 일정표 · HWP 자동 업로드</h3>
          <div class="single-project__scores"><span>SUNDAY</span> · <span>DAWN</span> · <span>KAIROS</span> | <strong>${data.worship_prep.length} THIS WEEK</strong></div>
        </article>

        <!-- 05. 광고관리 · 포스터 -->
        <article class="single-project" onclick="location.hash='#ads'">
          <div class="single-project__thumb">
            <div class="swiss-preview paper">
              <div class="sp-top"><span>05 · MEDIA & ADS</span><span>3-CHANNEL</span></div>
              <div class="sp-big">광고관리 · 이미지 첨부</div>
              <div class="sp-bars">
                <div class="sp-bar-row"><span>주보 게재 · 구두광고 · 영상 자막 분리</span><span>AUTO</span></div>
                <div class="sp-bar-row accent"><span>포스터 · QR 이미지 드래그 첨부/다운로드</span><span>PNG/JPG</span></div>
              </div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>ANNOUNCEMENTS & MEDIA</span><span>↗</span></div>
              <div class="overlay-cta">MANAGE ADS →</div>
              <div class="overlay-bottom">게재 종료일 자동 제외 · 새가족 방학/일반 고정광고 전환</div>
            </div>
          </div>
          <h3 class="single-project__title">광고관리 · 포스터 이미지</h3>
          <div class="single-project__scores"><span>BULLETIN</span> · <span>ORAL</span> · <span>VIDEO</span> | <strong>MEDIA</strong></div>
        </article>

        <!-- 06. AI 목회 비서 -->
        <article class="single-project" onclick="location.hash='#assistant'">
          <div class="single-project__thumb">
            <div class="swiss-preview dark">
              <div class="sp-top"><span>06 · PASTORAL AI</span><span>KAKAO NLP</span></div>
              <div class="sp-big">AI 목회 비서 · 카톡 분석</div>
              <div class="sp-bars">
                <div class="sp-bar-row"><span>카톡 공지 붙여넣기 → 일정·예배위원 추출</span><span>BEFORE/AFTER</span></div>
                <div class="sp-bar-row accent"><span>날짜·요일 검증 · 중복 차단 · 승인 후 반영</span><span>SAFE AI</span></div>
              </div>
            </div>
            <div class="single-project__overlay">
              <div class="overlay-top"><span>AI PASTORAL ASSISTANT</span><span>↗</span></div>
              <div class="overlay-cta">LAUNCH AI →</div>
              <div class="overlay-bottom">2027 방송 마무리 · 월별 예배위원 · 일정 변경 자동 비교</div>
            </div>
          </div>
          <h3 class="single-project__title">AI 목회 비서 · 카톡 공지 분석</h3>
          <div class="single-project__scores"><span>PARSE</span> · <span>DIFF CHECK</span> · <span>APPROVE</span> | <strong>ASSISTANT</strong></div>
        </article>
      </div>
    </section>

    <!-- OPERATIONAL SECTIONS IN SHARP CSSDA LAYOUT -->
    <section class="cssda-ops-grid">
      <div>
        <div class="cssda-block">
          <div class="cssda-section-head" style="margin-bottom:18px;">
            <a href="#calendar" class="cust-btn">${timelineHeading} →</a>
            <span class="cssda-kicker" style="font-size:10px;color:var(--muted);">${timelineEvents.length} ITEMS</span>
          </div>
          <div class="cssda-list">
            ${timelineEvents.map((e) => `
              <div class="cssda-row" onclick='openEventModal(${JSON.stringify(e).replace(/'/g, "&#39;")})'>
                <div class="cssda-row-left">
                  <span class="cssda-time">${esc(e.start_time || (e.is_all_day ? "종일" : e.start_date.slice(5)))}</span>
                  <div>
                    <div class="cssda-row-title">${esc(e.title)} ${e.is_restricted ? `<span class="badge badge-restricted">제한</span>` : ""}</div>
                    ${e.preparation_notes ? `<div class="cssda-row-sub">${formatMentionsHtml(e.preparation_notes)}</div>` : ""}
                  </div>
                </div>
                <div class="cssda-row-right">${e.location_confirmed && e.location ? esc(e.location) : "장소 미정"} · ${esc(e.lead_name || "미정")}</div>
              </div>`).join("") || `<div class="empty-state">예정된 사역 일정이 없습니다.</div>`}
          </div>
        </div>

        <div class="cssda-block">
          <div class="cssda-section-head" style="margin-bottom:18px;">
            <a href="#sermons" class="cust-btn">WORSHIP READINESS →</a>
            <div style="display:flex;gap:8px;">
              <a href="#assignments" class="btn btn-xs btn-outline">예배위원</a>
              <a href="#cuesheets" class="btn btn-xs btn-outline">큐시트</a>
            </div>
          </div>
          <div class="cssda-list">
            ${data.worship_prep.map((w) => {
              const ready = w.sermon_title_ready && w.preacher !== "미정" && w.broadcast !== "미정";
              return `
                <div class="cssda-row" onclick="location.hash='#sermons'">
                  <div class="cssda-row-left">
                    ${Icons.checkBox(ready)}
                    <div>
                      <div class="cssda-row-title">${esc(w.date.slice(5))}(${esc(w.weekday_kr)}) ${esc(w.title)}</div>
                      <div class="cssda-row-sub">인도 ${esc(w.leader)} · 기도 ${esc(w.prayer)} · 방송 ${esc(w.broadcast)} · 큐시트 ${esc(w.cuesheet_status)}</div>
                    </div>
                  </div>
                  <div class="cssda-row-right" style="color:${ready ? "var(--text)" : "var(--violet)"};">${esc(w.preacher)} · ${ready ? "READY" : "CHECK"}</div>
                </div>`;
            }).join("") || `<div class="empty-state">이번 주 예배 일정이 없습니다.</div>`}
          </div>
        </div>
      </div>

      <div>
        <div class="cssda-block">
          <div class="cssda-section-head" style="margin-bottom:18px;">
            <span class="cust-btn" style="cursor:default;">ACTION REQUIRED</span>
            <span class="badge ${data.attention_items.length ? "badge-changed" : "badge-confirmed"}">${data.attention_items.length}건</span>
          </div>
          <div class="cssda-list">
            ${data.attention_items.slice(0, 6).map((a) => `
              <div class="cssda-row" onclick="location.hash='${esc(a.link)}'">
                <div class="cssda-row-left">
                  <span class="cssda-user-sq" style="background:${a.severity === "high" ? "var(--violet)" : "var(--text)"};">${esc((a.label || "!").slice(0, 1))}</span>
                  <div>
                    <div class="cssda-row-title">${esc(a.title)}</div>
                    <div class="cssda-row-sub">${esc(a.label)} · ${esc(a.detail)}</div>
                  </div>
                </div>
                <span class="cssda-row-right" style="color:var(--text);">확인 →</span>
              </div>`).join("") || `<div class="empty-state">확인이 필요한 사항이 없습니다.</div>`}
          </div>
        </div>

        <div class="cssda-block">
          <div class="cssda-section-head" style="margin-bottom:18px;">
            <a href="#announcements" class="cust-btn">NOTICES & @MENTIONS →</a>
          </div>
          <div class="cssda-list">
            ${(my.mentions || []).slice(0, 3).map((m) => `
              <div class="cssda-row" onclick="location.hash='#calendar'">
                <div class="cssda-row-left">
                  <div>
                    <div class="cssda-row-title"><span class="mention-chip">@호출</span> ${formatMentionsHtml(m.snippet || "")}</div>
                    <div class="cssda-row-sub">${esc(m.mentioned_by_name || "")} · ${esc((m.created_at || "").slice(5, 16))}</div>
                  </div>
                </div>
              </div>`).join("")}
            ${data.announcements.slice(0, 4).map((a) => `
              <div class="cssda-row" onclick="location.hash='#announcements'">
                <div class="cssda-row-left">
                  <div>
                    <div class="cssda-row-title">${a.is_pinned ? `<span class="badge badge-changed">중요</span> ` : ""}${esc(a.title)}</div>
                    <div class="cssda-row-sub">${esc(a.author_name)} · ${esc(a.updated_at.slice(5, 10))}${!a.is_read ? " · 안읽음" : ""}</div>
                  </div>
                </div>
              </div>`).join("") || `<div class="empty-state">최근 공지사항이 없습니다.</div>`}
          </div>
        </div>
      </div>
    </section>

    <!-- CSSDA #E2DED1 PROMO BAND (SHARED LINKS & CHURCH NAS) -->
    <section class="cssda-promo-band">
      <div>
        <div class="cssda-kicker" style="margin-bottom:6px;">SHARED RESOURCES · ARCHIVE</div>
        <div style="font-size:16px;font-weight:800;">공동 업무시트 · 공간·비품 예약 · 교회 ipTIME NAS</div>
      </div>
      <div class="cssda-promo-links">
        <button class="cust-btn" onclick="window.OfficeState.tab='spaces';location.hash='#office'">공간 사용 신청 →</button>
        <button class="cust-btn" onclick="window.OfficeState.tab='equipment';location.hash='#office'">비품 대여 →</button>
        <button class="cust-btn" onclick="window.OfficeState.tab='resources';location.hash='#office'">공동 업무시트 →</button>
        ${nasLink ? `<a class="cust-btn" href="${esc(nasLink.url)}" target="_blank" rel="noopener">CHURCH NAS ↗</a>` : ""}
      </div>
    </section>`;
};

// =========================================================================
// 2. Unified Calendar (#calendar) - Month/Week/Day/List/Year/Pastor/Dept/Type
// =========================================================================
window.CalState = {
  mode: "month",
  anchorDate: todayLocalYMD(),
  userId: "",
  deptId: "",
  mtypeId: "",
  catGroup: "all", // all | worship | vehicle | wedding | staff | ministry
};

const CAL_CATEGORY_DEFS = [
  { key: "all", label: "전체 종합", color: "#282828" },
  { key: "worship", label: "예배 · 설교", color: "#282828" },
  { key: "vehicle", label: "차량", color: "#2F5D50" },
  { key: "wedding", label: "결혼 · 경조사", color: "#7C44D6" },
  { key: "staff", label: "교역자 · 회의", color: "#6A523B" },
  { key: "ministry", label: "양육 · 행사", color: "#35537A" },
];

function classifyCalendarEventGroup(e) {
  const src = (e.source_type || "").toLowerCase();
  const mt = e.ministry_type_name || "";
  const title = e.title || "";
  if (src === "vehicle_booking" || mt === "차량" || title.startsWith("[차량]")) return "vehicle";
  if (src === "swswedding_sync" || mt === "결혼" || mt === "경조사" || title.startsWith("[결혼]") || title.includes("결혼")) return "wedding";
  if (e.is_worship || /예배|기도회|워십|특새|월삭/.test(mt)) return "worship";
  if (/회의|회식|휴가|출장|심방/.test(mt)) return "staff";
  return "ministry";
}

function getCalendarChipColor(e) {
  const grp = classifyCalendarEventGroup(e);
  if (grp === "vehicle") return "#2F5D50";
  if (grp === "wedding") return "#7C44D6";
  if (grp === "worship") return "#282828";
  if (grp === "staff") return "#6A523B";
  return "#35537A";
}

window.Views.calendar = async function (container) {
  const st = window.CalState;
  const anchor = new Date(st.anchorDate + "T00:00:00");
  let rangeStart, rangeEnd, label;

  if (st.mode === "year") {
    rangeStart = `${anchor.getFullYear()}-01-01`;
    rangeEnd = `${anchor.getFullYear()}-12-31`;
    label = `${anchor.getFullYear()}년 연간 일정`;
  } else if (st.mode === "day") {
    rangeStart = st.anchorDate;
    rangeEnd = st.anchorDate;
    label = `${st.anchorDate} 일간 일정`;
  } else if (st.mode === "week") {
    const dow = (anchor.getDay() + 6) % 7;
    const mon = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - dow);
    const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
    rangeStart = formatLocalYMD(mon);
    rangeEnd = formatLocalYMD(sun);
    label = `${rangeStart} ~ ${rangeEnd} 주간 일정 (월~주일)`;
  } else {
    const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
    rangeStart = formatLocalYMD(first);
    rangeEnd = formatLocalYMD(last);
    label = `${anchor.getFullYear()}년 ${anchor.getMonth() + 1}월`;
  }

  const params = new URLSearchParams({ start: rangeStart, end: rangeEnd });
  if (st.userId) params.set("user_id", st.userId);
  if (st.deptId) params.set("department_id", st.deptId);
  if (st.mtypeId) params.set("ministry_type_id", st.mtypeId);
  const res = await api(`/api/events?${params.toString()}`);
  const allEvents = res.events || [];
  const catCounts = { all: allEvents.length, worship: 0, vehicle: 0, wedding: 0, staff: 0, ministry: 0 };
  allEvents.forEach((e) => { catCounts[classifyCalendarEventGroup(e)] = (catCounts[classifyCalendarEventGroup(e)] || 0) + 1; });
  const events = st.catGroup && st.catGroup !== "all"
    ? allEvents.filter((e) => classifyCalendarEventGroup(e) === st.catGroup)
    : allEvents;

  let bodyHtml = "";
  if (st.mode === "month") {
    const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    const startOffset = (first.getDay() + 6) % 7; // Mon=0..Sun=6
    const todayStr = todayLocalYMD();
    const byDate = {};
    events.forEach((e) => { (byDate[e.start_date] = byDate[e.start_date] || []).push(e); });

    const cells = [];
    for (let i = 0; i < 42; i++) {
      const d = new Date(anchor.getFullYear(), anchor.getMonth(), 1 - startOffset + i);
      const iso = formatLocalYMD(d);
      const isOther = d.getMonth() !== anchor.getMonth();
      const dayEvs = byDate[iso] || [];
      cells.push(`
        <div class="cal-cell ${isOther ? "other-month" : ""} ${iso === todayStr ? "today" : ""}">
          <div class="cal-day-num">
            <span>${d.getDate()}</span>
            <button class="btn-icon" style="font-size:13px;padding:0 3px;" title="이 날짜에 일정 등록" onclick="openEventModal(null,{start_date:'${iso}'})">+</button>
          </div>
          ${dayEvs.map((e) => `
            <div class="cal-chip ${e.status === "취소" ? "cancelled" : ""} ${e.status === "확인 필요" || !e.location_confirmed ? "warn-border" : ""}"
                 style="background:${getCalendarChipColor(e)}"
                 title="${esc(e.start_date)} ${esc(e.start_time ? (e.end_time ? `${e.start_time}~${e.end_time}` : e.start_time) : "")} ${esc(e.title)} (${esc(e.lead_name || "미정")})"
                 onclick='openEventModal(${JSON.stringify(e).replace(/'/g, "&#39;")})'>
              ${esc(e.start_time ? (e.end_time ? `${e.start_time}~${e.end_time} ` : `${e.start_time} `) : "")}${esc(e.title)}
            </div>`).join("")}
        </div>`);
    }
    const mobileAgenda = `
      <div class="mobile-agenda-list hidden" style="border-top:2px solid var(--border);padding:12px;">
        <div style="font-weight:700;color:var(--navy);margin-bottom:8px;font-size:13.5px;">이번 달 일정 목록 (${events.length}건 · 탭하여 상세/수정)</div>
        ${events.map((e) => `
          <div style="padding:9px 10px;border:1px solid var(--border);border-left:4px solid ${getCalendarChipColor(e)};margin-bottom:7px;background:#fff;cursor:pointer;"
               onclick='openEventModal(${JSON.stringify(e).replace(/'/g, "&#39;")})'>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>${esc(e.start_date.slice(5))}(${esc(e.weekday_kr)}) ${esc(e.start_time ? (e.end_time ? `${e.start_time}~${e.end_time}` : e.start_time) : (e.is_all_day ? "종일" : "미정"))}</strong>
              ${statusBadge(e.status)}
            </div>
            <div style="font-weight:700;margin-top:2px;">${esc(e.title)}</div>
            <div style="font-size:12px;color:var(--text-secondary);">담당: ${esc(e.lead_name || "미정")} · 장소: ${e.location_confirmed && e.location ? esc(e.location) : "미확정"}</div>
          </div>`).join("") || `<div class="empty-state">이번 달 일정이 없습니다.</div>`}
      </div>`;
    bodyHtml = `
      <div class="cal-grid">
        ${["월", "화", "수", "목", "금", "토", "주일"].map((d) => `<div class="cal-dow">${d}</div>`).join("")}
        ${cells.join("")}
      </div>${mobileAgenda}`;
  } else {
    bodyHtml = `
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>날짜</th><th>시간</th><th>사역 유형</th><th>일정명</th><th>장소</th><th>담당 교역자</th><th>부서</th><th>상태</th></tr></thead>
          <tbody>
            ${events.map((e) => `
              <tr class="${e.status === "취소" ? "row-cancelled" : ""}" style="cursor:pointer" onclick='openEventModal(${JSON.stringify(e).replace(/'/g, "&#39;")})'>
                <td style="white-space:nowrap"><strong>${esc(e.start_date)}</strong> (${esc(e.weekday_kr)})</td>
                <td>${esc(e.start_time ? `${e.start_time}${e.end_time ? "~" + e.end_time : ""}` : (e.is_all_day ? "종일" : e.relative_time_note || "미정"))}</td>
                <td><span class="badge" style="background:${getCalendarChipColor(e)};color:#fff">${esc(e.ministry_type_name || "기타")}</span></td>
                <td><strong>${esc(e.title)}</strong> ${e.is_recurring_instance ? `<span class="badge badge-muted">반복</span>` : ""} ${e.is_restricted ? `<span class="badge badge-restricted">제한</span>` : ""}</td>
                <td>${e.location_confirmed && e.location ? esc(e.location) : `<span class="badge badge-warn">미확정</span>`}</td>
                <td>${esc(e.lead_name || "미정")}</td>
                <td>${esc(e.department_name || "-")}</td>
                <td>${statusBadge(e.status)}</td>
              </tr>`).join("") || `<tr><td colspan="8" class="empty-state">해당 기간에 조건과 일치하는 일정이 없습니다.</td></tr>`}
          </tbody>
        </table>
      </div>`;
  }

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>통합 캘린더 · ${esc(label)}</h2>
        <p class="page-subtitle">예배·설교·차량·결혼(swsyouth.org)·회의·양육 일정을 종합해 보고 카테고리별로 나눠 볼 수 있습니다.</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <button class="btn btn-sm btn-green" id="btn-sync-wedding">swsyouth.org 결혼일정 동기화</button>
        <a class="btn btn-sm btn-outline" href="https://yysmissionary.mycafe24.com/swswedding/" target="_blank" rel="noopener">결혼등록 사이트 ↗</a>
        <button class="btn btn-sm btn-primary" onclick="openEventModal()">+ 새 일정 등록</button>
      </div>
    </div>

    <!-- Category Filter Strip (전체 종합 + 예배/차량/결혼/교역자/양육 분리 보기) -->
    <div class="vcal-legend" style="margin-bottom:12px;">
      ${CAL_CATEGORY_DEFS.map((cat) => `
        <button type="button" class="vcal-veh-pill ${st.catGroup === cat.key ? "active" : ""}" data-cal-cat="${cat.key}">
          ${cat.key !== "all" ? `<span class="vcal-dot" style="background:${cat.color}"></span>` : ""}
          <span>${esc(cat.label)}</span>
          <span class="vcal-sub">${catCounts[cat.key] || 0}</span>
        </button>`).join("")}
    </div>

    <div class="toolbar">
      <div class="pill-tabs">
        ${[["month", "월간"], ["week", "주간"], ["day", "일간"], ["list", "목록"], ["year", "연간"]].map(([m, txt]) =>
          `<button class="pill-tab ${st.mode === m ? "active" : ""}" onclick="window.CalState.mode='${m}';renderCurrentView()">${txt}</button>`
        ).join("")}
      </div>
      <button class="btn btn-sm btn-outline" id="cal-prev">◀ 이전</button>
      <button class="btn btn-sm btn-outline" id="cal-today">오늘</button>
      <button class="btn btn-sm btn-outline" id="cal-next">다음 ▶</button>
      <select id="cal-f-user" style="width:auto">${userSelectOptions(st.userId, true, "개인별: 전체")}</select>
      <select id="cal-f-dept" style="width:auto">${deptSelectOptions(st.deptId, true)}</select>
      <select id="cal-f-type" style="width:auto">${mtypeSelectOptions(st.mtypeId, true)}</select>
    </div>

    <div class="panel"><div class="panel-body flush">${bodyHtml}</div></div>`;

  const shift = (dir) => {
    const d = new Date(st.anchorDate + "T00:00:00");
    if (st.mode === "year") d.setFullYear(d.getFullYear() + dir);
    else if (st.mode === "week") d.setDate(d.getDate() + 7 * dir);
    else if (st.mode === "day") d.setDate(d.getDate() + dir);
    else d.setMonth(d.getMonth() + dir);
    st.anchorDate = formatLocalYMD(d);
    window.renderCurrentView();
  };
  container.querySelector("#cal-prev").onclick = () => shift(-1);
  container.querySelector("#cal-next").onclick = () => shift(1);
  container.querySelector("#cal-today").onclick = () => { st.anchorDate = todayLocalYMD(); window.renderCurrentView(); };
  container.querySelector("#cal-f-user").onchange = (e) => { st.userId = e.target.value; window.renderCurrentView(); };
  container.querySelector("#cal-f-dept").onchange = (e) => { st.deptId = e.target.value; window.renderCurrentView(); };
  container.querySelector("#cal-f-type").onchange = (e) => { st.mtypeId = e.target.value; window.renderCurrentView(); };
  container.querySelectorAll("[data-cal-cat]").forEach((btn) => {
    btn.onclick = () => { st.catGroup = btn.dataset.calCat; window.renderCurrentView(); };
  });
  container.querySelector("#btn-sync-wedding").onclick = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "동기화 중...";
    try {
      const r = await api("/api/integrations/swswedding/sync", { method: "POST", body: {} });
      const mInfo = (r.months_summary || []).slice(0, 5).map((m) => `${m.month}(${m.count})`).join(", ");
      toast(`swsyouth.org 결혼일정 총 ${r.parsed_count}건 동기화 완료 (신규 ${r.created}, 갱신 ${r.updated})${mInfo ? ` · ${mInfo}` : ""}`, "success");
      window.renderCurrentView(true);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "swsyouth.org 결혼일정 동기화";
    }
  };
};

// =========================================================================
// 3. Personal Ministry Page (#my-ministry)
// =========================================================================
window.Views["my-ministry"] = async function (container) {
  const data = await api("/api/my-ministry");
  const wdays = ["월", "화", "수", "목", "금", "토", "주일"];
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>나의 사역 (${esc(window.AppState.user.name)} ${esc(window.AppState.user.title)})</h2>
        <p class="page-subtitle">통합 데이터베이스에서 내 담당 일정·설교·사역분장·업무를 자동 집계합니다.</p>
      </div>
    </div>

    <div class="stat-strip">
      <div class="stat-box"><div class="stat-label">다음 설교</div><div class="stat-value">${data.next_sermon ? esc(data.next_sermon.start_date) : "없음"}</div><div class="stat-sub">${data.next_sermon ? esc(data.next_sermon.title) : "-"}</div></div>
      <div class="stat-box"><div class="stat-label">다음 새벽기도회</div><div class="stat-value">${data.next_dawn ? esc(data.next_dawn.start_date) : "없음"}</div><div class="stat-sub">${data.next_dawn ? esc(data.next_dawn.title) : "-"}</div></div>
      <div class="stat-box"><div class="stat-label">다음 카이로스 설교</div><div class="stat-value">${data.next_kairos ? esc(data.next_kairos.start_date) : "없음"}</div><div class="stat-sub">${data.next_kairos ? esc(data.next_kairos.location || "") : "-"}</div></div>
      <div class="stat-box"><div class="stat-label">예정 방송 / 기도</div><div class="stat-value">방송 ${data.broadcast_duties.length} · 기도 ${data.prayer_duties.length}</div><div class="stat-sub">향후 30일 기준</div></div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header"><h3>이번 주 나의 사역 일정 (${data.week_events.length}건)</h3></div>
        <div class="panel-body flush">
          <table class="data-table">
            <thead><tr><th>날짜</th><th>시간</th><th>일정명</th><th>장소</th><th>상태</th></tr></thead>
            <tbody>
              ${data.week_events.map((e) => `
                <tr style="cursor:pointer" onclick='openEventModal(${JSON.stringify(e).replace(/'/g, "&#39;")})'>
                  <td>${esc(e.start_date.slice(5))}(${esc(e.weekday_kr)})</td>
                  <td>${esc(e.start_time || "종일")}</td>
                  <td><strong>${esc(e.title)}</strong></td>
                  <td>${esc(e.location || "미정")}</td>
                  <td>${statusBadge(e.status)}</td>
                </tr>`).join("") || `<tr><td colspan="5" class="empty-state">이번 주 담당 일정이 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h3>개인 주간 반복 업무 루틴 (사용자별 선택 설정)</h3>
          <button class="btn btn-xs btn-outline" id="btn-add-wf">+ 항목 추가</button>
        </div>
        <div class="panel-body flush">
          ${data.workflow_templates.map((w) => `
            <div style="padding:9px 14px;border-bottom:1px solid var(--border);display:flex;align-items:flex-start;gap:10px;">
              <input type="checkbox" ${w.is_done_this_week ? "checked" : ""} data-wf-id="${w.id}" style="width:auto;margin-top:4px;">
              <div style="flex:1;">
                <div><span class="badge badge-info">${wdays[w.weekday] || ""} ${esc(w.due_time || "")}</span> <strong style="${w.is_done_this_week ? "text-decoration:line-through;color:var(--text-muted)" : ""}">${esc(w.title)}</strong></div>
                <div style="font-size:12px;color:var(--text-muted)">${esc(w.description || "")}</div>
              </div>
            </div>`).join("") || `<div class="empty-state">등록된 개인 반복 업무가 없습니다. (강제 적용되지 않으며 원하는 항목만 추가할 수 있습니다.)</div>`}
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header"><h3>나의 담당 업무 (${data.tasks.length}건)</h3><a href="#projects" class="btn btn-xs btn-ghost">프로젝트 →</a></div>
        <div class="panel-body flush">
          <table class="data-table">
            <thead><tr><th>업무명</th><th>프로젝트</th><th>마감일</th><th>상태</th></tr></thead>
            <tbody>
              ${data.tasks.map((t) => `
                <tr>
                  <td><strong>${esc(t.title)}</strong></td>
                  <td>${esc(t.project_title || "-")}</td>
                  <td>${esc(t.due_date || "-")}</td>
                  <td>
                    <button class="btn btn-xs ${t.status === "완료" ? "btn-green" : "btn-outline"}" data-toggle-task="${t.id}" data-cur="${esc(t.status)}">${esc(t.status)}</button>
                  </td>
                </tr>`).join("") || `<tr><td colspan="4" class="empty-state">담당 업무가 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h3>개인 비공개 메모</h3>
          <button class="btn btn-xs btn-primary" id="btn-save-memo">메모 저장</button>
        </div>
        <div class="panel-body">
          <textarea id="personal-memo-input" style="min-height:130px;" placeholder="본인에게만 보이는 개인 업무 메모입니다.">${esc(data.memo.content || "")}</textarea>
          <div style="font-size:11.5px;color:var(--text-muted);margin-top:4px;">마지막 저장: ${esc(data.memo.updated_at || "미저장")}</div>
        </div>
      </div>
    </div>`;

  container.querySelectorAll("[data-wf-id]").forEach((cb) => {
    cb.onchange = async () => {
      await api(`/api/my-ministry/workflow/${cb.dataset.wfId}`, { method: "PUT", body: { is_done_this_week: cb.checked } });
      window.renderCurrentView(true);
    };
  });
  container.querySelectorAll("[data-toggle-task]").forEach((btn) => {
    btn.onclick = async () => {
      const next = btn.dataset.cur === "완료" ? "진행 중" : "완료";
      await api(`/api/tasks/${btn.dataset.toggleTask}`, { method: "PUT", body: { status: next } });
      toast(`업무 상태가 '${next}'로 변경되었습니다.`, "success");
      window.renderCurrentView(true);
    };
  });
  container.querySelector("#btn-save-memo").onclick = async () => {
    await api("/api/my-ministry/memo", { method: "PUT", body: { content: container.querySelector("#personal-memo-input").value } });
    toast("개인 메모가 저장되었습니다.", "success");
  };
  container.querySelector("#btn-add-wf").onclick = () => {
    openModal("개인 반복 업무 추가", `
      <form id="wf-add-form">
        <div class="form-row">
          <div class="form-group"><label>요일</label><select name="weekday">${wdays.map((d, i) => `<option value="${i}">${d}요일</option>`).join("")}</select></div>
          <div class="form-group"><label>마감 시간</label><input name="due_time" type="time"></div>
        </div>
        <div class="form-group"><label>업무명 *</label><input name="title" type="text" required></div>
        <div class="form-group"><label>설명</label><input name="description" type="text"></div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">추가</button></div>
      </form>`, (root) => {
      root.querySelector("#wf-add-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        await api("/api/my-ministry/workflow", { method: "POST", body: Object.fromEntries(fd.entries()) });
        closeModal();
        window.renderCurrentView(true);
      };
    });
  };
};

// =========================================================================
// 4. Sermons Schedule (#sermons)
// =========================================================================
window.SermonFilter = { preacher_id: "", service_type: "", only_missing_material: "" };

window.Views.sermons = async function (container) {
  const f = window.SermonFilter;
  const qs = new URLSearchParams();
  if (f.preacher_id) qs.set("preacher_id", f.preacher_id);
  if (f.service_type) qs.set("service_type", f.service_type);
  if (f.only_missing_material) qs.set("only_missing_material", "1");
  const data = await api(`/api/sermons?${qs.toString()}`);

  const openSermonEdit = (sr) => {
    const isMe = window.AppState.user.id === sr.preacher_id;
    openModal(`설교 일정 수정 · ${sr.event_title} (${sr.start_date})`, `
      <form id="sermon-edit-form">
        <div class="alert alert-info" style="font-size:12px;">
          설교자를 변경하면 이전 담당자가 기록되고, 기존·신규 설교자의 개인 일정과 사역 분장표에 자동 반영됩니다.
          (AI는 요청 없이 설교문이나 신학적 내용을 임의 생성하지 않습니다.)
        </div>
        <div class="form-row">
          <div class="form-group"><label>설교자</label><select name="preacher_id">${userSelectOptions(sr.preacher_id || "")}</select></div>
          <div class="form-group"><label>확정 상태</label>
            <select name="status">${["미배정", "임시등록", "확인 필요", "예정", "확정", "변경", "완료"].map((s) => `<option value="${s}" ${sr.status === s ? "selected" : ""}>${s}</option>`).join("")}</select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label>성경 본문</label><input name="scripture" type="text" value="${esc(sr.scripture || "")}" placeholder="예: 요한복음 15:1-8"></div>
          <div class="form-group"><label>설교 시리즈</label><input name="series_name" type="text" value="${esc(sr.series_name || "")}"></div>
        </div>
        <div class="form-group"><label>설교 제목</label><input name="sermon_title" type="text" value="${esc(sr.sermon_title || "")}"></div>
        <div class="form-row-3">
          <label class="inline-check"><input type="checkbox" name="material_submitted" ${sr.material_submitted ? "checked" : ""}> 자료 제출 완료</label>
          <label class="inline-check"><input type="checkbox" name="bulletin_reflected" ${sr.bulletin_reflected ? "checked" : ""}> 주보 반영</label>
          <label class="inline-check"><input type="checkbox" name="ads_ready" ${sr.ads_ready ? "checked" : ""}> 광고 준비</label>
        </div>
        <div class="form-group" style="margin-top:10px;"><label>변경 사유</label><input name="change_reason" type="text" value="${esc(sr.change_reason || "")}" placeholder="설교자 교체 시 사유 입력"></div>
        ${isMe ? `<div class="form-group"><label>설교자 개인 비공개 연구 메모 (본인만 열람)</label><textarea name="private_notes">${esc(sr.private_notes || "")}</textarea></div>` : ""}
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
          <button type="button" class="btn btn-outline" onclick="closeModal()">취소</button>
          <button type="submit" class="btn btn-primary">저장</button>
        </div>
      </form>`, (root) => {
      root.querySelector("#sermon-edit-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = {
          preacher_id: fd.get("preacher_id") ? Number(fd.get("preacher_id")) : null,
          status: fd.get("status"),
          scripture: fd.get("scripture"),
          series_name: fd.get("series_name"),
          sermon_title: fd.get("sermon_title"),
          material_submitted: !!fd.get("material_submitted"),
          bulletin_reflected: !!fd.get("bulletin_reflected"),
          ads_ready: !!fd.get("ads_ready"),
          change_reason: fd.get("change_reason"),
        };
        if (isMe) body.private_notes = fd.get("private_notes");
        await api(`/api/sermons/${sr.id}`, { method: "PUT", body });
        closeModal();
        toast("설교 일정이 업데이트되어 관련 일정표에 반영되었습니다.", "success");
        window.renderCurrentView(true);
      };
    });
  };
  window._openSermonEdit = openSermonEdit;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>설교 일정 관리</h2>
        <p class="page-subtitle">예배 일정 단일 원본과 실시간 연결 · 한글(.hwp) 분기별 설교표 원클릭 업로드·검수·반영 지원</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-green" id="btn-import-hwp">한글(.hwp) 설교표 업로드</button>
        <button class="btn btn-primary" onclick="openEventModal(null,{ministry_type_id:(window.AppState.meta.ministry_types.find(m=>m.is_worship)||{}).id})">+ 새 예배·설교 등록</button>
      </div>
    </div>

    <div class="toolbar">
      <select id="sr-f-preacher" style="width:auto">${userSelectOptions(f.preacher_id, true, "설교자: 전체")}</select>
      <select id="sr-f-type" style="width:auto">
        <option value="">예배 유형: 전체</option>
        ${["주일 2부 예배", "청년예배", "새벽기도회", "수요예배", "카이로스 워십", "월삭기도회"].map((t) => `<option value="${t}" ${f.service_type === t ? "selected" : ""}>${t}</option>`).join("")}
      </select>
      <label class="inline-check"><input type="checkbox" id="sr-f-missing" ${f.only_missing_material ? "checked" : ""}> 제목/본문 미제출만 보기</label>
    </div>

    <div class="panel">
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>날짜</th><th>예배명</th><th>장소</th><th>설교자</th><th>이전 담당</th><th>성경 본문 / 설교 제목</th><th>인도·기도·방송</th><th>제출/주보</th><th>상태</th><th></th></tr>
          </thead>
          <tbody>
            ${data.sermons.map((s) => `
              <tr>
                <td class="nowrap"><strong>${esc(s.start_date)}</strong>(${esc(s.weekday_kr)})<div style="font-size:11.5px;color:var(--text-muted)">${esc(s.start_time || "")}</div></td>
                <td style="min-width:120px;"><strong>${esc(s.event_title)}</strong><div style="font-size:11.5px;color:var(--text-muted)">${esc(s.service_type)}</div></td>
                <td class="nowrap" style="min-width:85px;">${esc(s.location || "미정")}</td>
                <td class="nowrap" style="min-width:95px;">${s.preacher_name ? `<strong>${esc(s.preacher_name)} ${esc(s.preacher_title || "")}</strong>` : statusBadge("미배정")}</td>
                <td class="nowrap" style="color:var(--text-muted)">${esc(s.previous_preacher_name || "-")}</td>
                <td style="min-width:170px;">
                  <div><strong>${esc(s.sermon_title || "(제목 미입력)")}</strong></div>
                  <div style="font-size:12px;color:var(--text-secondary)">${esc(s.scripture || "(본문 미입력)")} ${s.series_name ? `· ${esc(s.series_name)}` : ""}</div>
                </td>
                <td class="nowrap" style="font-size:12px;">인도: ${esc(s.leader_name)}<br>기도: ${esc(s.prayer_name)} / 방송: ${esc(s.broadcast_name)}</td>
                <td class="nowrap" style="font-size:12px;">${s.material_submitted ? "제출완료" : `<span style="color:var(--amber);font-weight:700">미제출</span>`} / ${s.bulletin_reflected ? "주보반영" : "대기"}</td>
                <td class="nowrap">${statusBadge(s.status)}</td>
                <td class="nowrap"><button class="btn btn-xs btn-outline" onclick='window._openSermonEdit(${JSON.stringify(s).replace(/'/g, "&#39;")})'>수정</button></td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header"><h3>교역자별 설교 담당 통계</h3></div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead><tr><th>설교자</th><th>총 횟수</th><th>예배 유형별 세부 횟수</th></tr></thead>
          <tbody>
            ${data.stats_by_preacher.map((st) => `
              <tr>
                <td><strong>${esc(st.preacher)}</strong></td>
                <td><strong>${st.total}회</strong></td>
                <td>${Object.entries(st.by_type).map(([k, v]) => `<span class="badge badge-muted" style="margin-right:5px;">${esc(k)} ${v}회</span>`).join("")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>`;

  container.querySelector("#sr-f-preacher").onchange = (e) => { f.preacher_id = e.target.value; window.renderCurrentView(); };
  container.querySelector("#sr-f-type").onchange = (e) => { f.service_type = e.target.value; window.renderCurrentView(); };
  container.querySelector("#sr-f-missing").onchange = (e) => { f.only_missing_material = e.target.checked ? "1" : ""; window.renderCurrentView(); };
  container.querySelector("#btn-import-hwp").onclick = () => window.openHwpSermonImportModal();
};

window.openHwpSermonImportModal = function () {
  let lastParsed = null;
  openModal("한글(.hwp) 교역자 설교 담당배치표 업로드 및 자동 검수", `
    <div id="hwp-import-wrap">
      <div class="alert alert-info" style="font-size:12.5px;">
        교회 행정실에서 받는 분기별 <strong>교역자설교표(.hwp)</strong> 파일을 그대로 올리면 새벽기도회 설교·대기·방송, 수요예배, 목요 복)예배, 토요 노)노숙인봉사, 특별새벽기도회까지 자동 추출하고 HWP 합계표 오류도 함께 검수합니다.
      </div>
      <div class="form-row">
        <div class="form-group"><label>한글 파일(.hwp) 선택 *</label><input id="hwp-file" type="file" accept=".hwp,.hwpx"></div>
        <div class="form-group"><label>기준 연도 (비워두면 파일명에서 자동 인식)</label><input id="hwp-year" type="number" placeholder="예: 2027"></div>
      </div>
      <div id="hwp-preview-area"></div>
    </div>`, (root) => {
    const fileInput = root.querySelector("#hwp-file");
    const preview = root.querySelector("#hwp-preview-area");

    fileInput.onchange = async () => {
      const file = fileInput.files[0];
      if (!file) return;
      preview.innerHTML = `<div class="loading-box">HWP 표 구조를 분석하는 중입니다...</div>`;
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const yearVal = root.querySelector("#hwp-year").value.trim();
          const parsed = await api("/api/sermons/parse-hwp", {
            method: "POST",
            body: { filename: file.name, file_base64: reader.result, year: yearVal ? Number(yearVal) : null },
          });
          lastParsed = { ...parsed, filename: file.name };
          preview.innerHTML = `
            <div class="alert alert-success">
              <strong>${esc(parsed.title)} (${parsed.year}년)</strong> 분석 완료 · 전체 ${parsed.total_entries}건 중 <strong>청년공동체 관련 ${parsed.youth_entries_count}건</strong> 추출됨
            </div>
            ${(parsed.discrepancies || []).length ? `
              <div class="alert alert-danger">
                <strong>⚠ HWP 원본 합계표 불일치 감지 (${parsed.discrepancies.length}건):</strong>
                <ul style="margin:6px 0 0;padding-left:18px;">
                  ${parsed.discrepancies.map((d) => `<li>${esc(d.message)}</li>`).join("")}
                </ul>
              </div>` : `<div class="alert alert-info">HWP 우측 합계표와 실제 배치 횟수가 일치합니다.</div>`}
            <div class="table-wrap" style="max-height:240px;overflow-y:auto;margin-bottom:10px;">
              <table class="data-table">
                <thead><tr><th>청년부 교역자</th><th>HWP 표기(설/방/대)</th><th>실제 추출(설/방/대/평일/노숙인)</th><th>총 관련 일정</th></tr></thead>
                <tbody>
                  ${parsed.youth_summary.map((y) => `
                    <tr>
                      <td class="nowrap"><strong>${esc(y.name)}</strong></td>
                      <td class="nowrap">${y.hwp_declared ? `${y.hwp_declared.sermon}/${y.hwp_declared.broadcast}/${y.hwp_declared.standby}` : "-"}</td>
                      <td class="nowrap">${y.parsed.sermon}/${y.parsed.broadcast}/${y.parsed.standby} (평일예배 ${y.parsed.midweek}, 노숙인 ${y.parsed.homeless})</td>
                      <td class="nowrap"><strong>${y.total_duties}건</strong></td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;" class="modal-actions">
              <label class="inline-check"><input type="checkbox" id="hwp-only-youth" checked> 청년공동체 7인 관련 일정만 반영 (${parsed.youth_entries_count}건)</label>
              <div style="display:flex;gap:8px;">
                <button type="button" class="btn btn-outline" onclick="closeModal()">닫기</button>
                <button type="button" class="btn btn-primary" id="btn-commit-hwp">DB에 일괄 반영 (중복 방지)</button>
              </div>
            </div>`;
          preview.querySelector("#btn-commit-hwp").onclick = async () => {
            const onlyYouth = preview.querySelector("#hwp-only-youth").checked;
            const res = await api("/api/sermons/import-hwp", {
              method: "POST",
              body: { entries: lastParsed.entries, only_youth: onlyYouth, filename: lastParsed.filename },
            });
            closeModal();
            toast(`HWP 설교표 반영 완료 (신규 ${res.created}건, 업데이트 ${res.updated}건)`, "success");
            window.renderCurrentView(true);
          };
        } catch (err) {
          preview.innerHTML = `<div class="alert alert-danger">분석 실패: ${esc(err.message)}</div>`;
        }
      };
      reader.readAsDataURL(file);
    };
  });
};

// =========================================================================
// 5. Worship & Broadcast Duty Assignments (#assignments)
// =========================================================================
window.Views.assignments = async function (container) {
  const data = await api("/api/assignments");
  const roles = (window.AppState.meta && window.AppState.meta.worship_roles) || [];
  const keyRoles = roles.filter((r) => ["예배 인도", "설교", "대표기도", "봉헌", "방송"].includes(r.name));
  const isAdmin = ["system_admin", "lead_pastor"].includes(window.AppState.user.role);

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>방송 및 예배 사역 분장표 (${esc(data.year)}년)</h2>
        <p class="page-subtitle">확정된 배정은 관리자 승인 없이 덮어쓰지 않으며, 자동 배정은 휴가·출장자를 제외하고 반드시 '초안'으로 생성됩니다.</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-primary" onclick="openMonthlyServantsModal()">월별 예배위원 일괄 입력</button>
        ${isAdmin ? `<button class="btn btn-green" id="btn-confirm-drafts">초안 배정 일괄 확정</button>` : ""}
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header"><h3>순번제 자동 배정 초안 생성</h3></div>
        <div class="panel-body">
          ${data.rotations.map((rot) => `
            <div style="border:1px solid var(--border);border-radius:6px;padding:10px 12px;margin-bottom:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <div>
                  <strong>${esc(rot.name)}</strong> <span class="badge badge-info">${esc(rot.role_name)}</span>
                  <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">대상 예배: ${esc(rot.service_type_filter || "전체")} · 직전 연도 마지막: ${esc(rot.last_year_last_name || "미설정")}</div>
                </div>
                <button class="btn btn-sm btn-primary" data-run-rot="${rot.id}">자동 배정 초안 생성</button>
              </div>
            </div>`).join("") || `<div class="empty-state">등록된 순번 규칙이 없습니다.</div>`}
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h3>교역자별 담당 횟수 및 편차 확인</h3>
          <span class="badge ${data.fairness.variance >= 3 ? "badge-warn" : "badge-confirmed"}">최대-최소 편차: ${data.fairness.variance}회</span>
        </div>
        <div class="panel-body flush">
          <table class="data-table">
            <thead><tr><th>교역자</th><th>총 담당</th><th>역할별</th><th>집중(몰림) 경고</th></tr></thead>
            <tbody>
              ${data.fairness.by_user.map((u) => `
                <tr>
                  <td class="nowrap"><strong>${esc(u.name)}</strong></td>
                  <td class="nowrap"><strong>${u.total}회</strong></td>
                  <td style="font-size:12px;">${Object.entries(u.by_role).map(([k, v]) => `${esc(k)} ${v}`).join(", ")}</td>
                  <td>${u.cluster_warnings.length ? `<span class="badge badge-warn">${esc(u.cluster_warnings[0])}</span>` : `<span style="color:var(--text-muted)">양호</span>`}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header"><h3>예배별 담당자 배정표 (셀을 변경하면 즉시 저장·동기화)</h3></div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>날짜</th><th>예배명</th>${keyRoles.map((r) => `<th>${esc(r.name)}</th>`).join("")}</tr>
          </thead>
          <tbody>
            ${data.schedule.map((ws) => {
              const amap = {};
              ws.assignments.forEach((a) => { amap[a.worship_role_id] = a; });
              return `
                <tr>
                  <td style="white-space:nowrap"><strong>${esc(ws.start_date)}</strong>(${esc(ws.weekday_kr)})<div style="font-size:11.5px;color:var(--text-muted)">${esc(ws.start_time || "")}</div></td>
                  <td><strong>${esc(ws.title)}</strong></td>
                  ${keyRoles.map((r) => {
                    const a = amap[r.id];
                    return `
                      <td>
                        <select class="assign-sel" data-ws="${ws.worship_service_id}" data-role="${r.id}" style="min-width:118px;padding:4px 6px;font-size:12.5px;">
                          ${userSelectOptions(a ? a.assignee_id : "", true, "미정", true)}
                        </select>
                        ${a ? `<div style="margin-top:3px;">${statusBadge(a.status)}</div>` : ""}
                      </td>`;
                  }).join("")}
                </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
    </div>`;

  container.querySelectorAll(".assign-sel").forEach((sel) => {
    sel.onchange = async () => {
      try {
        await api("/api/assignments", {
          method: "POST",
          body: {
            worship_service_id: Number(sel.dataset.ws),
            worship_role_id: Number(sel.dataset.role),
            assignee_id: sel.value ? Number(sel.value) : null,
            status: isAdmin ? "확정" : "초안",
            force_overwrite: isAdmin,
          },
        });
        toast("예배 사역 분장이 반영되었습니다.", "success");
        window.renderCurrentView(true);
      } catch (err) {
        toast(err.message, "error");
        window.renderCurrentView(true);
      }
    };
  });

  container.querySelectorAll("[data-run-rot]").forEach((btn) => {
    btn.onclick = async () => {
      const today = new Date();
      const s = formatLocalYMD(today);
      const end = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 30);
      const res = await api(`/api/rotations/${btn.dataset.runRot}/draft`, {
        method: "POST",
        body: { start_date: s, end_date: formatLocalYMD(end) },
      });
      toast(`자동 배정 초안 ${res.drafted.length}건 생성 완료 (기존 확정 ${res.skipped_confirmed.length}건 보호됨)`, "success");
      window.renderCurrentView(true);
    };
  });

  const confirmBtn = container.querySelector("#btn-confirm-drafts");
  if (confirmBtn) {
    confirmBtn.onclick = async () => {
      const res = await api("/api/assignments/confirm-drafts", { method: "POST", body: {} });
      toast(`초안 배정 ${res.confirmed_count}건이 정식 확정되었습니다.`, "success");
      window.renderCurrentView(true);
    };
  }
};
