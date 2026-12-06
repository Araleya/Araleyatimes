"""
Journey planner API, used by the trip planner on araleya.cc.

Read-only: these views only query timetable data and never write anything.

  /api/planner/departures/?stops=ATCO1,ATCO2&when=2026-12-01T16:54&hours=2
  /api/planner/trip/<trip_id>/?date=2026-12-01
  /api/planner/nearby-stops/?near=ATCO&radius=300
"""

from datetime import timedelta

from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.measure import D
from django.db.models import Exists, OuterRef
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from bustimes.models import Route, Trip
from bustimes.utils import get_stop_times

from .models import Service, StopPoint


def _local(dt):
    return timezone.localtime(dt) if dt else None


def _iso(dt):
    return _local(dt).isoformat() if dt else None


def _hhmm(dt):
    return _local(dt).strftime("%H:%M") if dt else None


def _stop_name(stop, fallback=""):
    return stop.get_qualified_name() if stop else fallback


def planner_departures(request):
    """Buses you can board at one or more stops, from `when` for `hours` hours."""
    codes = [c.strip() for c in request.GET.get("stops", "").split(",") if c.strip()]
    if not codes:
        return HttpResponseBadRequest("'stops' is required (comma-separated ATCO codes)")

    when = parse_datetime(request.GET.get("when") or "")
    if when is None:
        return HttpResponseBadRequest("'when' is required, e.g. 2026-12-01T16:54")
    if timezone.is_naive(when):
        when = timezone.make_aware(when)
    when = timezone.localtime(when)

    try:
        hours = min(max(float(request.GET.get("hours", 2)), 0.5), 12)
    except ValueError:
        return HttpResponseBadRequest("'hours' must be a number")

    window = timedelta(hours=hours)
    one_day = timedelta(days=1)
    since_midnight = timedelta(hours=when.hour, minutes=when.minute, seconds=when.second)

    stops = list(StopPoint.objects.filter(atco_code__in=codes))
    found = {s.atco_code for s in stops}

    rows = []
    seen = set()
    conts_cache = {}

    for stop in stops:
        services = stop.service_set.filter(current=True, timetable_wrong=False).defer(
            "geometry", "search_vector"
        )
        routes = Route.objects.filter(service__in=services)

        # Trips that started yesterday and run past midnight, then today's trips
        for date, start in (
            (when.date() - one_day, since_midnight + one_day),
            (when.date(), since_midnight),
        ):
            stop_times = (
                get_stop_times(date, start, stop, routes)
                .filter(departure__lt=start + window)
                .select_related(
                    "stop",
                    "trip__route__service",
                    "trip__operator",
                    "trip__destination__locality",
                )
                .order_by("departure")
            )

            for st in stop_times[:300]:
                trip = st.trip

                # Bus terminates at this stop, nothing to ride
                if trip.end is not None and st.departure >= trip.end:
                    continue

                key = (trip.id, date)
                if key in seen:
                    continue
                seen.add(key)

                departure = st.departure_datetime(date)
                terminus = trip.end_datetime(date) if trip.end is not None else None
                route = trip.route
                dest = trip.destination
                dest0 = (dest.locality.name if dest and dest.locality else "") or trip.headsign or ""

                # Same bus carrying on as its next journey (e.g. the 20 splits at Honiton): show where it really ends
                ck = (trip.id, date)
                if ck not in conts_cache:
                    conts_cache[ck] = _continuations(trip, date)
                conts = conts_cache[ck]
                if conts:
                    dest = conts[-1].destination
                    if conts[-1].end is not None:
                        terminus = conts[-1].end_datetime(date)

                rows.append(
                    (
                        departure,
                        {
                            "trip_id": trip.id,
                            "_rank": (bool(conts), str(route.start_date or "") if route else "", trip.id),
                            "_dest0": dest0,
                            "date": date.isoformat(),
                            "service_id": route.service_id if route else None,
                            "line_name": route.line_name if route else "",
                            "operator": trip.operator.name if trip.operator else "",
                            "headsign": trip.headsign or "",
                            "destination": dest
                            and {
                                "atco_code": dest.atco_code,
                                "name": _stop_name(dest),
                                "locality": dest.locality.name if dest.locality else "",
                            },
                            "stop": {
                                "atco_code": st.stop_id,
                                "name": _stop_name(st.stop, st.stop_code),
                            },
                            "stop_time_id": st.id,
                            "departure": _iso(departure),
                            "departure_time": _hhmm(departure),
                            "terminus_arrival": _iso(terminus),
                            "terminus_arrival_time": _hhmm(terminus),
                            "minutes_to_terminus": (
                                int((terminus - departure).total_seconds() // 60)
                                if terminus
                                else None
                            ),
                        },
                    )
                )

    # The same bus can exist twice when a timetable was imported from two sources
    # (e.g. an old BODS file with no end date alongside a newer TNDS file).
    # Keep one per route + stop + departure time + destination town: the copy from
    # the newest timetable version (latest route start date, then highest trip id).
    best = {}
    for departure, row in rows:
        dest_town = row["_dest0"]  # where this journey itself ends, so the copy that carries on replaces the one that doesn't
        k = (row["line_name"], row["stop"]["atco_code"], row["departure"], dest_town)
        if k not in best or row["_rank"] > best[k][1]["_rank"]:
            best[k] = (departure, row)
    rows = sorted(best.values(), key=lambda row: row[0])
    for _, row in rows:
        row.pop("_rank", None)
        row.pop("_dest0", None)

    return JsonResponse(
        {
            "when": _iso(when),
            "until": _iso(when + window),
            "stops": sorted(found),
            "unknown_stops": [c for c in codes if c not in found],
            "departures": [row[1] for row in rows],
        }
    )


def _continuations(trip, date, hops=3):
    """Journeys the same bus carries on as after this one ends: next_trip, or the next journey in
    the same block with the same route number, starting from the stop this one ends at and carrying
    on the same way (not the return trip). E.g. Stagecoach 20: Seaton -> Honiton, then Honiton -> Taunton."""
    from bustimes.utils import get_calendars

    out = []
    cur = trip
    calendars = None
    seen_stops = None
    for _ in range(hops):
        nxt = None
        if cur.next_trip_id:
            nxt = Trip.objects.select_related("route", "destination__locality").filter(id=cur.next_trip_id).first()
        elif cur.block and cur.end is not None and cur.route_id:
            last = None
            if calendars is None:
                calendars = get_calendars(date)
            cands = (
                Trip.objects.filter(
                    block=cur.block,
                    route__source_id=cur.route.source_id,
                    route__line_name=cur.route.line_name,
                    calendar__in=calendars,
                    start__gte=cur.end,
                    start__lte=cur.end + timedelta(minutes=15),
                )
                .exclude(id=cur.id)
                .select_related("route", "destination__locality")
                .order_by("start")[:5]
            )
            for c in cands:
                if cur.inbound is not None and c.inbound is not None and c.inbound != cur.inbound:
                    continue  # the return journey (cheap check first: most blocks just turn round)
                if last is None:
                    last = cur.stoptime_set.select_related("stop").order_by("id").last()
                    if not last:
                        break
                if seen_stops is None:
                    seen_stops = set(trip.stoptime_set.values_list("stop_id", flat=True))
                c_stops = list(c.stoptime_set.order_by("id").values_list("stop_id", "stop__common_name"))
                if not c_stops:
                    continue
                if not (c_stops[0][0] == last.stop_id or (last.stop and c_stops[0][1] == last.stop.common_name)):
                    continue
                if sum(1 for x in c_stops[1:] if x[0] in seen_stops) > 1:
                    continue  # heading back the way it came
                nxt = c
                break
        if nxt is None:
            break
        out.append(nxt)
        if seen_stops is not None:
            seen_stops |= set(nxt.stoptime_set.values_list("stop_id", flat=True))
        cur = nxt
    return out


def _stop_row(st, date):
    stop = st.stop
    arrival = st.arrival_datetime(date) if st.arrival is not None else None
    departure = st.departure_datetime(date) if st.departure is not None else None
    return {
        "stop_time_id": st.id,
        "atco_code": st.stop_id or st.stop_code,
        "name": _stop_name(stop, st.stop_code),
        "locality": stop.locality.name if stop and stop.locality else "",
        "arrival": _iso(arrival),
        "arrival_time": _hhmm(arrival),
        "departure": _iso(departure),
        "departure_time": _hhmm(departure),
        "pick_up": st.pick_up,
        "set_down": st.set_down,
        "timing_point": st.timing_status == "PTP",
    }


def planner_trip(request, trip_id):
    """Every stop one bus calls at, in order, with arrival and departure times."""
    trip = get_object_or_404(
        Trip.objects.select_related(
            "route__service", "operator", "destination__locality"
        ),
        id=trip_id,
    )
    date = parse_date(request.GET.get("date") or "") or timezone.localdate()

    stops = [_stop_row(st, date) for st in trip.stoptime_set.select_related("stop__locality").order_by("id")]

    # Same bus carrying on as its next journey: its stops too, joined at the stop where it changes over
    conts = _continuations(trip, date)
    for c in conts:
        for i, st in enumerate(c.stoptime_set.select_related("stop__locality").order_by("id")):
            row = _stop_row(st, date)
            if i == 0 and stops and stops[-1]["atco_code"] == row["atco_code"]:
                stops[-1].update(departure=row["departure"], departure_time=row["departure_time"], pick_up=row["pick_up"])
                continue
            stops.append(row)

    route = trip.route
    dest = conts[-1].destination if conts else trip.destination
    return JsonResponse(
        {
            "trip_id": trip.id,
            "date": date.isoformat(),
            "service_id": route.service_id if route else None,
            "line_name": route.line_name if route else "",
            "operator": trip.operator.name if trip.operator else "",
            "headsign": trip.headsign or "",
            "inbound": trip.inbound,
            "destination": dest
            and {
                "atco_code": dest.atco_code,
                "name": _stop_name(dest),
                "locality": dest.locality.name if dest.locality else "",
            },
            "stops": stops,
        }
    )


def planner_nearby_stops(request):
    """Stops with current bus services within `radius` metres of a stop."""
    atco = request.GET.get("near", "").strip()
    if not atco:
        return HttpResponseBadRequest("'near' is required (an ATCO code)")
    try:
        radius = min(max(int(request.GET.get("radius", 300)), 50), 800)
    except ValueError:
        return HttpResponseBadRequest("'radius' must be a whole number of metres")

    origin = get_object_or_404(StopPoint, atco_code__iexact=atco)
    result = {
        "origin": {"atco_code": origin.atco_code, "name": _stop_name(origin)},
        "radius": radius,
        "stops": [],
    }
    if origin.latlong is None:
        return JsonResponse(result)

    has_service = Service.objects.filter(current=True, stops=OuterRef("pk"))
    nearby = (
        StopPoint.objects.filter(
            Exists(has_service),
            latlong__distance_lte=(origin.latlong, D(m=radius)),
        )
        .annotate(distance=Distance("latlong", origin.latlong))
        .select_related("locality")
        .order_by("distance")[:50]
    )

    for stop in nearby:
        lines = sorted(
            set(
                Service.objects.filter(current=True, stops=stop).values_list(
                    "line_name", flat=True
                )
            )
        )
        result["stops"].append(
            {
                "atco_code": stop.atco_code,
                "name": _stop_name(stop),
                "locality": stop.locality.name if stop.locality else "",
                "indicator": getattr(stop, "indicator", "") or "",
                "distance_m": round(stop.distance.m),
                "lat": stop.latlong.y,
                "lng": stop.latlong.x,
                "lines": lines,
            }
        )

    return JsonResponse(result)


# ---- Planner search: places with ALL their served stops, plus stops matched by name ----
from django.db.models import Exists as _Exists, OuterRef as _OuterRef, Q as _Q
from django.http import JsonResponse as _JsonResponse
from busstops.models import Locality as _Locality, Service as _Service, StopPoint as _StopPoint


def planner_search(request):
    q = " ".join(request.GET.get("q", "").split())
    if len(q) < 2:
        return _JsonResponse({"results": [], "stops": []})
    served = _Exists(_Service.objects.filter(stops=_OuterRef("pk"), current=True))

    def stop_json(s):
        return {
            "atco_code": s.atco_code,
            "name": s.common_name,
            "indicator": s.indicator or "",
            "locality": s.locality.name if s.locality_id else "",
        }

    lq = q.lower()
    locs = list(_Locality.objects.filter(name__icontains=q).select_related("parent")[:40])
    locs.sort(key=lambda l: (l.name.lower() != lq, not l.name.lower().startswith(lq), l.name))
    results = []
    for loc in locs:
        if len(results) >= 8:
            break
        stops = (_StopPoint.objects.filter(locality=loc, active=True).filter(served)
                 .select_related("locality").order_by("common_name", "indicator")[:300])
        stops = [stop_json(s) for s in stops]
        if not stops:
            continue
        qualifier = getattr(loc, "qualifier_name", "") or (loc.parent.name if loc.parent_id else "")
        results.append({"id": loc.pk, "name": loc.name, "qualifier": qualifier, "stops": stops})

    matched = []
    words = q.split()
    if len(words) >= 2:
        sq = _StopPoint.objects.filter(active=True)
        rail_words = {"train", "trains", "rail", "railway"}
        station_words = {"station", "stations", "stn"}
        for w in words:
            lw = w.lower()
            if lw in rail_words:
                sq = sq.filter(_Q(common_name__icontains="rail") | _Q(common_name__icontains="train"))
            elif lw in station_words:
                sq = sq.filter(_Q(common_name__icontains="station") | _Q(common_name__iregex=r"\ystn\y") | _Q(common_name__icontains="interchange"))
            else:
                sq = sq.filter(_Q(common_name__icontains=w) | _Q(locality__name__icontains=w) | _Q(town__icontains=w))
        sq = sq.filter(served).select_related("locality").order_by("locality__name", "common_name", "indicator")[:40]
        matched = [stop_json(s) for s in sq]

    return _JsonResponse({"results": results, "stops": matched})
