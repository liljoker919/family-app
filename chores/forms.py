from django import forms

from calendar_events.recurrence import WEEKDAY_CODES
from core.models import FamilyMember

from .models import Chore, Reward, Routine, RoutineStep

_INPUT = ("block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
          "focus:border-brand-terracotta focus:outline-none focus:ring-1 focus:ring-brand-terracotta")
WEEKDAY_CHOICES = [(c, c.capitalize()) for c in WEEKDAY_CODES]


class ChoreForm(forms.ModelForm):
    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES, widget=forms.CheckboxSelectMultiple, required=False, label="Days",
    )

    class Meta:
        model = Chore
        fields = ["title", "emoji", "stars", "assignees", "repeat", "weekdays", "start_date", "end_date", "is_active"]
        labels = {"stars": "Stars for doing it","assignees": "Who does it", "repeat": "Repeats", "start_date": "Starts",
                  "end_date": "Ends (optional)", "is_active": "Show on the chart"}
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Feed the dog"}),
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "🐶", "maxlength": 8}),
            "stars": forms.NumberInput(attrs={"class": _INPUT, "min": 0, "max": 100}),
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
        self.fields["stars"].required = False  # blank means the usual 1 star
        if self.instance.pk:
            self.fields["weekdays"].initial = self.instance.weekdays

    def clean_stars(self):
        stars = self.cleaned_data.get("stars")
        return 1 if stars is None else stars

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


class RewardForm(forms.ModelForm):
    class Meta:
        model = Reward
        fields = ["title", "emoji", "cost", "is_active"]
        labels = {"title": "Reward", "cost": "Stars it costs", "is_active": "Kids can ask for it"}
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Pick the movie"}),
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "🍿", "maxlength": 8}),
            "cost": forms.NumberInput(attrs={"class": _INPUT, "min": 1}),
        }

    def clean_cost(self):
        cost = self.cleaned_data["cost"]
        if cost < 1:
            raise forms.ValidationError("A reward costs at least 1 star.")
        return cost


def parse_steps(text):
    """One step per line; a leading emoji ("🪥 Brush teeth") becomes the icon."""
    steps = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-*•").strip()
        if not line:
            continue
        emoji, title = "", line
        first, _, rest = line.partition(" ")
        if rest.strip() and len(first) <= 8 and not any(ch.isalnum() for ch in first):
            emoji, title = first, rest.strip()
        steps.append((emoji, title[:100]))
    return steps


class RoutineForm(forms.ModelForm):
    weekdays = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES, widget=forms.CheckboxSelectMultiple, required=False, label="Days",
        help_text="Leave all unticked for every day.",
    )
    steps = forms.CharField(
        label="Steps", widget=forms.Textarea(attrs={
            "class": _INPUT, "rows": 7, "placeholder": "🛁 Bath\n🪥 Brush teeth\n👕 Pajamas on\n📖 Story"}),
        help_text="One step per line, in order. Start a line with an emoji to give it an icon.",
    )

    class Meta:
        model = Routine
        fields = ["title", "emoji", "member", "time_of_day", "weekdays", "celebrate", "is_active"]
        labels = {"title": "Routine", "member": "Whose routine", "time_of_day": "When",
                  "celebrate": "Celebrate when every step is done", "is_active": "Show it"}
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Bedtime"}),
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "🌙", "maxlength": 8}),
            "member": forms.RadioSelect,
            "time_of_day": forms.RadioSelect,
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = (
            FamilyMember.objects.filter(account=account).order_by("sort_order", "id")
            if account else FamilyMember.objects.none()
        )
        self.fields["member"].empty_label = None
        self.fields["member"].label_from_instance = lambda m: f"{m.emoji} {m.name}".strip()
        if self.instance.pk:
            self.fields["weekdays"].initial = self.instance.weekdays
            self.fields["steps"].initial = "\n".join(str(s) for s in self.instance.steps.all())

    def clean_steps(self):
        steps = parse_steps(self.cleaned_data.get("steps"))
        if not steps:
            raise forms.ValidationError("Add at least one step.")
        if len(steps) > 30:
            raise forms.ValidationError("That's a lot of steps — keep it to 30 or fewer.")
        return steps

    def clean_weekdays(self):
        days = self.cleaned_data.get("weekdays") or []
        return [] if len(days) == 7 else days

    def save(self, commit=True):
        self.instance.weekdays = self.cleaned_data.get("weekdays") or []
        routine = super().save(commit=commit)
        if commit:
            self.save_steps(routine)
        return routine

    def save_steps(self, routine):
        """Keep steps whose title didn't change (so today's ticks survive an
        edit), add new ones, drop removed ones, and store the new order."""
        existing = {}
        for step in routine.steps.all():
            existing.setdefault(step.title.lower(), []).append(step)
        keep = []
        for order, (emoji, title) in enumerate(self.cleaned_data["steps"]):
            matches = existing.get(title.lower())
            if matches:
                step = matches.pop(0)
                step.title, step.emoji, step.sort_order = title, emoji, order
                step.save(update_fields=["title", "emoji", "sort_order"])
            else:
                step = RoutineStep.objects.create(routine=routine, title=title, emoji=emoji, sort_order=order)
            keep.append(step.pk)
        routine.steps.exclude(pk__in=keep).delete()
