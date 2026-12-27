"""Explicit local setup and intake; UI/MCP share the same project service."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import shutil

from .core import Workspace


def client_config(client: str, home: Path) -> str:
    command = str(Path(sys.executable).resolve())
    args = ["-m", "uvyazka.server"]
    if client == "codex":
        return "[mcp_servers.uvyazka]\ncommand = " + json.dumps(command) + "\nargs = " + json.dumps(args) + "\n\n[mcp_servers.uvyazka.env]\nUVYAZKA_HOME = " + json.dumps(str(home)) + "\n"
    return json.dumps({"mcpServers": {"uvyazka": {"command": command, "args": args, "env": {"UVYAZKA_HOME": str(home)}}}}, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="uvyazka")
    parser.add_argument("--home", help="Local state directory, outside source roots")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("projects")
    p=sub.add_parser("cde-init-owner", help="Initialize an existing pre-role CDE connection as the local OS account")
    p.add_argument("project_id")
    p.add_argument("source_id")
    sub.add_parser("demo")
    sub.add_parser("rvt-status")
    sub.add_parser('cad-status')
    p=sub.add_parser('configure-cad');p.add_argument('--executable',required=True);p.add_argument('--version',default='')
    p=sub.add_parser('configure-embeddings');p.add_argument('--executable',required=True);p.add_argument('--models',required=True)
    p = sub.add_parser("configure-normokontrol", help="Connect a local Нормоконтроль ПСД installation")
    p.add_argument("--executable", required=True, help="Auditor executable or its Python interpreter")
    p.add_argument("--script", help="standalone/nk_desktop.py for a source installation")
    p = sub.add_parser("add-project"); p.add_argument("project_id"); p.add_argument("source_root"); p.add_argument("--name", required=True); p.add_argument("--location", default="")
    p = sub.add_parser("scan"); p.add_argument("project_id"); p.add_argument("--limit", type=int, default=100); p.add_argument('--doc-id',action='append',dest='doc_ids',help='Refresh only registered document IDs; repeat for multiple documents')
    p = sub.add_parser("status"); p.add_argument("project_id")
    p = sub.add_parser("decision-readiness", help="Summarize selected checks before a decision")
    p.add_argument("project_id")
    p.add_argument("--verification", action="append", default=[], metavar="TASK_ID")
    p.add_argument("--validation", action="append", default=[], metavar="TASK_ID")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("search"); p.add_argument("project_id"); p.add_argument("query")
    p = sub.add_parser("client-config"); p.add_argument("client", choices=["codex", "claude-desktop", "gemini-cli"])
    p = sub.add_parser("dashboard"); p.add_argument("--port", type=int, default=8772)
    p = sub.add_parser("team", help="Project web access with individual logins on loopback")
    p.add_argument("project_id")
    p.add_argument("--port", type=int, default=8773)
    p.add_argument("--origin", help="HTTPS site of the project reverse proxy")
    p = sub.add_parser("export-skills"); p.add_argument("destination")
    p = sub.add_parser("build-document", help="Build a project PDF from a JSON recipe or local CSV tables")
    p.add_argument("project_id"); p.add_argument("recipe", type=Path)
    p = sub.add_parser("transcribe", help="Transcribe a local recording with GigaAM v4")
    p.add_argument("recording", type=Path)
    p.add_argument("output", type=Path, help="New UTF-8 .txt file")
    p.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = parser.parse_args(argv)
    try:
        if args.action == "transcribe":
            from .transcription import transcribe
            result = transcribe(args.recording, args.output, args.device)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        workspace = Workspace(args.home)
        if args.action == "client-config":
            print(client_config(args.client, workspace.home)); return
        if args.action == "rvt-status":
            from .construction.rvt_runtime import converter_status
            print(json.dumps(converter_status(workspace.home),ensure_ascii=False,indent=2)); return
        if args.action == 'configure-embeddings':
            from .embedding_worker import configure
            print(json.dumps(configure(workspace.home,args.executable,args.models),ensure_ascii=False,indent=2));return
        if args.action == 'configure-cad':
            from .cad_conversion import configure
            print(json.dumps(configure(workspace.home,args.executable,args.version),ensure_ascii=False,indent=2));return
        if args.action == "configure-normokontrol":
            from .normokontrol import configure
            print(json.dumps(configure(workspace.home, args.executable, args.script), ensure_ascii=False, indent=2))
            return
        if args.action == 'cad-status':
            from .cad_conversion import converter_status
            print(json.dumps(converter_status(workspace.home),ensure_ascii=False,indent=2));return
        if args.action == "export-skills":
            checkout = Path(__file__).resolve().parents[2] / "skills"
            source = checkout if checkout.is_dir() else Path(sys.prefix) / "share/uvyazka/skills"
            if not source.is_dir():
                raise ValueError("Skill resources unavailable in this installation")
            destination = Path(args.destination).expanduser().resolve()
            if destination == source or destination.is_relative_to(source):
                raise ValueError("Choose a separate skill destination")
            files = [p for p in source.rglob("*") if p.is_file()]
            for p in files:
                target = destination / p.relative_to(source)
                if target.exists() and target.read_bytes() != p.read_bytes():
                    raise ValueError("Existing skill differs; choose a new destination: " + str(target))
            for p in files:
                target = destination / p.relative_to(source); target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, target)
            result = {"destination": str(destination), "skills": len(list(source.glob("*/SKILL.md"))), "note": "Configure the target client's skill mechanism separately."}
        elif args.action == "build-document":
            from .engineering_documents import EngineeringDocuments
            from .engineering_table_layout import load_recipe
            recipe = load_recipe(args.recipe)
            mandatory = {"document_id", "title", "metadata", "basis", "request_id"}
            defaults = {"calculations": [], "pages": [], "symbols": [], "sources": [], "assumptions": []}
            if not mandatory <= recipe.keys() or recipe.keys() - mandatory - defaults.keys() - {"tables", "expected_revision", "reason"}:
                raise ValueError("Invalid document recipe fields; see docs/ENGINEERING_WORK.md")
            item = EngineeringDocuments(workspace, args.project_id).build(**(defaults | recipe))
            generation = item["data"]["generation"]
            result = {"document_id": item["item_id"], "revision": item["revision"],
                      "pdf": generation["artifact"], "page_count": len(generation["pages"])}
            if generation.get("table_data"):
                result["table_data"] = generation["table_data"]["artifact"]
        elif args.action == "decision-readiness":
            from .decision_readiness import decision_readiness, summary_text
            result = decision_readiness(workspace, args.project_id, args.verification, args.validation)
            if not args.json:
                print(summary_text(result))
                return
        elif args.action == "add-project":
            result = workspace.create_project(args.project_id, args.name, args.source_root, args.location)
        elif args.action == "cde-init-owner":
            from .cde_publish import migrate
            result=migrate(workspace,args.project_id,args.source_id)
        elif args.action == "scan":
            from .ingest import scan
            result = scan(workspace, args.project_id, args.limit, doc_ids=args.doc_ids)
        elif args.action == "demo":
            from .demo import create_demo
            result = create_demo(workspace)
            from .construction.demo import create_engineering_demo
            create_engineering_demo(workspace)
        elif args.action == "team":
            from .team_http import serve
            serve(workspace, args.project_id, args.port, args.origin); return
        elif args.action == "dashboard":
            from .dashboard import serve
            serve(workspace, args.port); return
        elif args.action == "projects":
            result = workspace.list_projects()
        elif args.action == "search":
            result = workspace.search_project(args.project_id, args.query)
        else:
            result = workspace.project_status(args.project_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.exit(2, "uvyazka: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
