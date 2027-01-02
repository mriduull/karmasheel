"""Reduce transfer costs for repeated reads of the public skill catalog."""

from django.middleware.gzip import GZipMiddleware
from django.middleware.http import ConditionalGetMiddleware
from django.utils.cache import patch_vary_headers


class TaxonomyResponseMiddleware(ConditionalGetMiddleware):
    """Revalidate the rendered JSON before spending time compressing it."""

    catalog_views = {
        "taxonomy:categories",
        "taxonomy:subcategories",
        "taxonomy:skills",
        "taxonomy:tree",
    }

    def __init__(self, get_response):
        super().__init__(get_response)
        self.gzip = GZipMiddleware(get_response)

    def process_response(self, request, response):
        if (
            request.method != "GET"
            or response.status_code != 200
            or not request.resolver_match
            or request.resolver_match.view_name not in self.catalog_views
            or response.get("Content-Type", "").split(";")[0] != "application/json"
        ):
            return response

        # Hash the actual representation, so catalog edits take effect immediately.
        # This runs after DRF authentication and throttling, even for a 304.
        patch_vary_headers(response, ("Accept-Encoding",))
        response = super().process_response(request, response)
        # A single weak validator covers gzip, identity and their 304 responses.
        if response.get("ETag", "").startswith('"'):
            response["ETag"] = "W/" + response["ETag"]
        return self.gzip.process_response(request, response)
