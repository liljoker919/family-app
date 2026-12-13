"""#432 — a tablet or screen paired to a family as a wall display.

A display isn't a person and never holds a login. A parent adds one and gets
a short pairing code; the tablet trades the code for its own long-lived
token (a cookie), and only the /display/ views accept that token. Deleting
the row revokes it: the tablet is sent back to the pairing screen on its
next refresh.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

# No 0/O, 1/I/L: easy to read off a phone and type on a tablet.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
PAIRING_TTL = timedelta(minutes=15)
# Per family; keeps a forgotten "add display" loop from piling up rows.
MAX_DEVICES = 10


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def normalize_code(code):
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


class DisplayDevice(models.Model):
    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="display_devices")
    name = models.CharField(max_length=60)
    # Set while waiting to be paired; cleared once used.
    pairing_code = models.CharField(max_length=CODE_LENGTH, blank=True, db_index=True)
    pairing_expires_at = models.DateTimeField(null=True, blank=True)
    # SHA-256 of the tablet's token; the token itself is only ever in its cookie.
    token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    paired_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.name} ({self.account})"

    @property
    def is_paired(self):
        return bool(self.token_hash)

    @property
    def code_is_live(self):
        return bool(self.pairing_code) and self.pairing_expires_at is not None \
            and self.pairing_expires_at > timezone.now()

    def new_code(self):
        """A fresh pairing code, valid for PAIRING_TTL. Unique among live codes."""
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            if not DisplayDevice.objects.filter(pairing_code=code, pairing_expires_at__gt=timezone.now()).exists():
                break
        self.pairing_code = code
        self.pairing_expires_at = timezone.now() + PAIRING_TTL
        return code

    def pair(self):
        """Use up the code and issue the tablet's token. Returns the raw token
        (for the cookie); only its hash is stored. Re-pairing a device issues
        a new token, which signs out whichever screen had the old one."""
        raw = secrets.token_urlsafe(32)
        self.token_hash = hash_token(raw)
        self.pairing_code = ""
        self.pairing_expires_at = None
        self.paired_at = self.last_seen_at = timezone.now()
        self.save(update_fields=["token_hash", "pairing_code", "pairing_expires_at", "paired_at", "last_seen_at"])
        return raw

    @classmethod
    def for_code(cls, code):
        code = normalize_code(code)
        if len(code) != CODE_LENGTH:
            return None
        return cls.objects.select_related("account").filter(
            pairing_code=code, pairing_expires_at__gt=timezone.now(),
        ).first()

    @classmethod
    def for_token(cls, raw):
        if not raw:
            return None
        return cls.objects.select_related("account").filter(token_hash=hash_token(raw)).first()
