import json

from backend.config import Settings
from backend.providers.codex import CodexProvider

if __name__ == "__main__":
    status = CodexProvider(Settings()).status()
    print(json.dumps(status, ensure_ascii=False, indent=2))
    raise SystemExit(0 if status["ready"] else 1)
