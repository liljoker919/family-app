from django import forms

from calendar_events.recurrence import WEEKDAY_CODES
from core.models import FamilyMember
from property.models import MaintenanceProject

from .models import FamilyTask, TaskComment

_INPUT = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm "
    "shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)
_SELECT = (
    "mt-1 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm "
    "shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)


class FamilyTaskForm(forms.ModelForm):
    recurrence_weekdays = forms.MultipleChoiceField(
        choices=[(c, c.title()) for c in WEEKDAY_CODES],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="On",
    )

    class Meta:
        model = FamilyTask
        fields = [
            "title", "description", "status", "priority",
            "assigned_member", "due_date",
            "recurrence", "recurrence_interval", "recurrence_weekdays", "recurrence_until",
            "maintenance_project",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "What needs to get done?"}),
            "description": forms.Textarea(attrs={"class": _INPUT, "rows": 3, "placeholder": "Optional details…"}),
            "status": forms.Select(attrs={"class": _SELECT}),
            "priority": forms.Select(attrs={"class": _SELECT}),
            "assigned_member": forms.Select(attrs={"class": _SELECT}),
            "due_date": forms.DateInput(attrs={"class": _INPUT, "type": "date"}, format="%Y-%m-%d"),
            "recurrence": forms.Select(attrs={"class": _SELECT}),
            "recurrence_interval": forms.NumberInput(attrs={"class": _INPUT, "min": 1, "max": 99}),
            "recurrence_until": forms.DateInput(attrs={"class": _INPUT, "type": "date"}, format="%Y-%m-%d"),
            "maintenance_project": forms.Select(attrs={"class": _SELECT}),
        }
        labels = {
            "assigned_member": "Assigned to",
            "recurrence": "Repeat",
            "recurrence_interval": "Every",
            "recurrence_until": "Stop repeating after",
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Scoped to the family: kids without a login can be assigned too, and
        # nobody outside the account shows up in the list.
        # request.account can be a lazy wrapper around None for a user with
        # no family yet; offer nothing rather than filter on it.
        members = FamilyMember.objects.filter(account=account) if account else FamilyMember.objects.none()
        projects = (
            MaintenanceProject.objects.filter(prop__account=account) if account else MaintenanceProject.objects.none()
        )
        self.fields["assigned_member"].queryset = members
        self.fields["assigned_member"].empty_label = "— Unassigned —"
        self.fields["maintenance_project"].queryset = projects
        self.fields["maintenance_project"].empty_label = "— None —"
        self.fields["recurrence_interval"].required = False

    def clean_recurrence_interval(self):
        value = self.cleaned_data.get("recurrence_interval") or 1
        if not 1 <= value <= 99:
            raise forms.ValidationError("Enter a number from 1 to 99.")
        return value

    def clean(self):
        cleaned = super().clean()
        recurrence = cleaned.get("recurrence")
        if not recurrence:
            cleaned.update(recurrence_interval=1, recurrence_weekdays=[], recurrence_until=None)
            return cleaned
        due = cleaned.get("due_date")
        if not due:
            # The due date anchors the repeat — there's nothing to roll forward from.
            self.add_error("due_date", "A repeating task needs a due date.")
            return cleaned
        if recurrence == "weekly":
            if not cleaned.get("recurrence_weekdays"):
                cleaned["recurrence_weekdays"] = [WEEKDAY_CODES[due.weekday()]]
        else:
            cleaned["recurrence_weekdays"] = []
        until = cleaned.get("recurrence_until")
        if until and until < due:
            self.add_error("recurrence_until", "This can't be before the due date.")
        return cleaned

    def save(self, commit=True):
        task = super().save(commit=False)
        # Keep the legacy User column in step until it's dropped (#425).
        task.assigned_to = task.assigned_member.user if task.assigned_member else None
        if commit:
            task.save()
        return task


class TaskCommentForm(forms.ModelForm):
    class Meta:
        model = TaskComment
        fields = ["body"]
        widgets = {
            "body": forms.Textarea(attrs={
                "class": _INPUT,
                "rows": 2,
                "placeholder": "Add a note…",
            }),
        }
        labels = {"body": ""}
