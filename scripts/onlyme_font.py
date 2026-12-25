#!/usr/bin/env python3
"""나만 그래? 글꼴 줄이기. onlyme/ 화면에 나오는 글자만 남겨 onlyme/font.woff2 로 담는다.

  python3 scripts/onlyme_font.py --check                    # 빠진 글자가 있는지만 본다(설치할 것 없음)
  python3 scripts/onlyme_font.py PretendardVariable.ttf     # 다시 만든다(pip install fonttools brotli)

원본: https://github.com/orioncactus/pretendard (SIL OFL 1.1, onlyme/font-license.txt)
글꼴을 고쳐 나눌 때는 원래 이름을 쓸 수 없어 'Onlyme Sans'로 이름을 바꿔 담는다.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "onlyme"
CHARS = HERE / "font-chars.txt"
SOURCES = ("index.html", "app.js", "questions.js", "lines.js")


def needed() -> set[str]:
    text = "".join((HERE / name).read_text(encoding="utf-8") for name in SOURCES)
    return {c for c in text if c.isprintable()} | set(map(chr, range(0x20, 0x7F)))


def main() -> int:
    if sys.argv[1:] == ["--check"]:
        missing = sorted(needed() - set(CHARS.read_text(encoding="utf-8")))
        if missing:
            print("글꼴에 없는 글자:", "".join(missing))
        return 1 if missing else 0
    if len(sys.argv) != 2:
        print(__doc__)
        return 2

    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    font = TTFont(sys.argv[1])
    chars = needed()
    opts = subset.Options(flavor="woff2", hinting=False, layout_features=["kern", "tnum", "ccmp"], name_IDs=[0, 1, 2, 13, 14])
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(chars))
    sub.subset(font)
    font = instantiateVariableFont(font, {"wght": (500, 900)})
    for rec in list(font["name"].names):
        if rec.nameID == 1:
            rec.string = "Onlyme Sans"
    subset.save_font(font, str(HERE / "font.woff2"), opts)
    CHARS.write_text("".join(sorted(chars)) + "\n", encoding="utf-8")
    print(len(chars), "자,", (HERE / "font.woff2").stat().st_size, "바이트")
    return 0


if __name__ == "__main__":
    sys.exit(main())
