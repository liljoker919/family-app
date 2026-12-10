import re
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.template.loader import get_template
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils.html import escape

from core.models import FamilyAccount, FamilyMembership, UserProfile

from .content import TOPICS, WHATS_NEW, get_topic, is_unseen, latest_update_id, topic_for_view

User = get_user_model()


def _family(username, tier=FamilyAccount.TIER_FAMILY, role="owner", joined_days_ago=365):
    user = User.objects.create_user(username=username, password="pass12345")
    user.date_joined = datetime.now(dt_timezone.utc) - timedelta(days=joined_days_ago)
    user.save(update_fields=["date_joined"])
    account = FamilyAccount.objects.create(name=f"{username} fam", slug=f"{username}-fam", owner=user, tier=tier)
    FamilyMembership.objects.create(account=account, user=user, role=role)
    return user, account


class HelpContentTestCase(TestCase):
    """The registry and the article templates stay in step."""

    def test_every_topic_has_an_article_template(self):
        for topic in TOPICS:
            get_template(f"help/topics/{topic.slug}.html")  # raises if missing

    def test_slugs_unique_and_plans_valid(self):
        slugs = [t.slug for t in TOPICS]
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertTrue(all(t.plan in ("Free", "Family") for t in TOPICS))

    def test_whats_new_is_newest_first_and_links_resolve(self):
        dates = [u.date for u in WHATS_NEW]
        self.assertEqual(dates, sorted(dates, reverse=True))
        ids = [u.id for u in WHATS_NEW]
        self.assertEqual(ids, sorted(set(ids), reverse=True), "ids must be unique and increase newest-first")
        for update in WHATS_NEW:
            topic = get_topic(update.topic)
            self.assertIsNotNone(topic, update.title)
            if update.anchor:
                with open(get_template(f"help/topics/{topic.slug}.html").origin.name, encoding="utf-8") as fh:
                    self.assertIn(f'id="{update.anchor}"', fh.read(), f"{update.title} → #{update.anchor}")

    def test_topic_mapping_for_pages(self):
        self.assertEqual(topic_for_view("tasks", "board").slug, "tasks")
        self.assertEqual(topic_for_view("tasks", "task_create").slug, "tasks")
        self.assertEqual(topic_for_view("calendar_events", "calendar").slug, "calendar")
        self.assertEqual(topic_for_view("calendar_events", "feed_settings").slug, "calendar-sync")
        self.assertEqual(topic_for_view("core", "member_list").slug, "family")
        self.assertEqual(topic_for_view("core", "dashboard").slug, "dashboard")
        self.assertEqual(topic_for_view("property", "property_detail").slug, "maintenance")
        self.assertIsNone(topic_for_view("core", "privacy_policy"))
        self.assertIsNone(topic_for_view("help", "index"))

    def test_view_names_in_registry_exist(self):
        from django.urls import NoReverseMatch  # noqa: PLC0415

        for topic in TOPICS:
            for view in topic.views:
                try:
                    reverse(view)
                except NoReverseMatch as exc:
                    # Views with required args still resolve by name; only an
                    # unknown name is an error.
                    self.assertIn("arguments", str(exc), view)


class HelpPagesTestCase(TestCase):
    def setUp(self):
        self.user, self.account = _family("helper")
        self.client.login(username="helper", password="pass12345")

    def test_login_required(self):
        self.client.logout()
        for url in (reverse("help:index"), reverse("help:topic", args=["tasks"]), reverse("help:whats_new")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/", response["Location"])

    def test_index_lists_every_topic(self):
        response = self.client.get(reverse("help:index"))
        self.assertEqual(response.status_code, 200)
        for topic in TOPICS:
            self.assertContains(response, reverse("help:topic", args=[topic.slug]))

    def test_every_topic_page_renders(self):
        for topic in TOPICS:
            with self.subTest(topic=topic.slug):
                response = self.client.get(reverse("help:topic", args=[topic.slug]))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'data-testid="help-article"')
                self.assertContains(response, escape(topic.title))

    def test_unknown_topic_404(self):
        self.assertEqual(self.client.get("/help/nope/").status_code, 404)

    def test_free_tier_reaches_help_and_sees_plan_note(self):
        free_user, _ = _family("freebie", tier=FamilyAccount.TIER_FREE)
        self.client.login(username="freebie", password="pass12345")
        response = self.client.get(reverse("help:topic", args=["calendar"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is part of the Family plan")
        self.assertNotContains(self.client.get(reverse("help:topic", args=["tasks"])), "is part of the Family plan")

    def test_family_tier_sees_no_upgrade_note(self):
        self.assertNotContains(self.client.get(reverse("help:topic", args=["calendar"])), "is part of the Family plan")

    def test_module_pages_link_to_their_help(self):
        for path, slug in [("/tasks/", "tasks"), ("/shopping/", "shopping"), ("/calendar/", "calendar"),
                           ("/calendar/settings/", "calendar-sync"), ("/family/", "family"),
                           ("/dashboard/", "dashboard"), ("/profile/", "account"), ("/vehicles/", "vehicles")]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'href="/help/{slug}/" data-testid="page-help-link"')

    def test_sidebar_has_help_link(self):
        self.assertContains(self.client.get("/tasks/"), 'data-testid="sidebar-help"')


class WhatsNewSeenTestCase(TestCase):
    def test_existing_user_sees_dot_until_opening_whats_new(self):
        _family("oldtimer", joined_days_ago=365)
        self.client.login(username="oldtimer", password="pass12345")
        self.assertContains(self.client.get("/tasks/"), 'data-testid="whats-new-dot"')

        response = self.client.get(reverse("help:whats_new"))
        self.assertEqual(response.status_code, 200)
        joined = (datetime.now(dt_timezone.utc) - timedelta(days=365)).date()
        self.assertContains(response, ">New<", count=sum(1 for u in WHATS_NEW if u.date > joined))

        self.assertEqual(UserProfile.objects.get(user__username="oldtimer").whats_new_seen_id, latest_update_id())
        self.assertNotContains(self.client.get("/tasks/"), 'data-testid="whats-new-dot"')
        self.assertNotContains(self.client.get(reverse("help:whats_new")), ">New<")

    def test_new_user_does_not_see_old_news(self):
        _family("newbie", joined_days_ago=0)
        self.client.login(username="newbie", password="pass12345")
        self.assertNotContains(self.client.get("/tasks/"), 'data-testid="whats-new-dot"')

    def test_dot_returns_when_a_newer_entry_ships_even_same_day(self):
        user, _ = _family("returning")
        UserProfile.objects.create(user=user, whats_new_seen_id=latest_update_id() - 1)
        self.client.login(username="returning", password="pass12345")
        self.assertContains(self.client.get("/tasks/"), 'data-testid="whats-new-dot"')
        response = self.client.get(reverse("help:whats_new"))
        self.assertContains(response, ">New<", count=1)

    def test_is_unseen_rules(self):
        newest = WHATS_NEW[0]
        self.assertTrue(is_unseen(newest, newest.id - 1, newest.date))
        self.assertFalse(is_unseen(newest, newest.id, newest.date - timedelta(days=999)))
        self.assertTrue(is_unseen(newest, None, newest.date - timedelta(days=1)))
        self.assertFalse(is_unseen(newest, None, newest.date))

    def test_existing_profile_row_is_reused(self):
        user, _ = _family("hasprofile")
        UserProfile.objects.create(user=user)
        self.client.login(username="hasprofile", password="pass12345")
        self.client.get(reverse("help:whats_new"))
        self.assertEqual(UserProfile.objects.filter(user=user).count(), 1)


class SeenIdCarryOverMigrationTest(TransactionTestCase):
    """core.0012 — people who opened What's New before ids existed keep
    their "seen" state for entries 1-9, and still get the badge for #10."""

    before = [("core", "0011_userprofile_whats_new_seen_at")]

    def test_carry_over(self):
        from datetime import date  # noqa: PLC0415

        from django.db import connection  # noqa: PLC0415
        from django.db.migrations.executor import MigrationExecutor  # noqa: PLC0415

        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        OldUser = old.get_model("auth", "User")
        OldProfile = old.get_model("core", "UserProfile")
        visited = OldProfile.objects.create(user=OldUser.objects.create(username="visited"), whats_new_seen_at=date(2026, 12, 9))
        never = OldProfile.objects.create(user=OldUser.objects.create(username="never"))

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

        self.assertEqual(UserProfile.objects.get(pk=visited.pk).whats_new_seen_id, 9)
        self.assertIsNone(UserProfile.objects.get(pk=never.pk).whats_new_seen_id)


class StudentHelpTestCase(TestCase):
    """Kid logins only reach their agenda and the calendar; no help links."""

    def setUp(self):
        from school.models import Student  # noqa: PLC0415

        parent, self.account = _family("parent459")
        kid = User.objects.create_user(username="kid459", password="pass12345")
        FamilyMembership.objects.create(account=self.account, user=kid, role="student")
        student = Student.objects.create(account=self.account, name="Kiddo")
        student.member.user = kid
        student.member.save()
        self.client.login(username="kid459", password="pass12345")

    def test_help_redirects_to_agenda(self):
        response = self.client.get(reverse("help:index"))
        self.assertRedirects(response, reverse("school:my_agenda"), fetch_redirect_response=False)

    def test_no_help_links_for_students(self):
        response = self.client.get(reverse("calendar_events:calendar"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-testid="page-help-link"')
        self.assertNotContains(response, 'data-testid="sidebar-help"')
        self.assertFalse(re.search(r'href="/help/', response.content.decode()))
