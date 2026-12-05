import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .corrections import stable_hash
from .documents import digest_bytes

HERE = Path(__file__).parent


def new_id() -> str:
    return uuid4().hex


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class Repository:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
            db.executescript((HERE / "seed.sql").read_text(encoding="utf-8"))

        # Las ejecuciones antiguas guardaban los tokens de la última respuesta de cada hilo.
        with self.connect(write=True) as db:
            if "total_tokens" not in {row["name"] for row in db.execute("PRAGMA table_info(agent_run)")}:
                db.execute("ALTER TABLE agent_run ADD COLUMN total_tokens INTEGER")
            if "catalog_field" not in {row["name"] for row in db.execute("PRAGMA table_info(editorial_decision)")}:
                db.execute("ALTER TABLE editorial_decision ADD COLUMN catalog_field TEXT NOT NULL DEFAULT 'title'")

    def save_review_report(self, analysis_id, cycle, role, report, references):
        with self.connect(write=True) as db:
            db.execute("INSERT OR REPLACE INTO review_report VALUES (?,?,?,?,?)",
                       (analysis_id, cycle, role, json_text(report), json_text(references)))

    def review_reports(self, analysis_id, cycle):
        with self.connect() as db:
            return {row["role"]: (json.loads(row["report"]), json.loads(row["refs"]))
                    for row in db.execute("SELECT role,report,refs FROM review_report WHERE analysis_id=? AND cycle=?",
                                          (analysis_id, cycle))}

    def projects(self) -> list[dict]:
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM project ORDER BY created_at DESC, id")]

    def create_project(self, data: dict) -> dict:
        if not data["title"].strip() or not data["author"].strip():
            raise ValueError("El título y el autor son obligatorios.")
        project = {"id": new_id(), **data}
        with self.connect(write=True) as db:
            db.execute("INSERT INTO project(id,title,author,genre,description) VALUES (:id,:title,:author,:genre,:description)", project)
        return project

    def update_project_metadata(self, project_id: str, data: dict) -> dict:
        if not data["author"].strip():
            raise ValueError("El autor es obligatorio.")
        with self.connect(write=True) as db:
            row = db.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
            if row is None:
                raise KeyError("Obra desconocida.")
            if (row["author"], row["description"]) != (data["expected_author"], data["expected_description"]):
                raise PermissionError("La ficha de la obra cambió. Recarga antes de guardar.")
            db.execute("UPDATE project SET author=?, description=? WHERE id=?",
                       (data["author"], data["description"], project_id))
            return {**dict(row), "author": data["author"], "description": data["description"]}

    @staticmethod
    def _insert_paragraphs(db: sqlite3.Connection, version_id: str, rows: list[dict]) -> None:
        chapter, position, chapter_id = 0, 0, None
        for row in rows:
            if chapter_id is None or row["heading"] == 1:
                chapter += 1
                position = 0
                chapter_id = db.execute("INSERT INTO chapter(version_id,position) VALUES (?,?)", (version_id, chapter)).lastrowid
            position += 1
            db.execute("INSERT INTO paragraph VALUES (?,?,?,?,?,?)",
                       (chapter_id, row["id"], position, row["text"], row["heading"], row["page"]))

    def import_manuscript(self, project_id: str, title: str, language: str, filename: str,
                          original: bytes | None, rows: list[dict], warnings: list[str]) -> dict:
        manuscript_id, version_id = new_id(), new_id()
        with self.connect(write=True) as db:
            if db.execute("SELECT id FROM project WHERE id=?", (project_id,)).fetchone() is None:
                raise KeyError("Obra desconocida.")
            db.execute("INSERT INTO manuscript VALUES (?,?,?,?)", (manuscript_id, project_id, title, language))
            db.execute(
                """INSERT INTO version(id,manuscript_id,number,kind,filename,content_hash,source_hash,source_bytes,warnings_json)
                   VALUES (?,?,1,'original',?,?,?,?,?)""",
                (version_id, manuscript_id, filename, stable_hash(rows), digest_bytes(original) if original else None,
                 original, json_text(warnings)),
            )
            self._insert_paragraphs(db, version_id, rows)
        return self.version(version_id)

    def manuscripts(self, project_id: str) -> list[dict]:
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM manuscript WHERE project_id=? ORDER BY title,id", (project_id,))]

    def manuscript_title(self, manuscript_id: str) -> str:
        with self.connect() as db:
            return db.execute("SELECT title FROM manuscript WHERE id=?", (manuscript_id,)).fetchone()["title"]

    def versions(self, manuscript_id: str) -> list[dict]:
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT id, number, parent_id, kind, filename, created_at FROM version WHERE manuscript_id=? ORDER BY number DESC",
                (manuscript_id,)
            )]

    def version(self, version_id: str) -> dict:
        with self.connect() as db:
            record = db.execute("""SELECT v.id,v.manuscript_id,v.parent_id,v.kind,v.filename,v.number,v.content_hash,
                                          v.warnings_json,m.title,m.language,m.project_id,p.genre,p.author,p.description
                                   FROM version v JOIN manuscript m ON m.id=v.manuscript_id
                                   JOIN project p ON p.id=m.project_id WHERE v.id=?""", (version_id,)).fetchone()
            if record is None:
                raise KeyError("Versión desconocida.")
            data = dict(record)
            data["warnings"] = json.loads(data.pop("warnings_json"))
            rows = db.execute("""SELECT p.ref AS id,p.text,p.heading,p.page FROM paragraph p
                                 JOIN chapter c ON c.id=p.chapter_id WHERE c.version_id=?
                                 ORDER BY c.position,p.position""", (version_id,))
            data["paragraphs"] = [dict(r) for r in rows]
            return data

    def create_analysis(self, analysis_id: str, version_id: str, mode: str, permissions: list[str]) -> None:
        with self.connect(write=True) as db:
            db.execute("INSERT INTO analysis(id,source_version_id,mode) VALUES (?,?,?)", (analysis_id, version_id, mode))
            db.executemany("INSERT INTO permission VALUES (?,?)", [(analysis_id, p) for p in sorted(set(permissions))])

    def analyses(self, version_id: str) -> list[dict]:
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                """SELECT a.* FROM analysis a WHERE a.source_version_id=? AND NOT EXISTS
                   (SELECT 1 FROM canon_review c WHERE c.analysis_id=a.id)
                   ORDER BY a.created_at DESC,a.rowid DESC""", (version_id,)
            )]

    def decision(self, analysis_id: str, phase: str, approval_hash: str, approved: bool,
                 decisions: list[dict] | None = None, db: sqlite3.Connection | None = None) -> str:
        if db is None:
            with self.connect(write=True) as transaction:
                return self.decision(analysis_id, phase, approval_hash, approved, decisions, transaction)
        prior = db.execute("SELECT * FROM approval WHERE analysis_id=? AND phase=?", (analysis_id, phase)).fetchone()
        if prior:
            if prior["result_hash"] != approval_hash or bool(prior["approved"]) != approved:
                raise ValueError("La decisión registrada no coincide con esta solicitud.")
            return prior["id"]
        approval_id = new_id()
        db.execute("INSERT INTO approval(id,analysis_id,phase,result_hash,approved) VALUES (?,?,?,?,?)",
                   (approval_id, analysis_id, phase, approval_hash, int(approved)))
        db.executemany("INSERT INTO correction_decision(analysis_id,proposal_id,action,replacement,position) VALUES (?,?,?,?,?)",
                       [(analysis_id, d["proposal_id"], d["action"], d["replacement"], d.get("position")) for d in decisions or []
                        if d["action"] not in {"catalogo", "revisada"}])
        db.executemany("""INSERT INTO editorial_decision(analysis_id,proposal_id,action,original,replacement,catalog_field)
                          VALUES (?,?,?,?,?,?)""",
                       [(analysis_id, d["proposal_id"], d["action"], d.get("anchor"), d.get("replacement"),
                         d.get("catalog_field") or "title")
                        for d in decisions or [] if d["action"] in {"catalogo", "revisada"}])
        return approval_id

    def _publish_version(self, db: sqlite3.Connection, analysis: dict, source: dict, candidate: list[dict]) -> str:
        existing = db.execute("SELECT id FROM version WHERE analysis_id=?", (analysis["id"],)).fetchone()
        if existing:
            return existing["id"]
        version_id = new_id()
        manuscript = source["manuscript_id"]
        number = db.execute("SELECT MAX(number)+1 FROM version WHERE manuscript_id=?", (manuscript,)).fetchone()[0]
        db.execute(
            """INSERT INTO version(id,manuscript_id,number,parent_id,analysis_id,kind,filename,content_hash)
               VALUES (?,?,?,?,?,?,?,?)""",
            (version_id, manuscript, number, source["id"], analysis["id"], analysis["mode"],
             source["filename"], stable_hash(candidate))
        )
        self._insert_paragraphs(db, version_id, candidate)
        return version_id

    @staticmethod
    def _apply_catalog_changes(db, analysis_id, manuscript_id, project_id):
        statements = {
            "title": ("UPDATE manuscript SET title=? WHERE id=? AND title IN (?,?)", manuscript_id),
            "author": ("UPDATE project SET author=? WHERE id=? AND author IN (?,?)", project_id),
            "description": ("UPDATE project SET description=? WHERE id=? AND description IN (?,?)", project_id),
        }
        for item in db.execute("SELECT original,replacement,catalog_field FROM editorial_decision WHERE analysis_id=? "
                               "AND action='catalogo' AND applied=0", (analysis_id,)).fetchall():
            sql, identifier = statements[item["catalog_field"]]
            changed = db.execute(sql, (item["replacement"], identifier, item["original"], item["replacement"]))
            if not changed.rowcount:
                raise ValueError("La ficha del catálogo cambió desde esta revisión.")
        db.execute("UPDATE editorial_decision SET applied=1 WHERE analysis_id=? AND action='catalogo'", (analysis_id,))

    def commit_final(self, state: dict) -> tuple[str | None, str | None]:
        analysis_id, source = state["analysis_id"], state["source"]
        candidate, canon = state.get("candidate"), state.get("selected_canon", [])
        changed = bool(candidate and candidate != source["paragraphs"])
        with self.connect(write=True) as db:
            approval_id = self.decision(analysis_id, "final", state["approval_hash"], True, db=db)
            if canon:
                # Stage only the authorization. MCP atomically publishes the version and approved canon.
                db.execute(
                    "INSERT OR IGNORE INTO canon_authorization(approval_id,project_id,facts_hash,candidate_hash) VALUES (?,?,?,?)",
                    (approval_id, source["project_id"], stable_hash(canon), stable_hash(candidate) if changed else None),
                )
                return None, approval_id
            self._apply_catalog_changes(db, analysis_id, source["manuscript_id"], source["project_id"])
            analysis = {"id": analysis_id, "mode": state["request"]["mode"]}
            return self._publish_version(db, analysis, source, candidate) if changed else None, None

    def authorize_canon_review(self, origin: dict, facts: list[dict]) -> str:
        source = origin["source"]
        facts_hash = stable_hash(facts)
        authorization_hash = stable_hash([origin["analysis_id"], source["content_hash"], facts_hash])
        derived = authorization_hash[:32]
        with self.connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO analysis(id,source_version_id,mode) VALUES (?,?,'analisis')",
                       (derived, source["id"]))
            db.execute("INSERT OR IGNORE INTO canon_review(analysis_id) VALUES (?)", (derived,))
            approval_id = self.decision(derived, "final", authorization_hash, True, db=db)
            db.execute("INSERT OR IGNORE INTO canon_authorization(approval_id,project_id,facts_hash) VALUES (?,?,?)",
                       (approval_id, source["project_id"], facts_hash))
        return approval_id

    def canon(self, project_id: str, query: str = "", *, search: str = "", kind: str | None = None) -> dict:
        terms = search.casefold().split()
        with self.connect() as db:
            facts = [dict(r) for r in db.execute(
                """SELECT e.name,e.kind,a.attribute,a.value,a.source_version_id,a.paragraph_ref
                   FROM canon_element e JOIN canon_attribute a ON a.element_id=e.id
                   WHERE e.project_id=? ORDER BY e.name,a.attribute,a.value""", (project_id,)
            ) if (query.casefold() in r["name"].casefold() and (kind is None or r["kind"] == kind)
                  and all(term in " ".join((r["name"], r["attribute"], r["value"])).casefold() for term in terms))]
            relations = [dict(r) for r in db.execute(
                """SELECT a.name AS origin,b.name AS destination,r.kind FROM canon_relation r
                   JOIN canon_element a ON a.id=r.origin_id JOIN canon_element b ON b.id=r.destination_id
                   WHERE a.project_id=? AND b.project_id=?""", (project_id, project_id)
            ) if kind is None and all(term in " ".join((r["origin"], r["destination"], r["kind"])).casefold()
                                     for term in terms)]
        return {"facts": facts[:150], "relations": relations[:150]}

    def save_canon(self, project_id: str, facts: list[dict], approval_id: str,
                   candidate: list[dict] | None = None) -> dict:
        with self.connect(write=True) as db:
            row = db.execute(
                """SELECT c.*, a.source_version_id, a.id AS analysis_id, a.mode, v.manuscript_id, v.filename
                   FROM canon_authorization c JOIN approval h ON h.id=c.approval_id
                   JOIN analysis a ON a.id=h.analysis_id JOIN version v ON v.id=a.source_version_id
                   WHERE h.approved=1 AND h.phase='final' AND c.approval_id=? AND c.project_id=?""",
                (approval_id, project_id)
            ).fetchone()
            candidate_hash = stable_hash(candidate) if candidate else None
            if not row or row["facts_hash"] != stable_hash(facts) or row["candidate_hash"] != candidate_hash:
                raise ValueError("No hay autorización para estos cambios de canon.")
            if row["applied"]:
                version = db.execute("SELECT id FROM version WHERE analysis_id=?", (row["analysis_id"],)).fetchone()
                return {"status": "ya_aplicado", "facts": len(facts), "version_id": version["id"] if version else None}
            self._apply_catalog_changes(db, row["analysis_id"], row["manuscript_id"], project_id)
            for fact in facts:
                db.execute("INSERT OR IGNORE INTO canon_element(project_id,kind,name) VALUES (?,?,?)",
                           (project_id, fact["kind"], fact["name"]))
                element_id = db.execute(
                    "SELECT id FROM canon_element WHERE project_id=? AND kind=? AND name=?",
                    (project_id, fact["kind"], fact["name"])
                ).fetchone()[0]
                db.execute("INSERT OR IGNORE INTO canon_attribute VALUES (?,?,?,?,?,?)",
                           (element_id, fact["attribute"], fact["value"], row["source_version_id"],
                            fact["paragraph_id"], approval_id))
            version_id = None
            if candidate:
                source = {"id": row["source_version_id"], "manuscript_id": row["manuscript_id"], "filename": row["filename"]}
                version_id = self._publish_version(db, {"id": row["analysis_id"], "mode": row["mode"]}, source, candidate)
            db.execute("UPDATE canon_authorization SET applied=1 WHERE approval_id=?", (approval_id,))
            return {"status": "aplicado", "facts": len(facts), "version_id": version_id}

    def trace(self, analysis_id: str, role: str, phase: str, cycle: int, entry: dict) -> None:
        with self.connect(write=True) as db:
            run_id = db.execute(
                """INSERT INTO agent_run(analysis_id,role,phase,cycle,model,thread_id,latency_ms,
                                         input_tokens,output_tokens,reasoning_tokens,cached_tokens,status,error_code,total_tokens)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (analysis_id, role, phase, cycle, entry.get("model"), entry.get("thread_id"), entry["latency_ms"],
                 entry.get("input_tokens"), entry.get("output_tokens"), entry.get("reasoning_tokens"),
                 entry.get("cached_tokens"), entry["status"], entry.get("error_code"), entry.get("total_tokens"))
            ).lastrowid
            db.executemany("INSERT INTO tool_call(run_id,server,tool,status,detail_json) VALUES (?,?,?,?,?)",
                           [(run_id, t["server"], t["tool"], t["status"], json_text(t["detail"]))
                            for t in entry.get("tools", [])])

    def metrics(self, analysis_id: str) -> list[dict]:
        with self.connect() as db:
            runs = [dict(r) for r in db.execute("SELECT * FROM agent_run WHERE analysis_id=? ORDER BY id", (analysis_id,))]
            for run in runs:
                run["tools"] = [dict(r) for r in db.execute(
                    "SELECT server,tool,status,detail_json FROM tool_call WHERE run_id=? ORDER BY id", (run["id"],)
                )]
                for tool in run["tools"]:
                    tool["detail"] = json.loads(tool.pop("detail_json"))
            return runs
