"""Offline check of typed skill phrases: normalization and local E5 retrieval.

Reads ``taxonomy/data/skill_terms_ne_dev.json``: development examples by the
author of the Nepali aliases, not independent evidence of accuracy. Calls no
provider, and writes nothing to the database.
"""

import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from taxonomy.embeddings.config import EmbeddingConfig
from taxonomy.embeddings.errors import EmbeddingError
from taxonomy.models import SkillAlias, SkillTag
from taxonomy.services import SkillMatcher, normalize_skill_phrase, preprocess_skill_phrase

DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "data" / "skill_terms_ne_dev.json"
TOP = 5


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
        parser.add_argument("--index-dir", help="Embedding index directory. Without it, retrieval is not measured.")
        parser.add_argument("--output", help="Write every result to this JSON file.")

    def handle(self, *args, **options):
        data = json.loads(Path(options["dataset"]).read_text(encoding="utf-8"))
        cases = data["cases"]
        known = set(SkillTag.objects.filter(is_active=True).values_list("name", flat=True))
        unknown = {case["expected"] for case in cases} - known - {None}
        if unknown:
            raise CommandError(f"Not in the taxonomy: {', '.join(sorted(unknown))}")
        aliases = {preprocess_skill_phrase(phrase) for phrase in SkillAlias.objects.values_list("phrase", flat=True)}

        retrieved, encode_ms, search_ms = self._retrieve(cases, options["index_dir"])
        rows, match_ms = [], []
        for case, found in zip(cases, retrieved):
            started = time.perf_counter()
            matcher = SkillMatcher()  # as one request does
            result = normalize_skill_phrase(case["text"], matcher=matcher, record_unmatched=False)
            match_ms.append((time.perf_counter() - started) * 1000)
            name = result.skill.name if result.skill else None
            expected = case["expected"]
            outcome = "correct" if name == expected else "unresolved" if name is None else "wrong"
            rows.append({
                **case, "matched": name, "method": result.method, "outcome": outcome,
                "is_alias": preprocess_skill_phrase(case["text"]) in aliases,
                "suggested": [skill.name for skill, _ in matcher.suggestions(case["text"], limit=TOP)],
                "retrieved": found,
            })

        self.stdout.write(f"{len(rows)} development cases ({sum(r['is_alias'] for r in rows)} are aliases word for word)")
        self.stdout.write("language/kind: cases | correct unresolved wrong | E5 recall@1 @3 @5 | in suggestions")
        groups = defaultdict(list)
        for row in rows:
            groups[row["language"], row["kind"]].append(row)
            groups[row["language"], "ALL"].append(row)
            groups["all", "ALL"].append(row)
        for key in sorted(groups):
            group = groups[key]
            counts = [sum(row["outcome"] == outcome for row in group) for outcome in ("correct", "unresolved", "wrong")]
            wanted = [row for row in group if row["expected"]]
            recall = "-"
            if wanted and options["index_dir"]:
                recall = " ".join(f"{sum(r['expected'] in r['retrieved'][:k] for r in wanted) / len(wanted):.2f}" for k in (1, 3, 5))
            offered = f"{sum(r['expected'] in r['suggested'] for r in wanted)}/{len(wanted)}" if wanted else "-"
            self.stdout.write(f"  {'/'.join(key)}: {len(group)} | {' '.join(map(str, counts))} | {recall} | {offered}")
        for row in rows:
            if row["outcome"] == "wrong":
                self.stdout.write(self.style.WARNING(f"  wrong: {row['text']} -> {row['matched']} (expected {row['expected']})"))
        self.stdout.write(f"Median time: matching {statistics.median(match_ms):.1f} ms per phrase, new matcher each time" + (
            f"; E5 encoding {statistics.median(encode_ms):.1f} ms, index search {statistics.median(search_ms):.2f} ms"
            if options["index_dir"] else ""))
        if options["output"]:
            Path(options["output"]).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    def _retrieve(self, cases, index_dir):
        if not index_dir:
            return [[] for _ in cases], [], []
        from taxonomy.embeddings.index import load_index, search_by_script
        from taxonomy.embeddings.service import get_service

        config = EmbeddingConfig.from_settings().replace(index_dir=Path(index_dir), local_files_only=True)
        found, encode_ms, search_ms = [], [], []
        try:
            index, service = load_index(config, "local_skill"), get_service(config, force=True)
            service.embed_query("warm-up")
            for case in cases:
                started = time.perf_counter()
                vector = service.embed_query(case["text"])
                encoded = time.perf_counter()
                [candidates] = search_by_script(index, [case["text"]], vector[None, :], top_k=TOP)
                encode_ms.append((encoded - started) * 1000)
                search_ms.append((time.perf_counter() - encoded) * 1000)
                found.append([candidate.display_name for candidate in candidates])
        except EmbeddingError as exc:
            raise CommandError(str(exc)) from exc
        return found, encode_ms, search_ms
