from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Photo


@receiver(post_delete, sender=Photo)
def delete_photo_files(sender, instance, **kwargs):
    """Remove the files with the row, including when a whole family account
    is deleted (the cascade sends this per photo). After commit, so a delete
    that rolls back never leaves a row pointing at a missing file."""
    names = [(f.storage, f.name) for f in (instance.image, instance.thumbnail) if f]

    def _delete():
        for storage, name in names:
            storage.delete(name)

    transaction.on_commit(_delete)
