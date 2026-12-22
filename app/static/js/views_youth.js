/* 수원성교회 청년공동체 특화 화면: 광고 통합 관리(#ads), 월별 예배위원 일괄 입력, 5종 주일예배 공유자료 + 14개 자동 검수 */
window.Views = window.Views || {};

window.AdState = { targetSunday: "" };

function _nextSundayYMD() {
  const d = new Date();
  const add = (7 - d.getDay()) % 7;
  const sun = new Date(d.getFullYear(), d.getMonth(), d.getDate() + add);
  return formatLocalYMD(sun);
}

function _isImageAssetUrl(url) {
  if (!url) return false;
  return url.startsWith("/api/uploads/ads/") || /\.(png|jpe?g|webp|gif)(\?.*)?$/i.test(url);
}

async function _uploadAdImageFile(file) {
  if (!file) throw new Error("파일이 선택되지 않았습니다.");
  if (!file.type || !file.type.startsWith("image/")) {
    throw new Error("이미지 파일(PNG, JPG, WEBP, GIF)만 첨부할 수 있습니다.");
  }
  if (file.size > 10 * 1024 * 1024) {
    throw new Error("이미지 파일 크기는 10MB 이하만 가능합니다.");
  }
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("이미지 파일을 읽지 못했습니다."));
    reader.readAsDataURL(file);
  });
  return api("/api/uploads/image", {
    method: "POST",
    body: { filename: file.name || "ad-image.png", content_type: file.type, data_base64: dataUrl },
  });
}

window.openImageLightbox = function (url, title = "첨부 이미지") {
  const dlUrl = url.startsWith("/api/uploads/") ? `${url}${url.includes("?") ? "&" : "?"}download=1` : url;
  openModal(title, `
    <div style="text-align:center;">
      <img src="${esc(url)}" alt="${esc(title)}" style="max-width:100%;max-height:65vh;border-radius:10px;border:1px solid var(--border);background:#F4F0E7;">
    </div>
    <div class="modal-actions">
      <a class="btn btn-green" href="${esc(dlUrl)}" download target="_blank" rel="noopener">원본 다운로드</a>
      <button type="button" class="btn btn-outline" onclick="closeModal()">닫기</button>
    </div>`);
};

window.openAdModal = function (existing = null) {
  const isEdit = !!existing;
  const ad = existing || {
    title: "", category: "청년공동체 행사", department_id: (window.AppState.user && window.AppState.user.department_id) || "",
    ad_start_date: todayLocalYMD(), ad_end_date: _nextSundayYMD(),
    event_start_date: "", event_end_date: "", recruit_start_date: "", recruit_end_date: "",
    sort_order: 100, status: "활성", is_confirmed: 1, is_welcome_linked: 0,
    use_bulletin: 1, use_oral: 1, use_video: 1, is_media_only: 0,
    bulletin_text: "", oral_text: "", video_text: "", media_url: "", qr_url: "", contact_info: "",
  };
  const cats = [
    "정기 예배", "절기 및 특별예배", "교회 공동 행사", "청년공동체 행사", "헌금",
    "양육 및 훈련", "사역팀 모집", "비전트립 및 단기선교", "일반 공지", "새가족 등록",
    "결혼·임명·군입대·전역 등 축복 안내",
  ];

  openModal(isEdit ? `광고 수정 · ${ad.title}` : "새 광고 등록 (주보·구두·영상 통합)", `
    <form id="ad-modal-form">
      <div class="form-row">
        <div class="form-group"><label>광고 제목 *</label><input name="title" type="text" required value="${esc(ad.title)}" placeholder="예: 청년 해피데이, 영상팀 모집"></div>
        <div class="form-group"><label>광고 분류</label>
          <select name="category">${cats.map((c) => `<option ${ad.category === c ? "selected" : ""}>${c}</option>`).join("")}</select>
        </div>
      </div>
      <div class="form-row-3">
        <div class="form-group"><label>배열 순서</label><input name="sort_order" type="number" value="${ad.sort_order || 100}"></div>
        <div class="form-group"><label>상태</label>
          <select name="status">${["활성", "휴회", "종료"].map((s) => `<option ${ad.status === s ? "selected" : ""}>${s}</option>`).join("")}</select>
        </div>
        <div class="form-group"><label>문의처</label><input name="contact_info" type="text" value="${esc(ad.contact_info || "")}" placeholder="문의: 팀장 홍길동"></div>
      </div>
      <div class="form-row">
        <div class="form-group"><label>광고 게재 시작일</label><input name="ad_start_date" type="date" value="${esc(ad.ad_start_date || "")}"></div>
        <div class="form-group"><label>광고 게재 종료일 (이후 자동 제외)</label><input name="ad_end_date" type="date" value="${esc(ad.ad_end_date || "")}"></div>
      </div>
      <div class="form-row">
        <div class="form-group"><label>모집 마감일 (게재 종료와 별도 관리)</label><input name="recruit_end_date" type="date" value="${esc(ad.recruit_end_date || "")}"></div>
        <div class="form-group"><label>행사일</label><input name="event_start_date" type="date" value="${esc(ad.event_start_date || "")}"></div>
      </div>
      <div style="display:flex;gap:14px;flex-wrap:wrap;padding:8px 10px;background:var(--bg);border:1px solid var(--border);border-radius:6px;margin-bottom:12px;">
        <label class="inline-check"><input type="checkbox" name="use_bulletin" ${ad.use_bulletin ? "checked" : ""}> <strong>주보 게재</strong></label>
        <label class="inline-check"><input type="checkbox" name="use_oral" ${ad.use_oral ? "checked" : ""}> <strong>구두광고</strong></label>
        <label class="inline-check"><input type="checkbox" name="use_video" ${ad.use_video ? "checked" : ""}> <strong>영상 자막</strong></label>
        <label class="inline-check"><input type="checkbox" name="is_media_only" ${ad.is_media_only ? "checked" : ""}> 이미지/영상 전용 (자막에 첨부이미지 안내)</label>
        <label class="inline-check"><input type="checkbox" name="is_welcome_linked" ${ad.is_welcome_linked ? "checked" : ""}> 소개와 환영 연계</label>
        <label class="inline-check"><input type="checkbox" name="is_confirmed" ${ad.is_confirmed ? "checked" : ""}> 확정</label>
      </div>
      <div class="form-group"><label>1) 주보 문안</label><textarea name="bulletin_text" placeholder="일시(12.27.(주일)), 장소, 대상, 신청방법 등 명확히 기재">${esc(ad.bulletin_text || "")}</textarea></div>
      <div class="form-group"><label>2) 구두광고 멘트 (인도자 낭독용 · '다음 세대' 표현 지양)</label><textarea name="oral_text" placeholder="비워두면 주보 문안 기반으로 '<제목> 안내입니다.' 초안이 생성됩니다.">${esc(ad.oral_text || "")}</textarea></div>
      <div class="form-group"><label>3) 영상 자막 문안 (이미지 전용 체크 시 '(첨부된 이미지를 띄워주세요.)' 자동 출력)</label><textarea name="video_text">${esc(ad.video_text || "")}</textarea></div>
      <div class="form-group">
        <label>첨부 광고 이미지 (포스터 · 화면 송출용 — 클릭 선택 · 드래그 앤 드롭 · 클립보드 붙여넣기 지원)</label>
        <input type="file" id="ad-img-file-input" accept="image/png,image/jpeg,image/webp,image/gif" class="hidden">
        <div id="ad-img-preview-wrap"></div>
        <div id="ad-img-dropzone" class="ad-dropzone">
          <div class="ad-dropzone-title">🖼️ 클릭하여 이미지 선택 또는 여기에 끌어다 놓기</div>
          <div class="ad-dropzone-sub">PNG · JPG · WEBP · GIF (최대 10MB) · 카톡 이미지 복사 후 이 창에서 Ctrl/Cmd+V 붙여넣기 가능</div>
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>이미지 경로 / 외부 링크 (Google Drive 등)</label>
          <input name="media_url" id="ad-media-url-input" type="text" value="${esc(ad.media_url || "")}" placeholder="파일을 첨부하면 자동 입력되거나 Google Drive 링크를 붙여넣으세요">
        </div>
        <div class="form-group">
          <label style="display:flex;justify-content:space-between;align-items:center;">
            <span>QR 이미지 / 신청 링크</span>
            <button type="button" class="btn btn-xs btn-outline" id="btn-upload-qr-img" style="padding:2px 8px;font-size:11px;">+ QR 이미지 첨부</button>
          </label>
          <input type="file" id="ad-qr-file-input" accept="image/png,image/jpeg,image/webp,image/gif" class="hidden">
          <input name="qr_url" id="ad-qr-url-input" type="text" value="${esc(ad.qr_url || "")}" placeholder="신청폼 URL 또는 QR 이미지 첨부">
          <div id="ad-qr-preview-wrap" style="margin-top:6px;"></div>
        </div>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">취소</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "수정 저장" : "광고 등록"}</button>
      </div>
    </form>`, (root) => {
    const form = root.querySelector("#ad-modal-form");
    const mediaInp = root.querySelector("#ad-media-url-input");
    const qrInp = root.querySelector("#ad-qr-url-input");
    const fileInp = root.querySelector("#ad-img-file-input");
    const qrFileInp = root.querySelector("#ad-qr-file-input");
    const dropzone = root.querySelector("#ad-img-dropzone");
    const previewWrap = root.querySelector("#ad-img-preview-wrap");
    const qrPreviewWrap = root.querySelector("#ad-qr-preview-wrap");

    const renderMediaPreview = () => {
      const url = (mediaInp.value || "").trim();
      if (_isImageAssetUrl(url)) {
        const dlUrl = url.startsWith("/api/uploads/") ? `${url}?download=1` : url;
        previewWrap.innerHTML = `
          <div class="ad-preview-card">
            <img src="${esc(url)}" class="ad-preview-img" id="ad-modal-thumb-img" alt="광고 이미지 미리보기">
            <div style="flex:1;min-width:0;">
              <div style="font-size:12.5px;font-weight:700;color:var(--text);">광고 이미지가 첨부되었습니다</div>
              <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px;word-break:break-all;">${esc(url.split("/").pop())}</div>
              <div style="display:flex;gap:6px;margin-top:7px;">
                <a class="btn btn-xs btn-green" href="${esc(dlUrl)}" download target="_blank" rel="noopener">원본 다운로드</a>
                <button type="button" class="btn btn-xs btn-outline" id="btn-ad-img-remove">이미지 제거</button>
              </div>
            </div>
          </div>`;
        previewWrap.querySelector("#ad-modal-thumb-img").onclick = () => window.open(url, "_blank");
        previewWrap.querySelector("#btn-ad-img-remove").onclick = () => {
          mediaInp.value = "";
          renderMediaPreview();
        };
      } else {
        previewWrap.innerHTML = "";
      }
    };

    const renderQrPreview = () => {
      const url = (qrInp.value || "").trim();
      if (_isImageAssetUrl(url)) {
        qrPreviewWrap.innerHTML = `
          <div style="display:flex;align-items:center;gap:8px;padding:6px 8px;border:1px solid var(--border);border-radius:8px;background:#FAF8F4;">
            <img src="${esc(url)}" style="width:42px;height:42px;object-fit:contain;border-radius:4px;background:#fff;border:1px solid var(--border);">
            <span style="font-size:11.5px;color:var(--text-secondary);flex:1;">QR 이미지 첨부됨</span>
            <button type="button" class="btn btn-xs btn-ghost" id="btn-qr-img-remove">제거</button>
          </div>`;
        qrPreviewWrap.querySelector("#btn-qr-img-remove").onclick = () => { qrInp.value = ""; renderQrPreview(); };
      } else {
        qrPreviewWrap.innerHTML = "";
      }
    };

    const handleMainUpload = async (file) => {
      if (!file) return;
      dropzone.querySelector(".ad-dropzone-title").textContent = "⏳ 이미지 업로드 중...";
      try {
        const res = await _uploadAdImageFile(file);
        mediaInp.value = res.url;
        renderMediaPreview();
        toast(`이미지가 첨부되었습니다 (${Math.max(1, Math.round(res.size_bytes / 1024))}KB).`, "success");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        dropzone.querySelector(".ad-dropzone-title").textContent = "🖼️ 클릭하여 이미지 선택 또는 여기에 끌어다 놓기";
        fileInp.value = "";
      }
    };

    dropzone.onclick = () => fileInp.click();
    fileInp.onchange = () => { if (fileInp.files && fileInp.files[0]) handleMainUpload(fileInp.files[0]); };
    dropzone.ondragover = (e) => { e.preventDefault(); dropzone.classList.add("dragover"); };
    dropzone.ondragleave = () => dropzone.classList.remove("dragover");
    dropzone.ondrop = (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) handleMainUpload(f);
    };
    form.addEventListener("paste", (e) => {
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (const it of items) {
        if (it.type && it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f) { handleMainUpload(f); break; }
        }
      }
    });

    root.querySelector("#btn-upload-qr-img").onclick = () => qrFileInp.click();
    qrFileInp.onchange = async () => {
      const f = qrFileInp.files && qrFileInp.files[0];
      if (!f) return;
      try {
        const res = await _uploadAdImageFile(f);
        qrInp.value = res.url;
        renderQrPreview();
        toast("QR 이미지가 첨부되었습니다.", "success");
      } catch (err) { toast(err.message, "error"); }
      qrFileInp.value = "";
    };

    mediaInp.oninput = renderMediaPreview;
    qrInp.oninput = renderQrPreview;
    renderMediaPreview();
    renderQrPreview();

    form.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {
        title: fd.get("title"),
        category: fd.get("category"),
        sort_order: Number(fd.get("sort_order") || 100),
        status: fd.get("status"),
        contact_info: fd.get("contact_info"),
        ad_start_date: fd.get("ad_start_date") || null,
        ad_end_date: fd.get("ad_end_date") || null,
        recruit_end_date: fd.get("recruit_end_date") || null,
        event_start_date: fd.get("event_start_date") || null,
        use_bulletin: fd.get("use_bulletin") ? 1 : 0,
        use_oral: fd.get("use_oral") ? 1 : 0,
        use_video: fd.get("use_video") ? 1 : 0,
        is_media_only: fd.get("is_media_only") ? 1 : 0,
        is_welcome_linked: fd.get("is_welcome_linked") ? 1 : 0,
        is_confirmed: fd.get("is_confirmed") ? 1 : 0,
        bulletin_text: fd.get("bulletin_text"),
        oral_text: fd.get("oral_text"),
        video_text: fd.get("video_text"),
        media_url: fd.get("media_url"),
        qr_url: fd.get("qr_url"),
      };
      if (isEdit) await api(`/api/ads/${ad.id}`, { method: "PUT", body });
      else await api("/api/ads", { method: "POST", body });
      closeModal();
      toast(isEdit ? "광고가 수정되었습니다." : "새 광고가 등록되었습니다.", "success");
      window.renderCurrentView(true);
    };
  });
};

window.Views.ads = async function (container) {
  if (!window.AdState.targetSunday) window.AdState.targetSunday = _nextSundayYMD();
  const data = await api(`/api/ads?target_sunday=${encodeURIComponent(window.AdState.targetSunday)}`);
  const ads = data.ads || [];

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h2>광고관리 (주보 · 구두광고 · 영상 자막 통합)</h2>
        <p class="page-subtitle">한 번 입력한 광고 원본에서 주보·구두광고·영상 자막을 자동 분리하고, 게재 종료일이 지난 광고는 자동 제외합니다.</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-primary" onclick="openAdModal()">+ 새 광고 등록</button>
        <a class="btn btn-outline" href="/api/ads/export?target_sunday=${encodeURIComponent(data.target_sunday)}&format=print" target="_blank" rel="noopener">광고 인쇄 / PDF</a>
        <a class="btn btn-green" href="/api/ads/export?target_sunday=${encodeURIComponent(data.target_sunday)}&format=word" download>Word(.doc) 다운로드</a>
        <button class="btn btn-outline" onclick="location.hash='#cuesheets'">큐시트 · 5종 공유자료 →</button>
      </div>
    </div>

    <div class="toolbar">
      <label style="font-size:12.5px;font-weight:700;color:var(--navy);">기준 주일:</label>
      <input type="date" id="ad-target-sunday" value="${esc(data.target_sunday)}" style="width:auto;">
      <span class="badge badge-confirmed">활성 ${data.active_ads.length}건</span>
      <span class="badge badge-muted">만료/휴회 자동제외 ${data.expired_or_inactive_count}건</span>
      <div style="margin-left:auto;display:flex;align-items:center;gap:6px;">
        <span style="font-size:12.5px;font-weight:700;">새가족 고정 광고:</span>
        <button class="pill-tab ${data.newcomer_ad_mode === "regular" ? "active" : ""}" data-nc-mode="regular">일반 기간</button>
        <button class="pill-tab ${data.newcomer_ad_mode === "vacation" ? "active" : ""}" data-nc-mode="vacation">방학 중</button>
      </div>
    </div>

    <div class="alert alert-info" style="font-size:12.5px;">
      <strong>새가족 등록 고정 광고 (일반 광고 마지막 자동 배치):</strong> ${esc(data.newcomer_ad_text)}
    </div>

    <div class="panel">
      <div class="panel-body flush table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>순서</th><th>분류</th><th>이미지</th><th>광고 제목</th><th>채널 분리</th><th>게재 기간</th><th>상태</th><th>확정</th><th></th></tr>
          </thead>
          <tbody>
            ${ads.map((a) => `
              <tr class="${a.is_active_for_sunday ? "" : "row-cancelled"}">
                <td class="nowrap"><strong>${a.sort_order}</strong></td>
                <td class="nowrap"><span class="badge badge-muted">${esc(a.category)}</span></td>
                <td class="nowrap">
                  ${_isImageAssetUrl(a.media_url)
                    ? `<img src="${esc(a.media_url)}" class="ad-thumb" alt="${esc(a.title)}" title="클릭하여 원본 크게 보기 · 다운로드" onclick='openImageLightbox(${JSON.stringify(a.media_url)}, ${JSON.stringify(a.title)})'>`
                    : (a.media_url ? `<a class="btn btn-xs btn-outline" href="${esc(a.media_url)}" target="_blank" rel="noopener">링크 ↗</a>` : `<span style="color:var(--text-muted);font-size:11.5px;">-</span>`)}
                </td>
                <td>
                  <strong>${esc(a.title)}</strong>
                  ${a.is_media_only ? `<span class="badge badge-changed">이미지전용</span>` : ""}
                  ${a.is_welcome_linked ? `<span class="badge badge-info">소개·환영</span>` : ""}
                  ${_isImageAssetUrl(a.qr_url) ? `<span class="badge badge-confirmed" style="cursor:pointer;" onclick='openImageLightbox(${JSON.stringify(a.qr_url)}, ${JSON.stringify(a.title + " QR")})'>QR 첨부</span>` : ""}
                  <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">${esc((a.bulletin_text || "").slice(0, 80))}</div>
                </td>
                <td class="nowrap">
                  ${a.use_bulletin ? `<span class="badge badge-confirmed">주보</span>` : `<span class="badge badge-muted">주보X</span>`}
                  ${a.use_oral ? `<span class="badge badge-info">구두</span>` : `<span class="badge badge-muted">구두X</span>`}
                  ${a.use_video ? `<span class="badge badge-changed">영상</span>` : `<span class="badge badge-muted">영상X</span>`}
                </td>
                <td class="nowrap" style="font-size:12px;">${esc(a.ad_start_date || "-")} ~ ${esc(a.ad_end_date || "상시")}${!a.is_active_for_sunday ? `<div style="color:var(--red);font-weight:700;">기준 주일 자동제외</div>` : ""}</td>
                <td class="nowrap">${statusBadge(a.status)}</td>
                <td class="nowrap">${a.is_confirmed ? `<span class="badge badge-confirmed">확정</span>` : `<span class="badge badge-warn">미확정</span>`}</td>
                <td class="nowrap"><button class="btn btn-xs btn-outline" onclick='openAdModal(${JSON.stringify(a).replace(/'/g, "&#39;")})'>편집</button></td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>`;

  container.querySelector("#ad-target-sunday").onchange = (e) => {
    window.AdState.targetSunday = e.target.value;
    window.renderCurrentView();
  };
  container.querySelectorAll("[data-nc-mode]").forEach((btn) => {
    btn.onclick = async () => {
      await api("/api/ads/newcomer-mode", { method: "PUT", body: { mode: btn.dataset.ncMode } });
      toast(`새가족 고정 광고가 '${btn.dataset.ncMode === "vacation" ? "방학 중" : "일반 기간"}' 문안으로 변경되었습니다.`, "success");
      window.renderCurrentView(true);
    };
  });
};

// =========================================================================
// Monthly Worship Servants Batch Modal (Section 9)
// =========================================================================
window.openMonthlyServantsModal = async function (ym = null) {
  const targetYm = ym || todayLocalYMD().slice(0, 7);
  const data = await api(`/api/monthly-servants?year_month=${encodeURIComponent(targetYm)}&service_type=${encodeURIComponent("청년예배")}`);
  const firstRoles = (data.sundays[0] && data.sundays[0].roles) || {};

  const html = `
    <form id="ms-batch-form">
      <div class="alert alert-info" style="font-size:12.5px;">
        매월 한 번 입력하거나 <strong>카톡 예배위원 텍스트를 그대로 붙여넣으면</strong> 해당 월의 모든 주일(4주/5주) 예배위원, 큐시트, 예배준비방 공유자료에 자동 연결됩니다.
      </div>
      <div style="background:var(--bg);border:1px solid var(--border-strong);border-radius:8px;padding:10px 12px;margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <strong style="font-size:12.5px;color:var(--green);">카톡 텍스트 복붙으로 자동 채우기</strong>
          <button type="button" class="btn btn-xs btn-green" id="btn-ms-parse-paste">텍스트 자동 인식 → 아래 표 채우기</button>
        </div>
        <textarea id="ms-paste-box" style="min-height:76px;font-size:12.5px;" placeholder="예:&#10;12월 예배위원 올립니다:)&#10;6일 기도 유윤서 봉헌 김진선&#10;13일 기도 박주희 봉헌 안성빈&#10;20일 기도 화예찬 봉헌 김승찬&#10;27일 기도 국하은 봉헌 강민구"></textarea>
      </div>
      <div class="form-row">
        <div class="form-group"><label>대상 연월</label><input id="ms-ym" name="year_month" type="month" value="${esc(targetYm)}"></div>
        <div class="form-group"><label>예배 구분</label><input name="service_type" type="text" value="청년예배" readonly></div>
      </div>
      <div style="font-weight:700;font-size:13px;color:var(--navy);margin:6px 0;">1) 월 공통 고정 역할 (전체 주일 일괄 반영)</div>
      <div class="form-row-3">
        <div class="form-group"><label>인도</label><input name="fix_leader" type="text" value="${esc((firstRoles["예배 인도"] || {}).name || "")}" placeholder="예: 윤현호 목사"></div>
        <div class="form-group"><label>예배로 초청</label><input name="fix_invite" type="text" value="${esc((firstRoles["예배로 초청"] || {}).name || "")}" placeholder="예: 조인환 전도사"></div>
        <div class="form-group"><label>인사 및 광고</label><input name="fix_ads" type="text" value="${esc((firstRoles["인사 및 광고"] || {}).name || "")}" placeholder="예: 윤현호 목사"></div>
      </div>
      <div style="font-weight:700;font-size:13px;color:var(--navy);margin:10px 0 6px;">2) 주일별 예배위원 (기도 · 봉헌 · 설교)</div>
      <div class="table-wrap">
      <table class="data-table">
        <thead><tr><th>주일</th><th>반복 규칙</th><th>기도위원</th><th>봉헌위원</th><th>설교자</th></tr></thead>
        <tbody>
          ${data.sundays.map((s) => `
            <tr data-sun-date="${esc(s.date)}">
              <td class="nowrap"><strong>${esc(s.label)}</strong><div style="font-size:11px;color:var(--text-muted)">${esc(s.date)}</div></td>
              <td style="font-size:11.5px;">${(s.rules.alerts || []).map((al) => `<span class="badge badge-warn">${esc(al.label.split("·")[1] || al.label)}</span>`).join(" ") || "-"}</td>
              <td><input type="text" class="ms-prayer" style="min-width:88px;padding:5px 7px;" value="${esc((s.roles["대표기도"] || {}).name || "")}" placeholder="이름 입력"></td>
              <td><input type="text" class="ms-offering" style="min-width:88px;padding:5px 7px;" value="${esc((s.roles["봉헌"] || {}).name || "")}" placeholder="이름 입력"></td>
              <td><input type="text" class="ms-preacher" style="min-width:96px;padding:5px 7px;" value="${esc((s.roles["설교"] || {}).name || "")}" placeholder="예: 이우성 목사"></td>
            </tr>`).join("")}
        </tbody>
      </table>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">취소</button>
        <button type="submit" class="btn btn-primary">월별 예배위원 일괄 저장</button>
      </div>
    </form>`;

  openModal(`월별 예배위원 일괄 입력 (${targetYm})`, html, (root) => {
    root.querySelector("#ms-ym").onchange = (e) => {
      if (e.target.value) window.openMonthlyServantsModal(e.target.value);
    };
    root.querySelector("#btn-ms-parse-paste").onclick = () => {
      const txt = root.querySelector("#ms-paste-box").value || "";
      const lines = txt.split("\n").map((l) => l.trim()).filter(Boolean);
      let filled = 0;
      const rowsByDay = {};
      root.querySelectorAll("tr[data-sun-date]").forEach((tr) => {
        const dayNum = Number(tr.dataset.sunDate.slice(8, 10));
        rowsByDay[dayNum] = tr;
      });
      for (const ln of lines) {
        const dm = ln.match(/^(?:\d{1,2}\s*[월/.\-]\s*)?(\d{1,2})\s*일?\b/);
        if (!dm) continue;
        const tr = rowsByDay[Number(dm[1])];
        if (!tr) continue;
        const pm = ln.match(/기도(?:위원)?\s*[:：]?\s*([가-힣]{2,4})/);
        const om = ln.match(/봉헌(?:위원)?\s*[:：]?\s*([가-힣]{2,4})/);
        const sm = ln.match(/설교(?:자)?\s*[:：]?\s*([가-힣]{2,4}(?:\s*(?:목사|전도사|부목사))?)/);
        if (pm) { tr.querySelector(".ms-prayer").value = pm[1].trim(); filled++; }
        if (om) { tr.querySelector(".ms-offering").value = om[1].trim(); filled++; }
        if (sm) { tr.querySelector(".ms-preacher").value = sm[1].trim(); filled++; }
      }
      if (filled > 0) toast(`텍스트에서 예배위원 ${filled}개 항목을 표에 자동 입력했습니다. 확인 후 저장해 주세요.`, "success");
      else toast("현재 선택된 연월의 주일 날짜와 일치하는 예배위원 줄을 찾지 못했습니다. 상단 대상 연월을 확인해 주세요.", "error");
    };
    root.querySelector("#ms-batch-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const sundays = Array.from(root.querySelectorAll("tr[data-sun-date]")).map((tr) => ({
        date: tr.dataset.sunDate,
        roles: {
          "대표기도": tr.querySelector(".ms-prayer").value.trim(),
          "봉헌": tr.querySelector(".ms-offering").value.trim(),
          "설교": tr.querySelector(".ms-preacher").value.trim(),
        },
      }));
      await api("/api/monthly-servants", {
        method: "POST",
        body: {
          year_month: fd.get("year_month"),
          service_type: "청년예배",
          monthly_fixed: {
            "예배 인도": fd.get("fix_leader"),
            "예배로 초청": fd.get("fix_invite"),
            "인사 및 광고": fd.get("fix_ads"),
          },
          sundays,
        },
      });
      closeModal();
      toast(`${fd.get("year_month")} 월별 예배위원이 저장되어 큐시트·공유자료에 반영되었습니다.`, "success");
      window.renderCurrentView(true);
    };
  });
};
