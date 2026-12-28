"""WAN selection through a gateway, the only service that can change the router.
Its HTTP contract is in docs/wan-gateway.md."""
import json
import logging
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GATEWAY = os.environ.get("GATEWAY_URL", "").rstrip("/")  # Empty: no WAN controls
TOKEN = Path("/secrets/gateway/token")
TARGETS = ("mikrotik", "zte")
UNREACHABLE = "Sin comunicación con el MikroTik. Comprueba el mapa."


def request(target=None, user="", *, speed=False):
    """(HTTP status, JSON for the dialog). Without a target it only reads."""
    action, params = "wan.status", {}
    if target is not None:
        action = "wan.speed" if speed else "wan.select"
        params = {"target": target, "user": user}
    try:
        call = Request(f"{GATEWAY}/v1/actions/{action}", data=json.dumps(params).encode(),
                       headers={"Content-Type": "application/json",
                                "Authorization": "Bearer " + TOKEN.read_text().strip()})
        try:
            with urlopen(call, timeout=40 if speed else 20 if target else 12) as reply:
                return 200, json.load(reply)
        except HTTPError as error:
            with error:
                status, state = error.code, json.load(error)
    except (OSError, ValueError) as error:
        logging.warning("gateway unavailable: %s", error)
        return 503, {"error": UNREACHABLE}
    logging.warning("%s answered %d: %s", action, status, state.get("error"))
    if speed:
        if status == 409:
            return 409, {"error": "El MikroTik está ocupado. Vuelve a intentarlo en unos segundos."}
        return 503, {"error": "No se pudo medir esta línea. Comprueba su conexión y la configuración de la prueba en el MikroTik."}
    if status != 409:
        return 503, {"error": UNREACHABLE}
    if "active" in state:
        return 409, dict(state, error="La salida solicitada no está activa.")
    return 409, {"error": "Ya se está cambiando la salida."}
