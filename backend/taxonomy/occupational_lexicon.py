"""Small bilingual word lists behind the extraction-fidelity checks.

They hold general vocabulary (cuisines, materials, equipment, objects, endings),
never sentences. A word that is missing here only means that the provider's own
wording is kept; add one when English, Romanized and Devanagari forms are clear.
"""

import re
from dataclasses import dataclass

_START = r"(?<![\w\u0900-\u097F])"
_END = r"(?![\w\u0900-\u097F])"
_CASE = r"(?:को|का|की|मा|लाई)?"
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


@dataclass(frozen=True)
class Qualifier:
    english: str  # written into the English name when the provider dropped it
    source: re.Pattern  # the word as users write it, in either script
    covers: re.Pattern  # English wording that already carries the meaning


def _qualifier(english, latin, devanagari="", covers=""):
    forms = [rf"(?:{latin})"] + ([rf"(?:{devanagari}){_CASE}"] if devanagari else [])
    return Qualifier(
        english, re.compile(f"{_START}(?:{'|'.join(forms)}){_END}", re.IGNORECASE),
        re.compile(rf"\b(?:{covers or re.escape(english)})", re.IGNORECASE),
    )


# Words with a common second meaning are left out: "iron" (ironing), "pani"
# (water / also), "bas" (bus / bamboo), "sun" (gold / listen).
QUALIFIERS = (
    # Cuisines and languages
    _qualifier("Nepali", "nepali|nepalese", "नेपाली", "nepal"),
    _qualifier("Newari", "newari|newar|newa", "नेवारी|नेवार", "newa"),
    _qualifier("Thakali", "thakali", "थकाली"),
    _qualifier("Indian", "indian", "इन्डियन|भारतीय"),
    _qualifier("Chinese", "chinese", "चाइनिज|चिनियाँ"),
    _qualifier("Tibetan", "tibetan", "तिब्बती"),
    _qualifier("Italian", "italian", "इटालियन"),
    _qualifier("Thai", "thai", "थाई"),
    _qualifier("Korean", "korean", "कोरियन|कोरियाली"),
    _qualifier("Japanese", "japanese", "जापानी|जापानिज"),
    # Materials
    _qualifier("wooden", "wood|wooden|timber|kath", "काठ", "wood|timber|carpent|joiner"),
    _qualifier("bamboo", "bamboo|baans|bans", "बाँस"),
    _qualifier("marble", "marble|marbal", "मार्बल|संगमरमर"),
    _qualifier("brick", "bricks?|itta|inta", "इँटा|इटा|ईंटा", "brick|mason"),
    _qualifier("stone", "stone|dhunga", "ढुङ्गा|ढुंगा", "stone|rock|mason"),
    _qualifier("steel", "steel", "स्टिल"),
    _qualifier("aluminium", "alumin(?:i)?um", "आल्मुनियम|एल्युमिनियम", "alumin"),
    _qualifier("glass", "glass|kaanch", "काँच|सिसा", "glass|glaz"),
    _qualifier("concrete", "concrete", "कंक्रिट"),
    _qualifier("cement", "cement", "सिमेन्ट"),
    _qualifier("leather", "leather|chhala", "छाला", "leather"),
    _qualifier("silk", "silk|resham", "रेशम|सिल्क"),
    _qualifier("woollen", "wool|woollen|woolen", "ऊन|ऊनी", "wool"),
    # Equipment and vehicles
    _qualifier("sewing", "sewing(?= machine)|silai(?= (?:machine|mesin))", "सिलाइ(?= मेसिन)|सिलाई(?= मेसिन)", "sew|tailor|stitch"),
    _qualifier("forklift", "forklift", "फोर्कलिफ्ट"),
    _qualifier("excavator", "excavator|jcb", "एक्साभेटर|जेसीबी", "excavat|jcb|digger|backhoe"),
    _qualifier("tractor", "tractor", "ट्र्याक्टर"),
    _qualifier("crane", "crane", "क्रेन"),
    _qualifier("truck", "truck", "ट्रक", "truck|lorry"),
    _qualifier("bus", "bus", ""),
    _qualifier("taxi", "taxi", "ट्याक्सी", "taxi|cab"),
    _qualifier("motorcycle", "motorcycles?|motorbikes?|motorcaikal", "मोटरसाइकल", "motor|bike|two.wheel"),
    # Objects, places and states
    _qualifier("house", "house|household|ghar", "घर", "hous|home|domestic|resident|building"),
    _qualifier("wall", "walls?|bhitta", "भित्ता|पर्खाल", "wall"),
    _qualifier("interior", "interior|bhitri", "भित्री", "interior|indoor|inside|inner"),
    _qualifier("exterior", "exterior|bahiri", "बाहिरी", "exterior|outdoor|outside|outer"),
    _qualifier("roof", "roof|roofing|chhana", "छाना", "roof"),
    _qualifier("floor", "floors?|bhuin?", "भुइँ|भुईँ", "floor"),
    _qualifier("window", "windows?|jhyal", "झ्याल", "window"),
    _qualifier("door", "doors?|dhoka", "ढोका", "door"),
    _qualifier("furniture", "furniture", "फर्निचर", "furniture|carpent|cabinet"),
    _qualifier("pipe", "pipes?|paip", "पाइप", "pipe|plumb"),
    _qualifier("tap", "taps?|faucets?|dhara", "धारा", "tap|faucet"),
    _qualifier("leaking", "leak|leaks|leaking|leaky|chuhine", "चुहिने|चुहिएको|चुहावट", "leak"),
)

# Endings and words that name work rather than the person who does it.
_ACTIVITY = (
    r"[a-z]{2,}ing|[a-z]+(?:tion|ment)|repairs?|maintenance|masonry|carpentry|work|service|"
    r"kaam|kam|marmat|jadan|jodan|safai|silai|काम|मर्मत|जडान|सफाइ|सफाई|सिलाइ|सिलाई"
)
_ACTIVITY_RE = re.compile(rf"{_START}(?:{_ACTIVITY})\W*$", re.IGNORECASE)
# A first-person task verb: "garchu", "pakaunchhu", "गर्छु" (not the copula "छु").
_TASK_VERB_RE = re.compile(rf"\b\w{{2,}}(?:chh?|x)u\b|[\u0900-\u097F]{{2,}}छु{_END}", re.IGNORECASE)
_PERSON = (
    r"(?:[a-z]{2,}(?:er|or|ist|ian|man|men|woman|women|person|people)s?|cook|chef|head|guard|nurse|maid|mechanic|mason|"
    r"assistant|attendant|servant|clerk|guide|staff|housekeep\w*|"
    r"mistri|manche|manchhe|manxe|karmi|sikarmi|dakarmi|darji|didi|dai|majdur|\w+wala|"
    r"[\u0900-\u097F]*(?:मिस्त्री|मान्छे|मानिस|कर्मी|दर्जी|चालक|मजदुर|कामदार|वाला))"
)
_PERSON_RE = re.compile(_START + _PERSON + _END, re.IGNORECASE)
# "supervisor of plumbing", "painter (construction)": the person comes first.
_PERSON_FIRST_RE = re.compile(rf"{_START}{_PERSON}{_END}(?:\s+(?:of|in|for)\b|\s*[(,\-])", re.IGNORECASE)


def names_activity(text):
    """Whether a would-be job title is really the name of a task."""
    if _TASK_VERB_RE.search(text):
        return True
    return bool(_ACTIVITY_RE.search(text) and not _PERSON_FIRST_RE.search(text))


def names_person(text):
    return bool(_PERSON_RE.search(text))


# --- Language --------------------------------------------------------------
_NEPALI_WORD_RE = re.compile(
    r"\b(?:malai|mero|hami|hamro|ra|lai|tara|ani|garn[aeu]|gareko|gar(?:chh?|x)u|gar(?:in)?(?:chh?|x)a|"
    r"\w+(?:chh?|x)u|aa?u(?:n?chh?a|xa)|(?!fauna|sauna)\w+aun[aeu]|"
    r"(?:ch+ain?|cha+hin?)(?:chh?|x)a|chahiyo|chahanchu|par(?:chh?|x)a|manche|manchhe|kaam|barsa|barsha|ramro|bhaye|"
    r"hoina|chhaina|aaudaina|audaina|sakdina|gardina|sikna|jann?e|pahile)\b", re.IGNORECASE,
)
# Also words in other languages, so they never overrule an "unknown" answer.
_WEAK_NEPALI_WORD_RE = re.compile(r"\b(?:ma|ko|ho|hu|pani|chh?a|xa)\b", re.IGNORECASE)
# Words that make an English clause. Borrowed nouns and "and" alone do not.
_ENGLISH_CLAUSE_RE = re.compile(
    r"\b(?:I|we|he|she|they|you|my|our|the|am|is|are|was|can|cannot|have|has|do|does|need|needs|who|with|for|but)\b",
    re.IGNORECASE,
)


def resolve_language(text, claimed):
    """Correct a language label that contradicts the script or grammar of ``text``.

    ``ne`` is Devanagari only; ``mixed`` combines Devanagari with Latin words, or
    English clauses with Romanized Nepali ones; Romanized Nepali with borrowed
    English nouns stays ``ne-romanized``. Without evidence the claim is kept.
    """
    latin = re.search(r"[A-Za-z]", text)
    if DEVANAGARI_RE.search(text):
        if claimed == "unknown":
            return claimed
        return "mixed" if latin else "ne"
    if not latin:
        return claimed
    nepali = _NEPALI_WORD_RE.search(text) or (claimed != "unknown" and _WEAK_NEPALI_WORD_RE.search(text))
    english = _ENGLISH_CLAUSE_RE.search(text)
    if nepali:
        return "mixed" if english else "ne-romanized"
    if english and claimed != "unknown":
        return "en"
    return "ne-romanized" if claimed == "ne" else claimed
