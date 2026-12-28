import logging

from django.db import OperationalError
from django.http import JsonResponse

logger = logging.getLogger(__name__)


class ResponseHeaders:
    """The same headers on every response, errors and redirects included."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["Cache-Control"] = "no-store"
        response["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; base-uri 'none'")
        return response

    def process_exception(self, request, exception):
        # Everything with a session. /api/traffic does not use the database.
        if isinstance(exception, OperationalError):
            logger.error("Database unavailable: %s", exception)
            return JsonResponse({"error": "Sin conexión con la base de datos. No se ha enviado ninguna orden."},
                                status=503)
