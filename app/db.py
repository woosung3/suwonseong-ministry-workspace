"""데이터베이스 연결, 마이그레이션, 실시간 SSE 이벤트 버스, 백업/복구 및 테스트 시드 데이터."""
import json
import os
import queue
import shutil
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import BACKUP_DIR, DATABASE_PATH, MIGRATIONS_DIR, now_iso, today_kst, week_bounds


class EventBus:
    """여러 브라우저/교역자 간 실시간 데이터 변경 브로드캐스트 (SSE)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        msg = json.dumps(
            {"type": event_type, "payload": payload, "timestamp": now_iso()},
            ensure_ascii=False,
        )
        with self._lock:
            dead = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)


event_bus = EventBus()


def get_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or DATABASE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    return conn


def dict_from_row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return dict(row)


def dicts_from_rows(rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


def run_migrations(db_path: Optional[Path] = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {
            r["version"] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        for f in sql_files:
            ver = f.name
            if ver in applied:
                continue
            sql_text = f.read_text(encoding="utf-8")
            conn.executescript(sql_text)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (ver, now_iso()),
            )
            conn.commit()
    finally:
        conn.close()


def log_audit(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: Any,
    action: str,
    actor_id: Optional[int],
    before: Any = None,
    after: Any = None,
    reason: str = "",
    source: str = "web",
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs(entity_type, entity_id, action, before_json, after_json, reason, source, actor_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            str(entity_id),
            action,
            json.dumps(before, ensure_ascii=False) if before is not None else None,
            json.dumps(after, ensure_ascii=False) if after is not None else None,
            reason,
            source,
            actor_id,
            now_iso(),
        ),
    )


def create_notification(
    conn: sqlite3.Connection,
    user_id: int,
    notif_type: str,
    title: str,
    body: str,
    link_hash: str = "#dashboard",
    dedupe_key: Optional[str] = None,
) -> None:
    if dedupe_key:
        existing = conn.execute(
            "SELECT id FROM notifications WHERE dedupe_key = ?", (dedupe_key,)
        ).fetchone()
        if existing:
            return
    conn.execute(
        """
        INSERT INTO notifications(user_id, notif_type, title, body, link_hash, dedupe_key, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, notif_type, title, body, link_hash, dedupe_key, now_iso()),
    )


def create_backup(db_path: Optional[Path] = None, backup_dir: Optional[Path] = None, label: str = "manual") -> Dict[str, Any]:
    src = db_path or DATABASE_PATH
    bdir = backup_dir or BACKUP_DIR
    bdir.mkdir(parents=True, exist_ok=True)
    ts = now_iso().replace(":", "-").replace("+", "_")
    safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_"))[:24] or "manual"
    filename = f"ministry_backup_{ts}_{safe_label}.db"
    dest = bdir / filename

    src_conn = get_db(src)
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    size_bytes = dest.stat().st_size
    return {
        "filename": filename,
        "path": str(dest),
        "size_bytes": size_bytes,
        "created_at": now_iso(),
    }


def list_backups(backup_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    bdir = backup_dir or BACKUP_DIR
    if not bdir.exists():
        return []
    items = []
    for p in sorted(bdir.glob("*.db"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append(
            {
                "filename": p.name,
                "size_bytes": st.st_size,
                "modified_at": st.st_mtime,
            }
        )
    return items


def restore_backup(filename: str, db_path: Optional[Path] = None, backup_dir: Optional[Path] = None) -> Dict[str, Any]:
    bdir = backup_dir or BACKUP_DIR
    target_db = db_path or DATABASE_PATH
    safe_name = os.path.basename(filename)
    backup_file = bdir / safe_name
    if not backup_file.exists():
        raise FileNotFoundError(f"백업 파일을 찾을 수 없습니다: {safe_name}")

    # Verify backup SQLite integrity before restoring
    check_conn = sqlite3.connect(str(backup_file))
    try:
        res = check_conn.execute("PRAGMA integrity_check;").fetchone()
        if not res or res[0] != "ok":
            raise ValueError("백업 파일 무결성 검사에 실패했습니다.")
    finally:
        check_conn.close()

    # Safety pre-restore snapshot
    safety = create_backup(target_db, bdir, label="pre_restore")

    # Restore via SQLite online backup API (safe under WAL)
    src_conn = sqlite3.connect(str(backup_file))
    dst_conn = sqlite3.connect(str(target_db))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    event_bus.publish("system_restored", {"restored_from": safe_name})
    return {
        "restored_from": safe_name,
        "safety_backup": safety["filename"],
        "restored_at": now_iso(),
    }


def sync_mentions(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int,
    text_blob: str,
    actor_id: Optional[int],
    title_hint: str = "",
    link_hash: str = "#dashboard",
    is_restricted: bool = False,
) -> List[Dict[str, Any]]:
    """본문 내 '@이름' 콜아웃(@멘션)을 추출하여 mentions 테이블 저장, 일정 관련자 연결 및 알림 발송."""
    import re
    if not text_blob:
        return []
    users = dicts_from_rows(
        conn.execute("SELECT id, name, title, role, can_view_restricted FROM users WHERE is_active = 1").fetchall()
    )
    found: List[Dict[str, Any]] = []
    now = now_iso()
    # Match @이름 (2~4 Korean chars or exact active user name)
    for u in users:
        pattern = r"@" + re.escape(u["name"]) + r"(?:\s*(?:목사|부목사|담임목사|전도사|팀장|님))?"
        if re.search(pattern, text_blob):
            # Restricted records must NOT notify or grant visibility to unauthorized users!
            if is_restricted and not u.get("can_view_restricted") and u["id"] != actor_id:
                continue
            found.append(u)
            conn.execute(
                """
                INSERT INTO mentions(entity_type, entity_id, mentioned_user_id, mentioned_by, snippet, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_type, entity_id, mentioned_user_id) DO UPDATE SET
                    snippet=excluded.snippet, mentioned_by=excluded.mentioned_by, created_at=excluded.created_at
                """,
                (entity_type, entity_id, u["id"], actor_id, text_blob.strip()[:120], now),
            )
            if entity_type == "event":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO event_participants(event_id, user_id, role_label, rsvp_status, updated_at)
                    VALUES (?, ?, '@호출 관련자', '응답 대기', ?)
                    """,
                    (entity_id, u["id"], now),
                )
            if actor_id and u["id"] != actor_id:
                actor_row = conn.execute("SELECT name, title FROM users WHERE id = ?", (actor_id,)).fetchone()
                actor_label = f"{actor_row['name']} {actor_row['title']}" if actor_row else "교역자"
                create_notification(
                    conn,
                    u["id"],
                    "mention_callout",
                    f"@호출: {title_hint or entity_type}",
                    f"{actor_label}님이 회원님을 @콜아웃했습니다: {text_blob.strip()[:90]}",
                    link_hash,
                    dedupe_key=f"mention-{entity_type}-{entity_id}-{u['id']}-{now[:16]}",
                )
    return found


def seed_initial_data(db_path: Optional[Path] = None, include_demo: bool = True) -> None:
    """기본 마스터 데이터(부서·사역유형·예배역할·설정) 및 명확히 구분된 테스트 더미 데이터 초기화."""
    from app.auth import hash_password

    conn = get_db(db_path)
    try:
        existing_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if existing_users > 0:
            return

        now = now_iso()

        # 1. Departments (수원성교회 청년공동체 + 전체 사역 부서)
        depts = [
            ("ADMIN", "예배·전체행정팀", "교회 전체 예배 및 청년공동체 행정 총괄"),
            ("YOUTH", "청년공동체(통합)", "수원성 청년공동체 전체 (드림·비전·미션)"),
            ("DREAM", "드림공동체 (20-25세)", "청년 1부 드림공동체 (20-25세)"),
            ("VISION", "비전공동체 (26-30세)", "청년 2부 비전공동체 (26-30세)"),
            ("MISSION", "미션공동체 (31세 이상)", "청년 3부 미션공동체 (31세 이상)"),
            ("FINANCE", "재정부", "청년공동체 헌금 및 재정 관리"),
            ("NEWCOMER", "새가족부", "새가족 등록, 주차별 교육 및 수료"),
            ("ADULT", "장년교구", "장년 교구 심방, 구역 및 양육"),
            ("EDU", "교육부", "다음세대 교육 사역"),
            ("MEDIA", "방송·미디어팀", "예배 음향, 영상, 자막, 송출 지원"),
        ]
        for code, name, desc in depts:
            conn.execute(
                "INSERT INTO departments(code, name, description, created_at) VALUES (?, ?, ?, ?)",
                (code, name, desc, now),
            )
        dept_map = {
            r["code"]: r["id"]
            for r in conn.execute("SELECT id, code FROM departments").fetchall()
        }

        # 2. Ministry Types (Section 5)
        mtypes = [
            ("주일예배", "#1E3A5F", 1, 10),
            ("새벽기도회", "#2B547E", 1, 20),
            ("수요예배", "#1F5E4B", 1, 30),
            ("목요예배", "#2E6F5E", 1, 40),
            ("카이로스 워십", "#0F4C5C", 1, 50),
            ("특별예배", "#5F2D59", 1, 60),
            ("특별새벽기도회", "#3D405B", 1, 70),
            ("월삭기도회", "#3A5A40", 1, 80),
            ("교역자회의", "#4A5568", 0, 90),
            ("부서회의", "#5A6B7C", 0, 100),
            ("양육 과정", "#2A6F4E", 0, 110),
            ("수련회", "#8C4A27", 0, 120),
            ("비전트립", "#9A5B13", 0, 130),
            ("교육 및 세미나", "#3D6A8A", 0, 140),
            ("심방 일정", "#7C3E4A", 0, 150),
            ("교역자 회식", "#B4652A", 0, 160),
            ("교역자 휴가", "#6B7280", 0, 170),
            ("교역자 출장", "#64748B", 0, 180),
            ("경조사", "#475569", 0, 190),
            ("행정업무 마감", "#9B2C2C", 0, 200),
            ("기타", "#718096", 0, 210),
        ]
        for name, color, is_w, order in mtypes:
            conn.execute(
                "INSERT INTO ministry_types(name, color, is_worship, sort_order) VALUES (?, ?, ?, ?)",
                (name, color, is_w, order),
            )
        mtype_map = {
            r["name"]: r["id"]
            for r in conn.execute("SELECT id, name FROM ministry_types").fetchall()
        }

        # 3. Worship Roles (Section 7)
        roles = [
            ("예배 인도", "진행", 1, 10),
            ("설교", "말씀", 1, 20),
            ("예배로 초청", "진행", 0, 30),
            ("대표기도", "기도", 1, 40),
            ("봉헌", "예배지원", 1, 50),
            ("봉헌기도", "기도", 1, 60),
            ("성경봉독", "말씀", 0, 70),
            ("인사 및 광고", "진행", 0, 80),
            ("방송", "방송", 1, 90),
            ("방송 마무리", "방송", 1, 100),
            ("찬양", "찬양", 0, 110),
            ("축도", "진행", 0, 120),
            ("기타 예배 지원", "예배지원", 0, 130),
        ]
        for name, cat, rot, order in roles:
            conn.execute(
                "INSERT INTO worship_roles(name, category, is_rotatable, sort_order) VALUES (?, ?, ?, ?)",
                (name, cat, rot, order),
            )
        role_map = {
            r["name"]: r["id"]
            for r in conn.execute("SELECT id, name FROM worship_roles").fetchall()
        }

        # 4. System Settings
        default_settings = {
            "ai_config": {
                "provider": os.environ.get("AI_PROVIDER", "local"),
                "model": os.environ.get("AI_MODEL", "korean-ministry-rules-v1"),
                "mask_pii_before_api": True,
                "retention_days": 90,
            },
            "notification_rules": {
                "sermon_days_before": [7, 3, 1],
                "broadcast_days_before": [1],
                "prayer_days_before": [1],
                "report_deadline_weekday": 2,
                "report_deadline_time": "08:30",
                "notify_on_schedule_change": True,
                "notify_on_assignee_change": True,
                "external_messaging_enabled": False,
            },
            "google_integration": {
                "oauth_configured": bool(os.environ.get("GOOGLE_CLIENT_ID")),
                "drive_sync_enabled": False,
                "calendar_sync_enabled": False,
                "drive_root_folder_id": os.environ.get("GOOGLE_DRIVE_ROOT_FOLDER_ID", ""),
                "calendar_id": os.environ.get("GOOGLE_CALENDAR_ID", ""),
                "status_note": "교회 Google Workspace OAuth 클라이언트 키를 .env에 등록한 뒤 활성화할 수 있습니다.",
            },
            "church_profile": {
                "church_name": "수원성교회",
                "denomination": "대한예수교장로회(통합)",
                "workspace_name": "수원성교회 청년공동체",
                "youth_motto_2027": "Ubuntu, 우리가 답이다 (엡 2:21–22)",
                "regular_worship": {
                    "youth_sunday": {"time": "13:30", "location": "본당 (4부 예배)"},
                    "kairos_worship": {"weekday": "목요일", "time": "20:00", "location": "드림홀"},
                    "dawn_prayer": {"time": "05:00", "location": "본당"},
                },
                "newcomer_ad_mode": "regular",  # regular | vacation
                "timezone": "Asia/Seoul",
                "demo_mode_banner": include_demo,
            },
            "shared_workspace_links": [
                {"title": "차량사용신청 시트", "category": "Google Sheets", "url": "", "note": "기존 Google Sheets URL 연결 (중복 생성 금지)"},
                {"title": "교역자 공동 일정", "category": "Google Calendar", "url": "", "note": "Google Calendar 연동 예정"},
                {"title": "설교 · 방송 담당 일정표", "category": "Google Sheets", "url": "", "note": "원본 시트 링크 등록"},
                {"title": "양육 과정 · 예배위원 명단", "category": "Google Docs", "url": "", "note": "원본 문서 링크 등록"},
                {"title": "ipTIME NAS 예배자료 아카이브", "category": "NAS (읽기전용)", "url": "", "note": "Z:\\HDD1\\1. 예배 (원본 수정/삭제 금지)"},
                {"title": "ipTIME NAS 행정자료 아카이브", "category": "NAS (읽기전용)", "url": "", "note": "Z:\\HDD1\\2. 행정 (원본 수정/삭제 금지)"},
            ],
        }
        for k, v in default_settings.items():
            conn.execute(
                "INSERT INTO system_settings(key, value_json, updated_at) VALUES (?, ?, ?)",
                (k, json.dumps(v, ensure_ascii=False), now),
            )

        if not include_demo:
            conn.commit()
            return

        # 5. Demo Users (6 Pastors + 1 Dept Staff, clearly marked test credentials)
        # Note: Even system_admin can have can_view_restricted=0 or 1 separately per Section 3!
        demo_pw = hash_password("suwon2026!")
        users_seed = [
            # email, name, title, role, dept, can_view_restricted
            ("woosung@suwonseong.test", "이우성", "목사", "system_admin", "YOUTH", 1),
            ("senior@suwonseong.test", "김은혜", "담임목사", "lead_pastor", "ADMIN", 1),
            ("pastor.park@suwonseong.test", "박진수", "부목사", "pastor", "ADULT", 0),
            ("pastor.choi@suwonseong.test", "최민호", "부목사", "pastor", "ADULT", 0),
            ("pastor.jung@suwonseong.test", "정다은", "전도사", "pastor", "EDU", 0),
            ("pastor.han@suwonseong.test", "한승우", "부목사", "pastor", "ADMIN", 0),
            ("staff.media@suwonseong.test", "오지훈", "방송팀장", "department_staff", "MEDIA", 0),
        ]
        for email, name, title, role, dcode, can_res in users_seed:
            conn.execute(
                """
                INSERT INTO users(email, name, title, role, department_id, password_hash, is_active, can_view_restricted, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (email, name, title, role, dept_map[dcode], demo_pw, can_res, now, now),
            )
        umap = {
            r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM users").fetchall()
        }

        # 6. Anchor demo dates relative to current week (Monday..Sunday)
        mon, sun = week_bounds(today_kst())
        tue = mon + timedelta(days=1)
        wed = mon + timedelta(days=2)
        thu = mon + timedelta(days=3)
        fri = mon + timedelta(days=4)
        sat = mon + timedelta(days=5)
        next_mon = mon + timedelta(days=7)
        next_wed = wed + timedelta(days=7)
        next_thu = thu + timedelta(days=7)
        next_sun = sun + timedelta(days=7)
        last_mon = mon - timedelta(days=7)
        last_sun = sun - timedelta(days=7)

        def add_event(
            code, title, mtype_name, dcode, sdate, edate, stime, etime,
            loc, lead_name, status="확정", visibility="public_staff", is_restricted=0,
            prep="", is_all_day=0, rel_note="", loc_confirmed=1, project_id=None, dinner_meta=None
        ):
            cur = conn.execute(
                """
                INSERT INTO events(
                    event_code, title, ministry_type_id, department_id, start_date, end_date,
                    start_time, end_time, is_all_day, relative_time_note, location, location_confirmed,
                    lead_user_id, status, visibility, is_restricted, preparation_notes,
                    dinner_meta_json, project_id, created_by, updated_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code, title, mtype_map[mtype_name], dept_map[dcode],
                    sdate.isoformat(), edate.isoformat(), stime, etime, is_all_day, rel_note,
                    loc, loc_confirmed, umap[lead_name] if lead_name else None,
                    status, visibility, is_restricted, prep,
                    json.dumps(dinner_meta or {}, ensure_ascii=False),
                    project_id, umap["이우성"], umap["이우성"], now, now,
                ),
            )
            return cur.lastrowid

        def add_worship(
            event_id, service_type, preacher_name, scripture, sermon_title, series,
            leader_name, prayer_name, broadcast_name, offering_name=None,
            material_submitted=1, bulletin=1, ads=1, cuesheet_status="작성 중",
            sermon_status="확정"
        ):
            cur = conn.execute(
                """
                INSERT INTO worship_services(event_id, service_type, bulletin_reflected, ads_ready, cuesheet_status, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, service_type, bulletin, ads, cuesheet_status, umap["이우성"], now),
            )
            ws_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO sermons(worship_service_id, preacher_id, scripture, sermon_title, series_name, material_submitted, status, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ws_id, umap[preacher_name] if preacher_name else None,
                    scripture, sermon_title, series, material_submitted, sermon_status, umap["이우성"], now
                ),
            )
            assigns = [
                ("예배 인도", leader_name),
                ("설교", preacher_name),
                ("대표기도", prayer_name),
                ("방송", broadcast_name),
                ("봉헌", offering_name),
            ]
            for rname, uname in assigns:
                if uname:
                    conn.execute(
                        """
                        INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, status, updated_by, updated_at)
                        VALUES (?, ?, ?, '확정', ?, ?)
                        """,
                        (ws_id, role_map[rname], umap[uname], umap["이우성"], now),
                    )
            return ws_id

        # Projects (Section 11)
        cur = conn.execute(
            """
            INSERT INTO projects(title, category, department_id, lead_user_id, start_date, end_date, status, overview, purpose, budget_summary, risk_notes, expected_outcomes, created_by, updated_by, created_at, updated_at)
            VALUES (?, '수련회', ?, ?, ?, ?, '준비 중', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "[테스트] 2027 겨울 청년공동체 수련회",
                dept_map["YOUTH"],
                umap["이우성"],
                (mon + timedelta(days=28)).isoformat(),
                (mon + timedelta(days=30)).isoformat(),
                "청년공동체 겨울 수련회 (2박 3일)",
                "말씀과 기도로 공동체 회복 및 새 학기 사역 헌신",
                "예산안 검토 중 (수련원 대관, 식비, 차량)",
                "동절기 이동 안전 및 숙소 난방 점검 필요",
                "청년 소그룹 결속 강화 및 신입 청년 정착",
                umap["이우성"],
                umap["이우성"],
                now,
                now,
            ),
        )
        retreat_project_id = cur.lastrowid

        # This week's Dawn Prayers (Mon-Fri, 05:00)
        dawn_preachers = [
            (mon, "김은혜", "시편 1:1-6", "복 있는 사람의 길", "박진수"),
            (tue, "박진수", "시편 2:1-12", "여호와께 피하는 자", "최민호"),
            (wed, "최민호", "시편 3:1-8", "나의 방패 되신 주", "한승우"),
            (thu, "한승우", "시편 4:1-8", "평안히 눕고 자며", "이우성"),
            (fri, "이우성", "시편 5:1-12", "아침에 주께 아뢰고", "박진수"),
        ]
        for idx, (d, pre, scr, stitle, bcast) in enumerate(dawn_preachers, start=1):
            ev_id = add_event(
                f"EVT-DAWN-{d.strftime('%Y%m%d')}",
                f"새벽기도회 ({d.strftime('%m/%d')})",
                "새벽기도회", "ADMIN", d, d, "05:00", "05:50", "본당", pre,
                status="확정", prep="새벽 찬송 및 자막 사전 확인"
            )
            add_worship(
                ev_id, "새벽기도회", pre, scr, stitle, "시편 강해",
                pre, None, bcast, material_submitted=1 if idx <= 3 else 0,
                bulletin=1, ads=0, cuesheet_status="해당없음"
            )

        # Wednesday Weekly Report Meeting (Recurring WEEKLY!)
        wed_mtg_id = add_event(
            f"EVT-MTG-{wed.strftime('%Y%m%d')}",
            "담임목사 주간보고 및 교역자회의",
            "교역자회의", "ADMIN", wed, wed, "08:30", "10:30", "당회실", "김은혜",
            status="확정", prep="주간보고서 08:20까지 제출 완료"
        )
        conn.execute(
            """
            INSERT INTO event_recurrences(event_id, freq, interval_val, by_weekday, until_date, created_at)
            VALUES (?, 'WEEKLY', 1, '2', ?, ?)
            """,
            (wed_mtg_id, (wed + timedelta(days=90)).isoformat(), now),
        )
        for pname in ["김은혜", "이우성", "박진수", "최민호", "정다은", "한승우"]:
            conn.execute(
                "INSERT INTO event_participants(event_id, user_id, role_label, rsvp_status, updated_at) VALUES (?, ?, '교역자', '참석', ?)",
                (wed_mtg_id, umap[pname], now),
            )

        # Wednesday Evening Worship
        wed_ev_id = add_event(
            f"EVT-WED-{wed.strftime('%Y%m%d')}",
            "수요예배",
            "수요예배", "ADMIN", wed, wed, "19:30", "20:40", "본당", "박진수",
            status="확정", prep="찬양팀 19:00 리허설"
        )
        add_worship(
            wed_ev_id, "수요예배", "박진수", "로마서 8:1-11", "생명의 성령의 법", "로마서 강해",
            "한승우", "최민호", "오지훈", material_submitted=1, bulletin=1, ads=1, cuesheet_status="작성 중"
        )

        # Thursday Kairos Worship (목요일 오후 8시, 드림홀)
        thu_kairos_id = add_event(
            f"EVT-KAIROS-{thu.strftime('%Y%m%d')}",
            "카이로스 워십",
            "카이로스 워십", "YOUTH", thu, thu, "20:00", "21:30", "드림홀", "박진수",
            status="확정", prep="음향 점검 19:00, 찬양팀 리허설 19:15 @오지훈"
        )
        add_worship(
            thu_kairos_id, "카이로스 워십", "박진수", "이사야 40:28-31", "새 힘을 얻으리니", "카이로스 말씀",
            "이우성", "정다은", "오지훈", material_submitted=0, bulletin=0, ads=1, cuesheet_status="작성 중"
        )

        # Sunday 2nd Service & Youth 4th Service (주일 오후 1시 30분, 본당 4부 예배)
        sun_main_id = add_event(
            f"EVT-SUN2-{sun.strftime('%Y%m%d')}",
            "주일 2부 예배",
            "주일예배", "ADMIN", sun, sun, "11:00", "12:15", "본당", "김은혜",
            status="확정", prep="성가대 리허설 10:15, 방송 체크 10:20"
        )
        sun_main_ws = add_worship(
            sun_main_id, "주일 2부 예배", "김은혜", "요한복음 15:1-8", "참 포도나무에 거하라", "요한복음 강해",
            "이우성", "박진수", "한승우", "최민호", material_submitted=1, bulletin=1, ads=1, cuesheet_status="작성 중"
        )

        sun_youth_id = add_event(
            f"EVT-YOUTH-{sun.strftime('%Y%m%d')}",
            "청년공동체 주일예배 (4부)",
            "주일예배", "YOUTH", sun, sun, "13:30", "14:54", "본당", "이우성",
            status="확정", prep="예배 직후 순모임 진행 · 새가족 환영 테이블 13:00 세팅"
        )
        sun_youth_ws = add_worship(
            sun_youth_id, "청년예배", "이우성", "빌립보서 2:1-11", "그리스도 예수의 마음을 품으라", "Ubuntu, 우리가 답이다",
            "이우성", "정다은", "오지훈", "정다은", material_submitted=1, bulletin=1, ads=1, cuesheet_status="작성 중"
        )

        # Next week events (for search & auto-rotation testing)
        next_sun_id = add_event(
            f"EVT-SUN2-{next_sun.strftime('%Y%m%d')}",
            "주일 2부 예배",
            "주일예배", "ADMIN", next_sun, next_sun, "11:00", "12:15", "본당", "김은혜",
            status="예정", prep="주보 마감 목요일 17:00"
        )
        add_worship(
            next_sun_id, "주일 2부 예배", "김은혜", "", "", "요한복음 강해",
            "한승우", None, None, None, material_submitted=0, bulletin=0, ads=0, cuesheet_status="작성 전", sermon_status="확인 필요"
        )

        next_kairos_id = add_event(
            f"EVT-KAIROS-{next_thu.strftime('%Y%m%d')}",
            "카이로스 워십",
            "카이로스 워십", "YOUTH", next_thu, next_thu, "19:30", "21:00", "비전홀", "이우성",
            status="예정", prep=""
        )
        add_worship(
            next_kairos_id, "카이로스 워십", "이우성", "", "", "카이로스 말씀",
            "이우성", "한승우", None, None, material_submitted=0, bulletin=0, ads=0, cuesheet_status="작성 전", sermon_status="예정"
        )

        # Next week business trip (for exclusion in rotation & search testing)
        add_event(
            f"EVT-TRIP-{next_wed.strftime('%Y%m%d')}",
            "교단 노회 세미나 출장 (최민호 부목사)",
            "교역자 출장", "ADULT", next_wed, next_thu, None, None, "총회회관", "최민호",
            status="확정", visibility="busy_only", is_all_day=1, prep="업무 부재 공유"
        )

        # Retreat preparation meeting linked to project
        add_event(
            f"EVT-PROJ-{fri.strftime('%Y%m%d')}",
            "[테스트] 겨울 수련회 2차 준비모임",
            "부서회의", "YOUTH", fri, fri, "19:00", "20:30", "청년부실", "이우성",
            status="예정", project_id=retreat_project_id, prep="프로그램 초안 및 예산안 지참"
        )

        # Sensitive visitation event (strictly restricted - tests RBAC scenario #9)
        add_event(
            f"EVT-VISIT-{tue.strftime('%Y%m%d')}",
            "[제한] 성도 가정 긴급 심방 및 상담",
            "심방 일정", "ADULT", tue, tue, "14:00", "15:30", "비공개", "김은혜",
            status="확정", visibility="restricted", is_restricted=1,
            prep="[민감] 가정 건강 문제 상담 기록 - 권한자 외 비공개"
        )

        # 7. Duty Rotation Template (Broadcast Rotation)
        conn.execute(
            """
            INSERT INTO duty_rotations(name, worship_role_id, service_type_filter, member_order_json, last_year_last_user_id, excluded_dates_json, notes, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "정기 예배 방송 순번",
                role_map["방송"],
                "주일 2부 예배,카이로스 워십,새벽기도회",
                json.dumps([umap["이우성"], umap["박진수"], umap["최민호"], umap["한승우"]]),
                umap["한승우"],
                json.dumps([]),
                "휴가·출장자 자동 제외, 직전 연도 마지막 담당: 한승우 부목사",
                umap["이우성"],
                now,
            ),
        )

        # 8. Standard 16-item Youth Worship Cuesheet (13:30 start, 84 min base) for Youth 4th Service
        cur = conn.execute(
            """
            INSERT INTO worship_cuesheets(worship_service_id, title, status, publish_stage, announcements_text, version, updated_by, updated_at)
            VALUES (?, ?, '작성 중', '작업본', ?, 1, ?, ?)
            """,
            (
                sun_youth_ws,
                f"청년공동체 주일예배(4부) 큐시트 ({sun.isoformat()})",
                "이제 교회 앞에 알리는 말씀 전합니다.\n주보와 화면을 참고해 주시기 바랍니다.",
                umap["이우성"],
                now,
            ),
        )
        cs_id = cur.lastrowid
        # 16 standard items from Section 6 (13:30 start -> 14:54 end, 84 min total)
        cs_items = [
            # order, dur, s, e, title, assignee, role_link, content, leader_script, bcast, caption, audio, media, praise, move, notes, loc, light, cam
            (1, 1, "13:30", "13:31", "예배로 초청", "담당 교역자", "예배로 초청", "예배 시작 선언", "주님 앞에 나아가 예배드리겠습니다.", "시작 안내 송출", "예배 시작 배경", "핸드마이크 ON", "", "", "강대상 앞 중앙", "핸드마이크 준비", "강대상 앞 무대 중앙", "전체 점등", "중앙 풀샷"),
            (2, 20, "13:31", "13:51", "경배와 찬양", "카리스 찬양팀", "찬양", "경배와 찬양", "", "가사 자막 송출", "찬양 가사 PPT", "카리스 전 채널 밸런스", "", "전주 및 곡 연결 확인", "찬양팀 전면", "", "무대 전면", "부분 소등", "찬양팀 교차 샷"),
            (3, 3, "13:51", "13:54", "기도", "기도위원", "대표기도", "대표기도", "", "기도자 카메라 샷", "기도자 이름 자막", "강대상 마이크 ON", "", "", "기도자 등단", "", "강대상", "전체 점등", "강대상 클로즈업"),
            (4, 1, "13:54", "13:55", "기도송", "유빌라테 찬양대", "", "기도송", "", "찬양대 샷", "", "찬양대 마이크", "", "", "", "", "찬양대석", "전체 점등", "찬양대 샷"),
            (5, 3, "13:55", "13:58", "광고", "인도자", "인사 및 광고", "교회 소식 및 구두광고", "이제 교회 앞에 알리는 말씀 전합니다. 주보와 화면을 참고해 주시기 바랍니다.", "광고 PPT 및 이미지 전환", "광고 자막/이미지", "인도자 마이크 + 피아노 반주", "", "카리스 피아노 반주", "강대상", "PPT 리모컨", "강대상", "전체 점등", "강대상 샷"),
            (6, 2, "13:58", "14:00", "소개와 환영", "인도자", "예배 인도", "새가족 소개 및 축복", "", "축복송 자막 송출", "축복송 자막", "인도자 마이크", "", "축복송 반주", "대상자 좌석 확인", "새가족 명단 예배 중 전달 가능", "강대상 / 회중석", "전체 점등", "회중석 팬"),
            (7, 2, "14:00", "14:02", "봉헌", "봉헌위원", "봉헌", "봉헌 찬양 '나의 모습 나의 소유' 후렴", "", "봉헌 자막", "나의 모습 나의 소유 후렴", "찬양팀 함께 찬양", "", "찬양팀 함께 찬양", "봉헌위원 중앙 통로", "", "회중석 통로", "전체 점등", "전체 풀샷"),
            (8, 2, "14:02", "14:04", "봉헌 기도", "인도자", "예배 인도", "봉헌 기도", "", "강대상 샷", "", "인도자 마이크", "", "", "", "", "강대상", "전체 점등", "강대상 샷"),
            (9, 1, "14:04", "14:05", "봉헌 후주", "유빌라테", "", "봉헌 후주", "", "찬양대 샷", "", "찬양대 마이크", "", "", "", "", "찬양대석", "전체 점등", "찬양대 샷"),
            (10, 1, "14:05", "14:06", "성경 봉독", "인도자", "예배 인도", "오늘의 성경 본문 봉독", "", "전환 효과 없이 0.5초 미리 넘기기", "성경 본문 슬라이드", "인도자 마이크", "", "", "", "화면 전환 효과 없음", "강대상", "전체 점등", "강대상 샷"),
            (11, 4, "14:06", "14:10", "찬양", "유빌라테", "", "찬양대 찬양 (곡 소개 멘트 없이 바로 진행)", "", "찬양대 샷", "곡명 자막", "찬양대 마이크", "", "", "", "곡 소개 멘트 없이 바로 진행", "찬양대석", "전체 점등", "찬양대 샷"),
            (12, 35, "14:10", "14:45", "말씀 선포", "설교자", "설교", "설교 말씀", "", "설교자 메인 샷 및 녹화", "말씀 자막 · 설교 PPT", "설교자 메인 마이크 ON", "녹화 시작 확인", "", "강대상", "말씀 PPT, 리모컨 준비", "강대상", "설교 조명", "설교자 메인 샷"),
            (13, 4, "14:45", "14:49", "기도회", "인도자", "예배 인도", "말씀 후 합심 기도회", "", "기도 배경 자막", "기도제목 자막", "인도자 마이크 + 카리스 피아노", "", "카리스 피아노 반주", "", "", "강대상", "부분 소등", "회중 풀샷"),
            (14, 3, "14:49", "14:52", "파송 찬양", "인도자", "예배 인도", "파송 찬양", "", "가사 자막", "파송 찬양 PPT", "전체 마이크", "", "찬양 반주", "", "", "강대상 / 회중", "전체 점등", "전체 풀샷"),
            (15, 1, "14:52", "14:53", "축도", "설교자", "설교", "축도", "", "설교자 샷", "", "설교자 마이크", "", "", "", "", "강대상", "전체 점등", "강대상 풀샷"),
            (16, 1, "14:53", "14:54", "축도송", "유빌라테", "", "축도송 및 예배 마침", "", "엔딩 화면 송출", "엔딩 슬라이드", "찬양대 마이크", "퇴장 BGM 대기", "", "", "엔딩 화면 확인", "찬양대석", "전체 점등", "전체 풀샷"),
        ]
        for row in cs_items:
            conn.execute(
                """
                INSERT INTO worship_cuesheet_items(
                    cuesheet_id, sort_order, duration_minutes, computed_start_time, computed_end_time, item_title,
                    assignee_name, role_link, content, leader_script, broadcast_cue,
                    screen_caption, audio_cue, media_cue, praise_notes, movement_notes, special_notes,
                    location_note, lighting_cue, camera_cue
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cs_id, *row),
            )

        # Also seed monthly_offerings reference (clearly tagged as 참고/확정 예시)
        ym = sun.strftime("%Y-%m")
        conn.execute(
            """
            INSERT OR IGNORE INTO monthly_offerings(year_month, offering_type, target_ministry, description, is_confirmed, updated_by, updated_at)
            VALUES (?, '사랑의 헌금', '헤세드 사역', '[테스트 사례] 마지막 주일 사랑의 헌금 지원 대상 (매년 확정 대상 별도 입력)', 1, ?, ?)
            """,
            (ym, umap["이우성"], now),
        )

        # Seed sample ad_notices demonstrating 1-source -> 3-channel (주보/구두/영상) separation!
        ads_seed = [
            ("AD-001", "카이로스 워십", "정기 예배", "YOUTH", 20, 1, 0, 0, 0,
             "매주 목요일 오후 8시, 드림홀에서 카이로스 워십이 드려집니다. 말씀과 찬양으로 주중을 회복하는 자리에 함께해 주세요.",
             "", "", "", "문의: 청년행정팀", mon.isoformat(), (sun + timedelta(days=30)).isoformat(), 0),
            ("AD-002", "청년 해피데이", "청년공동체 행사", "YOUTH", 50, 1, 1, 1, 1,
             f"{(sun + timedelta(days=7)).strftime('%m.%d.')}(주일) 오후 1시 30분, 본당. 친구와 이웃을 초청하는 청년 해피데이 예배로 드립니다.",
             "청년 해피데이 안내입니다. 다음 주일 오후 1시 30분 본당에서 친구와 이웃을 초청하는 해피데이 예배로 함께 모입니다. 자세한 내용은 주보를 참고해 주시고 주변의 소중한 분들을 따뜻하게 초청해 주시기 바랍니다.",
             "", "https://drive.google.com/file/d/example-happyday-img/view", "문의: 예배기획팀", mon.isoformat(), (sun + timedelta(days=7)).isoformat(), 0),
            ("AD-003", "사랑의 헌금", "헌금", "FINANCE", 60, 1, 1, 1, 0,
             f"{sun.strftime('%m.%d.')}(주일) 매월 마지막 주일은 사랑의 헌금으로 드립니다. 이번 달 지원 대상은 헤세드 사역입니다.",
             "사랑의 헌금 안내입니다. 이번 주일은 이웃을 섬기는 사랑의 헌금을 드리는 주일입니다. 정성껏 준비하신 마음으로 헤세드 사역에 동참해 주시기 바랍니다.",
             "사랑의 헌금 안내\n- 일시: 이번 주일\n- 지원 대상: 헤세드 사역", "", "문의: 재정부", mon.isoformat(), sun.isoformat(), 0),
            ("AD-004", "전체 리더십수련회", "양육 및 훈련", "YOUTH", 90, 1, 1, 1, 0,
             f"{(sun + timedelta(days=14)).strftime('%m.%d.')}(금)–{(sun + timedelta(days=15)).strftime('%m.%d.')}(토), 수련원. 2027년 사역을 준비하는 전체 리더십수련회에 순장 및 팀장님들의 참여를 부탁드립니다.",
             "전체 리더십수련회 안내입니다. 새해 사역을 함께 기도하며 준비하는 전체 리더십수련회가 열립니다. 모든 순장님과 사역팀장님께서는 기한 내에 신청해 주시기 바랍니다.",
             "전체 리더십수련회\n- 대상: 순장 및 사역팀장\n- 자세한 일정 및 신청: 주보 참고", "", "문의: 전체행정팀", mon.isoformat(), (sun + timedelta(days=14)).isoformat(), 0),
            ("AD-005", "영상팀 모집", "사역팀 모집", "MEDIA", 120, 1, 1, 1, 0,
             "예배의 현장을 영상과 자막으로 섬길 영상팀원을 모집합니다. 경험이 없어도 함께 배우며 섬길 수 있습니다.",
             "영상팀 모집 안내입니다. 청년예배의 소중한 현장을 카메라와 자막으로 함께 섬길 동역자를 기다립니다. 처음 시작하는 분도 함께 배우며 섬길 수 있으니 많은 관심 부탁드립니다.",
             "영상팀 모집\n- 분야: 카메라, 자막, 송출\n- 문의: 방송·미디어팀", "", "문의: 방송팀장 오지훈", mon.isoformat(), (sun + timedelta(days=21)).isoformat(), 0),
            ("AD-006", "Share Your Life 보이는 라디오", "청년공동체 행사", "YOUTH", 140, 1, 1, 1, 1,
             "청년들의 진솔한 이야기를 나누는 보이는 라디오 사연을 접수합니다. 주보의 QR코드를 통해 참여해 주세요.",
             "Share Your Life 보이는 라디오 안내입니다. 우리 공동체의 따뜻한 이야기를 함께 나누는 시간입니다. 화면과 주보의 QR코드로 소중한 사연을 보내주시기 바랍니다.",
             "", "https://drive.google.com/file/d/example-radio-img/view", "문의: 문화기획팀", mon.isoformat(), (sun + timedelta(days=14)).isoformat(), 0),
        ]
        for code, title, cat, dcode, order, ub, uo, uv, media_only, bt, ot, vt, murl, contact, sdate, edate, welcome in ads_seed:
            conn.execute(
                """
                INSERT INTO ad_notices(
                    ad_code, title, category, department_id, owner_user_id, owner_name,
                    received_date, ad_start_date, ad_end_date, sort_order, status, is_confirmed,
                    is_welcome_linked, use_bulletin, use_oral, use_video, is_media_only,
                    bulletin_text, oral_text, video_text, media_url, contact_info,
                    created_by, updated_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '이우성 목사', ?, ?, ?, ?, '활성', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, title, cat, dept_map[dcode], umap["이우성"], mon.isoformat(), sdate, edate, order, welcome, ub, uo, uv, media_only, bt, ot, vt, murl, contact, umap["이우성"], umap["이우성"], now, now),
            )

        # 9. Weekly Reports (1 Confirmed historical report from last week + 1 Draft for this week)
        last_report_snapshot = {
            "report_week_start": last_mon.isoformat(),
            "report_week_end": last_sun.isoformat(),
            "author_name": "이우성 목사",
            "department_name": "청년공동체",
            "attendance": {"청년예배": 84, "소그룹": 61, "새가족": 3},
            "last_week_summary": "[테스트] 지난주 청년예배 정상 진행, 순장 모임 완료",
            "this_week_plan": "[테스트] 카이로스 워십 준비 및 겨울 수련회 1차 기획",
            "visitation_count": 2,
            "snapshot_note": "확정 시점 보존 스냅샷",
        }
        cur = conn.execute(
            """
            INSERT INTO weekly_reports(
                report_week_start, report_week_end, report_date, author_id, department_id, status,
                attendance_json, last_week_summary, this_week_plan, events_progress, education_progress,
                newcomers_notes, ministry_teams_notes, mission_notes, cooperation_requests, other_notes,
                visitation_count, restricted_pastoral_notes, confirmed_snapshot_json, confirmed_at, confirmed_by,
                version, created_at, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, '최종 확정', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 2, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                last_mon.isoformat(), last_sun.isoformat(), (last_mon + timedelta(days=2)).isoformat(),
                umap["이우성"], dept_map["YOUTH"],
                json.dumps(last_report_snapshot["attendance"], ensure_ascii=False),
                last_report_snapshot["last_week_summary"],
                last_report_snapshot["this_week_plan"],
                "수련회 장소 가계약 완료",
                "제자양육 1기 4주차 수료 준비",
                "새가족 3명 등록 및 바나바 연결",
                "찬양팀·안내팀 12월 일정 확정",
                "단기선교 기도모임 시작",
                "비전홀 음향 마이크 점검 협조 요청",
                "",
                "[제한 테스트] 청년 A 가정 건강 기도제목 및 개별 심방 상담 내역 (권한자만 열람 가능)",
                json.dumps(last_report_snapshot, ensure_ascii=False),
                now, umap["김은혜"], now, umap["이우성"], now,
            ),
        )
        last_rep_id = cur.lastrowid
        conn.execute(
            "INSERT INTO weekly_report_items(weekly_report_id, category, content, is_completed, carry_over) VALUES (?, '행사', '수련회 차량 대절 견적 비교', 0, 1)",
            (last_rep_id,),
        )
        conn.execute(
            "INSERT INTO weekly_report_items(weekly_report_id, category, content, is_completed, carry_over) VALUES (?, '행정', '비전홀 무선마이크 배터리 교체 요청', 1, 0)",
            (last_rep_id,),
        )

        # Draft report for this week
        conn.execute(
            """
            INSERT INTO weekly_reports(
                report_week_start, report_week_end, report_date, author_id, department_id, status,
                attendance_json, last_week_summary, this_week_plan, events_progress, education_progress,
                newcomers_notes, ministry_teams_notes, mission_notes, cooperation_requests, other_notes,
                visitation_count, restricted_pastoral_notes, version, created_at, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, '작성 중', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 1, ?, ?, ?)
            """,
            (
                mon.isoformat(), sun.isoformat(), wed.isoformat(),
                umap["이우성"], dept_map["YOUTH"],
                json.dumps({"청년예배": 88, "소그룹": 64, "새가족": 2}, ensure_ascii=False),
                "[테스트] 주일 청년예배 및 소그룹 정상 진행",
                "[테스트] 목요일 카이로스 워십 준비, 금요일 수련회 2차 준비모임",
                "수련회 프로그램 초안 작성 중",
                "제자양육 1기 5주차 진행 예정",
                "새가족 2명 방문",
                "예배팀 겨울 편성 확인 중",
                "비전트립 사전 조사 진행",
                "주보 광고 문구 목요일까지 확정 요청",
                "",
                "[제한 테스트] 개인 진로 상담 1건 진행 (권한자 외 비공개)",
                now, umap["이우성"], now,
            ),
        )

        # 10. Education Program + Sessions synced to events
        cur = conn.execute(
            """
            INSERT INTO education_programs(
                title, cohort, semester, lead_user_id, department_id, target_audience,
                recruit_period, recruit_capacity, start_date, end_date, location, total_sessions,
                materials, status, graduation_date, restricted_roster_notes, created_by, created_at, updated_at
            ) VALUES (?, '1기', '2026 하반기', ?, ?, '청년공동체 등록 청년', '2026-11-01 ~ 2026-11-20', 12, ?, ?, '교육관 301호', 6, '제자양육 교재 1권', '진행 중', ?, ?, ?, ?, ?)
            """,
            (
                "[테스트] 청년 제자양육",
                umap["이우성"], dept_map["YOUTH"],
                (mon - timedelta(days=21)).isoformat(),
                (mon + timedelta(days=14)).isoformat(),
                (mon + timedelta(days=14)).isoformat(),
                "[제한] 수강생 10명 개별 출결 및 나눔 메모",
                umap["이우성"], now, now,
            ),
        )
        edu_id = cur.lastrowid
        edu_ev_id = add_event(
            f"EVT-EDU-{sat.strftime('%Y%m%d')}",
            "[테스트] 청년 제자양육 1기 5회차",
            "양육 과정", "YOUTH", sat, sat, "10:30", "12:00", "교육관 301호", "이우성",
            status="확정", prep="5과 교재 및 과제 확인"
        )
        conn.execute(
            """
            INSERT INTO education_sessions(program_id, event_id, session_no, lecture_title, instructor_name, preparation_notes, status, attendance_count)
            VALUES (?, ?, 5, '말씀 묵상과 공동체 삶', '이우성 목사', 'QT 나눔지 준비', '예정', 0)
            """,
            (edu_id, edu_ev_id),
        )

        # 11. Project Tasks
        tasks_seed = [
            ("수련회 차량 대절 견적 확정", retreat_project_id, umap["이우성"], (fri).isoformat(), "진행 중", "높음"),
            ("수련회 찬양팀 콘티 공유", retreat_project_id, umap["정다은"], (next_mon).isoformat(), "진행 전", "보통"),
            ("비전홀 음향 점검 및 방송 테스트", retreat_project_id, umap["오지훈"], (sat).isoformat(), "진행 중", "높음"),
        ]
        for ttitle, pid, uid, ddate, st, prio in tasks_seed:
            conn.execute(
                """
                INSERT INTO tasks(title, project_id, assignee_id, due_date, status, priority, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ttitle, pid, uid, ddate, st, prio, umap["이우성"], now, now),
            )

        # 12. Announcements
        conn.execute(
            """
            INSERT INTO announcements(title, content, category, is_pinned, is_updated_highlight, related_event_id, department_id, visibility, author_id, created_at, updated_by, updated_at)
            VALUES (?, ?, '중요공지', 1, 0, ?, ?, 'public_staff', ?, ?, ?, ?)
            """,
            (
                "[테스트] 이번 주 수요일 주간보고 08:30 당회실 진행 안내",
                "모든 교역자님께서는 수요일 오전 8시 20분까지 주간보고서를 시스템에 제출해 주시기 바랍니다. 심방 등 민감 내용은 반드시 제한 열람 영역에 작성해 주세요.",
                wed_mtg_id, dept_map["ADMIN"], umap["김은혜"], now, umap["김은혜"], now,
            ),
        )
        conn.execute(
            """
            INSERT INTO announcements(title, content, category, is_pinned, is_updated_highlight, related_event_id, department_id, visibility, author_id, created_at, updated_by, updated_at)
            VALUES (?, ?, '예배안내', 0, 1, ?, ?, 'public_staff', ?, ?, ?, ?)
            """,
            (
                "[테스트] 주일 2부 예배 큐시트 초안 등록 및 확인 요청",
                "이번 주일 2부 예배 큐시트 초안이 등록되었습니다. 방송실 및 찬양팀 담당자분들은 역할별 보기에서 지시사항을 확인해 주세요.",
                sun_main_id, dept_map["ADMIN"], umap["이우성"], now, umap["이우성"], now,
            ),
        )

        # 13. Documents (Google Drive link-centric, including 1 restricted doc for RBAC testing)
        docs_seed = [
            ("[테스트] 2026년 12월 예배 설교 일정표 (Google Drive)", "설교 일정", "확정본", "ADMIN", sun_main_id, None, "drive-file-sermon-202612", "https://drive.google.com/file/d/example-sermon-schedule/view", "public_staff", 0, umap["이우성"]),
            ("[테스트] 주일 2부 예배 큐시트 표준 양식", "예배 큐시트", "원본", "ADMIN", sun_main_id, None, "drive-file-cuesheet-tpl", "https://drive.google.com/file/d/example-cuesheet-template/view", "public_staff", 0, umap["이우성"]),
            ("[테스트] 2027 겨울 청년 수련회 기획안 초안", "사역 기획안", "수정본", "YOUTH", None, retreat_project_id, "drive-file-retreat-plan", "https://drive.google.com/file/d/example-retreat-plan/view", "public_staff", 0, umap["이우성"]),
            ("[제한 테스트] 교구 심방·상담 비공개 보고철", "회의록", "확정본", "ADULT", None, None, "drive-file-restricted-visitation", "", "restricted", 1, umap["김은혜"]),
        ]
        for title, cat, stage, dcode, ev_id, pr_id, dfid, durl, vis, is_res, uid in docs_seed:
            cur = conn.execute(
                """
                INSERT INTO documents(title, category, doc_stage, department_id, related_event_id, related_project_id, drive_file_id, drive_url, visibility, is_restricted, current_version, author_id, created_at, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (title, cat, stage, dept_map[dcode], ev_id, pr_id, dfid, durl, vis, is_res, uid, now, uid, now),
            )
            doc_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO document_versions(document_id, version_no, doc_stage, drive_url, change_note, uploaded_by, created_at)
                VALUES (?, 1, ?, ?, '초기 등록', ?, ?)
                """,
                (doc_id, stage, durl, uid, now),
            )

        # 14. Default Personal Weekly Workflow Template for 이우성 목사 (Section 18, opt-in per user)
        wf_items = [
            (2, "08:30", "담임목사 주간보고", "주간보고서 제출 및 회의 참석"),
            (2, "14:00", "주간회의자료 정리", "지난주 경과, 이번 주 계획, 예배, 심방 후속, 사역팀·비전트립 정리"),
            (3, "16:00", "주보·광고 자료 취합 및 예배 담당자 확인", "미확정 담당자 및 본문 제출 여부 점검"),
            (4, "17:00", "예배 큐시트 작성 및 광고 확정", "큐시트 시간 계산 및 담당자 자료 전달"),
            (5, "15:00", "카카오톡 공지 준비 및 예배 최종 확인", "주일 예배 최종 체크리스트 확인"),
            (6, "16:00", "주일 예배 출석 기록 및 후속 업무 등록", "출석 현황 입력 및 다음 주 이월 업무 정리"),
        ]
        for wday, dtime, title, desc in wf_items:
            conn.execute(
                """
                INSERT INTO workflow_templates(user_id, weekday, due_time, title, description, is_enabled, is_done_this_week)
                VALUES (?, ?, ?, ?, ?, 1, 0)
                """,
                (umap["이우성"], wday, dtime, title, desc),
            )

        # 15. Initial Notifications
        create_notification(
            conn, umap["이우성"], "sermon_reminder",
            "주일 청년예배 설교 준비 확인",
            f"{sun.isoformat()} 청년공동체 주일예배 설교(빌립보서 2:1-11)가 예정되어 있습니다.",
            "#sermons", dedupe_key=f"seed-sermon-{sun.isoformat()}-woosung"
        )
        create_notification(
            conn, umap["박진수"], "sermon_missing",
            "카이로스 워십 설교 자료 제출 요청",
            f"{thu.isoformat()} 카이로스 워십 설교 자료 제출 여부가 미완료 상태입니다.",
            "#sermons", dedupe_key=f"seed-kairos-{thu.isoformat()}-park"
        )

        log_audit(conn, "system", "init", "seed_demo_data", umap["이우성"], None, {"demo": True}, "초기 테스트 데이터 생성", "system")
        conn.commit()
    finally:
        conn.close()


def apply_real_youth_roster(db_path: Optional[Path] = None, hwp_path: Optional[Path] = None) -> Dict[str, Any]:
    """로컬 작업 환경에 수원성교회 청년공동체 실제 교역자 7인 구성 반영 (+ 선택적으로 2027 1~3월 HWP 설교표 자동 반영).
    개인정보 보호를 위해 실제 이메일/연락처는 저장하지 않고 로컬 전용 ID(@suwonseong.local)만 사용합니다."""
    from app.auth import hash_password
    from app.services.hwp_parser import import_hwp_sermon_entries, parse_suwonseong_sermon_hwp

    conn = get_db(db_path)
    try:
        now = now_iso()
        dept_map = {r["code"]: r["id"] for r in conn.execute("SELECT id, code FROM departments").fetchall()}
        pw_hash = hash_password("suwon2026!")

        # Keep exact hierarchy/seniority sort_order (10..70)
        # 관리자 권한(system_admin): 윤현호, 이우성 / 그 외 나머지: 공유 열람 + 자기 사역 관리(pastor)
        real_youth = [
            # sort_order, email, name, title, role, dept_code, can_view_restricted
            (10, "yoon@suwonseong.local", "윤현호", "목사 (총괄)", "system_admin", "YOUTH", 1),
            (20, "woosung@suwonseong.test", "이우성", "목사 (행정, 드림)", "system_admin", "DREAM", 1),
            (30, "kimjh@suwonseong.local", "김정훈", "목사 (미션)", "pastor", "MISSION", 0),
            (40, "limyj@suwonseong.local", "임예제", "목사 (비전)", "pastor", "VISION", 0),
            (50, "parkji@suwonseong.local", "박종일", "목사 (양육, 찬양)", "pastor", "YOUTH", 0),
            (60, "leebs@suwonseong.local", "이보슬", "목사 (영성)", "pastor", "YOUTH", 0),
            (70, "choih@suwonseong.local", "조인환", "전도사 (새가족)", "pastor", "NEWCOMER", 0),
        ]
        # Map existing users cleanly by name first, then fill remaining slots
        for sort_ord, email, name, title, role, dcode, can_res in real_youth:
            did = dept_map.get(dcode) or dept_map.get("YOUTH")
            by_name = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
            if by_name:
                conn.execute(
                    "UPDATE users SET email=?, title=?, role=?, department_id=?, sort_order=?, is_active=1, can_view_restricted=?, updated_at=? WHERE id=?",
                    (email, title, role, did, sort_ord, can_res, now, by_name["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO users(email, name, title, role, department_id, sort_order, password_hash, is_active, can_view_restricted, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (email, name, title, role, did, sort_ord, pw_hash, can_res, now, now),
                )
        # Remove virtual/fictional demo users (e.g., 오지훈 방송팀장) cleanly from live Youth DB
        real_names = {row[2] for row in real_youth}
        lead_row = conn.execute("SELECT id FROM users WHERE name = '이우성' LIMIT 1").fetchone()
        fallback_uid = lead_row["id"] if lead_row else None
        extra_users = conn.execute("SELECT id, name FROM users").fetchall()
        delete_user_tables = {
            "sessions", "notifications", "mentions", "event_participants",
            "announcement_reads", "user_resource_prefs", "personal_memos", "workflow_templates",
        }
        nullable_repoint_cols = {
            "assignee_id", "previous_assignee_id", "preacher_id", "previous_preacher_id",
            "last_year_last_user_id", "reviewer_id", "confirmed_by", "reviewed_by",
        }
        for eu in extra_users:
            if eu["name"] not in real_names:
                euid = eu["id"]
                for (tbl,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    fks = conn.execute(f"PRAGMA foreign_key_list({tbl})").fetchall()
                    for fk in fks:
                        if fk["table"] != "users":
                            continue
                        col = fk["from"]
                        if tbl in delete_user_tables:
                            conn.execute(f"DELETE FROM {tbl} WHERE {col} = ?", (euid,))
                        elif col in nullable_repoint_cols:
                            conn.execute(f"UPDATE {tbl} SET {col} = NULL WHERE {col} = ?", (euid,))
                        else:
                            conn.execute(f"UPDATE {tbl} SET {col} = ? WHERE {col} = ?", (fallback_uid, euid))
                # Also strip removed user id from duty_rotations JSON member lists
                for rot in conn.execute("SELECT id, member_order_json FROM duty_rotations").fetchall():
                    try:
                        members = [m for m in json.loads(rot["member_order_json"] or "[]") if m != euid]
                        conn.execute(
                            "UPDATE duty_rotations SET member_order_json=? WHERE id=?",
                            (json.dumps(members), rot["id"]),
                        )
                    except Exception:
                        pass
                conn.execute("DELETE FROM users WHERE id = ?", (euid,))

        # Clean up any leftover fictional names in demo text fields
        conn.execute("UPDATE events SET preparation_notes = REPLACE(preparation_notes, ' @오지훈', '') WHERE preparation_notes LIKE '%오지훈%'")
        conn.execute("UPDATE events SET title = REPLACE(title, '최민호', '임예제') WHERE title LIKE '%최민호%'")
        conn.execute("UPDATE ad_notices SET contact_info = '문의: 방송·미디어팀' WHERE contact_info LIKE '%오지훈%'")

        import_res = None
        if hwp_path and hwp_path.exists():
            actor = dict_from_row(conn.execute("SELECT * FROM users WHERE name = '이우성' LIMIT 1").fetchone())
            parsed = parse_suwonseong_sermon_hwp(hwp_path.read_bytes(), filename=hwp_path.name)
            import_res = import_hwp_sermon_entries(conn, actor, parsed["entries"], only_youth=True, source_filename=hwp_path.name)

        conn.commit()
        return {"roster_count": len(real_youth), "hwp_import": import_res}
    finally:
        conn.close()
