# InkFlow Studio

- Ejecutar desde la raíz, preferiblemente con Windows y Python 3.13.17.
- Mantener FastAPI y Streamlit como dos puntos de entrada del mismo repositorio.
- Conservar los cinco roles LLM, texto original inmutable y checkpoints SQLite.
- Exigir decisiones explícitas y verificar el hash de la candidata antes de versionarla.
- Las herramientas del modelo pueden leer canon. La escritura requiere aprobación verificable del servicio.
- Las credenciales y los manuscritos privados se mantienen fuera del repositorio y del ZIP.
- Ejecutar `python -m pytest -m "not integration"` y registrar cualquier integración efectivamente probada.
