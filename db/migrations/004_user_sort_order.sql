-- 수원성 사역지원실 Migration 004
-- 교역자 직급/서열 순서(sort_order) 고정:
-- 10 윤현호(총괄), 20 이우성(행정, 드림), 30 김정훈(미션), 40 임예제(비전), 50 박종일(양육, 찬양), 60 이보슬(영성), 70 조인환(새가족)

ALTER TABLE users ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 100;

UPDATE users SET sort_order = 10 WHERE name = '윤현호';
UPDATE users SET sort_order = 20 WHERE name = '이우성';
UPDATE users SET sort_order = 30 WHERE name = '김정훈';
UPDATE users SET sort_order = 40 WHERE name = '임예제';
UPDATE users SET sort_order = 50 WHERE name = '박종일';
UPDATE users SET sort_order = 60 WHERE name = '이보슬';
UPDATE users SET sort_order = 70 WHERE name = '조인환';
UPDATE users SET sort_order = 200 WHERE role = 'department_staff';
