"""Small bilingual word lists behind the extraction-fidelity checks.

They hold general vocabulary (cuisines, materials, equipment, objects, endings),
never sentences. Where the evidence is ambiguous, or a word is missing here, the
provider's own answer is kept.
"""

import re
from dataclasses import dataclass

_START = r"(?<![\w\u0900-\u097F])"
_END = r"(?![\w\u0900-\u097F])"
_CASE = r"(?:को|का|की|मा|लाई)?"
# Letters only: Devanagari digits and punctuation do not show a language.
DEVANAGARI_RE = re.compile(r"[\u0904-\u0939\u0958-\u0961\u0972-\u097F]")


@dataclass(frozen=True)
class Qualifier:
    english: str
    source: re.Pattern  # the meaning as users write it, in either script
    claims: re.Pattern  # the same meaning in an English skill name


def _qualifier(english, latin, devanagari="", claims=""):
    """One meaning. Every form must be a synonym, translation, spelling or inflection.

    A form is evidence that the text states this meaning, so a broader or narrower
    word, a related tool, material or activity, or a word with another common
    meaning must not be listed. Leaving a form out only means manual review.
    """
    forms = [rf"(?:{latin})"] + ([rf"(?:{devanagari}){_CASE}"] if devanagari else [])
    return Qualifier(
        english, re.compile(f"{_START}(?:{'|'.join(forms)}){_END}", re.IGNORECASE),
        re.compile(rf"\b(?:{claims or re.escape(english)})\b", re.IGNORECASE),
    )


# Left out for a second meaning: "iron" (ironing), "pani" (water, also), "bas" (bus,
# bamboo), "sun" (gold, listen), "chhala" (leather, skin), "sisa" (glass, lead),
# "nal" (tap, pipe), "kal" (tap, machine), "bike" (motorcycle, bicycle), "cab" (taxi,
# driver's cabin), "uni" (woollen, they), "inside"/"bhitra" (interior, a place).
_D = r"[\u0900-\u097F]*"
NATIONALITIES = (
    _qualifier("Nepali", "nepali|nepalese", "नेपाली", "nepali|nepalese"),
    _qualifier("Newari", "newari|newar|newa", "नेवारी|नेवार", "newari?|newa"),
    _qualifier("Thakali", "thakali", "थकाली"),
    _qualifier("Indian", "indian", "इन्डियन|भारतीय"),
    _qualifier("Chinese", "chinese", "चाइनिज|चिनियाँ"),
    _qualifier("Tibetan", "tibetan", "तिब्बती"),
    _qualifier("Italian", "italian", "इटालियन"),
    _qualifier("Thai", "thai", "थाई|थाइ"),
    _qualifier("Korean", "korean", "कोरियन|कोरियाली"),
    _qualifier("Japanese", "japanese", "जापानी|जापानिज"),
)
MATERIALS = (
    _qualifier("wooden", "wood|wooden|timber|kath|lakdi", "काठ|लकडी", "wood|wooden|timber"),
    _qualifier("bamboo", "bamboo|baans|bans", "बाँस"),
    _qualifier("marble", "marble|marbal", "मार्बल|संगमरमर"),
    _qualifier("brick", "bricks?|bricklaying|itta|inta", "इँटा|इटा|ईंटा", "bricks?|bricklaying"),
    _qualifier("stone", "stones?|dhunga", "ढुङ्गा|ढुंगा", "stones?"),
    _qualifier("steel", "steel", "स्टिल|इस्पात"),
    _qualifier("aluminium", "alumin(?:i)?um|almuniam", "आल्मुनियम|आलमुनियम|एल्युमिनियम", "alumin(?:i)?um"),
    _qualifier("glass", "glass|kaanch", "काँच"),
    _qualifier("concrete", "concrete", "कंक्रिट"),
    _qualifier("cement", "cement|simenti", "सिमेन्ट|सिमेन्टी"),
    _qualifier("leather", "leather", "लेदर"),
    _qualifier("silk", "silk|resham|reshmi", "रेशम|रेशमी|सिल्क"),
    _qualifier("woollen", "wool|woollen|woolen|oon", "ऊन|ऊनी", "wool|woollen|woolen"),
)
LEAKING = (
    _qualifier("leaking", r"leak|leaks|leaking|leaky|leaked|leakages?|chuh[ei]\w*|chuha(?:wa|u)t", rf"चुहि{_D}|चुहावट|लिक",
               "leak|leaks|leaking|leaky|leaked|leakages?"),
)
_SEWING = (
    _qualifier("sewing", "(?:sewing|stitching|silai|silaune)(?= (?:machines?|mesin))", "(?:सिलाइ|सिलाई|सिलाउने)(?= मेसिन)",
               "(?:sewing|stitching)(?= machine)"),
)
QUALIFIERS = (
    *NATIONALITIES, *MATERIALS, *LEAKING, *_SEWING,
    # Equipment and vehicles
    _qualifier("forklift", "forklifts?|fork lift", "फोर्कलिफ्ट|फोर्क लिफ्ट", "forklifts?"),
    _qualifier("excavator", "excavators?", "एक्साभेटर|स्काभेटर", "excavators?"),
    _qualifier("JCB", "jcb", "जेसीबी"),
    _qualifier("backhoe", "backhoes?", claims="backhoes?"),
    _qualifier("bulldozer", "bulldozers?|dozers?", "डोजर|बुलडोजर", "bulldozers?|dozers?"),
    _qualifier("tractor", "tractors?|tyakter", "ट्र्याक्टर|ट्याक्टर", "tractors?"),
    _qualifier("crane", "cranes?", "क्रेन", "cranes?"),
    _qualifier("truck", "trucks?|lorry|lorries", "ट्रक|लरी", "trucks?|lorry|lorries"),
    _qualifier("bus", "bus|buses", "बस", "bus|buses"),
    _qualifier("taxi", "taxis?", "ट्याक्सी", "taxis?"),
    _qualifier("car", "cars?", "कार", "cars?"),
    _qualifier("motorcycle", "motorcycles?|motorbikes?|motorcaikal", "मोटरसाइकल|मोटर साइकल|बाइक", "motorcycles?|motorbikes?"),
    # Places, surfaces and building parts
    _qualifier("house", "houses?|households?|homes?|domestic|residential|ghar|gharelu|gharayasi", "घर|घरेलु|घरायसी",
               "houses?|households?|homes?|domestic|residential"),
    _qualifier("wall", "walls?|bhitta|parkhal", "भित्ता|पर्खाल", "walls?"),
    _qualifier("interior", r"interior|inner|bhitri|bhitra(?= ko\b)", "भित्री|भित्रको"),
    _qualifier("indoor", "indoor|bhitri", "भित्री"),
    _qualifier("exterior", r"exterior|outer|bahiri|bahira(?= ko\b)", "बाहिरी|बाहिरको"),
    _qualifier("outdoor", "outdoor|bahiri", "बाहिरी"),
    _qualifier("roof", "roofs?|roofing|chhana|chhano", "छाना|छानो", "roofs?|roofing"),
    _qualifier("floor", "floors?|flooring|bhuin?", "भुइँ|भुईँ|फ्लोर", "floors?|flooring"),
    _qualifier("window", "windows?|jhyal", "झ्याल", "windows?"),
    _qualifier("door", "doors?|dhoka|dailo", "ढोका|दैलो", "doors?"),
    _qualifier("furniture", "furniture", "फर्निचर"),
    _qualifier("cabinet", "cabinets?", "क्याबिनेट", "cabinets?"),
    _qualifier("pipe", "pipes?|piping|pipework|paip", "पाइप", "pipes?|piping|pipework"),
    _qualifier("tap", "taps?|faucets?|dhara|tuti", "धारा|धारो|टुटी", "taps?|faucets?"),
    # Food and technique
    _qualifier("fish", "fish|machha|maachha", "माछा"),
    _qualifier("tandoor", "tandoori?", "तन्दुर|तन्दुरी", "tandoori?"),
    _qualifier("grilled", "grill|grilled|grilling", "ग्रिल", "grill|grilled|grilling"),
    _qualifier("spray", "spray|spraying", "स्प्रे", "spray|spraying"),
)


def _head(latin, devanagari, english):
    return rf"(?:(?:{latin}){_END}|(?:{devanagari}){_CASE}{_END})", re.compile(rf"\b(?:{english})\b", re.IGNORECASE)


_TAP = _head("taps?|faucets?|dhara", "धारा", "taps?|faucets?")
_PIPE = _head("pipes?|paip", "पाइप", "pipes?")
_ROOF = _head("roofs?|chhana", "छाना", "roofs?")
# The only pairs whose attachment and meaning are clear when the first word stands
# directly before the second. A nationality describes food here, not its cook or
# eater. Each entry: qualifiers, the noun as written, the noun in the English name.
ATTACHED = (
    (NATIONALITIES, *_head("food|foods|cuisine|dishes|meals|khana", "खाना", "food|foods|cuisine|dish|dishes|meal|meals")),
    *((MATERIALS, *head) for head in (
        _head("doors?|dhoka", "ढोका", "doors?"), _head("windows?|jhyal", "झ्याल", "windows?"),
        _head("floors?|bhuin?", "भुइँ|भुईँ", "floors?"), _head("walls?|bhitta", "भित्ता", "walls?"),
        _head("furniture", "फर्निचर", "furniture"), _ROOF, _PIPE,
    )),
    *((LEAKING, *head) for head in (_TAP, _PIPE, _ROOF)),
    (_SEWING, *_head("machines?|mesin", "मेसिन", "machines?")),
)
# After a nationality, these say who is served or what is spoken, not a cuisine.
PEOPLE = (
    r"(?:child(?:ren)?|kids?|people|persons?|customers?|clients?|guests?|famil(?:y|ies)|students?|workers?|men|women|"
    r"boys?|girls?|patients?|tourists?|employers?|owners?|friends?|babies|baby|baccha\w*|bachcha\w*|manche\w*|manchhe\w*|"
    r"grahak\w*|bidyarthi\w*|pahuna\w*|pariwar\w*|(?:बच्चा|ग्राहक|मान्छे|मानिस|विद्यार्थी|पाहुना|परिवार|केटाकेटी)[\u0900-\u097F]*)"
)
_CUISINE = "(?:" + "|".join(q.source.pattern for q in NATIONALITIES) + ")"
# Words that make a nationality a cuisine. Not "cook" (a person) or "kitchen" (a place).
_FOOD = (
    r"(?:foods?|cuisines?|dish(?:es)?|meals?|curry|curries|momos?|snacks?|sweets?|bread|breakfast|lunch|dinner|recipes?|"
    r"style|cooking|khana\w*|khaja|parikar|pakau\w+|(?:खाना|खाजा|परिकार|पकाउ)[\u0900-\u097F]*)"
)
_FOOD_ADJECTIVE = r"(?:traditional|authentic|fast|street|home|homemade|local|special|spicy|vegetarian|veg|mitho|मिठो)"
# "Nepali food", "Nepali ra Indian khana", "Chinese fast food", or "cook Nepali".
CUISINE_GROUP_RE = re.compile(
    rf"{_CUISINE}(?:\s*(?:,|/|and\b|or\b|ra\b|र(?=\s))\s*{_CUISINE})*(?:\s+{_FOOD_ADJECTIVE})?\s+{_FOOD}{_END}"
    rf"|{_START}(?:cook|cooks|cooking|khana)\s+(?:{_FOOD_ADJECTIVE}\s+)?{_CUISINE}\W*$", re.IGNORECASE,
)
COOKING_RE = re.compile(r"\b(?:cook\w*|foods?|cuisines?|dish(?:es)?|meals?|chef)\b", re.IGNORECASE)

# Endings and words that name work rather than the person who does it.
_ACTIVITY = (
    r"[a-z]{2,}ing|[a-z]+(?:tion|ment)|repairs?|maintenance|masonry|carpentry|work|service|"
    r"kaam|kam|marmat|jadan|jodan|safai|silai|काम|मर्मत|जडान|सफाइ|सफाई|सिलाइ|सिलाई"
)
_ACTIVITY_RE = re.compile(rf"{_START}(?:{_ACTIVITY})\W*$", re.IGNORECASE)
# A first-person task verb: "garchu", "pakaunchhu", "गर्छु"; not "chhu" or "hunchhu" (am).
_TASK_VERB_RE = re.compile(
    rf"\b(?!hun?chh?u\b)\w{{2,}}(?:chh?|x)u\b|(?<![\u0900-\u097F])(?!हुन्छु)[\u0900-\u097F]{{2,}}छु{_END}", re.IGNORECASE,
)
# Things whose names end like a person's ("water pipe fitting", "computer repair").
_THINGS = (
    r"water|paper|computer|sewer|timber|leather|rubber|silver|copper|power|mortar|motor|door|floor|interior|exterior|indoor|"
    r"outdoor|tractor|generator|boiler|container|cooler|counter|flower|border|elevator|mixer|trailer|scooter|number|order|cover|"
    r"layer|river|color|labor|refrigerator|printer|transformer|breaker|shutter|plaster|poster|summer|winter|other|over|under|"
    r"after|for|or|her|customer|consumer|women|men|children"
)
_PERSON_RE = re.compile(
    rf"{_START}(?!(?:{_THINGS})s?{_END})"
    r"(?:[a-z]+(?:er|or|ist|ian)s?|[a-z]*(?:man|men|woman|women|person|people)|cook|chef|head|guard|nurse|maid|mechanic|mason|"
    r"assistant|attendant|servant|clerk|guide|staff|operative|representative|coach|in[ -]?charge|responsible|"
    r"mistri|manche|manchhe|manxe|karmi|sikarmi|dakarmi|darji|didi|dai|majdur|thekedar|chaukidar|kisan|\w+wala|"
    r"[\u0900-\u097F]*(?:मिस्त्री|मान्छे|मानिस|कर्मी|दर्जी|चालक|मजदुर|कामदार|वाला|ठेकेदार|चौकीदार|किसान|प्लम्बर|इन्चार्ज))" + _END,
    re.IGNORECASE,
)
# "driver ko kaam garchu" states a job even though it contains a task verb.
_WORK_AS_RE = re.compile(r"\bko\s+k(?:aa|a)m\b|को\s+काम", re.IGNORECASE)


def names_person(text):
    return bool(_PERSON_RE.search(text))


def names_activity(text):
    """Whether a would-be job title clearly names a task and no person."""
    if _TASK_VERB_RE.search(text):
        return not (_WORK_AS_RE.search(text) and names_person(text))
    return bool(_ACTIVITY_RE.search(text) and not names_person(text))


# --- Language --------------------------------------------------------------
# Verb forms show Nepali grammar on their own.
_NEPALI_VERB_RE = re.compile(
    r"\b(?:\w+(?:chh?|x)u|garn[aeu]|gareko|gar(?:in)?(?:chh?|x)a|aa?u(?:n?chh?a|xa)|(?!fauna|sauna)\w+aun[aeu]|"
    r"cha+h?in?(?:chh?|x)a|chahiyo|chahanchu|par(?:chh?|x)a|hoina|chhaina|aaudaina|audaina|sakdina|gardina|sikna|bhaye)\b",
    re.IGNORECASE,
)
# One of these can be a name or a word of another language; two different ones cannot.
_NEPALI_PARTICLE_RE = re.compile(
    r"\b(?:ma|malai|mero|hami|hamro|ra|ko|lai|tara|ani|pani|ho|hu|chh?a|xa|manche|manchhe|kaam|barsa|barsha|ramro|jann?e|pahile)\b",
    re.IGNORECASE,
)
_ENGLISH_SUBJECT_RE = re.compile(r"\b(?:I|we|he|she|they|you)\s+([a-z']+)", re.IGNORECASE)
_ENGLISH_VERB_RE = re.compile(r"\b(?:am|is|are|was|were|can|cannot|must|should|will|have|has|do|does|needs?)\b", re.IGNORECASE)
_ENGLISH_FUNCTION_RE = re.compile(
    r"\b(?:I|we|he|she|they|you|my|our|the|an|who|with|for|but|and|of|in|to|not)\b", re.IGNORECASE,
)


def _distinct(pattern, text):
    return len({match.casefold() for match in pattern.findall(text)})


def resolve_language(text, claimed):
    """Correct a language label only where the text clearly contradicts it.

    ``ne`` is Devanagari only; ``mixed`` combines Devanagari with Latin words, or
    English clauses with Romanized Nepali ones; Romanized Nepali with borrowed
    English words stays ``ne-romanized``. Ambiguous text keeps the claim.
    """
    latin = re.search(r"[A-Za-z]", text)
    if DEVANAGARI_RE.search(text):
        if claimed == "unknown":
            return claimed
        return "mixed" if latin else "ne"
    if not latin:
        return claimed
    verb = _NEPALI_VERB_RE.search(text)
    particles = _distinct(_NEPALI_PARTICLE_RE, text)
    clause = any(
        not _NEPALI_VERB_RE.fullmatch(word) and not _NEPALI_PARTICLE_RE.fullmatch(word)
        for word in _ENGLISH_SUBJECT_RE.findall(text)
    )
    verbs, function_words = _distinct(_ENGLISH_VERB_RE, text), _distinct(_ENGLISH_FUNCTION_RE, text)
    if verb or (particles >= 2 and claimed != "unknown"):
        if clause:
            return "mixed"
        # An English verb, or several function words, may be a clause; one is not.
        if claimed == "mixed" and (verbs or function_words >= 2):
            return claimed
        return "ne-romanized"
    if claimed == "unknown":
        return claimed
    english = clause or verbs or function_words >= 2
    if english and (not particles or claimed == "ne"):
        return "en"
    return "ne-romanized" if claimed == "ne" else claimed
