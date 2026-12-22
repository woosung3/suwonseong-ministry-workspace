-- 수원성 사역지원실 Migration 002
-- 수원성교회 청년공동체 실제 운영 규칙 반영:
-- 광고 통합 관리(주보/구두/영상), 월별 예배위원(외부 성도 포함), 표준 16순서 큐시트 기술열,
-- 사랑의 헌금 월별 대상, 배포본/작업본 구분, 주간보고 출석/헌금 구조화, @콜아웃(@멘션)

-- 1. 예배위원: 계정이 없는 성도/청년 위원 이름 지원
ALTER TABLE ministry_assignments ADD COLUMN external_assignee_name TEXT DEFAULT '';

-- 2. 예배 메타: 예배 유형(일반/선교헌금/사랑의헌금/절기 등), 특별순서, 소개와 환영 대상자, 배포 스냅샷
ALTER TABLE worship_services ADD COLUMN worship_category TEXT DEFAULT '일반예배';
ALTER TABLE worship_services ADD COLUMN special_orders_json TEXT DEFAULT '[]';
ALTER TABLE worship_services ADD COLUMN welcome_items_json TEXT DEFAULT '[]';
ALTER TABLE worship_services ADD COLUMN special_notes TEXT DEFAULT '';
ALTER TABLE worship_services ADD COLUMN published_snapshot_json TEXT;
ALTER TABLE worship_services ADD COLUMN published_at TEXT;

-- 3. 큐시트: 실제 필수 열(종료시각, 위치, 조명, 카메라) 및 작업본/배포본 상태
ALTER TABLE worship_cuesheet_items ADD COLUMN computed_end_time TEXT DEFAULT '';
ALTER TABLE worship_cuesheet_items ADD COLUMN location_note TEXT DEFAULT '';
ALTER TABLE worship_cuesheet_items ADD COLUMN lighting_cue TEXT DEFAULT '';
ALTER TABLE worship_cuesheet_items ADD COLUMN camera_cue TEXT DEFAULT '';
ALTER TABLE worship_cuesheets ADD COLUMN publish_stage TEXT DEFAULT '작업본'; -- 작업본 / 검토 필요 / 확정 / 배포 완료 / 종료
ALTER TABLE worship_cuesheets ADD COLUMN published_snapshot_json TEXT;

-- 4. 주간보고서: 수원성 청년공동체 출석표(6개 영역 × 4항목, null 허용), 헌금 현황(null 허용),
--    새가족부 현황, 심방(디모데/수료자), 담임목사님 A4 보고사항, 회의 결정사항, 교역자 전달사항
ALTER TABLE weekly_reports ADD COLUMN attendance_matrix_json TEXT DEFAULT '{}';
ALTER TABLE weekly_reports ADD COLUMN offerings_json TEXT DEFAULT '{}';
ALTER TABLE weekly_reports ADD COLUMN central_report TEXT DEFAULT '';
ALTER TABLE weekly_reports ADD COLUMN senior_pastor_brief_json TEXT DEFAULT '{}';
ALTER TABLE weekly_reports ADD COLUMN community_reports_json TEXT DEFAULT '{}';
ALTER TABLE weekly_reports ADD COLUMN newcomers_stats_json TEXT DEFAULT '{}';
ALTER TABLE weekly_reports ADD COLUMN meeting_decisions TEXT DEFAULT '';
ALTER TABLE weekly_reports ADD COLUMN staff_notices TEXT DEFAULT '';

-- 5. 광고 통합 관리 테이블 (단일 원본 → 주보 / 구두광고 / 영상 자막 3종 분리)
CREATE TABLE IF NOT EXISTS ad_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad_code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '일반 공지',
    department_id INTEGER REFERENCES departments(id),
    owner_user_id INTEGER REFERENCES users(id),
    owner_name TEXT DEFAULT '',
    raw_text TEXT DEFAULT '',
    received_date TEXT,
    event_start_date TEXT,
    event_end_date TEXT,
    recruit_start_date TEXT,
    recruit_end_date TEXT,
    ad_start_date TEXT,                 -- 주보/광고 게재 시작일
    ad_end_date TEXT,                   -- 주보/광고 게재 종료일 (모집 마감과 별도 관리)
    target_sunday TEXT,                 -- 특정 주일 지정(선택)
    sort_order INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT '활성' CHECK(status IN ('활성','휴회','종료')),
    is_confirmed INTEGER NOT NULL DEFAULT 0,
    is_welcome_linked INTEGER NOT NULL DEFAULT 0, -- 소개와 환영(결혼/임명/군입대/전역 등) 연계 여부
    use_bulletin INTEGER NOT NULL DEFAULT 1,
    use_oral INTEGER NOT NULL DEFAULT 1,
    use_video INTEGER NOT NULL DEFAULT 1,
    is_media_only INTEGER NOT NULL DEFAULT 0,     -- 이미지/영상 전용 광고 → 영상자막 '(첨부된 이미지를 띄워주세요.)'
    bulletin_text TEXT DEFAULT '',
    oral_text TEXT DEFAULT '',
    video_text TEXT DEFAULT '',
    media_url TEXT DEFAULT '',
    qr_url TEXT DEFAULT '',
    apply_url TEXT DEFAULT '',
    contact_info TEXT DEFAULT '',
    media_required_note TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    updated_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ad_notices_dates ON ad_notices(ad_start_date, ad_end_date, status);

-- 6. 월별 사랑의 헌금 / 선교헌금 지원 대상 관리 (과거 연도 자동 복제 방지)
CREATE TABLE IF NOT EXISTS monthly_offerings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year_month TEXT UNIQUE NOT NULL,    -- YYYY-MM
    offering_type TEXT NOT NULL DEFAULT '사랑의 헌금',
    target_ministry TEXT NOT NULL,      -- 예: 헤세드 사역, 노예 해방 사역(IJM)
    description TEXT DEFAULT '',
    is_confirmed INTEGER NOT NULL DEFAULT 0,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT NOT NULL
);

-- 7. @콜아웃(@멘션) 추적 테이블 (일정·공지·보고서·큐시트·업무에서 @이름 호출 연동)
CREATE TABLE IF NOT EXISTS mentions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,          -- event, announcement, weekly_report, cuesheet, task
    entity_id INTEGER NOT NULL,
    mentioned_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mentioned_by INTEGER REFERENCES users(id),
    snippet TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(entity_type, entity_id, mentioned_user_id)
);

CREATE INDEX IF NOT EXISTS idx_mentions_user ON mentions(mentioned_user_id);
