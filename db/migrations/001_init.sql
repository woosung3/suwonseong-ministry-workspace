-- 수원성 사역지원실 (Ministry Workspace)
-- SQLite 3 Schema Migration 001 (Asia/Seoul ISO-8601 timestamps)
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '목사',
    role TEXT NOT NULL CHECK(role IN ('system_admin', 'lead_pastor', 'pastor', 'department_staff')),
    department_id INTEGER REFERENCES departments(id),
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    can_view_restricted INTEGER NOT NULL DEFAULT 0,
    google_sub TEXT UNIQUE,
    phone_masked TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '목사',
    role TEXT NOT NULL CHECK(role IN ('system_admin', 'lead_pastor', 'pastor', 'department_staff')),
    department_id INTEGER REFERENCES departments(id),
    can_view_restricted INTEGER NOT NULL DEFAULT 0,
    token TEXT UNIQUE NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT UNIQUE NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    user_agent TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ministry_types (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    color TEXT NOT NULL DEFAULT '#1E3A5F',
    is_worship INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 100,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS worship_roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    category TEXT NOT NULL DEFAULT '예배지원',
    is_rotatable INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 100,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '특별행사',
    department_id INTEGER REFERENCES departments(id),
    lead_user_id INTEGER REFERENCES users(id),
    start_date TEXT,
    end_date TEXT,
    status TEXT NOT NULL DEFAULT '기획 중',
    overview TEXT DEFAULT '',
    purpose TEXT DEFAULT '',
    budget_summary TEXT DEFAULT '',
    risk_notes TEXT DEFAULT '',
    expected_outcomes TEXT DEFAULT '',
    meeting_notes TEXT DEFAULT '',
    open_issues TEXT DEFAULT '',
    evaluation TEXT DEFAULT '',
    result_report TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id),
    updated_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Single Source of Truth for all schedules (worship, meetings, education, dinners, vacations, projects)
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    ministry_type_id INTEGER REFERENCES ministry_types(id),
    department_id INTEGER REFERENCES departments(id),
    start_date TEXT NOT NULL,          -- YYYY-MM-DD (Asia/Seoul)
    end_date TEXT NOT NULL,            -- YYYY-MM-DD
    start_time TEXT,                   -- HH:MM or NULL when unconfirmed/all-day
    end_time TEXT,                     -- HH:MM or NULL
    is_all_day INTEGER NOT NULL DEFAULT 0,
    relative_time_note TEXT DEFAULT '', -- e.g. '예배 종료 후'
    location TEXT DEFAULT '',
    location_confirmed INTEGER NOT NULL DEFAULT 1,
    lead_user_id INTEGER REFERENCES users(id),
    attendee_scope TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT '예정' CHECK(status IN ('임시등록','확인 필요','예정','확정','변경','취소','완료')),
    visibility TEXT NOT NULL DEFAULT 'public_staff' CHECK(visibility IN ('public_staff','department','private','busy_only','restricted')),
    is_restricted INTEGER NOT NULL DEFAULT 0,
    preparation_notes TEXT DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'manual', -- manual, kakao_ai, education, project, rotation
    source_raw_text TEXT DEFAULT '',
    cancel_reason TEXT DEFAULT '',
    dinner_meta_json TEXT DEFAULT '{}', -- reservation, map_url, headcount, transport
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id),
    updated_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_dates ON events(start_date, end_date);
CREATE INDEX IF NOT EXISTS idx_events_lead ON events(lead_user_id);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status);

CREATE TABLE IF NOT EXISTS event_participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_label TEXT NOT NULL DEFAULT '참석자',
    rsvp_status TEXT NOT NULL DEFAULT '응답 대기' CHECK(rsvp_status IN ('참석','불참','미정','응답 대기')),
    updated_at TEXT NOT NULL,
    UNIQUE(event_id, user_id)
);

CREATE TABLE IF NOT EXISTS event_recurrences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER UNIQUE NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    freq TEXT NOT NULL CHECK(freq IN ('DAILY','WEEKLY','MONTHLY')),
    interval_val INTEGER NOT NULL DEFAULT 1,
    by_weekday TEXT DEFAULT '',       -- e.g. '0,1,2,3,4,5,6' (Mon=0..Sun=6)
    until_date TEXT,
    count_limit INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recurrence_id INTEGER NOT NULL REFERENCES event_recurrences(id) ON DELETE CASCADE,
    original_date TEXT NOT NULL,
    exception_type TEXT NOT NULL CHECK(exception_type IN ('modified','cancelled')),
    override_json TEXT NOT NULL DEFAULT '{}',
    reason TEXT DEFAULT '',
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL,
    UNIQUE(recurrence_id, original_date)
);

-- Worship Services linked 1:1 to events (no duplicate date/time/location)
CREATE TABLE IF NOT EXISTS worship_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER UNIQUE NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    service_type TEXT NOT NULL,       -- 주일 1부, 주일 2부, 청년예배, 새벽기도회, 수요예배, 카이로스 워십 등
    bulletin_reflected INTEGER NOT NULL DEFAULT 0,
    ads_ready INTEGER NOT NULL DEFAULT 0,
    cuesheet_status TEXT NOT NULL DEFAULT '작성 전',
    notes TEXT DEFAULT '',
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sermons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worship_service_id INTEGER UNIQUE NOT NULL REFERENCES worship_services(id) ON DELETE CASCADE,
    preacher_id INTEGER REFERENCES users(id),
    previous_preacher_id INTEGER REFERENCES users(id),
    scripture TEXT DEFAULT '',
    sermon_title TEXT DEFAULT '',
    series_name TEXT DEFAULT '',
    material_submitted INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT '예정' CHECK(status IN ('미배정','임시등록','확인 필요','예정','확정','변경','완료')),
    change_reason TEXT DEFAULT '',
    private_notes TEXT DEFAULT '',    -- Strictly visible only to preacher_id
    version INTEGER NOT NULL DEFAULT 1,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ministry_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worship_service_id INTEGER NOT NULL REFERENCES worship_services(id) ON DELETE CASCADE,
    worship_role_id INTEGER NOT NULL REFERENCES worship_roles(id),
    assignee_id INTEGER REFERENCES users(id),
    previous_assignee_id INTEGER REFERENCES users(id),
    status TEXT NOT NULL DEFAULT '확정' CHECK(status IN ('초안','확정','교체요청','미정')),
    notes TEXT DEFAULT '',
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL,
    UNIQUE(worship_service_id, worship_role_id)
);

CREATE TABLE IF NOT EXISTS duty_rotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    worship_role_id INTEGER NOT NULL REFERENCES worship_roles(id),
    service_type_filter TEXT NOT NULL DEFAULT '',
    member_order_json TEXT NOT NULL DEFAULT '[]', -- list of user_ids
    last_year_last_user_id INTEGER REFERENCES users(id),
    excluded_dates_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT DEFAULT '',
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS worship_cuesheets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worship_service_id INTEGER UNIQUE NOT NULL REFERENCES worship_services(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '작성 중' CHECK(status IN ('작성 전','작성 중','검토 중','확정')),
    announcements_text TEXT DEFAULT '',
    confirmed_at TEXT,
    confirmed_by INTEGER REFERENCES users(id),
    version INTEGER NOT NULL DEFAULT 1,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS worship_cuesheet_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cuesheet_id INTEGER NOT NULL REFERENCES worship_cuesheets(id) ON DELETE CASCADE,
    sort_order INTEGER NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 5,
    computed_start_time TEXT DEFAULT '',
    item_title TEXT NOT NULL,
    assignee_name TEXT DEFAULT '',
    role_link TEXT DEFAULT '',         -- e.g. '설교','대표기도','방송','봉헌' for live sync display
    content TEXT DEFAULT '',
    leader_script TEXT DEFAULT '',
    broadcast_cue TEXT DEFAULT '',
    screen_caption TEXT DEFAULT '',
    audio_cue TEXT DEFAULT '',
    media_cue TEXT DEFAULT '',
    praise_notes TEXT DEFAULT '',
    movement_notes TEXT DEFAULT '',
    special_notes TEXT DEFAULT '',
    is_modified_after_confirm INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS worship_cuesheet_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cuesheet_id INTEGER NOT NULL REFERENCES worship_cuesheets(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    change_summary TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_week_start TEXT NOT NULL,   -- Monday YYYY-MM-DD
    report_week_end TEXT NOT NULL,     -- Sunday YYYY-MM-DD
    report_date TEXT NOT NULL,
    author_id INTEGER NOT NULL REFERENCES users(id),
    department_id INTEGER REFERENCES departments(id),
    status TEXT NOT NULL DEFAULT '작성 중' CHECK(status IN ('작성 전','작성 중','제출 완료','검토 중','수정 요청','최종 확정')),
    attendance_json TEXT NOT NULL DEFAULT '{}',
    last_week_summary TEXT DEFAULT '',
    this_week_plan TEXT DEFAULT '',
    events_progress TEXT DEFAULT '',
    education_progress TEXT DEFAULT '',
    newcomers_notes TEXT DEFAULT '',
    ministry_teams_notes TEXT DEFAULT '',
    mission_notes TEXT DEFAULT '',
    cooperation_requests TEXT DEFAULT '',
    other_notes TEXT DEFAULT '',
    visitation_count INTEGER NOT NULL DEFAULT 0,
    restricted_pastoral_notes TEXT DEFAULT '', -- Sensitive: only author or can_view_restricted=1
    review_comment TEXT DEFAULT '',
    confirmed_snapshot_json TEXT,              -- Immutable snapshot once status='최종 확정'
    confirmed_at TEXT,
    confirmed_by INTEGER REFERENCES users(id),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_report_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    weekly_report_id INTEGER NOT NULL REFERENCES weekly_reports(id) ON DELETE CASCADE,
    category TEXT NOT NULL DEFAULT '일반',
    content TEXT NOT NULL,
    is_completed INTEGER NOT NULL DEFAULT 0,
    carry_over INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS education_programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    cohort TEXT DEFAULT '',
    semester TEXT DEFAULT '',
    lead_user_id INTEGER REFERENCES users(id),
    department_id INTEGER REFERENCES departments(id),
    target_audience TEXT DEFAULT '',
    recruit_period TEXT DEFAULT '',
    recruit_capacity INTEGER DEFAULT 0,
    start_date TEXT,
    end_date TEXT,
    location TEXT DEFAULT '',
    total_sessions INTEGER DEFAULT 0,
    materials TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT '진행 중',
    graduation_date TEXT,
    graduation_summary TEXT DEFAULT '',
    restricted_roster_notes TEXT DEFAULT '',   -- Sensitive participant list
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS education_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    program_id INTEGER NOT NULL REFERENCES education_programs(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    session_no INTEGER NOT NULL,
    lecture_title TEXT NOT NULL,
    instructor_name TEXT DEFAULT '',
    preparation_notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT '예정' CHECK(status IN ('예정','진행','휴강','보강','완료')),
    attendance_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    assignee_id INTEGER REFERENCES users(id),
    co_assignee_ids_json TEXT DEFAULT '[]',
    due_date TEXT,
    status TEXT NOT NULL DEFAULT '진행 전' CHECK(status IN ('진행 전','진행 중','완료','보류')),
    priority TEXT NOT NULL DEFAULT '보통' CHECK(priority IN ('높음','보통','낮음')),
    follow_up_notes TEXT DEFAULT '',
    completed_at TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '일반공지',
    is_pinned INTEGER NOT NULL DEFAULT 0,
    is_updated_highlight INTEGER NOT NULL DEFAULT 0,
    related_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    department_id INTEGER REFERENCES departments(id),
    visibility TEXT NOT NULL DEFAULT 'public_staff' CHECK(visibility IN ('public_staff','department','restricted')),
    author_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcement_reads (
    announcement_id INTEGER NOT NULL REFERENCES announcements(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    read_at TEXT NOT NULL,
    PRIMARY KEY (announcement_id, user_id)
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '기타',
    doc_stage TEXT NOT NULL DEFAULT '원본' CHECK(doc_stage IN ('원본','수정본','확정본')),
    department_id INTEGER REFERENCES departments(id),
    related_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    related_project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    drive_file_id TEXT DEFAULT '',
    drive_url TEXT DEFAULT '',
    local_file_path TEXT DEFAULT '',
    visibility TEXT NOT NULL DEFAULT 'public_staff' CHECK(visibility IN ('public_staff','department','restricted')),
    is_restricted INTEGER NOT NULL DEFAULT 0,
    current_version INTEGER NOT NULL DEFAULT 1,
    notes TEXT DEFAULT '',
    author_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    doc_stage TEXT NOT NULL DEFAULT '원본',
    drive_url TEXT DEFAULT '',
    change_note TEXT DEFAULT '',
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_channel TEXT NOT NULL DEFAULT 'kakao_paste',
    raw_text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    message_date TEXT,                 -- Original KakaoTalk message date YYYY-MM-DD (required for relative dates)
    uploaded_filename TEXT DEFAULT '',
    submitted_by INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT '분석 완료' CHECK(status IN ('대기','분석 완료','중복 감지','승인 완료','반려')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inbox_hash ON message_inbox(content_hash);

CREATE TABLE IF NOT EXISTS ai_extraction_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inbox_id INTEGER NOT NULL REFERENCES message_inbox(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'local',
    model TEXT NOT NULL DEFAULT 'korean-ministry-rules-v1',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    parsed_items_json TEXT NOT NULL DEFAULT '[]',
    conflicts_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    review_status TEXT NOT NULL DEFAULT '검토 대기' CHECK(review_status IN ('검토 대기','일부 승인','승인 완료','반려')),
    reviewed_by INTEGER REFERENCES users(id),
    applied_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notif_type TEXT NOT NULL DEFAULT 'system',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link_hash TEXT DEFAULT '#dashboard',
    dedupe_key TEXT UNIQUE,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    reason TEXT DEFAULT '',
    source TEXT NOT NULL DEFAULT 'web',
    actor_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_logs(entity_type, entity_id);

CREATE TABLE IF NOT EXISTS personal_memos (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    content TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL,          -- 0=Mon .. 6=Sun
    due_time TEXT DEFAULT '',
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    is_enabled INTEGER NOT NULL DEFAULT 1,
    is_done_this_week INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);
