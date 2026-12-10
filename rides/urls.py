from django.urls import path

from . import views

urlpatterns = [
    path("", views.list_rides),
    path("add/", views.add_ride),
    path("<int:ride_id>/delete/", views.delete_ride),
]
