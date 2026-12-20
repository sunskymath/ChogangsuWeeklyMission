"""HWP 5.x 복사본에서 문단·수식 원문·그림을 읽어 JSON 문서 모델로 꺼낸다.

- 원본은 건드리지 않는다. 이 스크립트에는 반드시 '복사본' 경로를 넘긴다.
- 수식은 한글 수식 스크립트 원문을 그대로 보존한다(변환하지 않음).
- 읽지 못한 개체(그리기 개체·OLE·차트 등)는 버리지 않고 unsupported 런·draws 목록으로 남긴다.

사용: python hwp_extract.py <복사본.hwp> <출력폴더>
"""
import json
import os
import sys
import zlib

import olefile

# ---- 레코드 태그 (HWP 5.0 공개 문서 기준) ----
TAG_BIN_DATA = 18
TAG_PARA_HEADER = 66
TAG_PARA_TEXT = 67
TAG_CTRL_HEADER = 71
TAG_LIST_HEADER = 72
TAG_SHAPE_COMPONENT = 76
TAG_TABLE = 77
TAG_SC_LINE = 78
TAG_SC_RECT = 79
TAG_SC_ELLIPSE = 80
TAG_SC_ARC = 81
TAG_SC_POLYGON = 82
TAG_SC_CURVE = 83
TAG_SC_OLE = 84
TAG_SC_PICTURE = 85
TAG_SC_CONTAINER = 86
TAG_EQEDIT = 88
TAG_SC_TEXTART = 90
TAG_CHART_DATA = 95

DRAW_TAGS = {
    TAG_SC_LINE: "선",
    TAG_SC_RECT: "사각형",
    TAG_SC_ELLIPSE: "타원",
    TAG_SC_ARC: "호",
    TAG_SC_POLYGON: "다각형",
    TAG_SC_CURVE: "곡선",
    TAG_SC_OLE: "OLE 개체",
    TAG_SC_TEXTART: "글맵시",
    TAG_CHART_DATA: "차트",
}

# PARA_TEXT 안의 제어 문자 분류
CHAR_CTRLS = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}
INLINE_CTRLS = {4, 5, 6, 7, 8, 9, 19, 20}
EXT_CTRLS = {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}


class Node:
    __slots__ = ("tag", "level", "data", "children")

    def __init__(self, tag, level, data):
        self.tag, self.level, self.data, self.children = tag, level, data, []


def read_records(buf):
    out, i = [], 0
    while i + 4 <= len(buf):
        h = int.from_bytes(buf[i:i + 4], "little")
        i += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            size = int.from_bytes(buf[i:i + 4], "little")
            i += 4
        out.append(Node(tag, level, buf[i:i + size]))
        i += size
    return out


def build_tree(recs):
    root = Node(-1, -1, b"")
    stack = [root]
    for r in recs:
        while stack[-1].level >= r.level:
            stack.pop()
        stack[-1].children.append(r)
        stack.append(r)
    return root.children


def ctrl_id(data):
    v = int.from_bytes(data[0:4], "little")
    return v.to_bytes(4, "big").decode("latin-1")


def read_wstr(data, off):
    n = int.from_bytes(data[off:off + 2], "little")
    s = data[off + 2: off + 2 + 2 * n].decode("utf-16-le", errors="replace")
    return s, off + 2 + 2 * n


def maybe_inflate(raw):
    try:
        return zlib.decompress(raw, -15)
    except zlib.error:
        return raw


class Extractor:
    def __init__(self, path, outdir):
        self.ole = olefile.OleFileIO(path)
        self.outdir = outdir
        hdr = self.ole.openstream("FileHeader").read()
        if not hdr.startswith(b"HWP Document File"):
            raise SystemExit("HWP 5.x 문서가 아닙니다.")
        prop = int.from_bytes(hdr[36:40], "little")
        self.compressed = bool(prop & 1)
        if prop & 2:
            raise SystemExit("암호가 걸린 문서는 읽을 수 없습니다.")
        if prop & 4:
            raise SystemExit("배포용 문서는 읽을 수 없습니다.")
        ver = hdr[32:36]
        self.version = f"{ver[3]}.{ver[2]}.{ver[1]}.{ver[0]}"
        self.excluded_ctrls = {}  # 머리말 등 문항이 아닌 개체 개수
        self.bin_items = []  # BinItemID(1부터) -> 정보
        self.images = {}  # bin id -> 저장된 파일 이름
        self._read_docinfo()

    def stream(self, name):
        raw = self.ole.openstream(name).read()
        return zlib.decompress(raw, -15) if self.compressed else raw

    def _read_docinfo(self):
        for r in read_records(self.stream("DocInfo")):
            if r.tag != TAG_BIN_DATA:
                continue
            prop = int.from_bytes(r.data[0:2], "little")
            typ = prop & 0xF
            item = {"type": typ}
            if typ in (1, 2):
                item["id"] = int.from_bytes(r.data[2:4], "little")
                if typ == 1:
                    item["ext"], _ = read_wstr(r.data, 4)
            self.bin_items.append(item)

    def save_image(self, item_id):
        if item_id in self.images:
            return self.images[item_id]
        if not (1 <= item_id <= len(self.bin_items)):
            return None
        item = self.bin_items[item_id - 1]
        if item.get("type") != 1:
            return None
        name = f"BIN{item['id']:04X}.{item['ext']}"
        sname = "BinData/" + name
        if not self.ole.exists(sname):
            return None
        data = maybe_inflate(self.ole.openstream(sname).read())
        os.makedirs(os.path.join(self.outdir, "images"), exist_ok=True)
        fname = name.lower()
        with open(os.path.join(self.outdir, "images", fname), "wb") as f:
            f.write(data)
        self.images[item_id] = fname
        return fname

    # ---- 문단 ----
    def para(self, node, where):
        """문단 노드 -> {'runs': [...], 'brk': int}"""
        head = node.data
        brk = head[11] if len(head) > 11 else 0
        text_node = next((c for c in node.children if c.tag == TAG_PARA_TEXT), None)
        ctrls = [c for c in node.children if c.tag == TAG_CTRL_HEADER]
        runs = []
        buf = []

        def flush():
            if buf:
                runs.append({"t": "text", "v": "".join(buf)})
                buf.clear()

        ci = 0
        if text_node is not None:
            d = text_node.data
            i = 0
            while i + 1 < len(d):
                ch = int.from_bytes(d[i:i + 2], "little")
                if ch >= 32:
                    buf.append(chr(ch))
                    i += 2
                    continue
                if ch in CHAR_CTRLS:
                    if ch == 10:
                        buf.append("\n")
                    elif ch == 30:
                        buf.append("-")
                    elif ch == 31:
                        buf.append(" ")
                    elif ch == 24:
                        buf.append("-")
                    i += 2
                    continue
                if ch in INLINE_CTRLS:
                    if ch == 9:
                        buf.append("\t")
                    i += 16
                    continue
                # 확장 제어 문자: CTRL_HEADER 와 순서대로 짝지음
                i += 16
                if ci < len(ctrls):
                    flush()
                    runs.extend(self.ctrl(ctrls[ci], where))
                    ci += 1
        flush()
        # 텍스트에 짝이 없는 남은 제어(드물다)
        for c in ctrls[ci:]:
            runs.extend(self.ctrl(c, where))
        return {"brk": brk, "runs": runs}

    def paras_of(self, nodes, where):
        return [self.para(n, where) for n in nodes if n.tag == TAG_PARA_HEADER]

    # ---- 제어 ----
    def ctrl(self, node, where):
        cid = ctrl_id(node.data)
        if cid == "eqed":
            eq = next((c for c in node.children if c.tag == TAG_EQEDIT), None)
            if eq is None:
                return [{"t": "unsupported", "v": "수식 개체(내용 없음)"}]
            script, _ = read_wstr(eq.data, 4)
            return [{"t": "eq", "v": script}]
        if cid == "tbl ":
            return [self.table(node, where)]
        if cid == "gso ":
            return [self.gso(node, where)]
        if cid in ("secd", "cold", "pgnp", "pghd", "pgct", "nwno", "bokm", "tcmt"):
            return []  # 쪽·구역 설정(내용 아님)
        if cid in ("head", "foot"):
            self.excluded_ctrls[cid] = self.excluded_ctrls.get(cid, 0) + 1
            return []  # 머리말/꼬리말은 문항 본문이 아님 (보고서에 개수만 남김)
        if cid in ("fn  ", "en  "):
            d = node.data
            paras = []
            for c in node.children:  # LIST_HEADER 아래 문단들
                if c.tag == TAG_PARA_HEADER:
                    paras.append(self.para(c, where + " 미주"))
            return [{
                "t": "note",
                "kind": "endnote" if cid == "en  " else "footnote",
                "num": int.from_bytes(d[4:8], "little"),
                "prefix": chr(int.from_bytes(d[8:10], "little") or 0x20).strip(),
                "suffix": chr(int.from_bytes(d[10:12], "little") or 0x20).strip(),
                "paras": paras,
            }]
        if cid == "atno":
            return [{"t": "autonum"}]
        if cid.startswith("%"):
            return []  # 필드 시작(누름틀 등): 안의 글자는 본문에 그대로 있음
        return [{"t": "unsupported", "v": f"읽지 못한 개체 '{cid.strip()}'"}]

    def table(self, node, where):
        cells, cur = [], None
        for c in node.children:
            if c.tag == TAG_LIST_HEADER:
                d = c.data
                col = int.from_bytes(d[8:10], "little")
                row = int.from_bytes(d[10:12], "little")
                cs = int.from_bytes(d[12:14], "little")
                rs = int.from_bytes(d[14:16], "little")
                cur = {"row": row, "col": col, "cs": cs, "rs": rs, "paras": []}
                cells.append(cur)
            elif c.tag == TAG_PARA_HEADER and cur is not None:
                cur["paras"].append(self.para(c, where + " 표"))
        return {"t": "table", "cells": cells}

    def gso(self, node, where):
        pics, texts, draws, missing = [], [], [], []
        d = node.data
        w_mm = int.from_bytes(d[16:20], "little") / 7200 * 25.4
        h_mm = int.from_bytes(d[20:24], "little") / 7200 * 25.4

        def walk(n):
            for c in n.children:
                if c.tag == TAG_SC_PICTURE:
                    bid = int.from_bytes(c.data[71:73], "little")
                    f = self.save_image(bid)
                    if f:
                        pics.append(f)
                    else:
                        missing.append(f"그림 데이터 {bid}번을 찾지 못함")
                elif c.tag in DRAW_TAGS:
                    draws.append(DRAW_TAGS[c.tag])
                elif c.tag == TAG_PARA_HEADER:
                    texts.append(self.para(c, where + " 글상자"))
                    continue  # 문단 안 개체는 para()가 이미 읽음
                walk(c)

        walk(node)
        return {"t": "figure", "images": pics, "texts": texts, "draws": draws,
                "missing": missing, "w_mm": round(w_mm, 1), "h_mm": round(h_mm, 1)}

    def run(self):
        sections = []
        k = 0
        while self.ole.exists(f"BodyText/Section{k}"):
            tree = build_tree(read_records(self.stream(f"BodyText/Section{k}")))
            paras = []
            for idx, n in enumerate(tree):
                if n.tag == TAG_PARA_HEADER:
                    paras.append(self.para(n, f"구역{k} 문단{idx + 1}"))
            sections.append(paras)
            k += 1
        return {
            "version": self.version,
            "sections": sections,
            "excluded_ctrls": self.excluded_ctrls,
            "images": sorted(self.images.values()),
        }


def extract(src, outdir):
    os.makedirs(outdir, exist_ok=True)
    return Extractor(src, outdir).run()


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    src, outdir = sys.argv[1], sys.argv[2]
    doc = extract(src, outdir)
    with open(os.path.join(outdir, "doc.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    n = sum(len(s) for s in doc["sections"])
    print(f"HWP {doc['version']} / 문단 {n}개 / 그림 {len(doc['images'])}개")


if __name__ == "__main__":
    main()
