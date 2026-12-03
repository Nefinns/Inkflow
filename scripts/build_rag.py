import argparse

from backend.config import Settings
from backend.rag import RagIndex
from backend.repository import Repository

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Construye el índice semántico editorial.")
    parser.add_argument("--offline", action="store_true", help="Usa los pesos previamente descargados.")
    args = parser.parse_args()
    settings = Settings()
    repository = Repository(settings.database)
    repository.initialize()
    index = RagIndex(settings, repository)
    if not args.offline:
        index.download()
    print(f"Fragmentos indexados: {index.build()}")
    for row in index.search("Preparación de metadatos para publicación"):
        print(f"{row['id']} · {row['score']:.4f}")
