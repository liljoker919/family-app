from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        from . import invitation_handlers, signals, stripe_handlers  # noqa: F401
        from .history import history_models, purge_instance_history

        # Deleted records take their history with them (Privacy Policy). Connected
        # here, after simple-history's own post_delete receivers, so it also
        # removes the "-" row simple-history writes for the delete itself.
        from django.db.models.signals import post_delete

        for model, _history in history_models():
            post_delete.connect(purge_instance_history, sender=model,
                                dispatch_uid=f"purge_history_{model._meta.label_lower}")
