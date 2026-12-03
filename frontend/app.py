"""Interfaz local de InkFlow Studio."""
from html import escape
from pathlib import Path

import streamlit as st

from api_client import APIError, request

st.set_page_config(page_title="InkFlow Studio", page_icon="✒️", layout="wide")
st.html("""
<style>
.inkflow-manuscript {
    background: #21192C; padding: 1.4rem 1.6rem; border: 1px solid #40324F;
    border-radius: .7rem; color: #F4EFFA; font-family: Georgia, serif;
    font-size: 1.08rem; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere;
    max-height: 32rem; overflow-y: auto;
}
.inkflow-manuscript mark {background: #6D28D9; color: #FFFFFF; border-radius: 3px;}
.inkflow-meta {color:#C4B5FD; font: 0.85rem system-ui, sans-serif; padding-bottom:.35rem;}
</style>
""")

MODES = {"Análisis editorial": "analisis", "Edición controlada": "controlada", "Edición creativa": "creativa"}
STATUS = {"awaiting_decisiones": "Revisión de propuestas", "awaiting_creativa": "Autorización creativa",
          "awaiting_final": "Aprobación final", "completed": "Completado", "failed": "Revisión detenida",
          "rejected": "Cancelado", "running": "En ejecución"}
GENRES = {"Realista": "realista", "Histórica": "historica", "Ciencia ficción": "ciencia ficcion",
          "Fantasía": "fantasia", "Otro": "otro"}
LEVELS = {"ligera": ["lenguaje", "continuidad"],
          "moderada": ["lenguaje", "continuidad", "dialogo", "ritmo", "descripcion"],
          "profunda": ["lenguaje", "continuidad", "dialogo", "ritmo", "descripcion", "estructura", "trama", "contenido"]}
CHANGE_LABELS = {"lenguaje": "Lenguaje", "continuidad": "Continuidad", "dialogo": "Diálogo", "ritmo": "Ritmo",
                 "descripcion": "Descripción", "estructura": "Estructura", "trama": "Trama", "contenido": "Contenido nuevo"}


def update(method, endpoint, **kwargs):
    with st.spinner("Procesando la solicitud…"):
        result = request(method, endpoint, **kwargs)
    st.session_state.pop("download", None)
    return result


def manuscript_card(rows, observation=None):
    snippets = []
    for row in rows:
        text = escape(row["text"])
        if observation and observation["paragraph_id"] == row["id"]:
            term = escape(observation["original"] or "")
            if term and term in text:
                text = text.replace(term, f"<mark>{term}</mark>", 1)
            text = f'<div class="inkflow-meta">{escape(row["id"])}</div>' + text
        if row["heading"]:
            text = f"<strong>{text}</strong>"
        snippets.append(text)
    st.html('<div class="inkflow-manuscript">' + "\n\n".join(snippets) + "</div>")


def works(project, health):
    st.title("Mis obras")
    with st.expander("Nueva obra", expanded=project is None):
        with st.form("new-project-form"):
            title = st.text_input("Título", max_chars=200)
            author = st.text_input("Autor", max_chars=200)
            genre = st.selectbox("Género", list(GENRES))
            description = st.text_area("Descripción", max_chars=3000)
            if st.form_submit_button("Crear obra", type="primary"):
                result = update("POST", "/projects", json={"title": title, "author": author,
                    "genre": GENRES[genre], "description": description})
                st.session_state.next_project = result["id"]
                st.rerun()
    if project is None:
        return
    st.subheader(project["title"])
    cols = st.columns(2)
    with cols[0]:
        st.caption(f"PDF digital, DOCX, TXT o MD · Hasta {health['max_upload_bytes'] // 1024**2} MB y "
                   f"{health['max_words']:,} palabras")
        with st.form(f"upload-{project['id']}", clear_on_submit=True):
            file = st.file_uploader("Manuscrito", type=["pdf", "docx", "txt", "md"])
            title = st.text_input("Título del manuscrito", value=project["title"], max_chars=200)
            language = st.text_input("Idioma (código)", value="es", max_chars=12)
            keep = st.checkbox("Conservar también los bytes del original en SQLite")
            if st.form_submit_button("Cargar manuscrito", type="primary"):
                if not file:
                    st.warning("Elige un archivo.")
                elif file.size > health["max_upload_bytes"]:
                    st.error("El archivo supera el límite de carga.")
                else:
                    update("POST", "/manuscripts", files={"file": (file.name, file.getvalue(), file.type)},
                           data={"project_id": project["id"], "title": title, "language": language, "keep_original": str(keep)})
                    st.rerun()
    with cols[1]:
        items = request("GET", f"/projects/{project['id']}/manuscripts")
        if not items:
            st.info("Carga el primer manuscrito para iniciar una revisión.")
        for item in items:
            versions = request("GET", f"/manuscripts/{item['id']}/versions")
            with st.container(border=True):
                st.write(item["title"])
                st.caption(f"{item['language']} · {len(versions)} versiones")
                for version in versions:
                    st.text(f"v{version['number']} · {version['kind']} · {version['filename']}")


def history(project):
    manuscripts = request("GET", f"/projects/{project['id']}/manuscripts")
    if not manuscripts:
        st.info("Carga un manuscrito desde Mis obras.")
        return None, None
    titles = {item["id"]: item["title"] for item in manuscripts}
    selected = st.selectbox("Manuscrito", titles, format_func=titles.get, key=f"work-{project['id']}")
    versions = request("GET", f"/manuscripts/{selected}/versions")
    labels = {v["id"]: f"v{v['number']} · {v['kind']}" for v in versions}
    version = st.selectbox("Versión de origen", labels, format_func=labels.get, key=f"version-{selected}")
    return version, request("GET", f"/versions/{version}/analyses")


def new_analysis(version, health):
    with st.expander("Nuevo análisis", expanded=False):
        mode = MODES[st.radio("Modalidad", list(MODES), horizontal=True, key=f"mode-{version}")]
        level = "ligera"
        allowed = []
        if mode == "creativa":
            level = st.selectbox("Intensidad", ["ligera", "moderada", "profunda"], key=f"level-{version}")
            allowed = st.multiselect("Cambios permitidos", CHANGE_LABELS, default=LEVELS[level],
                                     format_func=CHANGE_LABELS.get, key=f"allow-{version}-{level}")
            st.caption(f"Edición creativa · Hasta {health['max_creative_words']:,} palabras.")
        with st.form(f"new-{version}"):
            verify = st.checkbox("Consultar Wikimedia para hechos públicos pertinentes")
            instructions = st.text_area("Instrucciones editoriales", max_chars=3000)
            consent = st.checkbox("Autorizo enviar el texto a Codex para este análisis")
            if st.form_submit_button("Analizar manuscrito", type="primary"):
                if not consent:
                    st.warning("Autoriza el envío del texto para iniciar el análisis.")
                    return
                result = update("POST", "/analyses", json={"source_version_id": version, "mode": mode,
                                "verify_real_world": verify, "creative_level": level, "allowed_changes": allowed,
                                "author_instructions": instructions})
                st.session_state[f"analysis-{version}"] = result["analysis_id"]
                st.rerun()


def select_run(project, health, new=False):
    version, entries = history(project)
    if version is None:
        return None
    if new:
        new_analysis(version, health)
    if not entries:
        st.info("Todavía no hay análisis para esta versión.")
        return None
    display = {item["id"]: f"{item['mode']} · {item['created_at']} UTC · {item['id'][:8]}" for item in entries}
    selected = st.selectbox("Ejecución", display, format_func=display.get, key=f"analysis-{version}")
    return request("GET", f"/analyses/{selected}")


def observation_view(state):
    observations = state.get("observations", [])
    if not observations:
        st.info("La ejecución todavía no tiene hallazgos disponibles.")
        return
    token = state["analysis_id"]
    choices_key = f"decisions-{token}"
    decisions = st.session_state.setdefault(choices_key, {})
    if state.get("phase") != "decisiones":
        decisions = {d["proposal_id"]: d for d in state.get("decisions", [])}
    counts = st.columns(4)
    counts[0].metric("Hallazgos", len(observations))
    counts[1].metric("Aprobadas", sum(d["action"] != "rechazar" for d in decisions.values()))
    counts[2].metric("Rechazadas", sum(d["action"] == "rechazar" for d in decisions.values()))
    counts[3].metric("Pendientes", len(observations) - len(decisions))
    mode_filter = st.selectbox("Categoría", ["Todas"] + sorted({o["category"] for o in observations}), key=f"filter-{token}")
    filtered = [o for o in observations if mode_filter == "Todas" or o["category"] == mode_filter]
    by_id = {o["id"]: o for o in filtered}
    selected = st.selectbox("Hallazgo", by_id, format_func=lambda key: f"{key} · {by_id[key]['category']}", key=f"obs-{token}")
    observation = by_id[selected]
    left, right = st.columns([1.65, 1], gap="large")
    with left:
        st.subheader("Manuscrito")
        manuscript_card(state["source"]["paragraphs"], observation)
    with right:
        st.subheader(observation["category"].capitalize())
        st.caption(f"{observation['agent']} · Severidad {observation['severity']} · {observation['paragraph_id'] or 'General'}")
        st.text(observation["description"])
        for field, label in [("original", "Original"), ("replacement", "Propuesta")]:
            if observation[field] is not None:
                st.caption(label)
                st.code(observation[field] or ("↳ Inserción" if field == "original" else "↳ Eliminación"), language=None)
        st.text(observation["explanation"])
        if observation["evidence_ids"]:
            st.caption("Evidencia · " + ", ".join(observation["evidence_ids"]))
        recorded = decisions.get(selected)
        if recorded:
            st.caption("Decisión · " + recorded["action"])
        if state.get("phase") != "decisiones":
            return
        paragraph = next((p["text"] for p in state["source"]["paragraphs"] if p["id"] == observation["paragraph_id"]), "")
        original = observation["original"] or ""
        positions = [i for i in range(len(paragraph)) if original and paragraph.startswith(original, i)]
        needs_location = not observation["applicable"] and len(positions) > 1 and observation["replacement"] is not None
        with st.form(f"decision-{token}-{selected}"):
            position = st.selectbox("Ubicación de la corrección", [None, *positions],
                                    format_func=lambda point: (
                                        "Elige una coincidencia" if point is None else
                                        f"Carácter {point} · {paragraph[max(0, point - 15):point + len(original) + 15]}"
                                    )) if needs_location else None
            can_edit = observation["applicable"] or needs_location
            edited = st.text_area("Alternativa manual", value=observation["replacement"] or "")
            buttons = st.columns(3)
            approve = buttons[0].form_submit_button("Aceptar", disabled=not can_edit)
            reject = buttons[1].form_submit_button("Rechazar")
            edit = buttons[2].form_submit_button("Editar", disabled=not can_edit)
            if approve or reject or edit:
                if needs_location and position is None and not reject:
                    st.warning("Elige la coincidencia exacta.")
                    return
                action = "aprobar" if approve else "rechazar" if reject else "editar"
                decisions[selected] = {"proposal_id": selected, "action": action,
                                       "replacement": edited if edit else None, "position": position}
                st.rerun()


def downloads(state, kinds):
    token = state["analysis_id"]
    formats = {"reporte": ["pdf", "md", "txt"], "manuscrito": ["docx", "md", "txt"],
               "informe": ["pdf", "md", "txt"], "evidencia": ["json", "md"]}
    names = {"reporte": "Reporte editorial", "manuscrito": "Manuscrito aprobado",
             "informe": "Informe creativo", "evidencia": "Evidencia académica"}
    for column, kind in zip(st.columns(len(kinds)), kinds):
        with column:
            fmt = st.selectbox(names[kind], formats[kind], key=f"fmt-{token}-{kind}")
            if st.button("Preparar descarga", key=f"prep-{token}-{kind}"):
                response = request("GET", f"/analyses/{token}/export", params={"type": kind, "format": fmt}, raw=True)
                filename = response.headers["Content-Disposition"].split('filename="', 1)[1].rstrip('"')
                st.session_state.download = (token, kind, fmt, filename, response.headers["Content-Type"], response.content)
            download = st.session_state.get("download")
            if download and download[:3] == (token, kind, fmt):
                _, _, _, filename, mime, content = download
                st.download_button("Descargar " + names[kind].lower(), content, file_name=filename, mime=mime,
                                   key=f"dl-{token}-{kind}")


def approval_workflow(state):
    token, phase = state["analysis_id"], state.get("phase")
    base = f"/analyses/{token}"
    body = {"approval_hash": state.get("approval_hash")}
    if state.get("recoverable"):
        if st.button("Reanudar ejecución interrumpida"):
            update("POST", base + "/recover")
            st.rerun()
        return
    if phase == "decisiones":
        col_a, col_b, col_c = st.columns(3)
        decisions = st.session_state.get(f"decisions-{token}", {})
        if col_a.button("Aprobar todas las aplicables"):
            st.session_state[f"decisions-{token}"] = {
                row["id"]: {"proposal_id": row["id"], "action": "aprobar", "replacement": None}
                for row in state.get("observations", []) if row["applicable"]
            }
            st.rerun()
        preview = col_b.button("Previsualizar", type="primary")
        cancel = col_c.button("Cancelar revisión")
        if preview or cancel:
            update("POST", base + "/approval", json={**body, "phase": phase, "approve": preview, "decisions": list(decisions.values())})
            st.rerun()
    elif phase == "creativa":
        st.subheader("Alcance de la reescritura")
        options = state["request"]
        st.caption("Intensidad · " + options["creative_level"])
        st.text(", ".join(CHANGE_LABELS[x] for x in options["allowed_changes"]))
        if options["author_instructions"]:
            st.text(options["author_instructions"])
        a, b = st.columns(2)
        approve = a.button("Autorizar reescritura", type="primary")
        reject = b.button("Cancelar reescritura")
        if approve or reject:
            update("POST", base + "/rewrite", json={**body, "approve": approve})
            st.rerun()
    elif phase == "final":
        if state.get("candidate") and state.get("diff"):
            st.subheader("Vista previa")
            before, after = st.columns(2)
            with before:
                st.caption("Original")
                manuscript_card(state["source"]["paragraphs"])
            with after:
                st.caption("Versión candidata")
                manuscript_card(state["candidate"])
            comments = {item["diff_id"]: item for item in state.get("report", {}).get("justifications", [])}
            with st.expander(f"Registro de cambios · {len(state['diff'])}"):
                for item in state["diff"]:
                    st.text(item["id"])
                    st.code(item["original"] or "(inserción)", language=None)
                    st.code(item["replacement"] or "(eliminación)", language=None)
                    if item["id"] in comments:
                        st.text(comments[item["id"]]["reason"])
                        st.text(comments[item["id"]]["impact"])
        with st.form(f"final-{token}"):
            canon = {item["id"]: f"{item['fact']['name']} · {item['fact']['attribute']} = {item['fact']['value']}"
                     for item in state.get("canon_candidates", [])}
            selected = st.multiselect("Hechos que deseas añadir a la biblia narrativa", canon, format_func=canon.get) if canon else []
            a, b = st.columns(2)
            approve = a.form_submit_button("Aprobar resultado", type="primary")
            reject = b.form_submit_button("Rechazar resultado")
            if approve or reject:
                update("POST", base + "/approval", json={**body, "phase": phase, "approve": approve, "canon_ids": selected})
                st.rerun()


def review(project, health):
    st.title("Revisión editorial")
    state = select_run(project, health, new=True)
    if state is None:
        return
    st.subheader(state["source"]["title"])
    st.caption(STATUS.get(state["status"], state["status"]))
    if state.get("status_message"):
        st.warning(state["status_message"])
    for warning in state["source"].get("warnings", []):
        st.caption(warning)
    findings, stats = st.tabs(["Correcciones", "Estadísticas"])
    with findings:
        observation_view(state)
        approval_workflow(state)
    with stats:
        values = state.get("statistics", {})
        if values:
            for column, field, label in zip(st.columns(3), ["palabras", "parrafos", "oraciones_estimadas"],
                                            ["Palabras", "Párrafos", "Oraciones estimadas"]):
                column.metric(label, values[field])
        else:
            st.info("Las estadísticas estarán disponibles al comenzar el análisis.")
    kinds = ["reporte"]
    if state["status"] == "completed" and state.get("final_version_id"):
        kinds.append("manuscrito")
        if state["request"]["mode"] == "creativa":
            kinds.append("informe")
    downloads(state, kinds)


def bible(project, health):
    st.title("Biblia narrativa")
    data = request("GET", f"/projects/{project['id']}/canon")
    st.subheader("Canon aprobado")
    if data["facts"]:
        st.dataframe(data["facts"], hide_index=True)
    else:
        st.info("Los hechos aparecerán cuando los apruebes en Revisión editorial.")
    if data["relations"]:
        st.dataframe(data["relations"], hide_index=True)
    state = select_run(project, health)
    if state and state.get("canon_candidates"):
        st.subheader("Hechos detectados en esta ejecución")
        st.dataframe([x["fact"] for x in state["canon_candidates"]], hide_index=True)


def publishing(project, health):
    st.title("Publicación")
    state = select_run(project, health)
    if state is None:
        return
    editorial = state.get("results", {}).get("editorial")
    if editorial:
        st.text(editorial["summary"])
        for item in editorial["observations"]:
            with st.expander(item["description"]):
                st.text(item["explanation"])
    else:
        st.info("El asesor editorial todavía no ha generado recomendaciones.")
    st.subheader("Fuentes recuperadas")
    for ref in state.get("rag", []):
        with st.expander(f"{ref['document']} · {ref['id']}"):
            st.text(ref["excerpt"])
    downloads(state, ["reporte"])


def observability(project, health):
    st.title("Observabilidad")
    if st.button("Comprobar sesión y modelos"):
        st.session_state.diagnostics = request("GET", "/health", params={"diagnose": "true"})["llm"]
    if "diagnostics" in st.session_state:
        st.json(st.session_state.diagnostics)
    state = select_run(project, health)
    if state is None:
        return
    st.caption(f"Ciclos de reparación · {state['cycle']} · Costo monetario por ejecución · N/D")
    for run in request("GET", f"/analyses/{state['analysis_id']}/metrics"):
        with st.expander(f"{run['role'].capitalize()} · {run['phase']} · {run['status']} · {run['latency_ms']:.0f} ms"):
            st.json(run)
    downloads(state, ["evidencia"])


def main():
    with st.sidebar:
        st.title("InkFlow Studio")
        page = st.radio("Navegación", ["Mis obras", "Revisión editorial", "Biblia narrativa",
                                     "Publicación", "Observabilidad"], label_visibility="collapsed")
    health = request("GET", "/health")
    projects = request("GET", "/projects")
    by_id = {p["id"]: p for p in projects}
    next_project = st.session_state.pop("next_project", None)
    if next_project in by_id:
        st.session_state.project = next_project
    with st.sidebar:
        project_id = st.selectbox("Obra", by_id, format_func=lambda key: by_id[key]["title"], key="project") if projects else None
        st.caption("Índice editorial listo" if health["rag_ready"] else "Índice pendiente · python -m scripts.build_rag")
    project = by_id.get(project_id)
    if page == "Mis obras":
        works(project, health)
    elif not project:
        st.info("Crea una obra desde Mis obras.")
    else:
        {"Revisión editorial": review, "Biblia narrativa": bible, "Publicación": publishing,
         "Observabilidad": observability}[page](project, health)


try:
    main()
except APIError as error:
    st.error(str(error))
