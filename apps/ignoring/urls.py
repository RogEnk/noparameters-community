from django.urls import path

from . import views

app_name = "ignoring"

urlpatterns = [
    path("", views.ignored_list, name="list"),
    path("<int:member_id>/", views.change, name="change"),
    path("<int:member_id>/stop/", views.stop, name="stop"),
    path("member/<int:member_id>/", views.ignore_member, name="ignore_member"),
]
