# Actualización de InkFlow Studio v0.1.0

Esta actualización se instala encima del proyecto que ya descargaste. Incluye la pantalla de revisión rediseñada, los especialistas en paralelo y las revisiones en segundo plano. Este parche acumulativo se comprobó sobre el ZIP Inkflow-desarrollo (3)(1).

## Aplicar en Windows

1. Espera a que finalice cualquier revisión en curso. Detén Uvicorn y Streamlit con **Ctrl+C** en sus ventanas de PowerShell.
2. Descomprime el ZIP en la **raíz de tu proyecto actual**, la misma carpeta donde tienes `requirements.txt`, `.venv`, `backend` y `frontend`. Al descomprimir, confirma el reemplazo de los archivos de código incluidos. El ZIP contiene rutas relativas a esa carpeta.
3. Desde la raíz, inicia el backend en una ventana.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

4. Abre una segunda ventana en la misma carpeta e inicia el frontend.

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

5. Abre [InkFlow Studio](http://127.0.0.1:8501). En **Revisión editorial**, usa **Manuscrito** para elegir la versión y **Historial** para abrir una revisión anterior. Usa **Nuevo análisis** para medir el tiempo con el cambio de rendimiento activo.

## Flujo y rendimiento

El coordinador prepara el plan. A continuación se pueden ejecutar juntos los tres especialistas. El supervisor espera sus resultados y evalúa la revisión. La aprobación individual y la aprobación final siguen formando parte del flujo. Un fallo reparable de un especialista permite reutilizar los resultados que ya llegaron correctamente.

El valor predeterminado es tres especialistas simultáneos. Si Codex limita la concurrencia o tu equipo se satura, puedes poner `INKFLOW_REVIEW_WORKERS=2` en el `.env` y reiniciar Uvicorn. El valor `1` ejecuta esta etapa en serie.

Se comprobó el orden y la concurrencia con un proveedor de prueba, además de la edición y aprobación por la interfaz. El tiempo real con una cuenta de Codex en Windows queda pendiente de medición. Consulta **Observabilidad** para leer la latencia de los roles. Para el tiempo total, mide desde **Analizar manuscrito** hasta que aparezcan las propuestas. Las latencias de los especialistas se solapan.

## Navegar mientras se ejecuta una revisión

Después de pulsar **Analizar manuscrito**, puedes abrir **Mis obras**, **Biblia narrativa**, **Publicación** u **Observabilidad**. El backend continúa con la revisión aunque cambies de pantalla o cierres la pestaña de Streamlit. Mantén Uvicorn en funcionamiento.

La barra lateral muestra **En cola** o **En ejecución** durante el procesamiento. Para volver al resultado, entra a **Revisión editorial**, elige el manuscrito, la versión y la modalidad, y abre **Historial**. Si permaneces en la revisión activa, la pantalla se actualiza automáticamente. Cuando la ejecución llega a una aprobación, espera tu decisión.

Si el backend se interrumpe, vuelve a iniciarlo y consulta la ejecución en el historial. Usa **Reanudar ejecución interrumpida** cuando aparezca. Una operación que esperaba tu aprobación al momento de la interrupción puede requerir que la confirmes otra vez.

## Edición creativa parcial y lectura del manuscrito

El límite predeterminado es 2,000 palabras. Si el manuscrito lo supera, **Nuevo análisis** muestra cuántas palabras tiene y ofrece continuar con el inicio. Al confirmar, los agentes reciben únicamente las primeras 2,000 palabras del original. InkFlow añade localmente el resto del texto a la versión reescrita, incluso si el corte cae en medio de un párrafo. El informe creativo describe los cambios dentro del fragmento. El límite puede variar si se configuró `MAX_CREATIVE_WORDS`.

La vista de lectura agrupa secuencias de palabras que llegaron como párrafos sueltos y ajusta el texto al ancho del panel. La corrección activa se identifica con un fondo en el párrafo y un resaltado en el fragmento exacto. En **Ir a corrección** puedes saltar a una sugerencia y ver cuáles siguen pendientes. Los ajustes de lectura se aplican únicamente en pantalla.

Para diagnosticar Codex, ejecuta el comando en PowerShell con el nombre del módulo tal como aparece aquí. El punto final produciría un error de importación.

```powershell
.\.venv\Scripts\python.exe -m scripts.check_codex
```

## Biblioteca y diagnóstico de Codex

En **Mis obras**, crea una ficha por proyecto y selecciona **Abrir obra** antes de cargar sus manuscritos. El selector **Obra** de la barra lateral permite cambiar de proyecto desde cualquier sección. El historial y la biblia narrativa corresponden a la obra activa. Puedes recargar la página para volver a la misma obra. InkFlow conserva los proyectos, manuscritos y revisiones en sus bases SQLite existentes.

Si una revisión muestra `TransportClosedError`, ejecuta el diagnóstico desde la raíz del proyecto. El punto final tras el nombre de módulo genera un error de importación. La opción `--detalle` muestra en PowerShell el mensaje original del runtime para identificar por qué cerró la conexión.

```powershell
.\.venv\Scripts\python.exe -m scripts.check_codex --detalle
```

## Rendimiento y errores de Codex

En PowerShell, arranca Uvicorn como de costumbre. Durante cada análisis, su terminal registra el comienzo y el final de cada agente, el ciclo y el tiempo transcurrido. Las llamadas a Codex se ejecutan en un proceso aislado. InkFlow establece estos límites predeterminados, que puedes ajustar en `.env` y aplicar reiniciando Uvicorn.

```dotenv
INKFLOW_CODEX_TIMEOUT=240
INKFLOW_CODEX_STATUS_TIMEOUT=30
```

El primer límite abarca el arranque, el hilo y la respuesta de cada llamada. El segundo abarca el diagnóstico. Si se agota el plazo, InkFlow termina el proceso de esa llamada, registra el agente y la última etapa conocida, y deja avanzar la cola. El plazo corresponde a cada llamada, por lo que una revisión completa puede durar más.

El coordinador recibe un esquema y un fragmento inicial. Los especialistas mantienen su revisión del texto. InkFlow reutiliza los datos de sesión durante dos minutos, conserva los resultados válidos cuando se repite la supervisión por un fallo de formato y reutiliza la reescritura cuando necesita regenerar sus justificaciones. La vista creativa mantiene las decisiones del autor.

La interfaz muestra el código, el agente y la etapa cuando están disponibles. Para leer el error original en tu terminal, ejecuta desde la raíz del proyecto:

```powershell
.\.venv\Scripts\python.exe -m scripts.check_codex --detalle
```

Este diagnóstico también tiene plazo. Un fallo de arranque detallado describe el estado actual de Codex en ese equipo. Los tiempos comparativos con una cuenta real y la terminación del árbol de procesos en Windows requieren verificación local. El paquete incluye las mejoras anteriores de **Mis obras**.

## Corregir un manuscrito después de una interrupción

1. Abre **Revisión editorial**, elige el manuscrito y selecciona su ejecución en **Historial**.
2. Pulsa **Abrir revisión manual**. Si falló antes del primer hallazgo, puedes empezar con el texto original. Una edición controlada continúa en la misma ejecución. Para un análisis editorial o creativo detenido se abre una edición controlada vinculada al original. Puedes volver al historial para consultar la ejecución de origen.
3. Usa **Agregar corrección manual**. Elige el párrafo, copia el fragmento y escribe el reemplazo. Si el mismo fragmento aparece varias veces, selecciona una aparición. Pulsar **Agregar a las propuestas** guarda la propuesta. Después pulsa **Aceptar** para incluirla en tu selección. También puedes revisar hallazgos existentes con **Aceptar**, **Rechazar** o **Aceptar con edición**, según el tipo de hallazgo.
4. Puedes descargar la selección con **Descargar borrador DOCX**. Para guardar una versión, pulsa **Previsualizar y finalizar**, revisa el texto y pulsa **Aprobar y guardar versión**. La edición de un dato histórico por parte del autor se registra como propuesta manual.
5. Si prefieres que los agentes terminen una ejecución interrumpida y el historial ofrece **Reanudar ejecución interrumpida**, elige esa acción antes de abrir la revisión manual.

### Tiempo, ciclos y compatibilidad

Conserva `MAX_RETRIES=1` para la demostración. Incluye el ciclo inicial 0 y una reparación. El valor 2 permite una segunda reparación. La aprobación humana está disponible independientemente de ese límite. El presupuesto de reparaciones de una ejecución creativa es compartido entre revisión y reescritura.

Desde esta actualización se guarda cada informe de revisión en SQLite al terminar el rol. Una recuperación del mismo ciclo reutiliza los informes completos y sus referencias. Las ejecuciones antiguas pueden recuperar lo que ya conservaron en sus checkpoints. Si el proceso terminó antes de guardar un informe antiguo, todavía puedes editar por tu cuenta. Tras una edición manual, la vista previa y la aprobación final se procesan localmente. Los informes en curso que quedaron sin guardar se vuelven a solicitar si eliges reanudar con agentes.

El presupuesto de hallazgos solicitado depende de la longitud del texto. Para un escrito de hasta 500 palabras, el editor recibe como máximo seis propuestas y el narrativo tres observaciones y cuatro hechos de canon. El narrativo recibe las referencias ya recuperadas al reparar su informe. Si la supervisión editorial rechaza el informe sin señalar ningún rol para repararlo, el flujo se detiene y ofrece revisión manual.

La tabla de informes parciales se crea al iniciar Uvicorn. El ZIP contiene únicamente archivos de proyecto, documentación y pruebas. Conserva tus dos archivos SQLite y tu configuración local al instalarlo.

## Descargar una edición creativa y filtrar la Biblia narrativa

Cuando termine la supervisión de la reescritura, abre **Exportar → Versión creativa para revisar** y elige DOCX, Markdown o TXT. La descarga incluye la candidata completa y está disponible antes de **Aprobar resultado**. Usa esta última acción si también quieres guardar una versión en InkFlow.

En **Biblia narrativa**, puedes combinar la búsqueda por nombre, atributo o valor con los filtros **Tipo** y **Estado**. La sección **Ejecución de origen** permite cambiar de dónde provienen los hechos detectados. Los hechos del canon aprobado siempre corresponden a la obra seleccionada.

## Reducir el trabajo de los agentes

Las herramientas locales del editor y del narrativo consultan el texto del análisis directamente. Los agentes reciben referencias de párrafo más compactas, buscan menciones en una sola llamada y priorizan los hallazgos de mayor impacto. Se retiran los reemplazos idénticos antes de enviar el informe al supervisor. Las reparaciones reutilizan los informes válidos.

Si un PDF importado antes de este parche aparece dividido palabra por palabra, puedes cargarlo de nuevo para un análisis nuevo. Las nuevas importaciones agrupan esos fragmentos por página. Para retomar un resultado anterior, selecciona el manuscrito que ya figuraba en su historial.

Si quieres limitar la ejecución inicial y sus reparaciones a los ciclos 0 y 1, pon `MAX_RETRIES=1` en tu `.env` y reinicia Uvicorn. El valor `0` permite solo el ciclo inicial. En edición creativa, el mismo límite se comparte entre la revisión y la reescritura. Mantén `REASONING_EFFORT=low` para la primera comparación. En **Observabilidad** puedes consultar la latencia y los tokens registrados de cada llamada cuando estén disponibles. Las pruebas locales usan un proveedor simulado. La mejora de tiempo y cuota requiere medir una ejecución real con Codex.

## Revisar con una conexión inestable

En **Edición controlada**, InkFlow conserva los informes de los especialistas antes de supervisarlos. Si el supervisor encuentra problemas o vence su plazo, las propuestas disponibles pasan a la pantalla de decisiones con un aviso. El autor decide qué aplicar y revisa la versión candidata antes de aprobarla. `MAX_RETRIES` sigue fijando cuántas reparaciones están permitidas. En edición controlada se reserva para fallos reparables de los especialistas. Si reinicias InkFlow después de que se guardó ese checkpoint, **Reanudar ejecución interrumpida** continúa desde la supervisión.

- **Descargar borrador DOCX** prepara la selección sin cerrar la revisión. Conserva los cambios pendientes y puedes volver a descargar cuando elijas otros.
- Si ya guardaste una versión parcial, abre su ejecución en **Historial** y pulsa **Continuar revisión pendiente**. La continuación arranca con las decisiones registradas y aplica la selección acumulada al original al crear otra versión. Las versiones ya publicadas se conservan.
- En **Biblia narrativa → Ejecución de origen**, selecciona una ejecución con hechos detectados y usa **Aprobar hechos y guardar en canon**. Puedes hacerlo aunque ya hayas exportado el manuscrito. InkFlow también recupera los candidatos que una edición manual anterior dejó en los informes del narrativo, si ese informe se guardó.
- Para la demostración, prepara una ejecución antes de llegar al lugar. Revisar sus resultados, abrir una continuación, aprobar hechos y exportar funcionan localmente. Un análisis nuevo con Codex necesita conexión.

El agente editorial recibe metadatos, encabezados y un fragmento inicial. Su herramienta de estructura lee el texto completo localmente. El narrativo limita sus hallazgos y la lectura de canon. Las observaciones factuales sin una referencia de Wikimedia recuperada se muestran como consultas. La mejora de latencia y cuota en una conexión real debe medirse por separado.

## Actividad y selección de cambios

- Abre una ejecución en curso en **Revisión editorial** para ver qué agentes están trabajando y cuáles terminaron en cada ciclo. El panel se actualiza cada tres segundos. Al finalizar, **Observabilidad** conserva las métricas.
- En controlada, **Ubicación de la corrección** permite elegir entre citas repetidas. InkFlow también reconoce diferencias de espacios, saltos y comillas. Si la cita no se encuentra, **Editar propuesta** permite indicar un fragmento exacto del párrafo. Las observaciones sin reemplazo son consultas.
- En creativa, autoriza la reescritura y, en la aprobación final, revisa **Grupos de cambios que aceptas**. Puedes quitar grupos, descargar el DOCX de la selección o guardar la combinación elegida. Las fuentes vinculadas al cambio aparecen junto al grupo. Las demás consultas aparecen en **Fuentes consultadas durante el análisis**.
- Descarga otra vez los DOCX anteriores si el texto quedó palabra por palabra. La exportación recompone secuencias verticales sin cambiar la versión guardada.

## Aceptar una consulta con edición manual

Puedes abrir una edición controlada detenida con **Abrir revisión manual** desde el historial aunque la ejecución solo haya guardado consultas ligadas a párrafos. En una consulta sin reemplazo listo, usa **Aceptar con edición**, copia un fragmento exacto, escribe tu cambio y pulsa **Aceptar corrección**. Se registra como una edición del autor. La verificación de la fuente y el texto original permanecen independientes de esta decisión.

## Elegir el modelo y consultar el consumo

En **Revisión editorial → Nuevo análisis**, pulsa **Cargar modelos de mi cuenta** y elige el **Modelo del análisis**. La opción predeterminada usa `CODEX_MODEL` cuando está configurado o el modelo predeterminado de Codex. El modelo de una ejecución nueva se guarda en su checkpoint y se reutiliza en las reparaciones y en la reescritura creativa.

En **Observabilidad**, abre la ejecución para ver los tokens informados de entrada, salida y total, junto al número de llamadas medidas. Las cifras de caché y razonamiento son desgloses. Las llamadas antiguas pueden conservar solo la última muestra y las interrumpidas pueden carecer de métricas. El total mostrado cubre las llamadas con acumulado disponible.

Pulsa **Consultar cuota de Codex** para leer el uso de las ventanas de la cuenta. Si consultas antes y después de analizar, en la misma sesión de Streamlit, se muestra la diferencia en puntos porcentuales cuando Codex identifica la misma cuenta, la misma ventana y la misma fecha de reinicio. Esa diferencia incluye actividad concurrente de otras sesiones. También puedes consultar la cuota desde PowerShell con `.\.venv\Scripts\python.exe -m scripts.check_codex --cuota`.

## Correcciones compatibles, edición creativa y ficha de la obra

En **Edición controlada**, si intentas aceptar una corrección que pisa una selección anterior, InkFlow muestra los identificadores y el párrafo en conflicto. En **Otras acciones**, puedes aprobar en bloque las correcciones compatibles. Si abriste una sesión con solapamientos ya seleccionados, **Descargar borrador DOCX** conserva la primera corrección aceptada en cada conflicto, incluye los demás cambios compatibles y muestra qué propuestas quedaron fuera. **Dejar las omitidas pendientes** permite ajustar esa selección para finalizar la revisión.

En **Edición creativa → Nuevo análisis**, **Generar corrección automática** inicia el análisis y la reescritura en la misma ejecución. La vista previa permite descargar la versión corregida, guardar todos los cambios con **Aprobar todo y guardar** o elegir grupos para **Aprobar selección**. Para una obra que supera el límite creativo configurado, la reescritura cubre el tramo indicado por la pantalla.

En **Mis obras** o **Publicación**, **Editar autor y sinopsis** guarda los datos de la obra. En **Edición controlada** puedes aceptar propuestas para esos campos cuando coincidan con la ficha que se analizó. Los cambios sugeridos se guardan con la aprobación final.
