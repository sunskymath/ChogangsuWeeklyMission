"""한글(HWP) 문서 하나 -> 문항 후보 검토 + 한 문제 한 장면 수업 화면(HTML 한 파일).

사용:
    python make_lesson.py <원본.hwp> [--pattern auto|endnote|dot|paren|circled]
    python make_lesson.py <원본.hwp> --public index.html --title "보일 제목" [--only 1,2,5]
        (검토를 마친 뒤) 검토 화면 없이 수업 화면만 열리는 공개용 파일을 하나 더 만든다.

하는 일
 1. 원본의 SHA-256·크기·수정 시각을 기록하고 work/ 에 복사본을 만든다(원본은 읽기만 함).
 2. 복사본에서 문단·수식 원문·그림을 꺼낸다(hwp_extract.py).
 3. 문항 번호(미주 번호 또는 글자 1. / 1) / ①)로 문항 후보를 나누고 번호 순서를 검사한다.
 4. output/<이름>_한문제한장면.html 을 만든다. 이 파일에서 선생님이 후보를 확인한 뒤
    확인한 문항만 수업 화면으로 넘긴다(인터넷 없이 열림, 파일을 어디에도 보내지 않음).
 5. 작업 뒤 원본 해시를 다시 재서 그대로인지 확인한다.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys

from hwp_extract import extract

HERE = os.path.dirname(os.path.abspath(__file__))

CIRCLED = {}
for base, n in ((0x2460, 20), (0x2780, 10), (0x2776, 10), (0x278A, 10)):
    for k in range(n):
        CIRCLED[chr(base + k)] = k + 1

PATTERNS = {
    "dot": (re.compile(r"^\s*(\d{1,3})\.(?!\d)"), "1. 2. 3."),
    "paren": (re.compile(r"^\s*(\d{1,3})\)"), "1) 2) 3)"),
    "circled": (re.compile(r"^\s*([" + "".join(CIRCLED) + r"])"), "① ② ③"),
}

MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "bmp": "image/bmp"}
BIG_FIG_MM = (45.0, 40.0)  # 원본에서 너비 45mm 이상 또는 높이 40mm 이상이면 '큰 그림' -> 확대 화면 추가
ANSWER_BANNER = re.compile(r"정답\s*[및과]\s*해설|빠른\s*정답")


def file_fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    st = os.stat(path)
    return {"sha256": h.hexdigest(), "size": st.st_size, "mtime": st.st_mtime}


def plain(runs):
    return "".join(r.get("v", "") for r in runs if r["t"] == "text")


def lead_text(runs):
    out = []
    for r in runs:
        if r["t"] == "text":
            out.append(r["v"])
        elif r["t"] in ("note", "autonum"):
            continue
        else:
            break
    return "".join(out)


def all_text(p):
    """문단 + 그림 글상자 안의 글자 전체 (정답·해설 머리 찾기용)."""
    s = []
    for r in p["runs"]:
        if r["t"] == "text":
            s.append(r["v"])
        elif r["t"] == "figure":
            for tp in r["texts"]:
                s.append(all_text(tp))
    return "".join(s)


def find_starts(paras, kind):
    """kind 패턴으로 문항 시작 문단 목록 [(문단 index, 번호, 표시)]"""
    starts = []
    for i, p in enumerate(paras):
        if kind == "endnote":
            for r in p["runs"]:
                if r["t"] == "note" and r["kind"] == "endnote":
                    starts.append((i, r["num"], f"{r['prefix']}{r['num']}{r['suffix']}"))
                    break
        else:
            m = PATTERNS[kind][0].match(lead_text(p["runs"]))
            if m:
                g = m.group(1)
                num = CIRCLED[g] if kind == "circled" else int(g)
                starts.append((i, num, m.group(0).strip()))
    return starts


def load_template():
    """template.html 에 KaTeX(수식 조판)와 글꼴을 통째로 넣어 돌려준다 -> 인터넷 없이 열리는 한 파일."""
    def read(*p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def face(m):
        n = re.search(r"fonts/(KaTeX_[\w-]+\.woff2)", m.group(0)).group(1)
        path = os.path.join(HERE, "vendor", "katex", "fonts", n)
        if not os.path.exists(path):   # 쓰지 않는 글꼴(필기체 등)은 넣지 않는다
            return ""
        with open(path, "rb") as f:
            url = "data:font/woff2;base64," + base64.b64encode(f.read()).decode()
        return re.sub(r"src:[^;}]+", lambda _: f'src:url({url}) format("woff2")', m.group(0))

    css = re.sub(r"@font-face\{[^}]*\}", face, read("vendor", "katex", "katex.min.css"))
    js = read("vendor", "katex", "katex.min.js")
    assert "</script" not in js and "<!--" not in js and "url(fonts/" not in css
    tpl = read("template.html")
    for mark, body in (("/*__KATEX_CSS__*/", css), ("/*__KATEX_JS__*/", js)):
        assert tpl.count(mark) == 1
        tpl = tpl.replace(mark, body)
    assert tpl.count("__HWP_DATA__") == 1
    return tpl


def is_blank(p):
    return not any(r["t"] not in ("text", "note") or (r["t"] == "text" and r["v"].strip()) for r in p["runs"])


def pull_back(paras, starts):
    """미주가 문항 첫 줄이 아니라 뒤쪽 질문 줄에 달린 경우, 문항의 실제 첫 문단을 찾는다.

    미주 문단 바로 위로 빈 문단 없이 이어진 글·표·그림은 이 문항의 앞부분(조건·지문)으로 본다.
    빈 문단이나 앞 문항의 보기(①…)를 만나면 멈춘다. 앞 문항의 미주 문단까지 이어져 있으면
    경계를 알 수 없으므로 옮기지 않는다. 반환: [(시작 문단, 미주 문단, 번호, 표시)]
    """
    out, prev = [], -1
    for i0, num, label in starts:
        j, sure = i0, True
        while j - 1 >= 0:
            k = j - 1
            if k == prev:
                sure = False
                break
            if is_blank(paras[k]) or PATTERNS["circled"][0].match(lead_text(paras[k]["runs"])):
                break
            if prev < 0:  # 첫 문항 앞의 글은 제목·안내문일 수 있어 옮기지 않는다
                sure = False
                break
            j = k
        out.append((j if sure else i0, i0, num, label))
        prev = i0
    return out


def number_check(qs):
    nums = [q["no"] for q in qs]
    dup = sorted({n for n in nums if nums.count(n) > 1})
    rev = []
    for a, b in zip(qs, qs[1:]):
        if b["no"] < a["no"]:
            rev.append({"prev": a["no"], "next": b["no"], "at": b["id"]})
    seen = set(nums)
    missing = [n for n in range(1, max(nums) + 1) if n not in seen] if nums else []
    for q in qs:
        q["numberIssues"] = []
        if q["no"] in dup:
            q["numberIssues"].append(f"{q['no']}번이 두 번 이상 나와요(겹친 번호)")
    for r in rev:
        q = next(q for q in qs if q["id"] == r["at"])
        q["numberIssues"].append(f"앞 문항이 {r['prev']}번인데 이 문항은 {r['next']}번이에요(거꾸로 된 번호)")
    for a, b in zip(qs, qs[1:]):
        gap = [n for n in range(a["no"] + 1, b["no"]) if n not in seen]
        if gap:
            b["numberIssues"].append(f"앞 문항 {a['no']}번 다음에 {', '.join(map(str, gap))}번이 없어요(빠진 번호)")
    if qs and qs[0]["no"] > 1:
        qs[0]["numberIssues"].append(f"1번~{qs[0]['no'] - 1}번이 없어요(빠진 번호)")
    return {"missing": missing, "duplicates": dup, "reversed": rev,
            "ok": not (missing or dup or rev), "sequence": nums}


class Builder:
    def __init__(self, doc, imgdir):
        self.doc = doc
        self.imgdir = imgdir
        self.images = {}
        self.unsupported = []
        self.excluded = []
        self.changes = {"빈 문단(풀이 공간) 생략": 0}

    def image(self, name):
        ext = name.rsplit(".", 1)[-1].lower()
        if ext not in MIME:
            return None, f"그림 형식 .{ext} 는 브라우저에서 보이지 않아 넣지 못함"
        if name not in self.images:
            with open(os.path.join(self.imgdir, name), "rb") as f:
                self.images[name] = f"data:{MIME[ext]};base64," + base64.b64encode(f.read()).decode()
        return name, None

    def figure_block(self, r, q):
        imgs, texts = [], []

        def take(fig):
            for name in fig["images"]:
                key, err = self.image(name)
                if key:
                    imgs.append(key)
                else:
                    self.bad(q, err)
            for m in fig.get("missing", []):
                self.bad(q, m)
            for tp in fig["texts"]:
                inner = [x for x in tp["runs"] if x["t"] in ("text", "eq", "unsupported")]
                for x in tp["runs"]:
                    if x["t"] == "figure":
                        take(x)
                    elif x["t"] == "table":
                        self.bad(q, "글상자 안의 표 — 옮기지 못함")
                if any(x["t"] != "text" or x["v"].strip() for x in inner):
                    texts.append(inner)
                for x in inner:
                    if x["t"] == "unsupported":
                        self.bad(q, x["v"])

        take(r)
        if r["draws"]:
            kinds = {}
            for d in r["draws"]:
                kinds[d] = kinds.get(d, 0) + 1
            desc = ", ".join(f"{k} {v}개" for k, v in kinds.items())
            self.bad(q, f"그리기 도형({desc}) — 선·도형 모양은 옮기지 못함" + (" (글·사진만 옮김)" if (imgs or texts) else ""))
        big = bool(imgs) and (r["w_mm"] >= BIG_FIG_MM[0] or r["h_mm"] >= BIG_FIG_MM[1])
        return {"type": "figure", "images": imgs, "texts": texts, "big": big,
                "w_mm": r["w_mm"], "h_mm": r["h_mm"], "draws": len(r["draws"])}

    def table_block(self, r, q):
        cells = []
        for c in r["cells"]:
            paras = []
            for p in c["paras"]:
                runs = [x for x in p["runs"] if x["t"] in ("text", "eq", "unsupported")]
                for x in p["runs"]:
                    if x["t"] in ("figure", "table"):
                        self.bad(q, "표 칸 안의 그림/표 — 옮기지 못함")
                    if x["t"] == "unsupported":
                        self.bad(q, x["v"])
                paras.append(runs)
            cells.append({"row": c["row"], "col": c["col"], "cs": max(1, c["cs"]), "rs": max(1, c["rs"]), "paras": paras})
        # 글이 든 칸이 행마다 하나뿐이고 나머지가 대부분 빈 칸인 표(<보기> 테두리 장식)는 빈 칸을 빼고 상자 하나로 보여 준다
        full = [c for c in cells if any(x["t"] != "text" or x["v"].strip() for p in c["paras"] for x in p)]
        if 1 <= len(full) <= 2 and len(full) * 2 < len(cells) and len({c["row"] for c in full}) == len(full) \
                and not any(x["t"] in ("figure", "table") for c in r["cells"] for p in c["paras"] for x in p["runs"]):
            key = "상자 테두리를 꾸미는 빈 칸 생략"
            self.changes[key] = self.changes.get(key, 0) + len(cells) - len(full)
            full = [{**c, "row": i, "col": 0, "cs": 1, "rs": 1} for i, c in enumerate(full)]
            return {"type": "table", "cells": full, "boxed": True}
        return {"type": "table", "cells": cells}

    def bad(self, q, what):
        self.unsupported.append({"qid": q["id"], "no": q["no"], "what": what})
        q["unsupported"].append(what)

    def para_blocks(self, p, q):
        blocks, cur = [], []

        def flush():
            if cur:
                blocks.append({"type": "para", "runs": list(cur)})
                cur.clear()

        for r in p["runs"]:
            t = r["t"]
            if t in ("text", "eq"):
                cur.append({"t": t, "v": r["v"]})
            elif t == "unsupported":
                cur.append({"t": "unsupported", "v": r["v"]})
                self.bad(q, r["v"])
            elif t == "autonum":
                cur.append({"t": "unsupported", "v": "자동 번호"})
                self.bad(q, "자동 번호 개체 — 어떤 숫자로 보이는지 알 수 없음")
            elif t == "note":
                continue  # 미주(정답·해설)는 수업 화면에 넣지 않음
            elif t == "figure":
                flush()
                blocks.append(self.figure_block(r, q))
            elif t == "table":
                flush()
                blocks.append(self.table_block(r, q))
        flush()
        if not blocks:
            blocks.append({"type": "para", "runs": []})
        return blocks

    def build(self, kind):
        paras = [p for sec in self.doc["sections"] for p in sec]
        starts = find_starts(paras, kind)
        notes = sum(1 for p in paras for r in p["runs"] if r["t"] == "note")
        if notes:
            self.excluded.append({"what": "미주·각주 내용(정답·해설) — 수업 화면에 넣지 않음", "count": notes})
        for cid, n in self.doc.get("excluded_ctrls", {}).items():
            name = {"head": "머리말", "foot": "꼬리말"}.get(cid, cid)
            self.excluded.append({"what": f"{name} — 문항이 아니라서 넣지 않음", "count": n})
        if starts and any(all_text(p).strip() for p in paras[:starts[0][0]]):
            self.excluded.append({"what": "첫 문항 앞의 글(제목·안내문 등)", "count": 1})

        starts = pull_back(paras, starts) if kind == "endnote" else [(i, i, n, s) for i, n, s in starts]
        qs = []
        for k, (i0, mark, num, label) in enumerate(starts):
            i1 = starts[k + 1][0] if k + 1 < len(starts) else len(paras)
            q = {"id": k + 1, "no": num, "label": label, "paraFrom": i0 + 1, "paraTo": i1,
                 "blocks": [], "unsupported": [], "pulled": mark - i0}
            for i in range(i0, i1):
                # 마지막 문항 뒤, 새 쪽에서 시작하는 글 없는 그림(정답·해설 머리 배너 등)
                if (k == len(starts) - 1 and i > mark and paras[i]["brk"] & 4 and is_blank(paras[i - 1])
                        and not any(all_text(p).strip() or any(r["t"] == "eq" for r in p["runs"]) for p in paras[i:])):
                    self.excluded.append({"what": f"마지막 {num}번 문항 뒤, 새 쪽에 있는 글 없는 그림(문단 {i + 1}) — 문항이 아닌 것으로 보고 뺌(확인 필요)", "count": 1})
                    q["paraTo"] = i
                    break
                if ANSWER_BANNER.search(re.sub(r"\s", "", all_text(paras[i]))) and i > i0:
                    self.excluded.append({"what": f"'정답 및 해설' 머리 부분(문단 {i + 1}부터 끝까지, {num}번 문항 뒤)", "count": 1})
                    q["paraTo"] = i
                    break
                q["blocks"].extend(self.para_blocks(paras[i], q))
            q["blocks"] = self.squeeze(q["blocks"])
            qs.append(q)
        for q in qs:
            q["stats"] = {
                "eq": sum(1 for b in q["blocks"] if b["type"] == "para" for r in b["runs"] if r["t"] == "eq"),
                "fig": sum(1 for b in q["blocks"] if b["type"] == "figure"),
                "table": sum(1 for b in q["blocks"] if b["type"] == "table"),
            }
        return qs

    def squeeze(self, blocks):
        def empty(b):
            return b["type"] == "para" and not any(r["t"] != "text" or r["v"].strip() for r in b["runs"])

        out = []
        for b in blocks:
            if empty(b):
                if out and out[-1]["type"] != "gap":
                    out.append({"type": "gap"})
                else:
                    self.changes["빈 문단(풀이 공간) 생략"] += 1
                continue
            out.append(b)
        while out and out[-1]["type"] == "gap":
            out.pop()
            self.changes["빈 문단(풀이 공간) 생략"] += 1
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--pattern", default="auto", choices=["auto", "endnote", "dot", "paren", "circled"])
    ap.add_argument("--public", metavar="파일", help="수업 화면만 열리는 공개용 HTML도 만든다")
    ap.add_argument("--title", help="공개용 화면에 보일 제목(원본 파일 이름 대신)")
    ap.add_argument("--only", help="공개용에 넣을 원문항 번호(예: 1,2,5). 없으면 모두")
    args = ap.parse_args()

    src = os.path.abspath(args.source)
    if not os.path.isfile(src):
        sys.exit(f"파일이 없습니다: {src}")
    ext = os.path.splitext(src)[1].lower()
    if ext == ".hwpx":
        sys.exit("HWPX 는 이번 버전에서 지원하지 않습니다. 한글에서 'HWP 형식'으로 다른 이름 저장한 뒤 다시 실행하세요.")
    with open(src, "rb") as f:
        if f.read(8) != bytes.fromhex("D0CF11E0A1B11AE1"):
            sys.exit("HWP 5.x(복합 파일) 형식이 아닙니다. HWP 3.x 등 오래된 형식이면 한글에서 새 형식으로 저장해 주세요.")

    before = file_fingerprint(src)
    stem = os.path.splitext(os.path.basename(src))[0]
    safe = re.sub(r"[^0-9A-Za-z가-힣_()\-]+", "_", stem).strip("_")[:60] or "hwp"
    work = os.path.join(HERE, "work", safe)
    os.makedirs(work, exist_ok=True)
    copy = os.path.join(work, "copy.hwp")
    shutil.copyfile(src, copy)
    if file_fingerprint(copy)["sha256"] != before["sha256"]:
        sys.exit("복사본이 원본과 다릅니다. 중단합니다.")

    doc = extract(copy, os.path.join(work, "extract"))
    paras = [p for sec in doc["sections"] for p in sec]
    counts = {k: len(find_starts(paras, k)) for k in ("endnote", "dot", "paren", "circled")}
    kind = args.pattern
    if kind == "auto":
        kind = next((k for k in ("endnote", "dot", "paren", "circled") if counts[k] >= 2), None)
    if not kind or counts.get(kind, 0) == 0:
        sys.exit(f"문항 번호 패턴을 찾지 못했습니다. 찾은 개수: {counts}")

    b = Builder(doc, os.path.join(work, "extract", "images"))
    qs = b.build(kind)
    check = number_check(qs)
    kind_label = {
        "endnote": "미주 번호(각 문항 앞 미주의 번호, 문서에 저장된 값)",
        "dot": "글자 번호 '1. 2. 3.'", "paren": "글자 번호 '1) 2) 3)'", "circled": "글자 번호 '① ② ③'",
    }[kind]

    after = file_fingerprint(src)
    unchanged = after == before
    data = {
        "mode": "review",
        "meta": {
            "sourceName": os.path.basename(src),
            "hwpVersion": doc["version"],
            "sha256": before["sha256"],
            "originalUnchanged": unchanged,
            "generatedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "pattern": kind, "patternLabel": kind_label, "patternCounts": counts,
        },
        "questions": qs,
        "numberCheck": check,
        "unsupported": b.unsupported,
        "excluded": b.excluded,
        "changes": [{"what": k, "count": v} for k, v in b.changes.items() if v],
        "images": b.images,
    }
    payload = (json.dumps(data, ensure_ascii=False)
               .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    tpl = load_template()
    marker = "__HWP_DATA__"
    out_dir = os.path.join(HERE, "output")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{safe}_한문제한장면.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(tpl.replace(marker, payload))
    if args.public:
        if not args.title:
            sys.exit("--public 에는 --title 이 필요합니다(원본 파일 이름이 공개되지 않도록).")
        want = {int(x) for x in args.only.split(",")} if args.only else {q["no"] for q in qs}
        pub_qs = [{**q, "zoomOn": any(x["type"] == "figure" and x["big"] for x in q["blocks"])} for q in qs if q["no"] in want]
        used = {n for q in pub_qs for x in q["blocks"] if x["type"] == "figure" for n in x["images"]}
        ids = {q["id"] for q in pub_qs}
        pub = {**data, "mode": "lesson", "questions": pub_qs,
               # 원본 파일 이름·해시는 공개 파일에 넣지 않는다
               "meta": {"sourceName": args.title, "public": True, "generatedAt": data["meta"]["generatedAt"],
                        "pattern": kind, "patternLabel": kind_label, "patternCounts": counts},
               "unsupported": [u for u in b.unsupported if u["qid"] in ids],
               "images": {k: v for k, v in b.images.items() if k in used}}
        with open(args.public, "w", encoding="utf-8", newline="\n") as f:
            f.write(tpl.replace(marker, json.dumps(pub, ensure_ascii=False).replace("<", "\\u003c")
                                .replace(">", "\\u003e").replace("&", "\\u0026")))
        print(f"공개용: {os.path.abspath(args.public)} / 문항 {[q['no'] for q in pub_qs]}")
    with open(os.path.join(work, "report.json"), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in data.items() if k != "images"} | {"before": before, "after": after},
                  f, ensure_ascii=False, indent=1)

    final = file_fingerprint(src)
    print(f"원본: {src}")
    print(f"  SHA-256 {before['sha256']}")
    print(f"  작업 뒤 원본 그대로인가: {'예' if final == before else '아니오 — 확인 필요!'}")
    print(f"복사본: {copy}")
    print(f"번호 패턴: {kind_label} / 패턴별 개수 {counts}")
    print(f"문항 후보 {len(qs)}개: {check['sequence']}")
    print(f"번호 검사: 빠진 {check['missing']} / 겹친 {check['duplicates']} / 거꾸로 {[(r['prev'], r['next']) for r in check['reversed']]}")
    print(f"앞 문단까지 시작점을 옮긴 문항(미주가 질문 줄에 있음): {[q['no'] for q in qs if q['pulled']]}")
    print(f"변환 못 함 {len(b.unsupported)}건:")
    for u in b.unsupported:
        print(f"  - {u['no']}번: {u['what']}")
    print(f"수업에서 뺀 것: " + "; ".join(f"{e['what']} {e['count']}" for e in b.excluded))
    print(f"출력: {out}")
    if final != before:
        sys.exit(2)


if __name__ == "__main__":
    main()
