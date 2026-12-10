from django.contrib import admin

from .models import Ride


@admin.register(Ride)
class RideAdmin(admin.ModelAdmin):
    list_display = ("date", "time", "route_name", "fleet_code", "reg", "operator", "source")
    list_filter = ("operator", "source")
    raw_id_fields = ("vehicle", "journey")
