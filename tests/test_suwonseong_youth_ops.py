"""수원성교회 청년공동체 운영 지침 검증 테스트 (2026-12-20 큐시트 사례, 3채널 광고 분리, 14항목 자동 검수, 월별 예배위원, 담임목사님 A4 보고, @콜아웃)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db import run_migrations, seed_initial_data
from tests.test_all_15_scenarios import ApiClient


class TestSuwonseongYouthOps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="suwonseong_youth_test_"))
        cls.db_path = cls.tmpdir / "youth_test.db"
        cls.backup_dir = cls.tmpdir / "backups"
        run_migrations(cls.db_path)
        seed_initial_data(cls.db_path, include_demo=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _client(self) -> ApiClient:
        return ApiClient(self.db_path, self.backup_dir)

    def test_01_cuesheet_16_items_1330_calc_and_86min_special_order(self):
        """13:30 기준 표준 16순서(84분→14:54) + 2분 특별순서 추가 시 86분(→14:56) 자동 재계산 및 배포본 분리."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        _, cs_list = admin.req("GET", "/api/cuesheets")
        youth_cs = next(c for c in cs_list["cuesheets"] if "청년공동체" in c["title"])
        _, detail = admin.req("GET", f"/api/cuesheets/{youth_cs['id']}")
        cs = detail["cuesheet"]
        self.assertEqual(len(cs["items"]), 16)
        self.assertEqual(cs["start_time"], "13:30")
        self.assertEqual(cs["total_duration_minutes"], 84)
        self.assertEqual(cs["estimated_end_time"], "14:54")

        # Insert 2-min Christmas event announcement after 기도회 (like 2026-12-20 real case!)
        items = list(cs["items"])
        items.insert(13, {"duration_minutes": 2, "item_title": "성탄 이벤트 공지", "assignee_name": "인도자", "location_note": "강대상", "lighting_cue": "전체 점등"})
        _, updated = admin.req("PUT", f"/api/cuesheets/{cs['id']}", {"version": cs["version"], "items": items})
        self.assertEqual(updated["cuesheet"]["total_duration_minutes"], 86)
        self.assertEqual(updated["cuesheet"]["estimated_end_time"], "14:56")
        self.assertEqual(updated["cuesheet"]["items"][13]["computed_start_time"], "14:49")
        self.assertEqual(updated["cuesheet"]["items"][13]["computed_end_time"], "14:51")
        self.assertEqual(updated["cuesheet"]["items"][14]["computed_start_time"], "14:51")

        # Publish snapshot
        st_p, pub = admin.req("POST", f"/api/cuesheets/{cs['id']}/publish")
        self.assertEqual(st_p, 200)
        self.assertIn("deliverables", pub["published"])

    def test_02_ads_3channel_separation_expired_exclusion_and_5pack_outputs(self):
        """광고 1회 입력 → 주보/구두/영상 분리, 만료 광고 자동 제외, 이미지 전용 '(첨부된 이미지를 띄워주세요.)', 새가족 방학/일반 전환."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        # Create an expired ad -> must be excluded for 2026-12-27
        admin.req("POST", "/api/ads", {
            "title": "이미 마감된 과거 광고",
            "ad_start_date": "2026-12-01",
            "ad_end_date": "2026-12-10",
            "bulletin_text": "지난 행사입니다.",
        })
        _, ad_res = admin.req("GET", "/api/ads?target_sunday=2026-12-27&include_expired=0")
        active_titles = [a["title"] for a in ad_res["active_ads"]]
        self.assertNotIn("이미 마감된 과거 광고", active_titles)

        # Toggle newcomer mode to vacation
        admin.req("PUT", "/api/ads/newcomer-mode", {"mode": "vacation"})
        _, ad_vac = admin.req("GET", "/api/ads?target_sunday=2026-12-27")
        self.assertIn("등록하실 수 있습니다", ad_vac["newcomer_ad_text"])
        self.assertNotIn("새가족 교육을 받으시기 바랍니다", ad_vac["newcomer_ad_text"])
        admin.req("PUT", "/api/ads/newcomer-mode", {"mode": "regular"})

        # Check 5-pack Sunday outputs
        _, cs_list = admin.req("GET", "/api/cuesheets")
        ws_id = cs_list["cuesheets"][0]["worship_service_id"]
        _, out = admin.req("GET", f"/api/worship/{ws_id}/outputs")

        # 카이로스 워십 is bulletin-only -> in bulletin, NOT in video!
        self.assertIn("카이로스 워십", out["bulletin_share_text"])
        self.assertNotIn("● 카이로스 워십", out["video_share_text"])
        # 청년 해피데이 is media-only -> video text is exact '(첨부된 이미지를 띄워주세요.)'
        self.assertIn("● 청년 해피데이\n(첨부된 이미지를 띄워주세요.)", out["video_share_text"])
        # Oral script contains exact fixed intro
        self.assertIn("이제 교회 앞에 알리는 말씀 전합니다.", out["oral_script_text"])
        # Prep room includes 4 sections
        self.assertIn("이번주(", out["prep_room_share_text"])
        self.assertIn("다음주(", out["prep_room_share_text"])
        self.assertIn("[예배 특이사항]", out["prep_room_share_text"])

    def test_03_auto_audit_catches_prohibited_phrase_stale_year_and_copy_error(self):
        """14개 자동 검수: '다음 세대' 표현, 작년 연도, 다른 광고 복사 오류 자동 탐지."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        # Add a flawed ad mimicking real past errors
        admin.req("POST", "/api/ads", {
            "title": "쇼츠팀 모집",
            "ad_start_date": "2026-12-01",
            "ad_end_date": "2027-01-31",
            "bulletin_text": "2025년 쇼츠팀 모집합니다. 다음 세대를 함께 세워가요.",
            "oral_text": "쇼츠팀 모집 안내입니다.",
            "video_text": "2025년 모집",
        })
        admin.req("POST", "/api/ads", {
            "title": "동계 수련회 안내",
            "ad_start_date": "2026-12-01",
            "ad_end_date": "2027-01-31",
            "bulletin_text": "쇼츠팀 영상 제작과 함께하는 수련회입니다.",
        })
        _, cs_list = admin.req("GET", "/api/cuesheets")
        ws_id = cs_list["cuesheets"][0]["worship_service_id"]
        _, audit = admin.req("GET", f"/api/worship/{ws_id}/audit")
        codes = {i["code"] for i in audit["issues"]}
        self.assertIn("prohibited_phrase", codes)
        self.assertIn("stale_year", codes)
        self.assertIn("ad_mismatch_ai", codes)

    def test_04_monthly_servants_batch_and_5th_sunday_rule(self):
        """월별 예배위원 일괄 입력(외부 성도 포함) 및 5번째 주일 마지막 주일 규칙 검증 (2026-11 has 5 Sundays: Nov 29 is 5th)."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        # 2026-11 has 5 Sundays (1, 8, 15, 22, 29) -> Nov 22 must NOT be last Sunday, Nov 29 MUST be last Sunday!
        _, nov = admin.req("GET", "/api/monthly-servants?year_month=2026-11&service_type=%EC%B2%AD%EB%85%84%EC%98%88%EB%B0%B0")
        self.assertEqual(len(nov["sundays"]), 5)
        self.assertFalse(nov["sundays"][3]["rules"]["is_last_sunday"])   # 4th Sunday (11/22)
        self.assertTrue(nov["sundays"][3]["rules"]["is_pre_last_sunday"])
        self.assertTrue(nov["sundays"][4]["rules"]["is_last_sunday"])    # 5th Sunday (11/29)
        self.assertTrue(nov["sundays"][1]["rules"]["is_second_sunday"])  # 2nd Sunday (11/8)

        # Save batch servants with lay names for 2026-12
        st, saved = admin.req("POST", "/api/monthly-servants", {
            "year_month": "2026-12",
            "service_type": "청년예배",
            "monthly_fixed": {"예배 인도": "이우성 목사", "예배로 초청": "정다은 전도사", "인사 및 광고": "이우성 목사"},
            "sundays": [
                {"date": "2026-12-20", "roles": {"대표기도": "화예찬", "봉헌": "김승찬"}},
                {"date": "2026-12-27", "roles": {"대표기도": "국하은", "봉헌": "강민구"}},
            ],
        })
        self.assertEqual(st, 200)
        dec27 = next(s for s in saved["sundays"] if s["date"] == "2026-12-27")
        self.assertEqual(dec27["roles"]["대표기도"]["name"], "국하은")
        self.assertEqual(dec27["roles"]["봉헌"]["name"], "강민구")

    def test_05_youth_weekly_report_null_not_zero_and_senior_a4_brief(self):
        """주간보고서 출석/헌금 미입력 null 유지(0으로 미치환) + 담임목사님 A4 보고서 생성."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        _, created = admin.req("POST", "/api/reports", {"last_week_summary": "청년예배 및 순모임 진행"})
        rid = created["report"]["id"]
        _, updated = admin.req("PUT", f"/api/reports/{rid}", {
            "version": created["report"]["version"],
            "attendance_matrix": {
                "드림공동체": {"재적": 50, "온라인 예배": None, "대면 예배": 35, "순모임 출석": 28},
                "비전공동체": {"재적": 40, "온라인 예배": None, "대면 예배": 30, "순모임 출석": 24},
            },
            "offerings": {"주일헌금": 500000, "십일조": None, "감사헌금": 200000, "사랑의 헌금": None},
        })
        rep = updated["report"]
        self.assertEqual(rep["attendance_totals"]["대면 예배"], 65)
        self.assertIsNone(rep["attendance_totals"]["온라인 예배"])  # NEVER turned into 0!
        self.assertEqual(rep["offerings_total"], 700000)

        st_a4, a4_html = admin.req("GET", f"/api/reports/{rid}/senior-brief")
        self.assertEqual(st_a4, 200)
        self.assertIn("청년공동체 보고사항", a4_html)
        self.assertIn("Ubuntu, 우리가 답이다", a4_html)

    def test_06_section17_ai_natural_language_and_at_mention_callout(self):
        """Section 17 자연어(예배위원·사랑의헌금·공동의회) 분석 반영 및 @콜아웃 자동 대시보드/알림 연동."""
        admin = self._client()
        park = self._client()
        admin.login("woosung@suwonseong.test")
        park.login("pastor.park@suwonseong.test")

        # 1. Section 17 natural language input
        _, ai = admin.req("POST", "/api/ai/analyze", {
            "raw_text": "12월 27일 기도위원 국하은, 봉헌위원 강민구. 사랑의 헌금은 헤세드 사역을 위해 드리고, 예배 후 공동의회가 있어.",
            "message_date": "2026-12-22",
        })
        actions = [it["action"] for it in ai["parsed_items"]]
        self.assertIn("update_servants", actions)
        self.assertIn("update_monthly_offering", actions)
        self.assertIn("create_event", actions)
        _, appr = admin.req("POST", f"/api/ai/extractions/{ai['extraction_id']}/approve", {"approved_indices": [it["index"] for it in ai["parsed_items"]]})
        self.assertGreaterEqual(len(appr["applied"]), 3)

        # 2. @콜아웃(@박진수) in event automatically links 박진수 into dashboard my_summary.upcoming & mentions & notifications!
        admin.req("POST", "/api/events", {
            "title": "신년 수련회 사전 답사",
            "start_date": "2026-12-26",
            "start_time": "10:00",
            "location": "양평 수련원",
            "preparation_notes": "차량 예약 및 숙소 점검 @박진수 함께 확인 부탁드립니다.",
        })
        _, park_dash = park.req("GET", "/api/dashboard")
        self.assertTrue(any(e["title"] == "신년 수련회 사전 답사" for e in park_dash["my_summary"]["upcoming"]))
        self.assertTrue(any("@박진수" in m["snippet"] for m in park_dash["my_summary"]["mentions"]))

    def test_07_hwp_parse_discrepancy_and_idempotent_import(self):
        """실제 2027 1-3월 교역자설교표(.hwp) API 파싱, 합계표 불일치 자동감지 및 중복방지 DB 반영."""
        import base64
        hwp_sample = Path("/Users/woosung/.gemini/antigravity/brain/fed2c047-41c7-4102-a350-efc656baf773/scratch/sermon_2027_q1.hwp")
        if not hwp_sample.exists():
            self.skipTest("Sample HWP file not present in scratch")
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        b64 = base64.b64encode(hwp_sample.read_bytes()).decode("ascii")
        st, parsed = admin.req("POST", "/api/sermons/parse-hwp", {
            "filename": "교역자설교표(27년 1-3월)고난주간 특새 추가.hwp",
            "file_base64": b64,
        })
        self.assertEqual(st, 200)
        self.assertEqual(parsed["year"], 2027)
        self.assertEqual(parsed["total_entries"], 119)
        self.assertEqual(parsed["youth_entries_count"], 53)
        # Detects real discrepancy in original HWP (이우성 2 vs 3, 김정훈 2 vs 1)
        disc_names = {d["name"] for d in parsed["discrepancies"]}
        self.assertIn("이우성", disc_names)
        self.assertIn("김정훈", disc_names)

        # 1st import creates Youth entries; 2nd import updates idempotently (0 new duplicates!)
        st1, imp1 = admin.req("POST", "/api/sermons/import-hwp", {
            "entries": parsed["entries"],
            "only_youth": True,
            "filename": "교역자설교표(27년 1-3월)고난주간 특새 추가.hwp",
        })
        self.assertEqual(st1, 201)
        self.assertGreaterEqual(imp1["created"], 45)

        st2, imp2 = admin.req("POST", "/api/sermons/import-hwp", {
            "entries": parsed["entries"],
            "only_youth": True,
            "filename": "교역자설교표(27년 1-3월)고난주간 특새 추가.hwp",
        })
        self.assertEqual(st2, 201)
        self.assertEqual(imp2["created"], 0)
        self.assertEqual(imp2["updated"], imp1["created"])

    def test_08_kakao_2027_broadcast_closing_roster_year_context_and_external_pastors(self):
        """실제 카톡 공지(2027년 새벽기도회 방송 마무리 담당): 2027년 연도 유지, 섹션 헤더 적용, 주일 제외, 청년부 vs 타부서(참고용) 구분."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")
        msg = """2027년 새벽기도회 방송 마무리 담당

<신년특새 방송 마무리>
1월 4일(월): 이우성
1월 5일(화): 김정훈
1월 6일(수): 임예제
1월 7일(목): 박종일
1월 8일(금): 이보슬
1월 9일(토): 김선도

<고난주간 특새 방송 마무리>
3월 22일(월): 유건민
3월 23일(화): 유은영
3월 24일(수): 조한결
3월 25일(목): 장문성
3월 26일(금): 이우성
3월 27일(토): 김정훈

<월삭 방송 마무리>
2월 1일(월): 이우성
3월 1일(월): 김정훈
4월 1일(목): 임예제
5월 1일(토): 박종일
6월 1일(화): 이보슬
7월 1일(목): 김선도
8월 1일(일): 주일
9월 1일(수): 유건민
10월 1일(금): 유은영
11월 1일(월): 조한결
12월 1일(수): 장문성

* 이우성 김정훈 각 3회, 나머지 2회입니다!"""

        st, res = admin.req("POST", "/api/ai/analyze", {
            "raw_text": msg,
            "message_date": "2026-12-22",
        })
        self.assertEqual(st, 201)
        items = res["parsed_items"]
        # 6 + 6 + 10 (8/1 주일 excluded) = 22 items, ALL in 2027, ZERO weekday mismatch!
        self.assertEqual(len(items), 22)
        self.assertTrue(all(it["start_date"].startswith("2027-") for it in items))
        self.assertTrue(all(not it["needs_confirmation"] for it in items))
        # Verify section titles & external pastor names preserved (never '미정')
        self.assertIn("신년특새 방송 마무리", items[0]["title"])
        self.assertEqual(items[5]["lead_name"], "김선도")
        self.assertFalse(items[5]["is_youth_member"])
        # Verify 8/1 주일 and * footnote were NOT turned into events
        self.assertFalse(any(it["start_date"] == "2027-08-01" for it in items))

    def test_09_section28_shared_office_double_booking_and_nocode_forms(self):
        """Section 28: 공동 업무시트·즐겨찾기, 차량 중복예약 409 차단, 공간-예배 충돌 차단, 비품 잔여수량 차단, 노코드 맞춤 신청서."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        # 1. Shared resources include swsch.ipdisk.co.kr NAS & support favorites
        _, rres = admin.req("GET", "/api/office/resources")
        self.assertTrue(any("swsch.ipdisk.co.kr" in (r.get("url") or "") for r in rres["resources"]))
        rid = rres["resources"][0]["id"]
        _, pref = admin.req("POST", f"/api/office/resources/{rid}/pref", {"is_favorite": True, "mark_opened": True})
        self.assertTrue(pref["is_favorite"])

        # 2. Vehicle booking: 1st succeeds, overlapping 2nd MUST fail with 409 Conflict!
        _, vres = admin.req("GET", "/api/office/vehicles")
        vid = vres["vehicles"][0]["id"]
        st1, b1 = admin.req("POST", "/api/office/vehicle-bookings", {
            "vehicle_id": vid, "start_datetime": "2027-02-10 09:00", "end_datetime": "2027-02-10 15:00",
            "driver_name": "이우성", "purpose": "수련회 답사", "passenger_count": 5,
        })
        self.assertEqual(st1, 201)
        st2, err2 = admin.req("POST", "/api/office/vehicle-bookings", {
            "vehicle_id": vid, "start_datetime": "2027-02-10 12:00", "end_datetime": "2027-02-10 18:00",
            "driver_name": "김정훈", "purpose": "중복 예약 시도", "passenger_count": 3,
        }, expect_error=True)
        self.assertEqual(st2, 409)
        self.assertEqual(err2["code"], "conflict")

        # 3. Space booking conflicts with existing Sunday worship in '본당' (13:30~14:54) -> 409 Conflict!
        _, sres = admin.req("GET", "/api/office/spaces")
        main_hall = next(s for s in sres["spaces"] if s["name"] == "본당")
        from app.config import today_kst, week_bounds
        _, sun = week_bounds(today_kst())
        st_sp, _ = admin.req("POST", "/api/office/space-bookings", {
            "space_id": main_hall["id"], "booking_date": sun.isoformat(),
            "start_time": "14:00", "end_time": "15:00", "purpose": "예배 시간 겹침 시도",
        }, expect_error=True)
        self.assertEqual(st_sp, 409)

        # 4. Equipment loan exceeding available quantity -> 409 Conflict!
        _, eres = admin.req("GET", "/api/office/equipment")
        proj = next(e for e in eres["equipment"] if "프로젝터" in e["name"])
        admin.req("POST", "/api/office/equipment-loans", {
            "equipment_id": proj["id"], "quantity": proj["total_qty"],
            "start_date": "2027-02-15", "end_date": "2027-02-16", "purpose": "전량 대여",
        })
        st_eq, _ = admin.req("POST", "/api/office/equipment-loans", {
            "equipment_id": proj["id"], "quantity": 1,
            "start_date": "2027-02-15", "end_date": "2027-02-15", "purpose": "재고 초과 대여 시도",
        }, expect_error=True)
        self.assertEqual(st_eq, 409)

        # 5. No-code custom form builder + submission
        st_cf, cf = admin.req("POST", "/api/office/forms", {
            "title": "지출결의서 테스트", "category": "재정",
            "fields": [{"key": "item", "label": "항목", "type": "text", "required": True}, {"key": "amt", "label": "금액", "type": "number", "required": True}],
        })
        self.assertEqual(st_cf, 201)
        st_sub, _ = admin.req("POST", f"/api/office/forms/{cf['form']['id']}/submit", {"answers": {"항목": "간식비", "금액": 50000}})
        self.assertEqual(st_sub, 201)

    def test_10_kakao_monthly_servants_text_paste(self):
        """월별 예배위원 카톡 텍스트 복붙('12월 예배위원 올립니다:) / 6일 기도 유윤서 봉헌 김진선 ...') AI 분석 및 반영."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")
        msg = """12월 예배위원 올립니다:)
6일 기도 유윤서 봉헌 김진선
13일 기도 박주희 봉헌 안성빈
20일 기도 화예찬 봉헌 김승찬
27일 기도 국하은 봉헌 강민구"""
        st, res = admin.req("POST", "/api/ai/analyze", {"raw_text": msg, "message_date": "2026-12-01"})
        self.assertEqual(st, 201)
        items = res["parsed_items"]
        self.assertEqual(len(items), 4)
        self.assertEqual([it["start_date"] for it in items], ["2026-12-06", "2026-12-13", "2026-12-20", "2026-12-27"])
        self.assertEqual(items[0]["after"]["roles"], {"대표기도": "유윤서", "봉헌": "김진선"})
        self.assertEqual(items[2]["after"]["roles"], {"대표기도": "화예찬", "봉헌": "김승찬"})
        _, appr = admin.req("POST", f"/api/ai/extractions/{res['extraction_id']}/approve", {"approved_indices": [1, 2, 3, 4]})
        self.assertEqual(len(appr["applied"]), 4)
        _, dec = admin.req("GET", "/api/monthly-servants?year_month=2026-12&service_type=%EC%B2%AD%EB%85%84%EC%98%88%EB%B0%B0")
        dec20 = next(s for s in dec["sundays"] if s["date"] == "2026-12-20")
        self.assertEqual(dec20["roles"]["대표기도"]["name"], "화예찬")
        self.assertEqual(dec20["roles"]["봉헌"]["name"], "김승찬")

    def test_11_ad_image_upload_validation_and_auth_retrieval(self):
        """광고 이미지 첨부 업로드(매직바이트 검증), 비로그인 차단, 광고 저장 및 다운로드 URL 검증."""
        import base64
        from app.config import UPLOADS_DIR

        admin = self._client()
        admin.login("woosung@suwonseong.test")
        anon = self._client()

        # 1. Reject disguised non-image (HTML) payload
        fake_b64 = base64.b64encode(b"<script>alert(1)</script>").decode("ascii")
        st_bad, _ = admin.req("POST", "/api/uploads/image", {
            "filename": "fake.png", "data_base64": f"data:image/png;base64,{fake_b64}",
        }, expect_error=True)
        self.assertEqual(st_bad, 400)

        # 2. Upload valid PNG bytes
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        png_1x1_b64 = base64.b64encode(png_bytes).decode("ascii")
        st_up, up = admin.req("POST", "/api/uploads/image", {
            "filename": "happyday_poster.png",
            "content_type": "image/png",
            "data_base64": f"data:image/png;base64,{png_1x1_b64}",
        })
        self.assertEqual(st_up, 201)
        self.assertTrue(up["url"].startswith("/api/uploads/ads/"))

        try:
            # 3. Unauthenticated GET must be blocked (401)
            st_anon, _ = anon.req("GET", up["url"], expect_error=True)
            self.assertEqual(st_anon, 401)

            # 4. Authenticated GET succeeds with PNG magic bytes
            st_get, raw = admin.req("GET", up["url"])
            self.assertEqual(st_get, 200)

            # 5. Save ad with uploaded image URL
            st_ad, created = admin.req("POST", "/api/ads", {
                "title": "청년 해피데이 포스터 테스트",
                "category": "청년공동체 행사",
                "use_bulletin": 1, "use_oral": 1, "use_video": 1, "is_media_only": 1,
                "bulletin_text": "12.27.(주일) 오후 1시 30분 본당",
                "media_url": up["url"],
            })
            self.assertEqual(st_ad, 201)
            self.assertEqual(created["ad"]["media_url"], up["url"])
        finally:
            stored = UPLOADS_DIR / "ads" / up["filename"]
            if stored.exists():
                stored.unlink()

    def test_12_knowledge_md_bulk_upload_and_thanksgiving_precedent_search(self):
        """MD 주간보고서·큐시트 일괄 업로드, '추수감사절' 유의어 전례 검색(챙겨야 할 것들+어떻게 했는지), 제한 문서 RBAC 차단."""
        import urllib.parse
        admin = self._client()
        admin.login("woosung@suwonseong.test")
        pastor = self._client()
        pastor.login("pastor.park@suwonseong.test")

        md_cue = """# 2025-11-16 추수감사주일 청년예배 큐시트
| 순서 | 시간 | 내용 | 준비사항 |
| --- | --- | --- | --- |
| 예배로 초청 | 13:30 | 추수감사주일 개회 | 강대상 과일 바구니 배치 사전 확인 |
| 특송 | 13:55 | 연합 찬양팀 특송 | 핸드마이크 4대 및 반주 음향 리허설 필수 |

## 예배 특이사항 및 준비 체크리스트
- [ ] 추수감사헌금 봉투 예배당 입구 비치 확인
- [ ] 예배 후 강단 과일 나눔 박스 포장 준비 (새가족 우선 전달)
"""
        md_rep = """# 2025-11-19 수원성 청년공동체 주간보고서
## 지난주 사역 보고
- 11월 16일 추수감사주일 청년예배 대면 218명 참석, 감사카드 벽면 전시 진행.
- 예배 후 과일 나눔 봉사로 지역 이웃 15가정 전달 완료.

## 논의 및 유의사항
- 내년 추수감사주일에는 감사카드 펜 수량을 넉넉히 준비 필요.
"""
        md_secret = """# 2025-11-20 비공개 심방 기록
## 추수감사주일 가정 심방 상담
- 민감한 가정 건강 문제 기도제목 기록.
"""
        st1, bulk1 = admin.req("POST", "/api/knowledge/bulk", {
            "docs": [
                {"source_filename": "2025-11-16_추수감사주일_큐시트.md", "content_md": md_cue},
                {"source_filename": "2025-11-19_주간보고서.md", "content_md": md_rep},
                {"source_filename": "2025-11-20_비공개심방.md", "content_md": md_secret, "is_restricted": 1},
            ]
        })
        self.assertEqual(st1, 201)
        self.assertEqual(bulk1["created"], 3)
        self.assertEqual(bulk1["docs"][0]["doc_type"], "예배 큐시트")
        self.assertEqual(bulk1["docs"][0]["doc_date"], "2025-11-16")
        self.assertEqual(bulk1["docs"][1]["doc_type"], "주간보고서")

        # Duplicate re-upload must update in-place without creating duplicates
        st2, bulk2 = admin.req("POST", "/api/knowledge/bulk", {
            "docs": [{"source_filename": "2025-11-16_추수감사주일_큐시트.md", "content_md": md_cue}]
        })
        self.assertEqual(st2, 201)
        self.assertEqual(bulk2["created"], 0)
        self.assertEqual(bulk2["updated"], 1)

        # Search '추수감사절' (synonym expands to '추수감사주일'!) as regular pastor:
        # Must find the 2 public docs and NEVER expose the restricted doc!
        q_enc = urllib.parse.quote("추수감사절")
        _, kres = pastor.req("GET", f"/api/knowledge?q={q_enc}")
        brief = kres["precedent_brief"]
        self.assertEqual(brief["total_docs"], 2)
        self.assertEqual(brief["years_covered"], [2025])
        chk_joined = " ".join(c["item"] for c in brief["checklist_to_prepare"])
        self.assertIn("추수감사헌금 봉투", chk_joined)
        self.assertIn("강단 과일", chk_joined)
        how_joined = " ".join(sn["text"] for p in brief["how_we_did_it"] for sn in p["snippets"])
        self.assertIn("감사카드 벽면 전시", how_joined)
        self.assertNotIn("민감한 가정 건강", how_joined)

        # Direct GET to restricted doc must be 403 for regular pastor
        secret_id = bulk1["docs"][2]["id"]
        st_sec, _ = pastor.req("GET", f"/api/knowledge/{secret_id}", expect_error=True)
        self.assertEqual(st_sec, 403)

        # Global search /api/search?q=추수감사절 also surfaces knowledge_precedents!
        _, gres = pastor.req("GET", f"/api/search?q={q_enc}")
        self.assertIsNotNone(gres.get("knowledge_precedents"))
        self.assertEqual(gres["knowledge_precedents"]["total_docs"], 2)

    def test_13_swswedding_sync_idempotent_and_malformed_time_safe(self):
        """swsyouth.org 결혼일정 JSON 동기화: [본식: HH:MM~HH:MM] 추출, undefined 시간 안전 처리, 중복 방지."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")
        sample_feed = [
            {
                "w_date": "2027-04-17",
                "w_time": "11:00~14:00",
                "location": "경기도 수원시 팔달구 웨딩홀 3층 그랜드홀",
                "content": "[본식: 12:00~13:00] 홍길동·김영희 결혼예식",
            },
            {
                "w_date": "2027-05-08",
                "w_time": "undefined~15:30",
                "location": "수원성교회 본당",
                "content": "[본식: 13:30~14:30] 청년부 결혼 축복예식",
            },
        ]
        st1, res1 = admin.req("POST", "/api/integrations/swswedding/sync", {"items": sample_feed})
        self.assertEqual(st1, 200)
        self.assertEqual(res1["created"], 2)
        self.assertEqual(res1["updated"], 0)

        # Re-sync must update in-place with 0 new duplicates
        st2, res2 = admin.req("POST", "/api/integrations/swswedding/sync", {"items": sample_feed})
        self.assertEqual(st2, 200)
        self.assertEqual(res2["created"], 0)
        self.assertEqual(res2["updated"], 2)

        # Verify events landed under '결혼' category with exact ceremony times
        _, evs = admin.req("GET", "/api/events?start=2027-04-01&end=2027-05-31")
        weddings = [e for e in evs["events"] if e.get("ministry_type_name") == "결혼"]
        self.assertEqual(len(weddings), 2)
        self.assertEqual(weddings[0]["start_time"], "12:00")
        self.assertEqual(weddings[0]["end_time"], "13:00")
        self.assertEqual(weddings[1]["start_time"], "13:30")
        self.assertEqual(weddings[1]["end_time"], "14:30")

    def test_14_cuesheet_and_ads_print_word_exports(self):
        """예배 큐시트 및 광고관리 인쇄/PDF(HTML) · Word(.doc) 출력 엔드포인트 검증."""
        admin = self._client()
        admin.login("woosung@suwonseong.test")

        # 1. Cuesheet print & Word exports
        _, clist = admin.req("GET", "/api/cuesheets")
        cs_id = clist["cuesheets"][0]["id"]
        st_cp, html_cp = admin.req("GET", f"/api/cuesheets/{cs_id}/export?format=print")
        self.assertEqual(st_cp, 200)
        self.assertIn("수원성교회 청년공동체 예배 큐시트", html_cp)
        self.assertIn("광고 멘트 · 주보 · 영상 자막 3영역 비교표", html_cp)

        st_cw, doc_cw = admin.req("GET", f"/api/cuesheets/{cs_id}/export?format=word")
        self.assertEqual(st_cw, 200)
        self.assertIn("예배 순서", doc_cw)

        # 2. Ads print & Word exports
        st_ap, html_ap = admin.req("GET", "/api/ads/export?target_sunday=2026-12-27&format=print")
        self.assertEqual(st_ap, 200)
        self.assertIn("수원성교회 청년공동체 주일 광고 통합 원고", html_ap)
        self.assertIn("주보 게재용 광고 원고", html_ap)
        self.assertIn("인도자 구두광고 낭독 원고", html_ap)
        self.assertIn("영상 · 방송팀 자막 정리", html_ap)

        st_aw, doc_aw = admin.req("GET", "/api/ads/export?target_sunday=2026-12-27&format=word")
        self.assertEqual(st_aw, 200)
        self.assertIn("새가족 등록 안내", doc_aw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
