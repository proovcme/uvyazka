"""One read-only snapshot for the plan and project responsibility diagram."""
import json

from .core import connection

REGISTERS = ("site-plan", "objects", "project-roles", "organizations", "team",
             "contacts", "design-responsibilities", "design-materials")


def overview(workspace, project_id, *, models=False):
    workspace.project(project_id)
    data = {key: [] for key in REGISTERS}
    data.update(links=[], participants=[], assignments=[], partners=[], object_library=True, object_links={})
    with connection(workspace.db_path(project_id), readonly=True) as db:
        db.execute("begin")
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        if "file_register_participants" in tables:
            data["participants"] = [dict(r) for r in db.execute(
                "select name,organization,role,process from file_register_participants where kind='person'")]
        if "project_registers" not in tables:
            return data
        if models:
            data["model_links"] = {}
            roots = workspace.source_roots(project_id, _db=db)
            data["offline_roots"] = [alias for alias, root in roots.items() if not root.is_dir()]
            if "project_register_links" in tables:
                for model, obj in db.execute("""
                        select left_row,right_row from project_register_links
                          where left_register='bim-models' and right_register='objects'
                        union select right_row,left_row from project_register_links
                          where right_register='bim-models' and left_register='objects'"""):
                    data["model_links"].setdefault(model, []).append(obj)
        for key in REGISTERS:
            meta = db.execute("select fields from project_registers where id=?", (key,)).fetchone()
            if not meta:
                continue
            fields = [field["id"] for field in json.loads(meta[0])]
            for row in db.execute("""select r.row_id,r.cells,r.sources,r.source_path,d.doc_id,d.sha256,d.extension
                    from project_register_rows r left join documents d on d.relative_path=r.source_path
                    where r.register_id=? order by r.position""", (key,)):
                record = dict(zip(fields, json.loads(row["cells"])))
                record["id"] = row["row_id"]
                if key in {"site-plan", "design-materials"} and row["extension"] == ".pdf":
                    source = next((s for s in json.loads(row["sources"])
                                   if s.get("path") == row["source_path"]), {})
                    if row["sha256"] and row["sha256"] == source.get("sha256"):
                        record.update(doc_id=row["doc_id"], sha256=row["sha256"],
                                      page=record.get("page") or source.get("page", 1))
                data[key].append(record)
        if "project_register_links" in tables:
            for record, kind in db.execute("""
                    select left_row,right_register from project_register_links where left_register='objects'
                    and right_register in ('documents','organizations','contacts','team')
                    union select right_row,left_register from project_register_links where right_register='objects'
                    and left_register in ('documents','organizations','contacts','team')"""):
                data["object_links"].setdefault(record, []).append(kind)
            roles = {r["id"]:r["organization_id"] for r in data["project-roles"] if r.get("organization_id")}
            for record, kind, company, basis in db.execute(
                    """select left_row,left_register,right_row,basis from project_register_links
                       where right_register='organizations' and left_register in ('objects','project-roles')
                       union select right_row,right_register,left_row,basis from project_register_links
                       where left_register='organizations' and right_register in ('objects','project-roles')"""):
                if kind == "objects":
                    data["assignments"].append([record,company,basis])
                elif record in roles and roles[record] != company:
                    data["partners"].append([roles[record],company,basis])
            data["links"] = [list(r) for r in db.execute(
                """select left_row,right_register,right_row from project_register_links
                   where left_register='design-responsibilities'
                   and right_register in ('objects','contacts','organizations','design-materials')
                   union select right_row,left_register,left_row from project_register_links
                   where right_register='design-responsibilities'
                   and left_register in ('objects','contacts','organizations','design-materials')""")]
    return data
