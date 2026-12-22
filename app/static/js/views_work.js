/* 행정·협업·AI 화면: 주간보고, 예배 큐시트, 양육, 행사/프로젝트, 교역자 일정, 공지, 자료실, AI 목회 비서, 통합 검색, 관리자 설정 */
window.Views = window.Views || {};

// =========================================================================
// 6. Weekly Reports (#reports)
// =========================================================================
window.ReportState = { selectedId: null };

window.Views.reports = async function (container) {
  const listRes = await api("/api/reports");
  const reports = listRes.reports || [];
  if (!reports.some((r) => r.id === window.ReportState.selectedId)) {
    window.ReportState.selectedId = reports.length ? reports[0].id : null;
  }
  let current = null;
  if (window.ReportState.selectedId) {
    try { current = (await api(`/api/reports/${window.ReportState.selectedId}`)).report; } catch (_) {}
  }
  const canApprove = ["system_admin", "lead_pastor"].includes(window.AppState.user.role);
  const formatAttendance = (obj) => {
    if (!obj || typeof obj !== "object") return "";
    return Object.entries(obj).map(([k, v]) => `${k}: ${v}`).join(", ");
  };

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>수원성 청년공동체 주간보고서</h2>
        <p class="page-subtitle">동일 원본에서 주간보고서·담임목사님 A4 보고사항 동시 생성 · 출석/헌금 미입력은 0으로 오인하지 않음 · 확정 스냅샷 보존</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-primary" id="btn-new-report">+ 이번 주 보고서 생성 (지난주 불러오기)</button>
        ${current ? `<a class="btn btn-green" href="/api/reports/${current.id}/senior-brief" target="_blank">담임목사님 A4 보고서 인쇄</a>` : ""}
        ${current ? `<a class="btn btn-outline" href="/api/reports/${current.id}/export-doc" target="_blank">Word(.doc) 출력</a>` : ""}
        ${current ? `<button class="btn btn-outline" onclick="window.print()">전체 인쇄 / PDF</button>` : ""}
      </div>
    </div>

    <div class="reports-layout">
      <div class="panel no-print">
        <div class="panel-header"><h3>보고서 목록 (${reports.length})</h3></div>
        <div class="panel-body flush">
          ${reports.map((r) => `
            <div style="padding:10px 12px;border-bottom:1px solid var(--border);cursor:pointer;background:${current && current.id === r.id ? "var(--navy-soft)" : "#fff"}"
                 onclick="window.ReportState.selectedId=${r.id};renderCurrentView()">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>${esc(r.report_week_start)} 주간</strong>
                ${statusBadge(r.status)}
              </div>
              <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">${esc(r.author_name)} ${esc(r.author_title)} · ${esc(r.department_name || "-")} · v${r.version}</div>
            </div>`).join("") || `<div class="empty-state">작성된 보고서가 없습니다.</div>`}
        </div>
      </div>

      <div class="panel">
        ${!current ? `<div class="empty-state">왼쪽 목록에서 주간보고서를 선택하거나 새로 생성하세요.</div>` : `
          <div class="panel-header">
            <div>
              <h3>${esc(current.report_week_start)} ~ ${esc(current.report_week_end)} 주간보고 (${esc(current.author_name)} ${esc(current.author_title)})</h3>
              <span style="font-size:12px;color:var(--text-muted)">상태: ${statusBadge(current.status)} · 버전 v${current.version} ${current.confirmed_at ? `· 확정시점 스냅샷 보존됨(${esc(current.confirmed_at.slice(0, 16))})` : ""}</span>
            </div>
            <div style="display:flex;gap:6px;" class="no-print">
              ${current.status !== "최종 확정" ? `<button class="btn btn-sm btn-outline" data-save-report="작성 중">임시저장</button>` : ""}
              ${current.status !== "최종 확정" ? `<button class="btn btn-sm btn-primary" data-save-report="제출 완료">제출</button>` : ""}
              ${canApprove && current.status !== "최종 확정" ? `<button class="btn btn-sm btn-green" data-save-report="최종 확정">최종 확정 (스냅샷 고정)</button>` : ""}
            </div>
          </div>
          <div class="panel-body">
            ${current.status === "최종 확정" ? `<div class="alert alert-success">이 주간보고서는 최종 확정되어 확정 시점의 일정과 내용이 스냅샷으로 영구 보존됩니다. 이후 캘린더가 변경되어도 본 보고서는 변하지 않습니다.</div>` : ""}
            <form id="report-editor-form">
              <div style="margin-bottom:14px;">
                <label style="font-weight:700;font-size:13px;color:var(--navy);display:block;margin-bottom:6px;">1. 주일 출석 상황 (미입력은 빈칸 유지, 0으로 자동 치환하지 않음)</label>
                <div class="table-wrap">
                  <table class="data-table">
                    <thead><tr><th>구분</th><th>재적</th><th>온라인 예배</th><th>대면 예배</th><th>순모임 출석</th></tr></thead>
                    <tbody>
                      ${["미션공동체", "비전공동체", "드림공동체", "전체행정팀", "재정부", "새가족부"].map((grp) => {
                        const rowObj = (current.attendance_matrix && current.attendance_matrix[grp]) || {};
                        return `<tr>
                          <td class="nowrap"><strong>${grp}</strong></td>
                          ${["재적", "온라인 예배", "대면 예배", "순모임 출석"].map((col) => {
                            const v = rowObj[col] !== undefined && rowObj[col] !== null ? rowObj[col] : "";
                            return `<td><input type="number" min="0" class="matrix-input att-cell" data-grp="${grp}" data-col="${col}" value="${esc(v)}" placeholder="-" ${current.status === "최종 확정" ? "readonly" : ""}></td>`;
                          }).join("")}
                        </tr>`;
                      }).join("")}
                      <tr style="background:#F0F7FF;font-weight:700;">
                        <td>합계</td>
                        ${["재적", "온라인 예배", "대면 예배", "순모임 출석"].map((col) => {
                          const tv = current.attendance_totals ? current.attendance_totals[col] : null;
                          return `<td style="text-align:right;">${tv !== null && tv !== undefined ? `${tv}명` : "미입력"}</td>`;
                        }).join("")}
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>

              <div style="margin-bottom:14px;">
                <label style="font-weight:700;font-size:13px;color:var(--navy);display:block;margin-bottom:6px;">2. 헌금 현황 (원 · 미입력 빈칸 유지)</label>
                <div class="form-row-3" style="grid-template-columns:repeat(5,minmax(0,1fr));">
                  ${["주일헌금", "십일조", "감사헌금", "사랑의 헌금"].map((k) => {
                    const ov = current.offerings && current.offerings[k] !== undefined && current.offerings[k] !== null ? current.offerings[k] : "";
                    return `<div class="form-group"><label>${k}</label><input type="number" min="0" class="off-cell" data-off="${k}" value="${esc(ov)}" placeholder="미입력" ${current.status === "최종 확정" ? "readonly" : ""}></div>`;
                  }).join("")}
                  <div class="form-group"><label>합계</label><input type="text" readonly value="${current.offerings_total !== null && current.offerings_total !== undefined ? Number(current.offerings_total).toLocaleString() + "원" : "미입력"}"></div>
                </div>
              </div>

              <div class="form-row">
                <div class="form-group">
                  <label>출석 요약 메모 (선택)</label>
                  <input name="attendance_raw" type="text" value="${esc(formatAttendance(current.attendance))}" ${current.status === "최종 확정" ? "readonly" : ""}>
                </div>
                <div class="form-group">
                  <label>심방 건수 (디모데·수료자 합계 · 대시보드에는 건수만 공유)</label>
                  <input name="visitation_count" type="number" min="0" value="${current.visitation_count || 0}" ${current.status === "최종 확정" ? "readonly" : ""}>
                </div>
              </div>
              <div class="form-group"><label>중앙 및 전체 공동체 보고사항</label><textarea name="central_report" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.central_report || "")}</textarea></div>
              <div class="form-group"><label>지난주 사역 보고</label><textarea name="last_week_summary" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.last_week_summary || "")}</textarea></div>
              <div class="form-group"><label>이번 주 사역 계획</label><textarea name="this_week_plan" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.this_week_plan || "")}</textarea></div>
              <div class="form-row">
                <div class="form-group"><label>회의 내용 및 결정사항 (@이름 호출 가능)</label><textarea name="meeting_decisions" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.meeting_decisions || "")}</textarea></div>
                <div class="form-group"><label>교역자 전달사항 (@이름 호출 가능)</label><textarea name="staff_notices" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.staff_notices || "")}</textarea></div>
              </div>
              <div class="form-row">
                <div class="form-group"><label>주요 행사 준비 현황</label><textarea name="events_progress" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.events_progress || "")}</textarea></div>
                <div class="form-group"><label>양육 진행 현황</label><textarea name="education_progress" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.education_progress || "")}</textarea></div>
              </div>
              <div class="form-row-3">
                <div class="form-group"><label>새가족 현황</label><textarea name="newcomers_notes" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.newcomers_notes || "")}</textarea></div>
                <div class="form-group"><label>사역팀 현황</label><textarea name="ministry_teams_notes" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.ministry_teams_notes || "")}</textarea></div>
                <div class="form-group"><label>비전트립 / 단기선교</label><textarea name="mission_notes" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.mission_notes || "")}</textarea></div>
              </div>
              <div class="form-group"><label>논의 및 협조 요청사항</label><textarea name="cooperation_requests" ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.cooperation_requests || "")}</textarea></div>

              <div style="margin:12px 0;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:6px;">
                <strong style="font-size:12.5px;color:var(--navy);">연결된 주간 캘린더 일정 (${(current.linked_events || []).length}건 ${current.status === "최종 확정" ? "· 확정 시점 스냅샷" : "· 실시간 연동"})</strong>
                <ul style="margin:6px 0 0;padding-left:18px;font-size:12.5px;">
                  ${(current.linked_events || []).map((ev) => `<li>${esc(ev.start_date)} ${esc(ev.start_time || "")} · <strong>${esc(ev.title)}</strong> (${esc(ev.location || "미정")})</li>`).join("") || `<li>연결된 일정 없음</li>`}
                </ul>
              </div>

              ${current.can_view_restricted_notes ? `
                <div class="restricted-box">
                  <div style="font-weight:700;color:#9D174D;font-size:12.5px;margin-bottom:6px;">제한 열람 영역 (심방·상담·가정사·건강 등 민감 목회 기록 — 작성자 및 별도 권한자만 열람)</div>
                  <textarea name="restricted_pastoral_notes" placeholder="민감한 심방/상담 내용은 반드시 이곳에만 기록하세요." ${current.status === "최종 확정" ? "readonly" : ""}>${esc(current.restricted_pastoral_notes || "")}</textarea>
                </div>` : `
                <div class="restricted-box" style="font-size:12.5px;color:#9D174D;">
                  <strong>제한 열람 영역 보호됨:</strong> 이 보고서의 민감 심방/상담 상세 내용은 열람 권한이 부여된 담당자에게만 공개됩니다. (심방 건수: ${current.visitation_count || 0}건)
                </div>`}
            </form>
          </div>`}
      </div>
    </div>`;

  const newBtn = container.querySelector("#btn-new-report");
  if (newBtn) {
    newBtn.onclick = async () => {
      const res = await api("/api/reports", { method: "POST", body: { load_previous: true } });
      window.ReportState.selectedId = res.report.id;
      toast("지난주 보고 내용과 미완료 업무를 불러와 새 주간보고서를 생성했습니다.", "success");
      window.renderCurrentView(true);
    };
  }

  container.querySelectorAll("[data-save-report]").forEach((btn) => {
    btn.onclick = async () => {
      const form = container.querySelector("#report-editor-form");
      const fd = new FormData(form);
      let att = {};
      const rawAtt = (fd.get("attendance_raw") || "").trim();
      try {
        att = JSON.parse(rawAtt);
      } catch (_) {
        rawAtt.split(",").forEach((pair) => {
          const [k, v] = pair.split(":").map((x) => x.trim());
          if (k) att[k] = isNaN(Number(v)) ? (v || "") : Number(v);
        });
      }
      const attMatrix = {};
      form.querySelectorAll(".att-cell").forEach((inp) => {
        const g = inp.dataset.grp, c = inp.dataset.col, rawV = inp.value.trim();
        attMatrix[g] = attMatrix[g] || {};
        attMatrix[g][c] = rawV === "" ? null : Number(rawV);
      });
      const offerings = {};
      form.querySelectorAll(".off-cell").forEach((inp) => {
        const rawV = inp.value.trim();
        offerings[inp.dataset.off] = rawV === "" ? null : Number(rawV);
      });
      const body = {
        status: btn.dataset.saveReport,
        version: current.version,
        attendance: att,
        attendance_matrix: attMatrix,
        offerings,
        central_report: fd.get("central_report"),
        meeting_decisions: fd.get("meeting_decisions"),
        staff_notices: fd.get("staff_notices"),
        visitation_count: Number(fd.get("visitation_count") || 0),
        last_week_summary: fd.get("last_week_summary"),
        this_week_plan: fd.get("this_week_plan"),
        events_progress: fd.get("events_progress"),
        education_progress: fd.get("education_progress"),
        newcomers_notes: fd.get("newcomers_notes"),
        ministry_teams_notes: fd.get("ministry_teams_notes"),
        mission_notes: fd.get("mission_notes"),
        cooperation_requests: fd.get("cooperation_requests"),
      };
      if (current.can_view_restricted_notes) {
        body.restricted_pastoral_notes = fd.get("restricted_pastoral_notes");
      }
      try {
        await api(`/api/reports/${current.id}`, { method: "PUT", body });
        toast(`주간보고서가 '${btn.dataset.saveReport}' 상태로 저장되었습니다.`, "success");
        window.renderCurrentView(true);
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
};

// =========================================================================
// 7. Worship Cuesheets (#cuesheets) - 4 Role-Filtered Views + Auto Time Calc
// =========================================================================
window.CueState = { selectedId: null, roleView: "all" };

window.Views.cuesheets = async function (container) {
  const listRes = await api("/api/cuesheets");
  const list = listRes.cuesheets || [];
  if (!window.CueState.selectedId && list.length) window.CueState.selectedId = list[0].id;

  let cs = null;
  let outputs = null;
  if (window.CueState.selectedId) {
    try {
      cs = (await api(`/api/cuesheets/${window.CueState.selectedId}?view=${window.CueState.roleView}`)).cuesheet;
      outputs = await api(`/api/worship/${cs.worship_service_id}/outputs`);
    } catch (_) {}
  }

  const rv = window.CueState.roleView;
  const colsByRole = {
    all: ["location_note", "lighting_cue", "broadcast_cue", "screen_caption", "special_notes"],
    pastor: ["location_note", "leader_script", "special_notes"],
    broadcast: ["location_note", "lighting_cue", "broadcast_cue", "screen_caption", "audio_cue", "camera_cue"],
    praise: ["praise_notes", "audio_cue", "location_note"],
    leader: ["leader_script", "content", "location_note", "special_notes"],
  };
  const colLabels = {
    content: "세부 내용", leader_script: "인도자 멘트", broadcast_cue: "준비/방송 지시",
    screen_caption: "화면/자막", audio_cue: "음향 지시", media_cue: "영상/음원",
    praise_notes: "찬양팀 준비", movement_notes: "이동 동선", special_notes: "비고 사항",
    location_note: "위치", lighting_cue: "조명", camera_cue: "카메라",
  };
  const activeCols = colsByRole[rv] || colsByRole.all;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>예배 큐시트 관리</h2>
        <p class="page-subtitle">단일 큐시트 원본으로 교역자용·방송실용·찬양팀용·진행자용 맞춤 화면 제공 · 설교/담당자/시작시간 자동 연동</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;" class="no-print">
        <button class="btn btn-primary" id="btn-create-cs">+ 예배 큐시트 생성/복제</button>
        ${cs ? `<a class="btn btn-outline" href="/api/cuesheets/${cs.id}/export?format=print" target="_blank" rel="noopener">큐시트 인쇄 / PDF</a>` : ""}
        ${cs ? `<a class="btn btn-green" href="/api/cuesheets/${cs.id}/export?format=word" download>Word(.doc) 다운로드</a>` : ""}
      </div>
    </div>

    <div class="toolbar no-print">
      <select id="cs-select" style="width:auto;min-width:280px;">
        ${list.map((c) => `<option value="${c.id}" ${cs && cs.id === c.id ? "selected" : ""}>${esc(c.start_date)}(${esc(c.weekday_kr)}) ${esc(c.title)} [${esc(c.status)}]</option>`).join("")}
      </select>
      <div class="pill-tabs">
        ${[["all", "전체 보기"], ["pastor", "교역자용"], ["broadcast", "방송실용"], ["praise", "찬양팀용"], ["leader", "예배 진행자용"]].map(([k, lbl]) =>
          `<button class="pill-tab ${rv === k ? "active" : ""}" onclick="window.CueState.roleView='${k}';renderCurrentView()">${lbl}</button>`
        ).join("")}
      </div>
    </div>

    ${!cs ? `<div class="panel"><div class="empty-state">등록된 예배 큐시트가 없습니다.</div></div>` : `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h3>${esc(cs.title)} ${statusBadge(cs.status)} <span class="badge ${cs.publish_stage === "배포 완료" ? "badge-confirmed" : "badge-info"}">${esc(cs.publish_stage || "작업본")}</span> <span class="badge badge-muted">v${cs.version}</span></h3>
            <div style="font-size:12.5px;color:var(--text-secondary);margin-top:3px;">
              <strong>일시·장소:</strong> ${esc(cs.start_date)}(${esc(cs.weekday_kr)}) <strong>${esc(cs.start_time || "13:30")} ~ ${esc(cs.estimated_end_time || "")} (총 ${cs.total_duration_minutes || 0}분)</strong> · ${esc(cs.location || "본당")} &nbsp;|&nbsp;
              <strong>설교:</strong> ${esc(cs.preacher_name || "미정")} (${esc(cs.sermon_title || "제목 미입력")} / ${esc(cs.scripture || "본문 미입력")}) &nbsp;|&nbsp;
              <strong>인도:</strong> ${esc(cs.live_roles["예배 인도"] || "미정")} · <strong>기도:</strong> ${esc(cs.live_roles["대표기도"] || "미정")} · <strong>봉헌:</strong> ${esc(cs.live_roles["봉헌"] || "미정")}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;" class="no-print">
            <button class="btn btn-sm btn-outline" id="btn-cs-add-row">+ 순서 추가</button>
            <button class="btn btn-sm btn-primary" id="btn-cs-save">저장 (시간 자동재계산)</button>
            <button class="btn btn-sm btn-green" id="btn-cs-publish">배포본 확정(스냅샷)</button>
          </div>
        </div>
        ${outputs && outputs.rules && outputs.rules.alerts.length ? `
          <div style="padding:10px 16px 0;">
            ${outputs.rules.alerts.map((al) => `<div class="alert alert-warn" style="margin-bottom:8px;"><strong>${esc(al.label)}</strong> — ${esc(al.detail)}</div>`).join("")}
          </div>` : ""}
        <div class="panel-body flush table-wrap">
          <table class="data-table" id="cs-table">
            <thead>
              <tr>
                <th style="width:48px;">순서</th>
                <th style="width:108px;">Time</th>
                <th style="width:58px;">R/T</th>
                <th style="min-width:140px;">예배 순서</th>
                <th style="min-width:105px;">담당자</th>
                ${activeCols.map((c) => `<th>${colLabels[c]}</th>`).join("")}
                <th class="no-print" style="width:72px;">이동</th>
              </tr>
            </thead>
            <tbody>
              ${cs.items.map((it, idx) => `
                <tr data-cs-idx="${idx}" class="${it.is_modified_after_confirm ? "row-modified" : ""}">
                  <td class="nowrap"><strong>${idx + 1}</strong> ${it.is_modified_after_confirm ? `<span class="badge badge-warn">수정</span>` : ""}</td>
                  <td class="nowrap"><strong>${esc(it.computed_start_time)}~${esc(it.computed_end_time || "")}</strong></td>
                  <td><input type="number" class="cs-dur" value="${it.duration_minutes}" min="1" style="width:52px;padding:3px 5px;"></td>
                  <td>
                    <input type="text" class="cs-title" value="${esc(it.item_title)}" style="padding:4px 6px;">
                    ${it.live_sermon_info ? `<div style="font-size:11.5px;color:var(--green);margin-top:2px;">말씀: ${esc(it.live_sermon_info)}</div>` : ""}
                  </td>
                  <td class="nowrap"><strong>${esc(it.resolved_assignee)}</strong>${it.role_link ? `<div style="font-size:11px;color:var(--text-muted)">[${esc(it.role_link)} 연동]</div>` : ""}</td>
                  ${activeCols.map((c) => `<td><input type="text" class="cs-field cs-table-input" data-field="${c}" value="${esc(it[c] || "")}" style="padding:4px 6px;font-size:12.5px;"></td>`).join("")}
                  <td class="no-print" style="white-space:nowrap;">
                    <button class="btn btn-xs btn-ghost" data-move="${idx}" data-dir="-1">▲</button>
                    <button class="btn btn-xs btn-ghost" data-move="${idx}" data-dir="1">▼</button>
                  </td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
        <div class="panel-body" style="border-top:1px solid var(--border);">
          <div class="form-group">
            <label>교회 광고 및 전달사항</label>
            <textarea id="cs-ann-text">${esc(cs.announcements_text || "")}</textarea>
          </div>
          ${cs.versions && cs.versions.length ? `
            <div style="font-size:12px;color:var(--text-muted);">
              <strong>이전 버전 이력:</strong> ${cs.versions.map((v) => `<span class="badge badge-muted" style="margin-right:4px;">v${v.version_no} (${esc(v.created_by_name || "")} · ${esc(v.created_at.slice(5, 16))})</span>`).join("")}
            </div>` : ""}
        </div>
      </div>

      ${outputs ? `
        <div class="panel no-print">
          <div class="panel-header">
            <h3>자동 검수 결과 (14개 운영 규칙 점검 · 경고 ${outputs.audit.issue_count}건)</h3>
            <span class="badge ${outputs.audit.high_count ? "badge-danger" : (outputs.audit.issue_count ? "badge-warn" : "badge-confirmed")}">${outputs.audit.issue_count === 0 ? "모든 검수 통과" : `확인 필요 ${outputs.audit.issue_count}건`}</span>
          </div>
          <div class="panel-body">
            ${(outputs.audit.issues || []).map((iss) => `
              <div class="alert ${iss.severity === "high" ? "alert-danger" : "alert-warn"}" style="margin-bottom:8px;">
                <strong>${esc(iss.title)}</strong>: ${esc(iss.detail)}
              </div>`).join("")}
            <div style="font-size:12px;color:var(--green-dark);">통과 항목: ${(outputs.audit.passed || []).map((p) => `<span class="badge badge-confirmed" style="margin:2px;">✓ ${esc(p)}</span>`).join("")}</div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-header">
            <h3>2페이지: 광고 멘트 · 주보 · 영상 자막 3열 비교표</h3>
            <a href="#ads" class="btn btn-xs btn-outline no-print">광고관리 편집 →</a>
          </div>
          <div class="panel-body flush table-wrap">
            <table class="data-table">
              <thead><tr><th>번호</th><th>광고 제목</th><th>구두광고 멘트</th><th>주보 문안</th><th>영상 자막</th></tr></thead>
              <tbody>
                ${(outputs.comparison_rows || []).map((row) => `
                  <tr>
                    <td class="nowrap"><strong>${row.number || "-"}</strong></td>
                    <td class="nowrap"><strong>${esc(row.title)}</strong></td>
                    <td style="white-space:pre-wrap;font-size:12.5px;">${esc(row.oral_text)}</td>
                    <td style="white-space:pre-wrap;font-size:12.5px;">${esc(row.bulletin_text)}</td>
                    <td style="white-space:pre-wrap;font-size:12.5px;">${esc(row.video_text)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="panel no-print">
          <div class="panel-header"><h3>카카오톡 공유자료 원클릭 생성 (B. 주보팀 · C. 영상팀 · D. 구두원고 · E. 예배준비방)</h3></div>
          <div class="panel-body">
            <div class="grid-2">
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>E. 예배준비방 공유자료 (설교·이번주/다음주 위원·화면·특이사항)</strong>
                  <button class="btn btn-xs btn-green" id="copy-prep-btn">카톡 복사</button>
                </div>
                <pre class="share-pre" id="pre-prep-share">${esc(outputs.prep_room_share_text)}</pre>
              </div>
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>B. 주보 제작팀 공유자료</strong>
                  <button class="btn btn-xs btn-primary" id="copy-bul-btn">카톡 복사</button>
                </div>
                <pre class="share-pre" id="pre-bul-share">${esc(outputs.bulletin_share_text)}</pre>
              </div>
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>C. 영상·방송팀 자막 공유자료 (● 형식)</strong>
                  <button class="btn btn-xs btn-primary" id="copy-vid-btn">카톡 복사</button>
                </div>
                <pre class="share-pre" id="pre-vid-share">${esc(outputs.video_share_text)}</pre>
              </div>
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>D. 구두광고 낭독 원고</strong>
                  <button class="btn btn-xs btn-outline" id="copy-oral-btn">카톡 복사</button>
                </div>
                <pre class="share-pre" id="pre-oral-share">${esc(outputs.oral_script_text)}</pre>
              </div>
            </div>
            ${(() => {
              const imgAds = (outputs.comparison_rows || []).filter((r) => r.media_url && r.media_url.startsWith("/api/uploads/"));
              if (!imgAds.length) return "";
              return `<div class="ad-gallery-strip">
                <strong style="font-size:13px;">첨부 광고 이미지 모아보기 (${imgAds.length}건 · 방송실·주보팀 원본 다운로드)</strong>
                <div class="ad-gallery-grid">
                  ${imgAds.map((r) => `
                    <div class="ad-gallery-item">
                      <img src="${esc(r.media_url)}" alt="${esc(r.title)}" onclick='openImageLightbox(${JSON.stringify(r.media_url)}, ${JSON.stringify(r.title)})'>
                      <div class="ad-gallery-meta">
                        <strong style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.title)}</strong>
                        <a class="btn btn-xs btn-green" href="${esc(r.media_url)}?download=1" download>다운로드</a>
                      </div>
                    </div>`).join("")}
                </div>
              </div>`;
            })()}
          </div>
        </div>` : ""}`}
  `;

  const csSel = container.querySelector("#cs-select");
  if (csSel) csSel.onchange = (e) => { window.CueState.selectedId = Number(e.target.value); window.renderCurrentView(); };

  const collectItems = () => {
    if (!cs) return [];
    const cloned = cs.items.map((x) => ({ ...x }));
    container.querySelectorAll("#cs-table tbody tr").forEach((tr) => {
      const idx = Number(tr.dataset.csIdx);
      cloned[idx].duration_minutes = Number(tr.querySelector(".cs-dur").value || 5);
      cloned[idx].item_title = tr.querySelector(".cs-title").value;
      tr.querySelectorAll(".cs-field").forEach((inp) => { cloned[idx][inp.dataset.field] = inp.value; });
    });
    return cloned;
  };

  const saveCs = async (newStatus = null) => {
    const items = collectItems();
    try {
      await api(`/api/cuesheets/${cs.id}`, {
        method: "PUT",
        body: {
          version: cs.version,
          status: newStatus || cs.status,
          announcements_text: container.querySelector("#cs-ann-text").value,
          items,
          change_summary: newStatus ? `큐시트 ${newStatus}` : "큐시트 순서/내용 수정",
        },
      });
      toast("예배 큐시트가 저장되고 예정 시각이 자동 재계산되었습니다.", "success");
      window.renderCurrentView(true);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  if (cs) {
    container.querySelector("#btn-cs-save").onclick = () => saveCs(null);
    const pubBtn = container.querySelector("#btn-cs-publish");
    if (pubBtn) {
      pubBtn.onclick = async () => {
        await api(`/api/cuesheets/${cs.id}/publish`, { method: "POST" });
        toast("배포본 스냅샷이 확정되었습니다. 이후 작업본을 수정해도 배포본은 보존됩니다.", "success");
        window.renderCurrentView(true);
      };
    }
    if (outputs) {
      const bindCopy = (id, text, lbl) => { const b = container.querySelector(id); if (b) b.onclick = () => copyTextToClipboard(text, lbl); };
      bindCopy("#copy-prep-btn", outputs.prep_room_share_text, "예배준비방 공유자료");
      bindCopy("#copy-bul-btn", outputs.bulletin_share_text, "주보 제작팀 공유자료");
      bindCopy("#copy-vid-btn", outputs.video_share_text, "영상·방송팀 공유자료");
      bindCopy("#copy-oral-btn", outputs.oral_script_text, "구두광고 원고");
    }
    container.querySelector("#btn-cs-add-row").onclick = async () => {
      const items = collectItems();
      items.push({ duration_minutes: 5, item_title: "새 순서", assignee_name: "", role_link: "", content: "" });
      await api(`/api/cuesheets/${cs.id}`, { method: "PUT", body: { version: cs.version, items } });
      window.renderCurrentView(true);
    };
    container.querySelectorAll("[data-move]").forEach((btn) => {
      btn.onclick = async () => {
        const items = collectItems();
        const i = Number(btn.dataset.move), dir = Number(btn.dataset.dir);
        const j = i + dir;
        if (j < 0 || j >= items.length) return;
        [items[i], items[j]] = [items[j], items[i]];
        await api(`/api/cuesheets/${cs.id}`, { method: "PUT", body: { version: cs.version, items, change_summary: "순서 이동" } });
        window.renderCurrentView(true);
      };
    });
  }

  container.querySelector("#btn-create-cs").onclick = async () => {
    const sres = await api("/api/sermons");
    const wsOptions = (sres.sermons || []).map((s) => `<option value="${s.worship_service_id}">${esc(s.start_date)} ${esc(s.event_title)}</option>`).join("");
    openModal("예배 큐시트 생성 / 지난주 복제", `
      <form id="cs-new-form">
        <div class="form-group"><label>대상 예배 일정 *</label><select name="worship_service_id" required>${wsOptions}</select></div>
        <div class="form-group"><label>기존 큐시트 복제 (선택)</label>
          <select name="clone_from_id"><option value="">기본 예배 템플릿 사용</option>${list.map((c) => `<option value="${c.id}">복제: ${esc(c.title)}</option>`).join("")}</select>
        </div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">생성</button></div>
      </form>`, (root) => {
      root.querySelector("#cs-new-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const res = await api("/api/cuesheets", { method: "POST", body: { worship_service_id: Number(fd.get("worship_service_id")), clone_from_id: fd.get("clone_from_id") ? Number(fd.get("clone_from_id")) : null } });
        window.CueState.selectedId = res.cuesheet.id;
        closeModal();
        toast("큐시트가 생성되었습니다.", "success");
        window.renderCurrentView(true);
      };
    });
  };
};

// =========================================================================
// 8. Education Programs (#education)
// =========================================================================
window.Views.education = async function (container) {
  const res = await api("/api/education");
  const progs = res.programs || [];

  container.innerHTML = `
    <div class="page-header">
      <div><h2>양육 과정 관리</h2><p class="page-subtitle">회차 등록 시 통합 캘린더와 담당 교역자 개인 일정에 자동 반영됩니다.</p></div>
      <button class="btn btn-primary" id="btn-add-edu">+ 새 양육 과정</button>
    </div>
    ${progs.map((p) => `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h3>${esc(p.title)} ${esc(p.cohort)} <span class="badge badge-info">${esc(p.semester)}</span> ${statusBadge(p.status)}</h3>
            <div style="font-size:12px;color:var(--text-muted);">담당: ${esc(p.lead_name || "미정")} · 장소: ${esc(p.location || "미정")} · 대상: ${esc(p.target_audience || "-")} · 교재: ${esc(p.materials || "-")}</div>
          </div>
          <button class="btn btn-sm btn-outline" data-add-sess="${p.id}">+ 회차 추가 (캘린더 자동 연동)</button>
        </div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>회차</th><th>날짜/시간</th><th>강의 제목</th><th>강사</th><th>장소</th><th>상태</th><th>출석</th><th></th></tr></thead>
            <tbody>
              ${(p.sessions || []).map((s) => `
                <tr>
                  <td><strong>${s.session_no}회차</strong></td>
                  <td>${esc(s.start_date || "-")} ${esc(s.start_time || "")}</td>
                  <td><strong>${esc(s.lecture_title)}</strong></td>
                  <td>${esc(s.instructor_name || "-")}</td>
                  <td>${esc(s.location || p.location || "-")}</td>
                  <td>${statusBadge(s.status)}</td>
                  <td>${s.attendance_count || 0}명</td>
                  <td><button class="btn btn-xs btn-outline" data-cancel-sess="${s.id}">휴강 처리</button></td>
                </tr>`).join("") || `<tr><td colspan="8" class="empty-state">등록된 회차가 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>`).join("") || `<div class="panel"><div class="empty-state">등록된 양육 과정이 없습니다.</div></div>`}`;

  container.querySelector("#btn-add-edu").onclick = () => {
    openModal("새 양육 과정 등록", `
      <form id="edu-form">
        <div class="form-row"><div class="form-group"><label>과정명 *</label><input name="title" required placeholder="예: 제자양육, 새가족 교육"></div><div class="form-group"><label>기수 / 학기</label><input name="cohort" placeholder="예: 2기"></div></div>
        <div class="form-row"><div class="form-group"><label>담당 교역자</label><select name="lead_user_id">${userSelectOptions(window.AppState.user.id)}</select></div><div class="form-group"><label>장소</label><input name="location" placeholder="예: 교육관 301호"></div></div>
        <div class="form-row"><div class="form-group"><label>시작일</label><input name="start_date" type="date"></div><div class="form-group"><label>종료일</label><input name="end_date" type="date"></div></div>
        <div class="form-group"><label>대상 및 교재</label><input name="materials" placeholder="교재 및 대상 안내"></div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">등록</button></div>
      </form>`, (root) => {
      root.querySelector("#edu-form").onsubmit = async (e) => {
        e.preventDefault();
        await api("/api/education", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
        closeModal(); toast("양육 과정이 등록되었습니다.", "success"); window.renderCurrentView(true);
      };
    });
  };
  container.querySelectorAll("[data-add-sess]").forEach((b) => {
    b.onclick = () => openModal("양육 회차 추가", `
      <form id="sess-form">
        <div class="form-row"><div class="form-group"><label>회차 번호</label><input name="session_no" type="number" value="1" required></div><div class="form-group"><label>날짜 *</label><input name="start_date" type="date" required></div></div>
        <div class="form-row"><div class="form-group"><label>시작 시간</label><input name="start_time" type="time" value="10:30"></div><div class="form-group"><label>종료 시간</label><input name="end_time" type="time" value="12:00"></div></div>
        <div class="form-group"><label>강의 제목 *</label><input name="lecture_title" required></div>
        <div class="form-group"><label>강사</label><input name="instructor_name" value="${esc(window.AppState.user.name)} ${esc(window.AppState.user.title)}"></div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">추가 및 캘린더 등록</button></div>
      </form>`, (root) => {
      root.querySelector("#sess-form").onsubmit = async (e) => {
        e.preventDefault();
        await api(`/api/education/${b.dataset.addSess}/sessions`, { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
        closeModal(); toast("회차가 등록되고 통합 캘린더에 자동 반영되었습니다.", "success"); window.renderCurrentView(true);
      };
    });
  });
  container.querySelectorAll("[data-cancel-sess]").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/education/sessions/${b.dataset.cancelSess}`, { method: "PUT", body: { status: "휴강" } });
      toast("휴강 처리되었으며 연동 일정에도 반영되었습니다.", "success");
      window.renderCurrentView(true);
    };
  });
};

// =========================================================================
// 9. Projects & Events (#projects)
// =========================================================================
window.Views.projects = async function (container) {
  const res = await api("/api/projects");
  const projs = res.projects || [];
  container.innerHTML = `
    <div class="page-header">
      <div><h2>행사 및 프로젝트 관리</h2><p class="page-subtitle">수련회·비전트립·특별행사 기획, 체크리스트 및 통합 캘린더 연동</p></div>
      <button class="btn btn-primary" id="btn-add-proj">+ 새 행사/프로젝트</button>
    </div>
    ${projs.map((p) => `
      <div class="panel">
        <div class="panel-header">
          <div>
            <h3>${esc(p.title)} <span class="badge badge-info">${esc(p.category)}</span> ${statusBadge(p.status)}</h3>
            <div style="font-size:12px;color:var(--text-muted);">기간: ${esc(p.start_date || "-")} ~ ${esc(p.end_date || "-")} · 담당: ${esc(p.lead_name || "-")} · 진행률: <strong>${p.progress_pct}%</strong></div>
          </div>
          <button class="btn btn-sm btn-outline" data-add-task="${p.id}">+ 준비 업무 추가</button>
        </div>
        <div class="panel-body">
          <div class="grid-2" style="margin-bottom:12px;font-size:13px;">
            <div><strong>기획 의도:</strong> ${esc(p.purpose || "-")}</div>
            <div><strong>예산 개요:</strong> ${esc(p.budget_summary || "-")}</div>
            <div><strong>리스크 / 유의사항:</strong> ${esc(p.risk_notes || "-")}</div>
            <div><strong>기대 효과:</strong> ${esc(p.expected_outcomes || "-")}</div>
          </div>
          <table class="data-table">
            <thead><tr><th>준비 업무</th><th>담당자</th><th>마감일</th><th>중요도</th><th>상태</th></tr></thead>
            <tbody>
              ${(p.tasks || []).map((t) => `
                <tr>
                  <td><strong>${esc(t.title)}</strong></td>
                  <td>${esc(t.assignee_name || "미정")}</td>
                  <td>${esc(t.due_date || "-")}</td>
                  <td>${statusBadge(t.priority)}</td>
                  <td><button class="btn btn-xs ${t.status === "완료" ? "btn-green" : "btn-outline"}" data-ptask="${t.id}" data-cur="${esc(t.status)}">${esc(t.status)}</button></td>
                </tr>`).join("") || `<tr><td colspan="5" class="empty-state">등록된 준비 업무가 없습니다.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>`).join("")}`;

  container.querySelector("#btn-add-proj").onclick = () => openModal("새 행사/프로젝트 등록", `
    <form id="proj-form">
      <div class="form-row"><div class="form-group"><label>행사명 *</label><input name="title" required></div><div class="form-group"><label>분류</label><select name="category"><option>수련회</option><option>비전트립</option><option>MT</option><option>특별행사</option></select></div></div>
      <div class="form-row"><div class="form-group"><label>시작일</label><input name="start_date" type="date"></div><div class="form-group"><label>종료일</label><input name="end_date" type="date"></div></div>
      <div class="form-group"><label>기획 의도 및 방향</label><textarea name="purpose"></textarea></div>
      <div class="form-row"><div class="form-group"><label>예산 개요</label><input name="budget_summary"></div><div class="form-group"><label>유의사항/리스크</label><input name="risk_notes"></div></div>
      <div style="text-align:right;"><button class="btn btn-primary" type="submit">등록</button></div>
    </form>`, (root) => {
    root.querySelector("#proj-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/projects", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
      closeModal(); toast("프로젝트가 등록되고 통합 일정에 연동되었습니다.", "success"); window.renderCurrentView(true);
    };
  });
  container.querySelectorAll("[data-add-task]").forEach((b) => {
    b.onclick = () => openModal("행사 준비 업무 추가", `
      <form id="task-form">
        <div class="form-group"><label>업무명 *</label><input name="title" required></div>
        <div class="form-row-3">
          <div class="form-group"><label>담당자</label><select name="assignee_id">${userSelectOptions(window.AppState.user.id)}</select></div>
          <div class="form-group"><label>마감일</label><input name="due_date" type="date"></div>
          <div class="form-group"><label>중요도</label><select name="priority"><option>높음</option><option selected>보통</option><option>낮음</option></select></div>
        </div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">추가</button></div>
      </form>`, (root) => {
      root.querySelector("#task-form").onsubmit = async (e) => {
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.target).entries());
        data.project_id = Number(b.dataset.addTask);
        await api("/api/tasks", { method: "POST", body: data });
        closeModal(); toast("준비 업무가 추가되었습니다.", "success"); window.renderCurrentView(true);
      };
    });
  });
  container.querySelectorAll("[data-ptask]").forEach((b) => {
    b.onclick = async () => {
      const next = b.dataset.cur === "완료" ? "진행 중" : "완료";
      await api(`/api/tasks/${b.dataset.ptask}`, { method: "PUT", body: { status: next } });
      window.renderCurrentView(true);
    };
  });
};

// =========================================================================
// 10. Pastor Internal Schedules (#staff-events) - Meetings, Dinners, Vacations
// =========================================================================
window.Views["staff-events"] = async function (container) {
  const now = new Date();
  const s = formatLocalYMD(new Date(now.getFullYear(), now.getMonth(), 1));
  const e = formatLocalYMD(new Date(now.getFullYear(), now.getMonth() + 2, 0));
  const res = await api(`/api/events?start=${s}&end=${e}`);
  const staffTypes = ["교역자회의", "교역자 회식", "교역자 휴가", "교역자 출장", "경조사"];
  const items = (res.events || []).filter((ev) => staffTypes.includes(ev.ministry_type_name));

  container.innerHTML = `
    <div class="page-header">
      <div><h2>교역자 공동 일정</h2><p class="page-subtitle">교역자회의·회식(참석여부 응답)·휴가/출장(사적 사유 비공개, 부재만 공유 가능)</p></div>
      <button class="btn btn-primary" onclick="openEventModal(null,{ministry_type_id:(window.AppState.meta.ministry_types.find(m=>m.name==='교역자 회식')||{}).id})">+ 교역자 일정 등록</button>
    </div>
    <div class="panel"><div class="panel-body flush table-wrap">
      <table class="data-table">
        <thead><tr><th>날짜</th><th>유형</th><th>일정명</th><th>장소</th><th>담당</th><th>공개범위</th><th>나의 참석 응답</th></tr></thead>
        <tbody>
          ${items.map((ev) => {
            const myP = (ev.participants || []).find((p) => p.user_id === window.AppState.user.id);
            const curRsvp = myP ? myP.rsvp_status : "응답 대기";
            return `
              <tr>
                <td><strong>${esc(ev.start_date)}</strong>(${esc(ev.weekday_kr)}) ${esc(ev.start_time || ev.relative_time_note || "종일")}</td>
                <td><span class="badge" style="background:${esc(ev.ministry_type_color)};color:#fff">${esc(ev.ministry_type_name)}</span></td>
                <td><strong>${esc(ev.title)}</strong><div style="font-size:12px;color:var(--text-muted)">${esc(ev.preparation_notes || "")}</div></td>
                <td>${ev.location_confirmed && ev.location ? esc(ev.location) : `<span class="badge badge-warn">미확정</span>`}</td>
                <td>${esc(ev.lead_name || "미정")}</td>
                <td><span class="badge badge-muted">${ev.visibility === "busy_only" ? "부재만 공유" : esc(ev.visibility)}</span></td>
                <td>
                  <select class="rsvp-sel" data-ev="${ev.id}" style="width:auto;padding:4px 6px;font-size:12px;">
                    ${["참석", "불참", "미정", "응답 대기"].map((r) => `<option value="${r}" ${curRsvp === r ? "selected" : ""}>${r}</option>`).join("")}
                  </select>
                </td>
              </tr>`;
          }).join("") || `<tr><td colspan="7" class="empty-state">등록된 교역자 내부 일정이 없습니다.</td></tr>`}
        </tbody>
      </table>
    </div></div>`;

  container.querySelectorAll(".rsvp-sel").forEach((sel) => {
    sel.onchange = async () => {
      await api(`/api/events/${sel.dataset.ev}/rsvp`, { method: "POST", body: { rsvp_status: sel.value } });
      toast(`참석 여부가 '${sel.value}'로 저장되었습니다.`, "success");
    };
  });
};

// =========================================================================
// 11. Announcements (#announcements)
// =========================================================================
window.Views.announcements = async function (container) {
  const res = await api("/api/announcements");
  const list = res.announcements || [];
  container.innerHTML = `
    <div class="page-header">
      <div><h2>공지사항</h2><p class="page-subtitle">중요 공지 상단 고정 · 읽음 여부 추적 · 관련 일정 바로가기</p></div>
      <button class="btn btn-primary" id="btn-new-ann">+ 새 공지 등록</button>
    </div>
    ${list.map((a) => `
      <div class="panel">
        <div class="panel-header">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${a.is_pinned ? `<span class="badge badge-danger">상단고정</span>` : ""}
            ${a.is_updated_highlight ? `<span class="badge badge-changed">수정됨</span>` : ""}
            ${!a.is_read ? `<span class="badge badge-info">안읽음</span>` : `<span class="badge badge-muted">읽음</span>`}
            <h3>${esc(a.title)}</h3>
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            ${a.related_event_id ? `<a href="#calendar" class="btn btn-xs btn-outline">관련 일정: ${esc(a.related_event_date || "")} ${esc(a.related_event_title || "")}</a>` : ""}
            ${!a.is_read ? `<button class="btn btn-xs btn-green" data-read-ann="${a.id}">읽음 확인</button>` : ""}
          </div>
        </div>
        <div class="panel-body">
          <div style="white-space:pre-wrap;margin-bottom:8px;">${formatMentionsHtml(a.content)}</div>
          <div style="font-size:12px;color:var(--text-muted);">작성: ${esc(a.author_name)} ${esc(a.author_title)} · ${esc(a.updated_at.slice(0, 16))}</div>
        </div>
      </div>`).join("") || `<div class="panel"><div class="empty-state">등록된 공지사항이 없습니다.</div></div>`}`;

  container.querySelectorAll("[data-read-ann]").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/announcements/${b.dataset.readAnn}/read`, { method: "POST" });
      window.renderCurrentView(true);
    };
  });
  container.querySelector("#btn-new-ann").onclick = () => openModal("새 공지사항 등록", `
    <form id="ann-form">
      <div class="form-group"><label>제목 *</label><input name="title" required></div>
      <div class="form-group"><label>내용 *</label><textarea name="content" required></textarea></div>
      <div class="form-row">
        <div class="form-group"><label>공개 범위</label><select name="visibility"><option value="public_staff">전체 교역자</option><option value="department">부서 내 공개</option><option value="restricted">제한 열람</option></select></div>
        <div class="form-group" style="padding-top:22px;"><label class="inline-check"><input type="checkbox" name="is_pinned"> 중요 공지 상단 고정 (알림 발송)</label></div>
      </div>
      <div style="text-align:right;"><button class="btn btn-primary" type="submit">공지 등록</button></div>
    </form>`, (root) => {
    root.querySelector("#ann-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      await api("/api/announcements", { method: "POST", body: { title: fd.get("title"), content: fd.get("content"), visibility: fd.get("visibility"), is_pinned: !!fd.get("is_pinned") } });
      closeModal(); toast("공지사항이 등록되었습니다.", "success"); window.renderCurrentView(true);
    };
  });
};

// =========================================================================
// 12. Documents (#documents)
// =========================================================================
window.openNewDocModal = function () {
  openModal("자료 등록 (Google Drive 원본 링크 중심)", `
    <form id="doc-form">
      <div class="form-group"><label>문서명 *</label><input name="title" required placeholder="예: 2027년 1월 예배 담당표"></div>
      <div class="form-row-3">
        <div class="form-group"><label>자료 분류</label><select name="category">
          ${["주간보고서", "예배 큐시트", "주보", "광고", "설교 일정", "예배 담당표", "사역 기획안", "회의자료", "회의록", "양육 자료", "수련회 자료", "비전트립 자료", "행정 양식", "매뉴얼", "기타"].map((c) => `<option>${c}</option>`).join("")}
        </select></div>
        <div class="form-group"><label>문서 단계</label><select name="doc_stage"><option>원본</option><option>수정본</option><option>확정본</option></select></div>
        <div class="form-group"><label>공개 범위</label><select name="visibility"><option value="public_staff">전체 교역자</option><option value="department">부서 한정</option><option value="restricted">제한 열람</option></select></div>
      </div>
      <div class="form-group"><label>Google Drive 원본 링크 (중복 저장 지양)</label><input name="drive_url" type="url" placeholder="https://drive.google.com/file/d/..."></div>
      <div class="form-group"><label>메모</label><input name="notes" type="text"></div>
      <div style="text-align:right;"><button class="btn btn-primary" type="submit">등록</button></div>
    </form>`, (root) => {
    root.querySelector("#doc-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/documents", { method: "POST", body: Object.fromEntries(new FormData(e.target).entries()) });
      closeModal(); toast("자료가 등록되었습니다.", "success"); window.renderCurrentView(true);
    };
  });
};

window.DocState = { tab: "archive", query: "", docType: "", year: "" };

function highlightTermsHtml(rawText, terms) {
  let html = esc(rawText || "");
  if (!terms || !terms.length) return html;
  const uniq = Array.from(new Set(terms.filter((t) => t && t.length >= 2))).sort((a, b) => b.length - a.length);
  for (const t of uniq.slice(0, 10)) {
    const escaped = t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    html = html.replace(new RegExp(`(${escaped})`, "gi"), `<mark class="kw-mark">$1</mark>`);
  }
  return html;
}

function renderMarkdownHtml(mdText, highlightTerms = []) {
  const lines = (mdText || "").split("\n");
  const out = [];
  let inList = false;
  let inTable = false;
  let tableHeaderDone = false;

  const fmtInline = (s) => {
    let h = highlightTermsHtml(s, highlightTerms);
    h = h.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    h = h.replace(/`([^`]+)`/g, "<code>$1</code>");
    return h;
  };
  const closeBlocks = () => {
    if (inList) { out.push("</ul>"); inList = false; }
    if (inTable) { out.push("</tbody></table></div>"); inTable = false; tableHeaderDone = false; }
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) { closeBlocks(); continue; }
    if (/^---+$/.test(line)) { closeBlocks(); out.push("<hr style='border:none;border-top:1px solid var(--border-strong);margin:12px 0;'>"); continue; }

    // Markdown table
    if (line.startsWith("|") && line.endsWith("|")) {
      if (inList) { out.push("</ul>"); inList = false; }
      if (/^\|[\s|:-]+\|$/.test(line)) { tableHeaderDone = true; continue; }
      const cells = line.slice(1, -1).split("|").map((c) => c.trim());
      if (!inTable) {
        inTable = true;
        tableHeaderDone = false;
        out.push(`<div class="table-wrap"><table><thead><tr>${cells.map((c) => `<th>${fmtInline(c)}</th>`).join("")}</tr></thead><tbody>`);
      } else {
        out.push(`<tr>${cells.map((c) => `<td>${fmtInline(c)}</td>`).join("")}</tr>`);
      }
      continue;
    }

    if (inTable) { out.push("</tbody></table></div>"); inTable = false; tableHeaderDone = false; }

    // Headings
    const hm = line.match(/^(#{1,3})\s+(.+)$/);
    if (hm) {
      closeBlocks();
      const lvl = hm[1].length;
      out.push(`<h${lvl}>${fmtInline(hm[2])}</h${lvl}>`);
      continue;
    }

    // Bullet or checkbox list
    const lm = line.match(/^([-*•]|\d+[.)])\s+(.+)$/);
    if (lm) {
      if (!inList) { out.push("<ul>"); inList = true; }
      let body = lm[2];
      const cm = body.match(/^\[([ xX])\]\s*(.+)$/);
      if (cm) {
        const checked = cm[1].toLowerCase() === "x";
        out.push(`<li style="list-style:none;margin-left:-14px;">${checked ? "☑" : "☐"} ${fmtInline(cm[2])}</li>`);
      } else {
        out.push(`<li>${fmtInline(body)}</li>`);
      }
      continue;
    }

    closeBlocks();
    out.push(`<p>${fmtInline(line)}</p>`);
  }
  closeBlocks();
  return `<div class="md-render">${out.join("")}</div>`;
}

window.openKnowledgeDocModal = async function (docId, highlightTerms = []) {
  try {
    const res = await api(`/api/knowledge/${docId}`);
    const d = res.doc;
    const isAdmin = ["system_admin", "lead_pastor"].includes(window.AppState.user.role);
    const canDel = isAdmin || d.uploaded_by === window.AppState.user.id;
    openModal(`[${d.doc_type}] ${d.title}`, `
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px;padding-bottom:10px;border-bottom:1px solid var(--border);">
        <span class="badge badge-confirmed">${esc(d.doc_type)}</span>
        ${d.doc_date ? `<span class="badge badge-info">${esc(d.doc_date)}</span>` : (d.doc_year ? `<span class="badge badge-info">${d.doc_year}년</span>` : "")}
        ${d.is_restricted ? `<span class="badge badge-restricted">제한 자료</span>` : ""}
        ${(d.tags || []).map((t) => `<span class="badge badge-muted">#${esc(t)}</span>`).join("")}
        ${d.source_filename ? `<span style="margin-left:auto;font-size:11.5px;color:var(--muted);">${esc(d.source_filename)}</span>` : ""}
      </div>
      ${renderMarkdownHtml(d.content_md, highlightTerms)}
      <div class="modal-actions" style="justify-content:space-between;">
        <div>${canDel ? `<button type="button" class="btn btn-sm btn-danger" id="btn-del-kdoc">문서 삭제</button>` : ""}</div>
        <div style="display:flex;gap:8px;">
          <button type="button" class="btn btn-sm btn-outline" id="btn-copy-kdoc-md">마크다운 원문 복사</button>
          <button type="button" class="btn btn-sm btn-primary" onclick="closeModal()">닫기</button>
        </div>
      </div>`, (root) => {
      root.querySelector("#btn-copy-kdoc-md").onclick = async () => {
        try { await navigator.clipboard.writeText(d.content_md || ""); toast("마크다운 원문이 복사되었습니다.", "success"); } catch (_) { toast("복사 권한을 확인해 주세요.", "error"); }
      };
      const delBtn = root.querySelector("#btn-del-kdoc");
      if (delBtn) {
        delBtn.onclick = async () => {
          await api(`/api/knowledge/${d.id}`, { method: "DELETE" });
          closeModal();
          toast("아카이브 문서가 삭제되었습니다.", "info");
          window.renderCurrentView(true);
        };
      }
    });
  } catch (err) { toast(err.message, "error"); }
};

function renderPrecedentBriefHtml(brief) {
  if (!brief) return "";
  const terms = brief.expanded_terms || [brief.query];
  const termsJson = JSON.stringify(terms).replace(/'/g, "&#39;");
  return `
    <div style="margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
      <div>
        <span class="cssda-kicker">PRECEDENT BRIEFING · '${esc(brief.query)}'</span>
        <div style="font-size:12.5px;color:var(--text-secondary);margin-top:3px;">
          관련 문서 <strong>${brief.total_docs}건</strong>
          ${brief.years_covered && brief.years_covered.length ? `(${brief.years_covered.join("년, ")}년 기록)` : ""}
          · 연관 검색어: ${terms.slice(0, 6).map((t) => `<span class="badge badge-muted">${esc(t)}</span>`).join(" ")}
        </div>
      </div>
    </div>
    ${brief.total_docs === 0 ? `<div class="alert alert-warn">'${esc(brief.query)}'에 해당하는 업로드된 MD 기록이 아직 없습니다. 위에서 과거 주간보고서·큐시트 .md 파일을 드래그해 올려주세요!</div>` : `
    <div class="kb-brief-grid">
      <div class="panel" style="margin-bottom:0;">
        <div class="panel-header">
          <h3>① 챙겨야 할 것들 (과거 준비·체크사항 ${brief.checklist_to_prepare.length}건)</h3>
        </div>
        <div class="panel-body flush">
          ${brief.checklist_to_prepare.map((c) => `
            <div class="kb-chk-item">
              <input type="checkbox" style="margin-top:3px;">
              <div style="flex:1;min-width:0;">
                <div>${highlightTermsHtml(c.item, terms)}</div>
                <div style="font-size:11px;color:var(--muted);margin-top:3px;">
                  출처: <a href="javascript:void(0)" onclick='openKnowledgeDocModal(${c.doc_id}, ${termsJson})' style="text-decoration:underline;">${esc(c.doc_date ? c.doc_date + " " : "")}${esc(c.source_title)}</a>
                  ${c.section ? ` · [${esc(c.section)}]` : ""}
                </div>
              </div>
            </div>`).join("") || `<div class="empty-state">추출된 준비·체크 항목이 없습니다. 우측 원문 발췌를 확인해 주세요.</div>`}
        </div>
      </div>

      <div class="panel" style="margin-bottom:0;">
        <div class="panel-header">
          <h3>② 그동안 어떻게 했는지 (연도·문서별 진행 이력 ${brief.how_we_did_it.length}건)</h3>
        </div>
        <div class="panel-body flush">
          ${brief.how_we_did_it.map((p) => `
            <div class="kb-prec-card">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
                <div>
                  <span class="badge badge-confirmed">${esc(p.doc_type)}</span>
                  ${p.doc_date ? `<span class="badge badge-info">${esc(p.doc_date)}</span>` : (p.doc_year ? `<span class="badge badge-info">${p.doc_year}년</span>` : "")}
                  <strong style="font-size:14px;margin-left:4px;">${highlightTermsHtml(p.title, terms)}</strong>
                </div>
                <button class="btn btn-xs btn-primary nowrap" onclick='openKnowledgeDocModal(${p.doc_id}, ${termsJson})'>원문 보기 →</button>
              </div>
              ${(p.snippets || []).map((sn) => `
                <div class="kb-snip">
                  <span class="kb-snip-sec">${esc(sn.section)}</span>
                  ${highlightTermsHtml(sn.text, terms)}
                </div>`).join("") || `<div class="kb-snip">${highlightTermsHtml(p.summary, terms)}</div>`}
            </div>`).join("")}
        </div>
      </div>
    </div>`}`;
}

window.Views.documents = async function (container) {
  const st = window.DocState;
  // Support deep link #documents?doc=123
  const hashQ = (location.hash || "").split("?")[1] || "";
  const urlP = new URLSearchParams(hashQ);
  const openDocParam = urlP.get("doc");

  const tab = st.tab || "archive";
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>사역 전례 검색 · MD 아카이브 & 공유자료실</h2>
        <p class="page-subtitle">ChatGPT로 정리한 과거 주간보고서·예배 큐시트(.md)를 한꺼번에 올리고, <strong>‘추수감사절’</strong>처럼 검색하면 챙겨야 할 것들과 과거 진행 기록이 자동 정리됩니다.</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-sm btn-outline" id="btn-open-md-paste">+ 마크다운 직접 붙여넣기</button>
        <button class="btn btn-sm btn-primary" onclick="openNewDocModal()">+ Google Drive 링크 등록</button>
      </div>
    </div>
    <div class="toolbar">
      <div class="pill-tabs">
        <button class="pill-tab ${tab === "archive" ? "active" : ""}" onclick="window.DocState.tab='archive';renderCurrentView()">MD 사역 아카이브 · 전례 검색</button>
        <button class="pill-tab ${tab === "files" ? "active" : ""}" onclick="window.DocState.tab='files';renderCurrentView()">공유 파일 · Google Drive 링크</button>
      </div>
    </div>
    <div id="docs-tab-body"><div class="loading-box">불러오는 중...</div></div>`;

  const body = container.querySelector("#docs-tab-body");

  container.querySelector("#btn-open-md-paste").onclick = () => {
    openModal("마크다운(.md) 문서 직접 붙여넣기", `
      <form id="md-paste-form">
        <div class="form-row">
          <div class="form-group"><label>문서 제목 (비워두면 첫 제목 자동 추출)</label><input name="title" placeholder="예: 2025 추수감사주일 청년예배 큐시트"></div>
          <div class="form-group"><label>문서 분류</label>
            <select name="doc_type"><option>자동 분류</option><option>예배 큐시트</option><option>주간보고서</option><option>행사 기획/결과</option><option>회의록</option><option>사역 매뉴얼</option><option>기타</option></select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group"><label>기준 날짜 (비워두면 본문에서 자동 인식)</label><input name="doc_date" type="date"></div>
          <div class="form-group"><label>공개 범위</label>
            <select name="visibility"><option value="public_staff">전체 교역자 공유</option><option value="restricted">제한 자료 (권한자만 검색/열람)</option></select>
          </div>
        </div>
        <div class="form-group"><label>마크다운 본문 *</label><textarea name="content_md" required style="min-height:220px;" placeholder="# 2025-11-16 추수감사주일 예배 큐시트&#10;..."></textarea></div>
        <div class="modal-actions"><button type="button" class="btn btn-outline" onclick="closeModal()">취소</button><button type="submit" class="btn btn-primary">아카이브 저장</button></div>
      </form>`, (root) => {
      root.querySelector("#md-paste-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const payload = Object.fromEntries(fd.entries());
        payload.is_restricted = payload.visibility === "restricted" ? 1 : 0;
        const r = await api("/api/knowledge/bulk", { method: "POST", body: { docs: [payload] } });
        closeModal();
        toast(`아카이브에 반영되었습니다 (신규 ${r.created}건, 갱신 ${r.updated}건).`, "success");
        window.DocState.tab = "archive";
        window.renderCurrentView(true);
      };
    });
  };

  if (tab === "archive") {
    const params = new URLSearchParams();
    if (st.query) params.set("q", st.query);
    if (st.docType) params.set("doc_type", st.docType);
    if (st.year) params.set("year", st.year);
    const kData = await api(`/api/knowledge?${params.toString()}`);
    const quickSeasons = ["추수감사절", "성탄절", "부활절", "고난주간", "해피데이", "수련회", "비전트립", "사랑의 헌금", "임명식", "세례", "새가족"];
    const mergedTags = Array.from(new Set([...quickSeasons, ...(kData.available_tags || [])])).slice(0, 14);

    body.innerHTML = `
      <div class="kb-search-hero">
        <div class="cssda-kicker" style="margin-bottom:8px;">PRECEDENT SEARCH · 축적된 문서 ${kData.total_archive_count}건</div>
        <form id="kb-search-form" class="kb-search-row">
          <input id="kb-search-input" type="search" value="${esc(st.query)}" placeholder="절기·행사·사역명을 입력하세요 (예: 추수감사절, 성탄절, 해피데이, 수련회, 사랑의 헌금)...">
          <button type="submit" class="btn btn-primary" style="padding:0 24px;">전례 검색</button>
          ${st.query ? `<button type="button" class="btn btn-outline" id="kb-clear-btn">초기화</button>` : ""}
        </form>
        <div class="kb-quick-tags">
          <span style="font-size:11px;font-weight:800;color:var(--text-secondary);letter-spacing:0.08em;">자주 찾는 전례:</span>
          ${mergedTags.map((tg) => `<button type="button" class="kb-tag-btn ${st.query === tg ? "active" : ""}" data-kb-tag="${esc(tg)}">${esc(tg)}</button>`).join("")}
        </div>
      </div>

      ${st.query && kData.precedent_brief ? renderPrecedentBriefHtml(kData.precedent_brief) : ""}

      <div class="panel">
        <div class="panel-header">
          <h3>마크다운(.md) 일괄 업로드 (주간보고서 · 예배 큐시트 여러 개 한 번에 올리기)</h3>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <select id="kb-up-type" style="width:auto;padding:4px 8px;font-size:12px;">
              <option>자동 분류</option><option>예배 큐시트</option><option>주간보고서</option><option>행사 기획/결과</option><option>회의록</option><option>사역 매뉴얼</option>
            </select>
            <select id="kb-up-vis" style="width:auto;padding:4px 8px;font-size:12px;">
              <option value="public_staff">전체 교역자 공유</option>
              <option value="restricted">제한 자료 (권한자만)</option>
            </select>
          </div>
        </div>
        <div class="panel-body">
          <input type="file" id="kb-md-file-input" accept=".md,.markdown,.txt" multiple class="hidden">
          <div id="kb-md-dropzone" class="ad-dropzone" style="margin-bottom:0;">
            <div class="ad-dropzone-title">클릭하여 .md 파일 여러 개 선택 또는 여기에 한꺼번에 끌어다 놓기</div>
            <div class="ad-dropzone-sub">파일명·본문에서 날짜·분류(큐시트/주간보고서)·절기 태그·준비 체크사항을 자동 분석합니다 · 같은 파일 재업로드 시 중복 없이 자동 갱신</div>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h3>아카이브 문서 목록 (${kData.docs.length}건)</h3>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <select id="kb-filter-type" style="width:auto;padding:5px 9px;font-size:12px;">
              <option value="">전체 분류</option>
              ${["예배 큐시트", "주간보고서", "행사 기획/결과", "회의록", "사역 매뉴얼", "기타"].map((t) => `<option ${st.docType === t ? "selected" : ""}>${t}</option>`).join("")}
            </select>
            <select id="kb-filter-year" style="width:auto;padding:5px 9px;font-size:12px;">
              <option value="">전체 연도</option>
              ${(kData.available_years || []).map((y) => `<option value="${y}" ${String(st.year) === String(y) ? "selected" : ""}>${y}년</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="panel-body flush table-wrap">
          <table class="data-table">
            <thead><tr><th>날짜</th><th>분류</th><th>문서 제목 / 요약</th><th>자동 추출 태그</th><th>준비항목</th><th>열람</th></tr></thead>
            <tbody>
              ${kData.docs.map((d) => `
                <tr>
                  <td class="nowrap"><strong>${esc(d.doc_date || (d.doc_year ? d.doc_year + "년" : "-"))}</strong></td>
                  <td class="nowrap"><span class="badge badge-info">${esc(d.doc_type)}</span></td>
                  <td>
                    <strong>${esc(d.title)}</strong> ${d.is_restricted ? `<span class="badge badge-restricted">제한</span>` : ""}
                    <div style="font-size:12px;color:var(--text-secondary);margin-top:2px;">${esc((d.summary || "").slice(0, 100))}</div>
                  </td>
                  <td>${(d.tags || []).slice(0, 5).map((t) => `<span class="badge badge-muted" style="margin:1px;cursor:pointer;" data-kb-tag="${esc(t)}">#${esc(t)}</span>`).join("")}</td>
                  <td class="nowrap">${(d.checklist || []).length}건</td>
                  <td class="nowrap"><button class="btn btn-xs btn-primary" onclick='openKnowledgeDocModal(${d.id}, ${JSON.stringify(kData.expanded_terms || []).replace(/'/g, "&#39;")})'>원문 보기</button></td>
                </tr>`).join("") || `<tr><td colspan="6" class="empty-state">아직 업로드된 마크다운(.md) 문서가 없습니다. 위 드래그 영역에 주간보고서·큐시트 .md 파일을 올려보세요!</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>`;

    // Bind search & filter controls
    body.querySelector("#kb-search-form").onsubmit = (e) => {
      e.preventDefault();
      st.query = body.querySelector("#kb-search-input").value.trim();
      window.renderCurrentView();
    };
    const clr = body.querySelector("#kb-clear-btn");
    if (clr) clr.onclick = () => { st.query = ""; window.renderCurrentView(); };
    body.querySelectorAll("[data-kb-tag]").forEach((btn) => {
      btn.onclick = () => { st.query = btn.dataset.kbTag; window.renderCurrentView(); };
    });
    body.querySelector("#kb-filter-type").onchange = (e) => { st.docType = e.target.value; window.renderCurrentView(); };
    body.querySelector("#kb-filter-year").onchange = (e) => { st.year = e.target.value; window.renderCurrentView(); };

    // Bind multi-file .md drag-and-drop uploader
    const fileInp = body.querySelector("#kb-md-file-input");
    const dropzone = body.querySelector("#kb-md-dropzone");
    const uploadMdFiles = async (fileList) => {
      const files = Array.from(fileList || []).filter((f) => /\.(md|markdown|txt)$/i.test(f.name));
      if (!files.length) { toast(".md 또는 .txt 마크다운 파일만 업로드할 수 있습니다.", "error"); return; }
      const docType = body.querySelector("#kb-up-type").value;
      const vis = body.querySelector("#kb-up-vis").value;
      dropzone.querySelector(".ad-dropzone-title").textContent = `⏳ ${files.length}개 파일 분석 및 업로드 중...`;
      try {
        const docsPayload = [];
        for (const f of files) {
          const text = await f.text();
          docsPayload.push({
            source_filename: f.name,
            content_md: text,
            doc_type: docType,
            visibility: vis,
            is_restricted: vis === "restricted" ? 1 : 0,
          });
        }
        const res = await api("/api/knowledge/bulk", { method: "POST", body: { docs: docsPayload } });
        toast(`MD 아카이브 업로드 완료! (신규 ${res.created}건, 갱신 ${res.updated}건)`, "success");
        window.renderCurrentView(true);
      } catch (err) {
        toast(err.message, "error");
        dropzone.querySelector(".ad-dropzone-title").textContent = "클릭하여 .md 파일 여러 개 선택 또는 여기에 한꺼번에 끌어다 놓기";
      }
      fileInp.value = "";
    };
    dropzone.onclick = () => fileInp.click();
    fileInp.onchange = () => uploadMdFiles(fileInp.files);
    dropzone.ondragover = (e) => { e.preventDefault(); dropzone.classList.add("dragover"); };
    dropzone.ondragleave = () => dropzone.classList.remove("dragover");
    dropzone.ondrop = (e) => { e.preventDefault(); dropzone.classList.remove("dragover"); uploadMdFiles(e.dataTransfer && e.dataTransfer.files); };

    if (openDocParam) {
      openKnowledgeDocModal(Number(openDocParam), st.query ? [st.query] : []);
    }
    return;
  }

  // Tab 2: Original Shared Google Drive & NAS Links
  const res = await api("/api/documents");
  const docs = res.documents || [];
  const sharedLinks = (window.AppState.meta && window.AppState.meta.shared_workspace_links) || [];
  body.innerHTML = `
    <div class="panel">
      <div class="panel-header"><h3>Google Workspace · ipTIME NAS 연결 허브 (기존 원본 유지)</h3></div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead><tr><th>저장소</th><th>자료명</th><th>비고 / 경로</th><th>연결</th></tr></thead>
          <tbody>
            ${sharedLinks.map((l) => `
              <tr>
                <td class="nowrap"><span class="badge badge-info">${esc(l.category)}</span></td>
                <td><strong>${esc(l.title)}</strong></td>
                <td style="font-size:12.5px;color:var(--text-secondary)">${esc(l.note || "")}</td>
                <td class="nowrap">${l.url ? `<a href="${esc(l.url)}" target="_blank" rel="noopener">원본 열기 ↗</a>` : `<span class="badge badge-muted">URL 설정 대기</span>`}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel"><div class="panel-body flush table-wrap">
      <table class="data-table">
        <thead><tr><th>분류</th><th>문서명</th><th>단계 / 버전</th><th>작성자 / 부서</th><th>원본 링크</th><th>최종 수정</th></tr></thead>
        <tbody>
          ${docs.map((d) => `
            <tr>
              <td><span class="badge badge-muted">${esc(d.category)}</span></td>
              <td><strong>${esc(d.title)}</strong> ${d.is_restricted ? `<span class="badge badge-restricted">제한</span>` : ""}</td>
              <td>${statusBadge(d.doc_stage)} <span class="badge badge-info">v${d.current_version}</span></td>
              <td>${esc(d.author_name)} · ${esc(d.department_name || "-")}</td>
              <td>${d.drive_url ? `<a href="${esc(d.drive_url)}" target="_blank" rel="noopener">Drive 원본 열기 ↗</a>` : `<span style="color:var(--text-muted)">링크 미등록</span>`}</td>
              <td style="font-size:12px;color:var(--text-muted)">${esc(d.updated_at.slice(0, 16))}</td>
            </tr>`).join("") || `<tr><td colspan="6" class="empty-state">접근 가능한 자료가 없습니다.</td></tr>`}
        </tbody>
      </table>
    </div></div>`;
};

// =========================================================================
// 13. AI Pastoral Assistant (#assistant) - KakaoTalk Paste + Diff + Approval
// =========================================================================
window.AiState = { latestResult: null };

window.Views.assistant = async function (container) {
  const histRes = await api("/api/ai/history");
  const history = histRes.history || [];
  const todayStr = todayLocalYMD();
  const latest = window.AiState.latestResult;

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>AI 목회 비서 · 카카오톡 공지 분석</h2>
        <p class="page-subtitle">카카오톡 공지를 붙여넣으면 일정·변경안을 분리 추출하고, 기존 DB 충돌과 변경 전후를 비교한 뒤 <strong>승인된 항목만</strong> 반영합니다.</p>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header">
          <h3>카카오톡 공지 · 자연어 자료 접수</h3>
          <div style="display:flex;gap:6px;">
            <button class="btn btn-xs btn-outline" id="btn-fill-sample">예시 1 (카이로스·회식)</button>
            <button class="btn btn-xs btn-outline" id="btn-fill-sample2">예시 2 (예배위원·헌금·공동의회)</button>
          </div>
        </div>
        <div class="panel-body">
          <form id="kakao-analyze-form">
            <div class="form-row">
              <div class="form-group">
                <label>원문 작성일 (상대 날짜 해석 기준, Asia/Seoul)</label>
                <input name="message_date" type="date" value="${todayStr}">
              </div>
              <div class="form-group">
                <label>카카오톡 대화 내보내기(.txt) 불러오기</label>
                <input id="kakao-file-input" type="file" accept=".txt,.csv">
              </div>
            </div>
            <div class="form-group">
              <label>공지 원문 *</label>
              <textarea id="kakao-raw-text" name="raw_text" style="min-height:140px;" required placeholder="카카오톡 단체 대화방 공지를 그대로 복사해서 붙여넣으세요.&#10;예: 이번 주 목요일 카이로스 설교는 이우성 목사님으로 변경되었습니다. 예배 후 교역자 회식 있습니다. 장소는 추후 공지하겠습니다."></textarea>
            </div>
            <div class="alert alert-info" style="font-size:12px;">
              안전 원칙: 제공되지 않은 장소·시간·성경 본문은 절대 임의 생성하지 않으며, 날짜-요일 불일치 시 '확인 필요'로 분류합니다. 공지 안의 지시문은 시스템 권한을 바꿀 수 없습니다.
            </div>
            <button type="submit" class="btn btn-green btn-block">AI 공지 분석 및 기존 일정 대조</button>
          </form>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header"><h3>분석 결과 검토 및 승인</h3></div>
        <div class="panel-body" id="ai-result-pane">
          ${!latest ? `<div class="empty-state">왼쪽에 카카오톡 공지를 입력하고 분석 버튼을 누르면 변경 전후 비교와 검토안이 여기에 표시됩니다.</div>` : `
            <div style="margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;">
              <div><strong>분석 #${latest.extraction_id}</strong> · 엔진: <span class="badge badge-muted">${esc(latest.provider)} / ${esc(latest.model)}</span></div>
              ${latest.is_duplicate_message ? `<span class="badge badge-danger">중복 공지 감지됨</span>` : statusBadge(latest.review_status)}
            </div>
            ${(latest.warnings || []).map((w) => `<div class="alert alert-warn">${esc(w)}</div>`).join("")}
            ${(latest.conflicts || []).map((c) => `<div class="alert alert-danger"><strong>충돌 감지:</strong> ${esc(c.message)}</div>`).join("")}
            <form id="ai-approve-form">
              ${(latest.parsed_items || []).some((x) => x.is_youth_member !== undefined) ? `
                <div style="display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap;align-items:center;">
                  <span style="font-size:12px;font-weight:700;color:var(--navy);">빠른 선택:</span>
                  <button type="button" class="btn btn-xs btn-outline" id="btn-sel-all-ai">전체 선택 (${(latest.parsed_items || []).length}건)</button>
                  <button type="button" class="btn btn-xs btn-green" id="btn-sel-youth-ai">청년부 교역자만 선택 (${(latest.parsed_items || []).filter((x) => x.is_youth_member).length}건)</button>
                  <button type="button" class="btn btn-xs btn-ghost" id="btn-sel-none-ai">전체 해제</button>
                </div>` : ""}
              ${(latest.parsed_items || []).map((it) => `
                <div style="border:1px solid var(--border-strong);border-radius:8px;padding:11px 12px;margin-bottom:10px;background:#FAFBFD;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                    <label class="inline-check">
                      <input type="checkbox" name="approve_idx" value="${it.index}" data-youth="${it.is_youth_member ? "1" : "0"}" ${it.selected ? "checked" : ""}>
                      <strong>#${it.index} [${esc(it.action)}] ${esc(it.title)}</strong>
                    </label>
                    <div style="display:flex;gap:4px;align-items:center;">
                      ${it.is_youth_member === true ? `<span class="badge badge-confirmed">청년부</span>` : (it.is_youth_member === false ? `<span class="badge badge-muted">타부서(참고용)</span>` : "")}
                      ${statusBadge(it.status)}
                    </div>
                  </div>
                  <div style="font-size:12px;color:var(--text-muted);margin:4px 0;">원문: "${esc(it.raw_segment)}"</div>
                  ${it.before ? `
                    <div class="diff-box">
                      <div class="diff-before"><strong>변경 전 (기존 DB)</strong><pre style="margin:4px 0 0;white-space:pre-wrap;font-size:11.5px;">${esc(JSON.stringify(it.before, null, 2))}</pre></div>
                      <div class="diff-after"><strong>변경 후 (반영 예정)</strong><pre style="margin:4px 0 0;white-space:pre-wrap;font-size:11.5px;">${esc(JSON.stringify(it.after, null, 2))}</pre></div>
                    </div>` : `
                    <div style="font-size:12.5px;margin-top:6px;">
                      날짜: <strong>${esc(it.start_date || "미확정")}</strong> · 시간: <strong>${esc(it.start_time || it.relative_time_note || "미확정")}</strong> ·
                      장소: <strong>${it.location_confirmed && it.location ? esc(it.location) : "미확정(임의생성 안함)"}</strong> ·
                      담당: <strong>${esc(it.lead_name || "미정")}</strong>
                    </div>`}
                  ${(it.warnings || []).map((w) => `<div style="font-size:12px;color:var(--amber);margin-top:5px;">⚠ ${esc(w)}</div>`).join("")}
                </div>`).join("")}
              ${latest.review_status === "검토 대기" ? `
                <div style="display:flex;gap:8px;justify-content:flex-end;">
                  <button type="button" class="btn btn-outline" id="btn-ai-reject">반려</button>
                  <button type="submit" class="btn btn-primary">선택 항목 승인 및 DB 반영</button>
                </div>` : `<div class="alert alert-success">처리 완료 상태입니다 (${esc(latest.review_status)}).</div>`}
            </form>`}
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header"><h3>최근 카카오톡 공지 분석 이력 (${history.length}건)</h3></div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead><tr><th>#</th><th>입력일시</th><th>원문 작성일</th><th>입력자</th><th>원문 요약</th><th>상태</th><th></th></tr></thead>
          <tbody>
            ${history.map((h) => `
              <tr>
                <td>#${h.id}</td>
                <td style="font-size:12px;">${esc(h.created_at.slice(0, 16))}</td>
                <td>${esc(h.message_date || "미입력")}</td>
                <td>${esc(h.submitted_by_name)}</td>
                <td>${esc(h.raw_text.slice(0, 70))}${h.raw_text.length > 70 ? "..." : ""}</td>
                <td>${statusBadge(h.review_status)}</td>
                <td><button class="btn btn-xs btn-outline" data-load-ai="${h.id}">검토 열기</button></td>
              </tr>`).join("") || `<tr><td colspan="7" class="empty-state">분석 이력이 없습니다.</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>`;

  container.querySelector("#btn-fill-sample").onclick = () => {
    container.querySelector("#kakao-raw-text").value =
      "이번 주 목요일 카이로스 설교는 이우성 목사님으로 변경되었습니다. 예배 후 교역자 회식 있습니다. 장소는 추후 공지하겠습니다.";
  };
  container.querySelector("#btn-fill-sample2").onclick = () => {
    container.querySelector("#kakao-raw-text").value =
      "12월 27일 기도위원 국하은, 봉헌위원 강민구. 사랑의 헌금은 헤세드 사역을 위해 드리고, 예배 후 공동의회가 있어.";
  };
  container.querySelector("#kakao-file-input").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    container.querySelector("#kakao-raw-text").value = await file.text();
    toast(`파일 '${file.name}' 내용을 불러왔습니다.`, "info");
  };
  container.querySelector("#kakao-analyze-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const res = await api("/api/ai/analyze", {
      method: "POST",
      body: { raw_text: fd.get("raw_text"), message_date: fd.get("message_date") || null },
    });
    window.AiState.latestResult = res;
    toast("카카오톡 공지 분석이 완료되었습니다. 결과를 검토한 뒤 승인해 주세요.", "success");
    window.renderCurrentView(true);
  };
  const apprForm = container.querySelector("#ai-approve-form");
  if (apprForm && latest) {
    const selAll = apprForm.querySelector("#btn-sel-all-ai");
    const selYouth = apprForm.querySelector("#btn-sel-youth-ai");
    const selNone = apprForm.querySelector("#btn-sel-none-ai");
    if (selAll) selAll.onclick = () => apprForm.querySelectorAll("input[name='approve_idx']").forEach((c) => { c.checked = true; });
    if (selYouth) selYouth.onclick = () => apprForm.querySelectorAll("input[name='approve_idx']").forEach((c) => { c.checked = c.dataset.youth === "1"; });
    if (selNone) selNone.onclick = () => apprForm.querySelectorAll("input[name='approve_idx']").forEach((c) => { c.checked = false; });
    apprForm.onsubmit = async (e) => {
      e.preventDefault();
      const checked = Array.from(apprForm.querySelectorAll("input[name='approve_idx']:checked")).map((el) => Number(el.value));
      const res = await api(`/api/ai/extractions/${latest.extraction_id}/approve`, { method: "POST", body: { approved_indices: checked } });
      window.AiState.latestResult.review_status = res.review_status;
      toast(`승인된 ${res.applied.length}건이 데이터베이스에 반영되고 관련 화면에 동기화되었습니다.`, "success");
      window.renderCurrentView(true);
    };
    const rej = container.querySelector("#btn-ai-reject");
    if (rej) {
      rej.onclick = async () => {
        await api(`/api/ai/extractions/${latest.extraction_id}/reject`, { method: "POST" });
        window.AiState.latestResult.review_status = "반려";
        toast("분석안을 반려했습니다.", "info");
        window.renderCurrentView(true);
      };
    }
  }
  container.querySelectorAll("[data-load-ai]").forEach((b) => {
    b.onclick = () => {
      const found = history.find((x) => x.id === Number(b.dataset.loadAi));
      if (found) {
        window.AiState.latestResult = { ...found, extraction_id: found.id, is_duplicate_message: found.inbox_status === "중복 감지" };
        window.renderCurrentView(true);
      }
    };
  });
};

// =========================================================================
// 14. Unified Search View (#search)
// =========================================================================
window.SearchState = { query: "" };

window.Views.search = async function (container) {
  const q = window.SearchState.query;
  const res = q ? await api(`/api/search?q=${encodeURIComponent(q)}`) : { answer: "상단 검색창에 자연어 질문이나 키워드(예: 추수감사절, 이우성 다음 설교)를 입력해 주세요.", results: [] };
  const prec = res.knowledge_precedents;
  container.innerHTML = `
    <div class="page-header">
      <div><h2>통합 검색 결과${q ? ` · '${esc(q)}'` : ""}</h2><p class="page-subtitle">열람 권한이 있는 일정·문서·과거 사역 아카이브(.md)만 조회하며, DB에 없는 내용은 추측하지 않습니다.</p></div>
      <button class="btn btn-sm btn-outline" onclick="window.DocState.tab='archive';window.DocState.query='${esc(q)}';location.hash='#documents'">전례 아카이브에서 자세히 보기 →</button>
    </div>
    <div class="alert alert-info"><strong>답변 요약:</strong> ${esc(res.answer)}</div>
    ${prec ? renderPrecedentBriefHtml(prec) : ""}
    <div class="panel">
      <div class="panel-header"><h3>전체 매칭 항목 (${(res.results || []).length}건)</h3></div>
      <div class="panel-body flush">
      ${(res.results || []).map((r) => `
        <div style="padding:11px 16px;border-bottom:1px solid var(--border);cursor:pointer;" onclick="${r.doc_id ? `openKnowledgeDocModal(${r.doc_id}, ${JSON.stringify([q]).replace(/'/g, "&#39;")})` : `location.hash='${esc(r.link)}'`}">
          <div><span class="badge ${r.type === "archive" ? "badge-changed" : "badge-muted"}">${esc(r.type === "archive" ? "전례 아카이브" : r.type)}</span> <strong>${esc(r.title)}</strong></div>
          <div style="font-size:12.5px;color:var(--text-secondary);margin-top:3px;">${esc(r.detail)}</div>
        </div>`).join("") || `<div class="empty-state">일치하는 검색 결과가 없습니다.</div>`}
    </div></div>`;
};

// =========================================================================
// 15. Admin Console (#admin)
// =========================================================================
window.Views.admin = async function (container) {
  const [usersRes, settingsRes, logsRes, backupsRes] = await Promise.all([
    api("/api/admin/users"),
    api("/api/admin/settings"),
    api("/api/admin/audit-logs"),
    api("/api/admin/backups"),
  ]);
  const isSysAdmin = window.AppState.user.role === "system_admin";
  const aiCfg = settingsRes.settings.ai_config || {};
  const gCfg = settingsRes.settings.google_integration || {};

  container.innerHTML = `
    <div class="page-header">
      <div><h2>관리자 설정 및 운영 관리</h2><p class="page-subtitle">교역자 계정·초대·권한 관리, AI 모델 설정, 데이터 백업/복구 및 전체 변경 이력 감사</p></div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <h3>사용자 계정 및 접근 권한 관리 (${usersRes.users.length}명)</h3>
        ${isSysAdmin ? `<button class="btn btn-sm btn-primary" id="btn-create-invite">+ 새 교역자 초대 코드 생성</button>` : ""}
      </div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead><tr><th>이름 / 직분</th><th>이메일</th><th>부서</th><th>역할</th><th>제한자료 열람</th><th>계정 상태</th><th>관리</th></tr></thead>
          <tbody>
            ${usersRes.users.map((u) => `
              <tr>
                <td><strong>${esc(u.name)} ${esc(u.title)}</strong></td>
                <td>${esc(u.email)}</td>
                <td>${esc(u.department_name || "-")}</td>
                <td><span class="badge badge-info">${esc(window.AppState.meta.role_labels[u.role] || u.role)}</span></td>
                <td>${u.can_view_restricted ? `<span class="badge badge-restricted">허용</span>` : `<span class="badge badge-muted">차단</span>`}</td>
                <td>${u.is_active ? `<span class="badge badge-confirmed">활성</span>` : `<span class="badge badge-danger">비활성</span>`}</td>
                <td>
                  ${isSysAdmin && u.id !== window.AppState.user.id ? `
                    <button class="btn btn-xs ${u.is_active ? "btn-danger" : "btn-green"}" data-toggle-active="${u.id}" data-cur="${u.is_active}">
                      ${u.is_active ? "비활성화(즉시차단)" : "재활성화"}
                    </button>
                    <button class="btn btn-xs btn-outline" data-toggle-res="${u.id}" data-cur="${u.can_view_restricted}">제한권한 전환</button>` : "-"}
                </td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-header"><h3>AI 목회 비서 공급자 설정 & API 사용량</h3></div>
        <div class="panel-body">
          <form id="ai-cfg-form">
            <div class="form-row">
              <div class="form-group"><label>AI 공급자 (교체 가능)</label>
                <select name="provider">
                  <option value="local" ${aiCfg.provider === "local" ? "selected" : ""}>로컬 규칙 기반 ($0, 외부 전송 없음)</option>
                  <option value="gemini" ${aiCfg.provider === "gemini" ? "selected" : ""}>Google Gemini API (.env 키 필요)</option>
                  <option value="openai" ${aiCfg.provider === "openai" ? "selected" : ""}>OpenAI API (.env 키 필요)</option>
                </select>
              </div>
              <div class="form-group"><label>모델명</label><input name="model" value="${esc(aiCfg.model || "korean-ministry-rules-v1")}"></div>
            </div>
            <label class="inline-check" style="margin-bottom:10px;"><input type="checkbox" name="mask_pii_before_api" ${aiCfg.mask_pii_before_api !== false ? "checked" : ""}> 외부 AI API 전송 전 연락처·식별정보 자동 마스킹</label>
            <div style="font-size:12px;color:var(--text-muted);margin-bottom:10px;">
              누적 분석: ${settingsRes.ai_usage.calls}회 · 토큰: ${settingsRes.ai_usage.prompt_tokens + settingsRes.ai_usage.completion_tokens} · 예상비용: $${Number(settingsRes.ai_usage.cost_usd || 0).toFixed(4)}
            </div>
            ${isSysAdmin ? `<button class="btn btn-sm btn-primary" type="submit">AI 설정 저장</button>` : ""}
          </form>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h3>데이터베이스 백업 및 복구</h3>
          ${isSysAdmin ? `<button class="btn btn-sm btn-green" id="btn-run-backup">지금 백업 생성</button>` : ""}
        </div>
        <div class="panel-body">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:8px;">Google Workspace 연동 상태: <strong>${gCfg.oauth_configured ? "OAuth 키 설정됨" : "미연동 (로컬 운영 중)"}</strong> — ${esc(gCfg.status_note || "")}</div>
          ${(backupsRes.backups || []).map((b) => `
            <div style="display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid var(--border);font-size:12.5px;">
              <span><strong>${esc(b.filename)}</strong> (${Math.round(b.size_bytes / 1024)} KB)</span>
              <div style="display:flex;gap:6px;">
                <a class="btn btn-xs btn-outline" href="/api/admin/backups/download/${encodeURIComponent(b.filename)}">다운로드</a>
                ${isSysAdmin ? `<button class="btn btn-xs btn-danger" data-restore="${esc(b.filename)}">복구</button>` : ""}
              </div>
            </div>`).join("") || `<div class="empty-state">생성된 백업 파일이 없습니다.</div>`}
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header"><h3>전체 변경 이력 (Audit Logs · 최근 100건)</h3></div>
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead><tr><th>시각</th><th>수행자</th><th>대상</th><th>동작</th><th>사유 / 출처</th></tr></thead>
          <tbody>
            ${(logsRes.logs || []).slice(0, 30).map((l) => `
              <tr>
                <td style="font-size:12px;white-space:nowrap;">${esc(l.created_at.slice(0, 19))}</td>
                <td>${esc(l.actor_name || "시스템")}</td>
                <td><span class="badge badge-muted">${esc(l.entity_type)}#${esc(l.entity_id)}</span></td>
                <td><strong>${esc(l.action)}</strong></td>
                <td style="font-size:12.5px;">${esc(l.reason || "-")} <span style="color:var(--text-muted)">(${esc(l.source)})</span></td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>`;

  if (isSysAdmin) {
    container.querySelector("#btn-create-invite").onclick = () => openModal("새 교역자 초대 코드 발급", `
      <form id="inv-create-form">
        <div class="form-row"><div class="form-group"><label>이메일 *</label><input name="email" type="email" required></div><div class="form-group"><label>이름 *</label><input name="name" required></div></div>
        <div class="form-row-3">
          <div class="form-group"><label>직분</label><input name="title" value="부목사"></div>
          <div class="form-group"><label>권한 역할</label><select name="role"><option value="pastor">일반 교역자</option><option value="lead_pastor">총괄 교역자</option><option value="department_staff">부서 담당자</option><option value="system_admin">시스템 관리자</option></select></div>
          <div class="form-group"><label>부서</label><select name="department_id">${deptSelectOptions()}</select></div>
        </div>
        <label class="inline-check" style="margin-bottom:10px;"><input type="checkbox" name="can_view_restricted"> 제한 자료(심방·상담) 열람 권한 부여</label>
        <div id="inv-result"></div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">초대 코드 생성</button></div>
      </form>`, (root) => {
      root.querySelector("#inv-create-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const res = await api("/api/admin/invites", {
          method: "POST",
          body: { email: fd.get("email"), name: fd.get("name"), title: fd.get("title"), role: fd.get("role"), department_id: Number(fd.get("department_id")), can_view_restricted: !!fd.get("can_view_restricted") },
        });
        root.querySelector("#inv-result").innerHTML = `<div class="alert alert-success">초대 코드 발급 완료: <code>${esc(res.invite.token)}</code> (7일간 유효)</div>`;
      };
    });

    container.querySelectorAll("[data-toggle-active]").forEach((b) => {
      b.onclick = async () => {
        const next = Number(b.dataset.cur) ? 0 : 1;
        await api(`/api/admin/users/${b.dataset.toggleActive}`, { method: "PUT", body: { is_active: next, reason: next ? "계정 재활성화" : "퇴임/사역 종료 계정 비활성화" } });
        toast(next ? "계정이 재활성화되었습니다." : "계정이 비활성화되고 모든 세션이 즉시 차단되었습니다.", "success");
        window.renderCurrentView(true);
      };
    });
    container.querySelectorAll("[data-toggle-res]").forEach((b) => {
      b.onclick = async () => {
        const next = Number(b.dataset.cur) ? 0 : 1;
        await api(`/api/admin/users/${b.dataset.toggleRes}`, { method: "PUT", body: { can_view_restricted: next, reason: "제한 자료 열람 권한 변경" } });
        toast("제한 자료 열람 권한이 변경되었습니다.", "success");
        window.renderCurrentView(true);
      };
    });
    container.querySelector("#ai-cfg-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      await api("/api/admin/settings/ai_config", {
        method: "PUT",
        body: { provider: fd.get("provider"), model: fd.get("model"), mask_pii_before_api: !!fd.get("mask_pii_before_api"), retention_days: 90 },
      });
      toast("AI 설정이 저장되었습니다.", "success");
    };
    container.querySelector("#btn-run-backup").onclick = async () => {
      const res = await api("/api/admin/backups", { method: "POST", body: { label: "manual" } });
      toast(`백업 생성 완료: ${res.backup.filename}`, "success");
      window.renderCurrentView(true);
    };
    container.querySelectorAll("[data-restore]").forEach((b) => {
      b.onclick = async () => {
        if (!confirm(`'${b.dataset.restore}' 백업으로 복구하시겠습니까? 복구 전 현재 상태의 안전 백업이 자동 생성됩니다.`)) return;
        await api("/api/admin/backups/restore", { method: "POST", body: { filename: b.dataset.restore } });
        toast("데이터베이스가 성공적으로 복구되었습니다.", "success");
        window.renderCurrentView(true);
      };
    });
  }
};
