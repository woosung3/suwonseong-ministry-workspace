"""통합 캘린더, 반복 일정 예외 처리, 중복 충돌 감지 및 예배/설교 단일 원본 동기화 서비스."""
import json
import secrets
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.auth import can_manage_all, can_view_restricted, sanitize_event_for_user
from app.config import now_iso, parse_date, today_kst, week_bounds, weekday_kr
from app.db import create_notification, dict_from_row, dicts_from_rows, event_bus, log_audit, sync_mentions


def _gen_event_code(prefix: str = "EVT") -> str:
    return f"{prefix}-{today_kst().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"


def _time_overlaps(s1: Optional[str], e1: Optional[str], s2: Optional[str], e2: Optional[str]) -> bool:
    if not s1 or not s2:
        return False
    end1 = e1 or s1
    end2 = e2 or s2
    return s1 < end2 and s2 < end1


def check_event_conflicts(
    conn,
    start_date: str,
    end_date: str,
    start_time: Optional[str],
    end_time: Optional[str],
    lead_user_id: Optional[int],
    location: Optional[str],
    exclude_event_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """동일 시간대 담당자 중복 또는 장소 중복 예약 감지."""
    if not start_time:
        return []
    rows = conn.execute(
        """
        SELECT e.id, e.event_code, e.title, e.start_date, e.end_date, e.start_time, e.end_time,
               e.location, e.location_confirmed, e.lead_user_id, u.name AS lead_name
        FROM events e
        LEFT JOIN users u ON u.id = e.lead_user_id
        WHERE e.status != '취소'
          AND e.start_date <= ? AND e.end_date >= ?
          AND e.start_time IS NOT NULL
        """,
        (end_date, start_date),
    ).fetchall()
    conflicts = []
    norm_loc = (location or "").strip()
    for r in rows:
        if exclude_event_id and r["id"] == exclude_event_id:
            continue
        if not _time_overlaps(start_time, end_time or start_time, r["start_time"], r["end_time"] or r["start_time"]):
            continue
        if lead_user_id and r["lead_user_id"] == lead_user_id:
            conflicts.append({
                "type": "assignee_overlap",
                "message": f"담당자({r['lead_name']})가 동일 시간({r['start_time']}~{r['end_time'] or ''})에 '{r['title']}' 일정과 중복됩니다.",
                "conflict_event_id": r["id"],
            })
        if norm_loc and norm_loc not in ("미정", "비공개", "온라인") and r["location"] and r["location"].strip() == norm_loc:
            conflicts.append({
                "type": "location_overlap",
                "message": f"장소('{norm_loc}')가 동일 시간({r['start_time']}~{r['end_time'] or ''})에 '{r['title']}' 일정과 중복 예약되었습니다.",
                "conflict_event_id": r["id"],
            })
    return conflicts


def _fetch_base_events(conn, start_from: Optional[str] = None, end_to: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = """
        SELECT e.*,
               mt.name AS ministry_type_name, mt.color AS ministry_type_color, mt.is_worship AS is_worship_type,
               d.name AS department_name,
               u.name AS lead_name, u.title AS lead_title,
               cu.name AS created_by_name, uu.name AS updated_by_name,
               ws.id AS worship_service_id, ws.service_type, ws.bulletin_reflected, ws.ads_ready, ws.cuesheet_status,
               sr.id AS sermon_id, sr.preacher_id, pu.name AS preacher_name, pu.title AS preacher_title,
               sr.scripture, sr.sermon_title, sr.series_name, sr.material_submitted, sr.status AS sermon_status,
               rec.id AS recurrence_id, rec.freq AS recurrence_freq, rec.interval_val AS recurrence_interval,
               rec.by_weekday AS recurrence_by_weekday, rec.until_date AS recurrence_until
        FROM events e
        LEFT JOIN ministry_types mt ON mt.id = e.ministry_type_id
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN users u ON u.id = e.lead_user_id
        LEFT JOIN users cu ON cu.id = e.created_by
        LEFT JOIN users uu ON uu.id = e.updated_by
        LEFT JOIN worship_services ws ON ws.event_id = e.id
        LEFT JOIN sermons sr ON sr.worship_service_id = ws.id
        LEFT JOIN users pu ON pu.id = sr.preacher_id
        LEFT JOIN event_recurrences rec ON rec.event_id = e.id
        WHERE 1=1
    """
    params: List[Any] = []
    if start_from and end_to:
        sql += " AND ( (e.start_date <= ? AND e.end_date >= ?) OR rec.id IS NOT NULL )"
        params.extend([end_to, start_from])
    sql += " ORDER BY e.start_date ASC, COALESCE(e.start_time, '23:59') ASC, e.id ASC"
    return dicts_from_rows(conn.execute(sql, params).fetchall())


def expand_events_for_range(
    conn,
    user: Dict[str, Any],
    start_from: str,
    end_to: str,
    filters: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """지정 기간 내 일반 일정 + 반복 일정 전개(예외 수정/취소 반영) + 권한 필터 적용."""
    filters = filters or {}
    base_events = _fetch_base_events(conn, start_from, end_to)
    range_start = parse_date(start_from)
    range_end = parse_date(end_to)

    # Load all worship assignments & participants in batch for quick lookup
    ws_ids = [e["worship_service_id"] for e in base_events if e.get("worship_service_id")]
    assign_map: Dict[int, List[Dict[str, Any]]] = {}
    if ws_ids:
        placeholders = ",".join("?" for _ in ws_ids)
        arows = conn.execute(
            f"""
            SELECT ma.*, wr.name AS role_name, u.name AS assignee_name, u.title AS assignee_title
            FROM ministry_assignments ma
            JOIN worship_roles wr ON wr.id = ma.worship_role_id
            LEFT JOIN users u ON u.id = ma.assignee_id
            WHERE ma.worship_service_id IN ({placeholders})
            ORDER BY wr.sort_order ASC
            """,
            ws_ids,
        ).fetchall()
        for a in arows:
            assign_map.setdefault(a["worship_service_id"], []).append(dict(a))

    ev_ids = [e["id"] for e in base_events]
    part_map: Dict[int, List[Dict[str, Any]]] = {}
    if ev_ids:
        placeholders = ",".join("?" for _ in ev_ids)
        prows = conn.execute(
            f"""
            SELECT ep.*, u.name AS user_name, u.title AS user_title
            FROM event_participants ep
            JOIN users u ON u.id = ep.user_id
            WHERE ep.event_id IN ({placeholders})
            """,
            ev_ids,
        ).fetchall()
        for p in prows:
            part_map.setdefault(p["event_id"], []).append(dict(p))

    # Load recurrence exceptions
    rec_ids = [e["recurrence_id"] for e in base_events if e.get("recurrence_id")]
    exc_map: Dict[Tuple[int, str], Dict[str, Any]] = {}
    if rec_ids:
        placeholders = ",".join("?" for _ in rec_ids)
        erows = conn.execute(
            f"SELECT * FROM event_exceptions WHERE recurrence_id IN ({placeholders})",
            rec_ids,
        ).fetchall()
        for ex in erows:
            exc_map[(ex["recurrence_id"], ex["original_date"])] = dict(ex)

    result: List[Dict[str, Any]] = []
    for raw in base_events:
        raw["assignments"] = assign_map.get(raw.get("worship_service_id"), [])
        raw["participants"] = part_map.get(raw["id"], [])
        ev = sanitize_event_for_user(user, raw)
        if not ev:
            continue
        try:
            ev["dinner_meta"] = json.loads(ev.get("dinner_meta_json") or "{}")
        except Exception:
            ev["dinner_meta"] = {}

        if not ev.get("recurrence_id"):
            s_d = parse_date(ev["start_date"])
            e_d = parse_date(ev["end_date"])
            if s_d <= range_end and e_d >= range_start:
                ev["occurrence_date"] = ev["start_date"]
                ev["is_recurring_instance"] = False
                result.append(ev)
        else:
            # Expand recurrence instances in [range_start, range_end]
            base_s = parse_date(ev["start_date"])
            base_e = parse_date(ev["end_date"])
            span_days = (base_e - base_s).days
            until_d = parse_date(ev["recurrence_until"]) if ev.get("recurrence_until") else (range_end + timedelta(days=1))
            freq = ev["recurrence_freq"]
            interval = max(1, int(ev.get("recurrence_interval") or 1))

            cur = base_s
            guard = 0
            while cur <= min(range_end, until_d) and guard < 400:
                guard += 1
                if cur >= range_start - timedelta(days=span_days):
                    occ_str = cur.isoformat()
                    inst = dict(ev)
                    inst["occurrence_date"] = occ_str
                    inst["start_date"] = occ_str
                    inst["end_date"] = (cur + timedelta(days=span_days)).isoformat()
                    inst["is_recurring_instance"] = True
                    inst["is_base_occurrence"] = (occ_str == ev["start_date"])

                    ex = exc_map.get((ev["recurrence_id"], occ_str))
                    if ex:
                        inst["has_exception"] = True
                        inst["exception_type"] = ex["exception_type"]
                        if ex["exception_type"] == "cancelled":
                            inst["status"] = "취소"
                            inst["cancel_reason"] = ex.get("reason") or "해당 회차 취소"
                        else:
                            try:
                                ov = json.loads(ex.get("override_json") or "{}")
                                for k in ("title", "start_time", "end_time", "location", "preparation_notes", "status", "lead_user_id", "lead_name"):
                                    if k in ov and ov[k] is not None:
                                        inst[k] = ov[k]
                                inst["exception_reason"] = ex.get("reason", "")
                            except Exception:
                                pass
                    result.append(inst)

                if freq == "DAILY":
                    cur += timedelta(days=interval)
                elif freq == "WEEKLY":
                    cur += timedelta(days=7 * interval)
                elif freq == "MONTHLY":
                    m = cur.month - 1 + interval
                    y = cur.year + m // 12
                    m = m % 12 + 1
                    d_day = min(cur.day, 28)
                    cur = date(y, m, d_day)
                else:
                    break

    # Apply optional filters
    f_user = filters.get("user_id")
    f_dept = filters.get("department_id")
    f_mtype = filters.get("ministry_type_id")
    f_status = filters.get("status")
    filtered = []
    for item in result:
        if f_user:
            uid = int(f_user)
            assigned_ids = {a["assignee_id"] for a in item.get("assignments", []) if a.get("assignee_id")}
            part_ids = {p["user_id"] for p in item.get("participants", [])}
            if uid not in assigned_ids and uid not in part_ids and item.get("lead_user_id") != uid and item.get("preacher_id") != uid:
                continue
        if f_dept and item.get("department_id") != int(f_dept):
            continue
        if f_mtype and item.get("ministry_type_id") != int(f_mtype):
            continue
        if f_status and item.get("status") != f_status:
            continue
        item["weekday_kr"] = weekday_kr(parse_date(item["start_date"]))
        filtered.append(item)

    filtered.sort(key=lambda x: (x["start_date"], x.get("start_time") or "23:59", x["id"]))
    return filtered


def create_event(conn, actor: Dict[str, Any], data: Dict[str, Any], source: str = "web") -> Dict[str, Any]:
    now = now_iso()
    start_date = data["start_date"]
    end_date = data.get("end_date") or start_date
    start_time = data.get("start_time") or None
    end_time = data.get("end_time") or None
    lead_user_id = data.get("lead_user_id")
    if lead_user_id == "":
        lead_user_id = None
    location = (data.get("location") or "").strip()
    loc_confirmed = int(data.get("location_confirmed", 1 if location and location != "미정" else 0))

    conflicts = check_event_conflicts(conn, start_date, end_date, start_time, end_time, lead_user_id, location)

    mtype_id = data.get("ministry_type_id")
    if not mtype_id and data.get("ministry_type_name"):
        row = conn.execute("SELECT id FROM ministry_types WHERE name = ?", (data["ministry_type_name"],)).fetchone()
        if row:
            mtype_id = row["id"]
    if not mtype_id:
        row = conn.execute("SELECT id FROM ministry_types WHERE name = '기타'").fetchone()
        mtype_id = row["id"] if row else None

    dept_id = data.get("department_id") or actor.get("department_id")
    visibility = data.get("visibility", "public_staff")
    is_restricted = 1 if (data.get("is_restricted") or visibility == "restricted") else 0

    event_code = data.get("event_code") or _gen_event_code()
    cur = conn.execute(
        """
        INSERT INTO events(
            event_code, title, ministry_type_id, department_id, start_date, end_date,
            start_time, end_time, is_all_day, relative_time_note, location, location_confirmed,
            lead_user_id, attendee_scope, status, visibility, is_restricted, preparation_notes,
            source_type, source_raw_text, dinner_meta_json, project_id, version,
            created_by, updated_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
        """,
        (
            event_code,
            data["title"].strip(),
            mtype_id,
            dept_id,
            start_date,
            end_date,
            start_time,
            end_time,
            1 if data.get("is_all_day") else 0,
            data.get("relative_time_note", ""),
            location,
            loc_confirmed,
            lead_user_id,
            data.get("attendee_scope", ""),
            data.get("status", "예정"),
            visibility,
            is_restricted,
            data.get("preparation_notes", ""),
            data.get("source_type", source),
            data.get("source_raw_text", ""),
            json.dumps(data.get("dinner_meta") or {}, ensure_ascii=False),
            data.get("project_id") or None,
            actor["id"],
            actor["id"],
            now,
            now,
        ),
    )
    event_id = cur.lastrowid

    # Recurrence if requested
    rec = data.get("recurrence")
    if rec and rec.get("freq"):
        conn.execute(
            """
            INSERT INTO event_recurrences(event_id, freq, interval_val, by_weekday, until_date, count_limit, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                rec["freq"],
                int(rec.get("interval_val") or 1),
                rec.get("by_weekday", ""),
                rec.get("until_date") or None,
                rec.get("count_limit") or None,
                now,
            ),
        )

    # Participants
    for pid in (data.get("participant_ids") or []):
        conn.execute(
            "INSERT OR IGNORE INTO event_participants(event_id, user_id, role_label, rsvp_status, updated_at) VALUES (?, ?, '참석자', '응답 대기', ?)",
            (event_id, int(pid), now),
        )

    # Auto-create linked worship_service + sermon if ministry_type is a worship type or worship block supplied
    mt_row = conn.execute("SELECT name, is_worship FROM ministry_types WHERE id = ?", (mtype_id,)).fetchone() if mtype_id else None
    is_worship = bool(data.get("is_worship")) or (mt_row and bool(mt_row["is_worship"]))
    if is_worship:
        service_type = data.get("service_type") or (mt_row["name"] if mt_row else data["title"])
        ws_cur = conn.execute(
            """
            INSERT INTO worship_services(event_id, service_type, bulletin_reflected, ads_ready, cuesheet_status, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                service_type,
                1 if data.get("bulletin_reflected") else 0,
                1 if data.get("ads_ready") else 0,
                data.get("cuesheet_status", "작성 전"),
                actor["id"],
                now,
            ),
        )
        ws_id = ws_cur.lastrowid
        preacher_id = data.get("preacher_id") or lead_user_id
        ev_status = data.get("status", "예정")
        default_sermon_status = ev_status if ev_status in ("임시등록", "확인 필요", "예정", "확정", "변경", "완료") else ("예정" if preacher_id else "미배정")
        conn.execute(
            """
            INSERT INTO sermons(worship_service_id, preacher_id, scripture, sermon_title, series_name, material_submitted, status, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ws_id,
                preacher_id,
                data.get("scripture", ""),
                data.get("sermon_title", ""),
                data.get("series_name", ""),
                1 if data.get("material_submitted") else 0,
                data.get("sermon_status") or (default_sermon_status if preacher_id else "미배정"),
                actor["id"],
                now,
            ),
        )
        if preacher_id:
            sermon_role = conn.execute("SELECT id FROM worship_roles WHERE name = '설교'").fetchone()
            if sermon_role:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, status, updated_by, updated_at)
                    VALUES (?, ?, ?, '확정', ?, ?)
                    """,
                    (ws_id, sermon_role["id"], preacher_id, actor["id"], now),
                )
        for role_name, field in [("예배 인도", "leader_id"), ("대표기도", "prayer_id"), ("방송", "broadcast_id"), ("봉헌", "offering_id")]:
            uid = data.get(field)
            if uid:
                rrow = conn.execute("SELECT id FROM worship_roles WHERE name = ?", (role_name,)).fetchone()
                if rrow:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, status, updated_by, updated_at)
                        VALUES (?, ?, ?, '확정', ?, ?)
                        """,
                        (ws_id, rrow["id"], int(uid), actor["id"], now),
                    )

    after_row = dict_from_row(conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone())
    # Sync @콜아웃(@멘션) in title/preparation_notes -> auto-links event_participants & notifies
    sync_mentions(
        conn, "event", event_id,
        f"{data.get('title', '')} {data.get('preparation_notes', '')}",
        actor["id"], title_hint=data.get("title", ""), link_hash=f"#calendar?event={event_id}",
        is_restricted=bool(is_restricted),
    )
    log_audit(conn, "event", event_id, "create", actor["id"], None, after_row, data.get("reason", "일정 등록"), source)

    # Notify lead pastor/assignee if someone else assigned them
    if lead_user_id and int(lead_user_id) != actor["id"]:
        create_notification(
            conn,
            int(lead_user_id),
            "event_assigned",
            f"새 사역 일정 배정: {data['title']}",
            f"{start_date} {start_time or ''} '{data['title']}' 담당자로 등록되었습니다.",
            "#calendar",
            dedupe_key=f"ev-assign-{event_id}-{lead_user_id}",
        )

    event_bus.publish("event_created", {"event_id": event_id, "title": data["title"], "start_date": start_date})
    return {"event": after_row, "conflicts": conflicts}


def update_event(
    conn,
    actor: Dict[str, Any],
    event_id: int,
    data: Dict[str, Any],
    scope: str = "all",
    occurrence_date: Optional[str] = None,
    source: str = "web",
) -> Dict[str, Any]:
    """일정 수정: 낙관적 잠금(version), 반복일정 범위(only_this / this_and_future / all), 취소 보존 지원."""
    existing = dict_from_row(conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone())
    if not existing:
        raise ValueError("일정을 찾을 수 없습니다.")

    # Permission check: 관리자는 전체 수정 가능, 일반 교역자는 본인 작성/담당/참여 사역만 수정 가능
    if not can_manage_all(actor):
        if actor["role"] == "department_staff" and existing["department_id"] != actor.get("department_id"):
            raise PermissionError("해당 부서 일정을 수정할 권한이 없습니다.")
        if existing["is_restricted"] and not can_view_restricted(actor, existing["created_by"]):
            raise PermissionError("제한 자료를 수정할 권한이 없습니다.")
        is_mine = existing["created_by"] == actor["id"] or existing["lead_user_id"] == actor["id"]
        if not is_mine:
            # Check if user is an assigned worship servant or participant on this event
            in_part = conn.execute("SELECT 1 FROM event_participants WHERE event_id = ? AND user_id = ?", (event_id, actor["id"])).fetchone()
            in_assign = conn.execute(
                "SELECT 1 FROM ministry_assignments ma JOIN worship_services ws ON ws.id = ma.worship_service_id WHERE ws.event_id = ? AND ma.assignee_id = ?",
                (event_id, actor["id"]),
            ).fetchone()
            if not in_part and not in_assign:
                raise PermissionError("본인 담당 또는 참여 중인 사역 일정만 수정할 수 있습니다. (전체 수정은 관리자 권한 필요)")

    # Optimistic locking check when client sends expected version
    expected_version = data.get("version")
    if expected_version is not None and int(expected_version) != int(existing["version"]):
        raise RuntimeError(f"CONFLICT:다른 사용자가 먼저 이 일정을 수정했습니다 (현재 버전 v{existing['version']}). 최신 내용을 확인한 뒤 다시 저장해 주세요.")

    now = now_iso()
    rec_row = dict_from_row(conn.execute("SELECT * FROM event_recurrences WHERE event_id = ?", (event_id,)).fetchone())

    # Recurrence single-occurrence modification ("이번 일정만 수정")
    if rec_row and scope == "only_this" and occurrence_date:
        ex_type = "cancelled" if data.get("status") == "취소" else "modified"
        override = {}
        for field in ("title", "start_time", "end_time", "location", "preparation_notes", "status", "lead_user_id"):
            if field in data:
                override[field] = data[field]
        if "lead_user_id" in override and override["lead_user_id"]:
            urow = conn.execute("SELECT name FROM users WHERE id = ?", (override["lead_user_id"],)).fetchone()
            if urow:
                override["lead_name"] = urow["name"]
        conn.execute(
            """
            INSERT INTO event_exceptions(recurrence_id, original_date, exception_type, override_json, reason, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(recurrence_id, original_date) DO UPDATE SET
                exception_type=excluded.exception_type,
                override_json=excluded.override_json,
                reason=excluded.reason,
                updated_by=excluded.updated_by,
                updated_at=excluded.updated_at
            """,
            (rec_row["id"], occurrence_date, ex_type, json.dumps(override, ensure_ascii=False), data.get("reason", "단일 회차 수정"), actor["id"], now),
        )
        log_audit(conn, "event_exception", f"{event_id}:{occurrence_date}", ex_type, actor["id"], None, override, data.get("reason", "이번 일정만 수정"), source)
        event_bus.publish("event_updated", {"event_id": event_id, "scope": "only_this", "occurrence_date": occurrence_date})
        return {"event": existing, "scope": "only_this", "occurrence_date": occurrence_date, "override": override, "conflicts": []}

    # Recurrence split ("이번 일정과 이후 일정 수정")
    if rec_row and scope == "this_and_future" and occurrence_date and occurrence_date > existing["start_date"]:
        prev_day = (parse_date(occurrence_date) - timedelta(days=1)).isoformat()
        conn.execute("UPDATE event_recurrences SET until_date = ? WHERE id = ?", (prev_day, rec_row["id"]))
        new_payload = dict(existing)
        new_payload.update(data)
        new_payload["event_code"] = _gen_event_code("EVT")
        new_payload["start_date"] = occurrence_date
        span = (parse_date(existing["end_date"]) - parse_date(existing["start_date"])).days
        new_payload["end_date"] = (parse_date(occurrence_date) + timedelta(days=span)).isoformat()
        new_payload["recurrence"] = {
            "freq": rec_row["freq"],
            "interval_val": rec_row["interval_val"],
            "by_weekday": rec_row["by_weekday"],
            "until_date": rec_row["until_date"],
        }
        created = create_event(conn, actor, new_payload, source=source)
        log_audit(conn, "event", event_id, "split_recurrence", actor["id"], {"until": rec_row["until_date"]}, {"until": prev_day, "new_event_id": created["event"]["id"]}, data.get("reason", "이후 반복 일정 분할 수정"), source)
        return created

    # Standard update (or "all" for recurring event)
    updatable = [
        "title", "ministry_type_id", "department_id", "start_date", "end_date",
        "start_time", "end_time", "is_all_day", "relative_time_note", "location",
        "location_confirmed", "lead_user_id", "attendee_scope", "status",
        "visibility", "is_restricted", "preparation_notes", "cancel_reason", "project_id"
    ]
    new_vals = dict(existing)
    for k in updatable:
        if k in data:
            new_vals[k] = data[k]
    if "dinner_meta" in data:
        new_vals["dinner_meta_json"] = json.dumps(data["dinner_meta"], ensure_ascii=False)
    if new_vals.get("visibility") == "restricted":
        new_vals["is_restricted"] = 1

    conflicts = check_event_conflicts(
        conn,
        new_vals["start_date"],
        new_vals["end_date"],
        new_vals.get("start_time"),
        new_vals.get("end_time"),
        new_vals.get("lead_user_id"),
        new_vals.get("location"),
        exclude_event_id=event_id,
    )

    next_version = int(existing["version"]) + 1
    conn.execute(
        """
        UPDATE events SET
            title=?, ministry_type_id=?, department_id=?, start_date=?, end_date=?,
            start_time=?, end_time=?, is_all_day=?, relative_time_note=?, location=?,
            location_confirmed=?, lead_user_id=?, attendee_scope=?, status=?,
            visibility=?, is_restricted=?, preparation_notes=?, cancel_reason=?,
            dinner_meta_json=?, project_id=?, version=?, updated_by=?, updated_at=?
        WHERE id=?
        """,
        (
            new_vals["title"], new_vals["ministry_type_id"], new_vals["department_id"],
            new_vals["start_date"], new_vals["end_date"], new_vals["start_time"], new_vals["end_time"],
            1 if new_vals.get("is_all_day") else 0, new_vals.get("relative_time_note", ""),
            new_vals.get("location", ""), 1 if new_vals.get("location_confirmed", 1) else 0,
            new_vals.get("lead_user_id") or None, new_vals.get("attendee_scope", ""),
            new_vals["status"], new_vals["visibility"], 1 if new_vals.get("is_restricted") else 0,
            new_vals.get("preparation_notes", ""), new_vals.get("cancel_reason", ""),
            new_vals.get("dinner_meta_json", "{}"), new_vals.get("project_id") or None,
            next_version, actor["id"], now, event_id,
        ),
    )

    # Keep worship cuesheet start times synced if event start_time changed!
    ws = conn.execute("SELECT id FROM worship_services WHERE event_id = ?", (event_id,)).fetchone()
    if ws and new_vals.get("start_time") != existing.get("start_time"):
        from app.services.documents_reports import recalculate_cuesheet_times
        cs = conn.execute("SELECT id FROM worship_cuesheets WHERE worship_service_id = ?", (ws["id"],)).fetchone()
        if cs:
            recalculate_cuesheet_times(conn, cs["id"], new_vals["start_time"] or "11:00")

    # Notify on schedule or location change
    if (
        new_vals["start_date"] != existing["start_date"]
        or new_vals.get("start_time") != existing.get("start_time")
        or new_vals.get("location") != existing.get("location")
    ):
        if new_vals.get("lead_user_id"):
            create_notification(
                conn,
                int(new_vals["lead_user_id"]),
                "schedule_changed",
                f"일정 변경 알림: {new_vals['title']}",
                f"{existing['start_date']} {existing.get('start_time') or ''} ({existing.get('location') or '미정'}) → {new_vals['start_date']} {new_vals.get('start_time') or ''} ({new_vals.get('location') or '미정'})",
                "#calendar",
                dedupe_key=f"ev-chg-{event_id}-v{next_version}",
            )

    after_row = dict_from_row(conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone())
    sync_mentions(
        conn, "event", event_id,
        f"{after_row.get('title', '')} {after_row.get('preparation_notes', '')}",
        actor["id"], title_hint=after_row.get("title", ""), link_hash=f"#calendar?event={event_id}",
        is_restricted=bool(after_row.get("is_restricted")),
    )
    log_audit(conn, "event", event_id, "update", actor["id"], existing, after_row, data.get("reason", "일정 수정"), source)
    event_bus.publish("event_updated", {"event_id": event_id, "version": next_version, "title": after_row["title"]})
    return {"event": after_row, "conflicts": conflicts}


def update_sermon(conn, actor: Dict[str, Any], sermon_id: int, data: Dict[str, Any], source: str = "web") -> Dict[str, Any]:
    """설교 일정 수정 (설교자 변경 시 이전 담당자 보존 + 예배 분장표 자동 동기화 + 양쪽 담당자 알림)."""
    row = dict_from_row(
        conn.execute(
            """
            SELECT sr.*, ws.event_id, ws.service_type, e.title AS event_title, e.start_date, e.start_time, e.location
            FROM sermons sr
            JOIN worship_services ws ON ws.id = sr.worship_service_id
            JOIN events e ON e.id = ws.event_id
            WHERE sr.id = ?
            """,
            (sermon_id,),
        ).fetchone()
    )
    if not row:
        raise ValueError("설교 일정을 찾을 수 없습니다.")
    if not can_manage_all(actor) and row["preacher_id"] != actor["id"]:
        raise PermissionError("본인 담당 설교 일정만 수정할 수 있습니다. (전체 설교 일정 수정은 관리자 권한 필요)")

    now = now_iso()
    old_preacher_id = row["preacher_id"]
    new_preacher_id = data.get("preacher_id", old_preacher_id)
    if new_preacher_id == "":
        new_preacher_id = None
    elif new_preacher_id is not None:
        new_preacher_id = int(new_preacher_id)

    prev_preacher_id = row["previous_preacher_id"]
    if new_preacher_id != old_preacher_id and old_preacher_id is not None:
        prev_preacher_id = old_preacher_id

    # Only the preacher themselves can modify private_notes
    private_notes = row["private_notes"]
    if "private_notes" in data and (actor["id"] == old_preacher_id or actor["id"] == new_preacher_id):
        private_notes = data["private_notes"]

    next_version = int(row["version"]) + 1
    conn.execute(
        """
        UPDATE sermons SET
            preacher_id=?, previous_preacher_id=?, scripture=?, sermon_title=?, series_name=?,
            material_submitted=?, status=?, change_reason=?, private_notes=?, version=?, updated_by=?, updated_at=?
        WHERE id=?
        """,
        (
            new_preacher_id,
            prev_preacher_id,
            data.get("scripture", row["scripture"]),
            data.get("sermon_title", row["sermon_title"]),
            data.get("series_name", row["series_name"]),
            1 if data.get("material_submitted", row["material_submitted"]) else 0,
            data.get("status", "변경" if new_preacher_id != old_preacher_id else row["status"]),
            data.get("change_reason", row["change_reason"]),
            private_notes,
            next_version,
            actor["id"],
            now,
            sermon_id,
        ),
    )

    # Sync worship_services flags if provided
    if "bulletin_reflected" in data or "ads_ready" in data:
        conn.execute(
            "UPDATE worship_services SET bulletin_reflected=COALESCE(?, bulletin_reflected), ads_ready=COALESCE(?, ads_ready), updated_by=?, updated_at=? WHERE id=?",
            (
                (1 if data["bulletin_reflected"] else 0) if "bulletin_reflected" in data else None,
                (1 if data["ads_ready"] else 0) if "ads_ready" in data else None,
                actor["id"],
                now,
                row["worship_service_id"],
            ),
        )

    # Single Source of Truth sync: update events.lead_user_id and ministry_assignments('설교')
    if new_preacher_id != old_preacher_id:
        conn.execute(
            "UPDATE events SET lead_user_id=?, status=CASE WHEN status='확정' THEN '변경' ELSE status END, updated_by=?, updated_at=? WHERE id=?",
            (new_preacher_id, actor["id"], now, row["event_id"]),
        )
        sermon_role = conn.execute("SELECT id FROM worship_roles WHERE name = '설교'").fetchone()
        if sermon_role:
            conn.execute(
                """
                INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, previous_assignee_id, status, notes, updated_by, updated_at)
                VALUES (?, ?, ?, ?, '확정', ?, ?, ?)
                ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                    previous_assignee_id = ministry_assignments.assignee_id,
                    assignee_id = excluded.assignee_id,
                    notes = excluded.notes,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (row["worship_service_id"], sermon_role["id"], new_preacher_id, old_preacher_id, data.get("change_reason", ""), actor["id"], now),
            )
        # Notify both previous and new preacher
        if old_preacher_id:
            create_notification(
                conn, old_preacher_id, "preacher_changed",
                f"설교 담당 변경 안내: {row['event_title']}",
                f"{row['start_date']} {row['event_title']} 설교 담당자가 변경되었습니다. ({data.get('change_reason', '사유 없음')})",
                "#sermons", dedupe_key=f"sermon-chg-old-{sermon_id}-v{next_version}",
            )
        if new_preacher_id:
            create_notification(
                conn, new_preacher_id, "preacher_assigned",
                f"설교 담당 배정 안내: {row['event_title']}",
                f"{row['start_date']} {row['event_title']} 설교자로 배정되었습니다.",
                "#sermons", dedupe_key=f"sermon-chg-new-{sermon_id}-v{next_version}",
            )

    after = dict_from_row(conn.execute("SELECT * FROM sermons WHERE id = ?", (sermon_id,)).fetchone())
    log_audit(conn, "sermon", sermon_id, "update", actor["id"], row, after, data.get("change_reason", "설교 일정 수정"), source)
    event_bus.publish("sermon_updated", {"sermon_id": sermon_id, "event_id": row["event_id"], "preacher_id": new_preacher_id})
    return after


def get_sermons_list(conn, user: Dict[str, Any], filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    filters = filters or {}
    rows = dicts_from_rows(
        conn.execute(
            """
            SELECT sr.*,
                   ws.event_id, ws.service_type, ws.bulletin_reflected, ws.ads_ready, ws.cuesheet_status,
                   e.event_code, e.title AS event_title, e.start_date, e.start_time, e.end_time, e.location, e.status AS event_status,
                   e.department_id, e.visibility, e.is_restricted,
                   pu.name AS preacher_name, pu.title AS preacher_title, pu.sort_order AS preacher_sort_order,
                   ppu.name AS previous_preacher_name,
                   mt.name AS ministry_type_name
            FROM sermons sr
            JOIN worship_services ws ON ws.id = sr.worship_service_id
            JOIN events e ON e.id = ws.event_id
            LEFT JOIN ministry_types mt ON mt.id = e.ministry_type_id
            LEFT JOIN users pu ON pu.id = sr.preacher_id
            LEFT JOIN users ppu ON ppu.id = sr.previous_preacher_id
            WHERE e.status != '취소'
            ORDER BY e.start_date ASC, COALESCE(e.start_time, '23:59') ASC
            """
        ).fetchall()
    )

    # Fetch role assignments per worship_service
    arows = dicts_from_rows(
        conn.execute(
            """
            SELECT ma.worship_service_id, wr.name AS role_name, u.name AS assignee_name, ma.assignee_id
            FROM ministry_assignments ma
            JOIN worship_roles wr ON wr.id = ma.worship_role_id
            LEFT JOIN users u ON u.id = ma.assignee_id
            """
        ).fetchall()
    )
    role_lookup: Dict[int, Dict[str, str]] = {}
    for a in arows:
        role_lookup.setdefault(a["worship_service_id"], {})[a["role_name"]] = a["assignee_name"] or "미정"

    items = []
    today_d = today_kst()
    for r in rows:
        if not sanitize_event_for_user(user, r):
            continue
        # Private sermon notes strictly hidden from everyone except the preacher themselves!
        if r["preacher_id"] != user["id"]:
            r["private_notes"] = ""
        r["weekday_kr"] = weekday_kr(parse_date(r["start_date"]))
        roles_here = role_lookup.get(r["worship_service_id"], {})
        r["leader_name"] = roles_here.get("예배 인도", "미정")
        r["prayer_name"] = roles_here.get("대표기도", "미정")
        r["broadcast_name"] = roles_here.get("방송", "미정")
        r["offering_name"] = roles_here.get("봉헌", "미정")
        r["days_remaining"] = (parse_date(r["start_date"]) - today_d).days

        if filters.get("month") and not r["start_date"].startswith(filters["month"]):
            continue
        if filters.get("preacher_id") and str(r.get("preacher_id") or "") != str(filters["preacher_id"]):
            continue
        if filters.get("service_type") and r["service_type"] != filters["service_type"]:
            continue
        if filters.get("only_unassigned") and r.get("preacher_id"):
            continue
        if filters.get("only_missing_material") and (r.get("sermon_title") and r.get("scripture")):
            continue
        items.append(r)

    # Annual counts by preacher and by service_type (ordered by pastor seniority sort_order!)
    by_preacher: Dict[str, Dict[str, Any]] = {}
    for it in items:
        pname = f"{it['preacher_name']} {it['preacher_title']}".strip() if it.get("preacher_name") else "미배정"
        sord = it.get("preacher_sort_order") if it.get("preacher_sort_order") is not None else 999
        rec = by_preacher.setdefault(pname, {"preacher": pname, "sort_order": sord, "total": 0, "by_type": {}})
        rec["total"] += 1
        rec["by_type"][it["service_type"]] = rec["by_type"].get(it["service_type"], 0) + 1

    my_next = next((it for it in items if it.get("preacher_id") == user["id"] and it["days_remaining"] >= 0), None)
    return {
        "sermons": items,
        "stats_by_preacher": sorted(by_preacher.values(), key=lambda x: (x["sort_order"], -x["total"])),
        "my_next_sermon": my_next,
    }


def get_dashboard_data(conn, user: Dict[str, Any]) -> Dict[str, Any]:
    """메인 대시보드 데이터 통합 집계 (단일 DB 실시간 조회)."""
    today_d = today_kst()
    today_iso = today_d.isoformat()
    mon, sun = week_bounds(today_d)
    next_30 = (today_d + timedelta(days=30)).isoformat()

    week_events = expand_events_for_range(conn, user, mon.isoformat(), sun.isoformat())
    today_events = [e for e in week_events if e["start_date"] <= today_iso <= e["end_date"] and e["status"] != "취소"]
    upcoming_events = expand_events_for_range(conn, user, today_iso, next_30)

    # My assigned items (includes lead, preacher, worship assignments, AND @콜아웃/공동담당 participants!)
    uid = user["id"]
    my_upcoming = []
    for e in upcoming_events:
        if e["status"] == "취소":
            continue
        assigned_roles = [a["role_name"] for a in e.get("assignments", []) if a.get("assignee_id") == uid]
        part_roles = [p["role_label"] for p in e.get("participants", []) if p.get("user_id") == uid]
        is_lead = e.get("lead_user_id") == uid
        is_preacher = e.get("preacher_id") == uid
        if is_lead or is_preacher or assigned_roles or part_roles:
            my_upcoming.append({
                "event_id": e["id"],
                "title": e["title"],
                "start_date": e["start_date"],
                "weekday_kr": e["weekday_kr"],
                "start_time": e.get("start_time"),
                "location": e.get("location"),
                "service_type": e.get("service_type"),
                "roles": list(dict.fromkeys((["설교"] if is_preacher else []) + assigned_roles + (["담당"] if is_lead and not is_preacher else []) + part_roles)),
                "days_left": (parse_date(e["start_date"]) - today_d).days,
            })

    my_mentions = dicts_from_rows(
        conn.execute(
            """
            SELECT m.*, u.name AS mentioned_by_name, u.title AS mentioned_by_title
            FROM mentions m
            LEFT JOIN users u ON u.id = m.mentioned_by
            WHERE m.mentioned_user_id = ?
            ORDER BY m.id DESC LIMIT 8
            """,
            (uid,),
        ).fetchall()
    )

    my_next_sermon = next((x for x in my_upcoming if "설교" in x["roles"]), None)
    my_next_broadcast = next((x for x in my_upcoming if "방송" in x["roles"]), None)
    my_next_prayer = next((x for x in my_upcoming if "대표기도" in x["roles"]), None)

    # This week's worship prep status
    worship_prep = []
    for e in week_events:
        if e.get("worship_service_id") and e["status"] != "취소":
            roles = {a["role_name"]: a.get("assignee_name") or "미정" for a in e.get("assignments", [])}
            worship_prep.append({
                "event_id": e["id"],
                "worship_service_id": e["worship_service_id"],
                "sermon_id": e.get("sermon_id"),
                "date": e["start_date"],
                "weekday_kr": e["weekday_kr"],
                "start_time": e.get("start_time"),
                "title": e["title"],
                "service_type": e.get("service_type"),
                "preacher": e.get("preacher_name") or "미정",
                "sermon_title_ready": bool(e.get("sermon_title") and e.get("scripture")),
                "leader": roles.get("예배 인도", "미정"),
                "prayer": roles.get("대표기도", "미정"),
                "broadcast": roles.get("방송", "미정"),
                "offering": roles.get("봉헌", "미정"),
                "ads_ready": bool(e.get("ads_ready")),
                "cuesheet_status": e.get("cuesheet_status", "작성 전"),
                "bulletin_reflected": bool(e.get("bulletin_reflected")),
            })

    # Announcements (filtered by permission + read state)
    ann_rows = dicts_from_rows(
        conn.execute(
            """
            SELECT a.*, u.name AS author_name, u.title AS author_title,
                   ar.read_at IS NOT NULL AS is_read,
                   e.title AS related_event_title, e.start_date AS related_event_date
            FROM announcements a
            JOIN users u ON u.id = a.author_id
            LEFT JOIN announcement_reads ar ON ar.announcement_id = a.id AND ar.user_id = ?
            LEFT JOIN events e ON e.id = a.related_event_id
            ORDER BY a.is_pinned DESC, a.updated_at DESC
            LIMIT 8
            """,
            (uid,),
        ).fetchall()
    )
    announcements = []
    for a in ann_rows:
        if a["visibility"] == "restricted" and not can_view_restricted(user, a["author_id"]):
            continue
        if user["role"] == "department_staff" and a["visibility"] == "department" and a["department_id"] != user.get("department_id"):
            continue
        announcements.append(a)

    # Attention items ("확인이 필요한 사항")
    attention: List[Dict[str, Any]] = []
    for e in upcoming_events:
        if e["status"] == "취소":
            continue
        if e["status"] == "확인 필요":
            attention.append({"type": "needs_confirm", "severity": "high", "label": "확인 필요 일정", "title": e["title"], "detail": f"{e['start_date']} 상태 확인 필요", "link": f"#calendar?event={e['id']}"})
        if not e.get("lead_user_id"):
            attention.append({"type": "missing_assignee", "severity": "high", "label": "담당자 미정", "title": e["title"], "detail": f"{e['start_date']} 담당 교역자 미배정", "link": f"#calendar?event={e['id']}"})
        if not e.get("location") or not e.get("location_confirmed"):
            attention.append({"type": "missing_location", "severity": "medium", "label": "장소 미확정", "title": e["title"], "detail": f"{e['start_date']} 장소 미정", "link": f"#calendar?event={e['id']}"})
        if not e.get("is_all_day") and not e.get("start_time"):
            attention.append({"type": "missing_time", "severity": "medium", "label": "시간 미확정", "title": e["title"], "detail": f"{e['start_date']} {e.get('relative_time_note') or '시작 시간 미정'}", "link": f"#calendar?event={e['id']}"})
        if e.get("sermon_id") and not e.get("sermon_title"):
            attention.append({"type": "missing_sermon", "severity": "medium", "label": "설교 제목/본문 미제출", "title": e["title"], "detail": f"{e['start_date']} ({e.get('preacher_name') or '설교자 미정'})", "link": "#sermons"})

    # Pending AI extraction reviews
    pending_ai = conn.execute(
        "SELECT id, created_at FROM ai_extraction_results WHERE review_status = '검토 대기' ORDER BY created_at DESC LIMIT 5"
    ).fetchall()
    for p in pending_ai:
        attention.append({"type": "ai_review", "severity": "high", "label": "AI 분석 검토 대기", "title": f"카카오톡 공지 분석안 #{p['id']}", "detail": "승인 후 일정 반영 대기 중", "link": "#assistant"})

    # Overdue tasks
    overdue_tasks = conn.execute(
        """
        SELECT t.id, t.title, t.due_date, u.name AS assignee_name
        FROM tasks t
        LEFT JOIN users u ON u.id = t.assignee_id
        WHERE t.status != '완료' AND t.due_date IS NOT NULL AND t.due_date < ?
        LIMIT 5
        """,
        (today_iso,),
    ).fetchall()
    for t in overdue_tasks:
        attention.append({"type": "overdue_task", "severity": "high", "label": "마감 기한 경과", "title": t["title"], "detail": f"마감일 {t['due_date']} ({t['assignee_name'] or '미정'})", "link": "#projects"})

    # My incomplete tasks & weekly report status
    my_tasks = dicts_from_rows(
        conn.execute(
            """
            SELECT t.*, p.title AS project_title
            FROM tasks t
            LEFT JOIN projects p ON p.id = t.project_id
            WHERE t.assignee_id = ? AND t.status != '완료'
            ORDER BY COALESCE(t.due_date, '9999-12-31') ASC
            LIMIT 8
            """,
            (uid,),
        ).fetchall()
    )
    my_report = dict_from_row(
        conn.execute(
            "SELECT id, status, report_week_start, report_week_end, updated_at FROM weekly_reports WHERE author_id = ? AND report_week_start = ? ORDER BY id DESC LIMIT 1",
            (uid, mon.isoformat()),
        ).fetchone()
    )

    # Recent documents (RBAC filtered)
    doc_rows = dicts_from_rows(
        conn.execute(
            """
            SELECT d.*, u.name AS author_name, dep.name AS department_name
            FROM documents d
            JOIN users u ON u.id = d.author_id
            LEFT JOIN departments dep ON dep.id = d.department_id
            ORDER BY d.updated_at DESC
            LIMIT 12
            """
        ).fetchall()
    )
    from app.auth import can_access_document
    recent_docs = [d for d in doc_rows if can_access_document(user, d)][:6]

    # Visitation count only (no restricted content!)
    visitation_total = conn.execute(
        "SELECT COALESCE(SUM(visitation_count), 0) AS cnt FROM weekly_reports WHERE report_week_start = ?",
        (mon.isoformat(),),
    ).fetchone()["cnt"]

    return {
        "today": today_iso,
        "weekday_kr": weekday_kr(today_d),
        "week_start": mon.isoformat(),
        "week_end": sun.isoformat(),
        "today_events": today_events,
        "week_events": week_events,
        "my_summary": {
            "next_sermon": my_next_sermon,
            "next_broadcast": my_next_broadcast,
            "next_prayer": my_next_prayer,
            "upcoming": my_upcoming[:10],
            "mentions": my_mentions,
            "tasks": my_tasks,
            "weekly_report": my_report,
        },
        "worship_prep": worship_prep,
        "announcements": announcements,
        "attention_items": attention[:15],
        "recent_documents": recent_docs,
        "visitation_count_this_week": visitation_total,
    }


def get_personal_ministry_data(conn, user: Dict[str, Any]) -> Dict[str, Any]:
    """개인별 나의 사역 페이지 (통합 DB에서 로그인 사용자 기준으로 실시간 조회)."""
    today_d = today_kst()
    mon, sun = week_bounds(today_d)
    month_start = today_d.replace(day=1).isoformat()
    month_end = (today_d + timedelta(days=35)).isoformat()

    all_my_events = expand_events_for_range(conn, user, month_start, month_end, {"user_id": user["id"]})
    today_iso = today_d.isoformat()

    today_list = [e for e in all_my_events if e["start_date"] <= today_iso <= e["end_date"]]
    week_list = [e for e in all_my_events if mon.isoformat() <= e["start_date"] <= sun.isoformat()]

    future = [e for e in all_my_events if e["start_date"] >= today_iso and e["status"] != "취소"]
    next_sermon = next((e for e in future if e.get("preacher_id") == user["id"]), None)
    next_dawn = next((e for e in future if e.get("service_type") == "새벽기도회" and (e.get("preacher_id") == user["id"] or any(a["assignee_id"] == user["id"] for a in e.get("assignments", [])))), None)
    next_kairos = next((e for e in future if e.get("service_type") == "카이로스 워십" and e.get("preacher_id") == user["id"]), None)
    broadcast_duties = [e for e in future if any(a["role_name"] == "방송" and a["assignee_id"] == user["id"] for a in e.get("assignments", []))]
    prayer_duties = [e for e in future if any(a["role_name"] == "대표기도" and a["assignee_id"] == user["id"] for a in e.get("assignments", []))]
    vacations = [e for e in all_my_events if e.get("ministry_type_name") in ("교역자 휴가", "교역자 출장")]

    my_education = dicts_from_rows(conn.execute("SELECT * FROM education_programs WHERE lead_user_id = ? ORDER BY start_date DESC", (user["id"],)).fetchall())
    my_projects = dicts_from_rows(conn.execute("SELECT * FROM projects WHERE lead_user_id = ? ORDER BY start_date DESC", (user["id"],)).fetchall())
    my_tasks = dicts_from_rows(conn.execute("SELECT t.*, p.title AS project_title FROM tasks t LEFT JOIN projects p ON p.id = t.project_id WHERE t.assignee_id = ? ORDER BY t.status ASC, COALESCE(t.due_date,'9999-12-31') ASC", (user["id"],)).fetchall())
    my_reports = dicts_from_rows(conn.execute("SELECT id, report_week_start, report_week_end, report_date, status, updated_at FROM weekly_reports WHERE author_id = ? ORDER BY report_week_start DESC LIMIT 6", (user["id"],)).fetchall())
    memo_row = conn.execute("SELECT content, updated_at FROM personal_memos WHERE user_id = ?", (user["id"],)).fetchone()
    workflows = dicts_from_rows(conn.execute("SELECT * FROM workflow_templates WHERE user_id = ? ORDER BY weekday ASC, due_time ASC", (user["id"],)).fetchall())
    recent_changes = dicts_from_rows(
        conn.execute(
            """
            SELECT al.*, u.name AS actor_name FROM audit_logs al
            LEFT JOIN users u ON u.id = al.actor_id
            WHERE al.entity_type IN ('event','sermon','ministry_assignment')
            ORDER BY al.id DESC LIMIT 10
            """
        ).fetchall()
    )

    return {
        "today_events": today_list,
        "week_events": week_list,
        "month_events": all_my_events,
        "next_sermon": next_sermon,
        "next_dawn": next_dawn,
        "next_kairos": next_kairos,
        "broadcast_duties": broadcast_duties,
        "prayer_duties": prayer_duties,
        "vacations": vacations,
        "education_programs": my_education,
        "projects": my_projects,
        "tasks": my_tasks,
        "reports": my_reports,
        "memo": dict_from_row(memo_row) or {"content": "", "updated_at": None},
        "workflow_templates": workflows,
        "recent_changes": recent_changes,
    }
