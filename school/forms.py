from django import forms

from core.forms import _UsernamePasswordMixin

from .models import Assignment, Course, Student

_INPUT = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)
_SELECT = (
    "mt-1 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)
_TEXTAREA = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = ["name", "school_name", "grade_level"]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Maya"}),
            "school_name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Lincoln High School"}),
            "grade_level": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. 10th Grade"}),
        }


class CourseForm(forms.ModelForm):
    meeting_days = forms.MultipleChoiceField(
        choices=Course.MEETING_DAY_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = Course
        fields = [
            "name", "color", "instructor", "room",
            "meeting_days", "start_time", "end_time", "term",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. AP Chemistry"}),
            "color": forms.TextInput(attrs={"class": _INPUT, "type": "color"}),
            "instructor": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Ms. Rivera"}),
            "room": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Room 204"}),
            "start_time": forms.TimeInput(attrs={"class": _INPUT, "type": "time"}),
            "end_time": forms.TimeInput(attrs={"class": _INPUT, "type": "time"}),
            "term": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Fall 2026"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["meeting_days"].initial = self.instance.meeting_days


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = [
            "title", "description", "type", "status",
            "due_date", "due_time", "estimated_minutes",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Chapter 5 Problem Set"}),
            "description": forms.Textarea(attrs={"class": _TEXTAREA, "rows": 3, "placeholder": "Additional notes…"}),
            "type": forms.Select(attrs={"class": _SELECT}),
            "status": forms.Select(attrs={"class": _SELECT}),
            "due_date": forms.DateInput(attrs={"class": _INPUT, "type": "date"}),
            "due_time": forms.TimeInput(attrs={"class": _INPUT, "type": "time"}),
            "estimated_minutes": forms.NumberInput(attrs={"class": _INPUT, "min": 0, "placeholder": "e.g. 30"}),
        }


class GiveAccessForm(_UsernamePasswordMixin, forms.Form):
    """#407 — a parent sets a username + password directly for a kid, since
    a Student doesn't have their own email the way an invited adult does.
    Mirrors InvitedSignupForm exactly (same shared validation mixin)."""

    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "Choose a username"}),
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )
    consent = forms.BooleanField(
        required=True,
        error_messages={"required": "Please tick the box to agree before creating a login."},
    )
