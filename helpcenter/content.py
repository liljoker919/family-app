"""#459 — the Help Center's table of contents and the What's New log.

Content lives in the repo, not the database: each topic's body is the
template templates/help/topics/<slug>.html, so updating help is an ordinary
PR. When a feature ships, add a WhatsNew entry at the top of WHATS_NEW and
update the matching topic (the PR template has a checklist line for it).
"""

from dataclasses import dataclass, field
from datetime import date

FREE = "Free"
FAMILY = "Family"


@dataclass(frozen=True)
class Topic:
    slug: str
    title: str
    summary: str
    plan: str
    # Pages whose header "?" opens this topic: URL namespaces (every page in
    # the app) and/or fully qualified "namespace:url_name" view names.
    namespaces: tuple = ()
    views: tuple = ()


TOPICS = [
    Topic("dashboard", "Dashboard", "Your family's day at a glance: what needs attention, what's coming up, and quick lists.",
          FREE, views=("core:dashboard",)),
    Topic("calendar", "Calendar", "One calendar for everyone: events, repeats, member colors and filters, plus tasks, trips and school.",
          FAMILY, views=("calendar_events:calendar", "calendar_events:event_create", "calendar_events:event_update",
                         "calendar_events:event_delete")),
    Topic("calendar-sync", "Calendar Sync", "Show Google, Outlook, iCloud or Yahoo calendars inside Hey Famly.",
          FAMILY, views=("calendar_events:feed_settings",)),
    Topic("tasks", "Tasks", "A shared to-do board with priorities, due dates, assignees, comments and repeating chores.",
          FREE, namespaces=("tasks",)),
    Topic("chores", "Chores & Stars", "A chore chart for the family, morning and bedtime routines, stars for chores done, rewards to spend them on, and allowance.",
          FAMILY, namespaces=("chores",)),
    Topic("display", "Wall Display", "Turn a tablet into a family board: today's calendar, chores, lists and meals, always on, with a photo screensaver.",
          FAMILY, namespaces=("display",)),
    Topic("shopping", "Lists", "Shared grocery lists sorted by aisle, plus checklists for packing, errands and to-dos.",
          FREE, namespaces=("shopping",)),
    Topic("cookbook", "Cookbook & Meal Plan", "Save family recipes, plan the week's meals, and send ingredients to the shopping list.",
          FAMILY, namespaces=("cookbook",)),
    Topic("vehicles", "Vehicles", "Keep each car's details, registration date and service history in one place.",
          FAMILY, namespaces=("vehicles",)),
    Topic("maintenance", "Home Maintenance", "Track home projects and recurring upkeep for each property, with costs and contractors.",
          FAMILY, namespaces=("property",)),
    Topic("vacations", "Vacations", "Plan trips with reservations, a day-by-day itinerary and a shared expense log.",
          FAMILY, namespaces=("vacations",)),
    Topic("school", "School", "Track each kid's classes and assignments, and give kids their own agenda login.",
          FAMILY, namespaces=("school",)),
    Topic("family", "Family & Invites", "Add everyone in the household, pick their colors, and invite adults to log in.",
          FREE, views=("core:member_list", "core:member_create", "core:member_update", "core:member_delete",
                       "core:invite_members")),
    Topic("account", "Account & Plan", "Your profile, plan and billing, the weekly email, and exporting or deleting your data.",
          FREE, views=("core:profile", "core:upgrade_required")),
    Topic("install", "Install the app", "Add Hey Famly to your phone's home screen on iPhone or Android.",
          FREE),
]

_BY_SLUG = {t.slug: t for t in TOPICS}
_BY_VIEW = {v: t for t in TOPICS for v in t.views}
_BY_NAMESPACE = {ns: t for t in TOPICS for ns in t.namespaces}


def get_topic(slug):
    return _BY_SLUG.get(slug)


def topic_for_view(namespace, url_name):
    """The topic a page's "?" link should open, or None."""
    return _BY_VIEW.get(f"{namespace}:{url_name}") or _BY_NAMESPACE.get(namespace)


@dataclass(frozen=True)
class WhatsNew:
    id: int  # stable and increasing; never reuse or renumber (seen-tracking keys off it)
    date: date
    title: str
    body: str
    topic: str  # Topic.slug the "Learn more" link opens
    anchor: str = ""  # optional #section on that topic page
    tags: tuple = field(default=())


# Newest first. New entries get the next id.
WHATS_NEW = [
    WhatsNew(20, date(2027, 1, 1), "Install Hey Famly on your phone",
             "Add Hey Famly to your home screen on iPhone or Android for one-tap access and a full-screen app with "
             "no browser bar. Available on every plan — see Help for how on your phone.",
             "install", "overview"),
    WhatsNew(19, date(2026, 12, 20), "Day and Agenda calendar views",
             "The calendar now offers Day and Agenda views alongside Month and Week. Agenda is the list view, "
             "renamed. On a phone the calendar still opens in Agenda; Hey Famly now remembers the last view you "
             "picked on each device.",
             "calendar", "overview"),
    WhatsNew(18, date(2026, 12, 13), "Photo screensaver for the wall display",
             "Upload family photos and your wall display plays them as a slideshow when nobody is using it. Tap to "
             "go back to the calendar. You can also have the screen go dark overnight. Photos are private to your "
             "family and we remove their location details. Add them under Profile → Wall Displays.",
             "display", "photos"),
    WhatsNew(17, date(2026, 12, 13), "Wall display",
             "Turn a tablet into a family board for the kitchen. It shows today's calendar, chores, routines, lists and "
             "meals in big print, stays on all day, and anyone can tick things off. It never has a parent's access. "
             "Set one up under Profile → Wall Displays.",
             "display", "setup"),
    WhatsNew(16, date(2026, 12, 11), "Chores and routines on the dashboard",
             "The dashboard now shows today's chores and routines for each person: what's still to do, how far "
             "along each routine is, and a 🎉 when someone's all done. Tap through to tick things off.",
             "dashboard", "overview"),
    WhatsNew(15, date(2026, 12, 10), "Routines",
             "Set up checklists like \"Bedtime: bath, brush teeth, pajamas, story\" for each kid. Chores > Routines "
             "opens on the right one for the time of day (morning, after school or bedtime), the steps start fresh "
             "every day, and there's a little celebration when they're all ticked off.",
             "chores", "routines"),
    WhatsNew(14, date(2026, 12, 10), "Stars and rewards",
             "Chores now earn stars. Set how many each chore is worth, add rewards like \"Pick the movie\" for 10 "
             "stars, and kids can ask for one when they've saved enough. Stars are only spent when a parent approves. "
             "You can also give each star a money value to keep track of allowance owed.",
             "chores", "stars"),
    WhatsNew(13, date(2026, 12, 10), "Chore chart",
             "Chores has its own page now. Add a chore like \"Feed the dog, every day, Sam\" and it shows up in that "
             "person's column with a big box to tick. Switch to Week to see the whole week at once. Kids with their own "
             "login see everyone's chart but can only tick off their own chores, for today. Parents can see who did "
             "what under History.",
             "chores"),
    WhatsNew(12, date(2026, 12, 10), "Kids can use Lists",
             "Kids who have their own login now see Lists in their menu. They can add things, like a toy for the "
             "packing list or cereal for the groceries, and tick checklist items off. Only parents can make, rename "
             "or delete lists, or edit and delete items.",
             "school", "kid-logins"),
    WhatsNew(11, date(2026, 12, 10), "Works on your phone",
             "Hey Famly now fits a phone screen. Tap the ☰ button at the top left to open the menu. On a phone the "
             "calendar opens on its List view, and the Month, Week and List buttons sit under the calendar.",
             "dashboard", "phone"),
    WhatsNew(10, date(2026, 12, 10), "More than one list",
             "Lists isn't just for groceries anymore. Make more lists, such as Costco, a packing "
             "list or weekend errands (up to 3 on the Free plan, as many as you like on Family). Grocery lists still sort by aisle; checklists let you tick things off and "
             "untick them all to reuse the list next trip. When you add a recipe's ingredients or use quick-add on "
             "the dashboard, pick which list they go on.",
             "shopping", "lists"),
    WhatsNew(9, date(2026, 12, 9), "Help Center and What's New",
             "Every page now has a ? next to its title that opens help for that page, and this list shows what's "
             "changed. A dot on Help in the sidebar means there's something new you haven't seen.",
             "dashboard"),
    WhatsNew(8, date(2026, 12, 9), "Calendar colors and filters by person",
             "Pick who's going when you add an event, and it shows in that person's color. Use the chips above the "
             "calendar to hide or show each person's events. Hey Famly remembers your choice.",
             "calendar", "members"),
    WhatsNew(7, date(2026, 12, 9), "Repeating tasks",
             "Set a task to repeat daily, weekly, monthly or yearly. When you mark it Done, the next one appears in "
             "To Do with the same person assigned. Tasks can now be assigned to kids without a login.",
             "tasks", "repeating"),
    WhatsNew(6, date(2026, 12, 9), "Repeating events",
             "Events can repeat daily, weekly (on the days you pick), monthly or yearly, and stop on a date or after "
             "a number of times. When you edit or delete one, choose this event, this and following, or all events.",
             "calendar", "repeating"),
    WhatsNew(5, date(2026, 12, 9), "The Family page",
             "Add everyone in your household, including kids and anyone without a login, and give each person a "
             "color and emoji. Those colors are used across the calendar and tasks.",
             "family"),
    WhatsNew(4, date(2026, 12, 9), "iCloud and Yahoo calendars",
             "Calendar Sync now works with iCloud (Apple Calendar) and Yahoo, alongside Google and Outlook. You can "
             "also say whose calendar each feed is so it uses their color.",
             "calendar-sync"),
    WhatsNew(3, date(2026, 11, 23), "Better trip reservations",
             "Reservations now ask for the details that fit: flight number and airports for flights, address and "
             "host for rentals, pickup and drop-off for rental cars.",
             "vacations", "reservations"),
    WhatsNew(2, date(2026, 9, 27), "Kid logins and My Agenda",
             "Give a kid their own login from their School page. They get a simple agenda of their week where they "
             "can add and tick off their own assignments, and they can view the family calendar.",
             "school", "kid-logins"),
    WhatsNew(1, date(2026, 9, 27), "Profile photos",
             "Upload a photo on your Profile page.",
             "account"),
]


def latest_update_date():
    return WHATS_NEW[0].date if WHATS_NEW else None


def latest_update_id():
    return WHATS_NEW[0].id if WHATS_NEW else 0


def is_unseen(update, seen_id, joined):
    """New to this user: past the last entry they opened, or, if they've
    never opened What's New, shipped after they joined."""
    if seen_id is not None:
        return update.id > seen_id
    return update.date > joined
