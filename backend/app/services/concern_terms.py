"""Reviewer-only keyword and topic matching on masked text.

Keep the original script in the keyword counts. Topic aliases link mentions
across languages without changing embeddings, stored clusters, or stance.
"""
from __future__ import annotations

import re
from unicodedata import normalize

# Split at punctuation (including Hindi danda) and script boundaries. Keep
# vowel signs, virama, nukta and nasal marks attached to Devanagari letters.
_WORDS = re.compile(
    r"[a-z]+(?:[-'][a-z]+)*|"
    r"[\u0904-\u0939\u0958-\u0961\u0971-\u097f][\u0900-\u0963\u0971-\u097f]*"
)
_MASK = re.compile(r"\[redacted-[a-z-]+\]", re.I)
_FILLERS = frozenset("""
    hai hain hu hun hoon ho hoga hogi hote tha thi the aur ya bhi toh
    ke ka ki ko se par liye kar kare karo karta karti karna karne
    karni karun karke wali wale wala mere meri mera mujhe ham hum tum
    aap apne aise isko ye yeh woh vo kya kab kyon kyun kaise kitna kitni
    sabke sabhi chahiye abhi filhaal please kindly
    है हैं हो हूँ हूं था थे थी होगा होगी होंगे गया गई जाए होनी होना होते
    ही भी कि को की का के से में पर और या इस उस इसे यह वह ये वो लिए
    मैं मेरी मेरे मेरा हम हमारे आप मुझे क्या कब कैसे क्यों कितना कितनी कितने
    जो तो तक बाद फिर सभी लेकिन अभी एक हर कर करें करते करती करता करना करने
    वाली वाला वाले सकते चाहिए कृपया बताएं कारण द्वारा योजना प्रस्ताव प्रस्तावित
    नीति सरकार
""".split())
_NEGATION = frozenset("no nor not never without cannot can't don't won't doesn't isn't nahi nahin मत नहीं ना बिना".split())
_ROMAN_HINTS = frozenset("hai hain hoon bhi meri mera mujhe nahi nahin chahiye karta karti kya kab ko mein liye".split())


def stop_words(base: frozenset[str]) -> frozenset[str]:
    return (base | _FILLERS) - _NEGATION


def tokenize(text: str, stopwords: frozenset[str]) -> list[str]:
    clean = normalize("NFC", _MASK.sub(" ", text).casefold().replace("’", "'")
                      .replace("\u200c", "").replace("\u200d", ""))
    words = _WORDS.findall(clean)
    roman = not _ROMAN_HINTS.isdisjoint(words)
    return [w for w in words if w not in stopwords and not w.startswith("redacted")
            and not (roman and w in {"main", "mein"})
            and (len(w) >= 3 or w in _NEGATION or w == 'id' or (not w.isascii() and len(w) >= 2))]


# A small, editable public consultation vocabulary. Rules use exact tokens,
# never source IDs, section numbers, language labels, or model predictions.
# One comment may explicitly discuss several concerns.
_ALIASES = {
    "Budget and funding": """
        budget budgets funding funds fund grant grants spending expenditure expenses
        cost costs expensive subsidy subsidies taxpayer taxpayers money finance
        बजट खर्च ख़र्च राशि वित्त पैसा पैसे रुपये लागत अनुदान महंगा महँगा सब्सिडी
        kharch kharcha kharche paisa paise rupaye lagat mehenga
    """,
    "Fares and fees": """
        fare fares fee fees charge charges pricing affordable किराया किराये किराए शुल्क कीमत
        kiraya kiraaya kiraye shulk keemat
    """,
    "Timetables and frequency": """
        timetable timetables timing timings schedule schedules frequency departure departures
        arrival arrivals weekday weekdays weekend weekends saturday sunday holidays hourly
        midnight बजे समय समयसारिणी समय-सारणी समयसूची रविवार शनिवार आवृत्ति अंतराल
        samay baje ravivar shanivar
    """,
    "Routes and stops": """
        route routes stops station stations रास्ता रास्ते मार्ग रूट स्टॉप स्टेशन
        raasta rasta raaste maarg
    """,
    "Safety and assistance": """
        safety unsafe lighting streetlights helpline harassment accident accidents
        सुरक्षा असुरक्षित रोशनी रौशनी हेल्पलाइन उत्पीड़न दुर्घटना
        suraksha roshni raushni madad
    """,
    "Accessibility": """
        accessibility wheelchair wheelchairs ramp ramps step-free disability disabilities
        disabled accessible दिव्यांग दिव्यांगों व्हीलचेयर व्हीलचेयरों रैंप रैम्प सुलभता सुगम्यता
        divyang viklang
    """,
    "Eligibility and identification": """
        eligibility eligible visitors residents identification proof permit permits id
        पात्रता पात्र पहचान निवासी प्रमाणपत्र दस्तावेज़ दस्तावेज
        patrata pehchan pahchan niwasi
    """,
    "Reports, audits and voting": """
        audit audits report reports reporting monitoring oversight accountability
        transparency disclosure publish published vote voting
        रिपोर्ट हिसाब निगरानी पारदर्शिता प्रकाशित मतदान जवाबदेही लेखा
        hisaab hisab nigrani matdaan
    """,
    "Maintenance and repairs": """
        repairs repair repairing maintenance upkeep breakdown
        मरम्मत रखरखाव रख-रखाव खराबी marammat rakh-rakhav
    """,
    "Data and privacy": """
        privacy consent confidentiality encryption tracking surveillance authentication
        गोपनीयता निजता सहमति-पत्र gopniyata nijta
    """,
    "Environment": """
        pollution emissions emission climate recycling environment environmental
        प्रदूषण जलवायु पर्यावरण उत्सर्जन कचरा pradushan paryavaran kachra
    """,
}
_BY_WORD: dict[str, set[str]] = {}
for _topic, _words in _ALIASES.items():
    for _word in normalize("NFC", _words).split():
        _BY_WORD.setdefault(_word, set()).add(_topic)


def topic_matches(terms: set[str]) -> dict[str, set[str]]:
    """Matched terms per topic. Absence of a match carries no relevance judgement."""
    found: dict[str, set[str]] = {}
    for term in terms:
        for topic in _BY_WORD.get(term, ()):
            found.setdefault(topic, set()).add(term)
    return found
