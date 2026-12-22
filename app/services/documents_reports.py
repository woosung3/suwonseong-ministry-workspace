"""주간보고서(스냅샷 불변 보존·제한영역 분리·이월·동시수정 감지) 및 예배 큐시트(실시간 연동·시간 자동계산·역할별 보기) 서비스."""
import json
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.auth import can_manage_all, can_view_restricted
from app.config import now_iso, parse_date, today_kst, week_bounds, weekday_kr
from app.db import create_notification, dict_from_row, dicts_from_rows, event_bus, log_audit, sync_mentions


def _add_minutes(hhmm: str, minutes: int) -> str:
    try:
        h, m = [int(x) for x in hhmm.strip()[:5].split(":")]
        total = h * 60 + m + int(minutes)
        return f"{(total // 60) % 24:02d}:{total % 60:02d}"
    except Exception:
        return hhmm or ""


# ---------------------------------------------------------------------------
# Weekly Reports (Section 8)
# ---------------------------------------------------------------------------

ATTENDANCE_GROUPS = ["미션공동체", "비전공동체", "드림공동체", "전체행정팀", "재정부", "새가족부"]
ATTENDANCE_COLS = ["재적", "온라인 예배", "대면 예배", "순모임 출석"]
OFFERING_KEYS = ["주일헌금", "십일조", "감사헌금", "사랑의 헌금"]


def _parse_json_obj(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


def _compute_matrix_totals(matrix: Dict[str, Any]) -> Dict[str, Optional[int]]:
    """미입력(None/'') 값을 0으로 취급하지 않고, 입력된 숫자만 합산."""
    totals: Dict[str, Optional[int]] = {}
    for col in ATTENDANCE_COLS:
        vals = []
        for grp in ATTENDANCE_GROUPS:
            v = (matrix.get(grp) or {}).get(col)
            if v is not None and str(v).strip() != "":
                try:
                    vals.append(int(v))
                except ValueError:
                    pass
        totals[col] = sum(vals) if vals else None
    return totals


def _compute_offerings_total(off: Dict[str, Any]) -> Optional[int]:
    vals = []
    for k in OFFERING_KEYS:
        v = off.get(k)
        if v is not None and str(v).strip() != "":
            try:
                vals.append(int(str(v).replace(",", "")))
            except ValueError:
                pass
    return sum(vals) if vals else None


def _sanitize_report(user: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    rep = dict(row)
    can_res = can_view_restricted(user, rep.get("author_id"))
    rep["can_view_restricted_notes"] = can_res
    if not can_res:
        rep["restricted_pastoral_notes"] = None
    rep["attendance"] = _parse_json_obj(rep.get("attendance_json"))
    rep["attendance_matrix"] = _parse_json_obj(rep.get("attendance_matrix_json"))
    rep["attendance_totals"] = _compute_matrix_totals(rep["attendance_matrix"])
    rep["offerings"] = _parse_json_obj(rep.get("offerings_json"))
    rep["offerings_total"] = _compute_offerings_total(rep["offerings"])
    rep["community_reports"] = _parse_json_obj(rep.get("community_reports_json"))
    rep["newcomers_stats"] = _parse_json_obj(rep.get("newcomers_stats_json"))
    rep["senior_pastor_brief"] = _parse_json_obj(rep.get("senior_pastor_brief_json"))
    if rep.get("confirmed_snapshot_json"):
        try:
            rep["confirmed_snapshot"] = json.loads(rep["confirmed_snapshot_json"])
        except Exception:
            rep["confirmed_snapshot"] = None
    else:
        rep["confirmed_snapshot"] = None
    return rep


def list_weekly_reports(conn, user: Dict[str, Any], filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    filters = filters or {}
    sql = """
        SELECT wr.*, u.name AS author_name, u.title AS author_title, d.name AS department_name,
               cu.name AS confirmed_by_name
        FROM weekly_reports wr
        JOIN users u ON u.id = wr.author_id
        LEFT JOIN departments d ON d.id = wr.department_id
        LEFT JOIN users cu ON cu.id = wr.confirmed_by
        WHERE 1=1
    """
    params: List[Any] = []
    if user["role"] == "department_staff":
        sql += " AND (wr.department_id = ? OR wr.author_id = ?)"
        params.extend([user.get("department_id"), user["id"]])
    if filters.get("author_id"):
        sql += " AND wr.author_id = ?"
        params.append(int(filters["author_id"]))
    if filters.get("department_id"):
        sql += " AND wr.department_id = ?"
        params.append(int(filters["department_id"]))
    if filters.get("week_start"):
        sql += " AND wr.report_week_start = ?"
        params.append(filters["week_start"])
    if filters.get("q"):
        q = f"%{filters['q']}%"
        sql += " AND (wr.last_week_summary LIKE ? OR wr.this_week_plan LIKE ? OR wr.events_progress LIKE ? OR u.name LIKE ?)"
        params.extend([q, q, q, q])
    sql += " ORDER BY wr.report_week_start DESC, wr.id DESC"
    rows = dicts_from_rows(conn.execute(sql, params).fetchall())
    return [_sanitize_report(user, r) for r in rows]


def get_weekly_report(conn, user: Dict[str, Any], report_id: int) -> Dict[str, Any]:
    row = dict_from_row(
        conn.execute(
            """
            SELECT wr.*, u.name AS author_name, u.title AS author_title, d.name AS department_name,
                   cu.name AS confirmed_by_name
            FROM weekly_reports wr
            JOIN users u ON u.id = wr.author_id
            LEFT JOIN departments d ON d.id = wr.department_id
            LEFT JOIN users cu ON cu.id = wr.confirmed_by
            WHERE wr.id = ?
            """,
            (report_id,),
        ).fetchone()
    )
    if not row:
        raise ValueError("주간보고서를 찾을 수 없습니다.")
    if user["role"] == "department_staff" and row["department_id"] != user.get("department_id") and row["author_id"] != user["id"]:
        raise PermissionError("해당 부서 주간보고서에 접근할 권한이 없습니다.")
    rep = _sanitize_report(user, row)
    rep["items"] = dicts_from_rows(
        conn.execute("SELECT * FROM weekly_report_items WHERE weekly_report_id = ? ORDER BY id ASC", (report_id,)).fetchall()
    )

    # For draft reports, attach live calendar events for convenience;
    # For confirmed reports, strictly return the frozen snapshot events (Scenario #8)!
    if rep["status"] == "최종 확정" and rep.get("confirmed_snapshot"):
        rep["linked_events"] = rep["confirmed_snapshot"].get("linked_events", [])
    else:
        rep["linked_events"] = dicts_from_rows(
            conn.execute(
                """
                SELECT id, title, start_date, start_time, location, status
                FROM events
                WHERE start_date BETWEEN ? AND ?
                  AND status != '취소'
                  AND is_restricted = 0
                  AND (lead_user_id = ? OR department_id = ?)
                ORDER BY start_date ASC, COALESCE(start_time, '23:59') ASC
                """,
                (rep["report_week_start"], rep["report_week_end"], rep["author_id"], rep["department_id"]),
            ).fetchall()
        )
    return rep


def create_weekly_report(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    now = now_iso()
    mon, sun = week_bounds(today_kst())
    week_start = data.get("report_week_start") or mon.isoformat()
    week_end = data.get("report_week_end") or (parse_date(week_start) + timedelta(days=6)).isoformat()
    report_date = data.get("report_date") or (parse_date(week_start) + timedelta(days=2)).isoformat()

    carry_items = []
    if data.get("load_previous"):
        prev = conn.execute(
            "SELECT * FROM weekly_reports WHERE author_id = ? AND report_week_start < ? ORDER BY report_week_start DESC LIMIT 1",
            (actor["id"], week_start),
        ).fetchone()
        if prev:
            data.setdefault("last_week_summary", prev["this_week_plan"])
            data.setdefault("events_progress", prev["events_progress"])
            data.setdefault("education_progress", prev["education_progress"])
            data.setdefault("ministry_teams_notes", prev["ministry_teams_notes"])
            data.setdefault("mission_notes", prev["mission_notes"])
            prev_items = conn.execute(
                "SELECT category, content FROM weekly_report_items WHERE weekly_report_id = ? AND is_completed = 0",
                (prev["id"],),
            ).fetchall()
            carry_items = [{"category": r["category"], "content": f"[이월] {r['content']}", "is_completed": 0, "carry_over": 1} for r in prev_items]

    cur = conn.execute(
        """
        INSERT INTO weekly_reports(
            report_week_start, report_week_end, report_date, author_id, department_id, status,
            attendance_json, last_week_summary, this_week_plan, events_progress, education_progress,
            newcomers_notes, ministry_teams_notes, mission_notes, cooperation_requests, other_notes,
            visitation_count, restricted_pastoral_notes, version, created_at, updated_by, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
        """,
        (
            week_start, week_end, report_date, actor["id"], data.get("department_id") or actor.get("department_id"),
            data.get("status", "작성 중"),
            json.dumps(data.get("attendance") or {}, ensure_ascii=False),
            data.get("last_week_summary", ""),
            data.get("this_week_plan", ""),
            data.get("events_progress", ""),
            data.get("education_progress", ""),
            data.get("newcomers_notes", ""),
            data.get("ministry_teams_notes", ""),
            data.get("mission_notes", ""),
            data.get("cooperation_requests", ""),
            data.get("other_notes", ""),
            int(data.get("visitation_count") or 0),
            data.get("restricted_pastoral_notes", ""),
            now, actor["id"], now,
        ),
    )
    rep_id = cur.lastrowid
    for it in (data.get("items") or []) + carry_items:
        conn.execute(
            "INSERT INTO weekly_report_items(weekly_report_id, category, content, is_completed, carry_over) VALUES (?, ?, ?, ?, ?)",
            (rep_id, it.get("category", "일반"), it["content"], 1 if it.get("is_completed") else 0, 1 if it.get("carry_over") else 0),
        )
    log_audit(conn, "weekly_report", rep_id, "create", actor["id"], None, {"week_start": week_start}, "주간보고서 생성")
    event_bus.publish("report_updated", {"report_id": rep_id, "action": "create"})
    return get_weekly_report(conn, actor, rep_id)


def update_weekly_report(conn, actor: Dict[str, Any], report_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    existing = dict_from_row(conn.execute("SELECT * FROM weekly_reports WHERE id = ?", (report_id,)).fetchone())
    if not existing:
        raise ValueError("주간보고서를 찾을 수 없습니다.")

    if existing["author_id"] != actor["id"] and not can_manage_all(actor):
        raise PermissionError("본인 작성 보고서 또는 총괄 교역자/관리자만 수정할 수 있습니다.")

    # Optimistic locking check (Scenario #10: prevent silent overwrite!)
    expected_version = data.get("version")
    if expected_version is not None and int(expected_version) != int(existing["version"]):
        raise RuntimeError(
            f"CONFLICT:다른 사용자가 먼저 이 주간보고서를 수정했습니다 (현재 버전 v{existing['version']}). "
            "작성 중인 내용을 복사한 뒤 최신 버전을 새로고침해 병합해 주세요."
        )

    if existing["status"] == "최종 확정" and not can_manage_all(actor):
        raise PermissionError("최종 확정된 주간보고서는 수정할 수 없습니다.")

    now = now_iso()
    new_status = data.get("status", existing["status"])
    if new_status == "최종 확정" and not can_manage_all(actor):
        raise PermissionError("주간보고서 최종 확정은 총괄 교역자 또는 관리자만 가능합니다.")

    # Keep restricted notes untouched if actor cannot view them
    restricted_notes = existing["restricted_pastoral_notes"]
    if "restricted_pastoral_notes" in data and can_view_restricted(actor, existing["author_id"]):
        restricted_notes = data["restricted_pastoral_notes"]

    next_version = int(existing["version"]) + 1
    confirmed_snapshot_json = existing["confirmed_snapshot_json"]
    confirmed_at = existing["confirmed_at"]
    confirmed_by = existing["confirmed_by"]

    # Freeze immutable snapshot upon '최종 확정' (Scenario #8)
    if new_status == "최종 확정":
        linked_events = dicts_from_rows(
            conn.execute(
                """
                SELECT id, title, start_date, start_time, location, status
                FROM events
                WHERE start_date BETWEEN ? AND ?
                  AND status != '취소'
                  AND is_restricted = 0
                  AND (lead_user_id = ? OR department_id = ?)
                ORDER BY start_date ASC, COALESCE(start_time, '23:59') ASC
                """,
                (existing["report_week_start"], existing["report_week_end"], existing["author_id"], existing["department_id"]),
            ).fetchall()
        )
        author_row = conn.execute("SELECT name, title FROM users WHERE id = ?", (existing["author_id"],)).fetchone()
        snapshot = {
            "frozen_at": now,
            "report_week_start": existing["report_week_start"],
            "report_week_end": existing["report_week_end"],
            "author_name": f"{author_row['name']} {author_row['title']}" if author_row else "",
            "attendance": data.get("attendance", json.loads(existing.get("attendance_json") or "{}")),
            "last_week_summary": data.get("last_week_summary", existing["last_week_summary"]),
            "this_week_plan": data.get("this_week_plan", existing["this_week_plan"]),
            "events_progress": data.get("events_progress", existing["events_progress"]),
            "education_progress": data.get("education_progress", existing["education_progress"]),
            "newcomers_notes": data.get("newcomers_notes", existing["newcomers_notes"]),
            "ministry_teams_notes": data.get("ministry_teams_notes", existing["ministry_teams_notes"]),
            "mission_notes": data.get("mission_notes", existing["mission_notes"]),
            "cooperation_requests": data.get("cooperation_requests", existing["cooperation_requests"]),
            "other_notes": data.get("other_notes", existing["other_notes"]),
            "visitation_count": int(data.get("visitation_count", existing["visitation_count"])),
            "linked_events": linked_events,
        }
        confirmed_snapshot_json = json.dumps(snapshot, ensure_ascii=False)
        confirmed_at = now
        confirmed_by = actor["id"]

    conn.execute(
        """
        UPDATE weekly_reports SET
            status=?, attendance_json=?, attendance_matrix_json=?, offerings_json=?,
            central_report=?, community_reports_json=?, newcomers_stats_json=?,
            senior_pastor_brief_json=?, meeting_decisions=?, staff_notices=?,
            last_week_summary=?, this_week_plan=?, events_progress=?,
            education_progress=?, newcomers_notes=?, ministry_teams_notes=?, mission_notes=?,
            cooperation_requests=?, other_notes=?, visitation_count=?, restricted_pastoral_notes=?,
            review_comment=?, confirmed_snapshot_json=?, confirmed_at=?, confirmed_by=?,
            version=?, updated_by=?, updated_at=?
        WHERE id=?
        """,
        (
            new_status,
            json.dumps(data.get("attendance", _parse_json_obj(existing.get("attendance_json"))), ensure_ascii=False),
            json.dumps(data.get("attendance_matrix", _parse_json_obj(existing.get("attendance_matrix_json"))), ensure_ascii=False),
            json.dumps(data.get("offerings", _parse_json_obj(existing.get("offerings_json"))), ensure_ascii=False),
            data.get("central_report", existing.get("central_report", "")),
            json.dumps(data.get("community_reports", _parse_json_obj(existing.get("community_reports_json"))), ensure_ascii=False),
            json.dumps(data.get("newcomers_stats", _parse_json_obj(existing.get("newcomers_stats_json"))), ensure_ascii=False),
            json.dumps(data.get("senior_pastor_brief", _parse_json_obj(existing.get("senior_pastor_brief_json"))), ensure_ascii=False),
            data.get("meeting_decisions", existing.get("meeting_decisions", "")),
            data.get("staff_notices", existing.get("staff_notices", "")),
            data.get("last_week_summary", existing["last_week_summary"]),
            data.get("this_week_plan", existing["this_week_plan"]),
            data.get("events_progress", existing["events_progress"]),
            data.get("education_progress", existing["education_progress"]),
            data.get("newcomers_notes", existing["newcomers_notes"]),
            data.get("ministry_teams_notes", existing["ministry_teams_notes"]),
            data.get("mission_notes", existing["mission_notes"]),
            data.get("cooperation_requests", existing["cooperation_requests"]),
            data.get("other_notes", existing["other_notes"]),
            int(data.get("visitation_count", existing["visitation_count"])),
            restricted_notes,
            data.get("review_comment", existing["review_comment"]),
            confirmed_snapshot_json,
            confirmed_at,
            confirmed_by,
            next_version,
            actor["id"],
            now,
            report_id,
        ),
    )

    sync_mentions(
        conn, "weekly_report", report_id,
        f"{data.get('cooperation_requests', '')} {data.get('staff_notices', '')} {data.get('meeting_decisions', '')}",
        actor["id"], title_hint=f"주간보고서 ({existing['report_week_start']})", link_hash=f"#reports?id={report_id}",
    )

    if "items" in data and isinstance(data["items"], list):
        conn.execute("DELETE FROM weekly_report_items WHERE weekly_report_id = ?", (report_id,))
        for it in data["items"]:
            conn.execute(
                "INSERT INTO weekly_report_items(weekly_report_id, category, content, is_completed, carry_over) VALUES (?, ?, ?, ?, ?)",
                (report_id, it.get("category", "일반"), it["content"], 1 if it.get("is_completed") else 0, 1 if it.get("carry_over") else 0),
            )

    # Audit log intentionally excludes restricted_pastoral_notes (Section 23 PII protection!)
    log_audit(
        conn, "weekly_report", report_id, "update", actor["id"],
        {"status": existing["status"], "version": existing["version"]},
        {"status": new_status, "version": next_version},
        data.get("reason", f"주간보고서 상태/내용 수정 ({new_status})"),
    )
    event_bus.publish("report_updated", {"report_id": report_id, "status": new_status, "version": next_version})
    return get_weekly_report(conn, actor, report_id)


# ---------------------------------------------------------------------------
# Worship Cuesheets (Section 9)
# ---------------------------------------------------------------------------

def recalculate_cuesheet_times(conn, cuesheet_id: int, base_start_time: str) -> Tuple[int, str]:
    items = conn.execute(
        "SELECT id, duration_minutes FROM worship_cuesheet_items WHERE cuesheet_id = ? ORDER BY sort_order ASC, id ASC",
        (cuesheet_id,),
    ).fetchall()
    cur_time = base_start_time or "13:30"
    total_rt = 0
    for it in items:
        dur = int(it["duration_minutes"] or 0)
        end_t = _add_minutes(cur_time, dur)
        conn.execute(
            "UPDATE worship_cuesheet_items SET computed_start_time = ?, computed_end_time = ? WHERE id = ?",
            (cur_time, end_t, it["id"]),
        )
        cur_time = end_t
        total_rt += dur
    return total_rt, cur_time


def list_cuesheets(conn) -> List[Dict[str, Any]]:
    rows = dicts_from_rows(
        conn.execute(
            """
            SELECT wc.*, ws.event_id, ws.service_type,
                   e.title AS event_title, e.start_date, e.start_time, e.location,
                   sr.sermon_title, sr.scripture, pu.name AS preacher_name,
                   uu.name AS updated_by_name
            FROM worship_cuesheets wc
            JOIN worship_services ws ON ws.id = wc.worship_service_id
            JOIN events e ON e.id = ws.event_id
            LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
            LEFT JOIN users pu ON pu.id = sr.preacher_id
            LEFT JOIN users uu ON uu.id = wc.updated_by
            ORDER BY e.start_date DESC, wc.id DESC
            """
        ).fetchall()
    )
    for r in rows:
        r["weekday_kr"] = weekday_kr(parse_date(r["start_date"]))
    return rows


def get_cuesheet(conn, cuesheet_id: int, view_mode: str = "all") -> Dict[str, Any]:
    cs = dict_from_row(
        conn.execute(
            """
            SELECT wc.*, ws.event_id, ws.service_type,
                   e.title AS event_title, e.start_date, e.start_time, e.end_time, e.location, e.status AS event_status,
                   sr.id AS sermon_id, sr.sermon_title, sr.scripture, sr.series_name,
                   pu.name AS preacher_name, pu.title AS preacher_title,
                   uu.name AS updated_by_name
            FROM worship_cuesheets wc
            JOIN worship_services ws ON ws.id = wc.worship_service_id
            JOIN events e ON e.id = ws.event_id
            LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
            LEFT JOIN users pu ON pu.id = sr.preacher_id
            LEFT JOIN users uu ON uu.id = wc.updated_by
            WHERE wc.id = ?
            """,
            (cuesheet_id,),
        ).fetchone()
    )
    if not cs:
        raise ValueError("예배 큐시트를 찾을 수 없습니다.")
    cs["weekday_kr"] = weekday_kr(parse_date(cs["start_date"]))

    # Live-linked role assignments from ministry_assignments (including external lay servants!)
    arows = dicts_from_rows(
        conn.execute(
            """
            SELECT wr.name AS role_name, u.name AS assignee_name, u.title AS assignee_title, ma.external_assignee_name
            FROM ministry_assignments ma
            JOIN worship_roles wr ON wr.id = ma.worship_role_id
            LEFT JOIN users u ON u.id = ma.assignee_id
            WHERE ma.worship_service_id = ?
            """,
            (cs["worship_service_id"],),
        ).fetchall()
    )
    role_map = {}
    for a in arows:
        if a.get("assignee_name"):
            role_map[a["role_name"]] = f"{a['assignee_name']} {a['assignee_title']}".strip()
        elif a.get("external_assignee_name"):
            role_map[a["role_name"]] = a["external_assignee_name"]
        else:
            role_map[a["role_name"]] = "미정"
    cs["live_roles"] = role_map

    # Recalculate start & end times + total R/T on the fly against live event start_time
    items = dicts_from_rows(
        conn.execute(
            "SELECT * FROM worship_cuesheet_items WHERE cuesheet_id = ? ORDER BY sort_order ASC, id ASC",
            (cuesheet_id,),
        ).fetchall()
    )
    cur_t = cs.get("start_time") or "13:30"
    total_rt = 0
    for it in items:
        dur = int(it.get("duration_minutes") or 0)
        end_t = _add_minutes(cur_t, dur)
        it["computed_start_time"] = cur_t
        it["computed_end_time"] = end_t
        cur_t = end_t
        total_rt += dur
        # Auto-resolve live assignee from role_link (Single Source of Truth!)
        if it.get("role_link") and it["role_link"] in role_map:
            it["resolved_assignee"] = role_map[it["role_link"]]
        else:
            it["resolved_assignee"] = it.get("assignee_name") or "-"
        # Auto-enrich sermon row (only actual sermon/말씀 rows, not 축도) with live sermon title & scripture
        if it.get("role_link") == "설교" and any(k in (it.get("item_title") or "") for k in ("설교", "말씀")) and (cs.get("sermon_title") or cs.get("scripture")):
            it["live_sermon_info"] = f"{cs.get('sermon_title') or '(제목 미정)'} / {cs.get('scripture') or '(본문 미정)'}"

    cs["items"] = items
    cs["total_duration_minutes"] = total_rt
    cs["estimated_end_time"] = cur_t
    cs["has_published_snapshot"] = bool(cs.get("published_snapshot_json"))
    cs["view_mode"] = view_mode
    cs["versions"] = dicts_from_rows(
        conn.execute(
            """
            SELECT v.id, v.version_no, v.change_summary, v.created_at, u.name AS created_by_name
            FROM worship_cuesheet_versions v
            LEFT JOIN users u ON u.id = v.created_by
            WHERE v.cuesheet_id = ?
            ORDER BY v.version_no DESC
            LIMIT 10
            """,
            (cuesheet_id,),
        ).fetchall()
    )
    return cs


def create_or_clone_cuesheet(conn, actor: Dict[str, Any], worship_service_id: int, clone_from_id: Optional[int] = None) -> Dict[str, Any]:
    existing = conn.execute("SELECT id FROM worship_cuesheets WHERE worship_service_id = ?", (worship_service_id,)).fetchone()
    if existing:
        return get_cuesheet(conn, existing["id"])

    ws = dict_from_row(
        conn.execute(
            "SELECT ws.*, e.title, e.start_date, e.start_time FROM worship_services ws JOIN events e ON e.id = ws.event_id WHERE ws.id = ?",
            (worship_service_id,),
        ).fetchone()
    )
    if not ws:
        raise ValueError("예배 일정을 찾을 수 없습니다.")

    now = now_iso()
    title = f"{ws['title']} 큐시트 ({ws['start_date']})"
    cur = conn.execute(
        """
        INSERT INTO worship_cuesheets(worship_service_id, title, status, announcements_text, version, updated_by, updated_at)
        VALUES (?, ?, '작성 중', '', 1, ?, ?)
        """,
        (worship_service_id, title, actor["id"], now),
    )
    cs_id = cur.lastrowid

    source_items = []
    if clone_from_id:
        source_items = dicts_from_rows(
            conn.execute("SELECT * FROM worship_cuesheet_items WHERE cuesheet_id = ? ORDER BY sort_order ASC", (clone_from_id,)).fetchall()
        )
    if not source_items:
        from app.services.worship_ops import STANDARD_YOUTH_16_ITEMS
        source_items = STANDARD_YOUTH_16_ITEMS

    for idx, it in enumerate(source_items, start=1):
        conn.execute(
            """
            INSERT INTO worship_cuesheet_items(
                cuesheet_id, sort_order, duration_minutes, computed_start_time, computed_end_time, item_title,
                assignee_name, role_link, content, leader_script, broadcast_cue, screen_caption,
                audio_cue, media_cue, praise_notes, movement_notes, special_notes,
                location_note, lighting_cue, camera_cue, is_modified_after_confirm
            ) VALUES (?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                cs_id, idx, int(it.get("duration_minutes") or 5), it.get("item_title", ""),
                it.get("assignee_name", ""), it.get("role_link", ""), it.get("content", ""),
                it.get("leader_script", ""), it.get("broadcast_cue", ""), it.get("screen_caption", ""),
                it.get("audio_cue", ""), it.get("media_cue", ""), it.get("praise_notes", ""),
                it.get("movement_notes", ""), it.get("special_notes", ""),
                it.get("location_note", ""), it.get("lighting_cue", ""), it.get("camera_cue", ""),
            ),
        )
    recalculate_cuesheet_times(conn, cs_id, ws.get("start_time") or "13:30")
    conn.execute("UPDATE worship_services SET cuesheet_status = '작성 중', updated_by = ?, updated_at = ? WHERE id = ?", (actor["id"], now, worship_service_id))
    log_audit(conn, "worship_cuesheet", cs_id, "create", actor["id"], None, {"cloned_from": clone_from_id}, "예배 큐시트 생성")
    event_bus.publish("cuesheet_updated", {"cuesheet_id": cs_id})
    return get_cuesheet(conn, cs_id)


def update_cuesheet(conn, actor: Dict[str, Any], cuesheet_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    existing = dict_from_row(conn.execute("SELECT * FROM worship_cuesheets WHERE id = ?", (cuesheet_id,)).fetchone())
    if not existing:
        raise ValueError("예배 큐시트를 찾을 수 없습니다.")

    expected_version = data.get("version")
    if expected_version is not None and int(expected_version) != int(existing["version"]):
        raise RuntimeError(
            f"CONFLICT:다른 사용자가 먼저 이 큐시트를 수정했습니다 (현재 버전 v{existing['version']}). 최신 버전을 불러온 뒤 반영해 주세요."
        )

    now = now_iso()
    was_confirmed = existing["status"] == "확정"
    old_items = dicts_from_rows(conn.execute("SELECT * FROM worship_cuesheet_items WHERE cuesheet_id = ? ORDER BY sort_order ASC", (cuesheet_id,)).fetchall())

    # Archive previous version snapshot before updating
    conn.execute(
        """
        INSERT INTO worship_cuesheet_versions(cuesheet_id, version_no, snapshot_json, change_summary, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            cuesheet_id,
            existing["version"],
            json.dumps({"header": existing, "items": old_items}, ensure_ascii=False),
            data.get("change_summary", f"v{existing['version']} 백업 스냅샷"),
            actor["id"],
            now,
        ),
    )

    new_status = data.get("status", existing["status"])
    confirmed_at = existing["confirmed_at"]
    confirmed_by = existing["confirmed_by"]
    if new_status == "확정" and not was_confirmed:
        confirmed_at = now
        confirmed_by = actor["id"]

    next_version = int(existing["version"]) + 1
    conn.execute(
        """
        UPDATE worship_cuesheets SET
            title=?, status=?, announcements_text=?, confirmed_at=?, confirmed_by=?,
            version=?, updated_by=?, updated_at=?
        WHERE id=?
        """,
        (
            data.get("title", existing["title"]),
            new_status,
            data.get("announcements_text", existing["announcements_text"]),
            confirmed_at,
            confirmed_by,
            next_version,
            actor["id"],
            now,
            cuesheet_id,
        ),
    )
    conn.execute(
        "UPDATE worship_services SET cuesheet_status = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (new_status, actor["id"], now, existing["worship_service_id"]),
    )

    if "items" in data and isinstance(data["items"], list):
        old_by_idx = {i + 1: it for i, it in enumerate(old_items)}
        conn.execute("DELETE FROM worship_cuesheet_items WHERE cuesheet_id = ?", (cuesheet_id,))
        for idx, it in enumerate(data["items"], start=1):
            prev = old_by_idx.get(idx)
            modified_after = 0
            if was_confirmed:
                if not prev or prev.get("item_title") != it.get("item_title") or int(prev.get("duration_minutes") or 0) != int(it.get("duration_minutes") or 0) or prev.get("broadcast_cue") != it.get("broadcast_cue") or prev.get("content") != it.get("content"):
                    modified_after = 1
                else:
                    modified_after = int(it.get("is_modified_after_confirm") or 0)
            conn.execute(
                """
                INSERT INTO worship_cuesheet_items(
                    cuesheet_id, sort_order, duration_minutes, computed_start_time, computed_end_time, item_title,
                    assignee_name, role_link, content, leader_script, broadcast_cue, screen_caption,
                    audio_cue, media_cue, praise_notes, movement_notes, special_notes,
                    location_note, lighting_cue, camera_cue, is_modified_after_confirm
                ) VALUES (?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cuesheet_id, idx, int(it.get("duration_minutes") or 5),
                    it.get("item_title", ""), it.get("assignee_name", ""), it.get("role_link", ""),
                    it.get("content", ""), it.get("leader_script", ""), it.get("broadcast_cue", ""),
                    it.get("screen_caption", ""), it.get("audio_cue", ""), it.get("media_cue", ""),
                    it.get("praise_notes", ""), it.get("movement_notes", ""), it.get("special_notes", ""),
                    it.get("location_note", ""), it.get("lighting_cue", ""), it.get("camera_cue", ""),
                    modified_after,
                ),
            )

    ws_ev = conn.execute(
        "SELECT e.start_time FROM worship_services ws JOIN events e ON e.id = ws.event_id WHERE ws.id = ?",
        (existing["worship_service_id"],),
    ).fetchone()
    recalculate_cuesheet_times(conn, cuesheet_id, (ws_ev["start_time"] if ws_ev else None) or "13:30")

    log_audit(conn, "worship_cuesheet", cuesheet_id, "update", actor["id"], {"version": existing["version"], "status": existing["status"]}, {"version": next_version, "status": new_status}, data.get("change_summary", "큐시트 수정"))
    event_bus.publish("cuesheet_updated", {"cuesheet_id": cuesheet_id, "version": next_version})
    return get_cuesheet(conn, cuesheet_id)
