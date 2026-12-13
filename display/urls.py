from django.urls import path

from . import views

app_name = "display"

urlpatterns = [
    path("", views.home, name="home"),
    path("pair/", views.PairView.as_view(), name="pair"),
    path("panel/<slug:name>/", views.panel, name="panel"),
    path("chores/<int:pk>/tick/", views.tick_chore, name="tick_chore"),
    path("routines/steps/<int:pk>/tick/", views.tick_step, name="tick_step"),
    path("lists/items/<int:pk>/tick/", views.tick_item, name="tick_item"),
    path("devices/", views.DeviceListView.as_view(), name="devices"),
    path("devices/<int:pk>/new-code/", views.DeviceNewCodeView.as_view(), name="device_new_code"),
    path("devices/<int:pk>/remove/", views.DeviceRevokeView.as_view(), name="device_revoke"),
]
