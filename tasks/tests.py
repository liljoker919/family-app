from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from tasks.forms import FamilyTaskForm
from tasks.models import FamilyTask, TaskComment
from tasks.recurrence import next_due, spawn_next

User = get_user_model()


class ChangeStatusTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="testuser", password="testpass")
        self.account = FamilyAccount.objects.create(name="Task Family", slug="task-family-1", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="testuser", password="testpass")
        self.task = FamilyTask.objects.create(
            account=self.account, title="Test Task", status="TODO", priority="medium"
        )

    def _post(self, status, htmx=False):
        headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}
        return self.client.post(
            reverse("tasks:change_status", kwargs={"pk": self.task.pk}),
            {"status": status},
            **headers,
        )

    def test_valid_status_update_persists(self):
        self._post("IN_PROGRESS")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "IN_PROGRESS")

    def test_todo_to_completed_in_one_step(self):
        self._post("COMPLETED")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "COMPLETED")

    def test_invalid_status_is_ignored(self):
        self._post("INVALID")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "TODO")

    def test_empty_status_is_ignored(self):
        self._post("")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "TODO")

    def test_htmx_request_returns_200_with_board_template(self):
        response = self._post("IN_PROGRESS", htmx=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "tasks/_board.html")

    def test_htmx_dashboard_partial_returns_priority_tasks_template(self):
        """#370 — the dashboard's checkbox posts with partial=dashboard
        instead of always getting the full board back."""
        response = self.client.post(
            reverse("tasks:change_status", kwargs={"pk": self.task.pk}),
            {"status": "COMPLETED", "partial": "dashboard"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/_priority_tasks.html")
        self.assertNotContains(response, self.task.title)  # now COMPLETED, excluded from priority_tasks

    def test_regular_post_redirects_to_board(self):
        response = self._post("IN_PROGRESS")
        self.assertRedirects(response, reverse("tasks:board"))

    def test_unauthenticated_redirects_to_login(self):
        self.client.logout()
        response = self._post("IN_PROGRESS")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


class AddCommentTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="testuser", password="testpass")
        self.account = FamilyAccount.objects.create(name="Task Family", slug="task-family-2", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="testuser", password="testpass")
        self.task = FamilyTask.objects.create(
            account=self.account, title="Test Task", status="TODO", priority="medium"
        )

    def test_creates_comment_linked_to_task(self):
        self.client.post(
            reverse("tasks:add_comment", kwargs={"pk": self.task.pk}),
            {"body": "Great work!"},
        )
        comment = TaskComment.objects.get(task=self.task)
        self.assertEqual(comment.body, "Great work!")

    def test_comment_author_is_logged_in_user(self):
        self.client.post(
            reverse("tasks:add_comment", kwargs={"pk": self.task.pk}),
            {"body": "Nice job"},
        )
        comment = TaskComment.objects.get(task=self.task)
        self.assertEqual(comment.author, self.user)

    def test_redirects_to_task_detail(self):
        response = self.client.post(
            reverse("tasks:add_comment", kwargs={"pk": self.task.pk}),
            {"body": "Test"},
        )
        self.assertRedirects(
            response,
            reverse("tasks:task_detail", kwargs={"pk": self.task.pk}),
        )

    def test_unauthenticated_redirects_to_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("tasks:add_comment", kwargs={"pk": self.task.pk}),
            {"body": "Test"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


class TaskBoardViewTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="boarduser", password="pass")
        self.account = FamilyAccount.objects.create(name="Board Family", slug="board-family", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="boarduser", password="pass")
        FamilyTask.objects.create(account=self.account, title="Buy groceries", status="TODO", priority="medium")
        FamilyTask.objects.create(account=self.account, title="Fix leak", status="IN_PROGRESS", priority="high")
        FamilyTask.objects.create(account=self.account, title="Paint fence", status="COMPLETED", priority="low")

    def test_board_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("tasks:board"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_board_returns_200_with_full_template(self):
        response = self.client.get(reverse("tasks:board"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "tasks/task_board.html")

    def test_board_context_contains_three_column_keys(self):
        response = self.client.get(reverse("tasks:board"))
        for key in ("todo_tasks", "in_progress_tasks", "completed_tasks"):
            self.assertIn(key, response.context)

    def test_tasks_routed_into_correct_status_columns(self):
        response = self.client.get(reverse("tasks:board"))
        self.assertEqual(len(response.context["todo_tasks"]), 1)
        self.assertEqual(response.context["todo_tasks"][0].title, "Buy groceries")
        self.assertEqual(len(response.context["in_progress_tasks"]), 1)
        self.assertEqual(response.context["in_progress_tasks"][0].title, "Fix leak")
        self.assertEqual(len(response.context["completed_tasks"]), 1)


def _family(username, slug):
    from core.models import FamilyAccount, FamilyMember, FamilyMembership  # noqa: PLC0415

    user = User.objects.create_user(username=username, password="pass", first_name=username.title())
    account = FamilyAccount.objects.create(name=f"{username} family", slug=slug, owner=user)
    FamilyMembership.objects.create(account=account, user=user, role="owner")
    adult = FamilyMember.objects.get(account=account, user=user)  # created by core.signals
    kid = FamilyMember.objects.create(account=account, name="Sam", is_kid=True)
    return user, account, adult, kid


class NextDueTest(TestCase):
    """#425 — date math for rolling a repeating task forward."""

    def _task(self, **kw):
        defaults = {"recurrence": "weekly", "recurrence_interval": 1, "recurrence_weekdays": [], "recurrence_until": None}
        defaults.update(kw)
        return FamilyTask(title="t", **defaults)

    def test_weekly_rolls_one_week(self):
        task = self._task(due_date=date(2027, 1, 4))  # Monday
        self.assertEqual(next_due(task, today=date(2027, 1, 4)), date(2027, 1, 11))

    def test_weekly_on_several_days_goes_to_next_listed_day(self):
        task = self._task(due_date=date(2027, 1, 5), recurrence_weekdays=["tue", "thu"])  # Tuesday
        self.assertEqual(next_due(task, today=date(2027, 1, 5)), date(2027, 1, 7))
        task.due_date = date(2027, 1, 7)
        self.assertEqual(next_due(task, today=date(2027, 1, 7)), date(2027, 1, 12))

    def test_every_other_week_keeps_its_rhythm_across_days(self):
        task = self._task(due_date=date(2027, 1, 7), recurrence_interval=2, recurrence_weekdays=["tue", "thu"])
        self.assertEqual(next_due(task, today=date(2027, 1, 7)), date(2027, 1, 19))

    def test_daily_and_monthly(self):
        self.assertEqual(
            next_due(self._task(recurrence="daily", recurrence_interval=2, due_date=date(2027, 3, 1)), today=date(2027, 3, 1)),
            date(2027, 3, 3),
        )
        self.assertEqual(
            next_due(self._task(recurrence="monthly", due_date=date(2027, 3, 15)), today=date(2027, 3, 1)),
            date(2027, 4, 15),
        )

    def test_late_completion_skips_missed_occurrences(self):
        task = self._task(due_date=date(2027, 1, 4))
        # Done three weeks late: comes back due this week, not as a backlog.
        self.assertEqual(next_due(task, today=date(2027, 1, 27)), date(2027, 2, 1))
        # Late but today is itself an occurrence: due today.
        self.assertEqual(next_due(task, today=date(2027, 1, 25)), date(2027, 1, 25))

    def test_early_completion_uses_next_occurrence_after_due_date(self):
        task = self._task(due_date=date(2027, 1, 11))
        self.assertEqual(next_due(task, today=date(2027, 1, 8)), date(2027, 1, 18))

    def test_stops_after_until(self):
        task = self._task(due_date=date(2027, 1, 4), recurrence_until=date(2027, 1, 10))
        self.assertIsNone(next_due(task, today=date(2027, 1, 4)))
        task.recurrence_until = date(2027, 1, 11)
        self.assertEqual(next_due(task, today=date(2027, 1, 4)), date(2027, 1, 11))

    def test_not_repeating_or_no_due_date(self):
        self.assertIsNone(next_due(self._task(recurrence="", due_date=date(2027, 1, 4))))
        self.assertIsNone(next_due(self._task(due_date=None)))

    def test_recurrence_label(self):
        task = self._task(due_date=date(2027, 1, 4), recurrence_interval=2, recurrence_weekdays=["thu", "tue"],
                          recurrence_until=date(2027, 6, 1))
        self.assertEqual(task.recurrence_label, "Every 2 weeks on Tue, Thu, until Jun 1, 2027")


class RecurringTaskCompletionTest(TestCase):
    """#425 acceptance: completing a weekly task creates next week's
    instance with the same assignee; non-recurring tasks are unchanged."""

    def setUp(self):
        self.user, self.account, self.adult, self.kid = _family("rec", "rec-425")
        self.client.login(username="rec", password="pass")
        self.due = date.today() + timedelta(days=2)
        self.task = FamilyTask.objects.create(
            account=self.account, title="Take out trash", status="IN_PROGRESS", priority="high",
            description="Bins to the curb", assigned_member=self.kid, due_date=self.due,
            recurrence="weekly", recurrence_weekdays=["mon", "thu"],
        )

    def _complete(self, task=None, **extra):
        return self.client.post(
            reverse("tasks:change_status", kwargs={"pk": (task or self.task).pk}), {"status": "COMPLETED"}, **extra
        )

    def test_completing_weekly_task_creates_next_instance(self):
        self._complete()
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "COMPLETED")
        nxt = FamilyTask.objects.get(previous=self.task)
        self.assertEqual(nxt.status, "TODO")
        self.assertEqual(nxt.title, "Take out trash")
        self.assertEqual(nxt.description, "Bins to the curb")
        self.assertEqual(nxt.priority, "high")
        self.assertEqual(nxt.assigned_member, self.kid)
        self.assertEqual(nxt.account, self.account)
        self.assertEqual(nxt.recurrence_weekdays, ["mon", "thu"])
        self.assertEqual(nxt.due_date, next_due(self.task))
        self.assertGreater(nxt.due_date, self.due)

    def test_htmx_board_shows_the_new_instance_in_todo(self):
        response = self._complete(HTTP_HX_REQUEST="true")
        todo = response.context["todo_tasks"]
        self.assertEqual([t.title for t in todo], ["Take out trash"])
        self.assertContains(response, 'data-testid="task-repeat-badge"')

    def test_dashboard_checkbox_also_rolls_forward(self):
        self.client.post(
            reverse("tasks:change_status", kwargs={"pk": self.task.pk}),
            {"status": "COMPLETED", "partial": "dashboard"}, HTTP_HX_REQUEST="true",
        )
        self.assertTrue(FamilyTask.objects.filter(previous=self.task, status="TODO").exists())

    def test_reopen_and_complete_again_does_not_duplicate(self):
        self._complete()
        self.client.post(reverse("tasks:change_status", kwargs={"pk": self.task.pk}), {"status": "IN_PROGRESS"})
        self._complete()
        self.assertEqual(FamilyTask.objects.filter(previous=self.task).count(), 1)
        self.assertEqual(FamilyTask.objects.filter(account=self.account).count(), 2)

    def test_next_instance_rolls_again(self):
        self._complete()
        second = FamilyTask.objects.get(previous=self.task)
        self._complete(second)
        third = FamilyTask.objects.get(previous=second)
        self.assertGreater(third.due_date, second.due_date)

    def test_non_recurring_task_unchanged(self):
        plain = FamilyTask.objects.create(account=self.account, title="One-off", status="TODO", due_date=self.due)
        self._complete(plain)
        plain.refresh_from_db()
        self.assertEqual(plain.status, "COMPLETED")
        self.assertFalse(FamilyTask.objects.filter(previous=plain).exists())
        self.assertEqual(FamilyTask.objects.filter(account=self.account).count(), 2)

    def test_other_status_changes_do_not_spawn(self):
        self.client.post(reverse("tasks:change_status", kwargs={"pk": self.task.pk}), {"status": "TODO"})
        self.assertFalse(FamilyTask.objects.filter(previous=self.task).exists())

    def test_series_ended_creates_nothing(self):
        self.task.recurrence_until = self.due
        self.task.save()
        self._complete()
        self.assertFalse(FamilyTask.objects.filter(previous=self.task).exists())

    def test_spawn_next_ignores_incomplete_tasks(self):
        self.assertIsNone(spawn_next(self.task))

    def test_completing_from_edit_form_rolls_forward(self):
        self.client.post(reverse("tasks:task_update", kwargs={"pk": self.task.pk}), {
            "title": "Take out trash", "status": "COMPLETED", "priority": "high",
            "assigned_member": self.kid.pk, "due_date": self.due.isoformat(),
            "recurrence": "weekly", "recurrence_interval": 1, "recurrence_weekdays": ["mon", "thu"],
        })
        self.assertTrue(FamilyTask.objects.filter(previous=self.task, status="TODO").exists())


class FamilyTaskFormTest(TestCase):
    def setUp(self):
        self.user, self.account, self.adult, self.kid = _family("formy", "form-425")
        _, self.other_account, self.stranger, _ = _family("other", "other-425")

    def _form(self, **data):
        base = {"title": "Feed the cat", "status": "TODO", "priority": "medium", "recurrence_interval": 1}
        base.update(data)
        return FamilyTaskForm(data=base, account=self.account)

    def test_assignee_choices_are_this_familys_members_only(self):
        choices = set(self._form().fields["assigned_member"].queryset)
        self.assertEqual(choices, {self.adult, self.kid})
        form = self._form(assigned_member=self.stranger.pk)
        self.assertFalse(form.is_valid())
        self.assertIn("assigned_member", form.errors)

    def test_kid_without_login_can_be_assigned(self):
        form = self._form(assigned_member=self.kid.pk)
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.account = self.account
        task = form.save()
        self.assertEqual(task.assigned_member, self.kid)
        self.assertIsNone(task.assigned_to)
        self.assertEqual(task.assignee_name, "Sam")

    def test_assigning_adult_keeps_legacy_user_column_in_sync(self):
        form = self._form(assigned_member=self.adult.pk)
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.account = self.account
        self.assertEqual(form.save().assigned_to, self.user)

    def test_repeating_needs_due_date(self):
        form = self._form(recurrence="weekly")
        self.assertFalse(form.is_valid())
        self.assertIn("due_date", form.errors)

    def test_weekly_defaults_to_due_dates_weekday(self):
        form = self._form(recurrence="weekly", due_date="2027-01-06")  # Wednesday
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["recurrence_weekdays"], ["wed"])

    def test_until_before_due_date_rejected(self):
        form = self._form(recurrence="daily", due_date="2027-01-06", recurrence_until="2027-01-01")
        self.assertFalse(form.is_valid())
        self.assertIn("recurrence_until", form.errors)

    def test_not_repeating_clears_repeat_fields(self):
        form = self._form(recurrence="", recurrence_interval=3, recurrence_weekdays=["mon"], recurrence_until="2027-01-01")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["recurrence_interval"], 1)
        self.assertEqual(form.cleaned_data["recurrence_weekdays"], [])
        self.assertIsNone(form.cleaned_data["recurrence_until"])

    def test_maintenance_projects_scoped_to_account(self):
        from property.models import MaintenanceProject  # noqa: PLC0415

        qs = self._form().fields["maintenance_project"].queryset
        self.assertQuerySetEqual(qs, MaintenanceProject.objects.filter(prop__account=self.account), ordered=False)

    def test_create_view_renders_and_saves_repeating_task(self):
        self.client.login(username="formy", password="pass")
        response = self.client.get(reverse("tasks:task_create"))
        self.assertContains(response, 'id="repeat-section"')
        self.assertNotContains(response, "Other")  # the other family's member name isn't offered
        response = self.client.post(reverse("tasks:task_create"), {
            "title": "Water plants", "status": "TODO", "priority": "low", "assigned_member": self.kid.pk,
            "due_date": "2027-01-06", "recurrence": "weekly", "recurrence_interval": 2,
        })
        self.assertRedirects(response, reverse("tasks:board"))
        task = FamilyTask.objects.get(title="Water plants")
        self.assertEqual(task.account, self.account)
        self.assertEqual(task.recurrence_label, "Every 2 weeks on Wed")
        detail = self.client.get(reverse("tasks:task_detail", kwargs={"pk": task.pk}))
        self.assertContains(detail, "Every 2 weeks on Wed")
        self.assertContains(detail, "Sam")


class AssignedMemberBackfillMigrationTest(TransactionTestCase):
    """#425 — tasks assigned to a User get pointed at that user's FamilyMember."""

    before = [("tasks", "0004_recurring_tasks_and_member"), ("core", "0010_backfill_adult_family_members")]

    def test_backfill(self):
        from django.db import connection  # noqa: PLC0415
        from django.db.migrations.executor import MigrationExecutor  # noqa: PLC0415

        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        OldUser = old.get_model("auth", "User")
        Account = old.get_model("core", "FamilyAccount")
        Member = old.get_model("core", "FamilyMember")
        OldTask = old.get_model("tasks", "FamilyTask")

        parent = OldUser.objects.create(username="mig_task_parent")
        stranger = OldUser.objects.create(username="mig_task_stranger")
        account = Account.objects.create(name="MigT", slug="mig-425", owner=parent)
        member = Member.objects.create(account=account, name="Pat", user=parent, color="#000000")
        mine = OldTask.objects.create(account=account, title="Mine", assigned_to=parent)
        orphan = OldTask.objects.create(account=account, title="Orphan", assigned_to=stranger)
        nobody = OldTask.objects.create(account=account, title="Nobody")

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

        self.assertEqual(FamilyTask.objects.get(pk=mine.pk).assigned_member_id, member.pk)
        orphan_now = FamilyTask.objects.get(pk=orphan.pk)
        self.assertIsNone(orphan_now.assigned_member_id)
        self.assertEqual(orphan_now.assignee_name, "mig_task_stranger")  # legacy fallback
        self.assertIsNone(FamilyTask.objects.get(pk=nobody.pk).assigned_member_id)
