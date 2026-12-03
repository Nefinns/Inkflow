from backend.config import Settings
from backend.repository import Repository

if __name__ == "__main__":
    settings = Settings()
    Repository(settings.database).initialize()
    print("SQLite inicializada.")
