import json
from io import StringIO
from tempfile import NamedTemporaryFile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .models import Category, SkillAlias, SkillTag, Subcategory


def _trade(name):
    return {
        "name": name,
        "skills": [{
            "name": " House\t  Wiring ",
            "aliases": [{"phrase": "   Ghar\n Wiring ", "language": "NE_ROMANIZED"}],
        }],
    }


class SeedTaxonomyNormalizationTests(TestCase):
    def seed(self, *trades):
        data = {"categories": [{"name": " Home   Services ", "subcategories": list(trades)}]}
        with NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8") as file:
            json.dump(data, file)
            file.flush()
            call_command("seed_taxonomy", file=file.name, stdout=StringIO())

    def test_case_and_whitespace_preserve_ids_and_skip_redundant_writes(self):
        category = Category.objects.create(name="home services")
        subcategory = Subcategory.objects.create(category=category, name="electrical repairs")
        skill = SkillTag.objects.create(subcategory=subcategory, name="house wiring", is_active=False)
        alias = SkillAlias.objects.create(skill=skill, phrase="ghar wiring")
        self.seed(_trade(" Electrical  Repairs "))

        for row in (category, subcategory, skill, alias):
            row.refresh_from_db()
        self.assertEqual(category.name, "Home Services")
        self.assertEqual(subcategory.name, "Electrical Repairs")
        self.assertEqual(skill.name, "House Wiring")
        self.assertTrue(skill.is_active)
        self.assertEqual(alias.phrase, "Ghar Wiring")
        self.assertEqual(alias.language, SkillAlias.Language.NE_ROMANIZED)
        self.assertEqual(alias.skill_id, skill.pk)

        with CaptureQueriesContext(connection) as queries:
            self.seed(_trade(" Electrical  Repairs "))
        statements = [query["sql"].split()[0].upper() for query in queries]
        self.assertEqual(statements.count("SELECT"), 4)
        self.assertTrue({"INSERT", "UPDATE", "DELETE"}.isdisjoint(statements))

    def test_same_skill_name_in_another_trade_cannot_take_an_existing_alias(self):
        self.seed(_trade("Electrical Repairs"))
        alias = SkillAlias.objects.get()
        owner_id = alias.skill_id

        with self.assertRaisesRegex(CommandError, "belongs to skill ID"):
            self.seed(_trade("Automotive Repairs"))

        alias.refresh_from_db()
        self.assertEqual(alias.skill_id, owner_id)
        self.assertFalse(Subcategory.objects.filter(name="Automotive Repairs").exists())
        self.assertEqual(SkillTag.objects.count(), 1)

    def test_file_cannot_assign_one_alias_to_two_trades_with_identical_skill_names(self):
        with self.assertRaisesRegex(CommandError, "assigned to both"):
            self.seed(_trade("Electrical Repairs"), _trade("Automotive Repairs"))
        self.assertFalse(Category.objects.exists())
