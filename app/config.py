"""수원성 사역지원실 (Ministry Workspace) 설정 및 KST 시간 유틸리티."""
import os
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
KOREAN_WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


def load_dotenv(env_path: Path = None) -> None:
    path = env_path or (BASE_DIR / ".env")
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


load_dotenv()

APP_ENV = os.environ.get("APP_ENV", "development")
APP_HOST = os.environ.get("APP_HOST", "127.0.0.1")
APP_PORT = int(os.environ.get("PORT") or os.environ.get("APP_PORT") or "8080")
APP_SECRET_KEY = os.environ.get(
    "APP_SECRET_KEY",
    "dev-only-suwonseong-ministry-workspace-secret-change-in-prod",
)
DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", str(BASE_DIR / "data" / "ministry.db")))
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = (BASE_DIR / DATABASE_PATH).resolve()

BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", str(BASE_DIR / "backups")))
if not BACKUP_DIR.is_absolute():
    BACKUP_DIR = (BASE_DIR / BACKUP_DIR).resolve()

UPLOADS_DIR = Path(os.environ.get("UPLOADS_DIR", str(BASE_DIR / "data" / "uploads")))
if not UPLOADS_DIR.is_absolute():
    UPLOADS_DIR = (BASE_DIR / UPLOADS_DIR).resolve()

MIGRATIONS_DIR = BASE_DIR / "db" / "migrations"
STATIC_DIR = BASE_DIR / "app" / "static"


def now_kst() -> datetime:
    return datetime.now(KST)


def now_iso() -> str:
    return now_kst().strftime("%Y-%m-%dT%H:%M:%S+09:00")


def today_kst() -> date:
    return now_kst().date()


def today_str() -> str:
    return today_kst().isoformat()


def weekday_kr(d: date) -> str:
    return KOREAN_WEEKDAYS[d.weekday()]


def parse_date(s: str) -> date:
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def week_bounds(target: date = None):
    """월요일~주일 범위 반환 (한국 교회 주간 일정 기준)."""
    d = target or today_kst()
    monday = d - timedelta(days=d.weekday())
    sunday = monday + timedelta(days=6)
    return monday, sunday
