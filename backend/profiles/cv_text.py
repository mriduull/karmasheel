"""The words of the CV in each language it can be made in.

Only headings, labels and generated sentences are translated. Names, addresses and
anything else a person wrote are shown as written. The Nepali text is a draft: see
docs/NEPALI_TERMINOLOGY.md.
"""

import re

ENGLISH, NEPALI = "en", "ne"
CV_LANGUAGES = (ENGLISH, NEPALI)
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

LABELS = {
    ENGLISH: {
        "title": "CV",
        "no_address": "Location not provided",
        "summary": "Professional Summary",
        "contact": "Contact",
        "phone": "Phone",
        "verification": "Contact verification",
        "verified": "Verified",
        "unverified": "Unverified",
        "skills": "Skills",
        "no_skills": "No standardized skills recorded yet.",
        "work": "Work Details",
        "experience": "Experience",
        "rating": "Average rating",
        "not_rated": "Not rated yet",
        "availability": "Availability",
        "available": "Available for work",
        "unavailable": "Not currently available",
        "wage": "Expected wage",
        "radius": "Preferred travel radius",
    },
    NEPALI: {
        "title": "सीभी",
        "no_address": "ठेगाना राखिएको छैन",
        "summary": "छोटो परिचय",
        "contact": "सम्पर्क",
        "phone": "फोन",
        "verification": "सम्पर्कको जाँच",
        "verified": "प्रमाणित",
        "unverified": "अझै प्रमाणित छैन",
        "skills": "सीप",
        "no_skills": "अहिलेसम्म सीप राखिएको छैन।",
        "work": "कामको विवरण",
        "experience": "अनुभव",
        "rating": "औसत रेटिङ",
        "not_rated": "अहिलेसम्म रेटिङ आएको छैन",
        "availability": "काम गर्न सक्ने समय",
        "available": "अहिले काम गर्न सक्ने",
        "unavailable": "अहिले काम गर्न नसक्ने",
        "wage": "चाहेको ज्याला",
        "radius": "काममा जान सक्ने दूरी",
    },
}


def text_language(text):
    """The language to declare for stored text, so that screen readers pronounce it."""
    return NEPALI if _DEVANAGARI.search(str(text or "")) else ENGLISH


def taxonomy_name(record, language):
    """The name of a skill or subcategory. English if it has no Nepali name."""
    return (language == NEPALI and record.name_ne) or record.name


def years(count, language):
    if language == NEPALI:
        return f"{count} वर्ष"
    return f"{count} {'year' if count == 1 else 'years'}"


def rating(average, count, language):
    if average is None:
        return LABELS[language]["not_rated"]
    if language == NEPALI:
        return f"5 मध्ये {average} ({count} वटा रेटिङ)"
    return f"{average}/5 from {count} {'rating' if count == 1 else 'ratings'}"


def wage(amount, language):
    return f"{'रु.' if language == NEPALI else 'NPR'} {amount}"


def distance(kilometres, language):
    return f"{kilometres} {'किमि' if language == NEPALI else 'km'}"


def join_names(names, language):
    # Nepali skill names often contain "र" (and), so only commas separate them clearly.
    if language == NEPALI or len(names) < 2:
        return ", ".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def summary(*, experience_years, field, skill_names, is_available, language):
    """The professional summary. It says only what the arguments say.

    ``field`` is the name of the subcategory of most of the worker's skills, or
    ``None``. Nepali gives names after a colon, never with an ending, so that any
    name fits, also an English one.
    """
    if language == NEPALI:
        parts = [f"{years(experience_years, language)}को अनुभव भएको कामदार।" if experience_years > 0 else "कामदार।"]
        if experience_years > 0 and field:
            parts.append(f"कामको क्षेत्र: {field}।")
        if skill_names:
            parts.append(f"जानेका काम: {join_names(skill_names, language)}।")
        parts.append("अहिले काम गर्न सक्ने।" if is_available else "अहिले नयाँ काम गर्न नसक्ने।")
        return " ".join(parts)

    sentence = "Worker"
    if experience_years > 0:
        sentence += f" with {years(experience_years, language)} of experience"
        if field:
            sentence += f" in {field.lower()} work"
    if skill_names:
        sentence += f", skilled in {join_names(skill_names, language)}"
    return sentence + (
        ", currently available for work." if is_available else ", currently not available for new work."
    )
