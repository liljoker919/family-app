from django.urls import path

from . import views

app_name = "shopping"

urlpatterns = [
    path("", views.ShoppingListView.as_view(), name="list"),
    path("lists/new/", views.ListCreateView.as_view(), name="list_create"),
    path("lists/<int:pk>/", views.ShoppingListView.as_view(), name="list_detail"),
    path("lists/<int:pk>/edit/", views.ListUpdateView.as_view(), name="list_update"),
    path("lists/<int:pk>/delete/", views.ListDeleteView.as_view(), name="list_delete"),
    path("lists/<int:pk>/move/<str:direction>/", views.ListMoveView.as_view(), name="list_move"),
    path("lists/<int:pk>/reset/", views.reset_list, name="list_reset"),
    path("add/", views.ShoppingItemCreateView.as_view(), name="item_create"),
    path("<int:pk>/edit/", views.ShoppingItemUpdateView.as_view(), name="item_update"),
    path("<int:pk>/delete/", views.ShoppingItemDeleteView.as_view(), name="item_delete"),
    path("<int:pk>/toggle/", views.toggle_item, name="item_toggle"),
    path("recipe/<int:recipe_pk>/add/", views.add_recipe_ingredients, name="add_recipe"),
    path("quick-add/", views.quick_add_item, name="quick_add"),
    path("widget/", views.dashboard_widget, name="widget"),
]
