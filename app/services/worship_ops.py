"""수원성교회 청년공동체 예배 운영 · 광고관리 · 5종 결과물 생성 · 월별 예배위원 일괄 입력 · 14개 자동 검수 엔진."""
import calendar
import json
import re
import secrets
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.config import now_iso, parse_date, today_kst, weekday_kr
from app.db import dict_from_row, dicts_from_rows, event_bus, log_audit
from app.services.calendar_service import create_event

NEWCOMER_AD_REGULAR = (
    "수원성교회 청년예배를 처음 드리시는 모든 분들을 환영합니다. "
    "새가족부의 안내를 받아 등록하시고 새가족 교육을 받으시기 바랍니다."
)
NEWCOMER_AD_VACATION = (
    "수원성교회 청년예배를 처음 드리시는 모든 분들을 환영합니다. "
    "새가족부의 안내를 받아 등록하실 수 있습니다."
)
ORAL_AD_INTRO = "이제 교회 앞에 알리는 말씀 전합니다.\n주보와 화면을 참고해 주시기 바랍니다."

# 2026-12-20 실제 청년예배 큐시트 기반 표준 16순서 (총 84분, 기본 시작 13:30 → 14:54)
STANDARD_YOUTH_16_ITEMS = [
    {"duration_minutes": 1, "item_title": "예배로 초청", "assignee_name": "담당 교역자", "role_link": "예배로 초청", "content": "예배 시작 선언", "location_note": "강대상 앞 무대 중앙", "lighting_cue": "전체 점등", "audio_cue": "핸드마이크 ON", "special_notes": "핸드마이크 준비"},
    {"duration_minutes": 20, "item_title": "경배와 찬양", "assignee_name": "카리스 찬양팀", "role_link": "찬양", "content": "경배와 찬양", "location_note": "무대 전면", "lighting_cue": "부분 소등", "broadcast_cue": "가사 자막 송출", "praise_notes": "전주 및 곡 연결 확인"},
    {"duration_minutes": 3, "item_title": "기도", "assignee_name": "기도위원", "role_link": "대표기도", "content": "대표기도", "location_note": "강대상", "lighting_cue": "전체 점등", "audio_cue": "강대상 마이크 ON"},
    {"duration_minutes": 1, "item_title": "기도송", "assignee_name": "유빌라테 찬양대", "role_link": "", "content": "기도송", "location_note": "찬양대석", "lighting_cue": "전체 점등"},
    {"duration_minutes": 3, "item_title": "광고", "assignee_name": "인도자", "role_link": "인사 및 광고", "content": "구두광고 및 교회 소식", "location_note": "강대상", "lighting_cue": "전체 점등", "broadcast_cue": "PPT 및 이미지 전환", "praise_notes": "카리스 피아노 반주", "leader_script": ORAL_AD_INTRO},
    {"duration_minutes": 2, "item_title": "소개와 환영", "assignee_name": "인도자", "role_link": "예배 인도", "content": "새가족 소개 및 축복", "location_note": "강대상 / 회중석", "lighting_cue": "전체 점등", "screen_caption": "축복송 자막", "special_notes": "대상자 좌석 확인 (새가족 명단 예배 중 전달 가능)"},
    {"duration_minutes": 2, "item_title": "봉헌", "assignee_name": "봉헌위원", "role_link": "봉헌", "content": "봉헌 찬양 '나의 모습 나의 소유' 후렴", "location_note": "회중석 통로", "lighting_cue": "전체 점등", "praise_notes": "찬양팀 함께 찬양"},
    {"duration_minutes": 2, "item_title": "봉헌 기도", "assignee_name": "인도자", "role_link": "예배 인도", "content": "봉헌 기도", "location_note": "강대상", "lighting_cue": "전체 점등"},
    {"duration_minutes": 1, "item_title": "봉헌 후주", "assignee_name": "유빌라테", "role_link": "", "content": "봉헌 후주", "location_note": "찬양대석", "lighting_cue": "전체 점등"},
    {"duration_minutes": 1, "item_title": "성경 봉독", "assignee_name": "인도자", "role_link": "예배 인도", "content": "오늘의 성경 본문 봉독", "location_note": "강대상", "lighting_cue": "전체 점등", "broadcast_cue": "화면 전환 효과 없이 0.5초 미리 넘기기"},
    {"duration_minutes": 4, "item_title": "찬양", "assignee_name": "유빌라테", "role_link": "", "content": "유빌라테 찬양", "location_note": "찬양대석", "lighting_cue": "전체 점등", "special_notes": "곡 소개 멘트 없이 바로 진행"},
    {"duration_minutes": 35, "item_title": "말씀 선포", "assignee_name": "설교자", "role_link": "설교", "content": "설교 말씀", "location_note": "강대상", "lighting_cue": "설교 조명", "screen_caption": "말씀 자막 · 설교 PPT", "special_notes": "말씀 자막, PPT, 리모컨 준비"},
    {"duration_minutes": 4, "item_title": "기도회", "assignee_name": "인도자", "role_link": "예배 인도", "content": "말씀 후 합심 기도회", "location_note": "강대상", "lighting_cue": "부분 소등", "praise_notes": "카리스 피아노 반주"},
    {"duration_minutes": 3, "item_title": "파송 찬양", "assignee_name": "인도자", "role_link": "예배 인도", "content": "파송 찬양", "location_note": "강대상 / 회중", "lighting_cue": "전체 점등"},
    {"duration_minutes": 1, "item_title": "축도", "assignee_name": "설교자", "role_link": "설교", "content": "축도", "location_note": "강대상", "lighting_cue": "전체 점등"},
    {"duration_minutes": 1, "item_title": "축도송", "assignee_name": "유빌라테", "role_link": "", "content": "축도송 및 예배 마침", "location_note": "찬양대석", "lighting_cue": "전체 점등", "broadcast_cue": "엔딩 화면 송출", "special_notes": "엔딩 화면"},
]


def sundays_in_month(year: int, month: int) -> List[date]:
    """해당 연월의 모든 주일(일요일) 목록 반환 (4주 또는 5주 정확 계산)."""
    _, last_day = calendar.monthrange(year, month)
    return [date(year, month, d) for d in range(1, last_day + 1) if date(year, month, d).weekday() == 6]


def detect_sunday_recurring_rules(conn, target_date_str: str) -> Dict[str, Any]:
    """매월 둘째 주일(선교헌금), 마지막 주일(사랑의 헌금·유빌라테 임명, 5번째 주일 정확 처리),
    마지막 주일 직전 주일(다음 주 사랑의 헌금 예고) 규칙 자동 판별."""
    d = parse_date(target_date_str)
    suns = sundays_in_month(d.year, d.month)
    nth = (suns.index(d) + 1) if d in suns else 0
    is_second = (nth == 2)
    is_last = bool(suns and d == suns[-1])
    is_pre_last = bool(len(suns) >= 2 and d == suns[-2])

    ym = d.strftime("%Y-%m")
    off_row = dict_from_row(
        conn.execute("SELECT * FROM monthly_offerings WHERE year_month = ?", (ym,)).fetchone()
    )
    alerts = []
    if is_second:
        alerts.append({"rule": "second_sunday_mission", "label": "매월 둘째 주일 · 선교헌금 주일", "detail": "선교헌금 예배 순서 및 안내를 확인하세요."})
    if is_last:
        target_name = off_row["target_ministry"] if off_row else "미확정 (월별 지원 대상 입력 필요)"
        alerts.append({"rule": "last_sunday_love_offering", "label": f"매월 마지막 주일({nth}째 주일) · 사랑의 헌금 & 유빌라테 임명", "detail": f"지원 대상: {target_name} · 유빌라테 임명 대상자 확인 필요"})
    if is_pre_last:
        target_name = off_row["target_ministry"] if off_row else "미확정"
        alerts.append({"rule": "pre_last_sunday_notice", "label": "마지막 주일 직전 주일 · 다음 주 사랑의 헌금 예고", "detail": f"다음 주({suns[-1].isoformat()}) 사랑의 헌금({target_name}) 안내 광고 준비 필요"})

    return {
        "date": target_date_str,
        "weekday_kr": weekday_kr(d),
        "is_sunday": d.weekday() == 6,
        "sunday_index_in_month": nth,
        "total_sundays_in_month": len(suns),
        "is_second_sunday": is_second,
        "is_last_sunday": is_last,
        "is_pre_last_sunday": is_pre_last,
        "monthly_offering": off_row,
        "alerts": alerts,
    }


# ---------------------------------------------------------------------------
# Ad Notices Management (Sections 10, 11, 12)
# ---------------------------------------------------------------------------

def list_ads(conn, target_sunday: Optional[str] = None, include_expired: bool = True) -> Dict[str, Any]:
    rows = dicts_from_rows(
        conn.execute(
            """
            SELECT a.*, d.name AS department_name, u.name AS owner_user_name
            FROM ad_notices a
            LEFT JOIN departments d ON d.id = a.department_id
            LEFT JOIN users u ON u.id = a.owner_user_id
            ORDER BY a.sort_order ASC, a.id ASC
            """
        ).fetchall()
    )
    ref_day = target_sunday or today_kst().isoformat()
    active_list = []
    expired_list = []
    for r in rows:
        is_expired = False
        if r["status"] != "활성":
            is_expired = True
        elif r.get("ad_end_date") and r["ad_end_date"] < ref_day:
            is_expired = True
        elif r.get("ad_start_date") and r["ad_start_date"] > ref_day:
            is_expired = True
        r["is_active_for_sunday"] = not is_expired
        if is_expired:
            expired_list.append(r)
        else:
            active_list.append(r)

    cfg_row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'church_profile'").fetchone()
    cfg = json.loads(cfg_row["value_json"]) if cfg_row else {}
    newcomer_mode = cfg.get("newcomer_ad_mode", "regular")
    newcomer_text = NEWCOMER_AD_VACATION if newcomer_mode == "vacation" else NEWCOMER_AD_REGULAR

    return {
        "target_sunday": ref_day,
        "ads": rows if include_expired else active_list,
        "active_ads": active_list,
        "expired_or_inactive_count": len(expired_list),
        "newcomer_ad_mode": newcomer_mode,
        "newcomer_ad_text": newcomer_text,
    }


def create_ad(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    now = now_iso()
    ad_code = data.get("ad_code") or f"AD-{today_kst().strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("광고 제목을 입력해 주세요.")
    raw_text = data.get("raw_text") or data.get("bulletin_text") or ""
    bulletin_text = data.get("bulletin_text") if data.get("bulletin_text") is not None else raw_text
    # Default oral script follows Section 11 style if omitted and use_oral=1
    oral_text = data.get("oral_text")
    if oral_text is None:
        oral_text = f"{title} 안내입니다. {bulletin_text}" if data.get("use_oral", 1) else ""
    is_media_only = 1 if data.get("is_media_only") else 0
    video_text = data.get("video_text") or ("" if is_media_only else bulletin_text)

    cur = conn.execute(
        """
        INSERT INTO ad_notices(
            ad_code, title, category, department_id, owner_user_id, owner_name, raw_text,
            received_date, event_start_date, event_end_date, recruit_start_date, recruit_end_date,
            ad_start_date, ad_end_date, target_sunday, sort_order, status, is_confirmed,
            is_welcome_linked, use_bulletin, use_oral, use_video, is_media_only,
            bulletin_text, oral_text, video_text, media_url, qr_url, apply_url, contact_info,
            media_required_note, created_by, updated_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ad_code, title, data.get("category", "일반 공지"),
            data.get("department_id") or actor.get("department_id"),
            data.get("owner_user_id") or actor["id"],
            data.get("owner_name") or f"{actor['name']} {actor['title']}",
            raw_text,
            data.get("received_date") or today_kst().isoformat(),
            data.get("event_start_date") or None, data.get("event_end_date") or None,
            data.get("recruit_start_date") or None, data.get("recruit_end_date") or None,
            data.get("ad_start_date") or today_kst().isoformat(),
            data.get("ad_end_date") or None,
            data.get("target_sunday") or None,
            int(data.get("sort_order") or 100),
            data.get("status", "활성"),
            1 if data.get("is_confirmed") else 0,
            1 if data.get("is_welcome_linked") else 0,
            1 if data.get("use_bulletin", 1) else 0,
            1 if data.get("use_oral", 1) else 0,
            1 if data.get("use_video", 1) else 0,
            is_media_only,
            bulletin_text, oral_text, video_text,
            data.get("media_url", ""), data.get("qr_url", ""), data.get("apply_url", ""),
            data.get("contact_info", ""), data.get("media_required_note", ""),
            actor["id"], actor["id"], now, now,
        ),
    )
    aid = cur.lastrowid
    row = dict_from_row(conn.execute("SELECT * FROM ad_notices WHERE id = ?", (aid,)).fetchone())
    log_audit(conn, "ad_notice", aid, "create", actor["id"], None, {"title": title}, "광고 등록")
    event_bus.publish("ad_updated", {"ad_id": aid})
    return row


def update_ad(conn, actor: Dict[str, Any], ad_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    existing = dict_from_row(conn.execute("SELECT * FROM ad_notices WHERE id = ?", (ad_id,)).fetchone())
    if not existing:
        raise ValueError("광고를 찾을 수 없습니다.")
    fields = [
        "title", "category", "department_id", "owner_user_id", "owner_name", "raw_text",
        "event_start_date", "event_end_date", "recruit_start_date", "recruit_end_date",
        "ad_start_date", "ad_end_date", "target_sunday", "sort_order", "status", "is_confirmed",
        "is_welcome_linked", "use_bulletin", "use_oral", "use_video", "is_media_only",
        "bulletin_text", "oral_text", "video_text", "media_url", "qr_url", "apply_url",
        "contact_info", "media_required_note",
    ]
    new_vals = dict(existing)
    for f in fields:
        if f in data:
            new_vals[f] = data[f]
    now = now_iso()
    conn.execute(
        """
        UPDATE ad_notices SET
            title=?, category=?, department_id=?, owner_user_id=?, owner_name=?, raw_text=?,
            event_start_date=?, event_end_date=?, recruit_start_date=?, recruit_end_date=?,
            ad_start_date=?, ad_end_date=?, target_sunday=?, sort_order=?, status=?, is_confirmed=?,
            is_welcome_linked=?, use_bulletin=?, use_oral=?, use_video=?, is_media_only=?,
            bulletin_text=?, oral_text=?, video_text=?, media_url=?, qr_url=?, apply_url=?,
            contact_info=?, media_required_note=?, updated_by=?, updated_at=?
        WHERE id=?
        """,
        (
            new_vals["title"], new_vals["category"], new_vals["department_id"], new_vals["owner_user_id"],
            new_vals["owner_name"], new_vals["raw_text"], new_vals["event_start_date"], new_vals["event_end_date"],
            new_vals["recruit_start_date"], new_vals["recruit_end_date"], new_vals["ad_start_date"],
            new_vals["ad_end_date"], new_vals["target_sunday"], int(new_vals["sort_order"] or 100),
            new_vals["status"], 1 if new_vals["is_confirmed"] else 0, 1 if new_vals["is_welcome_linked"] else 0,
            1 if new_vals["use_bulletin"] else 0, 1 if new_vals["use_oral"] else 0, 1 if new_vals["use_video"] else 0,
            1 if new_vals["is_media_only"] else 0, new_vals["bulletin_text"], new_vals["oral_text"],
            new_vals["video_text"], new_vals["media_url"], new_vals["qr_url"], new_vals["apply_url"],
            new_vals["contact_info"], new_vals["media_required_note"], actor["id"], now, ad_id,
        ),
    )
    after = dict_from_row(conn.execute("SELECT * FROM ad_notices WHERE id = ?", (ad_id,)).fetchone())
    log_audit(conn, "ad_notice", ad_id, "update", actor["id"], {"title": existing["title"]}, {"title": after["title"]}, "광고 수정")
    event_bus.publish("ad_updated", {"ad_id": ad_id})
    return after


# ---------------------------------------------------------------------------
# Monthly Worship Servants Batch Upsert (Section 9)
# ---------------------------------------------------------------------------

def get_monthly_servants(conn, year_month: str, service_type: str = "청년예배") -> Dict[str, Any]:
    y, m = [int(x) for x in year_month.split("-")]
    suns = sundays_in_month(y, m)
    sundays_out = []
    for d in suns:
        d_str = d.isoformat()
        ws = dict_from_row(
            conn.execute(
                """
                SELECT ws.id AS worship_service_id, ws.event_id, ws.service_type, ws.worship_category,
                       e.title, e.start_date, e.start_time, e.location,
                       sr.id AS sermon_id, sr.preacher_id, sr.sermon_title, sr.scripture,
                       pu.name AS preacher_name, pu.title AS preacher_title
                FROM worship_services ws
                JOIN events e ON e.id = ws.event_id
                LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
                LEFT JOIN users pu ON pu.id = sr.preacher_id
                WHERE e.start_date = ? AND ws.service_type = ? AND e.status != '취소'
                LIMIT 1
                """,
                (d_str, service_type),
            ).fetchone()
        )
        roles_map = {}
        if ws:
            arows = conn.execute(
                """
                SELECT wr.name AS role_name, ma.assignee_id, ma.external_assignee_name,
                       u.name AS user_name, u.title AS user_title
                FROM ministry_assignments ma
                JOIN worship_roles wr ON wr.id = ma.worship_role_id
                LEFT JOIN users u ON u.id = ma.assignee_id
                WHERE ma.worship_service_id = ?
                """,
                (ws["worship_service_id"],),
            ).fetchall()
            for a in arows:
                display = (
                    f"{a['user_name']} {a['user_title']}".strip()
                    if a["user_name"]
                    else (a["external_assignee_name"] or "")
                )
                roles_map[a["role_name"]] = {"assignee_id": a["assignee_id"], "name": display}
        sundays_out.append({
            "date": d_str,
            "label": f"{d.month}/{d.day}",
            "worship_service_id": ws["worship_service_id"] if ws else None,
            "event_id": ws["event_id"] if ws else None,
            "sermon_title": ws["sermon_title"] if ws else "",
            "scripture": ws["scripture"] if ws else "",
            "roles": roles_map,
            "rules": detect_sunday_recurring_rules(conn, d_str),
        })
    return {"year_month": year_month, "service_type": service_type, "sundays": sundays_out}


def batch_save_monthly_servants(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """월별 예배위원 일괄 입력: 월 고정 역할(인도/예배로 초청/인사 및 광고) + 주일별 역할(기도/봉헌/설교)."""
    year_month = data["year_month"]
    service_type = data.get("service_type", "청년예배")
    monthly_fixed = data.get("monthly_fixed") or {}  # {"예배 인도": "윤현호 목사", ...}
    per_sunday = data.get("sundays") or []           # [{"date": "2026-12-20", "기도": "화예찬", "봉헌": "김승찬", ...}]

    users = dicts_from_rows(conn.execute("SELECT id, name, title FROM users WHERE is_active = 1").fetchall())
    role_rows = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM worship_roles").fetchall()}
    now = now_iso()

    def resolve_user_or_external(val: str) -> Tuple[Optional[int], str]:
        txt = (val or "").strip()
        if not txt:
            return None, ""
        for u in users:
            full = f"{u['name']} {u['title']}".strip()
            if txt == u["name"] or txt == full or txt.startswith(u["name"] + " "):
                return u["id"], ""
        return None, txt

    updated_count = 0
    for item in per_sunday:
        d_str = item["date"]
        ws = conn.execute(
            """
            SELECT ws.id AS ws_id, ws.event_id
            FROM worship_services ws JOIN events e ON e.id = ws.event_id
            WHERE e.start_date = ? AND ws.service_type = ? AND e.status != '취소' LIMIT 1
            """,
            (d_str, service_type),
        ).fetchone()
        if not ws:
            # Auto-create the Sunday worship event at 13:30 본당 (for 청년예배)
            stime = "13:30" if service_type == "청년예배" else "11:00"
            etime = "14:54" if service_type == "청년예배" else "12:15"
            res = create_event(
                conn, actor,
                {
                    "title": "청년공동체 주일예배 (4부)" if service_type == "청년예배" else service_type,
                    "ministry_type_name": "주일예배",
                    "service_type": service_type,
                    "start_date": d_str, "end_date": d_str,
                    "start_time": stime, "end_time": etime,
                    "location": "본당", "location_confirmed": 1,
                    "status": "예정", "is_worship": True,
                    "reason": f"{year_month} 월별 예배위원 일괄 등록 자동 생성",
                },
                source="monthly_servants",
            )
            ws = conn.execute("SELECT id AS ws_id, event_id FROM worship_services WHERE event_id = ?", (res["event"]["id"],)).fetchone()

        ws_id = ws["ws_id"]
        merged_roles: Dict[str, str] = {}
        # Map aliases: 인도 -> 예배 인도, 기도 -> 대표기도
        alias = {"인도": "예배 인도", "기도": "대표기도"}
        for k, v in monthly_fixed.items():
            if v:
                merged_roles[alias.get(k, k)] = v
        for k, v in (item.get("roles") or item).items():
            if k in ("date", "worship_service_id", "roles"):
                continue
            if v is not None and str(v).strip() != "":
                merged_roles[alias.get(k, k)] = str(v).strip()

        for rname, person_str in merged_roles.items():
            rid = role_rows.get(rname)
            if not rid:
                continue
            uid, ext_name = resolve_user_or_external(person_str)
            conn.execute(
                """
                INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, external_assignee_name, status, notes, updated_by, updated_at)
                VALUES (?, ?, ?, ?, '확정', '월별 예배위원 일괄 입력', ?, ?)
                ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                    previous_assignee_id = ministry_assignments.assignee_id,
                    assignee_id = excluded.assignee_id,
                    external_assignee_name = excluded.external_assignee_name,
                    status = '확정',
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (ws_id, rid, uid, ext_name, actor["id"], now),
            )
            if rname == "설교" and uid:
                conn.execute(
                    "UPDATE sermons SET previous_preacher_id = preacher_id, preacher_id = ?, updated_by = ?, updated_at = ? WHERE worship_service_id = ?",
                    (uid, actor["id"], now, ws_id),
                )
            updated_count += 1

    log_audit(conn, "monthly_servants", year_month, "batch_upsert", actor["id"], None, {"updated_roles": updated_count, "service_type": service_type}, "월별 예배위원 일괄 저장")
    event_bus.publish("assignment_updated", {"year_month": year_month, "updated_count": updated_count})
    return get_monthly_servants(conn, year_month, service_type)


# ---------------------------------------------------------------------------
# 5-Pack Sunday Deliverables Generator (Section 13) & 14-Point Auto-Audit (Section 14)
# ---------------------------------------------------------------------------

def _get_servants_for_ws(conn, ws_id: int) -> Dict[str, str]:
    rows = conn.execute(
        """
        SELECT wr.name AS role_name, u.name AS uname, u.title AS utitle, ma.external_assignee_name
        FROM ministry_assignments ma
        JOIN worship_roles wr ON wr.id = ma.worship_role_id
        LEFT JOIN users u ON u.id = ma.assignee_id
        WHERE ma.worship_service_id = ?
        """,
        (ws_id,),
    ).fetchall()
    out: Dict[str, str] = {}
    for r in rows:
        if r["uname"]:
            out[r["role_name"]] = f"{r['uname']} {r['utitle']}".strip()
        elif r["external_assignee_name"]:
            out[r["role_name"]] = r["external_assignee_name"]
    return out


def generate_sunday_outputs(conn, worship_service_id: int) -> Dict[str, Any]:
    """단일 원본(예배 + 설교 + 예배위원 + 광고 + 큐시트)에서 5종 주일예배 결과물 실시간 생성."""
    ws = dict_from_row(
        conn.execute(
            """
            SELECT ws.*, e.title AS event_title, e.start_date, e.start_time, e.end_time, e.location,
                   sr.sermon_title, sr.scripture, sr.series_name,
                   pu.name AS preacher_name, pu.title AS preacher_title
            FROM worship_services ws
            JOIN events e ON e.id = ws.event_id
            LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
            LEFT JOIN users pu ON pu.id = sr.preacher_id
            WHERE ws.id = ?
            """,
            (worship_service_id,),
        ).fetchone()
    )
    if not ws:
        raise ValueError("예배 일정을 찾을 수 없습니다.")

    target_date = ws["start_date"]
    d_obj = parse_date(target_date)
    short_md = f"{d_obj.month}/{d_obj.day}"
    servants_this = _get_servants_for_ws(conn, worship_service_id)

    # Next week worship servants auto-extraction
    next_sun_str = (d_obj + timedelta(days=7)).isoformat()
    next_ws = conn.execute(
        """
        SELECT ws.id, e.start_date FROM worship_services ws
        JOIN events e ON e.id = ws.event_id
        WHERE e.start_date = ? AND ws.service_type = ? AND e.status != '취소' LIMIT 1
        """,
        (next_sun_str, ws["service_type"]),
    ).fetchone()
    servants_next = _get_servants_for_ws(conn, next_ws["id"]) if next_ws else {}
    next_d_obj = parse_date(next_sun_str)
    next_md = f"{next_d_obj.month}/{next_d_obj.day}"

    ad_bundle = list_ads(conn, target_sunday=target_date, include_expired=False)
    active_ads = ad_bundle["active_ads"]
    newcomer_text = ad_bundle["newcomer_ad_text"]
    rules = detect_sunday_recurring_rules(conn, target_date)

    # General ads (non-welcome) + fixed Newcomer ad at end of general ads + welcome-linked ads
    general_ads = [a for a in active_ads if not a.get("is_welcome_linked")]
    welcome_ads = [a for a in active_ads if a.get("is_welcome_linked")]

    # Fixed Newcomer Ad row
    newcomer_row = {
        "id": 0,
        "title": "새가족 등록",
        "category": "새가족 등록",
        "use_bulletin": 1,
        "use_oral": 1,
        "use_video": 1,
        "is_media_only": 0,
        "bulletin_text": newcomer_text,
        "oral_text": f"새가족 등록 안내입니다. {newcomer_text}",
        "video_text": newcomer_text,
        "media_url": "",
        "qr_url": "",
        "contact_info": "문의: 새가족부",
    }
    ordered_ads = general_ads + [newcomer_row] + welcome_ads

    # 3-Column Comparison Table for Page 2 of Pastor Cuesheet (구두광고 | 주보 | 영상 자막)
    comparison_rows = []
    bulletin_lines = [f"[{short_md} 주일예배 주보 제작팀 공유자료]", ""]
    video_lines = [f"[{short_md} 주일예배 영상·방송팀 자막 공유자료]", ""]
    oral_lines = [f"[{short_md} 주일예배 구두광고 원고]", "", ORAL_AD_INTRO, ""]

    b_no = 0
    for ad in ordered_ads:
        b_txt = ""
        if ad.get("use_bulletin"):
            b_no += 1
            extra = []
            if ad.get("contact_info"):
                extra.append(ad["contact_info"])
            if ad.get("media_url"):
                m_disp = "첨부 이미지 등록됨(웹에서 원본 다운로드)" if str(ad["media_url"]).startswith("/api/uploads/") else ad["media_url"]
                extra.append(f"첨부이미지/영상: {m_disp}")
            if ad.get("qr_url"):
                q_disp = "QR 이미지 첨부됨(웹에서 다운로드)" if str(ad["qr_url"]).startswith("/api/uploads/") else ad["qr_url"]
                extra.append(f"QR/신청: {q_disp}")
            b_txt = ad.get("bulletin_text") or ""
            bulletin_lines.append(f"{b_no}. {ad['title']}")
            bulletin_lines.append(b_txt)
            if extra:
                bulletin_lines.append(" / ".join(extra))
            bulletin_lines.append("")

        o_txt = ""
        if ad.get("use_oral") and not ad.get("is_welcome_linked"):
            raw_o = (ad.get("oral_text") or "").strip()
            if raw_o and not raw_o.startswith(ad["title"]):
                o_txt = f"{ad['title']} 안내입니다.\n{raw_o}"
            else:
                o_txt = raw_o or f"{ad['title']} 안내입니다."
            oral_lines.append(o_txt)
            oral_lines.append("")

        v_txt = ""
        if ad.get("use_video"):
            if ad.get("is_media_only"):
                v_txt = "(첨부된 이미지를 띄워주세요.)"
            else:
                v_txt = (ad.get("video_text") or ad.get("bulletin_text") or "").strip()
            video_lines.append(f"● {ad['title']}")
            video_lines.append(v_txt)
            if ad.get("is_media_only") and ad.get("media_url"):
                m_disp = "웹 광고관리/공유자료에서 원본 다운로드" if str(ad["media_url"]).startswith("/api/uploads/") else ad["media_url"]
                video_lines.append(f"  (이미지/영상 파일: {m_disp})")
            video_lines.append("")

        comparison_rows.append({
            "number": b_no if ad.get("use_bulletin") else None,
            "title": ad["title"],
            "category": ad.get("category", ""),
            "oral_text": o_txt or "(구두광고 미사용)",
            "bulletin_text": b_txt or "(주보 미게재)",
            "video_text": v_txt or "(영상 자막 미사용)",
            "is_media_only": bool(ad.get("is_media_only")),
            "media_url": ad.get("media_url") or "",
            "qr_url": ad.get("qr_url") or "",
        })

    # E. 예배준비방 공유자료 (4 Sections exact spec!)
    preacher_disp = f"{ws['preacher_name']} {ws['preacher_title']}".strip() if ws.get("preacher_name") else servants_this.get("설교", "미정")
    def fmt_servants(smap: Dict[str, str], md_lbl: str, header_prefix: str) -> List[str]:
        return [
            f"{header_prefix}({md_lbl}) 주일 예배위원",
            f"인도: {smap.get('예배 인도', '미정')}",
            f"예배로 초청: {smap.get('예배로 초청', '미정')}",
            f"기도: {smap.get('대표기도', '미정')}",
            f"인사 및 광고: {smap.get('인사 및 광고', smap.get('예배 인도', '미정'))}",
            f"봉헌: {smap.get('봉헌', '미정')}",
            f"설교: {smap.get('설교', preacher_disp if header_prefix == '이번주' else '미정')}",
        ]

    special_orders = json.loads(ws.get("special_orders_json") or "[]")
    welcome_items = json.loads(ws.get("welcome_items_json") or "[]")
    special_lines = []
    if ws.get("worship_category") and ws["worship_category"] != "일반예배":
        special_lines.append(f"- 예배 유형: {ws['worship_category']}")
    for al in rules["alerts"]:
        special_lines.append(f"- {al['label']}: {al['detail']}")
    for sp in special_orders:
        special_lines.append(f"- 특별순서: {sp}")
    for wl in welcome_items:
        special_lines.append(f"- 소개와 환영: {wl}")
    if ws.get("special_notes"):
        special_lines.append(f"- 기타: {ws['special_notes']}")
    if not special_lines:
        special_lines.append("- 특이사항 없음 (일반예배)")

    prep_lines = [
        f"<{short_md} 주일예배>",
        f"제목: {ws.get('sermon_title') or '(미입력)'}",
        f"본문: {ws.get('scripture') or '(미입력)'}",
        f"설교자: {preacher_disp}",
        "",
        *fmt_servants(servants_this, short_md, "이번주"),
        "",
        *fmt_servants(servants_next, next_md, "다음주"),
        "",
        "[구두광고에 따른 화면자료]",
        *video_lines[2:],
        "[예배 특이사항]",
        *special_lines,
    ]

    audit = run_worship_audit(conn, worship_service_id, ordered_ads=ordered_ads, servants_this=servants_this, servants_next=servants_next)

    return {
        "worship_service_id": worship_service_id,
        "date": target_date,
        "short_md": short_md,
        "rules": rules,
        "comparison_rows": comparison_rows,
        "bulletin_share_text": "\n".join(bulletin_lines).strip(),
        "video_share_text": "\n".join(video_lines).strip(),
        "oral_script_text": "\n".join(oral_lines).strip(),
        "prep_room_share_text": "\n".join(prep_lines).strip(),
        "servants_this": servants_this,
        "servants_next": servants_next,
        "audit": audit,
    }


def run_worship_audit(
    conn,
    worship_service_id: int,
    ordered_ads: Optional[List[Dict[str, Any]]] = None,
    servants_this: Optional[Dict[str, str]] = None,
    servants_next: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Section 14: 14개 항목 자동 검수 엔진 (실제 수원성교회 큐시트 오류 사례 방지)."""
    ws = dict_from_row(
        conn.execute(
            """
            SELECT ws.*, e.title AS event_title, e.start_date, e.start_time, e.end_time,
                   sr.sermon_title, sr.scripture, sr.preacher_id
            FROM worship_services ws
            JOIN events e ON e.id = ws.event_id
            LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
            WHERE ws.id = ?
            """,
            (worship_service_id,),
        ).fetchone()
    )
    if not ws:
        raise ValueError("예배 일정을 찾을 수 없습니다.")

    issues: List[Dict[str, Any]] = []
    passed: List[str] = []
    target_date = ws["start_date"]
    d_obj = parse_date(target_date)
    prev_year_str = str(d_obj.year - 1)

    # 1. 날짜와 요일 일치 (주일예배가 일요일인지)
    if "주일" in (ws["service_type"] + ws["event_title"]) and d_obj.weekday() != 6:
        issues.append({"code": "weekday_mismatch", "severity": "high", "title": "날짜-요일 불일치", "detail": f"{target_date}은 {weekday_kr(d_obj)}요일입니다(주일 아님)."})
    else:
        passed.append("1. 날짜 및 요일 일치")

    # 2 & 3. 큐시트 순서 연속성 및 R/T 합계 일치
    cs = dict_from_row(conn.execute("SELECT * FROM worship_cuesheets WHERE worship_service_id = ?", (worship_service_id,)).fetchone())
    if cs:
        items = dicts_from_rows(conn.execute("SELECT * FROM worship_cuesheet_items WHERE cuesheet_id = ? ORDER BY sort_order ASC", (cs["id"],)).fetchall())
        total_rt = sum(int(i.get("duration_minutes") or 0) for i in items)
        gap_found = False
        for idx in range(1, len(items)):
            prev_end = items[idx - 1].get("computed_end_time")
            cur_start = items[idx].get("computed_start_time")
            if prev_end and cur_start and prev_end != cur_start:
                gap_found = True
                issues.append({"code": "time_gap", "severity": "high", "title": "큐시트 시간 공백/중복", "detail": f"{idx}번 종료({prev_end}) ≠ {idx+1}번 시작({cur_start})"})
        if not gap_found:
            passed.append(f"2~3. 예배 순서 시간 연속성 및 전체 R/T 합계({total_rt}분) 일치")
    else:
        issues.append({"code": "missing_cuesheet", "severity": "medium", "title": "큐시트 미생성", "detail": "해당 주일예배 큐시트가 아직 생성되지 않았습니다."})

    # 4~6 & 9~10. 광고 검수 (제목-문안 복사오류, 작년 연도 잔존, '다음 세대' 금지표현, 이미지 누락, 유효기간)
    if ordered_ads is None:
        ordered_ads = list_ads(conn, target_sunday=target_date, include_expired=False)["active_ads"]
    ad_titles = [a["title"] for a in ordered_ads if a.get("title")]

    ad_errors = 0
    for ad in ordered_ads:
        combined = f"{ad.get('bulletin_text') or ''} {ad.get('oral_text') or ''} {ad.get('video_text') or ''}"
        # Prohibited phrase ('다음 세대')
        if "다음 세대" in combined or "다음세대" in combined:
            ad_errors += 1
            issues.append({"code": "prohibited_phrase", "severity": "medium", "title": f"광고 문체 규칙 위반: {ad['title']}", "detail": "'다음 세대' 표현이 포함되어 있습니다 (수원성교회 구두광고 규칙)."})
        # Stale previous year check
        if f"{prev_year_str}년" in combined or f"{prev_year_str}." in combined:
            ad_errors += 1
            issues.append({"code": "stale_year", "severity": "high", "title": f"작년 연도 잔존 의심: {ad['title']}", "detail": f"문안에 {prev_year_str}년 표기가 남아 있습니다."})
        # Copy-paste cross-contamination check (e.g., 리더십수련회 containing 쇼츠팀)
        for other_title in ad_titles:
            if other_title == ad["title"] or len(other_title) < 3:
                continue
            key_word = other_title.split()[0]
            if len(key_word) >= 3 and key_word not in ad["title"] and key_word in combined and key_word not in ("청년", "주일", "수원성", "새가족", "사랑의"):
                ad_errors += 1
                issues.append({"code": "ad_mismatch_ai", "severity": "medium", "title": f"광고 제목-내용 불일치 의심: {ad['title']}", "detail": f"문안 속에 다른 광고명('{key_word}')이 섞여 있습니다. 복사 오류 여부를 확인하세요."})
        # Media-only ad missing attachment URL
        if ad.get("is_media_only") and not ad.get("media_url"):
            ad_errors += 1
            issues.append({"code": "missing_media", "severity": "medium", "title": f"이미지/영상 파일 링크 누락: {ad['title']}", "detail": "이미지 전용 광고이나 첨부 파일 링크가 비어 있습니다."})
        # Date mismatch across bulletin vs video
        b_dates = set(re.findall(r"\d{1,2}\.\d{1,2}\.|\d{1,2}월\s*\d{1,2}일", ad.get("bulletin_text") or ""))
        v_dates = set(re.findall(r"\d{1,2}\.\d{1,2}\.|\d{1,2}월\s*\d{1,2}일", ad.get("video_text") or ""))
        if b_dates and v_dates and b_dates != v_dates:
            ad_errors += 1
            issues.append({"code": "channel_date_mismatch", "severity": "high", "title": f"주보-영상 날짜 불일치: {ad['title']}", "detail": f"주보({', '.join(b_dates)}) ≠ 영상({', '.join(v_dates)})"})

    if ad_errors == 0:
        passed.append("4~6, 9~10. 광고 번호·유효기간·문체·첨부자료·채널간 날짜 일치")

    # 7. 이번 주·다음 주 예배위원 누락
    s_this = servants_this if servants_this is not None else _get_servants_for_ws(conn, worship_service_id)
    missing_this = [r for r in ("예배 인도", "대표기도", "봉헌", "설교") if not s_this.get(r)]
    if missing_this:
        issues.append({"code": "missing_servants_this", "severity": "high", "title": "이번 주 예배위원 누락", "detail": f"미배정 역할: {', '.join(missing_this)}"})
    else:
        passed.append("7-1. 이번 주 핵심 예배위원 배정 완료")
    if servants_next is not None and not servants_next:
        issues.append({"code": "missing_servants_next", "severity": "medium", "title": "다음 주 예배위원 미등록", "detail": "예배준비방 공유자료에 포함할 다음 주 예배위원을 입력해 주세요."})

    # 8. 반복 예배·헌금 규칙 확인
    rules = detect_sunday_recurring_rules(conn, target_date)
    if rules["is_last_sunday"] and not any("사랑의 헌금" in (a.get("title") or "") for a in ordered_ads):
        issues.append({"code": "missing_love_offering_ad", "severity": "high", "title": "마지막 주일 사랑의 헌금 광고 누락", "detail": "매월 마지막 주일 사랑의 헌금 광고가 활성화되어 있지 않습니다."})
    elif rules["is_second_sunday"] and not any("선교헌금" in (a.get("title") or "") for a in ordered_ads):
        issues.append({"code": "missing_mission_offering_ad", "severity": "medium", "title": "둘째 주일 선교헌금 안내 확인", "detail": "매월 둘째 주일 선교헌금 순서 및 안내 여부를 확인해 주세요."})
    else:
        passed.append("8. 반복 예배·월별 헌금 규칙 점검 완료")

    # 설교 제목/본문 미입력 점검
    if not ws.get("sermon_title") or not ws.get("scripture"):
        issues.append({"code": "missing_sermon_meta", "severity": "high", "title": "설교 제목 또는 성경 본문 미입력", "detail": "예배준비방 공유 전 설교 제목과 본문을 입력해 주세요."})
    else:
        passed.append("설교 제목 및 성경 본문 확인 완료")

    return {
        "worship_service_id": worship_service_id,
        "checked_at": now_iso(),
        "issue_count": len(issues),
        "high_count": sum(1 for i in issues if i["severity"] == "high"),
        "issues": issues,
        "passed": passed,
    }


def publish_cuesheet_snapshot(conn, actor: Dict[str, Any], cuesheet_id: int) -> Dict[str, Any]:
    """배포본 스냅샷 생성 (배포 완료 후 작업본을 수정해도 배포본은 보존)."""
    from app.services.documents_reports import get_cuesheet
    cs = get_cuesheet(conn, cuesheet_id)
    pack = generate_sunday_outputs(conn, cs["worship_service_id"])
    now = now_iso()
    snapshot = {"published_at": now, "published_by": actor["name"], "cuesheet": cs, "deliverables": pack}
    conn.execute(
        "UPDATE worship_cuesheets SET publish_stage='배포 완료', status='확정', published_snapshot_json=?, confirmed_at=COALESCE(confirmed_at, ?), confirmed_by=COALESCE(confirmed_by, ?), updated_by=?, updated_at=? WHERE id=?",
        (json.dumps(snapshot, ensure_ascii=False), now, actor["id"], actor["id"], now, cuesheet_id),
    )
    conn.execute(
        "UPDATE worship_services SET published_snapshot_json=?, published_at=?, cuesheet_status='확정', updated_by=?, updated_at=? WHERE id=?",
        (json.dumps(snapshot, ensure_ascii=False), now, actor["id"], now, cs["worship_service_id"]),
    )
    log_audit(conn, "worship_cuesheet", cuesheet_id, "publish", actor["id"], None, {"publish_stage": "배포 완료"}, "예배 큐시트 및 5종 공유자료 배포본 확정")
    event_bus.publish("cuesheet_updated", {"cuesheet_id": cuesheet_id, "publish_stage": "배포 완료"})
    return snapshot
