# 데이터베이스 설계도 (ERD) 및 데이터 사전

## 1. 단일 원본(Single Source of Truth) 핵심 설계 원칙

수원성 사역지원실은 **일정·설교·사역 분장·예배 큐시트·양육 회차·행사 일정이 서로 다른 날짜를 중복 보유하지 않도록** 정규화했습니다.

- 모든 날짜·시간·장소·상태의 단일 원본은 **`events`** 테이블입니다.
- 예배 일정은 `events`와 1:1로 연결된 **`worship_services`**가 관리하며, **`sermons`**, **`ministry_assignments`**, **`worship_cuesheets`**는 모두 `event_id` / `worship_service_id`를 외래키로 참조합니다.
  - 예배 날짜·시간·장소가 변경되면 **통합 캘린더, 나의 사역, 설교 일정표, 사역 분장표, 예배 큐시트**에 즉시 동일하게 반영됩니다.
- 반면, **확정된 주간보고서(`weekly_reports.status = '확정'`)**는 확정 시점의 스냅샷을 `confirmed_snapshot_json`에 불변 저장하여, 추후 캘린더 일정이 변경되어도 과거 확정 보고서 내용이 바뀌지 않습니다.

---

## 2. Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    users ||--o{ sessions : has
    users ||--o{ user_invites : creates
    departments ||--o{ users : contains
    departments ||--o{ events : owns
    ministry_types ||--o{ events : categorizes

    events ||--o| event_recurrences : defines
    events ||--o{ event_exceptions : overrides
    events ||--o{ event_participants : includes
    events ||--o| worship_services : specializes
    events ||--o{ tasks : links
    events ||--o{ documents : attaches

    worship_services ||--o| sermons : has
    worship_services ||--o{ ministry_assignments : assigns
    worship_services ||--o| worship_cuesheets : plans
    worship_roles ||--o{ ministry_assignments : classifies
    worship_roles ||--o{ duty_rotations : rotates

    worship_cuesheets ||--o{ worship_cuesheet_items : contains
    worship_cuesheets ||--o{ worship_cuesheet_versions : archives

    users ||--o{ weekly_reports : authors
    weekly_reports ||--o{ weekly_report_items : details

    education_programs ||--o{ education_sessions : schedules
    education_sessions }o--|| events : syncs_to

    projects ||--o{ tasks : tracks
    projects ||--o{ events : schedules

    announcements ||--o{ announcement_reads : tracked_by
    documents ||--o{ document_versions : versions

    message_inbox ||--o{ ai_extraction_results : produces
    users ||--o{ notifications : receives
    users ||--o{ audit_logs : performs
```

---

## 3. 주요 테이블 데이터 사전 (Data Dictionary)

### 3-1. 사용자·권한·조직
| 테이블 | 핵심 컬럼 | 설명 |
|---|---|---|
| `departments` | `id`, `name`, `code`, `description` | 교회 부서 (장년/예배행정, 청년공동체, 교육부, 방송실 등) |
| `users` | `id`, `email`, `name`, `title`, `role`, `department_id`, `password_hash`, `is_active`, `can_view_restricted`, `google_sub` | 교역자·직원 계정. `role`: `system_admin`, `lead_pastor`, `pastor`, `department_staff`. `can_view_restricted`는 민감 심방/제한 자료 열람 별도 권한 |
| `user_invites` | `id`, `email`, `role`, `department_id`, `token`, `expires_at`, `used_at`, `created_by` | 관리자 초대 기반 가입 토큰 |
| `sessions` | `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at` | 서버 측 세션 관리 (계정 비활성화 시 즉시 무효화) |

### 3-2. 통합 일정 및 반복 예외
| 테이블 | 핵심 컬럼 | 설명 |
|---|---|---|
| `ministry_types` | `id`, `name`, `color`, `is_worship`, `sort_order`, `is_active` | 관리자 편집 가능한 사역 유형 (주일예배, 새벽기도회, 카이로스 워십, 교역자 회식 등) |
| `events` | `id`, `event_code`, `title`, `ministry_type_id`, `department_id`, `start_date`, `end_date`, `start_time`, `end_time`, `is_all_day`, `relative_time_note`, `location`, `location_confirmed`, `lead_user_id`, `status`, `visibility`, `is_restricted`, `preparation_notes`, `source_type`, `source_raw_text`, `cancel_reason`, `dinner_meta_json`, `project_id`, `version`, `created_by`, `updated_by` | **모든 일정의 단일 원본**. `status`: `임시등록`, `확인 필요`, `예정`, `확정`, `변경`, `취소`, `완료`. `visibility`: `public_staff`, `department`, `private`, `busy_only`, `restricted`. `version`으로 동시 수정 충돌 감지 |
| `event_participants` | `event_id`, `user_id`, `role_label`, `rsvp_status` | 공동 담당자·참석 대상 및 회식/회의 참석 여부 (`참석`/`불참`/`미정`/`응답 대기`) |
| `event_recurrences` | `id`, `event_id`, `freq`, `interval_val`, `by_weekday`, `until_date`, `count_limit` | 반복 일정 규칙 (`DAILY`, `WEEKLY`, `MONTHLY`) |
| `event_exceptions` | `id`, `recurrence_id`, `original_date`, `exception_type`, `override_json` | 반복 일정 중 **특정 날짜만 수정/취소**(`modified`/`cancelled`) 또는 **이후 분할** 처리 |

### 3-3. 예배·설교·사역 분장·큐시트
| 테이블 | 핵심 컬럼 | 설명 |
|---|---|---|
| `worship_services` | `id`, `event_id` (UNIQUE), `service_type`, `bulletin_reflected`, `ads_ready`, `cuesheet_status`, `notes` | 예배 메타데이터 및 주간 예배 준비 현황 |
| `sermons` | `id`, `worship_service_id` (UNIQUE), `preacher_id`, `previous_preacher_id`, `scripture`, `sermon_title`, `series_name`, `material_submitted`, `status`, `change_reason`, `private_notes` | 설교 일정 (날짜/장소는 `events` 참조). `private_notes`는 설교자 본인에게만 노출 |
| `worship_roles` | `id`, `name`, `category`, `is_rotatable`, `sort_order` | 예배 역할 마스터 (예배 인도, 설교, 대표기도, 봉헌, 방송, 찬양, 축도 등) |
| `ministry_assignments` | `id`, `worship_service_id`, `worship_role_id`, `assignee_id`, `previous_assignee_id`, `status` (`초안`/`확정`/`교체요청`), `notes` | 예배별 역할 담당자 매핑 |
| `duty_rotations` | `id`, `name`, `worship_role_id`, `service_type_filter`, `member_order_json`, `last_year_last_user_id`, `excluded_dates_json` | 순번제 사역(특새 방송, 월삭 방송, 정기 방송 등) 규칙 및 직전 연도 마지막 순번 기록 |
| `worship_cuesheets` | `id`, `worship_service_id` (UNIQUE), `title`, `status`, `confirmed_at`, `confirmed_by`, `version`, `updated_by` | 예배 큐시트 헤더 (`events`/`sermons`/`ministry_assignments` 실시간 연동) |
| `worship_cuesheet_items` | `id`, `cuesheet_id`, `sort_order`, `duration_minutes`, `computed_start_time`, `item_title`, `assignee_name`, `content`, `leader_script`, `broadcast_cue`, `screen_caption`, `audio_cue`, `media_cue`, `praise_notes`, `movement_notes`, `special_notes`, `is_modified_after_confirm` | 큐시트 세부 순서 (역할별 보기 필터링 대상) |
| `worship_cuesheet_versions` | `id`, `cuesheet_id`, `version_no`, `snapshot_json`, `change_summary`, `created_by`, `created_at` | 큐시트 이전 버전 비교 및 복원용 스냅샷 |

### 3-4. 주간보고·양육·행사·공지·자료실
| 테이블 | 핵심 컬럼 | 설명 |
|---|---|---|
| `weekly_reports` | `id`, `report_week_start`, `report_week_end`, `report_date`, `author_id`, `department_id`, `status`, `attendance_json`, `last_week_summary`, `this_week_plan`, `events_progress`, `education_progress`, `newcomers_notes`, `ministry_teams_notes`, `mission_notes`, `cooperation_requests`, `other_notes`, `restricted_pastoral_notes`, `visitation_count`, `confirmed_snapshot_json`, `review_comment`, `version` | 주간보고서. `restricted_pastoral_notes`는 권한자 외 원천 차단. 확정 시 `confirmed_snapshot_json`에 고정 저장 |
| `weekly_report_items` | `id`, `weekly_report_id`, `category`, `content`, `is_completed`, `carry_over` | 다음 주로 자동 이월 가능한 세부 보고/업무 항목 |
| `education_programs` / `education_sessions` | 과정 정보 / 회차별 `event_id` 연결, `session_no`, `lecture_title`, `instructor_name`, `status` (`예정`/`진행`/`휴강`/`보강`), `restricted_attendance_json` | 양육 과정 및 캘린더 자동 연동 회차 |
| `projects` / `tasks` | 행사 개요·기획의도·예산·리스크·평가 / 담당자·마감일·중요도·상태·후속조치 | 수련회·비전트립 등 프로젝트 및 세부 업무 |
| `announcements` / `announcement_reads` | 제목, 본문, `is_pinned`, `is_updated_highlight`, `related_event_id`, `visibility`, 읽음 타임스탬프 | 공동 공지사항 및 읽음 추적 |
| `documents` / `document_versions` | 문서명, 카테고리, `doc_stage` (`원본`/`수정본`/`확정본`), `drive_file_id`, `drive_url`, `visibility`, `is_restricted`, `related_event_id`, `related_project_id` | Google Drive 링크 중심 자료실 및 버전 관리 |

### 3-5. AI 목회 비서·알림·감사 로그·설정
| 테이블 | 핵심 컬럼 | 설명 |
|---|---|---|
| `message_inbox` | `id`, `source_channel`, `raw_text`, `content_hash`, `message_date`, `uploaded_filename`, `submitted_by`, `status` | 카카오톡 붙여넣기 원문 보관 및 중복 입력 해시 검사 |
| `ai_extraction_results` | `id`, `inbox_id`, `provider`, `model`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `parsed_items_json`, `conflicts_json`, `review_status`, `reviewed_by`, `applied_at` | AI 추출 결과, 변경 전후 비교, 승인 상태, API 비용 기록 |
| `notifications` | `id`, `user_id`, `notif_type`, `title`, `body`, `link_hash`, `dedupe_key`, `is_read`, `created_at` | 중복 방지(`dedupe_key`) 인앱 알림센터 |
| `audit_logs` | `id`, `entity_type`, `entity_id`, `action`, `before_json`, `after_json`, `reason`, `source`, `actor_id`, `created_at` | 모든 주요 데이터 생성·수정·삭제·승인·권한 변경 이력 |
| `personal_memos` / `workflow_templates` | 사용자 개인 비공개 메모 / 사용자별 주간 반복 업무 템플릿 | 개인화 업무 지원 |
| `system_settings` | `key`, `value_json`, `updated_by`, `updated_at` | AI 공급자/모델, 알림 기준일, 보관 기간, Google 연동 설정 |
