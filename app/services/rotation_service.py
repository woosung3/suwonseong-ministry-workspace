"""방송 및 예배 사역 분장 관리 + 순번제 자동 배정 초안 생성(휴가/출장 제외, 편차·몰림 검증)."""
import json
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.config import now_iso, parse_date, weekday_kr
from app.db import create_notification, dict_from_row, dicts_from_rows, event_bus, log_audit


def get_assignments_overview(conn, year: Optional[str] = None, role_id: Optional[int] = None) -> Dict[str, Any]:
    target_year = year or now_iso()[:4]
    ws_rows = dicts_from_rows(
        conn.execute(
            """
            SELECT ws.id AS worship_service_id, ws.event_id, ws.service_type,
                   e.title, e.start_date, e.start_time, e.location, e.status AS event_status
            FROM worship_services ws
            JOIN events e ON e.id = ws.event_id
            WHERE e.status != '취소' AND e.start_date LIKE ?
            ORDER BY e.start_date ASC, COALESCE(e.start_time, '23:59') ASC
            """,
            (f"{target_year}%",),
        ).fetchall()
    )
    arows = dicts_from_rows(
        conn.execute(
            """
            SELECT ma.*, wr.name AS role_name, wr.sort_order,
                   u.name AS assignee_name, u.title AS assignee_title, u.sort_order AS assignee_sort_order,
                   pu.name AS previous_assignee_name
            FROM ministry_assignments ma
            JOIN worship_roles wr ON wr.id = ma.worship_role_id
            LEFT JOIN users u ON u.id = ma.assignee_id
            LEFT JOIN users pu ON pu.id = ma.previous_assignee_id
            ORDER BY wr.sort_order ASC
            """
        ).fetchall()
    )
    by_ws: Dict[int, List[Dict[str, Any]]] = {}
    for a in arows:
        if role_id and int(a["worship_role_id"]) != int(role_id):
            continue
        by_ws.setdefault(a["worship_service_id"], []).append(a)

    schedule = []
    # Fairness & clustering analytics per role and per user
    counts_by_user: Dict[int, Dict[str, Any]] = {}
    dates_by_user: Dict[int, List[str]] = {}

    for ws in ws_rows:
        ws["weekday_kr"] = weekday_kr(parse_date(ws["start_date"]))
        ws["assignments"] = by_ws.get(ws["worship_service_id"], [])
        schedule.append(ws)
        for a in ws["assignments"]:
            uid = a.get("assignee_id")
            if not uid:
                continue
            rec = counts_by_user.setdefault(
                uid,
                {"user_id": uid, "sort_order": a.get("assignee_sort_order") or 999, "name": f"{a['assignee_name']} {a['assignee_title']}".strip(), "total": 0, "by_role": {}, "cluster_warnings": []},
            )
            rec["total"] += 1
            rec["by_role"][a["role_name"]] = rec["by_role"].get(a["role_name"], 0) + 1
            dates_by_user.setdefault(uid, []).append(ws["start_date"])

    # Detect clustering (3+ assignments within 7 days)
    for uid, dlist in dates_by_user.items():
        sorted_dates = sorted(parse_date(d) for d in dlist)
        for i in range(len(sorted_dates)):
            window = [d for d in sorted_dates if 0 <= (d - sorted_dates[i]).days <= 6]
            if len(window) >= 3:
                msg = f"{sorted_dates[i].isoformat()} 포함 7일 내 {len(window)}회 사역 집중"
                if msg not in counts_by_user[uid]["cluster_warnings"]:
                    counts_by_user[uid]["cluster_warnings"].append(msg)

    stats = sorted(counts_by_user.values(), key=lambda x: (x["sort_order"], -x["total"]))
    max_cnt = max((s["total"] for s in stats), default=0)
    min_cnt = min((s["total"] for s in stats), default=0)

    rotations = dicts_from_rows(
        conn.execute(
            """
            SELECT dr.*, wr.name AS role_name, u.name AS last_year_last_name
            FROM duty_rotations dr
            JOIN worship_roles wr ON wr.id = dr.worship_role_id
            LEFT JOIN users u ON u.id = dr.last_year_last_user_id
            ORDER BY dr.id ASC
            """
        ).fetchall()
    )
    for rot in rotations:
        rot["member_order"] = json.loads(rot.get("member_order_json") or "[]")
        rot["excluded_dates"] = json.loads(rot.get("excluded_dates_json") or "[]")

    return {
        "year": target_year,
        "schedule": schedule,
        "fairness": {
            "by_user": stats,
            "max_count": max_cnt,
            "min_count": min_cnt,
            "variance": max_cnt - min_cnt,
        },
        "rotations": rotations,
    }


def upsert_assignment(
    conn,
    actor: Dict[str, Any],
    worship_service_id: int,
    worship_role_id: int,
    assignee_id: Optional[int],
    status: str = "확정",
    notes: str = "",
    force_overwrite: bool = False,
) -> Dict[str, Any]:
    existing = dict_from_row(
        conn.execute(
            "SELECT * FROM ministry_assignments WHERE worship_service_id = ? AND worship_role_id = ?",
            (worship_service_id, worship_role_id),
        ).fetchone()
    )
    if existing and existing["status"] == "확정" and not force_overwrite and actor["role"] not in ("system_admin", "lead_pastor"):
        raise PermissionError("확정된 기존 배정은 관리자 승인 없이 덮어쓸 수 없습니다.")

    now = now_iso()
    old_assignee = existing["assignee_id"] if existing else None
    conn.execute(
        """
        INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, previous_assignee_id, status, notes, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
            previous_assignee_id = ministry_assignments.assignee_id,
            assignee_id = excluded.assignee_id,
            status = excluded.status,
            notes = excluded.notes,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at
        """,
        (worship_service_id, worship_role_id, assignee_id, old_assignee, status, notes, actor["id"], now),
    )

    # If role is '설교', keep sermons.preacher_id synchronized!
    role_row = conn.execute("SELECT name FROM worship_roles WHERE id = ?", (worship_role_id,)).fetchone()
    if role_row and role_row["name"] == "설교":
        conn.execute(
            "UPDATE sermons SET previous_preacher_id = preacher_id, preacher_id = ?, updated_by = ?, updated_at = ? WHERE worship_service_id = ?",
            (assignee_id, actor["id"], now, worship_service_id),
        )

    ws_row = conn.execute(
        "SELECT e.title, e.start_date FROM worship_services ws JOIN events e ON e.id = ws.event_id WHERE ws.id = ?",
        (worship_service_id,),
    ).fetchone()
    if assignee_id and assignee_id != old_assignee and ws_row:
        create_notification(
            conn, assignee_id, "duty_assigned",
            f"예배 사역 배정: {ws_row['title']} ({role_row['name'] if role_row else ''})",
            f"{ws_row['start_date']} {ws_row['title']} '{role_row['name'] if role_row else ''}' 담당으로 배정되었습니다 ({status}).",
            "#assignments",
            dedupe_key=f"duty-{worship_service_id}-{worship_role_id}-{assignee_id}-{status}",
        )

    after = dict_from_row(
        conn.execute(
            "SELECT * FROM ministry_assignments WHERE worship_service_id = ? AND worship_role_id = ?",
            (worship_service_id, worship_role_id),
        ).fetchone()
    )
    log_audit(conn, "ministry_assignment", f"{worship_service_id}:{worship_role_id}", "upsert", actor["id"], existing, after, notes or "사역 분장 수정")
    event_bus.publish("assignment_updated", {"worship_service_id": worship_service_id, "worship_role_id": worship_role_id})
    return after


def generate_rotation_draft(conn, actor: Dict[str, Any], rotation_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
    """순번제 자동 배정 초안 생성:
    1. 기존 확정 배정은 절대 덮어쓰지 않음
    2. 특정 제외 날짜 및 휴가/출장 일정이 있는 교역자 자동 제외
    3. 직전 연도 마지막 담당자 다음 순번부터 시작
    4. 반드시 '초안' 상태로 생성하여 관리자 검토 후 확정
    """
    rot = dict_from_row(conn.execute("SELECT * FROM duty_rotations WHERE id = ?", (rotation_id,)).fetchone())
    if not rot:
        raise ValueError("순번 규칙을 찾을 수 없습니다.")

    member_order: List[int] = json.loads(rot.get("member_order_json") or "[]")
    if not member_order:
        raise ValueError("순번에 등록된 담당 가능 인원이 없습니다.")
    excluded_dates = set(json.loads(rot.get("excluded_dates_json") or "[]"))
    service_filters = [s.strip() for s in (rot.get("service_type_filter") or "").split(",") if s.strip()]

    # Determine starting cursor right after last_year_last_user_id
    idx = 0
    if rot.get("last_year_last_user_id") in member_order:
        idx = (member_order.index(rot["last_year_last_user_id"]) + 1) % len(member_order)

    # Fetch vacations & business trips in range
    absent_rows = conn.execute(
        """
        SELECT e.lead_user_id, e.start_date, e.end_date
        FROM events e
        JOIN ministry_types mt ON mt.id = e.ministry_type_id
        WHERE mt.name IN ('교역자 휴가', '교역자 출장')
          AND e.status != '취소'
          AND e.start_date <= ? AND e.end_date >= ?
          AND e.lead_user_id IS NOT NULL
        """,
        (end_date, start_date),
    ).fetchall()

    def is_absent(uid: int, d_str: str) -> bool:
        for ar in absent_rows:
            if ar["lead_user_id"] == uid and ar["start_date"] <= d_str <= ar["end_date"]:
                return True
        return False

    # Target worship services
    ws_rows = dicts_from_rows(
        conn.execute(
            """
            SELECT ws.id AS worship_service_id, ws.service_type, e.title, e.start_date
            FROM worship_services ws
            JOIN events e ON e.id = ws.event_id
            WHERE e.status != '취소' AND e.start_date BETWEEN ? AND ?
            ORDER BY e.start_date ASC, COALESCE(e.start_time, '23:59') ASC
            """,
            (start_date, end_date),
        ).fetchall()
    )

    drafted = []
    skipped_confirmed = []
    skipped_excluded = []
    now = now_iso()

    for ws in ws_rows:
        if service_filters and ws["service_type"] not in service_filters:
            continue
        if ws["start_date"] in excluded_dates:
            skipped_excluded.append({"date": ws["start_date"], "title": ws["title"], "reason": "제외 날짜"})
            continue

        existing = conn.execute(
            "SELECT id, assignee_id, status FROM ministry_assignments WHERE worship_service_id = ? AND worship_role_id = ?",
            (ws["worship_service_id"], rot["worship_role_id"]),
        ).fetchone()
        if existing and existing["status"] == "확정" and existing["assignee_id"]:
            skipped_confirmed.append({"date": ws["start_date"], "title": ws["title"], "reason": "기존 확정 배정 유지"})
            continue

        # Pick next non-absent member
        chosen = None
        for offset in range(len(member_order)):
            cand = member_order[(idx + offset) % len(member_order)]
            if not is_absent(cand, ws["start_date"]):
                chosen = cand
                idx = (idx + offset + 1) % len(member_order)
                break

        if not chosen:
            skipped_excluded.append({"date": ws["start_date"], "title": ws["title"], "reason": "가능한 담당자 없음(전원 휴가/출장)"})
            continue

        conn.execute(
            """
            INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, status, notes, updated_by, updated_at)
            VALUES (?, ?, ?, '초안', ?, ?, ?)
            ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                assignee_id = excluded.assignee_id,
                status = '초안',
                notes = excluded.notes,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (ws["worship_service_id"], rot["worship_role_id"], chosen, f"순번 자동 배정 초안 ({rot['name']})", actor["id"], now),
        )
        uname = conn.execute("SELECT name FROM users WHERE id = ?", (chosen,)).fetchone()["name"]
        drafted.append({"worship_service_id": ws["worship_service_id"], "date": ws["start_date"], "title": ws["title"], "assignee_id": chosen, "assignee_name": uname, "status": "초안"})

    log_audit(conn, "duty_rotation", rotation_id, "generate_draft", actor["id"], None, {"drafted_count": len(drafted), "range": [start_date, end_date]}, "순번 자동 배정 초안 생성", "rotation")
    event_bus.publish("assignment_updated", {"rotation_id": rotation_id, "drafted_count": len(drafted)})
    return {
        "rotation_name": rot["name"],
        "drafted": drafted,
        "skipped_confirmed": skipped_confirmed,
        "skipped_excluded": skipped_excluded,
    }


def confirm_draft_assignments(conn, actor: Dict[str, Any], worship_role_id: Optional[int] = None) -> int:
    if actor["role"] not in ("system_admin", "lead_pastor"):
        raise PermissionError("초안 일괄 확정은 관리자 또는 총괄 교역자만 가능합니다.")
    now = now_iso()
    if worship_role_id:
        cur = conn.execute(
            "UPDATE ministry_assignments SET status='확정', updated_by=?, updated_at=? WHERE status='초안' AND worship_role_id=?",
            (actor["id"], now, worship_role_id),
        )
    else:
        cur = conn.execute(
            "UPDATE ministry_assignments SET status='확정', updated_by=?, updated_at=? WHERE status='초안'",
            (actor["id"], now),
        )
    log_audit(conn, "ministry_assignment", "bulk_confirm", "confirm", actor["id"], None, {"confirmed_count": cur.rowcount}, "초안 배정 일괄 확정")
    event_bus.publish("assignment_updated", {"confirmed_count": cur.rowcount})
    return cur.rowcount
