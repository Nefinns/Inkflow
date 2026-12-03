"""Interfaz local de InkFlow Studio."""
from html import escape
from pathlib import Path

import streamlit as st

from api_client import APIError, request

st.set_page_config(page_title="InkFlow Studio", page_icon="✒️", layout="wide")
st.html("<style>" + Path(__file__).with_name("studio.css").read_text(encoding="utf-8") + "</style>")

MODES = {"Análisis editorial": "analisis", "Edición controlada": "controlada", "Edición creativa": "creativa"}
STATUS = {"awaiting_decisiones": "Revisión de propuestas", "awaiting_creativa": "Autorización creativa",
          "awaiting_final": "Aprobación final", "completed": "Completado", "failed": "Revisión detenida",
          "rejected": "Cancelado", "running": "En ejecución", "queued": "En cola",
          "interrupted": "Ejecución interrumpida"}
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


def excerpt_parts(paragraph, observation, position=None):
    original = observation["original"]
    if paragraph is None or original is None:
        return None
    start = observation["start"] if position is None else position
    if start is None or not 0 <= start <= len(paragraph) or not paragraph.startswith(original, start):
        start = paragraph.find(original) if original else -1
        if start < 0 or paragraph.find(original, start + 1) >= 0:
            return None
    return paragraph[:start], original, paragraph[start + len(original):]


def manuscript_card(rows, observation=None, position=None):
    blocks, short_rows = [], []

    def flush_words():
        if len(short_rows) >= 4:
            text = " ".join(item[0] for item in short_rows)
            selected = any(item[1] for item in short_rows)
            blocks.append((text, selected, False))
        else:
            blocks.extend((text, selected, False) for text, selected in short_rows)
        short_rows.clear()

    for row in rows:
        selected = bool(observation and observation["paragraph_id"] == row["id"])
        raw_text = row["text"]
        text = escape(raw_text)
        if selected:
            parts = excerpt_parts(raw_text, observation, position)
            if parts:
                left, original, right = map(escape, parts)
                text = f"{left}<mark>{original or '↧'}</mark>{right}"
        if not row["heading"] and len(raw_text.split()) == 1:
            short_rows.append((text, selected))
            continue
        flush_words()
        blocks.append((text, selected, bool(row["heading"])))
    flush_words()

    snippets = []
    for text, selected, heading in blocks:
        css = "inkflow-focus" if selected else ""
        tag = "h3" if heading else "p"
        snippets.append(f'<{tag} class="{css}">{text}</{tag}>')
    st.html('<div class="inkflow-manuscript" tabindex="0" aria-label="Manuscrito">' + "".join(snippets) + "</div>")


def chapters_of(rows):
    chapters = []
    for row in rows:
        if not chapters or row["heading"] == 1:
            title = row["text"] if row["heading"] == 1 else "Manuscrito"
            chapters.append((title, []))
        chapters[-1][1].append(row)
    return chapters


def works(project, health, projects):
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
    if not projects:
        return
    st.subheader("Biblioteca de obras")
    columns = st.columns(min(3, len(projects)))
    for index, entry in enumerate(projects):
        active = entry["id"] == project["id"]
        with columns[index % len(columns)].container(border=True):
            st.text(entry["title"])
            st.caption(entry["author"])
            if st.button("Obra activa" if active else "Abrir obra", key=f"open-project-{entry['id']}",
                         disabled=active, width="stretch"):
                st.session_state.next_project = entry["id"]
                st.rerun()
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


def new_analysis(version, health, mode):
    with st.popover("Nuevo análisis", icon=":material/add:"):
        st.caption(next(label for label, value in MODES.items() if value == mode))
        level = "ligera"
        allowed = []
        over_limit = False
        limit = health["max_creative_words"]
        if mode == "creativa":
            level = st.selectbox("Intensidad", ["ligera", "moderada", "profunda"], key=f"level-{version}")
            allowed = st.multiselect("Cambios permitidos", CHANGE_LABELS, default=LEVELS[level],
                                     format_func=CHANGE_LABELS.get, key=f"allow-{version}-{level}")
            count = request("GET", f"/versions/{version}")["word_count"]
            over_limit = count > limit
            if over_limit:
                st.warning(f"El manuscrito tiene {count:,} palabras. Puedes editar las primeras {limit:,}. "
                           "La versión resultante conservará el resto del texto.")
            else:
                st.caption(f"Edición creativa · {count:,} de {limit:,} palabras.")
        with st.form(f"new-{version}"):
            verify = st.checkbox("Consultar Wikimedia para hechos públicos pertinentes")
            instructions = st.text_area("Instrucciones editoriales", max_chars=3000)
            consent = st.checkbox("Autorizo enviar el texto a Codex para este análisis")
            action = f"Continuar con las primeras {limit:,} palabras" if over_limit else "Analizar manuscrito"
            if st.form_submit_button(action, type="primary"):
                if not consent:
                    st.warning("Autoriza el envío del texto para iniciar el análisis.")
                    return
                result = update("POST", "/analyses", params={"background": True}, json={"source_version_id": version, "mode": mode,
                                "verify_real_world": verify, "allow_creative_prefix": over_limit, "creative_level": level, "allowed_changes": allowed,
                                "author_instructions": instructions})
                st.session_state[f"studio-run-{version}-{mode}"] = result["analysis_id"]
                st.rerun()


def select_run(project, health):
    version, entries = history(project)
    if version is None:
        return None
    if not entries:
        st.info("Todavía no hay análisis para esta versión.")
        return None
    display = {item["id"]: f"{item['mode']} · {item['created_at']} UTC · {item['id'][:8]}" for item in entries}
    selected = st.selectbox("Ejecución", display, format_func=display.get, key=f"analysis-{version}")
    return request("GET", f"/analyses/{selected}")


CATEGORY_LABELS = {"gramatica": "Gramática", "ortografia": "Ortografía", "puntuacion": "Puntuación",
                   "tipografia": "Tipografía", "continuidad": "Continuidad", "estilo": "Estilo y claridad",
                   "publicacion": "Publicación", "factual": "Verificación factual"}


def category_label(category):
    return CATEGORY_LABELS.get(category, category.capitalize())


def review_decisions(state):
    if state.get("phase") == "decisiones":
        return st.session_state.setdefault(f"decisions-{state['analysis_id']}", {})
    return {decision["proposal_id"]: decision for decision in state.get("decisions", [])}


def review_metrics(observations, decisions):
    total = len(observations)
    rejected = sum(d["action"] == "rechazar" for d in decisions.values())
    accepted = len(decisions) - rejected
    cells = [("Sugerencias de mejora", total, ""), ("Aceptadas", accepted, "accepted"),
             ("Rechazadas", rejected, "rejected"), ("Pendientes", total - len(decisions), "")]
    st.html('<div class="inkflow-metrics">' + "".join(
        f'<div class="{style}"><b>{count}</b><span>{label}</span></div>' for label, count, style in cells
    ) + "</div>")


def move_widget(key, value, chapter_key=None):
    st.session_state[key] = value
    if chapter_key:
        st.session_state.pop(chapter_key, None)


def correction_excerpt(label, replacement, parts, field):
    empty = "Inserción" if field == "original" else "Eliminación"
    left, right = ("", "") if parts is None else (parts[0], parts[2])
    prefix = ("…" if len(left) > 65 else "") + left[-65:]
    suffix = right[:65] + ("…" if len(right) > 65 else "")
    value = f"<mark>{escape(replacement or f'({empty})')}</mark>"
    st.html(f'<div class="inkflow-label">{label}</div><div class="inkflow-excerpt inkflow-{field}">'
            f"{escape(prefix)}{value}{escape(suffix)}</div>")


def observation_view(state):
    observations = state.get("observations", [])
    rows = state["source"]["paragraphs"]
    token = state["analysis_id"]
    decisions = review_decisions(state)
    review_metrics(observations, decisions)
    if not observations:
        st.info("La ejecución todavía no tiene hallazgos disponibles.")
        if rows:
            manuscript_card(rows)
        return

    categories = ["Todas"] + sorted({o["category"] for o in observations})
    left, right = st.columns([1.1, 1], gap="medium")
    correction_panel = right.container(key=f"studio_card_correction_{token}", border=True)
    with correction_panel.popover("Filtrar", icon=":material/filter_list:"):
        category = st.selectbox("Categoría", categories, format_func=category_label, key=f"filter-{token}")
    filtered = [o for o in observations if category == "Todas" or o["category"] == category]
    by_id = {o["id"]: o for o in filtered}
    identifiers = list(by_id)
    selected_key = f"studio-selected-{token}"
    selected = st.session_state.get(selected_key)
    if selected not in by_id:
        selected = identifiers[0]
        st.session_state[selected_key] = selected
    if len(identifiers) > 1:
        with correction_panel.popover("Ir a corrección"):
            picked = st.selectbox("Corrección", identifiers, index=identifiers.index(selected),
                                  key=f"studio-jump-{token}-{category}-{selected}",
                                  format_func=lambda item: f"{item} · {category_label(by_id[item]['category'])} · "
                                                           f"{'Revisada' if item in decisions else 'Pendiente'}")
        if picked != selected:
            st.session_state[selected_key] = picked
            st.rerun()
    current = identifiers.index(selected)
    observation = by_id[selected]
    chapter_key = f"studio-chapter-{token}-{selected}"
    chapters = chapters_of(rows)
    active_chapter = next((i for i, (_, chapter_rows) in enumerate(chapters)
                           if any(row["id"] == observation["paragraph_id"] for row in chapter_rows)), 0)
    paragraph = next((row["text"] for row in rows if row["id"] == observation["paragraph_id"]), None)
    recorded = decisions.get(selected)
    parts = excerpt_parts(paragraph, observation, recorded.get("position") if recorded else None)

    with left.container(key=f"studio_card_manuscript_{token}", border=True):
        st.subheader("Manuscrito")
        if chapters:
            chapter_picker, chapter_count = st.columns([4, 1], vertical_alignment="center")
            chapter = chapter_picker.selectbox("Capítulo", range(len(chapters)), index=active_chapter,
                                                  label_visibility="collapsed",
                                                  format_func=lambda i: chapters[i][0], key=chapter_key)
            chapter_count.caption(f"{chapter + 1} de {len(chapters)}")
            manuscript_card(chapters[chapter][1], observation, recorded.get("position") if recorded else None)
    with correction_panel:
        heading, back, forward = st.columns([5, 1, 1], vertical_alignment="center")
        heading.subheader(f"Corrección {current + 1} de {len(filtered)}")
        back.button("‹", help="Corrección anterior", key=f"prev-{token}", disabled=current == 0,
                    on_click=move_widget, args=(selected_key, identifiers[max(0, current - 1)], chapter_key))
        forward.button("›", help="Corrección siguiente", key=f"next-{token}", disabled=current + 1 == len(filtered),
                       on_click=move_widget, args=(selected_key, identifiers[min(len(filtered) - 1, current + 1)], chapter_key))
        st.html(f'<span class="inkflow-category">{escape(category_label(observation["category"]))}</span>')
        if observation["original"] is not None:
            correction_excerpt("Original", observation["original"], parts, "original")
        replacement = recorded["replacement"] if recorded and recorded["action"] == "editar" else observation["replacement"]
        if replacement is not None:
            correction_excerpt("Propuesta", replacement, parts, "proposal")
        justification = observation["explanation"]
        if observation["original"] is None:
            justification = observation["description"] + "\n" + justification
        st.html('<div class="inkflow-label">Justificación</div>'
                f'<div class="inkflow-explanation">{escape(justification)}</div>')
        if observation["evidence_ids"]:
            st.caption("Evidencia · " + ", ".join(observation["evidence_ids"]))
        if recorded:
            st.caption("Decisión · " + {"aprobar": "Aceptada", "rechazar": "Rechazada", "editar": "Editada"}[recorded["action"]])
        if state.get("phase") == "decisiones":
            if state.get("manual_origin") and not observation["applicable"]:
                st.caption("Comprueba la ubicación antes de aplicar esta sugerencia. Las consultas quedan para revisión.")
            correction_actions(token, observation, paragraph or "", decisions, recorded)


def correction_actions(token, observation, paragraph, decisions, recorded):
    selected = observation["id"]
    original = observation["original"] or ""
    positions = [i for i in range(len(paragraph)) if original and paragraph.startswith(original, i)]
    needs_location = not observation["applicable"] and len(positions) > 1 and observation["replacement"] is not None
    position = None
    if needs_location:
        position = st.selectbox("Ubicación de la corrección", [None, *positions],
                                index=([None, *positions].index(recorded["position"])
                                       if recorded and recorded.get("position") in positions else 0),
                                format_func=lambda point: "Elige una coincidencia" if point is None else
                                    f"Carácter {point} · {paragraph[max(0, point - 15):point + len(original) + 15]}",
                                key=f"position-{token}-{selected}")
    can_edit = observation["applicable"] or position is not None
    accept, reject, edit = st.columns([1, 1, 1.35], gap="small")
    with accept.container(key=f"studio_accept_{token}"):
        approve = st.button("Aceptar", key=f"accept-{token}-{selected}", disabled=not can_edit, width="stretch")
    with reject.container(key=f"studio_reject_{token}"):
        decline = st.button("Rechazar", key=f"reject-{token}-{selected}", width="stretch")
    edited = None
    save = False
    with edit.popover("Editar propuesta", disabled=not can_edit, width="stretch"):
        with st.form(f"edit-{token}-{selected}"):
            prior_text = recorded["replacement"] if recorded and recorded["action"] == "editar" else observation["replacement"]
            edited = st.text_area("Texto de reemplazo", value=prior_text or "")
            save = st.form_submit_button("Guardar edición", type="primary")
    if approve or decline or save:
        action = "aprobar" if approve else "rechazar" if decline else "editar"
        decisions[selected] = {"proposal_id": selected, "action": action,
                               "replacement": edited if save else None, "position": position}
        st.rerun()


def downloads(state, kinds, *, stacked=False):
    token = state["analysis_id"]
    formats = {"reporte": ["pdf", "md", "txt"], "manuscrito": ["docx", "md", "txt"],
               "borrador-creativo": ["docx", "md", "txt"],
               "informe": ["pdf", "md", "txt"], "evidencia": ["json", "md"]}
    names = {"reporte": "Reporte editorial", "manuscrito": "Manuscrito aprobado",
             "borrador-creativo": "Versión creativa para revisar",
             "informe": "Informe creativo", "evidencia": "Evidencia académica"}
    groups = [st.container() for _ in kinds] if stacked else st.columns(len(kinds))
    for column, kind in zip(groups, kinds):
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
    if state.get("creative_prefix"):
        st.caption(f"Alcance creativo · Primeras {state['creative_prefix']:,} palabras del original.")
    if state.get("recoverable"):
        if st.button("Reanudar ejecución interrumpida"):
            update("POST", base + "/recover", params={"background": True})
            st.rerun()
        return
    if phase == "decisiones":
        decisions = review_decisions(state)
        total = len(state.get("observations", []))
        percentage = len(decisions) / total if total else 0
        with st.container(key=f"studio_bar_{token}", border=True):
            progress, action = st.columns([1.75, 1], vertical_alignment="center")
            progress.progress(percentage, text=f"Progreso de revisión · {len(decisions)} de {total} revisadas ({percentage:.0%})")
            preview = action.button("Previsualizar cambios elegidos" if state.get("manual_origin") else
                                    "Revisar y aprobar versión", icon=":material/check:", type="primary", width="stretch")
        with st.popover("Otras acciones"):
            if not state.get("manual_origin") and st.button("Aprobar todas las aplicables"):
                for row in state.get("observations", []):
                    if row["applicable"]:
                        decisions.setdefault(row["id"], {"proposal_id": row["id"], "action": "aprobar", "replacement": None})
                st.rerun()
            cancel = st.button("Cancelar revisión")
        if preview or cancel:
            try:
                update("POST", base + "/approval", params={"background": True},
                       json={**body, "phase": phase, "approve": preview, "decisions": list(decisions.values())})
            except APIError as error:
                st.error(str(error))
            else:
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
            update("POST", base + "/rewrite", params={"background": True}, json={**body, "approve": approve})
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
                update("POST", base + "/approval", params={"background": True},
                       json={**body, "phase": phase, "approve": approve, "canon_ids": selected})
                st.rerun()


def review(project, health):
    title_block, export_block = st.columns([4, 1], vertical_alignment="center")
    controls, history_block, runs, settings = st.columns([4, 1.3, 1.3, 1.3], vertical_alignment="center")
    with history_block.popover("Manuscrito", icon=":material/history:"):
        version, entries = history(project)
    state = None
    if version is not None:
        mode_names = {value: label for label, value in MODES.items()}
        default = mode_names[entries[0]["mode"]] if entries else "Edición controlada"
        selected_mode = controls.segmented_control("Modalidad de revisión", list(MODES), default=default,
                                                  label_visibility="collapsed", key=f"studio-mode-{version}")
        mode = MODES[selected_mode or default]
        with settings:
            new_analysis(version, health, mode)
        matching = {item["id"]: f"{item['created_at']} UTC · {item['id'][:8]}"
                    for item in entries if item["mode"] == mode}
        if matching:
            with runs.popover("Historial", icon=":material/history:"):
                selected = st.selectbox("Ejecución", matching, format_func=matching.get, key=f"studio-run-{version}-{mode}")
            state = request("GET", f"/analyses/{selected}")
    title = state["source"]["title"] if state else project["title"]
    status = STATUS.get(state["status"], state["status"]) if state else "Revisión editorial"
    title_block.html(
        '<div class="inkflow-breadcrumb">Mis obras › Revisión editorial</div>'
        f'<h1 class="inkflow-title">{escape(title)}</h1>'
        f'<div class="inkflow-status">{escape(status)}</div>'
    )
    if version is None:
        st.info("Carga un manuscrito desde Mis obras.")
        return
    if state is None:
        st.info(f"Aún no hay ejecuciones de {mode_names[mode].lower()} para esta versión.")
        return
    if state.get("background_active"):
        st.info("Puedes cambiar de pantalla. El resultado aparecerá aquí cuando termine esta etapa.")
        return state["analysis_id"], state["status"]
    kinds = ["reporte"]
    if state["status"] == "completed" and state.get("final_version_id"):
        kinds.append("manuscrito")
        if state["request"]["mode"] == "creativa":
            kinds.append("informe")
    elif (state["request"]["mode"] == "creativa" and state["status"] == "awaiting_final" and
          state.get("candidate") and state.get("supervisor", {}).get("approved")):
        kinds.append("borrador-creativo")
        st.caption("La reescritura completa está disponible en Exportar. Puedes descargarla antes de guardarla como versión.")
    with export_block.popover("Exportar", icon=":material/download:", type="primary", width="stretch"):
        downloads(state, kinds, stacked=True)
    if state.get("status_message"):
        message = state["status_message"]
        if message.startswith(("codex_runtime", "codex_timeout", "codex_sesion", "codex_turno", "codex_cuota")):
            st.warning(message.split(". Ejecuta ", 1)[0])
            st.code(r".\.venv\Scripts\python.exe -m scripts.check_codex --detalle", language="powershell")
        else:
            st.warning(message)
        if (state["status"] == "failed" and state["request"]["mode"] == "controlada" and
                message.startswith("supervision ·") and any(item["applicable"] for item in state.get("observations", []))):
            st.caption("Puedes revisar las propuestas existentes individualmente sin repetir el análisis.")
            if st.button("Abrir revisión manual", type="primary", icon=":material/edit:"):
                update("POST", f"/analyses/{state['analysis_id']}/manual")
                st.rerun()
    if state.get("manual_origin"):
        st.info("Revisión manual. Elige las sugerencias que quieras aplicar y revisa la vista previa.")
        with st.expander("Observaciones del supervisor"):
            st.text(state["manual_origin"])
    for warning in state["source"].get("warnings", []):
        st.caption(warning)
    observation_view(state)
    approval_workflow(state)
    with st.expander("Estadísticas del manuscrito"):
        values = state.get("statistics", {})
        if values:
            for column, field, label in zip(st.columns(3), ["palabras", "parrafos", "oraciones_estimadas"],
                                            ["Palabras", "Párrafos", "Oraciones estimadas"]):
                column.metric(label, values[field])
        else:
            st.info("Las estadísticas estarán disponibles al comenzar el análisis.")


def bible(project, health):
    st.title("Biblia narrativa")
    types = {"personaje": "Personaje", "lugar": "Lugar", "objeto": "Objeto",
             "acontecimiento": "Acontecimiento", "organizacion": "Organización"}
    search_col, type_col, status_col = st.columns([2, 1, 1])
    term = search_col.text_input("Buscar nombre, atributo o valor", key=f"bible-search-{project['id']}").strip().casefold()
    kind = type_col.selectbox("Tipo", [None, *types], format_func=lambda v: types[v] if v else "Todos",
                              key=f"bible-type-{project['id']}")
    status = status_col.selectbox("Estado", ["Todos", "Aprobado", "Detectado"], key=f"bible-status-{project['id']}")
    if status != "Aprobado":
        with st.expander("Ejecución de origen"):
            state = select_run(project, health)
        terms = term.split()
        detected = [item["fact"] for item in state.get("canon_candidates", [])] if state else []
        detected = [fact for fact in detected if (kind is None or fact["kind"] == kind)
                    and all(word in " ".join((fact["name"], fact["attribute"], fact["value"])).casefold()
                            for word in terms)]
        st.subheader("Hechos detectados en esta ejecución")
        if detected:
            st.dataframe(detected, hide_index=True)
        else:
            st.info("No hay hechos que coincidan con los filtros.")
    if status != "Detectado":
        params = {"search": term, **({"kind": kind} if kind is not None else {})}
        data = request("GET", f"/projects/{project['id']}/canon", params=params)
        st.subheader("Canon aprobado")
        if data["facts"]:
            st.dataframe(data["facts"], hide_index=True)
        else:
            st.info("No hay hechos que coincidan con los filtros.")
        if data["relations"]:
            st.subheader("Relaciones aprobadas")
            st.dataframe(data["relations"], hide_index=True)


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


@st.fragment(run_every=3)
def background_activity(watched=None):
    try:
        jobs = {job["analysis_id"]: job for job in request("GET", "/analyses/active")}
    except APIError:
        st.caption("Estado de revisiones temporalmente indisponible.")
        return
    previous = st.session_state.get("studio-active-jobs", {})
    finished = next((item for analysis_id, item in previous.items() if analysis_id not in jobs), None)
    if finished:
        st.session_state["studio-latest-job"] = finished["title"]
    st.session_state["studio-active-jobs"] = jobs
    if jobs:
        st.markdown("**Actividad editorial**")
        for job in jobs.values():
            st.text(f"{STATUS[job['status']]} · {job['title']}")
    elif title := st.session_state.get("studio-latest-job"):
        st.text(f"Resultado actualizado · {title}")
        st.caption("Consulta el historial en Revisión editorial.")
    if watched:
        analysis_id, displayed_status = watched
        if jobs.get(analysis_id, {}).get("status") != displayed_status:
            st.rerun()


def main():
    with st.sidebar:
        st.html('<div class="inkflow-brand"><span class="inkflow-brand-symbol" aria-hidden="true">✒︎</span>'
                '<div><b>InkFlow Studio</b><small>Asistente editorial con IA</small></div></div>')
        page = st.radio("Navegación", ["Mis obras", "Revisión editorial", "Biblia narrativa",
                                     "Publicación", "Observabilidad"], label_visibility="collapsed", key="studio_nav")
    health = request("GET", "/health")
    projects = request("GET", "/projects")
    by_id = {p["id"]: p for p in projects}
    next_project = st.session_state.pop("next_project", None)
    if next_project is None and "project" not in st.session_state:
        next_project = st.query_params.get("obra")
    if next_project in by_id:
        st.session_state.project = next_project
    with st.sidebar:
        project_id = st.selectbox("Obra", by_id, format_func=lambda key: f"{by_id[key]['title']} · {by_id[key]['author']} · {key[:8]}", key="project") if projects else None
        st.caption("Índice editorial listo" if health["rag_ready"] else "Índice pendiente · python -m scripts.build_rag")
        with st.container(border=True):
            st.markdown("**Codex (local)**")
            if st.button("Comprobar conexión", key="studio-connection"):
                st.session_state.diagnostics = request("GET", "/health", params={"diagnose": "true"})["llm"]
            diagnostic = st.session_state.get("diagnostics")
            if diagnostic is not None:
                if diagnostic["ready"]:
                    st.success("Conectado")
                else:
                    st.warning(diagnostic.get("hint", "Sesión pendiente"))
                    st.code(r".\.venv\Scripts\python.exe -m scripts.check_codex", language="powershell")
    if project_id and st.query_params.get("obra") != project_id:
        st.query_params["obra"] = project_id
    project = by_id.get(project_id)
    watched = None
    if page == "Mis obras":
        works(project, health, projects)
    elif not project:
        st.info("Crea una obra desde Mis obras.")
    else:
        watched = {"Revisión editorial": review, "Biblia narrativa": bible, "Publicación": publishing,
                   "Observabilidad": observability}[page](project, health)
    with st.sidebar:
        background_activity(watched)


try:
    main()
except APIError as error:
    st.error(str(error))
