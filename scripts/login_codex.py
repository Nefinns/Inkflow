from openai_codex import Codex

from backend.providers.codex import metadata

if __name__ == "__main__":
    with Codex() as codex:
        login = codex.login_chatgpt()
        print("Abre esta URL únicamente en tu navegador local:")
        print(login.auth_url)
        login.wait()
        if not metadata(codex)["ready"]:
            raise SystemExit("No se pudo validar una sesión de ChatGPT.")
        print("Sesión de ChatGPT disponible.")
