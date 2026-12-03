# Preparación para Render

La entrega v0.1.0 se ejecuta en localhost con dos procesos. `render.yaml` contiene una plantilla comentada de planificación. La implementación remota requiere completar y validar los adaptadores y las condiciones de operación.

| Componente | Trabajo pendiente |
|---|---|
| Gemini API | Implementar `LLMProvider` con salida estructurada, funciones editoriales y trazas reales. Comprobar tratamiento de datos, cuotas y elegibilidad antes de usar manuscritos inéditos. |
| Turso | Implementar un repositorio remoto y verificar transacciones, autorización de canon y migraciones. Definir almacenamiento duradero para checkpoints y archivos por separado. |
| Render | Medir RAM de ONNX, definir disco y retención, limitar acceso y ejecutar la prueba de extremo a extremo. |
| Modo directo | Reutilizar la capa de servicios desde Streamlit si se elige una sola instancia. El modo actual usa la API. |
| Usuarios | Añadir identidad, propietario, ACL y políticas de borrado antes de persistir trabajos de varias personas. |

Un despliegue de demostración puede usar un texto ficticio dentro de un espacio privado y un proveedor habilitado. Mantén las claves en variables de entorno administradas. Verifica permisos de carga, validación de respuestas, cambios de cuota y recuperación de una operación interrumpida antes de compartir la URL.

[Render](https://render.com/docs) · [Gemini API](https://ai.google.dev/gemini-api/docs) · [Turso](https://docs.turso.tech/)
