from django.apps import AppConfig


class DisplayConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "display"
    verbose_name = "Wall display"

    def ready(self):
        from . import signals  # noqa: F401
