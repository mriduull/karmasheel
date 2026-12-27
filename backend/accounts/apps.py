from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'accounts'

    def ready(self):
        from config.admin_language import translate_model_names

        translate_model_names()
