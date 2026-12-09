from datetime import date

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, UpdateView

from core.mixins import AccountScopedMixin, AccountStampMixin, get_scoped_object_or_404

from .forms import FamilyTaskForm, TaskCommentForm
from .models import FamilyTask, TaskComment, _PRIORITY_ORDER
from .recurrence import spawn_next


def _board_context(account):
    if not account:
        base_qs = FamilyTask.objects.none()
    else:
        base_qs = FamilyTask.objects.filter(account=account).select_related("assigned_to", "assigned_member").prefetch_related("comments")
    today = date.today()

    def _sort_key(t):
        return (_PRIORITY_ORDER.get(t.priority, 99), t.due_date or date.max)

    return {
        "todo_tasks": sorted(base_qs.filter(status="TODO"), key=_sort_key),
        "in_progress_tasks": sorted(base_qs.filter(status="IN_PROGRESS"), key=_sort_key),
        "completed_tasks": list(base_qs.filter(status="COMPLETED").order_by("-pk")),
        "today": today,
    }


class TaskBoardView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, "tasks/task_board.html", _board_context(request.account))


class TaskDetailView(LoginRequiredMixin, AccountScopedMixin, DetailView):
    model = FamilyTask
    template_name = "tasks/task_detail.html"
    context_object_name = "task"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["comment_form"] = TaskCommentForm()
        context["today"] = date.today()
        return context


class _TaskFormMixin:
    form_class = FamilyTaskForm
    template_name = "tasks/task_form.html"
    success_url = reverse_lazy("tasks:board")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        # Marking a repeating task Completed from the edit form rolls it
        # forward exactly like the board's "Done" button (#425).
        spawn_next(self.object)
        return response


class TaskCreateView(LoginRequiredMixin, _TaskFormMixin, AccountStampMixin, CreateView):
    model = FamilyTask


class TaskUpdateView(LoginRequiredMixin, AccountScopedMixin, _TaskFormMixin, UpdateView):
    model = FamilyTask


class TaskDeleteView(LoginRequiredMixin, AccountScopedMixin, DeleteView):
    model = FamilyTask
    template_name = "tasks/task_confirm_delete.html"
    success_url = reverse_lazy("tasks:board")


@login_required
def change_status(request, pk):
    task = get_scoped_object_or_404(FamilyTask, request.account, pk=pk)
    if request.method == "POST":
        new_status = request.POST.get("status")
        valid = {s for s, _ in FamilyTask.STATUS_CHOICES}
        if new_status in valid:
            task.status = new_status
            task.save(update_fields=["status"])
            spawn_next(task)

    is_htmx = request.headers.get("HX-Request") == "true"
    if is_htmx:
        if request.POST.get("partial") == "dashboard":
            from core.dashboard_data import _priority_tasks  # noqa: PLC0415

            return render(
                request, "core/_priority_tasks.html",
                {"priority_tasks": _priority_tasks(request.account), "today": date.today()},
            )
        return render(request, "tasks/_board.html", _board_context(request.account))

    # Lets the dashboard's task widget (#325) post here and land back on
    # /dashboard/ instead of always bouncing to the full task board.
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("tasks:board")


@login_required
def add_comment(request, pk):
    task = get_scoped_object_or_404(FamilyTask, request.account, pk=pk)
    if request.method == "POST":
        form = TaskCommentForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.task = task
            comment.author = request.user
            comment.save()
    return redirect("tasks:task_detail", pk=pk)
