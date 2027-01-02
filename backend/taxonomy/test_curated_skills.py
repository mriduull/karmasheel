"""Regression checks for the locally curated skill names and aliases."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from .models import SkillTag
from .services import SkillMatcher, normalize_skill_phrase, preprocess_skill_phrase


class CuratedSkillTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_taxonomy", stdout=StringIO())

    def test_reordering_words_does_not_cross_curated_skill_boundaries(self):
        # The seeder checks literal duplicates. Check permutations too, across
        # all categories, since workers can search without selecting a trade.
        owners = {}
        for skill in SkillTag.objects.prefetch_related("aliases"):
            phrases = [skill.name, *(alias.phrase for alias in skill.aliases.all())]
            for phrase in phrases:
                words = tuple(sorted(preprocess_skill_phrase(phrase).split()))
                with self.subTest(phrase=phrase):
                    self.assertEqual(owners.setdefault(words, skill), skill)

    def test_wiring_options_reflect_the_seeded_trade_and_handle_ambiguous_input(self):
        matcher = SkillMatcher()
        for phrase in ("wiring ghar", "wiring at house"):
            result = normalize_skill_phrase(phrase, matcher=matcher, record_unmatched=False)
            self.assertEqual(result.skill.name, "House Wiring")
            self.assertEqual(result.method, "token_match")
            options = [skill.name for skill, score in matcher.suggestions(phrase)]
            self.assertEqual(options[0], "House Wiring")
            self.assertIn("Commercial Wiring", options)
            self.assertIn("Electrical Panel Wiring", options)
            self.assertNotIn("Wall Painting", options)

        broad = normalize_skill_phrase("wiring", matcher=matcher)
        self.assertIsNone(broad.skill)
        # Several wiring skills fit equally well, so none of them leads.
        self.assertIsNone(broad.candidate)
        options = matcher.suggestions("wiring")
        self.assertEqual(options[0][1], options[1][1])
        self.assertIn("Wiring", options[0][0].name)
        self.assertNotIn("Ironing", [s.name for s, _ in matcher.suggestions("wiring")])

        ambiguous = normalize_skill_phrase("handling counter cash", matcher=matcher)
        self.assertIsNone(ambiguous.skill)
        options = matcher.suggestions("handling counter cash")
        self.assertEqual({s.name for s, _ in options[:2]}, {
            "Cash Handling At Counter", "Cash Register Handling",
        })

    def test_local_and_english_aliases_map_to_the_correct_trade(self):
        examples = [
            ("Electrical", "Commercial Wiring", "office wiring", "pasal wiring"),
            ("Plumbing", "Water Pump Repair", "water motor repair", "pani ko motor marmat"),
            ("Cleaning", "Water Tank Cleaning", "water tank scrubbing", "pani tanki safai"),
            ("Restaurant Cooking", "Momo Preparation", "momo making", "momo banaune"),
            ("Field Crops & Irrigation", "Rice Transplanting", "paddy planting", "dhan ropne"),
            ("Tyres & Wheels", "Tyre Puncture Repair", "flat tire repair", "tyre ko puncture banaune"),
            ("Mobile Phone Repair", "Phone Screen Replacement", "mobile display change", "mobile ko screen ferne"),
        ]
        matcher = SkillMatcher()
        for trade, name, english, nepali in examples:
            for phrase in (english, nepali):
                with self.subTest(phrase=phrase):
                    match = normalize_skill_phrase(phrase, record_unmatched=False, matcher=matcher)
                    self.assertEqual(match.method, "exact_alias")
                    self.assertEqual(match.skill.name, name)
                    self.assertEqual(match.skill.subcategory.name, trade)
