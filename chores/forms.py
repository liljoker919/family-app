from django import forms

from calendar_events.recurrence import WEEKDAY_CODES
from core.models import FamilyMember

from .models import Chore

_INPUT = ("block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
          "focus:border-brand-terracotta focus:outline-none focus:ring-1 focus:ring-brand-terracotta")
WEEKDAY_CHOICES = [(c, c.capitalize()) for c in WEEKDAY_CODES]


class ChoreForm(forms.ModelForm):
    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES, widget=forms.CheckboxSelectMultiple, required=False, label="Days",
    )

    class Meta:
        model = Chore
        fields = ["title", "emoji", "assignees", "repeat", "weekdays", "start_date", "end_date", "is_active"]
        labels = {"assignees": "Who does it", "repeat": "Repeats", "start_date": "Starts",
                  "end_date": "Ends (optional)", "is_active": "Show on the chart"}
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Feed the dog"}),
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "🐶", "maxlength": 8}),
            "assignees": forms.CheckboxSelectMultiple,
            "repeat": forms.RadioSelect,
            "start_date": forms.DateInput(attrs={"class": _INPUT, "type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"class": _INPUT, "type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignees"].queryset = (
            FamilyMember.objects.filter(account=account).order_by("sort_order", "id")
            if account else FamilyMember.objects.none()
        )
        self.fields["assignees"].label_from_instance = lambda m: f"{m.emoji} {m.name}".strip()
        if self.instance.pk:
            self.fields["weekdays"].initial = self.instance.weekdays

    def clean(self):
        cleaned = super().clean()
        repeat = cleaned.get("repeat")
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if repeat == Chore.REPEAT_WEEKLY and not cleaned.get("weekdays"):
            if start:
                cleaned["weekdays"] = [WEEKDAY_CODES[start.weekday()]]
            else:
                self.add_error("weekdays", "Pick at least one day.")
        if repeat != Chore.REPEAT_WEEKLY:
            cleaned["weekdays"] = []
        if repeat == Chore.REPEAT_ONCE:
            cleaned["end_date"] = None
        elif start and end and end < start:
            self.add_error("end_date", "The end date can't be before the start date.")
        return cleaned

    def save(self, commit=True):
        self.instance.weekdays = self.cleaned_data.get("weekdays") or []
        return super().save(commit=commit)
