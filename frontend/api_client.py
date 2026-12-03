import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


class APIError(RuntimeError):
    pass


def request(method, endpoint, *, raw=False, **kwargs):
    base_url = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    timeout = httpx.Timeout(float(os.getenv("BACKEND_TIMEOUT", "900")), connect=5)
    try:
        with httpx.Client(base_url=base_url, timeout=timeout, trust_env=False) as client:
            response = client.request(method, endpoint, **kwargs)
    except httpx.TimeoutException:
        raise APIError("Se agotó la espera. Abre el historial para consultar si el análisis siguió ejecutándose.") from None
    except httpx.HTTPError:
        raise APIError("No se pudo conectar con FastAPI. Comprueba que el backend esté activo.") from None
    if response.is_error:
        try:
            detail = response.json().get("detail", "La API devolvió un error.")
        except ValueError:
            detail = "La API devolvió un error."
        if isinstance(detail, list):
            detail = " · ".join(" → ".join(map(str, item["loc"])) + " · " + item["msg"] for item in detail)
        raise APIError(detail)
    return response if raw else response.json()
