# Kid permissions (#448)

The source of truth for what each kind of login may do, per module. New kid-facing
features add their rows here before they ship.

**Who's who**

- **Parent:** an adult login, either the owner or an invited member (`FamilyMembership.role` is `owner` or `member`).
- **Kid:** a login a parent created with **Give Access** on a student's page (`role` is `student`).
  The kid's own `FamilyMember` is the one whose `user` is that login.
- **Shared screen:** a wall tablet in kiosk mode (#432), not built yet. The column below is
  the plan for #432 to confirm.

**How it's enforced**

1. **Which pages:** `StudentAccessMiddleware.ALLOWED_VIEW_NAMES` (`core/middleware.py`) lists
   every view a kid can reach. Anything else redirects to My Agenda.
2. **Which items:** `core/permissions.py`:
   - `can_tick_for(request, member)`: parents can tick anything in their family. Kids can only
     tick items assigned to their own member.
   - `require_tick_for(...)`: the same check, but raises a 403.
   - `can_manage(request)`: create, edit and delete are for parents only.
3. **What's shown:** templates hide the controls a kid can't use
   (`request.membership_role == 'student'`). That's for tidiness only; steps 1 and 2 are the real checks.

Every allowed or denied action has a test in `core/tests_kid_permissions.py`.

**Siblings:** kids see the whole family's chart (chores, routines, stars), like a chart on
the fridge, but can only tick off their own items. Decided 2026-12-10.

## Matrix

✓ = allowed · — = not allowed · *own* = only items assigned to that kid

| Module | Action | Parent | Kid | Shared screen (planned, #432) |
|---|---|---|---|---|
| **My Agenda / School** | View own agenda, add own assignment, change status | ✓ | ✓ *own* | — |
| | Students, classes, give/revoke access | ✓ | — | — |
| **Calendar** | View | ✓ | ✓ | ✓ |
| | Add, edit, delete events; Calendar Sync | ✓ | — | — |
| **Lists** | View all lists | ✓ | ✓ | ✓ |
| | Add an item | ✓ | ✓ | ✓ |
| | Tick a checklist item off / on | ✓ | ✓ | ✓ |
| | Edit or delete an item | ✓ | — | — |
| | New list, rename, reorder, uncheck all, remove ticked, delete list | ✓ | — | — |
| **Chores** (#428) | View the family chart | ✓ | ✓ (everyone's) | ✓ |
| | Tick off | ✓ | ✓ *own* | ✓ (any member) |
| | Create, edit, delete | ✓ | — | — |
| | Completion history | ✓ | — | — |
| **Routines** (#429) | View | ✓ | ✓ (everyone's) | ✓ |
| | Tick a step off | ✓ | ✓ *own* | ✓ (any member) |
| | Create, edit, delete | ✓ | — | — |
| **Stars & rewards** (#430) | See balances | ✓ | ✓ (everyone's) | ✓ |
| | Ask to redeem a reward | ✓ | ✓ *own* | — |
| | Approve or deny a redemption, adjust a balance, edit rewards | ✓ | — | — |
| **Dashboard, Tasks, Cookbook, Vehicles, Home Maintenance, Vacations** | Anything | ✓ | — | — |
| **Family page, invites, Profile, billing, data export, Help** | Anything | ✓ | — | — |
| **Ops, Admin** | Anything | staff only | — | — |

For the shared screen, the kid tapping it is unknown, so it can tick any member's chores and
steps but can't spend stars or change anything.

## Notes

- **No item deletes for kids on grocery lists.** Grocery lists don't have tick boxes, so
  "bought it" stays a parent action for now. Revisit if kids do the shopping.
- **Kids can't see Help.** The ? links are hidden for them.
