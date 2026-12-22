"""Section 28: 공동 행정실 서비스 (공동 업무시트·즐겨찾기, 차량/공간/비품 충돌방지 예약, 노코드 맞춤 신청서)."""
import json
import sqlite3
from typing import Any, Dict, List, Optional

from app.auth import can_manage_all, can_view_restricted
from app.config import now_iso, today_kst
from app.db import create_notification, dict_from_row, dicts_from_rows, event_bus, log_audit
from app.services.calendar_service import create_event


def seed_office_defaults(conn: sqlite3.Connection) -> None:
    """공동 행정실 기본 항목(기존 링크·교회 공간·샘플 신청서) 최초 1회 초기화.
    차량 대수는 임의로 확정하지 않고 [예시/테스트] 1건만 안내용으로 두며 관리자가 실제 차량으로 수정/추가."""
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM shared_resources").fetchone()["cnt"]
    if existing > 0:
        return
    now = now_iso()
    admin = conn.execute("SELECT id, department_id FROM users WHERE role = 'system_admin' ORDER BY id ASC LIMIT 1").fetchone()
    uid = admin["id"] if admin else None
    did = admin["department_id"] if admin else None

    resources = [
        ("차량사용신청 시트 (기존 Google Sheets)", "교회 공용 차량 예약 스프레드시트 원본 연결", "", "Google Sheets", 10, 1, "link"),
        ("교회 ipTIME NAS 자료실 (swsch)", "과거 예배·행정 원본 자료 보관소 (읽기/참고용, 개인 계정 로그인)", "http://swsch.ipdisk.co.kr", "NAS", 20, 1, "link"),
        ("교역자 공동 일정 · 설교·방송 시트", "기존 Google Workspace 공동 시트 바로가기", "", "Google Sheets", 30, 1, "link"),
        ("양육 과정 · 예배위원 명단", "Google Docs / Sheets 원본 바로가기", "", "Google Docs", 40, 0, "link"),
        ("교회 공용 행정 양식 폴더", "지출결의서·예산신청서·휴가원 등 공용 서식 Google Drive", "", "Google Drive", 50, 0, "link"),
    ]
    for title, desc, url, rtype, order, pinned, mode in resources:
        conn.execute(
            """
            INSERT INTO shared_resources(title, description, url, resource_type, department_id, owner_user_id, visibility, sort_order, is_home_pinned, is_active, integration_mode, created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'public_staff', ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (title, desc, url, rtype, did, uid, order, pinned, mode, uid, uid, now, now),
        )

    # Spaces matching actual church spaces mentioned so far (admin editable)
    spaces = [
        ("본당", "본관 대예배실", 500, "05:00~22:00", "음향·프로젝터·방송 송출 장비"),
        ("드림홀", "청년예배/카이로스 홀", 180, "06:00~22:00", "찬양 음향·스크린·조명"),
        ("당회실", "행정동 회의실", 20, "08:00~21:00", "회의 테이블·화이트보드"),
        ("교육관 301호", "교육관 3층", 30, "09:00~21:00", "TV·양육 교재장"),
        ("청년부실", "청년공동체 모임실", 25, "09:00~22:00", "소그룹 테이블·화이트보드"),
    ]
    for name, loc, cap, hrs, eq in spaces:
        conn.execute(
            "INSERT OR IGNORE INTO spaces(name, floor_location, capacity, available_hours, equipment_notes, is_active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (name, loc, cap, hrs, eq, now),
        )

    # Sample placeholder vehicle (explicitly marked [예시] — admin replaces with real church vehicles)
    conn.execute(
        """
        INSERT INTO vehicles(name, plate_number, capacity, vehicle_type, manager_user_id, is_available, approval_mode, notes, created_at, updated_at)
        VALUES ('[예시] 교회 스타리아 승합차', '미입력(관리자 수정)', 11, '승합차', ?, 1, 'instant', '실제 교회 차량 목록은 관리자 설정에서 수정·추가하세요.', ?, ?)
        """,
        (uid, now, now),
    )

    # Sample shared equipment
    for ename, qty, loc in [("무선 핸드마이크 세트", 4, "본당 방송실"), ("이동식 빔프로젝터", 2, "행정실 비품장"), ("접이식 테이블", 6, "교육관 창고")]:
        conn.execute(
            "INSERT INTO equipment_items(name, total_qty, storage_location, manager_user_id, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (ename, qty, loc, uid, now),
        )

    # Sample No-Code Custom Form (휴가·출장 / 지출결의 신청 예시)
    sample_fields = [
        {"key": "type", "label": "신청 구분", "type": "select", "required": True, "options": ["연차/휴가", "외부 출장", "세미나 참석"]},
        {"key": "start_date", "label": "시작일", "type": "date", "required": True},
        {"key": "end_date", "label": "종료일", "type": "date", "required": True},
        {"key": "substitute", "label": "대체 사역 담당자", "type": "user", "required": False},
        {"key": "note", "label": "업무 인수인계 메모 (사적 사유 불필요)", "type": "textarea", "required": False},
    ]
    conn.execute(
        """
        INSERT INTO custom_forms(title, description, category, requires_approval, visibility, is_active, is_home_pinned, fields_json, created_by, created_at, updated_at)
        VALUES ('교역자 휴가 · 출장 신청서', '관리자가 직접 항목을 수정하거나 새 신청서를 추가할 수 있는 맞춤형 신청서 예시입니다.', '교역자 행정', 1, 'public_staff', 1, 0, ?, ?, ?, ?)
        """,
        (json.dumps(sample_fields, ensure_ascii=False), uid, now, now),
    )


# ---------------------------------------------------------------------------
# 28-1 & 28-7. Shared Resources, Home Shortcuts & User Favorites
# ---------------------------------------------------------------------------

def get_shared_resources(conn, user: Dict[str, Any], include_inactive: bool = False) -> Dict[str, Any]:
    seed_office_defaults(conn)
    sql = """
        SELECT sr.*, d.name AS department_name, u.name AS owner_name,
               COALESCE(p.is_favorite, 0) AS is_favorite, p.last_opened_at
        FROM shared_resources sr
        LEFT JOIN departments d ON d.id = sr.department_id
        LEFT JOIN users u ON u.id = sr.owner_user_id
        LEFT JOIN user_resource_prefs p ON p.resource_id = sr.id AND p.user_id = ?
        WHERE 1=1
    """
    if not include_inactive:
        sql += " AND sr.is_active = 1"
    sql += " ORDER BY sr.sort_order ASC, sr.id ASC"
    rows = dicts_from_rows(conn.execute(sql, (user["id"],)).fetchall())

    visible = []
    for r in rows:
        vis = r["visibility"]
        if vis == "admin_only" and not can_manage_all(user):
            continue
        if vis == "restricted" and not can_view_restricted(user, r.get("owner_user_id")):
            continue
        if vis == "department" and not can_manage_all(user) and r.get("department_id") != user.get("department_id"):
            continue
        visible.append(r)

    recent = sorted([r for r in visible if r.get("last_opened_at")], key=lambda x: x["last_opened_at"], reverse=True)[:5]
    favorites = [r for r in visible if r.get("is_favorite")]
    home_pinned = [r for r in visible if r.get("is_home_pinned")]
    return {
        "resources": visible,
        "favorites": favorites,
        "recent": recent,
        "home_pinned": home_pinned,
    }


def upsert_shared_resource(conn, actor: Dict[str, Any], data: Dict[str, Any], resource_id: Optional[int] = None) -> Dict[str, Any]:
    if not can_manage_all(actor):
        raise PermissionError("공동 업무시트 및 메뉴 관리는 관리자 또는 총괄 교역자만 가능합니다.")
    now = now_iso()
    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("자료명을 입력해 주세요.")
    if resource_id:
        conn.execute(
            """
            UPDATE shared_resources SET
                title=?, description=?, url=?, resource_type=?, department_id=?, owner_user_id=?,
                visibility=?, sort_order=?, is_home_pinned=?, is_active=?, integration_mode=?, updated_by=?, updated_at=?
            WHERE id=?
            """,
            (
                title, data.get("description", ""), data.get("url", ""), data.get("resource_type", "Google Sheets"),
                data.get("department_id") or None, data.get("owner_user_id") or actor["id"],
                data.get("visibility", "public_staff"), int(data.get("sort_order") or 100),
                1 if data.get("is_home_pinned") else 0, 1 if data.get("is_active", 1) else 0,
                data.get("integration_mode", "link"), actor["id"], now, resource_id,
            ),
        )
        rid = resource_id
    else:
        cur = conn.execute(
            """
            INSERT INTO shared_resources(title, description, url, resource_type, department_id, owner_user_id, visibility, sort_order, is_home_pinned, is_active, integration_mode, created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (
                title, data.get("description", ""), data.get("url", ""), data.get("resource_type", "Google Sheets"),
                data.get("department_id") or None, data.get("owner_user_id") or actor["id"],
                data.get("visibility", "public_staff"), int(data.get("sort_order") or 100),
                1 if data.get("is_home_pinned") else 0, data.get("integration_mode", "link"),
                actor["id"], actor["id"], now, now,
            ),
        )
        rid = cur.lastrowid
    log_audit(conn, "shared_resource", rid, "upsert", actor["id"], None, {"title": title}, "공동 업무시트 관리")
    return dict_from_row(conn.execute("SELECT * FROM shared_resources WHERE id = ?", (rid,)).fetchone())


def toggle_resource_pref(conn, user: Dict[str, Any], resource_id: int, is_favorite: Optional[bool] = None, mark_opened: bool = False) -> Dict[str, Any]:
    existing = conn.execute("SELECT is_favorite, last_opened_at FROM user_resource_prefs WHERE user_id = ? AND resource_id = ?", (user["id"], resource_id)).fetchone()
    fav = (1 if is_favorite else 0) if is_favorite is not None else (existing["is_favorite"] if existing else 0)
    opened = now_iso() if mark_opened else (existing["last_opened_at"] if existing else None)
    conn.execute(
        """
        INSERT INTO user_resource_prefs(user_id, resource_id, is_favorite, last_opened_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id, resource_id) DO UPDATE SET is_favorite=excluded.is_favorite, last_opened_at=excluded.last_opened_at
        """,
        (user["id"], resource_id, fav, opened),
    )
    return {"resource_id": resource_id, "is_favorite": bool(fav), "last_opened_at": opened}


# ---------------------------------------------------------------------------
# 28-2. Vehicle Reservation (Strict Double-Booking & Maintenance Prevention)
# ---------------------------------------------------------------------------

def list_vehicles_and_bookings(conn, user: Dict[str, Any]) -> Dict[str, Any]:
    seed_office_defaults(conn)
    vehicles = dicts_from_rows(
        conn.execute(
            "SELECT v.*, u.name AS manager_name FROM vehicles v LEFT JOIN users u ON u.id = v.manager_user_id ORDER BY v.id ASC"
        ).fetchall()
    )
    bookings = dicts_from_rows(
        conn.execute(
            """
            SELECT vb.*, v.name AS vehicle_name, v.capacity AS vehicle_capacity,
                   u.name AS requester_name, u.title AS requester_title, d.name AS department_name
            FROM vehicle_bookings vb
            JOIN vehicles v ON v.id = vb.vehicle_id
            JOIN users u ON u.id = vb.requester_id
            LEFT JOIN departments d ON d.id = vb.department_id
            ORDER BY vb.start_datetime DESC
            LIMIT 300
            """
        ).fetchall()
    )
    return {"vehicles": vehicles, "bookings": bookings}


def create_vehicle(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    if not can_manage_all(actor):
        raise PermissionError("차량 등록·관리는 관리자 또는 총괄 교역자만 가능합니다.")
    now = now_iso()
    cur = conn.execute(
        """
        INSERT INTO vehicles(name, plate_number, capacity, vehicle_type, manager_user_id, is_available, maintenance_notes, maintenance_start, maintenance_end, approval_mode, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["name"].strip(), data.get("plate_number", ""), int(data.get("capacity") or 9),
            data.get("vehicle_type", "승합차"), data.get("manager_user_id") or actor["id"],
            1 if data.get("is_available", 1) else 0, data.get("maintenance_notes", ""),
            data.get("maintenance_start") or None, data.get("maintenance_end") or None,
            data.get("approval_mode", "instant"), data.get("notes", ""), now, now,
        ),
    )
    return dict_from_row(conn.execute("SELECT * FROM vehicles WHERE id = ?", (cur.lastrowid,)).fetchone())


def create_vehicle_booking(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """차량 사용 신청: DB 트랜잭션 수준 중복 예약 차단, 정비 기간 차단, 탑승 인원 초과 경고, 캘린더 자동 연동."""
    vid = int(data["vehicle_id"])
    start_dt = data["start_datetime"].replace("T", " ")[:16]
    end_dt = data["end_datetime"].replace("T", " ")[:16]
    if end_dt <= start_dt:
        raise ValueError("종료 일시는 시작 일시보다 늦어야 합니다.")

    # Acquire write lock immediately to prevent concurrent double-booking race
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")

    v = dict_from_row(conn.execute("SELECT * FROM vehicles WHERE id = ?", (vid,)).fetchone())
    if not v:
        raise ValueError("선택한 차량을 찾을 수 없습니다.")
    if not v["is_available"]:
        raise ValueError(f"'{v['name']}' 차량은 현재 사용 중지/정비 상태입니다.")
    if v.get("maintenance_start") and v.get("maintenance_end"):
        if start_dt[:10] <= v["maintenance_end"] and end_dt[:10] >= v["maintenance_start"]:
            raise ValueError(f"'{v['name']}' 차량은 해당 기간({v['maintenance_start']}~{v['maintenance_end']}) 정비 일정이 잡혀 있습니다.")

    # Strict overlap check against active bookings
    conflict = conn.execute(
        """
        SELECT vb.id, vb.start_datetime, vb.end_datetime, vb.purpose, u.name AS requester_name
        FROM vehicle_bookings vb JOIN users u ON u.id = vb.requester_id
        WHERE vb.vehicle_id = ? AND vb.approval_status IN ('확정','승인 대기')
          AND vb.start_datetime < ? AND vb.end_datetime > ?
        LIMIT 1
        """,
        (vid, end_dt, start_dt),
    ).fetchone()
    if conflict:
        raise RuntimeError(
            f"CONFLICT:동일 시간대에 '{v['name']}' 차량이 이미 예약되어 있습니다 "
            f"({conflict['start_datetime']}~{conflict['end_datetime']}, 신청자: {conflict['requester_name']}, 용도: {conflict['purpose']})."
        )

    pax = int(data.get("passenger_count") or 1)
    warnings = []
    if pax > int(v["capacity"]):
        warnings.append(f"탑승 인원({pax}명)이 차량 정원({v['capacity']}명)을 초과합니다. 안전을 위해 확인해 주세요.")

    approval_status = "승인 대기" if v.get("approval_mode") == "approval" else "확정"
    now = now_iso()

    # Optional unified calendar sync
    cal_ev_id = None
    if data.get("sync_calendar", True):
        ev_res = create_event(
            conn, actor,
            {
                "title": f"[차량] {v['name']} - {data['purpose']}",
                "ministry_type_name": "기타",
                "department_id": data.get("department_id") or actor.get("department_id"),
                "start_date": start_dt[:10], "end_date": end_dt[:10],
                "start_time": start_dt[11:16] if len(start_dt) >= 16 else None,
                "end_time": end_dt[11:16] if len(end_dt) >= 16 else None,
                "location": data.get("destination", ""), "location_confirmed": 1 if data.get("destination") else 0,
                "lead_user_id": actor["id"],
                "status": "확정" if approval_status == "확정" else "확인 필요",
                "preparation_notes": f"운전자: {data.get('driver_name') or actor['name']} · 탑승: {pax}명",
                "source_type": "vehicle_booking",
            },
            source="vehicle_booking",
        )
        cal_ev_id = ev_res["event"]["id"]

    cur = conn.execute(
        """
        INSERT INTO vehicle_bookings(
            vehicle_id, start_datetime, end_datetime, requester_id, driver_name, department_id,
            purpose, destination, passenger_count, related_event_id, calendar_event_id,
            approval_status, notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            vid, start_dt, end_dt, actor["id"], (data.get("driver_name") or actor["name"]).strip(),
            data.get("department_id") or actor.get("department_id"), data["purpose"].strip(),
            data.get("destination", ""), pax, data.get("related_event_id") or None, cal_ev_id,
            approval_status, data.get("notes", ""), now, now,
        ),
    )
    bid = cur.lastrowid
    log_audit(conn, "vehicle_booking", bid, "create", actor["id"], None, {"vehicle": v["name"], "start": start_dt, "end": end_dt}, "차량 사용 신청")
    event_bus.publish("office_updated", {"type": "vehicle_booking", "id": bid})
    return {"booking": dict_from_row(conn.execute("SELECT * FROM vehicle_bookings WHERE id = ?", (bid,)).fetchone()), "warnings": warnings}


def update_vehicle_booking(conn, actor: Dict[str, Any], booking_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    b = dict_from_row(conn.execute("SELECT * FROM vehicle_bookings WHERE id = ?", (booking_id,)).fetchone())
    if not b:
        raise ValueError("차량 예약 내역을 찾을 수 없습니다.")
    if b["requester_id"] != actor["id"] and not can_manage_all(actor):
        raise PermissionError("본인 신청 내역 또는 관리자만 변경할 수 있습니다.")
    now = now_iso()
    new_status = data.get("approval_status", b["approval_status"])
    is_returned = 1 if data.get("is_returned", b["is_returned"]) else 0
    returned_at = now if (is_returned and not b["is_returned"]) else b["returned_at"]
    conn.execute(
        "UPDATE vehicle_bookings SET approval_status=?, is_returned=?, returned_at=?, notes=?, updated_at=? WHERE id=?",
        (new_status, is_returned, returned_at, data.get("notes", b["notes"]), now, booking_id),
    )
    if new_status == "취소" and b.get("calendar_event_id"):
        conn.execute("UPDATE events SET status='취소', cancel_reason='차량 예약 취소', updated_at=? WHERE id=?", (now, b["calendar_event_id"]))
    log_audit(conn, "vehicle_booking", booking_id, "update", actor["id"], {"status": b["approval_status"], "returned": b["is_returned"]}, {"status": new_status, "returned": is_returned}, "차량 예약 상태 변경")
    return dict_from_row(conn.execute("SELECT * FROM vehicle_bookings WHERE id = ?", (booking_id,)).fetchone())


# ---------------------------------------------------------------------------
# 28-3. Space Booking (Cross-checks BOTH space_bookings AND worship/education events!)
# ---------------------------------------------------------------------------

def list_spaces_and_bookings(conn) -> Dict[str, Any]:
    seed_office_defaults(conn)
    spaces = dicts_from_rows(conn.execute("SELECT * FROM spaces WHERE is_active = 1 ORDER BY id ASC").fetchall())
    bookings = dicts_from_rows(
        conn.execute(
            """
            SELECT sb.*, s.name AS space_name, s.floor_location, u.name AS requester_name, d.name AS department_name
            FROM space_bookings sb
            JOIN spaces s ON s.id = sb.space_id
            JOIN users u ON u.id = sb.requester_id
            LEFT JOIN departments d ON d.id = sb.department_id
            ORDER BY sb.booking_date DESC, sb.start_time ASC LIMIT 80
            """
        ).fetchall()
    )
    return {"spaces": spaces, "bookings": bookings}


def create_space_booking(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    sid = int(data["space_id"])
    bdate = data["booking_date"]
    stime = data["start_time"]
    etime = data["end_time"]
    if etime <= stime:
        raise ValueError("종료 시각은 시작 시각보다 늦어야 합니다.")

    space = dict_from_row(conn.execute("SELECT * FROM spaces WHERE id = ?", (sid,)).fetchone())
    if not space:
        raise ValueError("공간을 찾을 수 없습니다.")

    # 1. Check direct space_bookings overlap
    sb_conflict = conn.execute(
        """
        SELECT sb.id, sb.start_time, sb.end_time, sb.purpose, u.name AS requester_name
        FROM space_bookings sb JOIN users u ON u.id = sb.requester_id
        WHERE sb.space_id = ? AND sb.booking_date = ? AND sb.approval_status IN ('확정','승인 대기')
          AND sb.start_time < ? AND sb.end_time > ?
        LIMIT 1
        """,
        (sid, bdate, etime, stime),
    ).fetchone()
    if sb_conflict:
        raise RuntimeError(f"CONFLICT:'{space['name']}' 공간이 동일 시간({sb_conflict['start_time']}~{sb_conflict['end_time']})에 '{sb_conflict['purpose']}'({sb_conflict['requester_name']})로 이미 예약되어 있습니다.")

    # 2. Cross-check against existing Worship/Education/Ministry events in unified `events` table!
    ev_conflict = conn.execute(
        """
        SELECT id, title, start_time, end_time FROM events
        WHERE status != '취소' AND start_date <= ? AND end_date >= ?
          AND location = ? AND start_time IS NOT NULL
          AND start_time < ? AND COALESCE(end_time, '23:59') > ?
        LIMIT 1
        """,
        (bdate, bdate, space["name"], etime, stime),
    ).fetchone()
    if ev_conflict:
        raise RuntimeError(f"CONFLICT:'{space['name']}' 공간에 동일 시간대 교회 공식 일정('{ev_conflict['title']}', {ev_conflict['start_time']}~{ev_conflict['end_time'] or ''})이 이미 예정되어 있습니다.")

    now = now_iso()
    cur = conn.execute(
        """
        INSERT INTO space_bookings(space_id, booking_date, start_time, end_time, requester_id, department_id, purpose, is_recurring, approval_status, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '확정', ?, ?, ?)
        """,
        (sid, bdate, stime, etime, actor["id"], data.get("department_id") or actor.get("department_id"), data["purpose"].strip(), 1 if data.get("is_recurring") else 0, data.get("notes", ""), now, now),
    )
    bid = cur.lastrowid
    log_audit(conn, "space_booking", bid, "create", actor["id"], None, {"space": space["name"], "date": bdate, "time": f"{stime}~{etime}"}, "공간 사용 신청")
    event_bus.publish("office_updated", {"type": "space_booking", "id": bid})
    return dict_from_row(conn.execute("SELECT * FROM space_bookings WHERE id = ?", (bid,)).fetchone())


# ---------------------------------------------------------------------------
# 28-4. Equipment Loans (Quantity-based overlap guard)
# ---------------------------------------------------------------------------

def list_equipment_and_loans(conn) -> Dict[str, Any]:
    seed_office_defaults(conn)
    items = dicts_from_rows(conn.execute("SELECT e.*, u.name AS manager_name FROM equipment_items e LEFT JOIN users u ON u.id = e.manager_user_id WHERE e.is_active = 1 ORDER BY e.id ASC").fetchall())
    today = today_kst().isoformat()
    for it in items:
        used = conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS q FROM equipment_loans WHERE equipment_id = ? AND status IN ('신청','대여 중') AND start_date <= ? AND end_date >= ?",
            (it["id"], today, today),
        ).fetchone()["q"]
        it["available_today"] = max(0, int(it["total_qty"]) - int(used))
    loans = dicts_from_rows(
        conn.execute(
            """
            SELECT el.*, e.name AS equipment_name, u.name AS requester_name
            FROM equipment_loans el JOIN equipment_items e ON e.id = el.equipment_id JOIN users u ON u.id = el.requester_id
            ORDER BY el.start_date DESC LIMIT 80
            """
        ).fetchall()
    )
    return {"equipment": items, "loans": loans}


def create_equipment_loan(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    eid = int(data["equipment_id"])
    qty = max(1, int(data.get("quantity") or 1))
    sdate = data["start_date"]
    edate = data.get("end_date") or sdate
    item = dict_from_row(conn.execute("SELECT * FROM equipment_items WHERE id = ?", (eid,)).fetchone())
    if not item:
        raise ValueError("비품을 찾을 수 없습니다.")
    used = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS q FROM equipment_loans WHERE equipment_id = ? AND status IN ('신청','대여 중') AND start_date <= ? AND end_date >= ?",
        (eid, edate, sdate),
    ).fetchone()["q"]
    remaining = int(item["total_qty"]) - int(used)
    if qty > remaining:
        raise RuntimeError(f"CONFLICT:'{item['name']}' 잔여 수량이 부족합니다 (요청 {qty}개 / 해당 기간 가용 {remaining}개).")
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO equipment_loans(equipment_id, requester_id, quantity, start_date, end_date, purpose, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, '대여 중', ?, ?)",
        (eid, actor["id"], qty, sdate, edate, data["purpose"].strip(), now, now),
    )
    lid = cur.lastrowid
    log_audit(conn, "equipment_loan", lid, "create", actor["id"], None, {"item": item["name"], "qty": qty}, "비품 대여 신청")
    return dict_from_row(conn.execute("SELECT * FROM equipment_loans WHERE id = ?", (lid,)).fetchone())


# ---------------------------------------------------------------------------
# 28-6. No-Code Custom Forms Builder & Submissions
# ---------------------------------------------------------------------------

def list_custom_forms(conn, user: Dict[str, Any]) -> Dict[str, Any]:
    seed_office_defaults(conn)
    forms = dicts_from_rows(conn.execute("SELECT * FROM custom_forms WHERE is_active = 1 ORDER BY id ASC").fetchall())
    for f in forms:
        f["fields"] = json.loads(f.get("fields_json") or "[]")
    subs = dicts_from_rows(
        conn.execute(
            """
            SELECT s.*, cf.title AS form_title, u.name AS submitter_name, u.title AS submitter_title
            FROM custom_form_submissions s
            JOIN custom_forms cf ON cf.id = s.form_id
            JOIN users u ON u.id = s.submitter_id
            ORDER BY s.id DESC LIMIT 60
            """
        ).fetchall()
    )
    for s in subs:
        s["answers"] = json.loads(s.get("answers_json") or "{}")
    return {"forms": forms, "submissions": subs}


def create_custom_form(conn, actor: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    if not can_manage_all(actor):
        raise PermissionError("맞춤 신청서 생성은 관리자 또는 총괄 교역자만 가능합니다.")
    now = now_iso()
    fields = data.get("fields") or []
    if not data.get("title") or not fields:
        raise ValueError("신청서 제목과 최소 1개 이상의 입력 항목이 필요합니다.")
    cur = conn.execute(
        """
        INSERT INTO custom_forms(title, description, category, requires_approval, visibility, is_active, is_home_pinned, fields_json, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
        """,
        (
            data["title"].strip(), data.get("description", ""), data.get("category", "행정 신청"),
            1 if data.get("requires_approval", 1) else 0, data.get("visibility", "public_staff"),
            1 if data.get("is_home_pinned") else 0, json.dumps(fields, ensure_ascii=False),
            actor["id"], now, now,
        ),
    )
    fid = cur.lastrowid
    log_audit(conn, "custom_form", fid, "create", actor["id"], None, {"title": data["title"]}, "노코드 맞춤 신청서 생성")
    row = dict_from_row(conn.execute("SELECT * FROM custom_forms WHERE id = ?", (fid,)).fetchone())
    row["fields"] = fields
    return row


def submit_custom_form(conn, actor: Dict[str, Any], form_id: int, answers: Dict[str, Any]) -> Dict[str, Any]:
    f = dict_from_row(conn.execute("SELECT * FROM custom_forms WHERE id = ? AND is_active = 1", (form_id,)).fetchone())
    if not f:
        raise ValueError("신청서를 찾을 수 없습니다.")
    status = "승인 대기" if f["requires_approval"] else "접수"
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO custom_form_submissions(form_id, submitter_id, answers_json, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (form_id, actor["id"], json.dumps(answers, ensure_ascii=False), status, now, now),
    )
    sid = cur.lastrowid
    log_audit(conn, "custom_form_submission", sid, "submit", actor["id"], None, {"form": f["title"], "status": status}, "맞춤 신청서 제출")
    return dict_from_row(conn.execute("SELECT * FROM custom_form_submissions WHERE id = ?", (sid,)).fetchone())
