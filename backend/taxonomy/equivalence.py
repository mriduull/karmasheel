"""Deterministic limits on a provider's "equivalent".

The provider may call a candidate equivalent although it leaves out a stated detail
or names another task. These checks can only lower such a claim, never raise one.
They compare names and definitions of the taxonomy, without a similarity score.
"""

import re

from .contextual_validation import is_stated_qualifier
from .occupational_lexicon import QUALIFIERS
from .services import preprocess_skill_phrase

# Words that name no task, object or detail.
_EMPTY = frozenset(
    "a an and at by for from in into my of off on onto or our out some the their to up with "
    "activity duty job method service skill task technique work".split()
)
# Different tasks on the same object. "Fix" is left out: it can mean repair or install.
_ACTIONS = {
    word: number for number, group in enumerate((
        "repair mend restore maintain maintenance", "replace replacement", "install installation fit fitment mount",
        "remove removal dismantle uninstall", "clean wash", "sell sale", "buy purchase", "inspect inspection", "teach instruct",
    )) for word in group.split()
}
_EXAMPLES_RE = re.compile(r"\b(?:such as|for example|e\.g\.|including)[\s,:]+([^.;]+)", re.IGNORECASE)


def _stem(word):
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith(("ches", "shes", "sses", "xes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    for ending in ("ing", "ed"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            break
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


_EMPTY_STEMS = frozenset(map(_stem, _EMPTY))
_ACTION_STEMS = {_stem(word): group for word, group in _ACTIONS.items()}


def content_words(text):
    """Word stems that carry meaning, in no order: "washing dishes" is "wash the dishes"."""
    return frozenset(map(_stem, preprocess_skill_phrase(text).split())) - _EMPTY_STEMS


def _actions(*names):
    return {_ACTION_STEMS[word] for name in names for word in content_words(name) if word in _ACTION_STEMS}


def limit_equivalence(source, label, other_names=(), definition="", *, is_knowledge=False):
    """The relation that evidence allows for a claimed equivalence of two skills.

    ``source`` is the English task name; ``label``, ``other_names`` and ``definition``
    describe the candidate, and ``is_knowledge`` says that ESCO calls it a body of
    knowledge. Returns "equivalent" if nothing speaks against it. An extra word that is
    not a recognized detail does not: "fit water pipes" is pipe fitting.
    """
    stated = content_words(source)
    names = (label, *other_names)
    if not stated or any(content_words(name) == stated for name in names):
        return "equivalent"
    for examples in _EXAMPLES_RE.findall(definition):
        if any(content_words(part) == stated for part in re.split(r",|\bor\b|\band\b", examples)):
            return "broader"  # The definition gives the task as one example.
    if is_knowledge:
        return "related"  # Knowing about a field is not doing one of its tasks.
    described = " ".join((*names, definition))
    if any(is_stated_qualifier(q, source) and not q.source.search(described) for q in QUALIFIERS):
        # "Ironing" for "silk sari ironing"; "replace faucets" for "leaking tap repair".
        return "broader" if content_words(label) < stated else "related"
    actions, offered = _actions(source), _actions(*names)
    return "related" if actions and offered and not actions & offered else "equivalent"


def limit_occupation_equivalence(source, label):
    """An occupation is equivalent only under its preferred label.

    ESCO's alternative labels are looser: "child caretaker" is one of "au pair",
    which adds living with a host family abroad.
    """
    return "equivalent" if content_words(source) and content_words(source) == content_words(label) else "related"
