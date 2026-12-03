# Instalación local en Windows

## 1. Comprueba Python

Verifica que tienes Python **3.13.17** de 64 bits. Si ya lo instalaste, confirma la versión exacta. Python.org publicó instaladores para Windows de esa versión. [Página oficial de Python 3.13.17](https://www.python.org/downloads/release/python-31317/)

Abre PowerShell dentro de la carpeta que contiene `requirements.txt`.

```powershell
py --list
py -3.13 --version
py -3.13 -c "import sys; assert sys.version_info[:3] == (3,13,17), sys.version; print(sys.executable)"
```

Si `py -3.13` elige otra revisión, usa la ruta al `python.exe` de 3.13.17 que muestra el instalador o el lanzador. Con la versión correcta, crea el entorno. Llamar directamente a su ejecutable permite usar PowerShell y CMD sin cambiar políticas de ejecución.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
Copy-Item .env.example .env
```

En CMD usa `copy .env.example .env` en lugar de `Copy-Item`. Si activas el entorno, `python` equivale al ejecutable anterior. La resolución para Windows x64 y Python 3.13 se comprobó en este entorno de trabajo. La ejecución en tu equipo sirve para validar el binario y la sesión.

## 2. Prepara el índice y la cuenta

Configura en `.env` un `WIKIMEDIA_USER_AGENT` con un contacto si utilizarás consultas reales. Ejemplo de forma `InkFlowStudio/0.1 (contacto: tu-correo-de-proyecto)`. La instalación de `openai-codex` ya incluye su runtime asociado. [Documentación del SDK](https://github.com/openai/codex/tree/main/sdk/python)

```powershell
.\.venv\Scripts\python.exe -m scripts.init_db
.\.venv\Scripts\python.exe -m scripts.build_rag
.\.venv\Scripts\python.exe -m scripts.check_codex
```

El modelo E5 ONNX se descarga la primera vez. `python -m scripts.build_rag --offline` reconstruye el índice con los pesos locales. Para reintentar una descarga fallida, ejecuta el comando inicial otra vez. Si tu red usa SOCKS y Python señala que falta `socksio`, instálalo dentro de tu entorno y repite la descarga.

Si el diagnóstico pide autenticar, ejecuta lo siguiente y abre el enlace que muestra en tu navegador local. Después, repite `check_codex`. El modo local usa la sesión de ChatGPT. Se deja `CODEX_MODEL` vacío para elegir el modelo predeterminado disponible en esa cuenta.

```powershell
.\.venv\Scripts\python.exe -m scripts.login_codex
.\.venv\Scripts\python.exe -m scripts.check_codex
```

## 3. Abre la aplicación

Ejecuta `.\start.bat` desde PowerShell o abre el archivo con doble clic. Mantén las dos ventanas abiertas. Como alternativa, lanza un proceso por terminal desde la raíz.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Abre [InkFlow Studio](http://127.0.0.1:8501). Swagger está en [FastAPI /docs](http://127.0.0.1:8000/docs). Usa `Ctrl+C` en cada terminal para detener ambos servicios. Si cambias el puerto del backend, actualiza también `BACKEND_URL` en `.env`.

## 4. Prueba la entrega

```powershell
.\.venv\Scripts\python.exe -m pytest -m "not integration"
.\.venv\Scripts\python.exe -m scripts.demo --mode controlada
```

El segundo comando envía un texto ficticio a Codex, pregunta qué cambios quieres aprobar y guarda los archivos de evidencia en `outputs`. También admite `--mode analisis`, `--mode creativa` y la opción explícita `--wiki`.

| Síntoma | Acción |
|---|---|
| La página indica que FastAPI está apagado | Comprueba que `/health` responde en el puerto configurado y que Uvicorn sigue abierto. |
| El índice aparece pendiente | Ejecuta `build_rag`. Comprueba espacio en disco, conexión y ruta `RAG_PATH`. |
| El runtime de Codex se cierra | Comprueba que tu cuenta local puede escribir su carpeta de configuración de Codex y que el paquete runtime se instaló completo. |
| Sesión o cuota de Codex | Repite `check_codex` y revisa el estado en el cliente de Codex. La interfaz muestra N/D cuando el SDK omite datos de cuota. |
| PDF sin texto | Exporta a DOCX/TXT o realiza OCR con otra herramienta antes de importarlo. |
| Análisis interrumpido | Abre la ejecución anterior en Revisión editorial y usa Reanudar cuando aparezca. |
| SQLite ocupado | Detén la instancia duplicada y arranca de nuevo con un trabajador Uvicorn. |
