"""python -m demo: the whole interface with invented data, without a cluster or a database."""
import os
from wsgiref.simple_server import make_server

os.environ["DJANGO_SETTINGS_MODULE"] = "demo.settings"

import django  # noqa: E402

django.setup()

from config.wsgi import application  # noqa: E402
from demo import data  # noqa: E402
from apps.network import dns, metrics, views, wan  # noqa: E402

metrics.snapshot = data.snapshot
wan.request = data.wan
views.PUBLIC = data.PUBLIC
views.signed_in = lambda request, max_age: "demo" in request.session
for method in ("zones", "load", "save"):
    setattr(dns.INTERNAL, method, getattr(data.INTERNAL, method))

if __name__ == "__main__":
    print("ArenaScope demo on http://127.0.0.1:8099")
    make_server("127.0.0.1", 8099, application).serve_forever()
