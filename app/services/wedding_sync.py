"""수원성교회 청년공동체 홈페이지(swsyouth.org → swswedding) 공개 결혼 일정 JSON 동기화 서비스.
- 공개 읽기 전용 엔드포인트(api.php)만 호출하며 로그인/관리자 우회나 개인 연락처 수집을 하지 않습니다.
- 동일 날짜·제목 기준 멱등 업서트(중복 생성 방지)로 통합 캘린더('결혼' 카테고리)에 안전하게 반영합니다."""
import json
import os
import re
import urllib.request
from typing import Any, Dict, List, Optional

from app.config import now_iso
from app.db import dict_from_row, event_bus, log_audit
from app.services.calendar_service import create_event

DEFAULT_SWSWEDDING_API_URL = os.environ.get(
    "SWSWEDDING_API_URL",
    "https://yysmissionary.mycafe24.com/swswedding/api.php",
)
SWSWEDDING_PUBLIC_PAGE_URL = "https://yysmissionary.mycafe24.com/swswedding/"

TIME_RANGE_RE = re.compile(r"(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})")
CEREMONY_PREFIX_RE = re.compile(r"^\s*\[본식\s*[:：]?\s*([^\]]+)\]\s*")


def _norm_hm(hm: Optional[str]) -> Optional[str]:
    if not hm or "undefined" in hm.lower():
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})$", hm.strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= mi <= 59:
        return f"{h:02d}:{mi:02d}"
    return None


def parse_swswedding_entries(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """swswedding/api.php JSON 배열을 통합 캘린더 '결혼' 이벤트 구조로 정제."""
    parsed: List[Dict[str, Any]] = []
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        w_date = str(item.get("w_date") or "").strip()[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", w_date):
            continue

        raw_content = str(item.get("content") or "").strip()
        raw_wtime = str(item.get("w_time") or "").strip()
        location = str(item.get("location") or "").strip()

        # 1. Extract actual ceremony time from '[본식: HH:MM~HH:MM]' first
        start_time = None
        end_time = None
        clean_desc = raw_content
        cm = CEREMONY_PREFIX_RE.match(raw_content)
        ceremony_label = ""
        if cm:
            ceremony_label = cm.group(1).strip()
            clean_desc = raw_content[cm.end():].strip()
            tm = TIME_RANGE_RE.search(ceremony_label)
            if tm:
                start_time = _norm_hm(tm.group(1))
                end_time = _norm_hm(tm.group(2))

        # 2. Fallback to w_time if ceremony time wasn't parsed (safely ignoring 'undefined~HH:MM')
        if not start_time:
            tm2 = TIME_RANGE_RE.search(raw_wtime)
            if tm2:
                start_time = _norm_hm(tm2.group(1))
                end_time = _norm_hm(tm2.group(2))

        title_core = clean_desc or "청년공동체 결혼 예식"
        title = title_core if title_core.startswith("[결혼]") else f"[결혼] {title_core}"

        notes_parts = []
        if ceremony_label:
            notes_parts.append(f"본식: {ceremony_label}")
        if raw_wtime and "undefined" not in raw_wtime.lower():
            notes_parts.append(f"이동포함 차단시간: {raw_wtime}")
        notes_parts.append("출처: swsyouth.org 결혼일정등록")

        parsed.append({
            "start_date": w_date,
            "end_date": w_date,
            "start_time": start_time,
            "end_time": end_time,
            "title": title[:140],
            "location": location[:200],
            "location_confirmed": 1 if location else 0,
            "preparation_notes": " · ".join(notes_parts),
            "raw_source_text": json.dumps(
                {"w_date": w_date, "w_time": raw_wtime, "location": location, "content": raw_content},
                ensure_ascii=False,
            ),
        })
    return parsed


def fetch_swswedding_json(api_url: str = DEFAULT_SWSWEDDING_API_URL, timeout: int = 10) -> List[Dict[str, Any]]:
    req = urllib.request.Request(
        api_url,
        headers={
            "User-Agent": "SuwonseongMinistryWorkspace/1.0 (+swsyouth.org calendar sync)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("결혼일정 API 응답 형식이 목록(JSON Array)이 아닙니다.")
    return data


def sync_swswedding_to_calendar(
    conn,
    actor: Dict[str, Any],
    raw_items: Optional[List[Dict[str, Any]]] = None,
    api_url: Optional[str] = None,
) -> Dict[str, Any]:
    """swsyouth.org 공개 결혼 일정 피드를 통합 캘린더('결혼' 유형)에 중복 없이 동기화."""
    target_url = (api_url or "").strip()
    if not target_url:
        cfg_row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'swswedding_sync'").fetchone()
        if cfg_row:
            try:
                target_url = (json.loads(cfg_row["value_json"]).get("api_url") or "").strip()
            except Exception:
                target_url = ""
    if not target_url:
        target_url = DEFAULT_SWSWEDDING_API_URL

    if raw_items is None:
        try:
            raw_items = fetch_swswedding_json(target_url)
        except Exception as exc:
            raise RuntimeError(f"swsyouth.org 결혼일정 피드({target_url}) 조회에 실패했습니다: {exc}")

    parsed = parse_swswedding_entries(raw_items)

    # Ensure '결혼' ministry_type exists
    mtype = conn.execute("SELECT id FROM ministry_types WHERE name = '결혼' LIMIT 1").fetchone()
    if not mtype:
        cur = conn.execute("INSERT INTO ministry_types(name, color, is_worship, sort_order, is_active) VALUES ('결혼', '#7C44D6', 0, 85, 1)")
        mtype_id = cur.lastrowid
    else:
        mtype_id = mtype["id"]

    youth_dept = conn.execute("SELECT id FROM departments WHERE code = 'YOUTH' LIMIT 1").fetchone()
    dept_id = youth_dept["id"] if youth_dept else actor.get("department_id")

    created = 0
    updated = 0
    now = now_iso()

    for item in parsed:
        existing = conn.execute(
            """
            SELECT id, start_time, end_time, location, preparation_notes
            FROM events
            WHERE source_type = 'swswedding_sync' AND start_date = ? AND title = ?
            LIMIT 1
            """,
            (item["start_date"], item["title"]),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE events
                SET start_time = ?, end_time = ?, location = ?, location_confirmed = ?,
                    ministry_type_id = ?, preparation_notes = ?, source_raw_text = ?,
                    status = '확정', updated_by = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    item["start_time"], item["end_time"], item["location"], item["location_confirmed"],
                    mtype_id, item["preparation_notes"], item["raw_source_text"],
                    actor["id"], now, existing["id"],
                ),
            )
            updated += 1
        else:
            create_event(
                conn,
                actor,
                {
                    "title": item["title"],
                    "ministry_type_id": mtype_id,
                    "ministry_type_name": "결혼",
                    "department_id": dept_id,
                    "start_date": item["start_date"],
                    "end_date": item["end_date"],
                    "start_time": item["start_time"],
                    "end_time": item["end_time"],
                    "location": item["location"],
                    "location_confirmed": item["location_confirmed"],
                    "lead_user_id": None,
                    "status": "확정",
                    "visibility": "public_staff",
                    "preparation_notes": item["preparation_notes"],
                    "source_raw_text": item["raw_source_text"],
                    "source_type": "swswedding_sync",
                    "reason": "swsyouth.org 결혼일정등록 자동 동기화",
                },
                source="swswedding_sync",
            )
            created += 1

    # Save last sync timestamp in system_settings
    conn.execute(
        """
        INSERT INTO system_settings(key, value_json, updated_by, updated_at)
        VALUES ('swswedding_sync', ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_by=excluded.updated_by, updated_at=excluded.updated_at
        """,
        (
            json.dumps(
                {
                    "api_url": target_url,
                    "public_page_url": SWSWEDDING_PUBLIC_PAGE_URL,
                    "last_synced_at": now,
                    "last_count": len(parsed),
                },
                ensure_ascii=False,
            ),
            actor["id"],
            now,
        ),
    )
    log_audit(conn, "integration", 0, "sync", actor["id"], None, {"source": "swswedding", "created": created, "updated": updated}, "swsyouth.org 결혼일정 동기화")
    event_bus.publish("event_updated", {"source": "swswedding_sync", "created": created, "updated": updated})

    months_count: Dict[str, int] = {}
    for item in parsed:
        ym = item["start_date"][:7]
        months_count[ym] = months_count.get(ym, 0) + 1
    months_summary = [{"month": k, "count": v} for k, v in sorted(months_count.items())]

    return {
        "source_url": target_url,
        "public_page_url": SWSWEDDING_PUBLIC_PAGE_URL,
        "total_fetched": len(raw_items),
        "parsed_count": len(parsed),
        "skipped": max(0, len(raw_items) - len(parsed)),
        "created": created,
        "updated": updated,
        "months_summary": months_summary,
        "synced_at": now,
    }
