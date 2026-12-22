-- 005_knowledge_archive.sql
-- 과거 주간보고서·예배 큐시트 등 Markdown(.md) 사역 아카이브 및 절기/행사 전례 검색

CREATE TABLE IF NOT EXISTS knowledge_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL DEFAULT '기타',         -- 주간보고서, 예배 큐시트, 행사 기획/결과, 회의록, 사역 매뉴얼, 기타
    doc_date TEXT,                                 -- YYYY-MM-DD (자동 추출 또는 수동 지정)
    doc_year INTEGER,                              -- 2024, 2025, 2026...
    tags_json TEXT NOT NULL DEFAULT '[]',
    checklist_json TEXT NOT NULL DEFAULT '[]',     -- 자동 추출된 준비사항·체크리스트·특이사항
    summary TEXT NOT NULL DEFAULT '',
    content_md TEXT NOT NULL,
    source_filename TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL UNIQUE,
    visibility TEXT NOT NULL DEFAULT 'public_staff', -- public_staff, restricted
    is_restricted INTEGER NOT NULL DEFAULT 0,
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kdocs_type ON knowledge_docs(doc_type);
CREATE INDEX IF NOT EXISTS idx_kdocs_year ON knowledge_docs(doc_year);
CREATE INDEX IF NOT EXISTS idx_kdocs_date ON knowledge_docs(doc_date);
CREATE INDEX IF NOT EXISTS idx_kdocs_restricted ON knowledge_docs(is_restricted);
