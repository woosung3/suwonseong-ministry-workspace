"""인증, 세션 쿠키, 초대 가입 및 서버·데이터베이스 이중 RBAC 권한 제어."""
import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional

from app.config import APP_SECRET_KEY, now_iso, now_kst
from app.db import dict_from_row, log_audit

ROLE_LABELS = {
    "system_admin": "시스템 관리자",
    "lead_pastor": "총괄 교역자",
    "pastor": "일반 교역자",
    "department_staff": "부서 담당자",
}

ROLE_LEVEL = {
    "department_staff": 1,
    "pastor": 2,
    "lead_pastor": 3,
    "system_admin": 4,
}


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120000)
    return f"pbkdf2_sha256${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, salt_hex, expected_hex = stored_hash.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt_hex)
        return hmac.compare_digest(candidate, stored_hash)
    except Exception:
        return False


def _hash_token(raw_token: str) -> str:
    return hmac.new(APP_SECRET_KEY.encode("utf-8"), raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def create_session(conn, user_id: int, user_agent: str = "", days: int = 7) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    expires = (now_kst() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    conn.execute(
        """
        INSERT INTO sessions(user_id, token_hash, expires_at, user_agent, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, token_hash, expires, user_agent[:200], now_iso()),
    )
    return raw_token


def revoke_session(conn, raw_token: str) -> None:
    if not raw_token:
        return
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (now_iso(), _hash_token(raw_token)),
    )


def revoke_all_user_sessions(conn, user_id: int) -> None:
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (now_iso(), user_id),
    )


def get_current_user(conn, raw_token: Optional[str]) -> Optional[Dict[str, Any]]:
    """세션 토큰 검증 + 계정 활성 상태 실시간 확인 (비활성화 즉시 접근 차단)."""
    if not raw_token:
        return None
    token_hash = _hash_token(raw_token)
    row = conn.execute(
        """
        SELECT u.id, u.email, u.name, u.title, u.role, u.department_id,
               u.is_active, u.can_view_restricted, d.name AS department_name, d.code AS department_code,
               s.expires_at, s.revoked_at
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        LEFT JOIN departments d ON d.id = u.department_id
        WHERE s.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()
    if not row:
        return None
    if row["revoked_at"] is not None:
        return None
    if not row["is_active"]:
        return None
    if row["expires_at"] < now_iso():
        return None
    user = dict_from_row(row)
    user.pop("expires_at", None)
    user.pop("revoked_at", None)
    user["role_label"] = ROLE_LABELS.get(user["role"], user["role"])
    return user


def has_role(user: Dict[str, Any], *allowed_roles: str) -> bool:
    return user is not None and user.get("role") in allowed_roles


def can_manage_all(user: Dict[str, Any]) -> bool:
    return has_role(user, "system_admin", "lead_pastor")


def can_view_restricted(user: Dict[str, Any], owner_id: Optional[int] = None) -> bool:
    """민감 자료 열람 권한: 작성자 본인이거나 명시적으로 can_view_restricted=1 부여된 경우만 허용.
    (시스템 관리자라도 별도 열람 권한이 없으면 차단 - 요구사항 3장 준수)"""
    if not user or not user.get("is_active"):
        return False
    if owner_id is not None and user["id"] == owner_id:
        return True
    return bool(user.get("can_view_restricted"))


def can_access_event(user: Dict[str, Any], event: Dict[str, Any]) -> bool:
    if not user or not user.get("is_active"):
        return False
    vis = event.get("visibility", "public_staff")
    is_res = bool(event.get("is_restricted"))
    owner_ids = {event.get("created_by"), event.get("lead_user_id")}

    if is_res or vis == "restricted":
        return can_view_restricted(user, event.get("created_by")) or (user["id"] == event.get("lead_user_id"))

    if vis == "private":
        return user["id"] in owner_ids

    if user["role"] == "department_staff":
        # 부서 담당자는 내부 교역자 일정·심방 차단, 단 공용 예배(방송/안내 지원 대상)와 본인 부서·본인 배정 일정은 열람 허용
        mtype_name = event.get("ministry_type_name", "")
        if mtype_name in ("교역자회의", "교역자 회식", "교역자 휴가", "교역자 출장", "심방 일정"):
            return False
        is_public_worship = bool(event.get("is_worship_type") or event.get("worship_service_id")) and vis == "public_staff"
        assigned_ids = {a.get("assignee_id") for a in event.get("assignments", []) if a.get("assignee_id")}
        if is_public_worship or user["id"] in assigned_ids or user["id"] in owner_ids:
            return True
        if event.get("department_id") and event["department_id"] == user.get("department_id"):
            return True
        return False

    if vis == "department":
        if can_manage_all(user) or user["id"] in owner_ids:
            return True
        return event.get("department_id") == user.get("department_id")

    return True


def sanitize_event_for_user(user: Dict[str, Any], event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """권한에 따라 이벤트 노출 여부 결정 및 busy_only 휴가/출장 세부 사유 마스킹."""
    if not can_access_event(user, event):
        return None
    ev = dict(event)
    if ev.get("visibility") == "busy_only":
        is_owner = user["id"] in (ev.get("created_by"), ev.get("lead_user_id"))
        if not is_owner and not can_manage_all(user):
            # 사적 사유/장소 숨기고 업무 부재 여부만 공유 (요구사항 12장)
            ev["preparation_notes"] = "업무 부재 (세부 사유 비공개)"
            ev["location"] = ""
    return ev


def can_access_document(user: Dict[str, Any], doc: Dict[str, Any]) -> bool:
    if not user or not user.get("is_active"):
        return False
    if bool(doc.get("is_restricted")) or doc.get("visibility") == "restricted":
        return can_view_restricted(user, doc.get("author_id"))
    if user["role"] == "department_staff":
        if doc.get("department_id") != user.get("department_id") and doc.get("author_id") != user["id"]:
            return False
    if doc.get("visibility") == "department":
        if not can_manage_all(user) and doc.get("department_id") != user.get("department_id") and doc.get("author_id") != user["id"]:
            return False
    return True


def create_invite(conn, actor: Dict[str, Any], email: str, name: str, title: str, role: str, department_id: Optional[int], can_res: bool) -> Dict[str, Any]:
    token = secrets.token_urlsafe(18)
    expires = (now_kst() + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    now = now_iso()
    cur = conn.execute(
        """
        INSERT INTO user_invites(email, name, title, role, department_id, can_view_restricted, token, expires_at, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (email.strip().lower(), name.strip(), title.strip() or "목사", role, department_id, 1 if can_res else 0, token, expires, actor["id"], now),
    )
    invite_id = cur.lastrowid
    log_audit(conn, "user_invite", invite_id, "create", actor["id"], None, {"email": email, "role": role}, "관리자 초대 생성")
    return {"id": invite_id, "email": email, "token": token, "expires_at": expires}
