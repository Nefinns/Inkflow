# InkFlow Studio v0.1.0

Asistente editorial local para revisar manuscritos en español. El escritor conserva el original y aprueba cada resultado antes de añadir una versión al historial.

| Modalidad | Resultado |
|---|---|
| Análisis editorial | Diagnóstico de lenguaje, estilo, continuidad, preparación para publicar y referencias opcionales. |
| Edición controlada | Aplica porciones exactas que apruebes o edites individualmente. |
| Edición creativa | Reescritura con permisos explícitos, comparación y registro justificado de diferencias. |

Importa PDF digital, DOCX, TXT o Markdown. Descarga el reporte editorial y el informe creativo en PDF, TXT o Markdown. Los manuscritos aprobados se exportan en DOCX, TXT o Markdown. La evidencia técnica se descarga en JSON o Markdown desde **Observabilidad**.

1. Sigue [INSTALLATION.md](INSTALLATION.md) para preparar Python 3.13.17, SQLite, E5 y Codex local.
2. Abre la interfaz en [localhost:8501](http://127.0.0.1:8501) y crea una obra.
3. Carga [el manuscrito ficticio de ejemplo](data/samples/la-ultima-senal.md) y realiza una revisión.
4. Consulta [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) y [REQUIREMENTS_MATRIX.md](REQUIREMENTS_MATRIX.md) antes de presentar la entrega académica.

El texto del manuscrito se envía a Codex durante el análisis. SQLite y los checkpoints conservan material de trabajo local, incluidos borradores y decisiones. Activa Wikimedia únicamente para consultas pertinentes al mundo real. Cada consulta debe usar términos públicos breves.

[Arquitectura](ARCHITECTURE.md) · [Pruebas](TESTING.md) · [Despliegue futuro](DEPLOYMENT.md)
