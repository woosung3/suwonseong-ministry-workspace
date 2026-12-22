"""순수 Python HWP 5.0 (OLE2/CFB) 및 HWPX(ZIP/XML) 텍스트·표 추출 파서 (외부 패키지 불필요)."""
import io
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from typing import Dict, List, Optional, Tuple


class SimpleOLE2:
    """최소 구현 OLE2/Compound File Binary 리더 (HWP 5.0 스트림 추출용)."""

    MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != self.MAGIC:
            raise ValueError("유효한 HWP 5.0 (OLE2) 파일이 아닙니다.")
        self.data = data
        self.sector_shift = struct.unpack_from("<H", data, 30)[0]
        self.mini_sector_shift = struct.unpack_from("<H", data, 32)[0]
        self.sector_size = 1 << self.sector_shift
        self.mini_sector_size = 1 << self.mini_sector_shift
        self.first_dir_sector = struct.unpack_from("<I", data, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        self.first_mini_fat_sector = struct.unpack_from("<I", data, 60)[0]
        self.num_mini_fat_sectors = struct.unpack_from("<I", data, 64)[0]
        self.first_difat_sector = struct.unpack_from("<I", data, 68)[0]
        self.num_difat_sectors = struct.unpack_from("<I", data, 72)[0]

        self.fat = self._load_fat()
        self.entries = self._load_directory()
        self.mini_fat = self._load_mini_fat()
        self.mini_stream = self._load_mini_stream()

    def _sector_bytes(self, sid: int) -> bytes:
        off = 512 + sid * self.sector_size
        return self.data[off : off + self.sector_size]

    def _load_fat(self) -> List[int]:
        difat = list(struct.unpack_from("<109I", self.data, 76))
        sec = self.first_difat_sector
        count = 0
        while sec not in (0xFFFFFFFE, 0xFFFFFFFF) and count < self.num_difat_sectors:
            raw = self._sector_bytes(sec)
            n_entries = self.sector_size // 4 - 1
            difat.extend(struct.unpack_from(f"<{n_entries}I", raw, 0))
            sec = struct.unpack_from("<I", raw, n_entries * 4)[0]
            count += 1
        fat: List[int] = []
        for fat_sec in difat:
            if fat_sec in (0xFFFFFFFE, 0xFFFFFFFF):
                continue
            raw = self._sector_bytes(fat_sec)
            fat.extend(struct.unpack_from(f"<{self.sector_size // 4}I", raw, 0))
        return fat

    def _read_chain(self, start_sid: int, fat: List[int], sec_size: int, source: bytes, header_offset: int) -> bytes:
        out = bytearray()
        sid = start_sid
        visited = set()
        while sid not in (0xFFFFFFFE, 0xFFFFFFFF) and sid not in visited and sid < len(fat):
            visited.add(sid)
            off = header_offset + sid * sec_size
            out.extend(source[off : off + sec_size])
            sid = fat[sid]
        return bytes(out)

    def _load_directory(self) -> Dict[str, Tuple[int, int, int]]:
        raw = self._read_chain(self.first_dir_sector, self.fat, self.sector_size, self.data, 512)
        entries: Dict[str, Tuple[int, int, int]] = {}
        nodes = []
        for i in range(0, len(raw), 128):
            chunk = raw[i : i + 128]
            if len(chunk) < 128:
                break
            name_len = struct.unpack_from("<H", chunk, 64)[0]
            obj_type = chunk[66]
            if obj_type == 0 or name_len < 2:
                nodes.append(None)
                continue
            name = chunk[: name_len - 2].decode("utf-16le", errors="ignore")
            left = struct.unpack_from("<I", chunk, 68)[0]
            right = struct.unpack_from("<I", chunk, 72)[0]
            child = struct.unpack_from("<I", chunk, 76)[0]
            start_sid = struct.unpack_from("<I", chunk, 116)[0]
            size = struct.unpack_from("<Q", chunk, 120)[0] & 0xFFFFFFFF
            nodes.append({"name": name, "type": obj_type, "left": left, "right": right, "child": child, "start_sid": start_sid, "size": size})

        def walk(idx: int, prefix: str):
            if idx == 0xFFFFFFFF or idx >= len(nodes) or nodes[idx] is None:
                return
            n = nodes[idx]
            walk(n["left"], prefix)
            full = f"{prefix}/{n['name']}" if prefix else n["name"]
            entries[full] = (n["type"], n["start_sid"], n["size"])
            if n["type"] in (1, 5):  # storage or root
                walk(n["child"], full if n["type"] == 1 else "")
            walk(n["right"], prefix)

        if nodes and nodes[0]:
            entries["Root Entry"] = (nodes[0]["type"], nodes[0]["start_sid"], nodes[0]["size"])
            walk(nodes[0]["child"], "")
        return entries

    def _load_mini_fat(self) -> List[int]:
        if self.first_mini_fat_sector in (0xFFFFFFFE, 0xFFFFFFFF) or self.num_mini_fat_sectors == 0:
            return []
        raw = self._read_chain(self.first_mini_fat_sector, self.fat, self.sector_size, self.data, 512)
        return list(struct.unpack_from(f"<{len(raw) // 4}I", raw, 0))

    def _load_mini_stream(self) -> bytes:
        root = self.entries.get("Root Entry")
        if not root or root[1] in (0xFFFFFFFE, 0xFFFFFFFF):
            return b""
        return self._read_chain(root[1], self.fat, self.sector_size, self.data, 512)[: root[2]]

    def list_streams(self) -> List[str]:
        return [k for k, v in self.entries.items() if v[0] == 2]

    def read_stream(self, name: str) -> bytes:
        meta = self.entries.get(name)
        if not meta:
            raise KeyError(f"Stream not found: {name}")
        _, start_sid, size = meta
        if size == 0:
            return b""
        if size < self.mini_cutoff and self.mini_stream:
            raw = self._read_chain(start_sid, self.mini_fat, self.mini_sector_size, self.mini_stream, 0)
            return raw[:size]
        raw = self._read_chain(start_sid, self.fat, self.sector_size, self.data, 512)
        return raw[:size]


def _extract_hwp5_section_paragraphs(section_bytes: bytes, compressed: bool) -> List[str]:
    raw = zlib.decompress(section_bytes, -15) if compressed else section_bytes
    pos = 0
    n = len(raw)
    paragraphs: List[str] = []
    # HWPTAG_PARA_TEXT = 67
    while pos + 4 <= n:
        header = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        tag_id = header & 0x3FF
        size = (header >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > n:
                break
            size = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
        rec = raw[pos : pos + size]
        pos += size
        if tag_id == 67:  # HWPTAG_PARA_TEXT
            chars = []
            i = 0
            while i + 1 < len(rec):
                code = struct.unpack_from("<H", rec, i)[0]
                i += 2
                # Extended control chars (16 bytes total = 8 uint16 including code)
                if code in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23):
                    i += 14
                elif code in (4, 5, 6, 7, 8, 9, 19, 20):
                    if code == 9:
                        chars.append("\t")
                    i += 14
                elif code in (10, 13):
                    chars.append("\n")
                elif code == 24:
                    chars.append("-")
                elif code == 30 or code == 31:
                    chars.append(" ")
                elif code >= 32:
                    chars.append(chr(code))
            txt = "".join(chars).strip()
            if txt:
                paragraphs.append(txt)
    return paragraphs


def extract_hwp_text(data: bytes) -> Dict[str, object]:
    """HWP 5.0 또는 HWPX 바이트에서 전체 문단 텍스트 및 미리보기 텍스트 추출."""
    # Check HWPX (ZIP)
    if data[:2] == b"PK":
        paragraphs: List[str] = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in sorted(zf.namelist()):
                if name.startswith("Contents/section") and name.endswith(".xml"):
                    root = ET.fromstring(zf.read(name))
                    for elem in root.iter():
                        if elem.tag.endswith("}t") and elem.text:
                            t = elem.text.strip()
                            if t:
                                paragraphs.append(t)
        return {"format": "hwpx", "paragraphs": paragraphs, "prv_text": "\n".join(paragraphs)}

    ole = SimpleOLE2(data)
    fh = ole.read_stream("FileHeader")
    props = struct.unpack_from("<I", fh, 36)[0] if len(fh) >= 40 else 1
    compressed = bool(props & 1)
    prv_text = ""
    if "PrvText" in ole.entries:
        prv_text = ole.read_stream("PrvText").decode("utf-16le", errors="ignore").strip()

    paragraphs = []
    sec_names = sorted(s for s in ole.list_streams() if s.startswith("BodyText/Section"))
    for sname in sec_names:
        paragraphs.extend(_extract_hwp5_section_paragraphs(ole.read_stream(sname), compressed))

    return {
        "format": "hwp5",
        "compressed": compressed,
        "streams": ole.list_streams(),
        "prv_text": prv_text,
        "paragraphs": paragraphs,
    }


def extract_hwp5_tables(data: bytes) -> List[Dict[str, object]]:
    """HWP 5.0 바이너리에서 표(HWPTAG_TABLE)의 행·열·병합(colspan/rowspan)·셀 텍스트를 정확히 추출."""
    ole = SimpleOLE2(data)
    fh = ole.read_stream("FileHeader")
    props = struct.unpack_from("<I", fh, 36)[0] if len(fh) >= 40 else 1
    compressed = bool(props & 1)

    tables: List[Dict[str, object]] = []
    sec_names = sorted(s for s in ole.list_streams() if s.startswith("BodyText/Section"))
    for sname in sec_names:
        sec_bytes = ole.read_stream(sname)
        raw = zlib.decompress(sec_bytes, -15) if compressed else sec_bytes
        pos, n = 0, len(raw)
        cur_table = None
        cur_cell = None
        while pos + 4 <= n:
            hdr = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
            tag = hdr & 0x3FF
            size = (hdr >> 20) & 0xFFF
            if size == 0xFFF:
                if pos + 4 > n:
                    break
                size = struct.unpack_from("<I", raw, pos)[0]
                pos += 4
            rec = raw[pos : pos + size]
            pos += size
            if tag == 77 and len(rec) >= 8:  # HWPTAG_TABLE
                rows = struct.unpack_from("<H", rec, 4)[0]
                cols = struct.unpack_from("<H", rec, 6)[0]
                cur_table = {"rows": rows, "cols": cols, "cells": []}
                tables.append(cur_table)
                cur_cell = None
            elif tag == 72 and cur_table is not None and len(rec) >= 16:  # HWPTAG_LIST_HEADER
                col = struct.unpack_from("<H", rec, 8)[0]
                row = struct.unpack_from("<H", rec, 10)[0]
                colspan = struct.unpack_from("<H", rec, 12)[0]
                rowspan = struct.unpack_from("<H", rec, 14)[0]
                if col < cur_table["cols"] and row < cur_table["rows"]:
                    cur_cell = {"row": row, "col": col, "colspan": colspan, "rowspan": rowspan, "texts": []}
                    cur_table["cells"].append(cur_cell)
            elif tag == 67 and cur_cell is not None:  # HWPTAG_PARA_TEXT
                chars = []
                i = 0
                while i + 1 < len(rec):
                    c = struct.unpack_from("<H", rec, i)[0]
                    i += 2
                    if c in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23):
                        i += 14
                    elif c in (10, 13):
                        chars.append(" ")
                    elif c == 24:
                        chars.append("-")
                    elif c in (30, 31):
                        chars.append(" ")
                    elif c >= 32:
                        chars.append(chr(c))
                txt = "".join(chars).strip()
                if txt:
                    cur_cell["texts"].append(txt)
    return tables


YOUTH_PASTOR_DEFAULT_NAMES = ["윤현호", "이우성", "김정훈", "임예제", "박종일", "이보슬", "조인환"]


def parse_suwonseong_sermon_hwp(
    data: bytes,
    filename: str = "",
    year: Optional[int] = None,
    youth_names: Optional[List[str]] = None,
) -> Dict[str, object]:
    """수원성교회 분기별 '교역자 설교 담당배치표(.hwp)' 구조화 파서.
    주간 4행 블록(일자 / 설교 / 방송 / 예배) + 우측 설교/방송/대기 집계표 + 특새·월삭·복)·노) 자동 추출."""
    tables = extract_hwp5_tables(data)
    if not tables:
        raise ValueError("HWP 파일에서 설교 배치표를 찾을 수 없습니다.")
    tbl = max(tables, key=lambda t: t["rows"] * t["cols"])
    grid: Dict[Tuple[int, int], Tuple[str, int, int]] = {}
    for c in tbl["cells"]:
        grid[(c["row"], c["col"])] = (" ".join(c["texts"]).strip(), c["colspan"], c["rowspan"])

    # Determine year from filename or table text (e.g. '27년' -> 2027)
    title_text = grid.get((0, 0), ("", 1, 1))[0]
    if not year:
        m_y4 = re.search(r"(20\d{2})\s*년", filename + " " + title_text)
        m_y2 = re.search(r"(\d{2})\s*년", filename + " " + title_text)
        if m_y4:
            year = int(m_y4.group(1))
        elif m_y2:
            year = 2000 + int(m_y2.group(1))
        else:
            year = 2027

    # Determine starting month from title e.g. '(1-3월)' -> 1
    m_sm = re.search(r"\((\d{1,2})\s*[-~]\s*(\d{1,2})월\)", title_text + " " + filename)
    cur_month = int(m_sm.group(1)) if m_sm else 1
    cur_year = year
    youth_set = set(youth_names or YOUTH_PASTOR_DEFAULT_NAMES)

    # Parse right-hand summary table (cols 7 & 8) for count verification
    hwp_summary_counts: Dict[str, Dict[str, int]] = {}
    notes_right: List[str] = []
    for r in range(2, tbl["rows"]):
        c7 = grid.get((r, 7), ("", 1, 1))[0].strip()
        c8 = grid.get((r, 8), ("", 1, 1))[0].strip()
        if c7 and c8 and re.match(r"^\d+/\d+/\d+$", c8):
            s_c, b_c, w_c = [int(x) for x in c8.split("/")]
            hwp_summary_counts[c7] = {"sermon": s_c, "broadcast": b_c, "standby": w_c}
        elif c7 and not c8:
            notes_right.append(c7)

    entries: List[Dict[str, object]] = []
    parsed_counts: Dict[str, Dict[str, int]] = {}

    def bump(name: str, field: str):
        if not name:
            return
        rec = parsed_counts.setdefault(name, {"sermon": 0, "broadcast": 0, "standby": 0, "midweek": 0, "homeless": 0})
        rec[field] += 1

    def clean_name(s: str) -> str:
        return re.sub(r"\s+", "", s.strip())

    # Scan weekly 4-row blocks starting where col 0 == '일자'
    r = 0
    prev_day = 0
    while r < tbl["rows"]:
        label0 = grid.get((r, 0), ("", 1, 1))[0]
        if label0 != "일자":
            r += 1
            continue

        # Parse 6 date cells (col 1=Mon .. col 6=Sat)
        dates_by_col: Dict[int, str] = {}
        for col in range(1, 7):
            raw_d = grid.get((r, col), ("", 1, 1))[0].strip()
            if not raw_d:
                continue
            if "/" in raw_d:
                pm, pd = [int(x) for x in re.findall(r"\d+", raw_d)[:2]]
                if pm < cur_month:
                    cur_year += 1
                cur_month = pm
                day_num = pd
            else:
                nums = re.findall(r"\d+", raw_d)
                if not nums:
                    continue
                day_num = int(nums[0])
                if prev_day and day_num < prev_day - 15:
                    cur_month += 1
                    if cur_month > 12:
                        cur_month = 1
                        cur_year += 1
            prev_day = day_num
            dates_by_col[col] = f"{cur_year:04d}-{cur_month:02d}-{day_num:02d}"

        sermon_row = r + 1
        bcast_row = r + 2
        worship_row = r + 3

        # 1) Check merged multi-day special events in sermon_row or bcast_row
        special_week_label = ""
        for sr_check in (sermon_row, bcast_row):
            if sr_check < tbl["rows"]:
                for col in range(1, 7):
                    if (sr_check, col) in grid:
                        txt, cspan, _ = grid[(sr_check, col)]
                        if cspan >= 2 and txt:
                            end_col = min(6, col + cspan - 1)
                            s_date = dates_by_col.get(col)
                            e_date = dates_by_col.get(end_col) or s_date
                            if s_date:
                                is_special_dawn = "새벽" in txt
                                special_week_label = txt if is_special_dawn else special_week_label
                                # Check if broadcast note for special week is in col 7 (e.g., 고난주간 특새 방송: 이우성 김정훈)
                                extra_bcast = ""
                                if sr_check == bcast_row and "새벽" in txt:
                                    c7_txt = grid.get((bcast_row, 7), ("", 1, 1))[0]
                                    if c7_txt:
                                        extra_bcast = c7_txt
                                entries.append({
                                    "date": s_date,
                                    "end_date": e_date,
                                    "kind": "특별새벽기도회" if is_special_dawn else "교역자행사",
                                    "title": txt,
                                    "start_time": "05:00" if is_special_dawn else None,
                                    "preacher": "",
                                    "standby": "",
                                    "broadcast": extra_bcast,
                                    "is_youth_related": (not extra_bcast) or any(yn in extra_bcast for yn in youth_set) or is_special_dawn,
                                    "notes": f"방송 담당: {extra_bcast}" if extra_bcast else "",
                                })

        # 2) Daily Dawn Prayer (설교 + 대기 + 방송)
        for col in range(1, 7):
            d_str = dates_by_col.get(col)
            if not d_str:
                continue
            s_cell = grid.get((sermon_row, col))
            b_cell = grid.get((bcast_row, col))
            s_txt = s_cell[0].strip() if (s_cell and s_cell[1] == 1) else ""
            b_txt = b_cell[0].strip() if (b_cell and b_cell[1] == 1) else ""

            if s_txt or b_txt:
                if "월삭" in s_txt:
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": "월삭기도회",
                        "title": "월삭새벽기도회", "start_time": "05:00",
                        "preacher": "", "standby": "", "broadcast": clean_name(b_txt),
                        "is_youth_related": True, "notes": "",
                    })
                else:
                    # Parse '설교자(대기자)'
                    m_sb = re.match(r"^([가-힣]{2,4})\s*\(\s*([가-힣]{2,4})\s*\)$", s_txt)
                    if m_sb:
                        preacher = clean_name(m_sb.group(1))
                        standby = clean_name(m_sb.group(2))
                    else:
                        preacher = clean_name(s_txt) if re.match(r"^[가-힣]{2,4}$", s_txt) else s_txt
                        standby = ""
                    bcast = clean_name(b_txt)
                    bump(preacher, "sermon")
                    bump(standby, "standby")
                    bump(bcast, "broadcast")
                    involved = {preacher, standby, bcast}
                    kind_lbl = "특별새벽기도회" if special_week_label else "새벽기도회"
                    title_lbl = f"{special_week_label} ({d_str[5:]})" if special_week_label else f"새벽기도회 ({d_str[5:]})"
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": kind_lbl,
                        "title": title_lbl, "start_time": "05:00",
                        "preacher": preacher, "standby": standby, "broadcast": bcast,
                        "is_youth_related": bool(involved & youth_set),
                        "notes": f"대기: {standby}" if standby else "",
                    })

            # 3) Midweek / Special Worship row (수=수요예배, 목=복), 금=금요집회, 토=노)노숙인봉사)
            w_cell = grid.get((worship_row, col))
            w_txt = w_cell[0].strip() if w_cell else ""
            if w_txt:
                if col == 3:  # 수요일 수요예배
                    p = clean_name(w_txt)
                    bump(p, "midweek")
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": "수요예배",
                        "title": f"수요예배 ({d_str[5:]})", "start_time": "19:30",
                        "preacher": p, "standby": "", "broadcast": "",
                        "is_youth_related": p in youth_set, "notes": "",
                    })
                elif col == 4 and w_txt.startswith("복)"):
                    p = clean_name(w_txt[2:])
                    bump(p, "midweek")
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": "목요예배",
                        "title": f"복) 예배 ({d_str[5:]})", "start_time": None,
                        "preacher": p, "standby": "", "broadcast": "",
                        "is_youth_related": p in youth_set, "notes": "원문: " + w_txt,
                    })
                elif col == 5:  # 금요일 집회
                    m_fri = re.match(r"^([^\(]+)\(([^\)]+)\)$", w_txt)
                    fri_title = m_fri.group(1).strip() if m_fri else w_txt
                    fri_preacher = clean_name(m_fri.group(2)) if m_fri else ""
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": "특별예배",
                        "title": fri_title, "start_time": None,
                        "preacher": fri_preacher, "standby": "", "broadcast": "",
                        "is_youth_related": (fri_preacher in youth_set) or ("말씀과 성찬" in fri_title),
                        "notes": "원문: " + w_txt,
                    })
                elif col == 6 and w_txt.startswith("노)"):
                    p = clean_name(w_txt[2:])
                    bump(p, "homeless")
                    entries.append({
                        "date": d_str, "end_date": d_str, "kind": "기타",
                        "title": f"노숙인봉사 ({d_str[5:]})", "start_time": None,
                        "preacher": p, "standby": "", "broadcast": "",
                        "is_youth_related": p in youth_set,
                        "notes": "★노숙인봉사는 토요일 설교자가 담당",
                    })
        r += 4

    # Build Youth Pastor Summary (7 pastors) & automatic HWP summary discrepancy detection!
    youth_summary = []
    discrepancies = []
    for yname in (youth_names or YOUTH_PASTOR_DEFAULT_NAMES):
        y_items = [e for e in entries if yname in (e["preacher"], e["standby"], e["broadcast"]) or (e.get("broadcast") and yname in e["broadcast"])]
        decl = hwp_summary_counts.get(yname)
        act = parsed_counts.get(yname, {"sermon": 0, "broadcast": 0, "standby": 0, "midweek": 0, "homeless": 0})
        if decl:
            diffs = []
            if decl["sermon"] != act["sermon"]:
                diffs.append(f"설교(표기 {decl['sermon']}회 vs 실제 {act['sermon']}회)")
            if decl["broadcast"] != act["broadcast"]:
                diffs.append(f"방송(표기 {decl['broadcast']}회 vs 실제 {act['broadcast']}회)")
            if decl["standby"] != act["standby"]:
                diffs.append(f"대기(표기 {decl['standby']}회 vs 실제 {act['standby']}회)")
            if diffs:
                discrepancies.append({
                    "name": yname,
                    "declared": decl,
                    "actual": act,
                    "message": f"{yname} 목사: HWP 우측 합계표와 실제 배치 불일치 — {', '.join(diffs)}",
                })
        youth_summary.append({
            "name": yname,
            "hwp_declared": decl,
            "parsed": act,
            "total_duties": len(y_items),
            "items": y_items,
        })

    return {
        "title": title_text or filename,
        "year": year,
        "total_entries": len(entries),
        "youth_entries_count": sum(1 for e in entries if e["is_youth_related"]),
        "entries": entries,
        "youth_summary": youth_summary,
        "discrepancies": discrepancies,
        "hwp_summary_counts": hwp_summary_counts,
        "notes_right": notes_right,
    }


def import_hwp_sermon_entries(
    conn,
    actor: Dict[str, object],
    entries: List[Dict[str, object]],
    only_youth: bool = True,
    source_filename: str = "sermon_schedule.hwp",
) -> Dict[str, object]:
    """파싱된 HWP 설교 배치표 항목을 단일 원본(events + worship_services + sermons + ministry_assignments)에 멱등(중복방지) 반영."""
    from app.config import now_iso
    from app.db import dicts_from_rows, event_bus, log_audit
    from app.services.calendar_service import create_event

    users = dicts_from_rows(conn.execute("SELECT id, name, title, department_id FROM users WHERE is_active = 1").fetchall())
    umap = {u["name"]: u for u in users}
    mtypes = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM ministry_types").fetchall()}
    # Ensure '대기 설교' role exists
    conn.execute("INSERT OR IGNORE INTO worship_roles(name, category, is_rotatable, sort_order) VALUES ('대기 설교', '말씀', 1, 25)")
    wroles = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM worship_roles").fetchall()}
    youth_dept = conn.execute("SELECT id FROM departments WHERE code = 'YOUTH'").fetchone()
    default_dept_id = youth_dept["id"] if youth_dept else actor.get("department_id")

    now = now_iso()
    created_cnt = 0
    updated_cnt = 0
    skipped_cnt = 0

    for item in entries:
        if only_youth and not item.get("is_youth_related"):
            skipped_cnt += 1
            continue

        d_str = str(item["date"])
        end_str = str(item.get("end_date") or d_str)
        kind = str(item.get("kind") or "새벽기도회")
        title = str(item.get("title") or kind)
        preacher_name = str(item.get("preacher") or "").strip()
        standby_name = str(item.get("standby") or "").strip()
        bcast_name = str(item.get("broadcast") or "").strip()

        slug = re.sub(r"[^0-9A-Za-z가-힣]+", "", kind)[:12] or "EVT"
        ev_code = f"HWP-{d_str.replace('-', '')}-{slug}"
        if item.get("end_date") and item["end_date"] != d_str:
            ev_code += f"-{end_str.replace('-', '')[-4:]}"

        preacher_u = umap.get(preacher_name)
        bcast_u = umap.get(bcast_name)
        standby_u = umap.get(standby_name)
        lead_u = preacher_u or bcast_u or standby_u

        mtype_name = kind if kind in mtypes else ("교역자회의" if "수련회" in title else "기타")
        is_worship = mtype_name in ("새벽기도회", "특별새벽기도회", "월삭기도회", "수요예배", "목요예배", "특별예배", "주일예배")

        notes_parts = []
        if preacher_name and not preacher_u:
            notes_parts.append(f"설교: {preacher_name}")
        if standby_name:
            notes_parts.append(f"대기: {standby_name}")
        if bcast_name:
            notes_parts.append(f"방송: {bcast_name}")
        if item.get("notes") and str(item["notes"]) not in " / ".join(notes_parts):
            notes_parts.append(str(item["notes"]))
        prep_notes = " · ".join(notes_parts)

        existing = conn.execute("SELECT id FROM events WHERE event_code = ?", (ev_code,)).fetchone()
        if existing:
            ev_id = existing["id"]
            conn.execute(
                "UPDATE events SET title=?, end_date=?, start_time=?, lead_user_id=?, preparation_notes=?, updated_by=?, updated_at=? WHERE id=?",
                (title, end_str, item.get("start_time"), lead_u["id"] if lead_u else None, prep_notes, actor["id"], now, ev_id),
            )
            updated_cnt += 1
        else:
            res = create_event(
                conn,
                actor,
                {
                    "event_code": ev_code,
                    "title": title,
                    "ministry_type_name": mtype_name,
                    "department_id": (lead_u["department_id"] if lead_u else default_dept_id),
                    "start_date": d_str,
                    "end_date": end_str,
                    "start_time": item.get("start_time"),
                    "is_all_day": 1 if (not item.get("start_time") and end_str != d_str) else 0,
                    "location": "본당" if "새벽" in mtype_name or mtype_name == "수요예배" else "",
                    "location_confirmed": 1 if ("새벽" in mtype_name or mtype_name == "수요예배") else 0,
                    "lead_user_id": lead_u["id"] if lead_u else None,
                    "preacher_id": preacher_u["id"] if preacher_u else None,
                    "broadcast_id": bcast_u["id"] if bcast_u else None,
                    "status": "확정",
                    "preparation_notes": prep_notes,
                    "source_type": "hwp_import",
                    "is_worship": is_worship,
                    "service_type": mtype_name,
                    "reason": f"HWP 설교표 업로드 반영 ({source_filename})",
                },
                source="hwp_import",
            )
            ev_id = res["event"]["id"]
            created_cnt += 1

        # Sync worship assignments (including external parish pastor names & standby role!)
        ws = conn.execute("SELECT id FROM worship_services WHERE event_id = ?", (ev_id,)).fetchone()
        if ws:
            ws_id = ws["id"]
            if preacher_name and wroles.get("설교"):
                conn.execute(
                    """
                    INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, external_assignee_name, status, notes, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, '확정', 'HWP 설교표', ?, ?)
                    ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                        assignee_id=excluded.assignee_id, external_assignee_name=excluded.external_assignee_name, updated_by=excluded.updated_by, updated_at=excluded.updated_at
                    """,
                    (ws_id, wroles["설교"], preacher_u["id"] if preacher_u else None, "" if preacher_u else preacher_name, actor["id"], now),
                )
            if bcast_name and wroles.get("방송"):
                conn.execute(
                    """
                    INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, external_assignee_name, status, notes, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, '확정', 'HWP 설교표', ?, ?)
                    ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                        assignee_id=excluded.assignee_id, external_assignee_name=excluded.external_assignee_name, updated_by=excluded.updated_by, updated_at=excluded.updated_at
                    """,
                    (ws_id, wroles["방송"], bcast_u["id"] if bcast_u else None, "" if bcast_u else bcast_name, actor["id"], now),
                )
            if standby_name and wroles.get("대기 설교"):
                conn.execute(
                    """
                    INSERT INTO ministry_assignments(worship_service_id, worship_role_id, assignee_id, external_assignee_name, status, notes, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, '확정', 'HWP 설교표 대기', ?, ?)
                    ON CONFLICT(worship_service_id, worship_role_id) DO UPDATE SET
                        assignee_id=excluded.assignee_id, external_assignee_name=excluded.external_assignee_name, updated_by=excluded.updated_by, updated_at=excluded.updated_at
                    """,
                    (ws_id, wroles["대기 설교"], standby_u["id"] if standby_u else None, "" if standby_u else standby_name, actor["id"], now),
                )

    log_audit(conn, "hwp_import", source_filename, "import", actor["id"], None, {"created": created_cnt, "updated": updated_cnt, "skipped": skipped_cnt, "only_youth": only_youth}, f"HWP 설교표 반영: {source_filename}", "hwp_import")
    event_bus.publish("sermon_updated", {"source": "hwp_import", "created": created_cnt, "updated": updated_cnt})
    return {"created": created_cnt, "updated": updated_cnt, "skipped": skipped_cnt}


