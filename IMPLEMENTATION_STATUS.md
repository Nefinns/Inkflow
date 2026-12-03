# Estado de InkFlow Studio v0.1.0

## Verificación realizada

| Alcance | Resultado |
|---|---|
| Entorno de pruebas | Linux con Python 3.12.16. Compilación y `pip check` correctos. |
| Windows objetivo | Python 3.13.17 tiene instalador oficial. La resolución de todas las dependencias para Windows x64 y CPython 3.13 tuvo éxito en modo simulación. La ejecución en Windows queda pendiente. |
| Pytest | 28 aprobadas, 1 omitida y 2 advertencias de dependencias. La omitida corresponde a inferencia auténtica con Codex. |
| Embeddings | Se descargó el modelo indicado, se indexaron 10 fragmentos de 5 fuentes y se comprobó una consulta con ONNX real. |
| MCP | Herramienta editorial por stdio, persistencia local de canon y consulta remota a Wikimedia verificadas. |
| FastAPI y Streamlit | Ambos servidores respondieron. Streamlit creó y seleccionó una obra. La API importó un manuscrito de ejemplo y la navegación de revisión se comprobó. |
| Exportadores y flujo | PDF, DOCX, texto, reporte, diff, decisiones, checkpoint, reinicio y límite global de reparaciones probados. Los casos que necesitan inferencia usaron dobles identificados en el directorio de pruebas. |

Los resultados reproducibles de esta ejecución están en `evidence/pytest.log`, `evidence/rag.log` y `evidence/smoke.json`. El modo de producción invoca Codex. Los datos de prueba quedan en fixtures separados y nunca se devuelven como resultados del proveedor.

## Pendiente de validación e implementación

- El app-server de Codex devolvió `TransportClosedError` al inicializar su almacenamiento de estado en este entorno. Quedan pendientes la inferencia real de los cinco agentes y la observación de las herramientas que invoquen en una sesión autenticada del usuario. Sigue [INSTALLATION.md](INSTALLATION.md) y [TESTING.md](TESTING.md).
- La sesión y la cuota dependen de la cuenta y del SDK local. El costo monetario figura como N/D. Las cuotas de cuenta se omiten cuando el SDK no las expone en la interfaz utilizada.
- Se usó un esquema físico compacto de 20 tablas. Hallazgos, versión candidata, informe y referencias externas se conservan en los checkpoints. La tabla de relaciones de canon está modelada. Su edición y extracción se reservan para una ampliación. La interfaz y las herramientas permiten consultar y aprobar hechos con evidencia.
- Gemini, Turso, persistencia remota y despliegue en Render quedan como fase futura. Se incluyeron la interfaz del proveedor y el diseño de despliegue, sin recursos públicos activados.
- La cobertura de la rúbrica formal depende de cómo se interpreten el SDK de OpenAI y el requisito de MCP externo. El detalle figura en [REQUIREMENTS_MATRIX.md](REQUIREMENTS_MATRIX.md).

[Python 3.13.17](https://www.python.org/downloads/release/python-31317/) · [SDK Codex](https://github.com/openai/codex/tree/main/sdk/python)
