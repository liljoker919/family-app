from django.urls import path

from . import views

app_name = "help"

urlpatterns = [
    path("", views.HelpIndexView.as_view(), name="index"),
    path("whats-new/", views.WhatsNewView.as_view(), name="whats_new"),
    path("<slug:slug>/", views.HelpTopicView.as_view(), name="topic"),
]
