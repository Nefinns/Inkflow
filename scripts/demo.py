import argparse
import json
from pathlib import Path

from backend.config import ROOT, Settings
from backend.exporters import export
from backend.schemas import AnalysisIn, ApprovalIn, RewriteIn
from backend.service import Service

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Demostración local con inferencia real.")
    parser.add_argument("--mode", choices=["analisis", "controlada", "creativa"], default="analisis")
    parser.add_argument("--wiki", action="store_true", help="Autoriza consultas públicas a Wikimedia.")
    args = parser.parse_args()
    service = Service(Settings())
    try:
        source = ROOT / "data/samples/la-ultima-senal.md"
        project = service.repo.create_project({"title": "La última señal", "author": "Ejemplo ficticio",
                                               "genre": "historica", "description": "Muestra de InkFlow Studio."})
        print("El manuscrito ficticio se enviará a Codex.")
        version = service.load(project["id"], project["title"], "es", source.name, source.read_bytes(), False)
        state = service.start(AnalysisIn(source_version_id=version["id"], mode=args.mode,
                              verify_real_world=args.wiki, allowed_changes=["lenguaje", "continuidad"]))
        while state.get("phase"):
            phase, digest, key = state["phase"], state["approval_hash"], state["analysis_id"]
            if phase == "decisiones":
                for row in state["observations"]:
                    print(f"{row['id']} · {row['category']} · {row['original']!r} → {row['replacement']!r}")
                selected = set(input("IDs de correcciones a aprobar, separados por espacios: ").split())
                decisions = [{"proposal_id": x, "action": "aprobar"} for x in sorted(selected)]
                state = service.resume(key, ApprovalIn(phase=phase, approve=True, approval_hash=digest, decisions=decisions))
            elif phase == "creativa":
                approve = input("Autorizar reescritura creativa de lenguaje/continuidad [s/N]: ").lower() == "s"
                state = service.resume(key, RewriteIn(approve=approve, approval_hash=digest))
            else:
                for item in state.get("diff", []):
                    print(f"{item['id']} · ORIGINAL {item['original']!r} · PROPUESTA {item['replacement']!r}")
                for item in state.get("report", {}).get("justifications", []):
                    print(f"{item['diff_id']} · {item['reason']}")
                for item in state.get("canon_candidates", []):
                    print(item["id"], item["fact"])
                approve = input("Aprobar resultado final [s/N]: ").lower() == "s"
                canon = input("IDs de canon a guardar, separados por espacios: ").split() if approve else []
                state = service.resume(key, ApprovalIn(phase=phase, approve=approve, approval_hash=digest, canon_ids=canon))
        outputs = Path("outputs") / state["analysis_id"]
        outputs.mkdir(parents=True, exist_ok=True)
        runs = service.repo.metrics(state["analysis_id"])
        exports = [("reporte", "md"), ("evidencia", "json"), ("evidencia", "md")]
        if state.get("final_version_id"):
            exports.append(("manuscrito", "docx"))
            if args.mode == "creativa":
                exports.append(("informe", "pdf"))
        for kind, fmt in exports:
            content, filename, _ = export(state, kind, fmt, runs)
            (outputs / filename).write_bytes(content)
        print(json.dumps({"state": state["status"], "message": state.get("status_message"),
                          "outputs": str(outputs)}, ensure_ascii=False))
        if state["status"] == "failed":
            raise SystemExit(1)
    finally:
        service.close()
