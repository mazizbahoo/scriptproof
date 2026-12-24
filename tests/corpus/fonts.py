"""Download the test fonts once, check them, and make static copies of the variable ones.

Nothing here ships in the package. Every font is under the SIL Open Font License and its OFL.txt is
saved next to it.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
import urllib.parse
import urllib.request
from functools import cache
from pathlib import Path

COMMIT = "ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9"
BASE = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/"
CACHE = Path(os.environ.get("SCRIPTPROOF_TEST_CACHE", Path(__file__).parents[1] / ".cache")) / "fonts"
LOCK = Path(__file__).with_name("fonts.lock.json")

_NOTO = ["Devanagari", "Bengali", "Tamil", "Telugu", "Gujarati", "Gurmukhi", "Malayalam", "Kannada",
         "Sinhala", "Thai", "Lao", "Khmer", "Myanmar", "Hebrew", "Arabic"]
FONTS: dict[str, str] = {
    "NotoSans": "ofl/notosans/NotoSans[wdth,wght].ttf",
    **{f"NotoSans{s}": f"ofl/notosans{s.lower()}/NotoSans{s}[wdth,wght].ttf" for s in _NOTO},
    "NotoNaskhArabic": "ofl/notonaskharabic/NotoNaskhArabic[wght].ttf",
    "NotoNastaliqUrdu": "ofl/notonastaliqurdu/NotoNastaliqUrdu[wght].ttf",
    "Vazirmatn": "ofl/vazirmatn/Vazirmatn[wght].ttf",
    "Sarabun": "ofl/sarabun/Sarabun-Regular.ttf",
    "Hind": "ofl/hind/Hind-Regular.ttf",
    "SawarabiGothic": "ofl/sawarabigothic/SawarabiGothic-Regular.ttf",
    "ZCOOLXiaoWei": "ofl/zcoolxiaowei/ZCOOLXiaoWei-Regular.ttf",
    "NanumGothic": "ofl/nanumgothic/NanumGothic-Regular.ttf",
}
# Fonts that people pick for these scripts, only for the benchmark and a few tests.
OTHER = {
    "Amiri-Regular": "amiri", "Amiri-Bold": "amiri", "ScheherazadeNew-Regular": "scheherazadenew",
    "Tajawal-Regular": "tajawal", "Cairo[slnt,wght]": "cairo", "Almarai-Regular": "almarai",
    "Lateef-Regular": "lateef", "ElMessiri[wght]": "elmessiri", "Gulzar-Regular": "gulzar",
    "FrankRuhlLibre[wght]": "frankruhllibre", "SecularOne-Regular": "secularone", "Heebo[wght]": "heebo",
    "DavidLibre-Regular": "davidlibre", "Alef-Regular": "alef",
    "TiroDevanagariHindi-Regular": "tirodevanagarihindi", "Poppins-Regular": "poppins", "Mukta-Regular": "mukta",
    "YatraOne-Regular": "yatraone", "Baloo2[wght]": "baloo2", "Kalam-Regular": "kalam",
    "TiroBangla-Regular": "tirobangla", "HindSiliguri-Regular": "hindsiliguri", "Galada-Regular": "galada",
    "TiroTelugu-Regular": "tirotelugu", "Mandali-Regular": "mandali", "Ramabhadra-Regular": "ramabhadra",
    "HindVadodara-Regular": "hindvadodara", "MuktaVaani-Regular": "muktavaani",
    "TiroGurmukhi-Regular": "tirogurmukhi", "MuktaMahee-Regular": "muktamahee",
    "TiroTamil-Regular": "tirotamil", "Catamaran[wght]": "catamaran", "HindMadurai-Regular": "hindmadurai",
    "TiroKannada-Regular": "tirokannada", "BalooTamma2[wght]": "balootamma2",
    "Manjari-Regular": "manjari", "Chilanka-Regular": "chilanka",
    "Kanit-Regular": "kanit", "Prompt-Regular": "prompt", "Trirong-Regular": "trirong", "Charm-Regular": "charm",
    "Battambang-Regular": "battambang", "Moul-Regular": "moul", "Padauk-Regular": "padauk",
    "AbhayaLibre-Regular": "abhayalibre", "NotoSerifLao[wdth,wght]": "notoseriflao",
}


def _other(name: str) -> str:
    """The file behind a short name such as "Cairo" or "Amiri-Bold"."""
    return next(f for f in OTHER if name in (f, f.split("[")[0], f.removesuffix("-Regular")))


def _source(name: str) -> str:
    return FONTS[name] if name in FONTS else f"ofl/{OTHER[_other(name)]}/{_other(name)}.ttf"


def _get(path: str) -> bytes:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(BASE + urllib.parse.quote(path), timeout=60) as r:
                data: bytes = r.read()
                return data
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    raise AssertionError


def _write(path: Path, data: bytes) -> None:
    """Write through a temporary name, so parallel test workers never read half a font."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    try:
        tmp.replace(path)
    except PermissionError:  # Windows, when another worker is reading the same font already
        tmp.unlink()
        if not path.exists():
            raise


def original(name: str) -> Path:
    """The font as published (often a variable font)."""
    source = _source(name)
    target = CACHE / name / Path(source).name
    lock = json.loads(LOCK.read_text("utf-8")) if LOCK.exists() else {}
    if not target.exists():
        data = _get(source)
        digest = hashlib.sha256(data).hexdigest()
        if lock.get(name, digest) != digest:
            raise RuntimeError(f"{name} does not match fonts.lock.json")
        _write(target, data)
        _write(target.parent / "OFL.txt", _get(str(Path(source).parent / "OFL.txt").replace("\\", "/")))
    return target


STATIC = CACHE / "static"
_REGULAR = {"wght": 400, "wdth": 100, "slnt": 0}


@cache
def font(name: str) -> Path:
    """A static font file that every PDF library can load, alone in a folder of static fonts."""
    path = original(name)
    static = STATIC / (f"{name}.ttf" if name.endswith("-Bold") else f"{name}-Regular.ttf")
    if not static.exists():
        data = path.read_bytes()
        if "[" in path.name:
            from fontTools.ttLib import TTFont
            from fontTools.varLib.instancer import instantiateVariableFont

            f = TTFont(path)
            instantiateVariableFont(f, {a.axisTag: _REGULAR[a.axisTag] for a in f["fvar"].axes}, inplace=True)
            out = io.BytesIO()
            f.save(out)
            data = out.getvalue()
        _write(static, data)
    return static


def fontconfig() -> Path:
    """A fontconfig file that offers only the test fonts, for Cairo and LibreOffice."""
    conf = CACHE / "fonts.conf"
    _write(
        conf,
        f'<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
        f"<dir>{STATIC}</dir><cachedir>{CACHE / 'fc-cache'}</cachedir></fontconfig>".encode(),
    )
    return conf


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor

    names = [*FONTS, *(n.split("[")[0].removesuffix("-Regular") for n in OTHER)]
    with ProcessPoolExecutor() as pool:
        list(pool.map(font, names))
    lock = {n: hashlib.sha256(original(n).read_bytes()).hexdigest() for n in names}
    LOCK.write_text(json.dumps(lock, indent=1) + "\n", "utf-8")
    print(f"{len(lock)} fonts in {CACHE}")


if __name__ == "__main__":
    main()
