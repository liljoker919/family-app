from django.urls import path

from . import views

app_name = "chores"

urlpatterns = [
    path("", views.ChoreChartView.as_view(), name="chart"),
    path("week/", views.ChoreWeekView.as_view(), name="week"),
    path("<int:pk>/tick/", views.toggle_chore, name="toggle"),
    path("manage/", views.ChoreListView.as_view(), name="manage"),
    path("manage/new/", views.ChoreCreateView.as_view(), name="chore_create"),
    path("manage/<int:pk>/edit/", views.ChoreUpdateView.as_view(), name="chore_update"),
    path("manage/<int:pk>/delete/", views.ChoreDeleteView.as_view(), name="chore_delete"),
    path("history/", views.ChoreHistoryView.as_view(), name="history"),
    # #430 — stars & rewards
    path("stars/", views.StarsView.as_view(), name="stars"),
    path("stars/rewards/<int:pk>/ask/", views.request_reward, name="request_reward"),
    path("stars/requests/<int:pk>/decide/", views.decide_redemption, name="decide_redemption"),
    path("stars/members/<int:member_pk>/adjust/", views.adjust_stars, name="adjust_stars"),
    path("stars/members/<int:member_pk>/pay-out/", views.pay_out, name="pay_out"),
    path("stars/allowance/", views.allowance_settings, name="allowance_settings"),
    path("stars/rewards/new/", views.RewardCreateView.as_view(), name="reward_create"),
    path("stars/rewards/<int:pk>/edit/", views.RewardUpdateView.as_view(), name="reward_update"),
    path("stars/rewards/<int:pk>/delete/", views.RewardDeleteView.as_view(), name="reward_delete"),
    # #429 — routines
    path("routines/", views.RoutinesView.as_view(), name="routines"),
    path("routines/steps/<int:pk>/tick/", views.toggle_step, name="toggle_step"),
    path("routines/manage/", views.RoutineListView.as_view(), name="routine_manage"),
    path("routines/manage/new/", views.RoutineCreateView.as_view(), name="routine_create"),
    path("routines/manage/<int:pk>/edit/", views.RoutineUpdateView.as_view(), name="routine_update"),
    path("routines/manage/<int:pk>/delete/", views.RoutineDeleteView.as_view(), name="routine_delete"),
]
