"""The same measurement with 46 other fonts, and with vowelled text, phrases and numbers.

Added after a review found that Arabic with vowel marks in Amiri was called broken when it was not. The
words of `bench/fresh.py` have few such marks and use only the fonts the tests use.

The phrases are samples of spelling, not checked by native readers. The truth is again the picture.
"""

from __future__ import annotations

import random
from typing import Any

from tests.corpus.build import OUT as CORPUS
from tests.corpus.fonts import OTHER
from tests.corpus.strings import Word

from . import fresh

OUT = CORPUS.parent / "other-fonts"
SEED = 7
NAMES = 5  # CLDR names for each font
PHRASES = {
    "Arabic": ["رَبِّ الْعَالَمِينَ", "السَّلَامُ عَلَيْكُمْ", "مُعَلِّمٌ جَدِيدٌ", "المبلغ 1,250 ريال"],
    "Nastaliq": ["آپ کا آرڈر تیار ہے", "پاکستان زندہ باد", "کُل رقم 1,250 روپے"],
    "Hebrew": ["הַשָּׁמַיִם", "שָׁלוֹם עֲלֵיכֶם", "בְּרֵאשִׁית", "סכום לתשלום 1,250"],
    "Devanagari": ["राशि को दो", "कृपया प्रतीक्षा करें", "विद्यार्थियों", "कुल राशि ₹1,250"],
    "Bengali": ["অনুগ্রহ করে অপেক্ষা করুন", "শিক্ষার্থীদের", "মোট ৳1,250", "ক্ষুদ্র কৌশল"],
    "Gujarati": ["તમારો ઓર્ડર", "વિદ્યાર્થીઓ", "કૃપા કરીને", "કુલ ₹1,250"],
    "Gurmukhi": ["ਕਿਰਪਾ ਕਰਕੇ", "ਵਿਦਿਆਰਥੀਆਂ", "ਤੁਹਾਡਾ ਆਰਡਰ", "ਕੁੱਲ ₹1,250"],
    "Tamil": ["தயவுசெய்து காத்திருக்கவும்", "மொத்தம் ₹1,250", "கொள்கை", "ஸ்ரீலங்கா"],
    "Telugu": ["విద్యార్థులు", "దయచేసి వేచి ఉండండి", "కృష్ణా జిల్లా", "మొత్తం ₹1,250"],
    "Kannada": ["ವಿದ್ಯಾರ್ಥಿಗಳು", "ದಯವಿಟ್ಟು ನಿರೀಕ್ಷಿಸಿ", "ಕೃಷ್ಣಾ ಜಿಲ್ಲೆ", "ಒಟ್ಟು ₹1,250"],
    "Malayalam": ["വിദ്യാർത്ഥികൾ", "ദയവായി കാത്തിരിക്കുക", "മൊത്തം ₹1,250", "ക്ഷേത്രം"],
    "Sinhala": ["කරුණාකර රැඳී සිටින්න", "ශ්‍රී ලංකාව", "එකතුව 1,250", "ක්ෂේත්‍රය"],
    "Thai": ["กรุณารอสักครู่", "ใบแจ้งหนี้เลขที่ 1024", "น้ำดื่มที่นี่", "ยอดรวม ฿1,250"],
    "Lao": ["ກະລຸນາລໍຖ້າ", "ນ້ຳດື່ມ", "ຍອດລວມ 1,250"],
    "Khmer": ["សូមរង់ចាំ", "ព្រះរាជាណាចក្រកម្ពុជា", "ចំនួនសរុប 1,250"],
    "Myanmar": ["ကျေးဇူးပြု၍ စောင့်ပါ", "မြန်မာနိုင်ငံ", "စုစုပေါင်း 1,250"],
}
# Which script each group of fonts in `OTHER` is for, and its language.
GROUPS: list[tuple[str, str, bool, str]] = [
    ("Arabic", "ar", True, "Amiri-Regular Amiri-Bold ScheherazadeNew-Regular Tajawal-Regular Cairo[slnt,wght] "
                           "Almarai-Regular Lateef-Regular ElMessiri[wght]"),
    ("Nastaliq", "ur", True, "Gulzar-Regular"),
    ("Hebrew", "he", True, "FrankRuhlLibre[wght] SecularOne-Regular Heebo[wght] DavidLibre-Regular Alef-Regular"),
    ("Devanagari", "hi", False, "TiroDevanagariHindi-Regular Poppins-Regular Mukta-Regular YatraOne-Regular Baloo2[wght] "
                                "Kalam-Regular"),
    ("Bengali", "bn", False, "TiroBangla-Regular HindSiliguri-Regular Galada-Regular"),
    ("Telugu", "te", False, "TiroTelugu-Regular Mandali-Regular Ramabhadra-Regular"),
    ("Gujarati", "gu", False, "HindVadodara-Regular MuktaVaani-Regular"),
    ("Gurmukhi", "pa", False, "TiroGurmukhi-Regular MuktaMahee-Regular"),
    ("Tamil", "ta", False, "TiroTamil-Regular Catamaran[wght] HindMadurai-Regular"),
    ("Kannada", "kn", False, "TiroKannada-Regular BalooTamma2[wght]"),
    ("Malayalam", "ml", False, "Manjari-Regular Chilanka-Regular"),
    ("Thai", "th", False, "Kanit-Regular Prompt-Regular Trirong-Regular Charm-Regular"),
    ("Khmer", "km", False, "Battambang-Regular Moul-Regular"),
    ("Myanmar", "my", False, "Padauk-Regular"),
    ("Sinhala", "si", False, "AbhayaLibre-Regular"),
    ("Lao", "lo", False, "NotoSerifLao[wdth,wght]"),
]


def words() -> list[Word]:
    out = []
    for script, lang, rtl, files in GROUPS:
        for file in files.split():
            assert file in OTHER
            name = file.split("[")[0].removesuffix("-Regular")
            have = fresh.font_cmap(name)
            fit = [n for n in fresh.names(lang) if {ord(c) for c in n} <= have]
            picked = random.Random(f"{SEED}{name}").sample(fit, min(NAMES, len(fit)))
            phrases = [t for t in PHRASES[script] if {ord(c) for c in t} <= have]
            for i, text in enumerate([*phrases, *picked]):
                out.append(Word(script, lang, name, f"{name}{i}", text, "", "needs native check", rtl))
    return out


def run() -> list[dict[str, Any]]:
    return fresh.run(words(), OUT)
