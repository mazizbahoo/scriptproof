"""The words the corpus draws, and what each one looks like when a library skips shaping.

`plain` says how the word looks when every character is drawn with its own basic glyph, in the
right reading direction:

* "broken": some glyphs are wrong, missing their joins, or in the wrong order
* "marks":  the glyphs are right, but a vowel or tone mark sits in the wrong place
* "ok":     it looks the same as the shaped word

These are typed by hand and checked by `verify_labels.py`, which compares pixels against a separate
renderer. ScriptProof's own code is never used to make a label.

`source` is "cldr" for a language's own name as Unicode CLDR lists it. Anything else is
"needs native check": it was not confirmed by someone who reads the language.
"""

from __future__ import annotations

from dataclasses import dataclass

NATIVE = "needs native check"


@dataclass(frozen=True)
class Word:
    script: str
    lang: str
    font: str
    key: str
    text: str
    plain: str
    source: str = NATIVE
    rtl: bool = False


def _w(script: str, lang: str, font: str, rows: list[tuple[str, ...]], rtl: bool = False) -> list[Word]:
    return [
        Word(script, lang, font, r[0], r[1], r[2], r[3] if len(r) > 3 else NATIVE, rtl) for r in rows
    ]


WORDS: list[Word] = [
    *_w("Devanagari", "hi", "NotoSansDevanagari", [
        ("name", "हिन्दी", "broken", "cldr"),
        ("invoice", "क्रय चालान", "broken"),
        ("mixed", "Invoice 1024: हिन्दी", "broken"),
        ("nukta", "लड़का पढ़ता", "ok"),
    ]),
    *_w("Bengali", "bn", "NotoSansBengali", [
        ("name", "বাংলা", "ok", "cldr"),
        ("invoice", "বিক্রয় চালান", "broken"),
        ("mixed", "Invoice 1024: যুক্তাক্ষর", "broken"),
    ]),
    *_w("Tamil", "ta", "NotoSansTamil", [
        ("name", "தமிழ்", "broken", "cldr"),
        ("invoice", "விலைப்பட்டியல்", "broken"),
        ("mixed", "Invoice 1024: கொடு", "broken"),
    ]),
    *_w("Telugu", "te", "NotoSansTelugu", [
        ("name", "తెలుగు", "broken", "cldr"),
        ("invoice", "ఇన్వాయిస్", "broken"),
        ("mixed", "Invoice 1024: తెలుగు", "broken"),
    ]),
    *_w("Gujarati", "gu", "NotoSansGujarati", [
        ("name", "ગુજરાતી", "ok", "cldr"),
        ("invoice", "ઇન્વૉઇસ", "broken"),
        ("mixed", "Invoice 1024: વિક્રમ", "broken"),
    ]),
    *_w("Gurmukhi", "pa", "NotoSansGurmukhi", [
        ("name", "ਪੰਜਾਬੀ", "ok", "cldr"),
        ("invoice", "ਵਿਕਰੀ ਚਲਾਨ", "broken"),
        ("mixed", "Invoice 1024: ਕਿਤਾਬ", "broken"),
    ]),
    *_w("Malayalam", "ml", "NotoSansMalayalam", [
        ("name", "മലയാളം", "ok", "cldr"),
        ("invoice", "ഇൻവോയ്സ്", "broken"),
        ("mixed", "Invoice 1024: വില്പന", "broken"),
    ]),
    *_w("Kannada", "kn", "NotoSansKannada", [
        ("name", "ಕನ್ನಡ", "broken", "cldr"),
        ("invoice", "ಸರಕುಪಟ್ಟಿ", "broken"),
        ("mixed", "Invoice 1024: ಕನ್ನಡ", "broken"),
    ]),
    *_w("Sinhala", "si", "NotoSansSinhala", [
        ("name", "සිංහල", "marks", "cldr"),
        ("invoice", "ඉන්වොයිසිය", "broken"),
        ("zwj", "ශ්\u200dරී ලංකා", "broken"),
    ]),
    *_w("Thai", "th", "NotoSansThai", [
        ("name", "ไทย", "ok", "cldr"),
        ("invoice", "ใบแจ้งหนี้", "broken"),
        ("mixed", "Invoice 1024: ที่นี่", "broken"),
    ]),
    *_w("Lao", "lo", "NotoSansLao", [
        ("name", "ລາວ", "ok", "cldr"),
        ("invoice", "ໃບແຈ້ງໜີ້", "broken"),
        ("mixed", "Invoice 1024: ຢູ່ນີ້", "broken"),
    ]),
    *_w("Khmer", "km", "NotoSansKhmer", [
        ("name", "ខ្មែរ", "broken", "cldr"),
        ("invoice", "វិក្កយបត្រ", "broken"),
        ("mixed", "Invoice 1024: ខ្មែរ", "broken"),
    ]),
    *_w("Myanmar", "my", "NotoSansMyanmar", [
        ("name", "မြန်မာ", "broken", "cldr"),
        ("invoice", "ငွေတောင်းခံလွှာ", "broken"),
        ("mixed", "Invoice 1024: မြန်မာ", "broken"),
    ]),
    *_w("Arabic", "ar", "NotoNaskhArabic", [
        ("name", "العربية", "broken", "cldr"),
        ("invoice", "فاتورة", "broken"),
        ("number", "فاتورة 1024 ريال", "broken"),
        ("marks", "مُحَمَّد", "broken"),
    ], rtl=True),
    *_w("Nastaliq", "ur", "NotoNastaliqUrdu", [
        ("name", "اردو", "broken", "cldr"),
        ("invoice", "رسید", "broken"),
        ("sentence", "یہ اردو زبان ہے", "broken"),
    ], rtl=True),
    *_w("Persian", "fa", "Vazirmatn", [
        ("name", "فارسی", "broken", "cldr"),
        ("invoice", "صورتحساب", "broken"),
        ("zwnj", "می\u200cشود", "broken"),
    ], rtl=True),
    *_w("Hebrew", "he", "NotoSansHebrew", [
        ("name", "עברית", "ok", "cldr"),
        ("invoice", "חשבונית", "ok"),
        ("finals", "שלום עולם", "ok"),
        ("points", "שָׁלוֹם", "marks"),
    ], rtl=True),
    *_w("Japanese", "ja", "SawarabiGothic", [
        ("name", "日本語", "ok", "cldr"),
        ("invoice", "請求書", "ok"),
        ("kana", "ひらがな カタカナ", "ok"),
    ]),
    *_w("Chinese", "zh", "ZCOOLXiaoWei", [
        ("name", "中文", "ok", "cldr"),
        ("invoice", "发票", "ok"),
        ("mixed", "Invoice 1024: 中文", "ok"),
    ]),
    *_w("Korean", "ko", "NanumGothic", [
        ("name", "한국어", "ok", "cldr"),
        ("invoice", "청구서", "ok"),
        ("mixed", "Invoice 1024: 한국어", "ok"),
    ]),
    *_w("Latin", "en", "NotoSans", [
        ("name", "English", "ok", "cldr"),
        ("ligature", "Office file, final offer", "ok"),
        ("accents", "Café Ångström naïve", "ok"),
    ]),
]
