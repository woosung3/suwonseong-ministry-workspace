-- 수원성 사역지원실 (Ministry Workspace)
-- Cloud Upgrade Path: PostgreSQL / Supabase Migration + Row Level Security (RLS)
-- 로컬 SQLite(001_init.sql)와 동일한 단일 원본 데이터 구조를 유지하며,
-- Supabase 클라우드 전환 시 DB 계층에서 RLS 접근 통제를 적용합니다.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS public.departments (
    id BIGSERIAL PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '목사',
    role TEXT NOT NULL CHECK (role IN ('system_admin', 'lead_pastor', 'pastor', 'department_staff')),
    department_id BIGINT REFERENCES public.departments(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    can_view_restricted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.events (
    id BIGSERIAL PRIMARY KEY,
    event_code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    department_id BIGINT REFERENCES public.departments(id),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    start_time TIME,
    end_time TIME,
    is_all_day BOOLEAN NOT NULL DEFAULT FALSE,
    relative_time_note TEXT DEFAULT '',
    location TEXT DEFAULT '',
    location_confirmed BOOLEAN NOT NULL DEFAULT TRUE,
    lead_user_id UUID REFERENCES public.profiles(id),
    status TEXT NOT NULL DEFAULT '예정',
    visibility TEXT NOT NULL DEFAULT 'public_staff',
    is_restricted BOOLEAN NOT NULL DEFAULT FALSE,
    preparation_notes TEXT DEFAULT '',
    cancel_reason TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_by UUID REFERENCES public.profiles(id),
    updated_by UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.weekly_reports (
    id BIGSERIAL PRIMARY KEY,
    report_week_start DATE NOT NULL,
    report_week_end DATE NOT NULL,
    report_date DATE NOT NULL,
    author_id UUID NOT NULL REFERENCES public.profiles(id),
    department_id BIGINT REFERENCES public.departments(id),
    status TEXT NOT NULL DEFAULT '작성 중',
    public_content_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    visitation_count INTEGER NOT NULL DEFAULT 0,
    confirmed_snapshot_json JSONB,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 민감 목회 기록은 별도 테이블로 물리 분리하여 RLS로 원천 통제
CREATE TABLE IF NOT EXISTS public.restricted_pastoral_records (
    id BIGSERIAL PRIMARY KEY,
    weekly_report_id BIGINT REFERENCES public.weekly_reports(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES public.profiles(id),
    notes TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- RLS 활성화
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.weekly_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.restricted_pastoral_records ENABLE ROW LEVEL SECURITY;

-- 활성 사용자 여부 헬퍼 함수
CREATE OR REPLACE FUNCTION public.is_active_user()
RETURNS BOOLEAN LANGUAGE SQL STABLE SECURITY DEFINER AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = auth.uid() AND is_active = TRUE
    );
$$;

CREATE OR REPLACE FUNCTION public.can_access_restricted()
RETURNS BOOLEAN LANGUAGE SQL STABLE SECURITY DEFINER AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = auth.uid() AND is_active = TRUE AND can_view_restricted = TRUE
    );
$$;

-- Events 조회 정책: 비활성 계정 차단, 부서 제한 사용자 스코프 제한, 제한 자료 권한 검사
CREATE POLICY "active_users_view_permitted_events" ON public.events
FOR SELECT USING (
    public.is_active_user()
    AND (
        (is_restricted = FALSE AND visibility IN ('public_staff', 'busy_only'))
        OR (visibility = 'department' AND department_id = (SELECT department_id FROM public.profiles WHERE id = auth.uid()))
        OR (lead_user_id = auth.uid() OR created_by = auth.uid())
        OR (is_restricted = TRUE AND public.can_access_restricted())
    )
);

-- 민감 심방/상담 기록 정책: 작성자 본인 또는 별도 열람 권한(can_view_restricted=TRUE)만 접근 가능
-- (시스템 관리자라도 can_view_restricted=FALSE이면 접근 불가)
CREATE POLICY "restricted_pastoral_strict_policy" ON public.restricted_pastoral_records
FOR ALL USING (
    public.is_active_user()
    AND (author_id = auth.uid() OR public.can_access_restricted())
);
