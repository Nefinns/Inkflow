CREATE TABLE IF NOT EXISTS genre (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS project (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL,
  genre TEXT NOT NULL REFERENCES genre(name), description TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS manuscript (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(id),
  title TEXT NOT NULL, language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS version (
  id TEXT PRIMARY KEY, manuscript_id TEXT NOT NULL REFERENCES manuscript(id),
  number INTEGER NOT NULL CHECK(number > 0), parent_id TEXT,
  analysis_id TEXT UNIQUE REFERENCES analysis(id),
  kind TEXT NOT NULL CHECK(kind IN ('original','controlada','creativa')),
  filename TEXT NOT NULL, content_hash TEXT NOT NULL CHECK(length(content_hash)=64),
  source_hash TEXT, source_bytes BLOB, warnings_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CHECK((kind='original' AND parent_id IS NULL AND analysis_id IS NULL) OR
        (kind!='original' AND parent_id IS NOT NULL AND analysis_id IS NOT NULL)),
  UNIQUE(manuscript_id,number), UNIQUE(id,manuscript_id),
  FOREIGN KEY(parent_id,manuscript_id) REFERENCES version(id,manuscript_id)
);
CREATE TABLE IF NOT EXISTS chapter (
  id INTEGER PRIMARY KEY, version_id TEXT NOT NULL REFERENCES version(id),
  position INTEGER NOT NULL CHECK(position>0), UNIQUE(version_id,position)
);
CREATE TABLE IF NOT EXISTS paragraph (
  chapter_id INTEGER NOT NULL REFERENCES chapter(id), ref TEXT NOT NULL,
  position INTEGER NOT NULL CHECK(position>0), text TEXT NOT NULL,
  heading INTEGER NOT NULL CHECK(heading BETWEEN 0 AND 6), page INTEGER,
  PRIMARY KEY(chapter_id,ref), UNIQUE(chapter_id,position)
);
CREATE TABLE IF NOT EXISTS analysis (
  id TEXT PRIMARY KEY, source_version_id TEXT NOT NULL REFERENCES version(id),
  mode TEXT NOT NULL CHECK(mode IN ('analisis','controlada','creativa')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS review_report (
 analysis_id TEXT NOT NULL REFERENCES analysis(id) ON DELETE CASCADE,
 cycle INTEGER NOT NULL,
 role TEXT NOT NULL,
 report TEXT NOT NULL,
 refs TEXT NOT NULL,
 PRIMARY KEY (analysis_id,cycle,role)
);
CREATE TABLE IF NOT EXISTS permission (
  analysis_id TEXT REFERENCES analysis(id), category TEXT NOT NULL,
  PRIMARY KEY(analysis_id,category)
);
CREATE TABLE IF NOT EXISTS correction_decision (
  analysis_id TEXT REFERENCES analysis(id), proposal_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('aprobar','rechazar','editar')),
  replacement TEXT, position INTEGER CHECK(position>=0), decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(analysis_id,proposal_id)
);
CREATE TABLE IF NOT EXISTS editorial_decision (
  analysis_id TEXT NOT NULL REFERENCES analysis(id), proposal_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('catalogo','revisada')),
  original TEXT, replacement TEXT, applied INTEGER NOT NULL DEFAULT 0,
  catalog_field TEXT NOT NULL DEFAULT 'title',
  PRIMARY KEY(analysis_id,proposal_id)
);
CREATE TABLE IF NOT EXISTS approval (
  id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL REFERENCES analysis(id),
  phase TEXT NOT NULL CHECK(phase IN ('decisiones','creativa','final')),
  result_hash TEXT NOT NULL CHECK(length(result_hash)=64),
  approved INTEGER NOT NULL CHECK(approved IN (0,1)),
  decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(analysis_id,phase)
);
CREATE TABLE IF NOT EXISTS canon_authorization (
  approval_id TEXT PRIMARY KEY REFERENCES approval(id),
  project_id TEXT NOT NULL REFERENCES project(id),
  facts_hash TEXT NOT NULL CHECK(length(facts_hash)=64),
  candidate_hash TEXT CHECK(candidate_hash IS NULL OR length(candidate_hash)=64), applied INTEGER NOT NULL DEFAULT 0 CHECK(applied IN (0,1))
);
CREATE TABLE IF NOT EXISTS canon_review (
  analysis_id TEXT PRIMARY KEY REFERENCES analysis(id)
);
CREATE TABLE IF NOT EXISTS canon_element (
  id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(id),
  kind TEXT NOT NULL, name TEXT NOT NULL, UNIQUE(project_id,kind,name)
);
CREATE TABLE IF NOT EXISTS canon_attribute (
  element_id INTEGER NOT NULL REFERENCES canon_element(id), attribute TEXT NOT NULL,
  value TEXT NOT NULL, source_version_id TEXT NOT NULL REFERENCES version(id),
  paragraph_ref TEXT NOT NULL, approval_id TEXT NOT NULL REFERENCES approval(id),
  PRIMARY KEY(element_id,attribute,value,source_version_id,paragraph_ref)
);
CREATE TABLE IF NOT EXISTS canon_relation (
  origin_id INTEGER NOT NULL REFERENCES canon_element(id),
  destination_id INTEGER NOT NULL REFERENCES canon_element(id),
  kind TEXT NOT NULL, PRIMARY KEY(origin_id,destination_id,kind)
);
CREATE TABLE IF NOT EXISTS agent_run (
  id INTEGER PRIMARY KEY, analysis_id TEXT NOT NULL REFERENCES analysis(id),
  role TEXT NOT NULL, phase TEXT NOT NULL, cycle INTEGER NOT NULL CHECK(cycle BETWEEN 0 AND 3),
  model TEXT, thread_id TEXT, latency_ms REAL NOT NULL CHECK(latency_ms>=0),
  total_tokens INTEGER, input_tokens INTEGER, output_tokens INTEGER, reasoning_tokens INTEGER, cached_tokens INTEGER,
  status TEXT NOT NULL, error_code TEXT, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tool_call (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES agent_run(id),
  server TEXT NOT NULL, tool TEXT NOT NULL, status TEXT NOT NULL, detail_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rag_document (
  name TEXT PRIMARY KEY, checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rag_chunk (
  id TEXT PRIMARY KEY, document_name TEXT NOT NULL REFERENCES rag_document(name),
  position INTEGER NOT NULL, content TEXT NOT NULL, UNIQUE(document_name,position)
);
CREATE TABLE IF NOT EXISTS rag_embedding (
  chunk_id TEXT NOT NULL REFERENCES rag_chunk(id), model TEXT NOT NULL,
  dimensions INTEGER NOT NULL CHECK(dimensions>0), vector BLOB NOT NULL,
  PRIMARY KEY(chunk_id,model)
);
CREATE TABLE IF NOT EXISTS rag_evidence (
  analysis_id TEXT NOT NULL REFERENCES analysis(id),
  chunk_id TEXT NOT NULL, model TEXT NOT NULL, score REAL NOT NULL,
  PRIMARY KEY(analysis_id,chunk_id,model),
  FOREIGN KEY(chunk_id,model) REFERENCES rag_embedding(chunk_id,model) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_manuscript_project ON manuscript(project_id);
CREATE INDEX IF NOT EXISTS ix_run_analysis ON agent_run(analysis_id,id);
CREATE INDEX IF NOT EXISTS ix_tool_run ON tool_call(run_id);
CREATE INDEX IF NOT EXISTS ix_analysis_source ON analysis(source_version_id);
CREATE TRIGGER IF NOT EXISTS version_origin_matches
BEFORE INSERT ON version WHEN NEW.analysis_id IS NOT NULL
BEGIN
  SELECT CASE WHEN NOT EXISTS (
    SELECT 1 FROM analysis a WHERE a.id=NEW.analysis_id AND a.source_version_id=NEW.parent_id AND a.mode=NEW.kind
  ) THEN RAISE(ABORT,'invalid source analysis') END;
END;
