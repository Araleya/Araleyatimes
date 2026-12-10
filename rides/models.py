from django.db import models

from vehicles.models import Vehicle, VehicleJourney


class Ride(models.Model):
    vehicle = models.ForeignKey(Vehicle, models.SET_NULL, null=True, blank=True)
    journey = models.ForeignKey(VehicleJourney, models.SET_NULL, null=True, blank=True)
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    route_name = models.CharField(max_length=64, blank=True)
    destination = models.CharField(max_length=255, blank=True)
    stop_atco = models.CharField(max_length=20, blank=True)
    stop_name = models.CharField(max_length=255, blank=True)
    trip_id = models.IntegerField(null=True, blank=True)
    fleet_code = models.CharField(max_length=24, blank=True)
    reg = models.CharField(max_length=24, blank=True)
    operator = models.CharField(max_length=10, blank=True)
    source = models.CharField(max_length=10, default="tracked")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-date", "-time")
        indexes = [models.Index(fields=["vehicle", "date"])]

    def __str__(self):
        return f"{self.date} {self.route_name} {self.fleet_code} {self.reg}"
