-- 수원성 사역지원실 Migration 003
-- Section 28: 공동 행정실 (공동 업무시트·링크, 차량사용신청, 공간예약, 비품대여, 노코드 맞춤 신청서, 홈 바로가기/즐겨찾기)

-- 1. 공동 업무시트 및 외부 링크 (관리자 노코드 등록/수정/숨김)
CREATE TABLE IF NOT EXISTS shared_resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    url TEXT DEFAULT '',
    resource_type TEXT NOT NULL DEFAULT 'Google Sheets', -- Google Sheets, Google Docs, Google Forms, Google Drive, NAS, 외부 링크
    department_id INTEGER REFERENCES departments(id),
    owner_user_id INTEGER REFERENCES users(id),
    visibility TEXT NOT NULL DEFAULT 'public_staff' CHECK(visibility IN ('public_staff','department','admin_only','restricted')),
    sort_order INTEGER NOT NULL DEFAULT 100,
    is_home_pinned INTEGER NOT NULL DEFAULT 0,           -- 관리자 공통 홈 바로가기
    is_active INTEGER NOT NULL DEFAULT 1,
    integration_mode TEXT NOT NULL DEFAULT 'link' CHECK(integration_mode IN ('link','embed','sheets_api')),
    last_synced_at TEXT,
    created_by INTEGER REFERENCES users(id),
    updated_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_resource_prefs (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resource_id INTEGER NOT NULL REFERENCES shared_resources(id) ON DELETE CASCADE,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    last_opened_at TEXT,
    PRIMARY KEY (user_id, resource_id)
);

-- 2. 차량 관리 및 차량사용신청 (중복 예약 DB 수준 차단)
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    plate_number TEXT DEFAULT '',
    capacity INTEGER NOT NULL DEFAULT 9,
    vehicle_type TEXT NOT NULL DEFAULT '승합차',
    manager_user_id INTEGER REFERENCES users(id),
    is_available INTEGER NOT NULL DEFAULT 1,
    maintenance_notes TEXT DEFAULT '',
    maintenance_start TEXT,
    maintenance_end TEXT,
    approval_mode TEXT NOT NULL DEFAULT 'instant' CHECK(approval_mode IN ('instant','approval')),
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicle_bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    start_datetime TEXT NOT NULL,      -- YYYY-MM-DD HH:MM (Asia/Seoul)
    end_datetime TEXT NOT NULL,
    requester_id INTEGER NOT NULL REFERENCES users(id),
    driver_name TEXT NOT NULL,
    department_id INTEGER REFERENCES departments(id),
    purpose TEXT NOT NULL,
    destination TEXT DEFAULT '',
    passenger_count INTEGER NOT NULL DEFAULT 1,
    related_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    calendar_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    approval_status TEXT NOT NULL DEFAULT '확정' CHECK(approval_status IN ('승인 대기','확정','반려','취소')),
    is_returned INTEGER NOT NULL DEFAULT 0,
    returned_at TEXT,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vbook_time ON vehicle_bookings(vehicle_id, start_datetime, end_datetime);

-- 3. 공간 관리 및 공간 사용 신청 (예배·양육·행사 일정과 자동 충돌 검사)
CREATE TABLE IF NOT EXISTS spaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    floor_location TEXT DEFAULT '',
    capacity INTEGER NOT NULL DEFAULT 30,
    available_hours TEXT DEFAULT '06:00~22:00',
    equipment_notes TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS space_bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    booking_date TEXT NOT NULL,        -- YYYY-MM-DD
    start_time TEXT NOT NULL,          -- HH:MM
    end_time TEXT NOT NULL,            -- HH:MM
    requester_id INTEGER NOT NULL REFERENCES users(id),
    department_id INTEGER REFERENCES departments(id),
    purpose TEXT NOT NULL,
    is_recurring INTEGER NOT NULL DEFAULT 0,
    approval_status TEXT NOT NULL DEFAULT '확정' CHECK(approval_status IN ('승인 대기','확정','반려','취소')),
    related_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    is_cleaned_up INTEGER NOT NULL DEFAULT 0,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 4. 비품 및 장비 대여/반납 (잔여 수량 기반 중복 체크)
CREATE TABLE IF NOT EXISTS equipment_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    total_qty INTEGER NOT NULL DEFAULT 1,
    storage_location TEXT DEFAULT '',
    manager_user_id INTEGER REFERENCES users(id),
    is_active INTEGER NOT NULL DEFAULT 1,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS equipment_loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id INTEGER NOT NULL REFERENCES equipment_items(id) ON DELETE CASCADE,
    requester_id INTEGER NOT NULL REFERENCES users(id),
    quantity INTEGER NOT NULL DEFAULT 1,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    purpose TEXT NOT NULL,
    related_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT '대여 중' CHECK(status IN ('신청','대여 중','반납 완료','파손/분실','취소')),
    condition_note TEXT DEFAULT '',
    returned_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 5. 관리자 맞춤형 노코드 신청서 빌더 (개발자 없이 새 행정 신청서 생성)
CREATE TABLE IF NOT EXISTS custom_forms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    category TEXT NOT NULL DEFAULT '행정 신청',
    requires_approval INTEGER NOT NULL DEFAULT 1,
    visibility TEXT NOT NULL DEFAULT 'public_staff',
    is_active INTEGER NOT NULL DEFAULT 1,
    is_home_pinned INTEGER NOT NULL DEFAULT 0,
    fields_json TEXT NOT NULL DEFAULT '[]', -- [{"key","label","type","required","options"}]
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_form_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    form_id INTEGER NOT NULL REFERENCES custom_forms(id) ON DELETE CASCADE,
    submitter_id INTEGER NOT NULL REFERENCES users(id),
    answers_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT '접수' CHECK(status IN ('접수','승인 대기','승인','반려','완료')),
    reviewer_id INTEGER REFERENCES users(id),
    review_note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
