# Pruebas y evaluación

## Pruebas reproducibles

```powershell
python -m compileall -q backend frontend scripts tests
python -m pip check
python -m pytest -m "not integration"
```

Las pruebas offline usan dobles de inferencia únicamente en `tests/conftest.py`. Ejecutan estados reales de LangGraph, un checkpointer real, SQLite y el servidor MCP local por stdio. Cubren formatos, rechazos, offsets Unicode, parches solapados, interrupción, recuperación, veto del supervisor, generación de informes y endpoints HTTP.

Para comprobar embeddings reales instala los pesos y ejecuta la prueba específica. Activa únicamente las integraciones que quieras ejecutar.

```powershell
python -m scripts.build_rag
python -m pytest tests/test_integrations.py::test_rag_real -q
$env:INKFLOW_TEST_WIKIMEDIA="1"
python -m pytest tests/test_integrations.py::test_wikimedia_real -q
$env:INKFLOW_TEST_CODEX="1"
python -m pytest tests/test_integrations.py::test_codex_five_roles_real -q
```

En CMD define las variables con `set NOMBRE=1`. La última prueba consume cuota, usa un texto ficticio y comprueba cinco inferencias y siete llamadas observadas, seis de herramientas Python más una lectura de canon. Consulta también el diagnóstico con `python -m scripts.check_codex`. Para comprobar escritura y memoria con la sesión real, usa `python -m scripts.demo --mode controlada`, aprueba al menos un hecho de canon y vuelve a analizar el mismo manuscrito desde la interfaz.

## Dataset

`data/evaluation/casos.jsonl` contiene 40 casos ficticios con un resultado esperado cualitativo. Regénéralo con `python -m scripts.build_evaluation`. El corpus de RAG vive en `backend/knowledge` y contiene cinco guías editoriales.

Para una evaluación académica, registra modelo, modalidad, fecha y los ID analizados. Califica la pertinencia de las observaciones, fidelidad de parches, trazabilidad y falsos positivos mediante revisión humana. El dataset incluye casos deliberadamente correctos y licencias narrativas. Los resultados incluidos cubren comportamiento de software y las integraciones indicadas en [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Secuencia de aceptación

1. Carga el ejemplo, revisa encabezados y fragmentos y consulta el estado del proveedor.
2. Abre una edición controlada. Alterna entre aceptar, editar y rechazar, previsualiza y cierra la ventana.
3. Reinicia Uvicorn y recupera el análisis. Aprueba la candidata y sus hechos de canon. Contrasta el DOCX final con el original.
4. Inicia una edición creativa y elige los permisos. Revisa la candidata y cada justificación antes de aprobar.
5. Descarga manuscrito, reporte editorial, informe creativo y evidencias JSON/Markdown. Comprueba los cinco roles y las llamadas MCP que el modelo realizó.
