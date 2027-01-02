"""Preview or generate bounded, review-only local-to-ESCO suggestions."""

import json

from django.core.management.base import BaseCommand, CommandError

from taxonomy.esco_services import search_esco_skills
from taxonomy.gemini_provider import GeminiProvider, GeminiProviderError
from taxonomy.models import LocalSkillEscoMapping, SkillTag


class Command(BaseCommand):
    help = "Preview bounded ESCO candidates or ask Gemini to suggest reviewable mappings"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=10)
        parser.add_argument("--after-id", type=int, default=0)
        parser.add_argument("--execute-live", action="store_true")
        parser.add_argument("--report")

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 25:
            raise CommandError("--limit must be between 1 and 25.")
        queryset = (
            SkillTag.objects.filter(pk__gt=options["after_id"], is_active=True)
            .exclude(esco_mappings__isnull=False)
            .select_related("subcategory__category")
            .prefetch_related("aliases")
            .order_by("pk")[: options["limit"]]
        )
        provider = GeminiProvider()
        report = []
        created = 0
        for local in queryset:
            phrases = [local.name, *(alias.phrase for alias in local.aliases.all())]
            candidates_by_uri = {}
            for phrase in phrases:
                for candidate in search_esco_skills(phrase, limit=5):
                    candidates_by_uri[candidate.concept_uri] = candidate
            candidates = list(candidates_by_uri.values())[:10]
            item = {
                "local_skill_id": local.pk,
                "local_skill": local.name,
                "context": f"{local.subcategory.category.name} / {local.subcategory.name}",
                "candidate_count": len(candidates),
                "candidates": [
                    {"identifier": candidate.concept_uri, "label": candidate.preferred_label}
                    for candidate in candidates
                ],
                "status": "preview",
            }
            if options["execute_live"] and candidates:
                try:
                    selection = provider.disambiguate(
                        local.name,
                        item["candidates"],
                        context=item["context"],
                    )
                except GeminiProviderError as exc:
                    item["status"] = exc.code
                else:
                    selected = candidates_by_uri.get(selection.selected_identifier)
                    if selected is None or selection.relation == "none":
                        item["status"] = "no_suitable_mapping"
                    else:
                        _mapping, was_created = LocalSkillEscoMapping.objects.get_or_create(
                            local_skill=local,
                            esco_skill=selected,
                            defaults={
                                "status": LocalSkillEscoMapping.Status.SUGGESTED,
                                "mapping_type": selection.relation,
                                "suggestion_source": LocalSkillEscoMapping.SuggestionSource.GEMINI,
                                "match_method": "gemini_bounded_candidates",
                                "evidence": selection.rationale,
                            },
                        )
                        created += int(was_created)
                        item["status"] = "suggested" if was_created else "preserved_existing"
                        item["selected_identifier"] = selected.concept_uri
                        item["relation"] = selection.relation
            report.append(item)
        payload = {
            "mode": "live" if options["execute_live"] else "preview",
            "after_id": options["after_id"],
            "processed": len(report),
            "created": created,
            "next_after_id": report[-1]["local_skill_id"] if report else options["after_id"],
            "items": report,
        }
        rendered = json.dumps(payload, indent=2, ensure_ascii=False)
        if options["report"]:
            from pathlib import Path
            Path(options["report"]).write_text(rendered + "\n", encoding="utf-8")
        self.stdout.write(rendered)
