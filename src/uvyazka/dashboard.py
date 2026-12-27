"""Loopback project view with an explicit, protected native RVT upload route."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
import json
import hmac
import threading

from .core import Workspace

STATIC = Path(__file__).resolve().parent / "ui"


def make_handler(workspace: Workspace):
    from .construction.rvt_upload import RvtUploads,serve_get
    from .construction.rvt_scene_http import RvtSceneUploads, PATH as RVT_SCENE_PATH
    uploads=RvtUploads(workspace)
    rvt_scenes=RvtSceneUploads(workspace)
    from .intake import ProjectIntake
    intake = ProjectIntake(workspace)
    from .meeting_materials import MeetingMaterials
    from .meeting_http import PREFIX as MEETING_PREFIX
    meeting_materials = MeetingMaterials(workspace)
    update_lock = threading.RLock()
    active_writes = 0
    maintenance = False
    class Handler(BaseHTTPRequestHandler):
        def send(self, data, content_type="application/json; charset=utf-8", status=200, *, content_length=None, extra_headers=None):
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False).encode("utf-8")
            elif isinstance(data, str):
                data = data.encode("utf-8")
            self.send_response(status)
            frame="'self' http://tauri.localhost https://tauri.localhost tauri://localhost" if getattr(self.server,'desktop_embed',False) else "'self'" if self.path.startswith(('/simulation/cad/','/norms/')) else "'none'"
            for key, value in {"Content-Type": content_type, "Content-Length": str(len(data) if content_length is None else content_length), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'self'; frame-ancestors "+frame, **(extra_headers or {})}.items():
                self.send_header(key, value)
            from .desktop_http import ORIGINS
            origin=self.headers.get('Origin')
            if getattr(self.server,'desktop_embed',False) and self.path.startswith('/api/desktop/') and origin in ORIGINS:
                self.send_header('Access-Control-Allow-Origin',origin);self.send_header('Vary','Origin')
            self.end_headers()
            if self.command != 'HEAD':
                if content_length is None:
                    self.wfile.write(data)
                else:
                    try:
                        for part in data:
                            self.wfile.write(part)
                    except (BrokenPipeError, ConnectionResetError):
                        pass

        def do_HEAD(self):
            # The CAD SDK probes local workers with HEAD before opening a file.
            # Reuse the protected static GET route and its headers, never API actions.
            if urlparse(self.path).path.startswith('/simulation/'):
                return self.do_GET()
            self.send({'error': 'HEAD is available for viewer resources only'}, status=405)

        def do_OPTIONS(self):
            from .desktop_http import ORIGINS
            if not getattr(self.server,'desktop_embed',False) or self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'} or self.headers.get('Origin') not in ORIGINS or self.path!='/api/desktop/backup':return self.send({'error':'Preflight rejected'},status=403)
            self.send_response(204);self.send_header('Access-Control-Allow-Origin',self.headers['Origin']);self.send_header('Access-Control-Allow-Methods','POST');self.send_header('Access-Control-Allow-Headers','X-Uvyazka-Token');self.end_headers()

        def do_GET(self):
            if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
                return self.send({"error": "Loopback host required"}, status=403)
            request = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(request.query).items()}
            try:
                if request.path == '/simulation/' and q.get('mode') == 'schedule':
                    destination = ('/?project=' + quote(q['project'], safe='') if q.get('project') else '/') + '#schedule'
                    return self.send('', status=302, extra_headers={'Location':destination})
                if request.path.startswith(MEETING_PREFIX):
                    from .meeting_http import get as meeting_get
                    return meeting_get(self, meeting_materials, uploads.token, request.path, q)
                if request.path.startswith('/api/specifications/'):
                    from .specification_editor_http import serve_get as specification_get
                    return specification_get(self, workspace, uploads.token, request.path, q)
                if request.path == RVT_SCENE_PATH:
                    return self.send(rvt_scenes.config(uploads.token))
                from .desktop_http import serve_get as desktop_get
                if desktop_get(self,workspace,uploads.token,request.path):return
                from .norms_http import serve_get as norms_get
                if norms_get(self,workspace,uploads.token,request.path,q):return
                from .equipment_http import serve_get as equipment_get
                if equipment_get(self, uploads.token, request.path):return
                from .construction.clash_http import serve_get as clash_get
                if clash_get(self,workspace,uploads.token,request.path,q):return
                from .semantic_http import serve_get as semantic_get
                if semantic_get(self,workspace,request.path,q):return
                from .model_data_http import serve_get as model_data_get
                if model_data_get(self,workspace,uploads.token,request.path,q):return
                from .intake_http import serve_get as intake_get
                if intake_get(self, intake, uploads.token, request.path, q):return
                from .measurement_http import serve_get as measurement_get
                if measurement_get(self, workspace, uploads.token, request.path, q):return
                from .structure_http import serve_get as structure_get
                if structure_get(self, workspace, uploads.token, request.path, q):return
                from .file_register_http import serve_get as file_register_get
                if file_register_get(self, workspace, uploads.token, request.path, q):return
                from .construction.rvt_catalog_http import serve_get as catalog_get
                if catalog_get(self, workspace, uploads.token, request.path, q):return
                from .construction.viewer_workspace_http import serve_get as viewer_get
                if viewer_get(self,workspace,uploads.token,request.path,q):return
                if serve_get(self,uploads,request.path,q):return
                from .construction.http import serve_route
                if serve_route(self, workspace, request.path, q):
                    return
                static = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/rvt.js": ("rvt.js", "text/javascript"), "/intake.js": ("intake.js", "text/javascript"), "/intake.css": ("intake.css", "text/css"), "/style.css": ("style.css", "text/css")}
                static['/language.js'] = ('language.js', 'text/javascript')
                static['/project-shell.css'] = ('project-shell.css', 'text/css')
                static['/workspace.css'] = ('workspace.css', 'text/css')
                static['/uvyazka-mark.svg'] = ('uvyazka-mark.svg', 'image/svg+xml')
                static['/uvyazka.svg'] = ('uvyazka.svg', 'image/svg+xml')
                static['/project-history.js'] = ('project-history.js', 'text/javascript')
                static['/table-controls.js'] = ('table-controls.js', 'text/javascript')
                static['/project-home.js'] = ('project-home.js', 'text/javascript')
                static['/project-time.js'] = ('project-time.js', 'text/javascript')
                static['/project-time.css'] = ('project-time.css', 'text/css')
                static['/lifecycle-handover.js'] = ('lifecycle-handover.js', 'text/javascript')
                static['/lifecycle.js'] = ('lifecycle.js', 'text/javascript')
                static['/project-bi.js'] = ('project-bi.js', 'text/javascript')
                static['/project-reports.js'] = ('project-reports.js', 'text/javascript')
                static['/report-control.js'] = ('report-control.js', 'text/javascript')
                static['/report-control.css'] = ('report-control.css', 'text/css')
                static['/cde.js'] = ('cde.js', 'text/javascript')
                static['/cde-baseline.js'] = ('cde-baseline.js', 'text/javascript')
                static['/cde-packages.js'] = ('cde-packages.js', 'text/javascript')
                static['/cde-map.js'] = ('cde-map.js', 'text/javascript')
                static['/point-map.js'] = ('point-map.js', 'text/javascript')
                static['/alignment.js'] = ('alignment.js', 'text/javascript')
                static['/cde.css'] = ('cde.css', 'text/css')
                static['/project-bi.css'] = ('project-bi.css', 'text/css')
                static['/volume-rows.js'] = ('volume-rows.js', 'text/javascript')
                static['/lifecycle-assurance.js'] = ('lifecycle-assurance.js', 'text/javascript')
                static['/lifecycle.css'] = ('lifecycle.css', 'text/css')
                static['/project-diagrams.js'] = ('project-diagrams.js', 'text/javascript')
                static['/project-diagrams.css'] = ('project-diagrams.css', 'text/css')
                static['/sharing.js'] = ('sharing.js', 'text/javascript')
                static['/project-management.js'] = ('project-management.js', 'text/javascript')
                static['/project-schedule.js'] = ('project-schedule.js', 'text/javascript')
                static.update({"/measurements/": ("measurements.html", "text/html"),
                               "/measurements.js": ("measurements.js", "text/javascript"),
                               "/measurement-coordinates.js": ("measurement-coordinates.js", "text/javascript"),
                               "/measurements.css": ("measurements.css", "text/css")})
                static.update({"/structure.js": ("structure.js", "text/javascript"), "/structure.css": ("structure.css", "text/css")})
                static.update({'/file-register.js': ('file-register.js','text/javascript'), '/file-register.css': ('file-register.css','text/css')})
                static.update({'/project-registers.js': ('project-registers.js', 'text/javascript'),
                               '/project-registers.css': ('project-registers.css', 'text/css')})
                static['/equipment-kit.js'] = ('equipment-kit.js', 'text/javascript')
                static.update({'/meeting-work.js': ('meeting-work.js', 'text/javascript'),
                               '/meeting-work.css': ('meeting-work.css', 'text/css')})
                static.update({"/search.js": ("search.js", "text/javascript"), "/search.css": ("search.css", "text/css")})
                static['/norms.js'] = ('norms.js', 'text/javascript')
                static.update({'/equipment.js': ('equipment.js', 'text/javascript'),
                               '/equipment.css': ('equipment.css', 'text/css')})
                static.update({'/model-data.js': ('model-data.js', 'text/javascript'), '/model-data.css': ('model-data.css', 'text/css')})
                static['/specification-editor.css'] = ('specification-editor.css', 'text/css')
                if request.path in static:
                    name, mime = static[request.path]
                    return self.send((STATIC / name).read_bytes(), mime + "; charset=utf-8")
                if request.path == "/api/projects":
                    return self.send(workspace.list_projects(include_status=q.get('light') != '1'))
                if request.path == "/api/project-management":
                    return self.send(workspace.project_directory())
                project_id = q.get("project_id", ""); workspace.project(project_id)
                if request.path == '/api/sharing':
                    from .team_http import admin_view
                    return self.send(admin_view(workspace, project_id, uploads.token))
                if request.path == '/api/project-diagrams':
                    if q.get("section") == "events":
                        from .project_events import timeline
                        return self.send(timeline(workspace, project_id))
                    from .project_diagrams import overview
                    return self.send(overview(workspace, project_id, models=q.get("section") == "models"))
                if request.path.startswith('/api/project-schedules/'):
                    from .project_schedule import serve_get as schedule_get
                    return schedule_get(self, workspace, uploads.token, request.path, q)
                if request.path.startswith("/api/project-registers/"):
                    from .project_registers import ProjectRegisters, XLSX_MIME
                    registers = ProjectRegisters(workspace, project_id)
                    if request.path == "/api/project-registers/file-classification":
                        from .file_classification import FileClassification
                        return self.send(FileClassification(workspace, project_id).read(q["register_id"], q["row_id"]))
                    if request.path == "/api/project-registers/search":
                        return self.send(registers.search(q.get("q",""), int(q.get("offset",0))))
                    if request.path.endswith("/list"):
                        return self.send(registers.list())
                    if request.path.endswith("/record"):
                        return self.send(registers.record(q["register_id"], q["row_id"]))
                    if request.path == "/api/project-registers/object-library":
                        from .project_library import library
                        return self.send(library(workspace, project_id, q["object_id"]))
                    if request.path == "/api/project-registers/pinned-pdf":
                        from .project_library import pinned_pdf
                        data = pinned_pdf(workspace, project_id, q["register_id"], q["row_id"], q["sha256"])
                        if data is None:
                            return self.send("Файл недоступен или версия изменилась. Откройте карточку документа.",
                                             "text/plain; charset=utf-8", status=409)
                        return self.send(data, "application/pdf")
                    if request.path == "/api/project-registers/object-documents":
                        from .project_document_navigation import object_documents
                        return self.send(object_documents(workspace, project_id, q['object_id'], q.get('status', ''),
                                                          int(q.get('offset', 0))))
                    if request.path.endswith("/evidence"):
                        return self.send(registers.evidence(q["register_id"],q["row_id"],int(q["source_index"])))
                    try:
                        groups = json.loads(q["group_by"]) if "group_by" in q else None
                        filters = json.loads(q.get("filters", "{}"))
                        columns = json.loads(q["columns"]) if "columns" in q else None
                    except json.JSONDecodeError:
                        raise ValueError("Некорректная группировка или отбор") from None
                    args = (q["register_id"], groups, q.get("q", ""), filters)
                    sort = dict(sort_by=q.get('sort_by') or None, descending=q.get('descending')=='1')
                    if request.path.endswith("/rows"):
                        return self.send(registers.view(*args, int(q.get("offset", "0")), int(q.get("limit", "40")), **sort))
                    if request.path.endswith("/xlsx"):
                        title, payload = registers.xlsx(*args, columns, q.get("sources", "1") != "0", **sort)
                        filename = quote(title + ".xlsx", safe="")
                        return self.send(payload, XLSX_MIME, extra_headers={
                            "Content-Disposition": "attachment; filename=register.xlsx; filename*=UTF-8''" + filename,
                        })
                    return self.send({"error": "Not found"}, status=404)
                if request.path.startswith("/api/coordination/"):
                    from .coordination import Coordination
                    coordination = Coordination(workspace)
                    if request.path.endswith("/audits"):
                        return self.send(coordination.audits(project_id))
                    if request.path.endswith("/issues"):
                        return self.send(coordination.findings(project_id, q["audit_id"], int(q.get("offset", "0")), int(q.get("limit", "40")), q.get("category") or None))
                    return self.send({"error": "Not found"}, status=404)
                if request.path == "/api/status":
                    return self.send(workspace.project_status(project_id))
                if request.path == "/api/facts":
                    return self.send(workspace.get_project_facts(project_id))
                if request.path == "/api/summary":
                    from .project_summary import ProjectSummary
                    return self.send(ProjectSummary(workspace,project_id).read(q.get("q",""),q.get("group") or None,int(q.get("offset","0")),int(q.get("limit","30"))))
                if request.path == "/api/checks":
                    return self.send(workspace.get_reconciliation(project_id))
                if request.path == "/api/documents":
                    return self.send(workspace.find_documents(project_id, q.get("q", ""), 30, int(q.get("offset", "0"))))
                if request.path == "/api/search":
                    return self.send(workspace.search_project(project_id, q.get("q", "")))
                if request.path == "/api/source":
                    return self.send(workspace.read_evidence(project_id, q["doc_id"], int(q.get("page", "1")), int(q.get("offset", "0")), 6000, q.get("sha256"), q.get("parser_revision")))
                if request.path in {"/api/pdf", "/api/page-image"}:
                    doc, path = workspace.source_record(project_id, q["doc_id"])
                    if doc["extension"] != ".pdf":
                        raise ValueError("Only PDF has a page image")
                    if q.get("sha256") != doc["sha256"]:
                        return self.send({"error": "Source changed; original no longer matches this observation"}, status=409)
                    copy = None
                    state = workspace.source_state(project_id, q["doc_id"], full_hash=True)["status"]
                    if state == "source_unavailable":
                        from .project_library import mirror_pdf
                        copy = mirror_pdf(workspace, project_id, doc)
                    if state != "content_hash_matches" and copy is None:
                        reason = "Файл недоступен или версия изменилась. Откройте карточку документа."
                        if request.path == "/api/pdf":
                            return self.send(reason, "text/plain; charset=utf-8", status=409)
                        return self.send({"error": reason}, status=409)
                    if request.path == "/api/pdf":
                        return self.send(copy if copy is not None else path.read_bytes(), "application/pdf")
                    import pymupdf
                    with (pymupdf.open(stream=copy, filetype="pdf") if copy is not None else pymupdf.open(path)) as pdf:
                        page = int(q.get("page", "1"))
                        if not 1 <= page <= len(pdf):
                            raise ValueError("Unknown PDF page")
                        p = pdf[page - 1]
                        bound = 4000 if q.get("detail") == "plan" else 2000
                        scale = min(2, bound / max(p.rect.width, p.rect.height))
                        return self.send(p.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"), "image/png",
                                         extra_headers={"X-Uvyazka-Page-Count": str(len(pdf))})
                self.send({"error": "Not found"}, status=404)
            except (KeyError, ValueError) as exc:
                self.send({"error": str(exc)}, status=400)
            except Exception as exc:
                self.send({"error": "Unable to read project: " + str(exc)}, status=500)

        def do_POST(self):
            nonlocal active_writes, maintenance
            desktop_backup = urlparse(self.path).path == '/api/desktop/backup'
            with update_lock:
                if maintenance:
                    return self.send({'error':'Установка обновления: запись временно остановлена'},status=503)
                if not desktop_backup: active_writes += 1
            try:
                return self._do_POST()
            finally:
                if not desktop_backup:
                    with update_lock: active_writes -= 1

        def _do_POST(self):
            nonlocal maintenance
            if self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}:
                return self.send({'error':'Loopback host required'},status=403)
            request=urlparse(self.path)
            measurement = request.path.startswith('/api/measurements/')
            intake_request = request.path.startswith('/api/intake/')
            viewer_workspace = request.path == '/api/viewer/workspace'
            catalogue = request.path == '/api/rvt/catalog'
            structure = request.path.startswith('/api/structure/')
            file_register = request.path in {'/api/file-register/scan','/api/file-register/building-folder','/api/file-register/participants'}
            classification = request.path == '/api/project-registers/file-classification'
            project_management = request.path == '/api/project-management'
            sharing = request.path == '/api/sharing'
            schedule_import = request.path == '/api/project-schedules/import'
            specifications = request.path.startswith('/api/specifications/')
            semantic = request.path=='/api/semantic/build'
            model_data = request.path in {'/api/models/read','/api/models/table'}
            rvt_scene = request.path == RVT_SCENE_PATH
            norms = request.path.startswith('/norms/api/')
            equipment = request.path.startswith('/api/equipment/')
            meetings = request.path.startswith(MEETING_PREFIX)
            review3d = request.path.startswith('/api/review3d/')
            desktop = request.path=='/api/desktop/backup' and getattr(self.server,'desktop_embed',False)
            if request.path!='/api/rvt/upload' and not any((measurement, intake_request, catalogue, structure,
                    specifications, semantic, viewer_workspace, review3d, desktop, model_data, rvt_scene,
                    norms, file_register, equipment, classification, meetings, project_management, schedule_import, sharing)):
                return self.send({"error": "Use explicit MCP tools for observations"}, status=405)
            origin=self.headers.get('Origin')
            from .desktop_http import ORIGINS
            if (origin and origin!='http://'+self.headers['Host'] and not (desktop and origin in ORIGINS)) or not hmac.compare_digest(self.headers.get('X-Uvyazka-Token',''),uploads.token):
                return self.send({'error':'Open the local dashboard before writing'},status=403)
            try:
                if sharing:
                    from .team_http import manage
                    return manage(self, workspace, request.query)
                if schedule_import:
                    from .project_schedule import serve_post as schedule_post
                    query = {key: values[0] for key, values in parse_qs(request.query).items()}
                    return schedule_post(self, workspace, query)
                if project_management:
                    if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                        raise ValueError('Ожидается JSON-запрос')
                    length = int(self.headers.get('Content-Length', 0))
                    if not 2 <= length <= 40000:
                        raise ValueError('Некорректный объём запроса')
                    self.connection.settimeout(30)
                    payload = json.loads(self.rfile.read(length))
                    if not isinstance(payload, dict) or set(payload) != {'project_ids', 'archived'}:
                        raise ValueError('Укажите проекты и действие')
                    return self.send(workspace.set_projects_archived(**payload))
                if meetings:
                    from .meeting_http import post as meeting_post
                    query = {key: values[0] for key, values in parse_qs(request.query).items()}
                    return meeting_post(self, meeting_materials, request.path, query)
                if classification:
                    from .file_classification import ClassificationConflict, FileClassification
                    query = {key: values[0] for key, values in parse_qs(request.query).items()}
                    if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                        raise ValueError('Ожидается JSON-запрос')
                    length = int(self.headers.get('Content-Length', 0))
                    if not 2 <= length <= 16384:
                        raise ValueError('Некорректный объём запроса')
                    self.connection.settimeout(30)
                    payload = json.loads(self.rfile.read(length))
                    if not isinstance(payload, dict) or set(payload) != {'revision', 'changes', 'reason'}:
                        raise ValueError('Укажите версию, изменения и основание правки')
                    editor = FileClassification(workspace, query['project_id'])
                    try:
                        return self.send(editor.update(query['register_id'], query['row_id'], **payload))
                    except ClassificationConflict as error:
                        return self.send({'error': str(error)}, status=409)
                if rvt_scene:
                    return rvt_scenes.serve(self)
                if norms:
                    from .norms_http import serve_post as norms_post
                    return norms_post(self,workspace,request.path)
                if equipment:
                    from .equipment_http import serve_post as equipment_post
                    return equipment_post(self, request.path)
                if model_data:
                    from .model_data_http import serve_post as model_data_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return model_data_post(self,workspace,query,request.path)
                if desktop:
                    from .desktop_http import backup
                    with update_lock:
                        if active_writes or meeting_materials.active():
                            return self.send({'error':'Дождитесь завершения записи в проект'},status=409)
                        maintenance = True
                    try: result = backup(workspace)
                    except Exception:
                        with update_lock: maintenance = False
                        raise
                    return self.send(result)
                if review3d:
                    from .construction.clash_http import serve_post as clash_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    self.connection.settimeout(60)
                    return clash_post(self,workspace,request.path,query.get('project_id',''),query)
                if viewer_workspace:
                    from .construction.viewer_workspace_http import serve_post as viewer_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return viewer_post(self,workspace,query)
                if semantic:
                    from .semantic_http import serve_post as semantic_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return semantic_post(self,workspace,query)
                if structure:
                    from .structure_http import serve_post as structure_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return structure_post(self,workspace,request.path,query)
                if file_register:
                    from .file_register_http import serve_post as register_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return register_post(self, workspace, request.path, query)
                if specifications:
                    from .specification_editor_http import serve_post as specification_post
                    query = {k: v[0] for k, v in parse_qs(request.query).items()}
                    return specification_post(self, workspace, request.path, query)
                if catalogue:
                    from .construction.rvt_catalog_http import serve_post as catalog_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return catalog_post(self, workspace, query)
                if intake_request:
                    from .intake_http import serve_post as intake_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return intake_post(self, intake, request.path, query)
                if measurement:
                    from .measurement_http import serve_post
                    query={k:v[0] for k,v in parse_qs(request.query).items()}
                    return serve_post(self, workspace, request.path, query.get('project_id',''))
                if self.headers.get('Content-Type')!='application/octet-stream':raise ValueError('Raw RVT upload required')
                if self.headers.get('Transfer-Encoding'):raise ValueError('Content-Length required')
                query={k:v[0] for k,v in parse_qs(request.query).items()}
                self.connection.settimeout(60)
                result=uploads.receive(query.get('project_id',''),query.get('filename',''),int(self.headers.get('Content-Length','0')),self.rfile,query.get('simulate')=='1')
                self.send(result,status=202)
            except (ValueError,KeyError,TypeError,OSError) as error:self.send({'error':str(error)},status=400)

        def log_message(self, *args):
            pass
    return Handler


def serve(workspace: Workspace, port: int = 8772):
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(workspace))
    print(f"Увязка: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
