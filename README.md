# 수원성 사역지원실 (Ministry Workspace)

대한예수교장로회(통합) **수원성교회 교역자 공동 사역관리 및 AI 목회 비서 웹 시스템**입니다.

- **기준 시간대**: 대한민국 표준시 `Asia/Seoul (KST)`
- **핵심 원칙**: 단일 원본(Single Source of Truth) 데이터베이스 — 예배 일정을 한 번 수정하면 통합 캘린더, 나의 사역, 설교 일정표, 사역 분장표, 예배 큐시트에 자동 반영되며, 최종 확정된 과거 주간보고서는 확정 시점 스냅샷으로 영구 보존됩니다.

---

## 1. 빠른 설치 및 실행 (macOS 기본 환경, 별도 패키지 설치 불필요)

Python 3.9+ 및 SQLite 3만 있으면 즉시 실행됩니다.

```bash
cd /Users/woosung/.gemini/antigravity/scratch/suwonseong-ministry-workspace
./run.sh
# 또는
python3 app/server.py
```

실행 후 웹 브라우저에서 아래 주소로 접속합니다.
- **PC 브라우저**: `http://127.0.0.1:8080`
- **같은 와이파이 스마트폰 테스트**: `.env`에 `APP_HOST=0.0.0.0` 설정 후 `http://<맥북-내부IP>:8080` 접속 (홈 화면에 추가하여 PWA 앱처럼 사용 가능)

### 테스트 환경 체험 계정 (초기 시드 데이터, 공통 비밀번호: `suwon2026!`)

| 이름 | 이메일 | 역할 | 제한자료 열람 |
|---|---|---|---|
| 이우성 목사 | `woosung@suwonseong.test` | 시스템 관리자 | 허용 |
| 김은혜 담임목사 | `senior@suwonseong.test` | 총괄 교역자 | 허용 |
| 박진수 부목사 | `pastor.park@suwonseong.test` | 일반 교역자 | 차단 |
| 최민호 부목사 | `pastor.choi@suwonseong.test` | 일반 교역자 | 차단 |
| 정다은 전도사 | `pastor.jung@suwonseong.test` | 일반 교역자 | 차단 |
| 한승우 부목사 | `pastor.han@suwonseong.test` | 일반 교역자 | 차단 |
| 오지훈 방송팀장 | `staff.media@suwonseong.test` | 부서 담당자 (제한) | 차단 |

---

## 2. 디렉터리 구조 (다른 AI 개발 도구에서 이어받기 안내)

```text
suwonseong-ministry-workspace/
├── run.sh                         # 원클릭 실행 스크립트
├── .env.example                   # 환경변수 설정 템플릿 (.env로 복사해 사용)
├── app/
│   ├── config.py                  # 환경변수 로드 및 Asia/Seoul 시간 유틸리티
│   ├── db.py                      # SQLite WAL 연결, 마이그레이션, SSE 이벤트버스, 백업/복구, 시드 데이터
│   ├── auth.py                    # PBKDF2 비밀번호 해시, 세션 쿠키, 초대 가입, 이중 RBAC 권한 통제
│   ├── server.py                  # ThreadingHTTPServer REST API + SSE + 정적 파일 서빙
│   ├── services/
│   │   ├── calendar_service.py    # 통합 캘린더, 반복 예외(단일/이후/전체), 중복감지, 대시보드·설교·나의사역
│   │   ├── rotation_service.py    # 예배 사역 분장, 순번 자동배정 초안(휴가/출장 제외), 편차·몰림 분석
│   │   ├── documents_reports.py   # 주간보고서(스냅샷 보존·Word출력) 및 예배 큐시트(4종 역할별 보기·자동시각계산)
│   │   └── ai_assistant.py        # 카카오톡 공지 AI 분석(로컬 규칙 + Gemini/OpenAI 교체형) 및 자연어 검색
│   └── static/                    # 반응형 웹 UI (PC 사이드바 + 모바일 하단 탭 + PWA + 인쇄 CSS)
├── db/
│   ├── migrations/001_init.sql    # 로컬 SQLite 정식 마이그레이션
│   └── postgres/001_supabase_rls.sql # Supabase PostgreSQL + RLS 클라우드 전환용 스키마
├── docs/
│   ├── 01_ARCHITECTURE_AND_PLAN.md      # 설계서, 업무흐름, 메뉴구조, 월간 유지비용, 개인정보 점검표
│   ├── 02_DATABASE_ERD_AND_DICTIONARY.md # ERD 및 전체 테이블 데이터 사전
│   ├── 03_USER_AND_ADMIN_MANUAL.md      # 일반 교역자 매뉴얼 + 관리자/연동/백업·복구 매뉴얼
│   └── 04_TEST_RESULTS_AND_STATUS.md    # 15개 필수 시나리오 테스트 결과 및 구현 현황표
└── tests/
    └── test_all_15_scenarios.py   # 15개 필수 시나리오 + 추가 보안/자동배정 E2E 테스트
```

---

## 3. 자동화 테스트 실행

```bash
python3 tests/test_all_15_scenarios.py -v
```
