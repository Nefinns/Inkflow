# Matriz de implementación y verificación

| ID | Implementación | Evidencia y estado |
|---|---|---|
| A01 | SDK `openai-codex`, autenticación desde scripts | Dependencias y firmas verificadas. Inferencia real mediante cuenta de ChatGPT pendiente. Confirma con el profesor si pide el paquete `openai` literal. |
| A02 | `backend/workflow.py` y `backend/service.py` | Grafo y persistencia verificados en pruebas. |
| A03 | Cinco roles configurados en `backend/workflow.py` | Enrutamiento verificado con doble de prueba. Inferencia real pendiente de sesión. |
| A04 | Seis funciones en `backend/tools.py` | Contratos probados. Hay verificación de llamadas reales en la ruta Codex, pendiente de ejecución con cuenta. |
| A05 | RAG E5, ONNX, corpus de cinco guías y SQLite | Embeddings reales y top-k comprobados. |
| A06 | Canon MCP stdio con `consultar_canon` y `guardar_canon` | Pruebas de SQLite y escritura real por MCP. |
| A07 | Wikimedia MCP stdio y MediaWiki Action API | Consulta real comprobada. El servidor MCP corre localmente y la API consultada es remota. Confirma la interpretación de la rúbrica si exige un servidor MCP remoto. |
| A08 | Checkpointer y canon persistente | Reinicio, recuperación y archivos SQLite independientes comprobados. |
| A09 | Eventos de agentes, herramientas, E5 y decisiones | Métricas verificadas en pruebas del flujo. Tokens, modelo y cuota de cuenta requieren prueba autenticada. |
| A10 | `interrupt` y `Command(resume=...)` | Aprobaciones y rechazos comprobados. |
| A11 | Contador de reparaciones compartido | Máximo de tres comprobado. |
| A12 | Pruebas unitarias, API y de integración | Consulta [TESTING.md](TESTING.md) y el reporte de ejecución incluido. |
| A13 | Exportadores JSON/MD técnicos y reporte editorial | Exportación comprobada. El ZIP incluye evidencia literal de verificaciones ejecutadas. |
| A14 | `data/evaluation/casos.jsonl` | 40 registros ficticios con expectativas. |
| E01 | Streamlit en tema oscuro y violeta | Inicio y navegación comprobados. Flujo con Codex autenticado pendiente. |
| E02 | `render.yaml` y documentación de arquitectura futura | Diseño de despliegue. Implementación de Gemini y Turso y verificación de una URL quedan pendientes. |

La matriz se basa en los requisitos reconstruidos en el documento de contexto. Una rúbrica independiente puede exigir una interpretación académica distinta.
