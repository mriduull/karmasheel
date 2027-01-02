from django.apps import AppConfig


class RecommendationsConfig(AppConfig):
    name = 'recommendations'

    def ready(self):
        from . import services, signals  # noqa: F401

        services.validate_recommendation_settings()
