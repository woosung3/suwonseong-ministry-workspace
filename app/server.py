"""수원성 사역지원실 (Ministry Workspace) HTTP + REST API + SSE 실시간 서버."""
import base64
import html
import json
import mimetypes
import os
import queue
import re
import secrets
import sqlite3
import sys
import traceback
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

# Allow running directly as `python3 app/server.py`
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.auth import (
    ROLE_LABELS,
    can_access_document,
    can_manage_all,
    can_view_restricted,
    create_invite,
    create_session,
    get_current_user,
    hash_password,
    has_role,
    revoke_all_user_sessions,
    revoke_session,
    verify_password,
)
from app.config import APP_HOST, APP_PORT, BACKUP_DIR, DATABASE_PATH, STATIC_DIR, UPLOADS_DIR, now_iso, today_kst
from app.db import (
    apply_real_youth_roster,
    create_backup,
    create_notification,
    dict_from_row,
    dicts_from_rows,
    event_bus,
    get_db,
    list_backups,
    log_audit,
    restore_backup,
    run_migrations,
    seed_initial_data,
    sync_mentions,
)
from app.services.ai_assistant import analyze_kakao_message, approve_extraction_result, search_workspace
from app.services.hwp_parser import import_hwp_sermon_entries, parse_suwonseong_sermon_hwp
from app.services.knowledge_service import (
    bulk_import_knowledge_docs,
    delete_knowledge_doc,
    get_knowledge_doc,
    search_knowledge_precedents,
)
from app.services.wedding_sync import sync_swswedding_to_calendar
from app.services.office_service import (
    create_custom_form,
    create_equipment_loan,
    create_space_booking,
    create_vehicle,
    create_vehicle_booking,
    get_shared_resources,
    list_custom_forms,
    list_equipment_and_loans,
    list_spaces_and_bookings,
    list_vehicles_and_bookings,
    submit_custom_form,
    toggle_resource_pref,
    update_vehicle_booking,
    upsert_shared_resource,
)
from app.services.worship_ops import (
    batch_save_monthly_servants,
    create_ad,
    generate_sunday_outputs,
    get_monthly_servants,
    list_ads,
    publish_cuesheet_snapshot,
    run_worship_audit,
    update_ad,
)
from app.services.calendar_service import (
    create_event,
    expand_events_for_range,
    get_dashboard_data,
    get_personal_ministry_data,
    get_sermons_list,
    update_event,
    update_sermon,
)
from app.services.documents_reports import (
    create_or_clone_cuesheet,
    create_weekly_report,
    get_cuesheet,
    get_weekly_report,
    list_cuesheets,
    list_weekly_reports,
    update_cuesheet,
    update_weekly_report,
)
from app.services.rotation_service import (
    confirm_draft_assignments,
    generate_rotation_draft,
    get_assignments_overview,
    upsert_assignment,
)

SESSION_COOKIE = "ministry_session"


class MinistryHandler(BaseHTTPRequestHandler):
    db_path: Optional[Path] = None
    backup_dir: Optional[Path] = None

    def log_message(self, format: str, *args: Any) -> None:
        if os.environ.get("QUIET_SERVER") == "1":
            return
        sys.stderr.write(f"[{now_iso()}] {self.address_string()} - {format % args}\n")

    def _get_conn(self) -> sqlite3.Connection:
        return get_db(self.db_path or DATABASE_PATH)

    def _get_session_token(self) -> Optional[str]:
        auth_hdr = self.headers.get("Authorization", "")
        if auth_hdr.startswith("Bearer "):
            return auth_hdr[7:].strip()
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            c = cookies.SimpleCookie()
            c.load(cookie_hdr)
            if SESSION_COOKIE in c:
                return c[SESSION_COOKIE].value
        return None

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > 16 * 1024 * 1024:
            raise ValueError("요청 본문이 너무 큽니다 (최대 16MB).")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _send_json(self, data: Any, status: int = 200, extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: int, message: str, code: str = "error") -> None:
        self._send_json({"error": message, "code": code}, status=status)

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/")
        if not clean or clean == "/":
            clean = "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            target = STATIC_DIR / "index.html"
        data = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".webmanifest":
            ctype = "application/manifest+json; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _handle_sse(self, user: Dict[str, Any]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = event_bus.subscribe()
        try:
            hello = json.dumps({"type": "connected", "user_id": user["id"], "timestamp": now_iso()}, ensure_ascii=False)
            self.wfile.write(f"data: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=20)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
        except Exception:
            pass
        finally:
            event_bus.unsubscribe(q)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        if not path.startswith("/api/"):
            if method == "GET":
                self._serve_static(path)
            else:
                self._send_error_json(405, "허용되지 않은 메서드입니다.")
            return

        conn = self._get_conn()
        try:
            self._route_api(conn, method, path, qs)
            try:
                conn.commit()
            except sqlite3.ProgrammingError:
                pass
        except PermissionError as e:
            try:
                conn.rollback()
            except sqlite3.ProgrammingError:
                pass
            self._send_error_json(403, str(e), "forbidden")
        except RuntimeError as e:
            try:
                conn.rollback()
            except sqlite3.ProgrammingError:
                pass
            msg = str(e)
            if msg.startswith("CONFLICT:"):
                self._send_error_json(409, msg[9:], "conflict")
            else:
                self._send_error_json(400, msg, "runtime_error")
        except ValueError as e:
            try:
                conn.rollback()
            except sqlite3.ProgrammingError:
                pass
            self._send_error_json(400, str(e), "bad_request")
        except FileNotFoundError as e:
            try:
                conn.rollback()
            except sqlite3.ProgrammingError:
                pass
            self._send_error_json(404, str(e), "not_found")
        except Exception as e:
            try:
                conn.rollback()
            except sqlite3.ProgrammingError:
                pass
            traceback.print_exc()
            self._send_error_json(500, f"서버 내부 오류: {e}", "internal_error")
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _route_api(self, conn: sqlite3.Connection, method: str, path: str, qs: Dict[str, str]) -> None:
        # Public endpoints (no login required)
        if path == "/api/health" and method == "GET":
            self._send_json({"ok": True, "timezone": "Asia/Seoul", "now": now_iso()})
            return

        if path == "/api/auth/login" and method == "POST":
            body = self._read_json()
            email = (body.get("email") or "").strip().lower()
            password = body.get("password") or ""
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                self._send_error_json(401, "이메일 또는 비밀번호가 올바르지 않습니다.", "invalid_credentials")
                return
            if not row["is_active"]:
                self._send_error_json(403, "비활성화된 계정입니다. 시스템 관리자에게 문의해 주세요.", "account_inactive")
                return
            token = create_session(conn, row["id"], self.headers.get("User-Agent", ""))
            user = get_current_user(conn, token)
            log_audit(conn, "auth", row["id"], "login", row["id"], None, {"email": email}, "로그인")
            cookie_val = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={7 * 86400}"
            self._send_json({"user": user, "token": token}, extra_headers={"Set-Cookie": cookie_val})
            return

        if path == "/api/auth/accept-invite" and method == "POST":
            body = self._read_json()
            token = (body.get("token") or "").strip()
            password = body.get("password") or ""
            if len(password) < 8:
                raise ValueError("비밀번호는 8자 이상이어야 합니다.")
            inv = conn.execute("SELECT * FROM user_invites WHERE token = ? AND used_at IS NULL", (token,)).fetchone()
            if not inv:
                raise ValueError("유효하지 않거나 이미 사용된 초대 코드입니다.")
            if inv["expires_at"] < now_iso():
                raise ValueError("초대 코드가 만료되었습니다.")
            now = now_iso()
            name = (body.get("name") or inv["name"] or "").strip()
            if not name:
                raise ValueError("이름을 입력해 주세요.")
            cur = conn.execute(
                """
                INSERT INTO users(email, name, title, role, department_id, password_hash, is_active, can_view_restricted, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (inv["email"], name, inv["title"], inv["role"], inv["department_id"], hash_password(password), inv["can_view_restricted"], now, now),
            )
            uid = cur.lastrowid
            conn.execute("UPDATE user_invites SET used_at = ? WHERE id = ?", (now, inv["id"]))
            sess_token = create_session(conn, uid, self.headers.get("User-Agent", ""))
            user = get_current_user(conn, sess_token)
            log_audit(conn, "user", uid, "invite_register", uid, None, {"email": inv["email"], "role": inv["role"]}, "초대 기반 가입")
            cookie_val = f"{SESSION_COOKIE}={sess_token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={7 * 86400}"
            self._send_json({"user": user, "token": sess_token}, status=201, extra_headers={"Set-Cookie": cookie_val})
            return

        if path == "/api/auth/demo-accounts" and method == "GET":
            # Only exposed when demo_mode_banner is enabled (development / test environment)
            cfg_row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'church_profile'").fetchone()
            cfg = json.loads(cfg_row["value_json"]) if cfg_row else {}
            if not cfg.get("demo_mode_banner"):
                self._send_json({"demo_enabled": False, "accounts": []})
                return
            rows = dicts_from_rows(
                conn.execute(
                    """
                    SELECT u.email, u.name, u.title, u.role, u.can_view_restricted, d.name AS department_name
                    FROM users u LEFT JOIN departments d ON d.id = u.department_id
                    WHERE u.is_active = 1 ORDER BY u.sort_order ASC, u.id ASC
                    """
                ).fetchall()
            )
            for r in rows:
                r["role_label"] = ROLE_LABELS.get(r["role"], r["role"])
            self._send_json({"demo_enabled": True, "accounts": rows})
            return

        # Authenticated endpoints below
        raw_token = self._get_session_token()
        user = get_current_user(conn, raw_token)
        if not user:
            self._send_error_json(401, "로그인이 필요하거나 계정이 비활성화되었습니다.", "unauthorized")
            return

        if path == "/api/auth/me" and method == "GET":
            self._send_json({"user": user})
            return

        if path == "/api/auth/logout" and method == "POST":
            revoke_session(conn, raw_token or "")
            cookie_val = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
            self._send_json({"ok": True}, extra_headers={"Set-Cookie": cookie_val})
            return

        if path == "/api/stream" and method == "GET":
            conn.close()  # Release DB connection before long-lived SSE loop
            self._handle_sse(user)
            return

        if path == "/api/meta" and method == "GET":
            departments = dicts_from_rows(conn.execute("SELECT * FROM departments WHERE is_active = 1 ORDER BY id ASC").fetchall())
            mtypes = dicts_from_rows(conn.execute("SELECT * FROM ministry_types WHERE is_active = 1 ORDER BY sort_order ASC").fetchall())
            wroles = dicts_from_rows(conn.execute("SELECT * FROM worship_roles WHERE is_active = 1 ORDER BY sort_order ASC").fetchall())
            users = dicts_from_rows(
                conn.execute(
                    "SELECT u.id, u.email, u.name, u.title, u.role, u.department_id, u.is_active, u.sort_order, d.name AS department_name FROM users u LEFT JOIN departments d ON d.id = u.department_id WHERE u.is_active = 1 ORDER BY u.sort_order ASC, u.id ASC"
                ).fetchall()
            )
            for u in users:
                u["role_label"] = ROLE_LABELS.get(u["role"], u["role"])
            profile_row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'church_profile'").fetchone()
            church_profile = json.loads(profile_row["value_json"]) if profile_row else {}
            links_row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'shared_workspace_links'").fetchone()
            shared_links = json.loads(links_row["value_json"]) if links_row else []
            self._send_json({
                "user": user,
                "departments": departments,
                "ministry_types": mtypes,
                "worship_roles": wroles,
                "users": users,
                "church_profile": church_profile,
                "shared_workspace_links": shared_links,
                "role_labels": ROLE_LABELS,
            })
            return

        # Dashboard & Personal Ministry
        if path == "/api/dashboard" and method == "GET":
            self._send_json(get_dashboard_data(conn, user))
            return

        if path == "/api/my-ministry" and method == "GET":
            self._send_json(get_personal_ministry_data(conn, user))
            return

        if path == "/api/my-ministry/memo" and method == "PUT":
            body = self._read_json()
            now = now_iso()
            conn.execute(
                "INSERT INTO personal_memos(user_id, content, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
                (user["id"], body.get("content", ""), now),
            )
            self._send_json({"ok": True, "updated_at": now})
            return

        if path == "/api/my-ministry/workflow" and method == "POST":
            body = self._read_json()
            cur = conn.execute(
                "INSERT INTO workflow_templates(user_id, weekday, due_time, title, description, is_enabled, is_done_this_week) VALUES (?, ?, ?, ?, ?, 1, 0)",
                (user["id"], int(body.get("weekday", 2)), body.get("due_time", ""), body["title"].strip(), body.get("description", "")),
            )
            self._send_json({"id": cur.lastrowid}, status=201)
            return

        m = re.match(r"^/api/my-ministry/workflow/(\d+)$", path)
        if m and method == "PUT":
            wf_id = int(m.group(1))
            body = self._read_json()
            row = conn.execute("SELECT * FROM workflow_templates WHERE id = ? AND user_id = ?", (wf_id, user["id"])).fetchone()
            if not row:
                raise ValueError("반복 업무 템플릿을 찾을 수 없습니다.")
            conn.execute(
                "UPDATE workflow_templates SET is_done_this_week=?, is_enabled=?, due_time=?, title=?, description=? WHERE id=?",
                (
                    1 if body.get("is_done_this_week", row["is_done_this_week"]) else 0,
                    1 if body.get("is_enabled", row["is_enabled"]) else 0,
                    body.get("due_time", row["due_time"]),
                    body.get("title", row["title"]),
                    body.get("description", row["description"]),
                    wf_id,
                ),
            )
            self._send_json({"ok": True})
            return

        # Events / Integrated Calendar
        if path == "/api/events" and method == "GET":
            t = today_kst()
            start_from = qs.get("start") or f"{t.year}-{t.month:02d}-01"
            end_to = qs.get("end") or f"{t.year}-12-31"
            items = expand_events_for_range(conn, user, start_from, end_to, qs)
            self._send_json({"events": items, "start": start_from, "end": end_to})
            return

        if path == "/api/events" and method == "POST":
            body = self._read_json()
            if not body.get("title") or not body.get("start_date"):
                raise ValueError("일정명과 시작일은 필수입니다.")
            res = create_event(conn, user, body, source="web")
            self._send_json(res, status=201)
            return

        m = re.match(r"^/api/events/(\d+)$", path)
        if m and method == "PUT":
            ev_id = int(m.group(1))
            body = self._read_json()
            scope = body.pop("scope", "all")
            occ_date = body.pop("occurrence_date", None)
            res = update_event(conn, user, ev_id, body, scope=scope, occurrence_date=occ_date, source="web")
            self._send_json(res)
            return

        m = re.match(r"^/api/events/(\d+)/rsvp$", path)
        if m and method == "POST":
            ev_id = int(m.group(1))
            body = self._read_json()
            rsvp = body.get("rsvp_status", "참석")
            if rsvp not in ("참석", "불참", "미정", "응답 대기"):
                raise ValueError("유효하지 않은 참석 상태입니다.")
            conn.execute(
                """
                INSERT INTO event_participants(event_id, user_id, role_label, rsvp_status, updated_at)
                VALUES (?, ?, '교역자', ?, ?)
                ON CONFLICT(event_id, user_id) DO UPDATE SET rsvp_status=excluded.rsvp_status, updated_at=excluded.updated_at
                """,
                (ev_id, user["id"], rsvp, now_iso()),
            )
            event_bus.publish("event_updated", {"event_id": ev_id, "rsvp_user_id": user["id"]})
            self._send_json({"ok": True, "rsvp_status": rsvp})
            return

        # Sermons & HWP Quarterly Sermon Schedule Import
        if path == "/api/sermons" and method == "GET":
            self._send_json(get_sermons_list(conn, user, qs))
            return

        if path == "/api/sermons/parse-hwp" and method == "POST":
            body = self._read_json()
            raw_b64 = body.get("file_base64") or ""
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            if not raw_b64:
                raise ValueError("업로드할 HWP/HWPX 파일을 선택해 주세요.")
            raw_bytes = base64.b64decode(raw_b64)
            parsed = parse_suwonseong_sermon_hwp(
                raw_bytes,
                filename=body.get("filename", "sermon.hwp"),
                year=int(body["year"]) if body.get("year") else None,
            )
            self._send_json(parsed)
            return

        if path == "/api/sermons/import-hwp" and method == "POST":
            body = self._read_json()
            entries = body.get("entries") or []
            if not entries:
                raise ValueError("반영할 설교표 항목이 없습니다.")
            res = import_hwp_sermon_entries(
                conn,
                user,
                entries,
                only_youth=bool(body.get("only_youth", True)),
                source_filename=body.get("filename", "sermon.hwp"),
            )
            self._send_json(res, status=201)
            return

        m = re.match(r"^/api/sermons/(\d+)$", path)
        if m and method == "PUT":
            sermon_id = int(m.group(1))
            body = self._read_json()
            updated = update_sermon(conn, user, sermon_id, body, source="web")
            self._send_json({"sermon": updated})
            return

        # Assignments & Rotations
        if path == "/api/assignments" and method == "GET":
            self._send_json(get_assignments_overview(conn, qs.get("year"), int(qs["role_id"]) if qs.get("role_id") else None))
            return

        if path == "/api/assignments" and method == "POST":
            body = self._read_json()
            updated = upsert_assignment(
                conn,
                user,
                int(body["worship_service_id"]),
                int(body["worship_role_id"]),
                int(body["assignee_id"]) if body.get("assignee_id") else None,
                body.get("status", "확정"),
                body.get("notes", ""),
                bool(body.get("force_overwrite")),
            )
            self._send_json({"assignment": updated})
            return

        if path == "/api/assignments/confirm-drafts" and method == "POST":
            body = self._read_json()
            cnt = confirm_draft_assignments(conn, user, int(body["worship_role_id"]) if body.get("worship_role_id") else None)
            self._send_json({"confirmed_count": cnt})
            return

        if path == "/api/rotations" and method == "POST":
            if not can_manage_all(user):
                raise PermissionError("순번 규칙 등록은 관리자 또는 총괄 교역자만 가능합니다.")
            body = self._read_json()
            cur = conn.execute(
                """
                INSERT INTO duty_rotations(name, worship_role_id, service_type_filter, member_order_json, last_year_last_user_id, excluded_dates_json, notes, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body["name"], int(body["worship_role_id"]), body.get("service_type_filter", ""),
                    json.dumps(body.get("member_order") or []),
                    body.get("last_year_last_user_id") or None,
                    json.dumps(body.get("excluded_dates") or []),
                    body.get("notes", ""), user["id"], now_iso(),
                ),
            )
            self._send_json({"id": cur.lastrowid}, status=201)
            return

        m = re.match(r"^/api/rotations/(\d+)/draft$", path)
        if m and method == "POST":
            rot_id = int(m.group(1))
            body = self._read_json()
            res = generate_rotation_draft(conn, user, rot_id, body["start_date"], body["end_date"])
            self._send_json(res)
            return

        # Weekly Reports
        if path == "/api/reports" and method == "GET":
            self._send_json({"reports": list_weekly_reports(conn, user, qs)})
            return

        if path == "/api/reports" and method == "POST":
            body = self._read_json()
            self._send_json({"report": create_weekly_report(conn, user, body)}, status=201)
            return

        m = re.match(r"^/api/reports/(\d+)$", path)
        if m and method == "GET":
            self._send_json({"report": get_weekly_report(conn, user, int(m.group(1)))})
            return
        if m and method == "PUT":
            self._send_json({"report": update_weekly_report(conn, user, int(m.group(1)), self._read_json())})
            return

        m = re.match(r"^/api/reports/(\d+)/export-doc$", path)
        if m and method == "GET":
            rep = get_weekly_report(conn, user, int(m.group(1)))
            doc_html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>주간보고서</title>
            <style>body{{font-family:'Malgun Gothic',sans-serif;line-height:1.6}}table{{width:100%;border-collapse:collapse}}th,td{{border:1px solid #333;padding:8px;text-align:left}}th{{background:#f0f4f8;width:160px}}</style></head>
            <body><h2>수원성교회 주간보고서</h2>
            <table>
            <tr><th>보고 기간</th><td>{html.escape(rep['report_week_start'])} ~ {html.escape(rep['report_week_end'])}</td></tr>
            <tr><th>작성자 / 부서</th><td>{html.escape(rep['author_name'])} {html.escape(rep['author_title'])} ({html.escape(rep.get('department_name') or '-')})</td></tr>
            <tr><th>상태</th><td>{html.escape(rep['status'])} (v{rep['version']})</td></tr>
            <tr><th>출석 현황</th><td>{html.escape(json.dumps(rep.get('attendance') or {}, ensure_ascii=False))}</td></tr>
            <tr><th>지난주 사역 보고</th><td>{html.escape(rep.get('last_week_summary') or '')}</td></tr>
            <tr><th>이번 주 사역 계획</th><td>{html.escape(rep.get('this_week_plan') or '')}</td></tr>
            <tr><th>행사 준비 현황</th><td>{html.escape(rep.get('events_progress') or '')}</td></tr>
            <tr><th>양육 진행 현황</th><td>{html.escape(rep.get('education_progress') or '')}</td></tr>
            <tr><th>새가족 / 사역팀 / 선교</th><td>{html.escape(rep.get('newcomers_notes') or '')} / {html.escape(rep.get('ministry_teams_notes') or '')} / {html.escape(rep.get('mission_notes') or '')}</td></tr>
            <tr><th>논의 및 협조 요청</th><td>{html.escape(rep.get('cooperation_requests') or '')}</td></tr>
            <tr><th>심방 건수</th><td>{rep.get('visitation_count', 0)}건 (세부 민감 기록은 별도 제한 열람)</td></tr>
            </table></body></html>"""
            raw = doc_html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/msword; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename=weekly_report_{rep['id']}.doc")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        m = re.match(r"^/api/reports/(\d+)/senior-brief$", path)
        if m and method == "GET":
            rep = get_weekly_report(conn, user, int(m.group(1)))
            totals = rep.get("attendance_totals") or {}
            att_summary = ", ".join(
                f"{k}: {v}명" for k, v in totals.items() if v is not None
            ) or json.dumps(rep.get("attendance") or {}, ensure_ascii=False)
            brief = rep.get("senior_pastor_brief") or {}
            a4_html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
            <title>청년공동체 보고사항 ({html.escape(rep['report_date'])})</title>
            <style>
              @page {{ size: A4; margin: 18mm; }}
              body {{ font-family: 'Pretendard','Apple SD Gothic Neo','Malgun Gothic',sans-serif; color:#111; max-width:740px; margin:20px auto; line-height:1.65; font-size:13.5px; }}
              h1 {{ font-size:20px; text-align:center; border-bottom:2px solid #1E3A5F; padding-bottom:8px; margin-bottom:6px; color:#1E3A5F; }}
              .meta {{ text-align:right; font-size:12px; color:#475569; margin-bottom:16px; }}
              .sec {{ margin-bottom:14px; border:1px solid #cbd5e1; border-radius:6px; padding:10px 14px; }}
              .sec h2 {{ font-size:14px; margin:0 0 6px; color:#1E3A5F; border-bottom:1px solid #e2e8f0; padding-bottom:4px; }}
              .print-bar {{ text-align:right; margin-bottom:12px; }}
              @media print {{ .print-bar {{ display:none; }} body {{ margin:0; max-width:none; }} }}
            </style></head><body>
            <div class="print-bar"><button onclick="window.print()" style="padding:7px 14px;background:#1E3A5F;color:#fff;border:none;border-radius:6px;cursor:pointer;">A4 바로 인쇄 / PDF 저장</button></div>
            <h1>청년공동체 보고사항</h1>
            <div class="meta">수원성교회 청년공동체 · 2027 표어: Ubuntu, 우리가 답이다 (엡 2:21–22)<br>보고일: {html.escape(rep['report_date'])} (수요일 08:30) · 보고자: {html.escape(rep['author_name'])} {html.escape(rep['author_title'])}</div>
            <div class="sec"><h2>1. 지난 주일예배 출석인원</h2><div>{html.escape(att_summary)}</div></div>
            <div class="sec"><h2>2. 주요 사역 및 진행 결과</h2><div style="white-space:pre-wrap;">{html.escape(brief.get('major_results') or rep.get('last_week_summary') or '-')}</div></div>
            <div class="sec"><h2>3. 심방 및 목회 특이사항</h2><div>심방 건수: {rep.get('visitation_count', 0)}건</div><div style="white-space:pre-wrap;margin-top:4px;">{html.escape(brief.get('pastoral_notes') or rep.get('central_report') or '특이사항 별도 보고')}</div></div>
            <div class="sec"><h2>4. 향후 주요 사역</h2><div style="white-space:pre-wrap;">{html.escape(brief.get('upcoming_ministry') or rep.get('this_week_plan') or '-')}</div></div>
            </body></html>"""
            raw = a4_html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        # Authenticated Image Upload & Retrieval (Ad posters, QR images, etc.)
        if path == "/api/uploads/image" and method == "POST":
            body = self._read_json()
            raw_b64 = (body.get("data_base64") or "").strip()
            if not raw_b64:
                raise ValueError("업로드할 이미지 파일 데이터가 비어 있습니다.")
            if "," in raw_b64 and raw_b64.startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            try:
                img_bytes = base64.b64decode(raw_b64)
            except Exception:
                raise ValueError("이미지 인코딩 형식이 올바르지 않습니다.")
            if len(img_bytes) == 0:
                raise ValueError("빈 파일은 업로드할 수 없습니다.")
            if len(img_bytes) > 10 * 1024 * 1024:
                raise ValueError("이미지 크기는 10MB 이하만 업로드할 수 있습니다.")

            # Validate actual image magic bytes (prevent non-image uploads)
            ext = None
            ctype = None
            if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                ext, ctype = ".png", "image/png"
            elif img_bytes.startswith(b"\xff\xd8\xff"):
                ext, ctype = ".jpg", "image/jpeg"
            elif len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
                ext, ctype = ".webp", "image/webp"
            elif img_bytes.startswith((b"GIF87a", b"GIF89a")):
                ext, ctype = ".gif", "image/gif"
            if not ext:
                raise ValueError("PNG, JPG, WEBP, GIF 형식의 이미지 파일만 첨부할 수 있습니다.")

            ads_dir = (UPLOADS_DIR / "ads").resolve()
            ads_dir.mkdir(parents=True, exist_ok=True)
            stored_name = f"ad_{today_kst().strftime('%Y%m%d')}_{secrets.token_hex(6)}{ext}"
            target_file = (ads_dir / stored_name).resolve()
            target_file.write_bytes(img_bytes)
            orig_name = (body.get("filename") or stored_name)[:120]
            log_audit(conn, "upload", 0, "create", user["id"], None, {"stored": stored_name, "original": orig_name, "size": len(img_bytes)}, "광고 이미지 첨부")
            self._send_json(
                {
                    "url": f"/api/uploads/ads/{stored_name}",
                    "filename": stored_name,
                    "original_name": orig_name,
                    "content_type": ctype,
                    "size_bytes": len(img_bytes),
                },
                status=201,
            )
            return

        m = re.match(r"^/api/uploads/ads/([A-Za-z0-9._-]+)$", path)
        if m and method == "GET":
            fname = m.group(1)
            ads_dir = (UPLOADS_DIR / "ads").resolve()
            target = (ads_dir / fname).resolve()
            if target.parent != ads_dir or not target.is_file():
                self._send_error_json(404, "첨부 이미지를 찾을 수 없습니다.")
                return
            data = target.read_bytes()
            ctype, _ = mimetypes.guess_type(str(target))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=86400")
            if qs.get("download") == "1":
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.end_headers()
            self.wfile.write(data)
            return

        # Ad Notices (Single source -> Bulletin / Oral / Video separation)
        if path == "/api/ads" and method == "GET":
            self._send_json(list_ads(conn, qs.get("target_sunday"), qs.get("include_expired", "1") != "0"))
            return

        if path == "/api/ads" and method == "POST":
            self._send_json({"ad": create_ad(conn, user, self._read_json())}, status=201)
            return

        if path == "/api/ads/export" and method == "GET":
            fmt = (qs.get("format") or "print").lower()
            target_sun = qs.get("target_sunday") or today_kst().isoformat()
            ad_data = list_ads(conn, target_sun, include_expired=False)
            active_ads = ad_data["active_ads"]
            nc_text = ad_data["newcomer_ad_text"]

            bul_rows = []
            oral_blocks = [
                "<p><strong>[도입 멘트]</strong><br>이제 교회 앞에 알리는 말씀 전합니다.<br>주보와 화면을 참고해 주시기 바랍니다.</p>"
            ]
            vid_blocks = []
            comp_rows = []
            b_no = 0
            for a in active_ads:
                b_txt = (a.get("bulletin_text") or "").strip()
                o_txt = (a.get("oral_text") or "").strip()
                v_txt = "(첨부된 이미지를 띄워주세요.)" if a.get("is_media_only") else (a.get("video_text") or b_txt).strip()
                if a.get("use_bulletin"):
                    b_no += 1
                    extra = []
                    if a.get("contact_info"):
                        extra.append(a["contact_info"])
                    if a.get("media_url"):
                        extra.append("첨부 이미지 있음" if str(a["media_url"]).startswith("/api/uploads/") else a["media_url"])
                    if a.get("qr_url"):
                        extra.append("QR 이미지 첨부" if str(a["qr_url"]).startswith("/api/uploads/") else a["qr_url"])
                    bul_rows.append(
                        f"<div class='ad-item'><h4>{b_no}. {html.escape(a['title'])} <small>[{html.escape(a.get('category') or '')}]</small></h4>"
                        f"<p>{html.escape(b_txt).replace(chr(10), '<br>')}</p>"
                        + (f"<div class='meta-sub'>{' · '.join(html.escape(x) for x in extra)}</div>" if extra else "")
                        + "</div>"
                    )
                if a.get("use_oral") and not a.get("is_welcome_linked"):
                    oral_body = o_txt if o_txt else f"{a['title']} 안내입니다. {b_txt}"
                    oral_blocks.append(
                        f"<div class='ad-item'><h4>{html.escape(a['title'])} 안내입니다.</h4>"
                        f"<p>{html.escape(oral_body).replace(chr(10), '<br>')}</p></div>"
                    )
                if a.get("use_video"):
                    img_html = ""
                    if fmt == "print" and a.get("media_url") and str(a["media_url"]).startswith("/api/uploads/"):
                        img_html = f"<div style='margin-top:6px;'><img src='{html.escape(a['media_url'])}' style='max-height:130px;border:1px solid #999;'></div>"
                    vid_blocks.append(
                        f"<div class='ad-item'><h4>● {html.escape(a['title'])}</h4>"
                        f"<p>{html.escape(v_txt).replace(chr(10), '<br>')}</p>{img_html}</div>"
                    )
                comp_rows.append(
                    f"<tr><td>{b_no if a.get('use_bulletin') else '-'}</td>"
                    f"<td><strong>{html.escape(a['title'])}</strong></td>"
                    f"<td>{html.escape(b_txt if a.get('use_bulletin') else '(미게재)').replace(chr(10), '<br>')}</td>"
                    f"<td>{html.escape(o_txt if a.get('use_oral') else '(미사용)').replace(chr(10), '<br>')}</td>"
                    f"<td>{html.escape(v_txt if a.get('use_video') else '(미사용)').replace(chr(10), '<br>')}</td></tr>"
                )
            b_no += 1
            bul_rows.append(f"<div class='ad-item'><h4>{b_no}. 새가족 등록 안내 <small>[고정 광고]</small></h4><p>{html.escape(nc_text)}</p></div>")

            print_bar = "" if fmt == "word" else "<div class='print-bar no-print'><button onclick='window.print()'>인쇄 / PDF 저장</button></div>"
            doc_html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
            <title>수원성교회 청년공동체 광고 정리 ({html.escape(target_sun)})</title>
            <style>
              @page {{ size: A4; margin: 16mm; }}
              body {{ font-family:'Pretendard','Apple SD Gothic Neo','Malgun Gothic',sans-serif; color:#111; max-width:860px; margin:20px auto; line-height:1.6; font-size:12.5px; }}
              h1 {{ font-size:19px; text-align:center; border-bottom:2px solid #282828; padding-bottom:8px; margin-bottom:4px; }}
              .meta {{ text-align:right; font-size:11.5px; color:#555; margin-bottom:14px; }}
              h2 {{ font-size:14px; background:#E2DED1; padding:6px 10px; border-left:4px solid #282828; margin:16px 0 8px; }}
              .ad-item {{ border-bottom:1px solid #ddd; padding:6px 4px; }}
              .ad-item h4 {{ margin:0 0 3px; font-size:13px; }}
              .ad-item p {{ margin:0; }}
              .meta-sub {{ font-size:11px; color:#555; margin-top:3px; }}
              table {{ width:100%; border-collapse:collapse; font-size:11.5px; margin-top:6px; }}
              th,td {{ border:1px solid #333; padding:6px; vertical-align:top; text-align:left; }}
              th {{ background:#F1EFE9; }}
              .print-bar {{ text-align:right; margin-bottom:10px; }}
              .print-bar button {{ background:#282828; color:#fff; border:none; padding:8px 16px; font-weight:700; cursor:pointer; }}
              .page-break {{ page-break-before: always; }}
              @media print {{ .no-print {{ display:none; }} body {{ margin:0; max-width:100%; }} }}
            </style></head><body>
            {print_bar}
            <h1>수원성교회 청년공동체 주일 광고 통합 원고</h1>
            <div class="meta">기준 주일: {html.escape(target_sun)} · 활성 광고 {len(active_ads)}건 + 새가족 고정 광고 · 출력일시: {html.escape(now_iso()[:16])}</div>
            <h2>1. 주보 게재용 광고 원고</h2>
            {''.join(bul_rows)}
            <h2>2. 인도자 구두광고 낭독 원고</h2>
            {''.join(oral_blocks)}
            <h2>3. 영상 · 방송팀 자막 정리 (● 형식)</h2>
            {''.join(vid_blocks) or '<p>영상 자막 대상 광고가 없습니다.</p>'}
            <div class="page-break"></div>
            <h2>4. 주보 · 구두광고 · 영상 자막 3채널 비교표</h2>
            <table><thead><tr><th style="width:36px;">번호</th><th style="width:130px;">광고 제목</th><th>주보 문안</th><th>구두광고 멘트</th><th>영상 자막</th></tr></thead>
            <tbody>{''.join(comp_rows) or '<tr><td colspan="5">활성 광고가 없습니다.</td></tr>'}</tbody></table>
            </body></html>"""
            raw = doc_html.encode("utf-8")
            self.send_response(200)
            if fmt == "word":
                self.send_header("Content-Type", "application/msword; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="suwonsung_ads_{target_sun}.doc"')
            else:
                self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/ads/newcomer-mode" and method == "PUT":
            body = self._read_json()
            mode = body.get("mode", "regular")
            if mode not in ("regular", "vacation"):
                raise ValueError("유효하지 않은 새가족 광고 기간 설정입니다.")
            row = conn.execute("SELECT value_json FROM system_settings WHERE key = 'church_profile'").fetchone()
            cfg = json.loads(row["value_json"]) if row else {}
            cfg["newcomer_ad_mode"] = mode
            conn.execute(
                "INSERT INTO system_settings(key, value_json, updated_by, updated_at) VALUES ('church_profile', ?, ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (json.dumps(cfg, ensure_ascii=False), user["id"], now_iso()),
            )
            self._send_json({"ok": True, "mode": mode})
            return

        m = re.match(r"^/api/ads/(\d+)$", path)
        if m and method == "PUT":
            self._send_json({"ad": update_ad(conn, user, int(m.group(1)), self._read_json())})
            return

        # Monthly Worship Servants Batch Management & Monthly Offerings
        if path == "/api/monthly-servants" and method == "GET":
            ym = qs.get("year_month") or today_kst().strftime("%Y-%m")
            stype = qs.get("service_type") or "청년예배"
            self._send_json(get_monthly_servants(conn, ym, stype))
            return

        if path == "/api/monthly-servants" and method == "POST":
            self._send_json(batch_save_monthly_servants(conn, user, self._read_json()))
            return

        if path == "/api/monthly-offerings" and method == "GET":
            rows = dicts_from_rows(conn.execute("SELECT * FROM monthly_offerings ORDER BY year_month DESC").fetchall())
            self._send_json({"offerings": rows})
            return

        if path == "/api/monthly-offerings" and method == "POST":
            body = self._read_json()
            conn.execute(
                """
                INSERT INTO monthly_offerings(year_month, offering_type, target_ministry, description, is_confirmed, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(year_month) DO UPDATE SET
                    offering_type=excluded.offering_type, target_ministry=excluded.target_ministry,
                    description=excluded.description, is_confirmed=excluded.is_confirmed,
                    updated_by=excluded.updated_by, updated_at=excluded.updated_at
                """,
                (body["year_month"], body.get("offering_type", "사랑의 헌금"), body["target_ministry"].strip(), body.get("description", ""), 1 if body.get("is_confirmed", 1) else 0, user["id"], now_iso()),
            )
            self._send_json({"ok": True}, status=201)
            return

        # 5-Pack Sunday Deliverables + 14-Point Auto-Audit + Worship Category/Special Orders
        m = re.match(r"^/api/worship/(\d+)/outputs$", path)
        if m and method == "GET":
            self._send_json(generate_sunday_outputs(conn, int(m.group(1))))
            return

        m = re.match(r"^/api/worship/(\d+)/audit$", path)
        if m and method == "GET":
            self._send_json(run_worship_audit(conn, int(m.group(1))))
            return

        m = re.match(r"^/api/worship/(\d+)/meta$", path)
        if m and method == "PUT":
            ws_id = int(m.group(1))
            body = self._read_json()
            conn.execute(
                "UPDATE worship_services SET worship_category=?, special_orders_json=?, welcome_items_json=?, special_notes=?, updated_by=?, updated_at=? WHERE id=?",
                (
                    body.get("worship_category", "일반예배"),
                    json.dumps(body.get("special_orders") or [], ensure_ascii=False),
                    json.dumps(body.get("welcome_items") or [], ensure_ascii=False),
                    body.get("special_notes", ""),
                    user["id"], now_iso(), ws_id,
                ),
            )
            event_bus.publish("cuesheet_updated", {"worship_service_id": ws_id})
            self._send_json({"ok": True})
            return

        m = re.match(r"^/api/cuesheets/(\d+)/export$", path)
        if m and method == "GET":
            fmt = (qs.get("format") or "print").lower()
            cs = get_cuesheet(conn, int(m.group(1)))
            outputs = generate_sunday_outputs(conn, cs["worship_service_id"])
            roles = cs.get("live_roles") or {}
            items_html = []
            for idx, it in enumerate(cs.get("items") or [], start=1):
                tech = " / ".join(x for x in [it.get("broadcast_cue"), it.get("screen_caption"), it.get("audio_cue"), it.get("media_cue")] if x)
                prep = " / ".join(x for x in [it.get("praise_notes"), it.get("movement_notes"), it.get("special_notes")] if x)
                content_cell = html.escape(it.get("content") or "")
                if it.get("live_sermon_info"):
                    content_cell += f"<div style='color:#444;font-size:10.5px;'>({html.escape(it['live_sermon_info'])})</div>"
                items_html.append(
                    f"<tr><td style='text-align:center;'>{idx}</td>"
                    f"<td style='white-space:nowrap;'><strong>{html.escape(it.get('computed_start_time') or '')}~{html.escape(it.get('computed_end_time') or '')}</strong></td>"
                    f"<td style='text-align:center;'>{it.get('duration_minutes', 0)}분</td>"
                    f"<td><strong>{html.escape(it.get('item_title') or '')}</strong></td>"
                    f"<td>{content_cell}</td>"
                    f"<td style='white-space:nowrap;'>{html.escape(it.get('resolved_assignee') or '')}</td>"
                    f"<td>{html.escape(it.get('location_note') or '')}</td>"
                    f"<td>{html.escape(it.get('lighting_cue') or '')}</td>"
                    f"<td>{html.escape(tech)}</td>"
                    f"<td>{html.escape(prep)}</td></tr>"
                )
            comp_html = []
            for row in outputs.get("comparison_rows") or []:
                comp_html.append(
                    f"<tr><td style='text-align:center;'>{row['number'] or '-'}</td>"
                    f"<td><strong>{html.escape(row['title'])}</strong></td>"
                    f"<td>{html.escape(row['oral_text']).replace(chr(10), '<br>')}</td>"
                    f"<td>{html.escape(row['bulletin_text']).replace(chr(10), '<br>')}</td>"
                    f"<td>{html.escape(row['video_text']).replace(chr(10), '<br>')}</td></tr>"
                )
            print_bar = "" if fmt == "word" else "<div class='print-bar no-print'><button onclick='window.print()'>인쇄 / PDF 저장</button></div>"
            cs_html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
            <title>예배 큐시트 ({html.escape(cs['start_date'])})</title>
            <style>
              @page {{ size: A4 landscape; margin: 12mm; }}
              body {{ font-family:'Pretendard','Apple SD Gothic Neo','Malgun Gothic',sans-serif; color:#111; margin:16px auto; max-width:1120px; font-size:11.5px; line-height:1.45; }}
              h1 {{ font-size:18px; text-align:center; border-bottom:2px solid #282828; padding-bottom:6px; margin:0 0 8px; }}
              .meta-grid {{ width:100%; border-collapse:collapse; margin-bottom:10px; font-size:11.5px; }}
              .meta-grid th {{ background:#E2DED1; border:1px solid #333; padding:5px 8px; width:95px; text-align:left; }}
              .meta-grid td {{ border:1px solid #333; padding:5px 8px; }}
              table.cue {{ width:100%; border-collapse:collapse; font-size:11px; }}
              table.cue th {{ background:#282828; color:#fff; border:1px solid #333; padding:6px 5px; text-align:left; }}
              table.cue td {{ border:1px solid #333; padding:5px; vertical-align:top; }}
              h2 {{ font-size:14px; background:#E2DED1; padding:6px 10px; border-left:4px solid #282828; margin:14px 0 8px; }}
              .print-bar {{ text-align:right; margin-bottom:10px; }}
              .print-bar button {{ background:#282828; color:#fff; border:none; padding:8px 16px; font-weight:700; cursor:pointer; }}
              .page-break {{ page-break-before: always; }}
              @media print {{ .no-print {{ display:none; }} body {{ margin:0; max-width:100%; }} }}
            </style></head><body>
            {print_bar}
            <h1>수원성교회 청년공동체 예배 큐시트 · {html.escape(cs['title'])}</h1>
            <table class="meta-grid">
              <tr>
                <th>예배 일시</th><td><strong>{html.escape(cs['start_date'])}({html.escape(cs.get('weekday_kr') or '')}) {html.escape(cs.get('start_time') or '13:30')} ~ {html.escape(cs.get('estimated_end_time') or '')} (총 {cs.get('total_duration_minutes', 0)}분)</strong></td>
                <th>장소 / 버전</th><td>{html.escape(cs.get('location') or '본당')} · {html.escape(cs.get('publish_stage') or '작업본')} (v{cs['version']})</td>
              </tr>
              <tr>
                <th>설교 정보</th><td><strong>{html.escape(cs.get('preacher_name') or '미정')}</strong> · 제목: {html.escape(cs.get('sermon_title') or '미입력')} · 본문: {html.escape(cs.get('scripture') or '미입력')}</td>
                <th>예배위원</th><td>인도: {html.escape(roles.get('예배 인도', '미정'))} / 초청: {html.escape(roles.get('예배로 초청', '미정'))} / 기도: {html.escape(roles.get('대표기도', '미정'))} / 봉헌: {html.escape(roles.get('봉헌', '미정'))} / 방송: {html.escape(roles.get('방송', '미정'))}</td>
              </tr>
            </table>
            <table class="cue">
              <thead><tr>
                <th style="width:32px;">순</th><th style="width:82px;">Time</th><th style="width:42px;">R/T</th>
                <th style="width:105px;">예배 순서</th><th>세부 내용</th><th style="width:82px;">담당자</th>
                <th style="width:88px;">위치</th><th style="width:64px;">조명</th><th>방송 · 자막 · 음향</th><th>준비 · 특이사항</th>
              </tr></thead>
              <tbody>{''.join(items_html)}</tbody>
            </table>
            <div class="page-break"></div>
            <h2>2페이지 · 광고 멘트 · 주보 · 영상 자막 3영역 비교표 ({html.escape(cs['start_date'])})</h2>
            <table class="cue">
              <thead><tr><th style="width:36px;">번호</th><th style="width:125px;">광고 제목</th><th>구두광고 멘트</th><th>주보 문안</th><th>영상 자막</th></tr></thead>
              <tbody>{''.join(comp_html) or '<tr><td colspan="5">해당 주일 활성 광고가 없습니다.</td></tr>'}</tbody>
            </table>
            </body></html>"""
            raw = cs_html.encode("utf-8")
            self.send_response(200)
            if fmt == "word":
                self.send_header("Content-Type", "application/msword; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="suwonsung_cuesheet_{cs["start_date"]}.doc"')
            else:
                self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        m = re.match(r"^/api/cuesheets/(\d+)/publish$", path)
        if m and method == "POST":
            snap = publish_cuesheet_snapshot(conn, user, int(m.group(1)))
            self._send_json({"published": snap})
            return

        # Worship Cuesheets
        if path == "/api/cuesheets" and method == "GET":
            self._send_json({"cuesheets": list_cuesheets(conn)})
            return

        if path == "/api/cuesheets" and method == "POST":
            body = self._read_json()
            cs = create_or_clone_cuesheet(conn, user, int(body["worship_service_id"]), int(body["clone_from_id"]) if body.get("clone_from_id") else None)
            self._send_json({"cuesheet": cs}, status=201)
            return

        m = re.match(r"^/api/cuesheets/(\d+)$", path)
        if m and method == "GET":
            self._send_json({"cuesheet": get_cuesheet(conn, int(m.group(1)), qs.get("view", "all"))})
            return
        if m and method == "PUT":
            self._send_json({"cuesheet": update_cuesheet(conn, user, int(m.group(1)), self._read_json())})
            return

        m = re.match(r"^/api/cuesheets/(\d+)/versions/(\d+)$", path)
        if m and method == "GET":
            vrow = dict_from_row(conn.execute("SELECT * FROM worship_cuesheet_versions WHERE cuesheet_id = ? AND id = ?", (int(m.group(1)), int(m.group(2)))).fetchone())
            if not vrow:
                raise ValueError("버전 정보를 찾을 수 없습니다.")
            vrow["snapshot"] = json.loads(vrow["snapshot_json"])
            self._send_json({"version": vrow})
            return

        # Education Programs & Sessions (auto-synced to events!)
        if path == "/api/education" and method == "GET":
            progs = dicts_from_rows(
                conn.execute(
                    """
                    SELECT ep.*, u.name AS lead_name, u.title AS lead_title, d.name AS department_name
                    FROM education_programs ep
                    LEFT JOIN users u ON u.id = ep.lead_user_id
                    LEFT JOIN departments d ON d.id = ep.department_id
                    ORDER BY ep.start_date DESC, ep.id DESC
                    """
                ).fetchall()
            )
            for p in progs:
                if not can_view_restricted(user, p.get("lead_user_id")):
                    p["restricted_roster_notes"] = None
                p["sessions"] = dicts_from_rows(
                    conn.execute(
                        """
                        SELECT es.*, e.start_date, e.start_time, e.end_time, e.location
                        FROM education_sessions es
                        LEFT JOIN events e ON e.id = es.event_id
                        WHERE es.program_id = ? ORDER BY es.session_no ASC
                        """,
                        (p["id"],),
                    ).fetchall()
                )
            self._send_json({"programs": progs})
            return

        if path == "/api/education" and method == "POST":
            body = self._read_json()
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO education_programs(
                    title, cohort, semester, lead_user_id, department_id, target_audience,
                    recruit_period, recruit_capacity, start_date, end_date, location, total_sessions,
                    materials, status, graduation_date, restricted_roster_notes, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body["title"], body.get("cohort", ""), body.get("semester", ""),
                    body.get("lead_user_id") or user["id"], body.get("department_id") or user.get("department_id"),
                    body.get("target_audience", ""), body.get("recruit_period", ""), int(body.get("recruit_capacity") or 0),
                    body.get("start_date"), body.get("end_date"), body.get("location", ""),
                    int(body.get("total_sessions") or 0), body.get("materials", ""), body.get("status", "진행 중"),
                    body.get("graduation_date"), body.get("restricted_roster_notes", ""), user["id"], now, now,
                ),
            )
            self._send_json({"id": cur.lastrowid}, status=201)
            return

        m = re.match(r"^/api/education/(\d+)/sessions$", path)
        if m and method == "POST":
            prog_id = int(m.group(1))
            body = self._read_json()
            prog = dict_from_row(conn.execute("SELECT * FROM education_programs WHERE id = ?", (prog_id,)).fetchone())
            if not prog:
                raise ValueError("양육 과정을 찾을 수 없습니다.")
            # Auto-create calendar event for the session (Single Source of Truth!)
            ev_res = create_event(
                conn,
                user,
                {
                    "title": f"{prog['title']} {prog.get('cohort', '')} {body.get('session_no', 1)}회차: {body['lecture_title']}".strip(),
                    "ministry_type_name": "양육 과정",
                    "department_id": prog.get("department_id"),
                    "start_date": body["start_date"],
                    "end_date": body["start_date"],
                    "start_time": body.get("start_time"),
                    "end_time": body.get("end_time"),
                    "location": body.get("location") or prog.get("location", ""),
                    "lead_user_id": prog.get("lead_user_id") or user["id"],
                    "status": "확정",
                    "preparation_notes": body.get("preparation_notes", ""),
                    "source_type": "education",
                },
                source="education",
            )
            cur = conn.execute(
                """
                INSERT INTO education_sessions(program_id, event_id, session_no, lecture_title, instructor_name, preparation_notes, status, attendance_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prog_id, ev_res["event"]["id"], int(body.get("session_no") or 1), body["lecture_title"],
                    body.get("instructor_name", ""), body.get("preparation_notes", ""), body.get("status", "예정"), 0,
                ),
            )
            self._send_json({"id": cur.lastrowid, "event_id": ev_res["event"]["id"]}, status=201)
            return

        m = re.match(r"^/api/education/sessions/(\d+)$", path)
        if m and method == "PUT":
            sess_id = int(m.group(1))
            body = self._read_json()
            sess = dict_from_row(conn.execute("SELECT * FROM education_sessions WHERE id = ?", (sess_id,)).fetchone())
            if not sess:
                raise ValueError("양육 회차를 찾을 수 없습니다.")
            conn.execute(
                "UPDATE education_sessions SET lecture_title=?, instructor_name=?, status=?, preparation_notes=?, attendance_count=? WHERE id=?",
                (
                    body.get("lecture_title", sess["lecture_title"]),
                    body.get("instructor_name", sess["instructor_name"]),
                    body.get("status", sess["status"]),
                    body.get("preparation_notes", sess["preparation_notes"]),
                    int(body.get("attendance_count", sess["attendance_count"])),
                    sess_id,
                ),
            )
            if sess.get("event_id") and (body.get("status") == "휴강" or body.get("location") or body.get("start_date")):
                ev_patch: Dict[str, Any] = {"reason": "양육 회차 변경 반영"}
                if body.get("status") == "휴강":
                    ev_patch["status"] = "취소"
                    ev_patch["cancel_reason"] = "양육 과정 휴강"
                if body.get("location"):
                    ev_patch["location"] = body["location"]
                if body.get("start_date"):
                    ev_patch["start_date"] = body["start_date"]
                    ev_patch["end_date"] = body["start_date"]
                update_event(conn, user, sess["event_id"], ev_patch, source="education")
            self._send_json({"ok": True})
            return

        # Projects & Tasks
        if path == "/api/projects" and method == "GET":
            projs = dicts_from_rows(
                conn.execute(
                    """
                    SELECT p.*, u.name AS lead_name, u.title AS lead_title, d.name AS department_name
                    FROM projects p
                    LEFT JOIN users u ON u.id = p.lead_user_id
                    LEFT JOIN departments d ON d.id = p.department_id
                    ORDER BY p.start_date DESC, p.id DESC
                    """
                ).fetchall()
            )
            for p in projs:
                tasks = dicts_from_rows(
                    conn.execute(
                        "SELECT t.*, u.name AS assignee_name FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id WHERE t.project_id = ? ORDER BY t.status ASC, COALESCE(t.due_date,'9999-12-31') ASC",
                        (p["id"],),
                    ).fetchall()
                )
                p["tasks"] = tasks
                done = sum(1 for t in tasks if t["status"] == "완료")
                p["progress_pct"] = int(round((done / len(tasks)) * 100)) if tasks else 0
                p["events"] = dicts_from_rows(
                    conn.execute("SELECT id, title, start_date, start_time, location, status FROM events WHERE project_id = ? ORDER BY start_date ASC", (p["id"],)).fetchall()
                )
            self._send_json({"projects": projs})
            return

        if path == "/api/projects" and method == "POST":
            body = self._read_json()
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO projects(title, category, department_id, lead_user_id, start_date, end_date, status, overview, purpose, budget_summary, risk_notes, expected_outcomes, created_by, updated_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body["title"], body.get("category", "특별행사"), body.get("department_id") or user.get("department_id"),
                    body.get("lead_user_id") or user["id"], body.get("start_date"), body.get("end_date"),
                    body.get("status", "기획 중"), body.get("overview", ""), body.get("purpose", ""),
                    body.get("budget_summary", ""), body.get("risk_notes", ""), body.get("expected_outcomes", ""),
                    user["id"], user["id"], now, now,
                ),
            )
            pid = cur.lastrowid
            if body.get("start_date"):
                create_event(
                    conn, user,
                    {
                        "title": body["title"],
                        "ministry_type_name": body.get("category") if body.get("category") in ("수련회", "비전트립") else "기타",
                        "department_id": body.get("department_id") or user.get("department_id"),
                        "start_date": body["start_date"],
                        "end_date": body.get("end_date") or body["start_date"],
                        "is_all_day": 1,
                        "location": body.get("location", ""),
                        "location_confirmed": 1 if body.get("location") else 0,
                        "lead_user_id": body.get("lead_user_id") or user["id"],
                        "status": "예정",
                        "project_id": pid,
                        "source_type": "project",
                    },
                    source="project",
                )
            self._send_json({"id": pid}, status=201)
            return

        if path == "/api/tasks" and method == "POST":
            body = self._read_json()
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO tasks(title, project_id, event_id, assignee_id, due_date, status, priority, follow_up_notes, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body["title"], body.get("project_id") or None, body.get("event_id") or None,
                    body.get("assignee_id") or user["id"], body.get("due_date") or None,
                    body.get("status", "진행 전"), body.get("priority", "보통"), body.get("follow_up_notes", ""),
                    user["id"], now, now,
                ),
            )
            event_bus.publish("task_updated", {"task_id": cur.lastrowid})
            self._send_json({"id": cur.lastrowid}, status=201)
            return

        m = re.match(r"^/api/tasks/(\d+)$", path)
        if m and method == "PUT":
            tid = int(m.group(1))
            body = self._read_json()
            row = dict_from_row(conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())
            if not row:
                raise ValueError("업무를 찾을 수 없습니다.")
            new_st = body.get("status", row["status"])
            comp = now_iso() if new_st == "완료" and row["status"] != "완료" else row["completed_at"]
            conn.execute(
                "UPDATE tasks SET title=?, assignee_id=?, due_date=?, status=?, priority=?, follow_up_notes=?, completed_at=?, updated_at=? WHERE id=?",
                (
                    body.get("title", row["title"]), body.get("assignee_id", row["assignee_id"]),
                    body.get("due_date", row["due_date"]), new_st, body.get("priority", row["priority"]),
                    body.get("follow_up_notes", row["follow_up_notes"]), comp, now_iso(), tid,
                ),
            )
            event_bus.publish("task_updated", {"task_id": tid, "status": new_st})
            self._send_json({"ok": True})
            return

        # Section 28: Shared Admin Office (공동 행정실: 업무시트, 차량, 공간, 비품, 맞춤 신청서)
        if path == "/api/office/resources" and method == "GET":
            self._send_json(get_shared_resources(conn, user, include_inactive=(qs.get("include_inactive") == "1")))
            return

        if path == "/api/office/resources" and method == "POST":
            self._send_json({"resource": upsert_shared_resource(conn, user, self._read_json())}, status=201)
            return

        m = re.match(r"^/api/office/resources/(\d+)$", path)
        if m and method == "PUT":
            self._send_json({"resource": upsert_shared_resource(conn, user, self._read_json(), int(m.group(1)))})
            return

        m = re.match(r"^/api/office/resources/(\d+)/pref$", path)
        if m and method == "POST":
            body = self._read_json()
            self._send_json(toggle_resource_pref(conn, user, int(m.group(1)), body.get("is_favorite"), bool(body.get("mark_opened"))))
            return

        if path == "/api/office/vehicles" and method == "GET":
            self._send_json(list_vehicles_and_bookings(conn, user))
            return

        if path == "/api/office/vehicles" and method == "POST":
            self._send_json({"vehicle": create_vehicle(conn, user, self._read_json())}, status=201)
            return

        if path == "/api/office/vehicle-bookings" and method == "POST":
            self._send_json(create_vehicle_booking(conn, user, self._read_json()), status=201)
            return

        m = re.match(r"^/api/office/vehicle-bookings/(\d+)$", path)
        if m and method == "PUT":
            self._send_json({"booking": update_vehicle_booking(conn, user, int(m.group(1)), self._read_json())})
            return

        if path == "/api/office/spaces" and method == "GET":
            self._send_json(list_spaces_and_bookings(conn))
            return

        if path == "/api/office/space-bookings" and method == "POST":
            self._send_json({"booking": create_space_booking(conn, user, self._read_json())}, status=201)
            return

        if path == "/api/office/equipment" and method == "GET":
            self._send_json(list_equipment_and_loans(conn))
            return

        if path == "/api/office/equipment-loans" and method == "POST":
            self._send_json({"loan": create_equipment_loan(conn, user, self._read_json())}, status=201)
            return

        m = re.match(r"^/api/office/equipment-loans/(\d+)$", path)
        if m and method == "PUT":
            body = self._read_json()
            lid = int(m.group(1))
            st_val = body.get("status", "반납 완료")
            conn.execute(
                "UPDATE equipment_loans SET status=?, condition_note=?, returned_at=CASE WHEN ?='반납 완료' THEN ? ELSE returned_at END, updated_at=? WHERE id=?",
                (st_val, body.get("condition_note", ""), st_val, now_iso(), now_iso(), lid),
            )
            self._send_json({"ok": True})
            return

        if path == "/api/office/forms" and method == "GET":
            self._send_json(list_custom_forms(conn, user))
            return

        if path == "/api/office/forms" and method == "POST":
            self._send_json({"form": create_custom_form(conn, user, self._read_json())}, status=201)
            return

        m = re.match(r"^/api/office/forms/(\d+)/submit$", path)
        if m and method == "POST":
            self._send_json({"submission": submit_custom_form(conn, user, int(m.group(1)), self._read_json().get("answers") or {})}, status=201)
            return

        m = re.match(r"^/api/office/submissions/(\d+)$", path)
        if m and method == "PUT":
            if not can_manage_all(user):
                raise PermissionError("신청서 승인/반려는 관리자 또는 총괄 교역자만 가능합니다.")
            body = self._read_json()
            conn.execute(
                "UPDATE custom_form_submissions SET status=?, review_note=?, reviewer_id=?, updated_at=? WHERE id=?",
                (body.get("status", "승인"), body.get("review_note", ""), user["id"], now_iso(), int(m.group(1))),
            )
            self._send_json({"ok": True})
            return

        # External Church Wedding Schedule Sync (swsyouth.org -> swswedding public JSON)
        if path == "/api/integrations/swswedding/sync" and method == "POST":
            body = self._read_json()
            res = sync_swswedding_to_calendar(
                conn,
                user,
                raw_items=body.get("items"),
                api_url=body.get("api_url"),
            )
            self._send_json(res)
            return

        # Knowledge Archive (Markdown .md Weekly Reports / Cuesheets & Precedent Search)
        if path == "/api/knowledge" and method == "GET":
            res = search_knowledge_precedents(
                conn,
                user,
                query=qs.get("q", ""),
                doc_type=qs.get("doc_type", ""),
                year=qs.get("year", ""),
            )
            self._send_json(res)
            return

        if path == "/api/knowledge/bulk" and method == "POST":
            body = self._read_json()
            docs_list = body.get("docs") or []
            if not docs_list and body.get("content_md"):
                docs_list = [body]
            self._send_json(bulk_import_knowledge_docs(conn, user, docs_list), status=201)
            return

        m = re.match(r"^/api/knowledge/(\d+)$", path)
        if m and method == "GET":
            self._send_json({"doc": get_knowledge_doc(conn, user, int(m.group(1)))})
            return
        if m and method == "DELETE":
            delete_knowledge_doc(conn, user, int(m.group(1)))
            self._send_json({"ok": True})
            return

        # Announcements
        if path == "/api/announcements" and method == "GET":
            rows = dicts_from_rows(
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
                    """,
                    (user["id"],),
                ).fetchall()
            )
            visible = []
            for a in rows:
                if a["visibility"] == "restricted" and not can_view_restricted(user, a["author_id"]):
                    continue
                if user["role"] == "department_staff" and a["visibility"] == "department" and a["department_id"] != user.get("department_id"):
                    continue
                visible.append(a)
            self._send_json({"announcements": visible})
            return

        if path == "/api/announcements" and method == "POST":
            body = self._read_json()
            now = now_iso()
            cur = conn.execute(
                """
                INSERT INTO announcements(title, content, category, is_pinned, is_updated_highlight, related_event_id, department_id, visibility, author_id, created_at, updated_by, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body["title"].strip(), body["content"].strip(), body.get("category", "일반공지"),
                    1 if body.get("is_pinned") else 0, body.get("related_event_id") or None,
                    body.get("department_id") or user.get("department_id"), body.get("visibility", "public_staff"),
                    user["id"], now, user["id"], now,
                ),
            )
            aid = cur.lastrowid
            sync_mentions(
                conn, "announcement", aid,
                f"{body['title']} {body['content']}",
                user["id"], title_hint=body["title"], link_hash="#announcements",
                is_restricted=(body.get("visibility") == "restricted"),
            )
            if body.get("is_pinned"):
                for urow in conn.execute("SELECT id FROM users WHERE is_active = 1 AND id != ?", (user["id"],)).fetchall():
                    create_notification(conn, urow["id"], "important_notice", f"[중요공지] {body['title']}", body["content"][:100], "#announcements", dedupe_key=f"ann-{aid}-{urow['id']}")
            log_audit(conn, "announcement", aid, "create", user["id"], None, {"title": body["title"]}, "공지사항 등록")
            event_bus.publish("announcement_updated", {"announcement_id": aid})
            self._send_json({"id": aid}, status=201)
            return

        m = re.match(r"^/api/announcements/(\d+)/read$", path)
        if m and method == "POST":
            conn.execute(
                "INSERT OR REPLACE INTO announcement_reads(announcement_id, user_id, read_at) VALUES (?, ?, ?)",
                (int(m.group(1)), user["id"], now_iso()),
            )
            self._send_json({"ok": True})
            return

        # Documents
        if path == "/api/documents" and method == "GET":
            rows = dicts_from_rows(
                conn.execute(
                    """
                    SELECT d.*, u.name AS author_name, dep.name AS department_name,
                           e.title AS related_event_title, p.title AS related_project_title
                    FROM documents d
                    JOIN users u ON u.id = d.author_id
                    LEFT JOIN departments dep ON dep.id = d.department_id
                    LEFT JOIN events e ON e.id = d.related_event_id
                    LEFT JOIN projects p ON p.id = d.related_project_id
                    ORDER BY d.updated_at DESC
                    """
                ).fetchall()
            )
            allowed = []
            for d in rows:
                if not can_access_document(user, d):
                    continue
                d["versions"] = dicts_from_rows(
                    conn.execute("SELECT dv.*, u.name AS uploaded_by_name FROM document_versions dv LEFT JOIN users u ON u.id = dv.uploaded_by WHERE dv.document_id = ? ORDER BY dv.version_no DESC", (d["id"],)).fetchall()
                )
                allowed.append(d)
            self._send_json({"documents": allowed})
            return

        if path == "/api/documents" and method == "POST":
            body = self._read_json()
            now = now_iso()
            vis = body.get("visibility", "public_staff")
            is_res = 1 if (body.get("is_restricted") or vis == "restricted") else 0
            cur = conn.execute(
                """
                INSERT INTO documents(title, category, doc_stage, department_id, related_event_id, related_project_id, drive_file_id, drive_url, visibility, is_restricted, current_version, notes, author_id, created_at, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    body["title"].strip(), body.get("category", "기타"), body.get("doc_stage", "원본"),
                    body.get("department_id") or user.get("department_id"),
                    body.get("related_event_id") or None, body.get("related_project_id") or None,
                    body.get("drive_file_id", ""), body.get("drive_url", ""),
                    vis, is_res, body.get("notes", ""), user["id"], now, user["id"], now,
                ),
            )
            doc_id = cur.lastrowid
            conn.execute(
                "INSERT INTO document_versions(document_id, version_no, doc_stage, drive_url, change_note, uploaded_by, created_at) VALUES (?, 1, ?, ?, '최초 등록', ?, ?)",
                (doc_id, body.get("doc_stage", "원본"), body.get("drive_url", ""), user["id"], now),
            )
            log_audit(conn, "document", doc_id, "create", user["id"], None, {"title": body["title"], "visibility": vis}, "자료 등록")
            event_bus.publish("document_updated", {"document_id": doc_id})
            self._send_json({"id": doc_id}, status=201)
            return

        m = re.match(r"^/api/documents/(\d+)/version$", path)
        if m and method == "POST":
            doc_id = int(m.group(1))
            doc = dict_from_row(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())
            if not doc or not can_access_document(user, doc):
                raise PermissionError("자료에 접근할 권한이 없습니다.")
            body = self._read_json()
            next_v = int(doc["current_version"]) + 1
            now = now_iso()
            stage = body.get("doc_stage", doc["doc_stage"])
            durl = body.get("drive_url", doc["drive_url"])
            conn.execute(
                "INSERT INTO document_versions(document_id, version_no, doc_stage, drive_url, change_note, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (doc_id, next_v, stage, durl, body.get("change_note", f"v{next_v} 업데이트"), user["id"], now),
            )
            conn.execute(
                "UPDATE documents SET current_version=?, doc_stage=?, drive_url=?, updated_by=?, updated_at=? WHERE id=?",
                (next_v, stage, durl, user["id"], now, doc_id),
            )
            self._send_json({"ok": True, "version": next_v})
            return

        # AI Pastoral Assistant & Search
        if path == "/api/ai/history" and method == "GET":
            rows = dicts_from_rows(
                conn.execute(
                    """
                    SELECT er.*, mi.raw_text, mi.message_date, mi.source_channel, mi.status AS inbox_status,
                           u.name AS submitted_by_name
                    FROM ai_extraction_results er
                    JOIN message_inbox mi ON mi.id = er.inbox_id
                    JOIN users u ON u.id = mi.submitted_by
                    ORDER BY er.id DESC LIMIT 20
                    """
                ).fetchall()
            )
            for r in rows:
                r["parsed_items"] = json.loads(r.get("parsed_items_json") or "[]")
                r["conflicts"] = json.loads(r.get("conflicts_json") or "[]")
                r["warnings"] = json.loads(r.get("warnings_json") or "[]")
            self._send_json({"history": rows})
            return

        if path == "/api/ai/analyze" and method == "POST":
            body = self._read_json()
            res = analyze_kakao_message(
                conn,
                user,
                body.get("raw_text", ""),
                body.get("message_date") or None,
                body.get("source_channel", "kakao_paste"),
                body.get("uploaded_filename", ""),
            )
            self._send_json(res, status=201)
            return

        m = re.match(r"^/api/ai/extractions/(\d+)/approve$", path)
        if m and method == "POST":
            body = self._read_json()
            res = approve_extraction_result(conn, user, int(m.group(1)), body.get("approved_indices"), body.get("overrides"))
            self._send_json(res)
            return

        m = re.match(r"^/api/ai/extractions/(\d+)/reject$", path)
        if m and method == "POST":
            eid = int(m.group(1))
            row = conn.execute("SELECT inbox_id FROM ai_extraction_results WHERE id = ?", (eid,)).fetchone()
            if not row:
                raise ValueError("분석 결과를 찾을 수 없습니다.")
            conn.execute("UPDATE ai_extraction_results SET review_status='반려', reviewed_by=?, applied_at=? WHERE id=?", (user["id"], now_iso(), eid))
            conn.execute("UPDATE message_inbox SET status='반려' WHERE id=?", (row["inbox_id"],))
            self._send_json({"ok": True})
            return

        if path == "/api/search" and method == "GET":
            self._send_json(search_workspace(conn, user, qs.get("q", "")))
            return

        # Notifications
        if path == "/api/notifications" and method == "GET":
            rows = dicts_from_rows(
                conn.execute("SELECT * FROM notifications WHERE user_id = ? ORDER BY is_read ASC, id DESC LIMIT 30", (user["id"],)).fetchall()
            )
            unread = sum(1 for r in rows if not r["is_read"])
            self._send_json({"notifications": rows, "unread_count": unread})
            return

        if path == "/api/notifications/read-all" and method == "POST":
            conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
            self._send_json({"ok": True})
            return

        m = re.match(r"^/api/notifications/(\d+)/read$", path)
        if m and method == "POST":
            conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (int(m.group(1)), user["id"]))
            self._send_json({"ok": True})
            return

        # Admin Console (strict system_admin / lead_pastor RBAC)
        if path.startswith("/api/admin/"):
            if not has_role(user, "system_admin", "lead_pastor"):
                raise PermissionError("관리자 설정은 시스템 관리자 또는 총괄 교역자만 접근할 수 있습니다.")

            if path == "/api/admin/users" and method == "GET":
                rows = dicts_from_rows(
                    conn.execute(
                        "SELECT u.id, u.email, u.name, u.title, u.role, u.department_id, u.is_active, u.can_view_restricted, u.sort_order, u.created_at, d.name AS department_name FROM users u LEFT JOIN departments d ON d.id = u.department_id ORDER BY u.sort_order ASC, u.id ASC"
                    ).fetchall()
                )
                invites = dicts_from_rows(conn.execute("SELECT * FROM user_invites ORDER BY id DESC LIMIT 20").fetchall())
                self._send_json({"users": rows, "invites": invites})
                return

            if path == "/api/admin/invites" and method == "POST":
                if not has_role(user, "system_admin"):
                    raise PermissionError("사용자 초대는 시스템 관리자만 생성할 수 있습니다.")
                body = self._read_json()
                inv = create_invite(
                    conn, user, body["email"], body.get("name", ""), body.get("title", "목사"),
                    body.get("role", "pastor"), body.get("department_id") or None, bool(body.get("can_view_restricted")),
                )
                self._send_json({"invite": inv}, status=201)
                return

            m = re.match(r"^/api/admin/users/(\d+)$", path)
            if m and method == "PUT":
                if not has_role(user, "system_admin"):
                    raise PermissionError("계정 상태 및 권한 변경은 시스템 관리자만 가능합니다.")
                target_id = int(m.group(1))
                body = self._read_json()
                target = dict_from_row(conn.execute("SELECT id, email, name, role, department_id, is_active, can_view_restricted FROM users WHERE id = ?", (target_id,)).fetchone())
                if not target:
                    raise ValueError("사용자를 찾을 수 없습니다.")
                new_active = 1 if body.get("is_active", target["is_active"]) else 0
                conn.execute(
                    "UPDATE users SET role=?, department_id=?, is_active=?, can_view_restricted=?, updated_at=? WHERE id=?",
                    (
                        body.get("role", target["role"]),
                        body.get("department_id", target["department_id"]),
                        new_active,
                        1 if body.get("can_view_restricted", target["can_view_restricted"]) else 0,
                        now_iso(),
                        target_id,
                    ),
                )
                # Immediately revoke all active sessions upon deactivation (Scenario #13!)
                if not new_active:
                    revoke_all_user_sessions(conn, target_id)
                log_audit(conn, "user", target_id, "admin_update", user["id"], target, body, body.get("reason", "관리자 계정/권한 수정"))
                self._send_json({"ok": True})
                return

            if path == "/api/admin/ministry-types" and method == "POST":
                body = self._read_json()
                cur = conn.execute(
                    "INSERT INTO ministry_types(name, color, is_worship, sort_order) VALUES (?, ?, ?, ?)",
                    (body["name"].strip(), body.get("color", "#1E3A5F"), 1 if body.get("is_worship") else 0, int(body.get("sort_order", 250))),
                )
                self._send_json({"id": cur.lastrowid}, status=201)
                return

            if path == "/api/admin/worship-roles" and method == "POST":
                body = self._read_json()
                cur = conn.execute(
                    "INSERT INTO worship_roles(name, category, is_rotatable, sort_order) VALUES (?, ?, ?, ?)",
                    (body["name"].strip(), body.get("category", "예배지원"), 1 if body.get("is_rotatable") else 0, int(body.get("sort_order", 150))),
                )
                self._send_json({"id": cur.lastrowid}, status=201)
                return

            if path == "/api/admin/settings" and method == "GET":
                rows = conn.execute("SELECT key, value_json, updated_at FROM system_settings").fetchall()
                settings = {r["key"]: json.loads(r["value_json"]) for r in rows}
                usage = dict_from_row(
                    conn.execute("SELECT COUNT(*) AS calls, COALESCE(SUM(prompt_tokens),0) AS prompt_tokens, COALESCE(SUM(completion_tokens),0) AS completion_tokens, COALESCE(SUM(estimated_cost_usd),0) AS cost_usd FROM ai_extraction_results").fetchone()
                )
                self._send_json({"settings": settings, "ai_usage": usage})
                return

            m = re.match(r"^/api/admin/settings/([a-zA-Z0-9_]+)$", path)
            if m and method == "PUT":
                if not has_role(user, "system_admin"):
                    raise PermissionError("시스템 설정 변경은 시스템 관리자만 가능합니다.")
                key = m.group(1)
                body = self._read_json()
                now = now_iso()
                conn.execute(
                    "INSERT INTO system_settings(key, value_json, updated_by, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                    (key, json.dumps(body, ensure_ascii=False), user["id"], now),
                )
                log_audit(conn, "system_settings", key, "update", user["id"], None, body, "시스템 설정 수정")
                self._send_json({"ok": True})
                return

            if path == "/api/admin/audit-logs" and method == "GET":
                rows = dicts_from_rows(
                    conn.execute(
                        "SELECT al.*, u.name AS actor_name FROM audit_logs al LEFT JOIN users u ON u.id = al.actor_id ORDER BY al.id DESC LIMIT 100"
                    ).fetchall()
                )
                self._send_json({"logs": rows})
                return

            if path == "/api/admin/backups" and method == "GET":
                self._send_json({"backups": list_backups(self.backup_dir or BACKUP_DIR)})
                return

            if path == "/api/admin/backups" and method == "POST":
                if not has_role(user, "system_admin"):
                    raise PermissionError("데이터 백업은 시스템 관리자만 실행할 수 있습니다.")
                body = self._read_json()
                info = create_backup(self.db_path or DATABASE_PATH, self.backup_dir or BACKUP_DIR, label=body.get("label", "manual"))
                log_audit(conn, "backup", info["filename"], "create", user["id"], None, info, "데이터베이스 백업 생성")
                self._send_json({"backup": info}, status=201)
                return

            if path == "/api/admin/backups/restore" and method == "POST":
                if not has_role(user, "system_admin"):
                    raise PermissionError("데이터 복구는 시스템 관리자만 실행할 수 있습니다.")
                body = self._read_json()
                info = restore_backup(body["filename"], self.db_path or DATABASE_PATH, self.backup_dir or BACKUP_DIR)
                self._send_json({"restore": info})
                return

            m = re.match(r"^/api/admin/backups/download/([^/]+)$", path)
            if m and method == "GET":
                bdir = self.backup_dir or BACKUP_DIR
                fname = os.path.basename(m.group(1))
                fpath = bdir / fname
                if not fpath.is_file():
                    raise FileNotFoundError("백업 파일을 찾을 수 없습니다.")
                data = fpath.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f"attachment; filename={fname}")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        self._send_error_json(404, f"요청한 API 경로를 찾을 수 없습니다: {path}", "not_found")


def create_server(host: str = APP_HOST, port: int = APP_PORT, db_path: Optional[Path] = None, backup_dir: Optional[Path] = None) -> ThreadingHTTPServer:
    target_db = db_path or DATABASE_PATH
    run_migrations(target_db)
    seed_initial_data(target_db, include_demo=True)
    if os.environ.get("ROSTER_MODE") == "suwonseong_youth":
        apply_real_youth_roster(target_db)
        # Auto-sync public swsyouth.org wedding schedule on cloud boot (non-fatal if offline)
        try:
            conn = get_db(target_db)
            try:
                actor = dict_from_row(conn.execute("SELECT * FROM users WHERE role = 'system_admin' ORDER BY sort_order ASC LIMIT 1").fetchone())
                if actor:
                    sync_swswedding_to_calendar(conn, actor)
                    conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    class ConfiguredHandler(MinistryHandler):
        pass

    ConfiguredHandler.db_path = target_db
    ConfiguredHandler.backup_dir = backup_dir or BACKUP_DIR
    return ThreadingHTTPServer((host, port), ConfiguredHandler)


if __name__ == "__main__":
    srv = create_server(APP_HOST, APP_PORT)
    print(f"============================================================")
    print(f"  수원성교회 청년공동체 (2027 UBUNTU) 서버 실행 중")
    print(f"  접속 주소: http://{APP_HOST}:{APP_PORT}")
    print(f"  데이터베이스: {DATABASE_PATH}")
    print(f"  시간대 기준: Asia/Seoul (KST)")
    print(f"============================================================")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 안전하게 종료합니다.")
        srv.server_close()
