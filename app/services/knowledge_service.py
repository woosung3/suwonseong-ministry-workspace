"""Markdown(.md) 사역 아카이브 일괄 업로드 & 절기·행사 전례 검색 엔진.
과거 주간보고서·예배 큐시트 MD 파일을 축적하고, '추수감사절' 등을 검색하면
① 챙겨야 할 것들(준비·체크사항), ② 그동안 어떻게 했는지(연도별 진행 이력·하이라이트 발췌)를
원본 데이터 기반으로 자동 정리하여 제공합니다(DB에 없는 내용은 임의 생성하지 않음)."""
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.auth import can_manage_all, can_view_restricted
from app.config import now_iso
from app.db import dict_from_row, dicts_from_rows, event_bus, log_audit

# 한국 교회 절기·사역 유의어 확장 사전 (검색 누락 방지)
SYNONYM_GROUPS: List[List[str]] = [
    ["추수감사절", "추수감사주일", "추수감사", "감사주일"],
    ["성탄절", "성탄감사예배", "성탄", "크리스마스", "대림절", "성탄이브"],
    ["부활절", "부활주일", "고난주간", "사순절", "종려주일", "성금요일"],
    ["신년특새", "신년특별새벽기도회", "특별새벽기도회", "특새"],
    ["월삭", "월삭기도회", "월삭새벽기도회"],
    ["해피데이", "청년 해피데이", "초청주일", "새생명"],
    ["수련회", "리더십수련회", "청년수련회", "캠프", "MT", "리트릿"],
    ["비전트립", "단기선교", "선교", "아웃리치"],
    ["사랑의 헌금", "사랑의헌금", "구제헌금", "헤세드", "오이코스", "IJM"],
    ["선교헌금", "선교주일"],
    ["새가족", "새가족부", "새가족 수료", "새가족 교육"],
    ["임명식", "임명", "근속", "시상", "유빌라테 임명", "카리스 임명"],
    ["세례", "세례식", "입교", "성찬", "성찬예배", "성찬식"],
    ["송구영신", "송구영신예배", "공동의회", "예결산", "예·결산"],
    ["군입대", "군전역", "파송", "전역"],
    ["결혼", "결혼축복", "결혼광고"],
    ["카이로스", "카이로스 워십", "목요예배"],
    ["양육", "제자양육", "마음양육", "리더십", "순장", "LTC", "SBC", "영성아카데미"],
]

AUTO_TAG_KEYWORDS = [
    "추수감사절", "추수감사주일", "성탄절", "성탄감사예배", "대림절", "송구영신",
    "신년특새", "고난주간", "부활절", "사순절", "월삭", "해피데이",
    "수련회", "리더십수련회", "비전트립", "단기선교", "사랑의 헌금", "선교헌금",
    "세례", "성찬", "임명식", "근속자 시상", "공동의회", "새가족",
    "카이로스", "드림공동체", "비전공동체", "미션공동체", "카리스", "유빌라테",
    "군입대", "군전역", "결혼축복", "양육", "심방",
]

CHECKLIST_HEADING_RE = re.compile(
    r"(준비|체크|특이사항|유의|협조|논의|결정|전달|비고|할\s*일|챙겨|점검|주의|광고|안내|계획|후속)"
)
CHECKLIST_LINE_RE = re.compile(
    r"(?:^\s*[-*•]\s*\[[ xX]\]|준비\s*[:：]|유의\s*[:：]|확인\s*[:：]|주의\s*[:：]|특이사항\s*[:：]|체크\s*[:：]|필요|챙길|사전\s*확인|리허설|자막|PPT|핸드마이크|조명|반주|문의\s*[:：]|마감)"
)


def expand_query_terms(query: str) -> List[str]:
    q = (query or "").strip()
    if not q:
        return []
    raw_tokens = [t.strip() for t in re.split(r"[\s,/·]+", q) if len(t.strip()) >= 1]
    expanded: List[str] = []
    seen = set()

    def add_term(term: str) -> None:
        tl = term.lower()
        if tl and tl not in seen:
            seen.add(tl)
            expanded.append(term)

    add_term(q)
    for tok in raw_tokens:
        add_term(tok)
        for grp in SYNONYM_GROUPS:
            if any(tok.lower() in g.lower() or g.lower() in tok.lower() for g in grp):
                for g in grp:
                    add_term(g)
    return expanded


def _detect_doc_type(filename: str, content_md: str, explicit: Optional[str] = None) -> str:
    if explicit and explicit != "자동 분류":
        return explicit
    probe = f"{filename}\n{content_md[:600]}"
    if re.search(r"큐시트|cuesheet|예배\s*순서|R/T|예배로\s*초청|축도송", probe, re.IGNORECASE):
        return "예배 큐시트"
    if re.search(r"주간보고|주간회의|출석\s*현황|헌금\s*현황|담임목사님\s*보고|사역보고", probe, re.IGNORECASE):
        return "주간보고서"
    if re.search(r"회의록|회의\s*내용|안건|결정사항", probe, re.IGNORECASE):
        return "회의록"
    if re.search(r"기획안|결과보고|수련회|비전트립|해피데이|행사\s*개요", probe, re.IGNORECASE):
        return "행사 기획/결과"
    if re.search(r"매뉴얼|규칙|가이드|운영\s*지침", probe, re.IGNORECASE):
        return "사역 매뉴얼"
    return "기타"


def _detect_date_and_year(filename: str, content_md: str) -> Tuple[Optional[str], Optional[int]]:
    probe = f"{filename}\n" + "\n".join(content_md.splitlines()[:35])

    # 1. YYYY-MM-DD or YYYY.MM.DD or YYYY_MM_DD or YYYY년 M월 D일
    m = re.search(r"(20\d{2})\s*[-._/년]\s*(\d{1,2})\s*[-._/월]\s*(\d{1,2})\s*일?", probe)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}-{mo:02d}-{da:02d}", y

    # 2. Compact 6-digit YYMMDD in filename (e.g. 251116_큐시트.md or 20251116)
    m8 = re.search(r"(20\d{2})(\d{2})(\d{2})", filename)
    if m8:
        y, mo, da = int(m8.group(1)), int(m8.group(2)), int(m8.group(3))
        if 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}-{mo:02d}-{da:02d}", y
    m6 = re.search(r"(?<!\d)(2[0-9])(\d{2})(\d{2})(?!\d)", filename)
    if m6:
        y, mo, da = 2000 + int(m6.group(1)), int(m6.group(2)), int(m6.group(3))
        if 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}-{mo:02d}-{da:02d}", y

    # 3. Year only
    my = re.search(r"(20\d{2})\s*년?", probe)
    if my:
        return None, int(my.group(1))
    return None, None


def _clean_md_line(line: str) -> str:
    s = line.strip()
    s = re.sub(r"^[-*•]\s*(\[[ xX]\])?\s*", "", s)
    s = re.sub(r"^#+\s*", "", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s.strip()


def _extract_checklist_items(content_md: str) -> List[Dict[str, str]]:
    """마크다운 문서에서 준비사항·체크리스트·특이사항·유의사항 항목 자동 추출."""
    items: List[Dict[str, str]] = []
    seen = set()
    cur_section = "본문"
    in_checklist_section = False

    for raw in content_md.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            cur_section = _clean_md_line(line)
            in_checklist_section = bool(CHECKLIST_HEADING_RE.search(cur_section))
            continue
        # Skip markdown table separator rows
        if re.match(r"^\|?[\s:-]+\|[\s|:-]*$", line):
            continue

        # Parse table row if it has meaningful prep/notes columns
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            non_empty = [c for c in cells if c and c not in ("-", "—", "없음", "X")]
            joined = " · ".join(non_empty)
            if len(joined) >= 6 and (in_checklist_section or CHECKLIST_LINE_RE.search(joined)):
                cleaned = _clean_md_line(joined)[:180]
                if cleaned not in seen and not re.match(r"^(순서|번호|구분|시간|Time|R/T)", cleaned):
                    seen.add(cleaned)
                    items.append({"section": cur_section, "text": cleaned})
            continue

        is_bullet = bool(re.match(r"^([-*•]|\d+[.)])\s+", line))
        if (in_checklist_section and (is_bullet or len(line) >= 6)) or CHECKLIST_LINE_RE.search(line):
            cleaned = _clean_md_line(line)[:180]
            if len(cleaned) >= 5 and cleaned not in seen:
                seen.add(cleaned)
                items.append({"section": cur_section, "text": cleaned})
        if len(items) >= 35:
            break
    return items


def parse_markdown_metadata(filename: str, content_md: str, explicit_type: Optional[str] = None, explicit_title: Optional[str] = None) -> Dict[str, Any]:
    lines = content_md.splitlines()
    # Derive title from first H1/H2 heading or filename stem
    title = (explicit_title or "").strip()
    if not title:
        for ln in lines[:15]:
            if ln.strip().startswith("#"):
                cand = _clean_md_line(ln)
                if len(cand) >= 2:
                    title = cand[:120]
                    break
    if not title:
        title = re.sub(r"\.(md|markdown|txt)$", "", filename or "제목 없는 문서", flags=re.IGNORECASE).strip()

    doc_type = _detect_doc_type(filename, content_md, explicit_type)
    doc_date, doc_year = _detect_date_and_year(filename, content_md)

    # Auto tags
    tags: List[str] = []
    hay = f"{filename}\n{title}\n{content_md}"
    for kw in AUTO_TAG_KEYWORDS:
        if kw in hay and kw not in tags:
            tags.append(kw)
    if doc_type != "기타" and doc_type not in tags:
        tags.insert(0, doc_type)

    # Concise summary from first meaningful text lines
    summary_parts = []
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#") or s.startswith("---") or re.match(r"^\|?[\s:-]+\|[\s|:-]*$", s):
            continue
        cleaned = _clean_md_line(s.replace("|", " "))
        if len(cleaned) >= 6:
            summary_parts.append(cleaned)
        if len(" / ".join(summary_parts)) >= 140:
            break
    summary = " / ".join(summary_parts)[:180]

    checklist = _extract_checklist_items(content_md)
    content_hash = hashlib.sha256(content_md.strip().encode("utf-8")).hexdigest()

    return {
        "title": title,
        "doc_type": doc_type,
        "doc_date": doc_date,
        "doc_year": doc_year,
        "tags": tags[:15],
        "checklist": checklist,
        "summary": summary,
        "content_hash": content_hash,
    }


def upsert_knowledge_doc(conn, actor: Dict[str, Any], payload: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    content_md = (payload.get("content_md") or "").strip()
    if not content_md:
        raise ValueError("마크다운 본문 내용이 비어 있습니다.")
    filename = (payload.get("source_filename") or payload.get("filename") or "").strip()
    meta = parse_markdown_metadata(
        filename,
        content_md,
        explicit_type=payload.get("doc_type"),
        explicit_title=payload.get("title"),
    )
    if payload.get("doc_date"):
        meta["doc_date"] = payload["doc_date"]
        try:
            meta["doc_year"] = int(payload["doc_date"][:4])
        except Exception:
            pass
    if payload.get("tags") and isinstance(payload["tags"], list):
        for t in payload["tags"]:
            t = str(t).strip()
            if t and t not in meta["tags"]:
                meta["tags"].append(t)

    is_restricted = 1 if (payload.get("is_restricted") or payload.get("visibility") == "restricted") else 0
    visibility = "restricted" if is_restricted else "public_staff"
    now = now_iso()

    # Check exact content hash duplicate first
    existing = conn.execute("SELECT id FROM knowledge_docs WHERE content_hash = ?", (meta["content_hash"],)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE knowledge_docs SET title=?, doc_type=?, doc_date=?, doc_year=?, tags_json=?, checklist_json=?,
                   summary=?, visibility=?, is_restricted=?, updated_at=?
            WHERE id=?
            """,
            (
                meta["title"], meta["doc_type"], meta["doc_date"], meta["doc_year"],
                json.dumps(meta["tags"], ensure_ascii=False),
                json.dumps(meta["checklist"], ensure_ascii=False),
                meta["summary"], visibility, is_restricted, now, existing["id"],
            ),
        )
        row = _hydrate_doc(dict_from_row(conn.execute("SELECT * FROM knowledge_docs WHERE id = ?", (existing["id"],)).fetchone()))
        return row, "updated"

    # Also update in-place if same source_filename was re-uploaded with edits
    if filename:
        by_file = conn.execute("SELECT id FROM knowledge_docs WHERE source_filename = ? LIMIT 1", (filename,)).fetchone()
        if by_file:
            conn.execute(
                """
                UPDATE knowledge_docs SET title=?, doc_type=?, doc_date=?, doc_year=?, tags_json=?, checklist_json=?,
                       summary=?, content_md=?, content_hash=?, visibility=?, is_restricted=?, updated_at=?
                WHERE id=?
                """,
                (
                    meta["title"], meta["doc_type"], meta["doc_date"], meta["doc_year"],
                    json.dumps(meta["tags"], ensure_ascii=False),
                    json.dumps(meta["checklist"], ensure_ascii=False),
                    meta["summary"], content_md, meta["content_hash"], visibility, is_restricted, now, by_file["id"],
                ),
            )
            row = _hydrate_doc(dict_from_row(conn.execute("SELECT * FROM knowledge_docs WHERE id = ?", (by_file["id"],)).fetchone()))
            log_audit(conn, "knowledge_doc", by_file["id"], "update", actor["id"], None, {"title": meta["title"], "filename": filename}, "MD 아카이브 갱신")
            return row, "updated"

    cur = conn.execute(
        """
        INSERT INTO knowledge_docs(
            title, doc_type, doc_date, doc_year, tags_json, checklist_json, summary,
            content_md, source_filename, content_hash, visibility, is_restricted,
            uploaded_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            meta["title"], meta["doc_type"], meta["doc_date"], meta["doc_year"],
            json.dumps(meta["tags"], ensure_ascii=False),
            json.dumps(meta["checklist"], ensure_ascii=False),
            meta["summary"], content_md, filename, meta["content_hash"],
            visibility, is_restricted, actor["id"], now, now,
        ),
    )
    did = cur.lastrowid
    log_audit(conn, "knowledge_doc", did, "create", actor["id"], None, {"title": meta["title"], "doc_type": meta["doc_type"]}, "MD 아카이브 등록")
    row = _hydrate_doc(dict_from_row(conn.execute("SELECT * FROM knowledge_docs WHERE id = ?", (did,)).fetchone()))
    return row, "created"


def bulk_import_knowledge_docs(conn, actor: Dict[str, Any], docs_payload: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not docs_payload:
        raise ValueError("업로드할 마크다운(.md) 문서가 없습니다.")
    created, updated, skipped = 0, 0, 0
    saved_docs = []
    for item in docs_payload[:100]:
        if not (item.get("content_md") or "").strip():
            skipped += 1
            continue
        doc, status = upsert_knowledge_doc(conn, actor, item)
        if status == "created":
            created += 1
        else:
            updated += 1
        saved_docs.append(doc)
    event_bus.publish("knowledge_updated", {"created": created, "updated": updated})
    return {"created": created, "updated": updated, "skipped": skipped, "docs": saved_docs}


def _hydrate_doc(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    row["tags"] = json.loads(row.get("tags_json") or "[]")
    row["checklist"] = json.loads(row.get("checklist_json") or "[]")
    return row


def get_knowledge_doc(conn, user: Dict[str, Any], doc_id: int) -> Dict[str, Any]:
    row = dict_from_row(
        conn.execute(
            """
            SELECT k.*, u.name AS uploader_name
            FROM knowledge_docs k LEFT JOIN users u ON u.id = k.uploaded_by
            WHERE k.id = ?
            """,
            (doc_id,),
        ).fetchone()
    )
    if not row:
        raise FileNotFoundError("해당 아카이브 문서를 찾을 수 없습니다.")
    if row["is_restricted"] and not can_view_restricted(user, row.get("uploaded_by")):
        raise PermissionError("제한된 아카이브 문서는 열람 권한이 있는 사용자만 볼 수 있습니다.")
    return _hydrate_doc(row)


def delete_knowledge_doc(conn, actor: Dict[str, Any], doc_id: int) -> None:
    row = dict_from_row(conn.execute("SELECT * FROM knowledge_docs WHERE id = ?", (doc_id,)).fetchone())
    if not row:
        raise FileNotFoundError("문서를 찾을 수 없습니다.")
    if not can_manage_all(actor) and row.get("uploaded_by") != actor["id"]:
        raise PermissionError("관리자 또는 업로드한 작성자만 삭제할 수 있습니다.")
    conn.execute("DELETE FROM knowledge_docs WHERE id = ?", (doc_id,))
    log_audit(conn, "knowledge_doc", doc_id, "delete", actor["id"], {"title": row["title"]}, None, "MD 아카이브 삭제")
    event_bus.publish("knowledge_updated", {"deleted_id": doc_id})


def _extract_matching_snippets(content_md: str, terms: List[str], max_snippets: int = 5) -> List[Dict[str, str]]:
    """검색 키워드/유의어가 등장하는 문맥 섹션과 줄을 정확히 발췌 (그동안 어떻게 했는지)."""
    lines = content_md.splitlines()
    cur_section = "본문"
    snippets: List[Dict[str, str]] = []
    seen = set()
    terms_low = [t.lower() for t in terms if t]

    for idx, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#"):
            cur_section = _clean_md_line(s)
            # If the heading itself matches, capture the next 1-3 body lines under this heading!
            if any(t in cur_section.lower() for t in terms_low):
                body_lines = []
                for j in range(idx + 1, min(len(lines), idx + 6)):
                    nxt = lines[j].strip()
                    if not nxt:
                        continue
                    if nxt.startswith("#"):
                        break
                    if re.match(r"^\|?[\s:-]+\|[\s|:-]*$", nxt):
                        continue
                    body_lines.append(_clean_md_line(nxt.replace("|", " · ")))
                    if len(body_lines) >= 3:
                        break
                txt = " / ".join(body_lines) if body_lines else cur_section
                key = f"{cur_section}:{txt[:50]}"
                if key not in seen:
                    seen.add(key)
                    snippets.append({"section": cur_section, "text": txt[:260]})
            continue

        if re.match(r"^\|?[\s:-]+\|[\s|:-]*$", s):
            continue
        low = s.lower()
        if any(t in low for t in terms_low):
            cleaned = _clean_md_line(s.replace("|", " · "))
            if len(cleaned) >= 4:
                key = f"{cur_section}:{cleaned[:50]}"
                if key not in seen:
                    seen.add(key)
                    snippets.append({"section": cur_section, "text": cleaned[:260]})
        if len(snippets) >= max_snippets:
            break
    return snippets


def search_knowledge_precedents(
    conn,
    user: Dict[str, Any],
    query: str = "",
    doc_type: str = "",
    year: str = "",
) -> Dict[str, Any]:
    """MD 아카이브 목록 조회 및 '추수감사절' 등 전례 종합 검색(챙겨야 할 것들 + 그동안 어떻게 했는지)."""
    sql = """
        SELECT k.*, u.name AS uploader_name
        FROM knowledge_docs k LEFT JOIN users u ON u.id = k.uploaded_by
        WHERE 1=1
    """
    params: List[Any] = []
    if not can_view_restricted(user):
        sql += " AND (k.is_restricted = 0 OR k.uploaded_by = ?)"
        params.append(user["id"])
    if doc_type:
        sql += " AND k.doc_type = ?"
        params.append(doc_type)
    if year:
        sql += " AND k.doc_year = ?"
        params.append(int(year))
    sql += " ORDER BY COALESCE(k.doc_date, '') DESC, k.updated_at DESC"

    all_rows = [_hydrate_doc(r) for r in dicts_from_rows(conn.execute(sql, params).fetchall())]

    # Collect filter metadata from all accessible docs
    all_tags_count: Dict[str, int] = {}
    years_set = set()
    for d in all_rows:
        if d.get("doc_year"):
            years_set.add(d["doc_year"])
        for t in d.get("tags", []):
            all_tags_count[t] = all_tags_count.get(t, 0) + 1
    top_tags = [k for k, _ in sorted(all_tags_count.items(), key=lambda x: (-x[1], x[0]))[:14]]

    q = (query or "").strip()
    if not q:
        # Return slimmed list (omit full content_md in list payload for speed)
        slim = [{k: v for k, v in d.items() if k != "content_md"} for d in all_rows]
        return {
            "query": "",
            "expanded_terms": [],
            "docs": slim,
            "precedent_brief": None,
            "available_years": sorted(years_set, reverse=True),
            "available_tags": top_tags,
            "total_archive_count": len(all_rows),
        }

    terms = expand_query_terms(q)
    terms_low = [t.lower() for t in terms]
    scored = []
    for d in all_rows:
        title_low = (d["title"] or "").lower()
        tags_low = " ".join(d.get("tags", [])).lower()
        body_low = (d["content_md"] or "").lower()
        score = 0
        matched_terms = []
        for t in terms_low:
            hit = False
            if t in title_low:
                score += 12
                hit = True
            if t in tags_low:
                score += 8
                hit = True
            cnt = body_low.count(t)
            if cnt > 0:
                score += min(cnt * 2, 10)
                hit = True
            if hit:
                matched_terms.append(t)
        if score > 0:
            snippets = _extract_matching_snippets(d["content_md"], terms, max_snippets=5)
            scored.append((score, d.get("doc_date") or "", d, snippets, matched_terms))

    scored.sort(key=lambda x: (-x[0], -(x[2].get("doc_year") or 0), x[1]))

    # Synthesize ① 챙겨야 할 것들 (Checklist) & ② 그동안 어떻게 했는지 (Precedent Timeline)
    checklist_to_prepare: List[Dict[str, Any]] = []
    seen_chk = set()
    how_we_did_it: List[Dict[str, Any]] = []
    matched_years = set()

    for _, _, d, snippets, matched_terms in scored:
        if d.get("doc_year"):
            matched_years.add(d["doc_year"])

        # Prioritize checklist items that mention query terms, or from docs whose title matches query
        title_hit = any(t in (d["title"] or "").lower() for t in terms_low)
        for chk in d.get("checklist", []):
            txt = chk.get("text", "")
            sec = chk.get("section", "")
            is_rel = title_hit or any(t in txt.lower() or t in sec.lower() for t in terms_low)
            if is_rel and txt not in seen_chk:
                seen_chk.add(txt)
                checklist_to_prepare.append({
                    "item": txt,
                    "section": sec,
                    "source_title": d["title"],
                    "doc_type": d["doc_type"],
                    "doc_date": d.get("doc_date") or (f"{d['doc_year']}년" if d.get("doc_year") else ""),
                    "doc_id": d["id"],
                })
                if len(checklist_to_prepare) >= 24:
                    break

        how_we_did_it.append({
            "doc_id": d["id"],
            "title": d["title"],
            "doc_type": d["doc_type"],
            "doc_date": d.get("doc_date") or "",
            "doc_year": d.get("doc_year"),
            "tags": d.get("tags", []),
            "summary": d.get("summary", ""),
            "snippets": snippets,
            "source_filename": d.get("source_filename", ""),
        })

    slim_matched = [{k: v for k, v in d.items() if k != "content_md"} for _, _, d, _, _ in scored]
    return {
        "query": q,
        "expanded_terms": terms,
        "docs": slim_matched,
        "precedent_brief": {
            "query": q,
            "expanded_terms": terms,
            "total_docs": len(scored),
            "years_covered": sorted(matched_years, reverse=True),
            "checklist_to_prepare": checklist_to_prepare,
            "how_we_did_it": how_we_did_it,
        },
        "available_years": sorted(years_set, reverse=True),
        "available_tags": top_tags,
        "total_archive_count": len(all_rows),
    }
