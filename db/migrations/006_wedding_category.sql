-- 006_wedding_category.sql
-- 통합 캘린더 카테고리 분리(차량 · 결혼 · 예배 등)를 위한 사역 유형 보강

INSERT OR IGNORE INTO ministry_types(name, color, is_worship, sort_order, is_active)
VALUES
    ('결혼', '#7C44D6', 0, 85, 1),
    ('차량', '#2F5D50', 0, 86, 1);

-- 기존 차량 예약으로 생성된 통합 일정의 유형을 '차량'으로 정리
UPDATE events
SET ministry_type_id = (SELECT id FROM ministry_types WHERE name = '차량' LIMIT 1)
WHERE source_type = 'vehicle_booking'
  AND EXISTS (SELECT 1 FROM ministry_types WHERE name = '차량');
