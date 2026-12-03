# Actualización de InkFlow Studio v0.1.0

Esta actualización se instala encima del proyecto que ya descargaste. Incluye la pantalla de revisión rediseñada, los especialistas en paralelo y las revisiones en segundo plano. Puedes aplicarla directamente sobre la versión 0.1.0.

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
