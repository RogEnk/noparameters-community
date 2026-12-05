from django.urls import path

from . import views

app_name = "moderation"

urlpatterns = [
    path("approval/", views.queue, name="queue"),
    path("warn/<int:pk>/", views.warn, name="warn"),
    path("member/<int:pk>/warnings/", views.member_warnings, name="member_warnings"),
    path("warning/<int:pk>/lift/", views.lift, name="lift"),
    path("my-warnings/", views.my_warnings, name="my_warnings"),
]
