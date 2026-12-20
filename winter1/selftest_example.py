"""[예시 데이터] 실제 HWP 파일이 아닌, 손으로 만든 예시 문단으로 문항 나누기·번호 검사·이스케이프를 확인한다.

    python selftest_example.py

- 글자 번호(1. / 1) / ①)로 나누기, 빠진·겹친·거꾸로 된 번호 찾기를 검사한다.
- 문항 글과 수식에 HTML/스크립트를 넣은 예시 HTML(output/_예시_자체검사.html)을 만든다.
  브라우저에서 열어 글자로만 보이고 실행되지 않는지 확인하는 용도다.
"""
import json
import os
import re

import make_lesson as ml

HERE = os.path.dirname(os.path.abspath(__file__))


def P(*runs):
    return {"brk": 0, "runs": [{"t": "text", "v": r} if isinstance(r, str) else r for r in runs]}


def EQ(s):
    return {"t": "eq", "v": s}


def doc(paras):
    return {"version": "예시", "sections": [paras], "excluded_ctrls": {}}


def run(kind, paras):
    b = ml.Builder(doc(paras), HERE)
    qs = b.build(kind)
    return qs, ml.number_check(qs), b


def main():
    ok = True

    def check(name, cond):
        nonlocal ok
        ok &= bool(cond)
        print(("통과 " if cond else "실패 ") + name)

    # 1) '1.' 패턴: 1, 2, 2, 5, 4 -> 겹침 2 / 빠짐 3 / 거꾸로 5->4
    paras = [P("시험지 제목"), P("1. 첫 문제 ", EQ("x ^{2}")), P("① 보기"), P("2. 둘째"), P("2. 또 둘째"),
             P("5. 다섯째"), P("4. 넷째"), P("12.5 는 번호가 아님")]
    qs, c, b = run("dot", paras)
    check("1. 패턴 후보 5개", [q["no"] for q in qs] == [1, 2, 2, 5, 4])
    check("겹친 번호 [2]", c["duplicates"] == [2])
    check("빠진 번호 [3]", c["missing"] == [3])
    check("거꾸로 된 번호 5->4", [(r["prev"], r["next"]) for r in c["reversed"]] == [(5, 4)])
    check("첫 문항 앞 글은 '뺀 내용'으로 보고", any("첫 문항 앞" in e["what"] for e in b.excluded))
    check("보기 ① 는 1번 문항 안에 남음", any("① 보기" in r.get("v", "") for bl in qs[0]["blocks"] for r in bl.get("runs", [])))

    # 2) '1)' 패턴, ① 패턴
    qs, c, _ = run("paren", [P("1) 가"), P("2) 나"), P("3) 다")])
    check("1) 패턴 1,2,3 문제없음", [q["no"] for q in qs] == [1, 2, 3] and c["ok"])
    qs, c, _ = run("circled", [P("① 가"), P("③ 다")])
    check("① 패턴: ② 빠짐", [q["no"] for q in qs] == [1, 3] and c["missing"] == [2])

    # 2-1) 미주가 질문 줄(문항 뒤쪽)에 달린 경우: 앞의 조건 문단이 앞 문항에 붙지 않아야 함
    def N(n):
        return {"t": "note", "kind": "endnote", "num": n, "prefix": "", "suffix": ".", "paras": []}

    def texts(q):
        return "".join(r.get("v", "") for bl in q["blocks"] for r in bl.get("runs", []))

    qs, c, b = run("endnote", [P(""), P("가 문제", N(1)), P("① 1"), P("② 2"), P(""), P("나 조건"), P("나 질문", N(2)), P("① 3"),
                               P("다 조건"), P("다 질문", N(3)), P("⑤ 5"), P("")])
    check("미주 앞 조건 문단은 뒤 문항으로", [texts(q) for q in qs] == ["가 문제① 1② 2", "나 조건나 질문① 3", "다 조건다 질문⑤ 5"])
    qs, c, b = run("endnote", [P(N(1)), P("가 문제"), P("가 끝"), P(N(2)), P("나 문제")])
    check("경계를 모르면 옮기지 않음", [texts(q) for q in qs] == ["가 문제가 끝", "나 문제"])

    # 2-2) 장식용 빈 칸이 있는 <보기> 상자는 상자 하나로, 자료 표의 빈 칸은 그대로
    def T(rows):
        return {"t": "table", "cells": [{"row": i, "col": j, "cs": 1, "rs": 1, "paras": [P(v)]} for i, r in enumerate(rows) for j, v in enumerate(r)]}

    qs, c, b = run("dot", [P("1. 상자", T([["", "보기", ""], ["", "ㄱ. 참", ""]])), P("2. 자료 표", T([["x", "1", "2"], ["y", "", "4"]]))])
    tb = [bl for q in qs for bl in q["blocks"] if bl["type"] == "table"]
    check("<보기> 상자는 글 칸만 남음", tb[0].get("boxed") and len(tb[0]["cells"]) == 2)
    check("자료 표의 빈 칸은 유지", not tb[1].get("boxed") and len(tb[1]["cells"]) == 6)

    # 3) 이스케이프 예시: 글·수식에 HTML/스크립트
    evil = [P("1. <img src=x onerror=alert('글')> </script><script>alert(1)</script> & 문항"),
            P(EQ("<b>bold</b> over {</script>}")),
            P("2. 둘째 문항"), P("2. 또 둘째(겹친 번호 예시)"), P("5. 다섯째(빠진 번호 예시)"), P("4. 넷째(거꾸로 된 번호 예시)")]
    qs, c, b = run("dot", evil)
    data = {
        "mode": "review",
        "meta": {"sourceName": "예시_자체검사(실제 파일 아님)", "hwpVersion": "예시", "example": True,
                 "generatedAt": "예시", "pattern": "dot", "patternLabel": "글자 번호 '1. 2. 3.' (예시)",
                 "patternCounts": {"endnote": 0, "dot": 2, "paren": 0, "circled": 0}},
        "questions": qs, "numberCheck": c, "unsupported": b.unsupported, "excluded": b.excluded,
        "changes": [], "images": {},
    }
    payload = (json.dumps(data, ensure_ascii=False)
               .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    check("JSON 안에 </script> 가 그대로 남지 않음", "</script>" not in payload and "<" not in payload)
    tpl = ml.load_template()
    check("바깥 주소에서 불러오는 파일 없음", not re.search(r"url\((?!data:)|<link|src=.?https?:", tpl.split("<script>")[0]))
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    out = os.path.join(HERE, "output", "_예시_자체검사.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(tpl.replace("__HWP_DATA__", payload))
    print("예시 HTML:", out)
    print("모두 통과" if ok else "실패 있음")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
