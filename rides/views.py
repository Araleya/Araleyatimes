import json

from django.conf import settings
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from vehicles.models import Vehicle, VehicleJourney

from .models import Ride


def _authorised(request):
    key = getattr(settings, "RIDES_API_KEY", "")
    return bool(key) and constant_time_compare(request.headers.get("X-Rides-Key", ""), key)


def _forbidden():
    return JsonResponse({"error": "forbidden"}, status=403)


def _ride_json(r):
    return {
        "id": r.id, "vehicle_id": r.vehicle_id, "journey_id": r.journey_id,
        "date": r.date.isoformat(), "time": r.time.strftime("%H:%M") if r.time else None,
        "route": r.route_name, "destination": r.destination,
        "stop_atco": r.stop_atco, "stop_name": r.stop_name, "trip_id": r.trip_id,
        "fleet_code": r.fleet_code, "reg": r.reg, "operator": r.operator, "source": r.source,
    }


@csrf_exempt
@require_http_methods(["POST"])
def add_ride(request):
    if not _authorised(request):
        return _forbidden()
    try:
        d = json.loads(request.body)
        vehicle = Vehicle.objects.get(id=d["vehicle_id"])
        date = d["date"]
    except (ValueError, KeyError, Vehicle.DoesNotExist):
        return JsonResponse({"error": "valid vehicle_id and date are required"}, status=400)
    journey = None
    if d.get("journey_id"):
        journey = VehicleJourney.objects.filter(id=d["journey_id"], vehicle=vehicle).first()
    ride, created = Ride.objects.get_or_create(
        vehicle=vehicle, date=date, time=d.get("time") or None, route_name=d.get("route", ""),
        defaults=dict(
            journey=journey, destination=d.get("destination", ""),
            stop_atco=d.get("stop_atco", ""), stop_name=d.get("stop_name", ""),
            trip_id=d.get("trip_id"), fleet_code=vehicle.fleet_code or str(vehicle.fleet_number or ""),
            reg=vehicle.reg or "", operator=vehicle.operator_id or "",
            source="manual" if d.get("manual") else "tracked",
        ),
    )
    ride.refresh_from_db()
    return JsonResponse({"created": created, "ride": _ride_json(ride)})


@require_http_methods(["GET"])
def list_rides(request):
    if not _authorised(request):
        return _forbidden()
    rides = Ride.objects.all()
    if request.GET.get("operator"):
        rides = rides.filter(operator=request.GET["operator"])
    if request.GET.get("vehicle"):
        rides = rides.filter(vehicle_id=request.GET["vehicle"])
    return JsonResponse({"rides": [_ride_json(r) for r in rides[:5000]]})


@csrf_exempt
@require_http_methods(["POST"])
def delete_ride(request, ride_id):
    if not _authorised(request):
        return _forbidden()
    deleted, _ = Ride.objects.filter(id=ride_id).delete()
    return JsonResponse({"deleted": bool(deleted)})
