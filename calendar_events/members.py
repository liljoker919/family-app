"""#427 — per-member color and filter data for calendar payloads.

Every event the calendar shows carries extendedProps.memberIds (empty =
the whole family). The page's filter chips hide an event once all of its
members are toggled off; family-wide events follow the "Everyone" chip.
"""

# Shared events (more than one member) get a neutral fill plus a stripe of
# each member's color, drawn client-side from memberColors.
SHARED_COLOR = "#64748B"


def apply_members(payload, members, fallback_color=None, recolor=True):
    """Stamp member ids/colors/names onto a FullCalendar payload dict and,
    when `recolor`, color it by member (one: their color; several: neutral;
    none: leave `fallback_color` / the existing color)."""
    members = [m for m in members if m is not None]
    props = payload.setdefault("extendedProps", {})
    props["memberIds"] = [m.pk for m in members]
    props["memberColors"] = [m.color for m in members]
    props["memberNames"] = [m.name for m in members]
    if recolor and members:
        payload["color"] = members[0].color if len(members) == 1 else SHARED_COLOR
    elif fallback_color and "color" not in payload:
        payload["color"] = fallback_color
    return payload
