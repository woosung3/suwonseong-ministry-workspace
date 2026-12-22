# 수원성교회 청년공동체 사역관리 시스템 · 개발자/AI 검토 브리핑 (`REVIEW_BRIEF.md`)

> **문서 목적**: 외부 개발자 또는 AI 개발 도구(ChatGPT, Claude, Codex 등)가 **5분 안에 프로젝트의 아키텍처·보안·DB 설계·구현 범위·검증 현황을 정확히 검토**할 수 있도록 정리한 기술 요약서입니다.  
> **개인정보 안전**: 이 검토 패키지는 **실제 DB(`data/ministry.db`), `.env` 비밀키, 실제 교회 HWP/업로드 파일이 제외된 순수 소스코드·마이그레이션·테스트·문서**로만 구성되어 있습니다.

---

## 1. 프로젝트 개요
- **서비스명**: 수원성교회 청년공동체 사역관리 & AI 목회 비서 (2027 표어: `UBUNTU · “우리가 답이다”`, 엡 2:21–22)
- **핵심 해결 과제**: 카카오톡·구글시트·HWP·개인 메모에 흩어진 일정/설교/예배위원/광고/큐시트/주간보고/차량예약을 **단일 원본(Single Source of Truth) 관계형 DB**로 통합하여 *"한 번 입력 → 모든 화면과 공유자료에 자동 반영"* 구현
- **대상 사용자**: 청년공동체 교역자 7인(관리자 2인 + 일반 교역자 5인), 추후 부서 담당자·행정직 확장 가능(코드 내 인원 미고정)
- **기준 시간대**: 대한민국 표준시 `Asia/Seoul (KST)`

---

## 2. 기술 스택 및 현재 런타임 선택 이유
- **현재 구현 (무의존성 풀스택, 즉시 실행 가능)**:
  - **Backend**: Python 3.9+ 표준 라이브러리 기반 멀티스레드 REST API + SSE 실시간 동기화 (`app/server.py`, `ThreadingHTTPServer`)
  - **Database**: SQLite 3 (WAL 모드, 외래키 강제, `BEGIN IMMEDIATE` 트랜잭션 락, 마이그레이션 `db/migrations/001~004`)
  - **Frontend**: Vanilla ES6+ SPA (`app/static/index.html`, `css/app.css`, `js/*.js`), PWA 매니페스트 지원, PC/모바일 반응형 (CSS Design Awards 스타일 에디토리얼 UI)
  - **선택 이유**: 현재 로컬 개발 맥북에 Node.js/Docker/PostgreSQL이 미설치된 상태에서도 즉시 로컬·무료 호스팅(Render Free)으로 실사용 검증을 통과하기 위해 제로-의존성 구조로 구축
- **운영 확장 대비**: Supabase(PostgreSQL) + Row Level Security(RLS) 전환용 스키마 초안 포함 (`db/postgres/001_supabase_rls.sql`), 컨테이너 배포용 `Dockerfile` 및 `render.yaml` 포함

---

## 3. 디렉터리 구조
```text
suwonseong-ministry-workspace/
├── REVIEW_BRIEF.md               # 본 검토 브리핑서
├── README.md                     # 설치·실행 가이드
├── run.sh                        # 원클릭 로컬 실행 스크립트
├── Dockerfile / render.yaml      # 무료/유료 클라우드 배포 설정
├── .env.example                  # 환경변수 예시 (비밀키 제외)
├── app/
│   ├── config.py                 # .env 로더, KST(Asia/Seoul) 날짜/주차 유틸
│   ├── db.py                     # SQLite WAL, 마이그레이션, SSE EventBus, 감사로그, 백업/복구
│   ├── auth.py                   # PBKDF2-SHA256, HttpOnly 서명 세션, 초대 가입, 서버/SQL RBAC
│   ├── server.py                 # REST API + SSE(/api/stream) + 인증 이미지 업로드/서빙
│   ├── services/
│   │   ├── calendar_service.py   # 통합 일정 ↔ 예배/설교/사역분장 단일원본, 반복 예외, 충돌감지
│   │   ├── rotation_service.py   # 순번제 자동 초안(휴가/출장 제외·확정 보호·편차/연속 경고)
│   │   ├── documents_reports.py  # 주간보고서(null/0 구분·확정 스냅샷·낙관적 락 409) & 16순서 큐시트
│   │   ├── worship_ops.py        # 광고 3채널 분리, 만료 자동제외, 5종 카톡 공유자료, 14개 자동검수
│   │   ├── hwp_parser.py         # 순수 Python HWP 5.0(OLE2+Deflate)/HWPX 설교표 파서 & 중복방지 임포트
│   │   ├── ai_assistant.py       # 카톡 공지 분석(연도·섹션·예배위원 복붙·요일불일치·중복/인젝션 방어)
│   │   └── office_service.py     # 공동 업무시트·NAS, 차량/공간/비품 DB 락 중복예약 차단
│   └── static/                   # SPA HTML, CSS, JS, 로고/배너 에셋
├── db/
│   ├── migrations/               # 001~004 SQLite 마이그레이션
│   └── postgres/                 # 001_supabase_rls.sql (향후 PostgreSQL/RLS 이전용)
├── docs/                         # 아키텍처, ERD/데이터사전, 매뉴얼, 테스트 결과, 무료 배포 가이드
└── tests/                        # 자동 통합 테스트 24개 (24/24 통과)
```

---

## 4. 핵심 아키텍처 & 보안 설계 포인트 (검토 중점 항목)
1. **단일 원본 데이터 연결 (SSOT)**
   - `events` ↔ `worship_services` ↔ `sermons` ↔ `ministry_assignments` ↔ `worship_cuesheets`가 외래키로 연결되어, 예배 날짜·시간·설교자 변경 시 설교표·사역분장·큐시트·개인 사역 페이지에 동시 반영.
2. **서버·DB 수준 권한 통제 (RBAC + 민감 목회정보 격리)**
   - `system_admin`(윤현호, 이우성) vs `pastor`(그 외 교역자: 공유 열람 + 본인 담당 사역만 수정) vs `department_staff` 서버 API + SQL 쿼리 레벨에서 차단.
   - 심방·상담 등 민감 기록은 별도 플래그(`can_view_restricted`)로 통제하며 검색 인덱스·AI 응답·일반 대시보드에서 차단.
   - 계정 비활성화 시 해당 사용자의 모든 세션 즉시 폐기(`revoke_all_user_sessions`).
3. **데이터 무결성 & 동시성 보호**
   - 주간보고서·큐시트 동시 수정 시 `version` 기반 **낙관적 락(`HTTP 409 Conflict`)**으로 조용한 덮어쓰기 방지.
   - 보고서 최종 확정 시 **불변 스냅샷(JSON)** 저장 → 이후 원본 일정이 바뀌어도 과거 확정 보고서 보존.
   - 차량·공간·비품 예약 시 `BEGIN IMMEDIATE` 트랜잭션 락으로 동시 중복 예약 차단(`HTTP 409`).
4. **안전한 AI 처리 & 파일 업로드**
   - 카톡 공지 분석은 반드시 **Before/After 비교표 → 사용자 승인**을 거쳐야 DB 반영(자동 덮어쓰기 금지), 날짜-요일 불일치 시 `확인 필요` 플래그, 미확정 장소/시간 임의 생성 금지, 프롬프트 인젝션 방어.
   - 광고 이미지 업로드는 로그인 필수 + 실제 **매직바이트(PNG/JPG/WEBP/GIF) 검증** + 비로그인 열람 차단(`401`) + 경로 이탈 차단.

---

## 5. 구현 완료 vs 향후 과제 (투명한 현황)
- **구현 및 검증 완료 (자동 테스트 24/24 통과)**:
  - 인증/초대/권한/세션 회수, 실시간 SSE 동기화, 통합 캘린더(반복·예외·충돌감지), 설교 일정 + 실제 `.hwp` 설교표 파서, 월별 예배위원 일괄 입력/카톡 복붙, 순번 자동 초안, 16순서 주일 큐시트(시간 자동 재계산·4종 역할뷰·5종 카톡 공유자료·14개 자동 검수), 광고 3채널 분리 + 이미지/QR 첨부, 주간보고서(출석/헌금 null 유지·담임목사 A4 인쇄·Word 출력), 차량 캘린더 예약(종료시간 명시·빈 시간 이어서 예약)·공간·비품 예약, AI 카톡 공지 분석 & 자연어 검색, DB 백업/복구.
- **미구현 / 운영 전환 전 필요한 작업**:
  - Google Workspace OAuth 실제 클라이언트 키 연동 및 Google Drive/Calendar API 양방향 연동(현재는 링크/원본 연결 구조)
  - 외부 LLM(Gemini/OpenAI) API 키 설정(현재 로컬 규칙 엔진 기본 동작, 공급자 교체 인터페이스 구현됨)
  - 영구 클라우드 운영 시 SQLite → PostgreSQL(Supabase) 마이그레이션 및 HTTPS 도메인/자동 일일 백업 설정
  - HWP/HWPX 직접 생성(읽기/파싱은 구현 완료, 출력은 A4 인쇄/PDF/DOCX 지원)

---

## 6. 로컬 실행 & 테스트 방법
```bash
# 1. 자동 테스트 24개 전체 실행 (외부 패키지 설치 불필요)
python3 tests/test_all_15_scenarios.py -v
python3 tests/test_suwonseong_youth_ops.py -v

# 2. 로컬 서버 실행 (기본 http://127.0.0.1:8080, 테스트 계정 PW: suwon2026!)
python3 app/server.py
```

---

## 7. 개발자 / AI 리뷰어에게 부탁드리는 검토 질문 (그대로 복붙 가능)
> 아래 관점에서 이 프로젝트를 냉정하게 검토하고 우선순위별 개선안을 제안해 주세요:
> 1. **보안 취약점**: 인증/세션 쿠키(`auth.py`), 권한 우회 가능성(IDOR/RBAC), 파일 업로드(`server.py`), SQL 인젝션, XSS(프론트 `esc()` 누락 여부) 점검
> 2. **동시성 및 데이터 정합성**: SQLite `ThreadingHTTPServer` 환경에서 7~20명 동시 접속·수정 시 락 경합, SSE 연결 관리, 트랜잭션 처리의 한계점
> 3. **운영 전환 아키텍처**: 무료 테스트(Render Free) 이후 소규모 교회가 월 최소 비용으로 영구 운영하는 최적 구성(PostgreSQL/Supabase/백업 전략)
> 4. **유지보수성**: 단일 파일 `server.py`(약 1,500줄) 및 Vanilla JS SPA의 모듈화/리팩터링 우선순위
