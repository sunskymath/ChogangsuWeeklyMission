"""[예시 문항] 직접 지은 문항으로 수업 화면 output/예시문항.html 을 만든다(바로 수업 화면이 열림).

    python make_demo.py      (Pillow 필요: 그래프 그림을 그릴 때만 씀)

실제 시험지(HWP)의 내용은 넣지 않는다. 아래 문항과 그림은 모두 이 도구를 보여 주려고 직접 지은 것이다.
문항 나누기·번호 검사·화면은 make_lesson.py / template.html 을 그대로 쓴다.
"""
import datetime as dt
import json
import os
import tempfile

from PIL import Image, ImageDraw, ImageFont

import make_lesson as ml
from selftest_example import EQ, P, doc

HERE = os.path.dirname(os.path.abspath(__file__))


def draw_parabola(path):
    """y = x^2 - 4x + 3, A(1,0), B(3,0), C(2,-1)"""
    k = 2  # 크게 그린 뒤 줄여 선을 매끈하게
    w, h, u = 900 * k, 760 * k, 150 * k
    ox, oy = 170 * k, 560 * k
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    fonts = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
    it = ImageFont.truetype(os.path.join(fonts, "timesi.ttf"), 40 * k)
    up = ImageFont.truetype(os.path.join(fonts, "times.ttf"), 40 * k)

    def pt(x, y):
        return ox + x * u, oy - y * u

    def arrow(a, b, head):
        d.line([a, b], fill="black", width=3 * k)
        d.polygon(head, fill="black")

    ex, ty, s = 860 * k, 40 * k, 9 * k
    arrow((60 * k, oy), (ex, oy), [(ex + 2 * s, oy), (ex, oy - s), (ex, oy + s)])
    arrow((ox, 740 * k), (ox, ty), [(ox, ty - 2 * s), (ox - s, ty), (ox + s, ty)])
    xs = [-0.1 + i * 4.2 / 400 for i in range(401)]
    d.line([pt(x, x * x - 4 * x + 3) for x in xs], fill="#3D3A9E", width=5 * k, joint="curve")
    a, b, c = pt(1, 0), pt(3, 0), pt(2, -1)
    d.line([a, c, b], fill="black", width=3 * k)
    for q in (a, b, c):
        d.ellipse([q[0] - 8 * k, q[1] - 8 * k, q[0] + 8 * k, q[1] + 8 * k], fill="black")
    for text, font, x, y in (
        ("A", up, a[0] - 40 * k, a[1] + 4 * k), ("B", up, b[0] + 14 * k, b[1] + 4 * k),
        ("C", up, c[0] + 16 * k, c[1] - 6 * k), ("O", up, ox - 40 * k, oy + 2 * k),
        ("x", it, 850 * k, oy + 10 * k), ("y", it, ox - 40 * k, 22 * k),
        ("y = f(x)", it, 590 * k, 60 * k),
    ):
        d.text((x, y), text, font=font, fill="black")
    im.resize((w // k, h // k), Image.LANCZOS).save(path, optimize=True)


def build_paras():
    fig = {"t": "figure", "images": ["demo_parabola.png"], "texts": [], "draws": [], "missing": [], "w_mm": 70.0, "h_mm": 59.0}
    cond = {"t": "table", "cells": [{"row": 0, "col": 0, "cs": 1, "rs": 1, "paras": [
        P("(가) ", EQ("f(1)=f(3)")),
        P("(나) 함수 ", EQ("f(x)"), "의 최솟값은 ", EQ("-1"), "이다."),
    ]}]}
    return [
        P("1. 이차방정식 ", EQ("x ^{2} -6x+k=0"), "이 중근을 가질 때, 상수 ", EQ("k"), "의 값은?"),
        P("① ", EQ("3"), "\t\t② ", EQ("6"), "\t\t③ ", EQ("9")),
        P("④ ", EQ("12"), "\t\t⑤ ", EQ("18")),
        P("2. 다음 식을 간단히 하면?"),
        P(EQ("{1} over {x(x+1)} + {1} over {(x+1)(x+2)}")),
        P("① ", EQ("{1} over {x(x+2)}")),
        P("② ", EQ("{2} over {x(x+2)}")),
        P("③ ", EQ("{2} over {x(x+1)}")),
        P("④ ", EQ("{x} over {(x+1)(x+2)}")),
        P("⑤ ", EQ("{2x+1} over {x(x+1)(x+2)}")),
        P("3. 그림과 같이 이차함수 ", EQ("f(x)=x ^{2} -4x+3"), "의 그래프가 ", EQ("x"), "축과 만나는 두 점을 각각 ",
          EQ("rm A"), ", ", EQ("rm B"), "라 하고, 꼭짓점을 ", EQ("rm C"), "라 하자. 삼각형 ", EQ("rm ABC"), "의 넓이는?"),
        P(fig),
        P("① ", EQ("{1} over {2}"), "\t\t② ", EQ("1"), "\t\t③ ", EQ("{3} over {2}"), "\t\t④ ", EQ("2"), "\t\t⑤ ", EQ("3")),
        P("4. 이차함수 ", EQ("f(x)=x ^{2} -2ax+b"), "가 다음 조건을 만족시킨다. (단, ", EQ("a,~b"), "는 상수이다.)"),
        P(cond),
        P("다음 물음에 답하시오."),
        P("(1) 조건 (가)를 이용하여 ", EQ("a"), "의 값을 구하고, 그 과정을 쓰시오."),
        P(""),
        P("(2) 조건 (나)를 이용하여 ", EQ("b"), "의 값을 구하고, 그 과정을 쓰시오."),
        P(""),
        P("(3) ", EQ("0 LEQ x LEQ 3"), "에서 함수 ", EQ("f(x)"), "의 최댓값과 최솟값을 각각 구하시오."),
        P(""),
        P("(4) ", EQ("0 LEQ x LEQ 3"), "에서 방정식 ", EQ("f(x)=t"), "가 서로 다른 두 실근을 갖도록 하는 실수 ", EQ("t"),
          "의 값의 범위를 구하시오."),
        P("5. 실수 전체의 집합에서 정의된 함수"),
        P(EQ("f(x)= {cases{x+2&(x<1)#-x+4&(x GEQ 1)}}")),
        P("의 최댓값은?"),
        P("① ", EQ("1"), "\t\t② ", EQ("2"), "\t\t③ ", EQ("3"), "\t\t④ ", EQ("4"), "\t\t⑤ ", EQ("5")),
    ]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        draw_parabola(os.path.join(tmp, "demo_parabola.png"))
        paras = build_paras()
        b = ml.Builder(doc(paras), tmp)
        qs = b.build("dot")
    check = ml.number_check(qs)
    for q in qs:
        q["zoomOn"] = any(x["type"] == "figure" and x["big"] for x in q["blocks"])
    data = {
        "mode": "lesson",
        "meta": {"sourceName": "한 문제 한 장면 · 직접 지은 예시 문항 5개", "example": True,
                 "generatedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                 "pattern": "dot", "patternLabel": "글자 번호 '1. 2. 3.'",
                 "patternCounts": {k: len(ml.find_starts(paras, k)) for k in ("endnote", "dot", "paren", "circled")}},
        "questions": qs, "numberCheck": check, "unsupported": b.unsupported, "excluded": b.excluded,
        "changes": [{"what": k, "count": v} for k, v in b.changes.items() if v], "images": b.images,
    }
    payload = (json.dumps(data, ensure_ascii=False)
               .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        tpl = f.read()
    assert tpl.count("__HWP_DATA__") == 1
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    out = os.path.join(HERE, "output", "예시문항.html")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(tpl.replace("__HWP_DATA__", payload))
    print("번호:", check["sequence"], "문제없음" if check["ok"] else "확인 필요", "/ 출력:", out)


if __name__ == "__main__":
    main()
