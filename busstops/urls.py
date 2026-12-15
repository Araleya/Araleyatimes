from busstops.planner_lateness import planner_lateness as planner_lateness_view
from django.apps import apps
from django.contrib.sitemaps.views import index, sitemap
from django.urls import include, path, re_path
from django.views.decorators.cache import cache_control
from django.views.generic.base import RedirectView, TemplateView

from buses.utils import cdn_cache_control
from bustimes.urls import urlpatterns as bustimes_views
from disruptions.urls import urlpatterns as disruptions_urls
from fares import mytrip
from fares import views as fares_views
from fares.urls import urlpatterns as fares_urls
from vehicles.urls import urlpatterns as vehicles_urls
from vosa.urls import urlpatterns as vosa_urls

from . import views

sitemaps = {
    "operators": views.OperatorSitemap,
    "services": views.ServiceSitemap,
}

urlpatterns = [
    path("", views.index, name="index"),
    path("v2/", views.pwa_v2),
    path("classic/", views.pwa_classic),
    path("version", views.version),
    path("api/london-route/", views.london_route_checker),
    path("api/update-vehicle-livery/", views.update_vehicle_livery),
    path("api/mark-ridden/", views.mark_vehicle_ridden),
    path("contact", views.contact, name="contact"),
    path(
        "cookies",
        cdn_cache_control(1800)(TemplateView.as_view(template_name="cookies.html")),
    ),
    path(
        "privacy",
        cdn_cache_control(1800)(TemplateView.as_view(template_name="cookies.html")),
    ),
    path("503", TemplateView.as_view(template_name="503.html")),
    path(
        "data", cdn_cache_control(1800)(TemplateView.as_view(template_name="data.html"))
    ),
    path("status", views.status),
    path("timetable-source-stats.json", views.timetable_source_stats),
    path("stats.json", views.stats),
    path(
        "ads.txt",
        cache_control(max_age=1800)(
            RedirectView.as_view(
                url="https://cdn.adfirst.media/adstxt/bustimes-ads.txt"
            )
        ),
    ),
    path("robots.txt", views.robots_txt),
    path("stops.json", views.stops_json),
    path("stops/<int:z>/<int:x>/<int:y>.pbf", views.stops_mvt),
    path(
        "regions/<pk>",
        cdn_cache_control(1800)(views.RegionDetailView.as_view()),
        name="region_detail",
    ),
    re_path(
        r"^(admin-)?areas/(?P<pk>\d+)",
        cdn_cache_control(1800)(views.AdminAreaDetailView.as_view()),
        name="adminarea_detail",
    ),
    path(
        "districts/<int:pk>",
        cdn_cache_control(1800)(views.DistrictDetailView.as_view()),
        name="district_detail",
    ),
    re_path(
        r"^localities/(?P<pk>[ENen][Ss]?[0-9]+)",
        cdn_cache_control(1800)(views.LocalityDetailView.as_view()),
    ),
    path(
        "localities/<slug>",
        cdn_cache_control(1800)(views.LocalityDetailView.as_view()),
        name="locality_detail",
    ),
    path(
        "stops/<pk>",
        cdn_cache_control(30)(views.StopPointDetailView.as_view()),
        name="stoppoint_detail",
    ),
    path("stations/<pk>", views.StopAreaDetailView.as_view(), name="stoparea_detail"),
    path(
        "stops/<atco_code>/departures",
        views.stop_departures,
    ),
    re_path(r"^operators/(?P<pk>[A-Z]+)$", views.OperatorDetailView.as_view()),
    path(
        "operators/<slug>",
        views.OperatorDetailView.as_view(),
        name="operator_detail",
    ),
    path("operators/<slug>/tickets", mytrip.operator_tickets, name="operator_tickets"),
    path("operators/<slug>/tickets/<uuid:id>", mytrip.operator_ticket),
    path(
        "services/<int:service_id>.json",
        views.service_map_data,
        name="service_map_data",
    ),
    path(
        "services/<int:service_id>/timetable",
        views.service_timetable,
        name="service_timetable",
    ),
    path(
        "services/<int:service_id>/timetable.csv",
        views.service_timetable_csv,
    ),
    path(
        "services/<slug>",
        views.ServiceDetailView.as_view(),
        name="service_detail",
    ),
    path("services/<slug>/fares", fares_views.service_fares),
    path("sitemap.xml", cache_control(max_age=3600)(index), {"sitemaps": sitemaps}),
    path(
        "sitemap-<section>.xml",
        cache_control(max_age=3600)(sitemap),
        {"sitemaps": sitemaps},
        name="django.contrib.sitemaps.views.sitemap",
    ),
    path("search", views.search, name="search"),
    path("journey", views.journey),
    path(
        ".well-known/change-password",
        RedirectView.as_view(url="/accounts/password_change/"),
    ),
    path("fares/", include(fares_urls)),
]

urlpatterns += bustimes_views + disruptions_urls + vehicles_urls + vosa_urls
urlpatterns += [path("tracker", views.tracker, name="tracker"), path("tracker/stop", views.tracker_stop, name="tracker_stop"), path("tracker-root", views.tracker_root, name="tracker_root")]
urlpatterns += [path("api/working-timetable/", views.working_timetable), path("api/route-vehicles/", views.route_vehicles_api), path("api/fleet-garages/", views.fleet_garages_api), path("api/place-search/", views.place_search), path("api/services-by-place/", views.services_by_place)]
from busstops import planner_views
urlpatterns += [path("api/planner/departures/", planner_views.planner_departures), path("api/planner/trip/<int:trip_id>/", planner_views.planner_trip), path("api/planner/nearby-stops/", planner_views.planner_nearby_stops)]


if apps.is_installed("debug_toolbar"):
    import debug_toolbar

    urlpatterns += [
        path("__debug__", include(debug_toolbar.urls)),
    ]

urlpatterns += [path("api/planner/search/", planner_views.planner_search)]

urlpatterns.append(path("api/planner/lateness/", planner_lateness_view))
