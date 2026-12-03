import argparse
import json

from backend.config import Settings
from backend.providers.base import ProviderError
from backend.providers.codex import CodexProvider


def main() -> int:
    parser = argparse.ArgumentParser(description="Comprueba la sesión y el runtime local de Codex.")
    parser.add_argument("--detalle", action="store_true", help="Muestra el error original del runtime en esta terminal.")
    parser.add_argument("--cuota", action="store_true", help="Consulta el porcentaje usado en las ventanas de la cuenta.")
    args = parser.parse_args()
    settings = Settings()
    provider = CodexProvider(settings)
    if args.detalle:
        try:
            status = provider._worker({"operation": "status", "diagnostic_detail": True}, settings.codex_status_timeout)
        except ProviderError as error:
            print(str(error))
            return 1
    else:
        status = provider.status()
    status["configured_model"] = settings.model
    if args.cuota and status["ready"]:
        status["quota"] = provider.quota()
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0 if status["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
