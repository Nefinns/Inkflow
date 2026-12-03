# Arquitectura de InkFlow Studio

Streamlit consume FastAPI por HTTP. El servicio común valida documentos, compila LangGraph y monta el checkpointer separado de la base de dominio. El proveedor Codex ejecuta cada rol en un hilo efímero con herramientas por lista de permiso. El coordinador genera el plan, hasta tres especialistas trabajan en paralelo y el supervisor valida los resultados reunidos. El entorno `INKFLOW_REVIEW_WORKERS` controla ese grado de concurrencia. El flujo no requiere una cuenta web adicional.

```mermaid
flowchart TD
    A["Streamlit"] --> B["FastAPI"]
    B --> C["Servicios editoriales"]
    C --> D["LangGraph"]
    C --> E["SQLite de dominio"]
    D --> F["Checkpoints SQLite"]
    D --> G["Codex SDK"]
    D --> H["RAG ONNX"]
    G --> I["MCP editorial"]
    G --> J["MCP de canon"]
    G --> K["MCP Wikimedia"]
    J --> E
    H --> E
```

| Rol LLM | Responsabilidad |
|---|---|
| Coordinador | Define prioridades y alcance a partir de género, restricciones y manuscrito. |
| Editor lingüístico | Propone localizaciones textuales. En modo creativo también genera la candidata y justificaciones. |
| Analista narrativo | Consulta canon, señala contradicciones y recoge hechos candidatos. |
| Asesor editorial | Usa evidencia RAG y herramientas de estructura y metadatos. |
| Supervisor | Evalúa la revisión y las restricciones, y solicita reparaciones dirigidas. |

La herramienta de escritura de canon se invoca desde el servicio por MCP stdio después de la aprobación final. El servidor recibe un ámbito de proyecto, un ID de aprobación y una carga que debe producir el hash registrado. La inferencia tiene acceso únicamente a `consultar_canon`. Wikimedia consulta la Action API de Wikipedia en español o inglés con dominios fijos. El diagnóstico depende de extractos públicos y referencias recibidas por la herramienta.

```mermaid
flowchart TD
    A["Análisis multiagente"] --> B{"Supervisor"}
    B -->|"Reparar hasta tres veces"| A
    B -->|"Revisión agotada"| J["Detenido"]
    B -->|"Controlada"| C["Decidir propuestas"]
    B -->|"Creativa"| D["Autorizar alcance"]
    B -->|"Análisis"| G["Aprobación final"]
    C --> E["Aplicar parches"]
    D --> F["Reescribir y justificar"]
    F -->|"Candidata válida"| G
    F -->|"Máximo agotado"| J
    E --> G
    G -->|"Aprobado"| H["Versionar y guardar canon"]
    G -->|"Rechazado"| I["Cerrar con reporte"]
```

El servicio registra la aprobación y los hashes autorizados en SQLite. El MCP publica la versión y los hechos en una misma transacción idempotente. Si falla, LangGraph conserva el nodo pendiente para recuperarlo sin duplicar versión ni permisos. El reporte preliminar y los borradores pueden descargarse durante la revisión. El manuscrito aprobado y el informe creativo definitivo requieren una ejecución completada y una versión nueva. La Biblia también permite una aprobación explícita e idempotente de hechos desde el historial, con su propia autorización vinculada al análisis de origen.

Los parches usan offsets de caracteres Unicode y una coincidencia literal inequívoca. Los solapamientos se rechazan antes de ejecutar el nodo. La versión creativa usa un diff determinista por líneas. El sistema detecta grupos omitidos, duplicados y categorías declaradas fuera de permiso. El supervisor evalúa el significado de los cambios. El autor revisa tanto la original como la candidata y aprueba su hash junto con el informe.

## Modelo de datos implementado

```mermaid
erDiagram
    PROJECT ||--o{ MANUSCRIPT : contiene
    MANUSCRIPT ||--o{ VERSION : versiona
    VERSION ||--o{ CHAPTER : organiza
    CHAPTER ||--o{ PARAGRAPH : contiene
    VERSION ||--o{ ANALYSIS : origen
    ANALYSIS ||--o{ APPROVAL : requiere
    ANALYSIS ||--o{ AGENT_RUN : ejecuta
    AGENT_RUN ||--o{ TOOL_CALL : registra
    PROJECT ||--o{ CANON_ELEMENT : define
    CANON_ELEMENT ||--o{ CANON_ATTRIBUTE : documenta
```

| Datos | Identidad y dependencia |
|---|---|
| Manuscrito y versión | La versión se identifica por ID o por manuscrito y número. Su versión padre debe pertenecer al mismo manuscrito. Los párrafos y títulos se guardan por capítulo. |
| Análisis, permiso y decisión | El análisis parte de una versión. El par análisis/categoría identifica permisos. El par análisis/propuesta identifica una decisión de corrección. |
| Aprobación | El par análisis/fase identifica un evento. Incluye el hash aprobado. La autorización de canon enlaza proyecto y sello de hechos. |
| Canon | Proyecto, tipo y nombre identifican un elemento. Un hecho conserva atributo, valor, versión, párrafo y aprobación. Las relaciones están modeladas para uso futuro. |
| Traza | Cada ejecución tiene rol, fase, hilo, modelo, tiempos y tokens disponibles. Las llamadas de herramienta se ligan a la ejecución y guardan un resumen sin texto del manuscrito. |
| RAG | Documento por revisión, fragmento e embedding identificado por fragmento/modelo. La evidencia liga análisis y vector recuperado. |

La base utiliza valores escalares para el dominio, filas puente para permisos y evidencia y claves compuestas para dependencias de pares. Texto literario, vectores y detalles técnicos serializados son cargas unitarias. El criterio de 3FN se aplica a las entidades relacionales de arriba. Se conserva el rol y el modelo reportado como observación histórica de la ejecución. La implementación compacta los resultados, la auditoría editorial, las diferencias y las referencias externas en el checkpoint tipado. Este esquema de 20 tablas materializadas omite catálogos y entidades de auditoría separadas del ERD maestro de 39. Consulta `backend/schema.sql` para las restricciones efectivas.

## Procesamiento y seguridad local

Los PDF digitales pueden perder orden o saltos de línea durante la extracción. El DOCX exportado conserva texto y encabezados editables. Los bytes del original se guardan únicamente cuando el autor lo elige. Las rutas de configuración se resuelven desde la raíz. Streamlit escapa el texto del manuscrito que se muestra como HTML. Los checkpoints conservan borradores y deben permanecer en un directorio privado. Mantén los dos procesos enlazados a localhost.

[LangGraph y checkpoints](https://docs.langchain.com/oss/python/langgraph/interrupts) · [SDK de Codex](https://github.com/openai/codex/tree/main/sdk/python) · [Modelo E5](https://huggingface.co/intfloat/multilingual-e5-small)

## Ejecución en segundo plano

La interfaz solicita `background=true` al iniciar, reanudar o recuperar una revisión. FastAPI responde con HTTP 202 y el identificador. Un trabajador procesa la cola por orden y los especialistas de cada revisión pueden trabajar en paralelo. La interfaz consulta el estado sin bloquear la navegación. Las llamadas a la API en modalidad síncrona siguen disponibles para los consumidores existentes.

El checkpoint inicial se escribe antes de encolar cada análisis. Cada rol guarda su informe y sus referencias en review_report, con una clave por ejecución, ciclo y rol. El grafo reúne los informes en un checkpoint antes de llamar al supervisor. Una recuperación dentro de la etapa de revisión recupera de SQLite los roles ya terminados. El estado de la cola vive en el proceso de Uvicorn. Tras una interrupción del proceso, SQLite permite reanudar fases recuperables desde el historial. La aprobación de cada etapa conserva su validación de fase y hash.
