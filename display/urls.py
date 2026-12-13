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
    path("photos.json", views.photos_json, name="photos_json"),
    path("photos/<int:pk>/<slug:size>.jpg", views.photo_file, name="photo_file"),
    path("devices/", views.DeviceListView.as_view(), name="devices"),
    path("devices/<int:pk>/settings/", views.DeviceSettingsView.as_view(), name="device_settings"),
    path("photos/", views.PhotoListView.as_view(), name="photos"),
    path("photos/<int:pk>/delete/", views.PhotoDeleteView.as_view(), name="photo_delete"),
    path("devices/<int:pk>/new-code/", views.DeviceNewCodeView.as_view(), name="device_new_code"),
    path("devices/<int:pk>/remove/", views.DeviceRevokeView.as_view(), name="device_revoke"),
]
