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
]
