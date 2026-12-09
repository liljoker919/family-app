from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone

from core.models import FamilyMember

from .models import CalendarEvent, ExternalCalendarFeed, is_allowed_ical_host, normalize_ical_url
from .recurrence import WEEKDAY_CODES, get_zone, to_wall

_INPUT = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)
_TEXTAREA = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)


class CalendarEventForm(forms.ModelForm):
    """Add/edit an event, including its repeat rule (#424).

    Start/end are entered as wall-clock times *in the event's timezone*:
    Django parses the naive datetime-local input in the server's default
    timezone, so clean() re-reads that wall-clock time in the chosen zone,
    and __init__ shows existing values the same way.

    Pass `occurrence=(date, start, end)` when editing one occurrence of a
    repeating event: the form then shows that occurrence's times and asks
    which occurrences the change applies to (`scope`).
    """

    ENDS_NEVER = "never"
    ENDS_ON = "on"
    ENDS_AFTER = "after"
    ENDS_CHOICES = [(ENDS_NEVER, "Never"), (ENDS_ON, "On date"), (ENDS_AFTER, "After")]

    SCOPE_ONE = "one"
    SCOPE_FOLLOWING = "following"
    SCOPE_ALL = "all"
    SCOPE_CHOICES = [
        (SCOPE_ONE, "This event"),
        (SCOPE_FOLLOWING, "This and following events"),
        (SCOPE_ALL, "All events"),
    ]

    recurrence_weekdays = forms.MultipleChoiceField(
        choices=CalendarEvent.WEEKDAY_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="On",
    )
    ends = forms.ChoiceField(
        choices=ENDS_CHOICES,
        initial=ENDS_NEVER,
        widget=forms.RadioSelect,
        required=False,
    )
    scope = forms.ChoiceField(choices=SCOPE_CHOICES, widget=forms.RadioSelect, required=False)

    class Meta:
        model = CalendarEvent
        fields = [
            "title", "members", "notes", "start", "end", "all_day", "timezone",
            "recurrence", "recurrence_interval", "recurrence_weekdays", "recurrence_until", "recurrence_count",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "Event title"}),
            "members": forms.CheckboxSelectMultiple,
            "notes": forms.Textarea(attrs={"class": _TEXTAREA, "rows": 3, "placeholder": "Optional notes…"}),
            "start": forms.DateTimeInput(
                attrs={"class": _INPUT, "type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "end": forms.DateTimeInput(
                attrs={"class": _INPUT, "type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "all_day": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500"}
            ),
            "timezone": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. America/New_York"}),
            "recurrence": forms.Select(attrs={"class": _INPUT}),
            "recurrence_interval": forms.NumberInput(attrs={"class": _INPUT, "min": 1, "max": 99}),
            "recurrence_until": forms.DateInput(attrs={"class": _INPUT, "type": "date"}, format="%Y-%m-%d"),
            "recurrence_count": forms.NumberInput(attrs={"class": _INPUT, "min": 1, "max": 999, "placeholder": "e.g. 10"}),
        }
        labels = {
            "members": "Who's going",
            "recurrence": "Repeat",
            "recurrence_interval": "Every",
            "recurrence_until": "End date",
            "recurrence_count": "Occurrences",
        }

    def __init__(self, *args, occurrence=None, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.occurrence = occurrence
        # #427 — only this family's members; a lazy-None account offers none.
        self.fields["members"].queryset = (
            FamilyMember.objects.filter(account=account) if account else FamilyMember.objects.none()
        )
        self.fields["recurrence_interval"].required = False
        instance = self.instance
        zone = get_zone(instance.timezone if instance.pk else self.initial.get("timezone") or instance.timezone)

        if occurrence is not None:
            _, occ_start, occ_end = occurrence
            self.initial["start"] = to_wall(occ_start, zone)
            self.initial["end"] = to_wall(occ_end, zone) if occ_end else None
            self.fields["scope"].required = True
            self.initial.setdefault("scope", self.SCOPE_ONE)
        elif instance.pk:
            self.initial["start"] = to_wall(instance.start, zone)
            if instance.end:
                self.initial["end"] = to_wall(instance.end, zone)

        if instance.pk:
            if instance.recurrence_until:
                self.initial.setdefault("ends", self.ENDS_ON)
            elif instance.recurrence_count:
                self.initial.setdefault("ends", self.ENDS_AFTER)

    def clean_timezone(self):
        name = (self.cleaned_data.get("timezone") or "").strip()
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValidationError("Enter a timezone like America/New_York.")
        return name

    def clean_recurrence_interval(self):
        value = self.cleaned_data.get("recurrence_interval") or 1
        if not 1 <= value <= 99:
            raise ValidationError("Enter a number from 1 to 99.")
        return value

    def clean(self):
        cleaned = super().clean()
        zone_name = cleaned.get("timezone")
        if zone_name:
            zone = ZoneInfo(zone_name)
            # Re-read the entered wall-clock time in the event's timezone.
            for field in ("start", "end"):
                value = cleaned.get(field)
                if value is not None:
                    cleaned[field] = to_wall(value, timezone.get_current_timezone()).replace(tzinfo=zone)
        else:
            zone = None

        start, end = cleaned.get("start"), cleaned.get("end")
        if start and end and end < start:
            self.add_error("end", "End must be after the start.")

        if self.occurrence is not None and cleaned.get("scope") == self.SCOPE_ONE:
            # A one-off edit never repeats on its own.
            cleaned["recurrence"] = ""

        recurrence = cleaned.get("recurrence")
        if not recurrence:
            cleaned.update(recurrence_interval=1, recurrence_weekdays=[], recurrence_until=None, recurrence_count=None)
            return cleaned

        if recurrence == CalendarEvent.RECURRENCE_WEEKLY:
            if not cleaned.get("recurrence_weekdays") and start and zone:
                cleaned["recurrence_weekdays"] = [WEEKDAY_CODES[to_wall(start, zone).weekday()]]
        else:
            cleaned["recurrence_weekdays"] = []

        ends = cleaned.get("ends") or self.ENDS_NEVER
        if ends == self.ENDS_ON:
            until = cleaned.get("recurrence_until")
            if not until:
                self.add_error("recurrence_until", "Pick the date the event stops repeating.")
            elif start and zone and until < to_wall(start, zone).date():
                self.add_error("recurrence_until", "The end date can't be before the event starts.")
            cleaned["recurrence_count"] = None
        elif ends == self.ENDS_AFTER:
            count = cleaned.get("recurrence_count")
            if not count or not 1 <= count <= 999:
                self.add_error("recurrence_count", "Enter a number from 1 to 999.")
            cleaned["recurrence_until"] = None
        else:
            cleaned["recurrence_until"] = None
            cleaned["recurrence_count"] = None
        return cleaned


class ExternalCalendarFeedForm(forms.ModelForm):
    # A plain CharField, not the model's URLField: that would reject an
    # iCloud webcal:// link before clean_ical_url could convert it (#440).
    ical_url = forms.CharField(max_length=500)

    class Meta:
        model = ExternalCalendarFeed
        fields = ["provider", "ical_url", "member"]
        widgets = {
            "provider": forms.Select(attrs={"class": _INPUT}),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = (
            FamilyMember.objects.filter(account=account) if account else FamilyMember.objects.none()
        )
        self.fields["member"].empty_label = "Whole family"

    def clean_ical_url(self):
        # #355 — this URL gets fetched server-side, so it's restricted to the
        # actual calendar providers this feature supports rather than
        # accepting any URL (SSRF shape otherwise: a feed URL could point at
        # an internal service or cloud metadata endpoint).
        url = normalize_ical_url(self.cleaned_data["ical_url"])
        try:
            URLValidator(schemes=["https"])(url)
        except ValidationError:
            raise ValidationError("That doesn't look like a calendar link. Copy the full link from your calendar's settings.")
        if not is_allowed_ical_host(url):
            raise ValidationError(
                "That doesn't look like a Google, Outlook, iCloud or Yahoo calendar link. "
                "Use the shareable iCal/ICS link from your calendar's own settings."
            )
        return url
