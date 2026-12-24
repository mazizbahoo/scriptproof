"""Fonts to use for each script, and the one command that may use the network."""

from __future__ import annotations

import io
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from fontTools import unicodedata

from .fontfile import LoadedFont
from .reference import FontShelf, own_folder, plain_name
from .scripts import INDIC, JOINING, main_script

COMMIT = "ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9"
BASE = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/"


@dataclass(frozen=True)
class Offer:
    name: str  # the script, as the messages write it
    font: str
    path: str  # in github.com/google/fonts
    used_for: tuple[str, ...] = ()

    @property
    def file(self) -> str:
        return self.path.rsplit("/", 1)[1].split("[")[0].removesuffix(".ttf").removesuffix("-Regular") + "-Regular.ttf"


def _noto(script: str, *used_for: str) -> Offer:
    return Offer(script, f"Noto Sans {script}", f"ofl/notosans{script.lower()}/NotoSans{script}[wdth,wght].ttf", used_for)


FONTS = (
    _noto("Devanagari", "Hindi", "Marathi", "Nepali", "Sanskrit"),
    _noto("Bengali", "Assamese"),
    _noto("Tamil"), _noto("Telugu"), _noto("Gujarati"), _noto("Gurmukhi", "Punjabi"),
    _noto("Malayalam"), _noto("Kannada"), _noto("Sinhala"),
    _noto("Thai"), _noto("Lao"), _noto("Khmer"), _noto("Myanmar", "Burmese"),
    Offer("Arabic", "Noto Naskh Arabic", "ofl/notonaskharabic/NotoNaskhArabic[wght].ttf"),
    Offer("Persian", "Vazirmatn", "ofl/vazirmatn/Vazirmatn[wght].ttf", ("Farsi",)),
    Offer("Nastaliq", "Noto Nastaliq Urdu", "ofl/notonastaliqurdu/NotoNastaliqUrdu[wght].ttf", ("Urdu",)),
    _noto("Hebrew"),
    Offer("Japanese", "Sawarabi Gothic", "ofl/sawarabigothic/SawarabiGothic-Regular.ttf"),
    Offer("Chinese", "ZCOOL XiaoWei", "ofl/zcoolxiaowei/ZCOOLXiaoWei-Regular.ttf"),
    Offer("Korean", "Nanum Gothic", "ofl/nanumgothic/NanumGothic-Regular.ttf"),
    Offer("Latin", "Noto Sans", "ofl/notosans/NotoSans[wdth,wght].ttf", ("English", "Cyrillic", "Greek")),
)
# Letters a font must have to count as one for the script.
SAMPLE = {
    "Devanagari": "हिन्दी", "Bengali": "বাংলা", "Tamil": "தமிழ்", "Telugu": "తెలుగు", "Gujarati": "ગુજરાતી",
    "Gurmukhi": "ਪੰਜਾਬੀ", "Malayalam": "മലയാളം", "Kannada": "ಕನ್ನಡ", "Sinhala": "සිංහල", "Thai": "ไทย", "Lao": "ລາວ",
    "Khmer": "ខ្មែរ", "Myanmar": "မြန်မာ", "Arabic": "العربية", "Persian": "فارسی", "Nastaliq": "اردو", "Hebrew": "עברית",
    "Japanese": "日本語かな", "Chinese": "中文", "Korean": "한국어", "Latin": "Invoice",
}


def find(name: str) -> Offer | None:
    wanted = name.strip().lower()
    return next((o for o in FONTS if wanted in (o.name.lower(), *(u.lower() for u in o.used_for))), None)


_STYLES = "thin|extra|light|regular|medium|semi|demi|bold|black|italic|oblique"


def offered(name: str) -> Offer | None:
    """The offered font that a PDF calls `name`, in any of its styles."""
    plain = plain_name(name)
    known = {plain_name(f.font): f for f in FONTS}
    return next((known[k] for k in known if re.fullmatch(re.escape(k) + f"({_STYLES})*", plain)), None)


def names() -> str:
    return ", ".join(o.name for o in FONTS)


def installed(offer: Offer, shelf: FontShelf) -> list[tuple[str, Path]]:
    """Fonts on this computer that have the letters of a script."""
    found, sample = [], {ord(c) for c in SAMPLE[offer.name]}
    for path in (*shelf.given, *shelf.installed):
        font = shelf.load(path)
        if font is not None and sample <= font.cmap.keys():
            if offer.name == "Nastaliq" and "nastaliq" not in font.full_name.lower():
                continue
            if not _has_rules(font, main_script(SAMPLE[offer.name])):
                continue
            found.append((font.full_name or path.stem, path))
    # The suggested family first, then plain weights.
    found.sort(key=lambda f: (
        offer.font.lower() not in f[0].lower(), bool(re.search("mono|unifont|bitmap", f[0].lower())),
        bool(re.search("bold|italic|oblique|thin|light|black|medium", f[0].lower())), f[0]))
    return found


def _has_rules(font: LoadedFont, script: str) -> bool:
    """False when a font has the letters of a script but not the rules that join or reorder them."""
    if script not in JOINING | INDIC:
        return True
    try:
        has = {r.ScriptTag.strip() for r in font.tt["GSUB"].table.ScriptList.ScriptRecord}
    except (KeyError, AttributeError):
        return False
    return bool(has & {t.strip() for t in unicodedata.ot_tags_from_script(script)} - {"DFLT"})


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as reply:
        data: bytes = reply.read()
        return data


def install(offer: Offer) -> Path:
    """Fetch a font and save it as one plain weight, which every PDF library can load."""
    target = own_folder() / offer.file
    if target.exists():
        return target
    url = BASE + urllib.parse.quote(offer.path)
    print(f"Downloading {offer.font} (SIL Open Font License) from\n{url}", flush=True)
    data = download(url)
    licence_url = BASE + offer.path.rsplit("/", 1)[0] + "/OFL.txt"
    print(licence_url, flush=True)
    licence = download(licence_url)
    if "[" in offer.path:
        data = _plain(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.with_name(target.name.replace("-Regular.ttf", "-OFL.txt")).write_bytes(licence)
    unfinished = target.with_suffix(f".{os.getpid()}.part")
    unfinished.write_bytes(data)
    unfinished.replace(target)
    return target


def _plain(data: bytes) -> bytes:
    """The regular weight of a variable font. Some libraries would draw the thinnest one instead."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    font = TTFont(io.BytesIO(data))
    regular = {"wght": 400, "wdth": 100}
    instantiateVariableFont(font, {a.axisTag: regular.get(a.axisTag, a.defaultValue) for a in font["fvar"].axes}, inplace=True)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()
