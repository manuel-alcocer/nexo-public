from django.urls import path

from . import metrics, views, wan

urlpatterns = [
    path("", views.page),
    path("healthz", views.health),
    path("login", views.login),
    path("guest", views.guest),
    path("api/inventory", views.inventory),
    path("api/dns", views.dns_records),
    path("api/dns/<str:zone>", views.dns_records),
    path("api/public-dns", views.public_dns_records),
    path("api/public-dns/<str:zone>", views.public_dns_records),
    path("wan/status", views.wan_status),
    *(path(name, views.asset, {"name": name}) for name in views.ASSETS),
    *(path(f"api/traffic/{period}", views.traffic, {"key": period}) for period in metrics.RANGES),
    *(path(f"wan/{target}", views.wan_action, {"target": target}) for target in wan.TARGETS),
    *(path(f"wan/speed/{target}", views.wan_action, {"target": target, "speed": True})
      for target in wan.TARGETS),
]
