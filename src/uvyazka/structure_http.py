"""Loopback adapter, protected by dashboard Host/Origin/token checks on writes."""
import json
from .project_structure import ProjectStructure


def serve_get(handler,workspace,token,path,q):
    if not path.startswith('/api/structure/'):return False
    if path=='/api/structure/config':handler.send({'write_token':token});return True
    if path == '/api/structure/cde/verifier':
        from pathlib import Path
        handler.send(Path(__file__).with_name("verify_configuration.py").read_bytes(),"application/octet-stream",
                     extra_headers={"Content-Disposition":"attachment; filename=verify_configuration.py"})
        return True
    if path == '/api/structure/cde/manifest':
        from .cde_archive import catalogue,manifest_bytes
        package=int(q['package'])
        data=catalogue(workspace,q['project_id'],q['source_id'],package)
        handler.send(manifest_bytes(data),"application/json",
                     extra_headers={"Content-Disposition":f"attachment; filename=configuration-{package}.json"})
        return True
    if path == '/api/structure/cde/archive':
        from .cde_archive import export
        package=int(q['package'])
        with export(workspace,q['project_id'],q['source_id'],package) as (stream,size):
            handler.send(iter(lambda:stream.read(1024*1024),b''),'application/zip',content_length=size,
                extra_headers={'Content-Disposition':f'attachment; filename=configuration-{package}.zip'})
        return True
    if path == '/api/structure/model-elements':
        from .model_lineage import choices
        handler.send(choices(workspace,q['project_id'],dataset=q['dataset'],query=q.get('query',''),
                             offset=int(q.get('offset',0))))
        return True
    if path == '/api/structure/cde/batch':
        from .cde_batch import render
        report=render(workspace,q["project_id"],q["source_id"],int(q["batch"]))
        handler.send(report,"text/html; charset=utf-8",extra_headers={"Cache-Control":"no-store"})
        return True
    if path == '/api/structure/cde/letter':
        from .cde_letters import render
        report=render(workspace,q["project_id"],q["source_id"],int(q["letter"]))
        handler.send(report,"text/html; charset=utf-8",extra_headers={
            "Content-Disposition":"attachment; filename=transmittal.html"} if q.get("download")=="html" else {})
        return True
    if path == '/api/structure/cde/points':
        from .cde_point_map import render
        report=render(workspace,q["project_id"],q["source_id"],int(q["version"]),offline=q.get("download")=="html",
                      previous=int(q["previous"]) if q.get("previous") else None)
        handler.send(report,"text/html; charset=utf-8",extra_headers={
            "Content-Disposition":"attachment; filename=uvyazka-points.html"} if q.get("download")=="html" else {})
        return True
    if path == '/api/structure/cde/alignment':
        from .cde_alignment import render
        offline=q.get("download")=="html"
        report=render(workspace,q["project_id"],q["source_id"],int(q["version"]),int(q["previous"]),offline=offline,xref=json.loads(q.get("xref","null")))
        handler.send(report,"text/html; charset=utf-8",extra_headers={
            "Content-Disposition":"attachment; filename=uvyazka-xy.html"} if offline else {})
        return True
    if path == '/api/structure/cde/packages':
        from .cde_review import compare
        handler.send(compare(workspace,q["project_id"],q["source_id"],int(q["previous"]),int(q["current"])))
        return True
    if path == '/api/structure/cde/changes':
        if q.get("download")=="html":
            from .cde_comparison_report import render
            report=render(workspace,q["project_id"],q["source_id"],int(q["version"]),
                          int(q["previous"]) if q.get("previous") else None,q.get("match","native"))
            handler.send(report,"text/html; charset=utf-8",extra_headers={
                "Content-Disposition":"attachment; filename=uvyazka-comparison.html"})
            return True
        from .cde_models import compare
        handler.send(compare(workspace,q["project_id"],q["source_id"],int(q["version"]),
                            int(q["previous"]) if q.get("previous") else None,
                            q.get("match","native"),int(q.get("offset",0))))
        return True
    if path == '/api/structure/cde/file':
        from .cde_publish import issue_file
        from urllib.parse import quote
        file,row=issue_file(workspace,q["project_id"],q["source_id"],int(q["issue"]))
        with file.open("rb") as stream:
            handler.send(iter(lambda:stream.read(1024*1024),b""),"application/octet-stream",content_length=row["size"],
                         extra_headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(row["destination"].split("/")[-1])})
        return True
    if path == '/api/structure/cde/version':
        from urllib.parse import quote
        from .cde import open_version
        with open_version(workspace,q["project_id"],q["source_id"],int(q["version"])) as file:
            handler.send(file["blocks"],"application/octet-stream",content_length=file["size"],
                         extra_headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(file["name"])})
        return True
    if path == '/api/structure/cde':
        from .cde import inventory
        handler.send(inventory(workspace,q["project_id"],q.get("source_id")))
        return True
    if path == '/api/structure/report-control':
        from .report_control import report_control
        handler.send(report_control(workspace,q["project_id"]))
        return True
    if path == '/api/structure/project-reports':
        from .project_reports import reports
        handler.send(reports(workspace,q["project_id"],int(q["edition"]) if "edition" in q else None,
                             int(q.get("offset",0))))
        return True
    if path == '/api/structure/project-time':
        from .project_time import read
        handler.send(read(workspace,q["project_id"],**{k:q.get(k) for k in ("at","compare","plan","other")}))
        return True
    if path == '/api/structure/project-bi':
        from .lifecycle_bi import project_bi
        handler.send(project_bi(workspace,q["project_id"],q.get("plan_id"),q.get("metric"),limit=None,
                                as_of=q.get("as_of"),compare_to=q.get("compare_to"),view=q.get("view","summary"),
                                weeks=int(q.get("weeks",8))))
        return True
    if path == '/api/structure/lifecycle-recent':
        from .lifecycle import recent_plans
        handler.send(recent_plans(workspace,q["project_id"]))
        return True
    if path == '/api/structure/lifecycle-stock':
        from .lifecycle_holds import stock_at
        handler.send(stock_at(workspace,q["project_id"],q["plan_id"],int(q["revision"]),q["through"]))
        return True
    if path == '/api/structure/lifecycle-volume-rows':
        from .volume_rows import browse_rows
        handler.send(browse_rows(workspace,q['project_id'],q['doc_id'],q['sha256'],
                                 int(q.get('offset',0)),q.get('query','')))
        return True
    if path == '/api/structure/lifecycle-journal':
        from .im_journal import journal
        handler.send(journal(workspace, q['project_id'], q.get('kind',''),
                             q.get('plan_id') if q.get('scope')=='plan' else None,
                             int(q.get('offset',0)), change_offset=int(q.get('change_offset',0)),
                             event_id=q.get('event_id','')))
        return True
    if path in ('/api/structure/lifecycle-passport', '/api/structure/lifecycle-impacts'):
        from .im_passport import passport, impacts
        read = passport if path.endswith('passport') else impacts
        handler.send(read(workspace, q['project_id'], q.get('plan_id','main'), int(q['revision'])))
        return True
    if path == '/api/structure/lifecycle-sources':
        from .lifecycle_sources import search_sources
        handler.send(search_sources(workspace, q['project_id'], q.get('query',''), q.get('channel',''),
                                    int(q.get('offset',0))))
        return True
    if path == '/api/structure/lifecycle-decisions':
        from .lifecycle_decisions import decision_index
        handler.send(decision_index(workspace, q['project_id'], q.get('object_id'), int(q.get('offset',0))))
        return True
    if path == '/api/structure/lifecycle-plans':
        from .lifecycle import Lifecycle
        handler.send(Lifecycle(workspace, q['project_id']).plans(q.get("object_id")))
        return True
    if path == '/api/structure/lifecycle':
        from .lifecycle import Lifecycle, schema
        ledger = Lifecycle(workspace, q['project_id'], q.get('plan_id', 'main'))
        data = ledger.read(
            int(q['revision']) if 'revision' in q else None,
            int(q['compare_to']) if 'compare_to' in q else None, q.get('focus'))
        handler.send(dict(data, schema=schema(), plans=ledger.plans()["items"]))
        return True
    if path=='/api/structure/equipment-kit':
        from .equipment_kit import EquipmentKit
        handler.send(EquipmentKit(workspace,q['project_id']).get(q['object_id'],q.get('run_id')))
        return True
    service=ProjectStructure(workspace,q['project_id'])
    if path=='/api/structure/report':
        from .review_report import ReviewReport
        report = ReviewReport(workspace, q['project_id'])
        revision = int(q['revision']) if q.get('revision') else None
        if q.get('format') == 'pdf':
            from .review_statement import render_pdf
            handler.send(render_pdf(report, q['task_id'], revision), 'application/pdf')
            return True
        exported=report.export(q['task_id'],q.get('format','json'),revision,'http://'+handler.headers['Host'])
        handler.send(exported['content'],exported['content_type'])
    elif path=='/api/structure/calculate':
        from .structure_calculation import StructureCalculation
        handler.send(StructureCalculation(workspace,q['project_id']).calculate(q['table_id'],q['expression']))
    elif path=='/api/structure/tasks':
        from .review_work import ReviewWork
        handler.send(ReviewWork(workspace,q['project_id']).get(q.get('task_id'),int(q.get('offset',0)),int(q.get('limit',20)),
                     int(q.get('unit_offset',0)),int(q.get('unit_limit',40)),int(q['revision']) if q.get('revision') else None,
                     query=q.get('q',''),object_id=q.get('object_id')))
    elif path=='/api/structure/analysis':
        from .structure_analysis import StructureAnalysis
        handler.send(StructureAnalysis(workspace,q['project_id']).read(q['analysis_id'],reader=q.get('reader'),
                     revision=int(q['revision']) if q.get('revision') else None))
    elif path=='/api/structure/catalog':
        handler.send(service.catalog(q.get('kind','sheets'),q.get('q',''),q.get('doc_id'),int(q.get('offset',0)),int(q.get('limit',40)),q.get('history')=='1'))
    elif path=='/api/structure/table':
        handler.send(service.read(q['table_id'],int(q.get('offset',0)),int(q.get('limit',40)),int(q.get('column_offset',0)),int(q.get('column_limit',20))))
    else:handler.send({'error':'Unknown structure route'},status=404)
    return True


def serve_post(handler,workspace,path,q):
    if path=='/api/structure/cde/archive':
        from .cde_archive import verify
        if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type')!='application/octet-stream':
            raise ValueError('Нужен архив ZIP с указанным размером')
        handler.connection.settimeout(180)
        handler.send(verify(workspace,q['project_id'],q['source_id'],int(q['package']),handler.rfile,
                            int(handler.headers.get('Content-Length',0))))
        return
    if path=='/api/structure/cde/draft':
        from .cde_publish import draft
        if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type')!='application/octet-stream':
            raise ValueError('Нужен файл с указанным размером')
        handler.connection.settimeout(120)
        handler.send(draft(workspace,q["project_id"],q["source_id"],q["path"],
                           int(q["version"]) if q.get("version") else None,handler.rfile,
                           int(handler.headers.get("Content-Length",0))))
        return
    lifecycle = {'/api/structure/delivery-plan','/api/structure/archive-evidence',
                 '/api/structure/group-suggest','/api/structure/group-decision','/api/structure/model-suggest','/api/structure/profile-save','/api/structure/profile-apply',
                 '/api/structure/model-link', '/api/structure/model-repeat', '/api/structure/lifecycle', '/api/structure/lifecycle-decision', '/api/structure/lessons',
                 '/api/structure/project-reports','/api/structure/report-control','/api/structure/cde',
                 '/api/structure/lifecycle-plans', '/api/structure/lifecycle-handover','/api/structure/model-delivery', '/api/structure/lifecycle-impact'}
    if path not in lifecycle and path not in {'/api/structure/build','/api/structure/review','/api/structure/analysis','/api/structure/task-create','/api/structure/task-update','/api/structure/task-conclusion','/api/structure/equipment-kit'}:raise ValueError('Unknown structure action')
    if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type','').split(';')[0]!='application/json':
        raise ValueError('JSON with Content-Length required')
    length=int(handler.headers.get('Content-Length',0))
    if not 2<=length<=160*1024:raise ValueError('Request exceeds 160 KiB')
    handler.connection.settimeout(60);raw=handler.rfile.read(length)
    if len(raw)!=length:raise ValueError('Incomplete request')
    def reject(value):raise ValueError('Nonfinite JSON value: '+value)
    body=json.loads(raw,parse_constant=reject)
    if not isinstance(body,dict):raise ValueError('JSON object required')
    if path in lifecycle:
        from .lifecycle import Lifecycle, search_lessons
        if path.endswith('/cde'):
            from .cde import access
            handler.send(access(workspace,q["project_id"],**body))
        elif path.endswith('/delivery-plan'):
            from .delivery_control import plan
            handler.send(plan(workspace,q["project_id"],**body))
        elif path.endswith('/archive-evidence'):
            from .delivery_control import evidence
            handler.send(evidence(workspace,q["project_id"],**body))
        elif path.endswith('/group-suggest'):
            from .model_lineage import suggest_group
            handler.send(suggest_group(workspace,q["project_id"],**body))
        elif path.endswith('/group-decision'):
            from .model_lineage import review_change
            handler.send(review_change(workspace,q["project_id"],**body))
        elif path.endswith('/model-suggest'):
            from .model_lineage import suggest
            handler.send(suggest(workspace,q["project_id"],**body))
        elif path.endswith('/profile-save'):
            from .delivery_profiles import publish
            handler.send(publish(workspace,q["project_id"],**body))
        elif path.endswith('/profile-apply'):
            from .delivery_profiles import apply
            handler.send(apply(workspace,q["project_id"],**body))
        elif path.endswith('/model-link'):
            from .model_lineage import register
            handler.send(register(workspace,q["project_id"],**body))
        elif path.endswith('/model-repeat'):
            from .model_delivery import repeat
            handler.send(repeat(workspace,q["project_id"],**body))
        elif path.endswith('/model-delivery'):
            from .model_delivery import check
            handler.send(check(workspace,q["project_id"],**body))
        elif path.endswith('/report-control'):
            from .report_control import record_action
            handler.send(record_action(workspace,q['project_id'],**body))
        elif path.endswith('/project-reports'):
            from .project_reports import save_report
            handler.send(save_report(workspace,q['project_id'],**body))
        elif path.endswith('/lessons'):
            handler.send(search_lessons(workspace, body['projects'], body['query']))
        elif path.endswith('/lifecycle-plans'):
            handler.send(Lifecycle(workspace, q['project_id']).create_plan(**body))
        else:
            ledger = Lifecycle(workspace, q['project_id'], q.get('plan_id', 'main'))
            if path.endswith('-handover'):
                from .lifecycle_handover import record
                handler.send(record(ledger,**body))
                return
            if path.endswith('-impact'):
                from .im_passport import review_impact
                handler.send(review_impact(ledger, **body))
                return
            if path.endswith('-decision') and not isinstance(body.get('details'), dict):
                raise ValueError("Укажите результат, состояние модели и варианты продолжения")
            action = ledger.record_decision if path.endswith('-decision') else ledger.save
            handler.send(action(**body))
        return
    if path=='/api/structure/equipment-kit':
        from .equipment_kit import EquipmentKit
        if set(body) != {'object_id','profile','sources'}:
            raise ValueError('Укажите объект, группу оборудования и три источника')
        handler.send(EquipmentKit(workspace,q['project_id']).run(**body))
        return
    service=ProjectStructure(workspace,q['project_id'])
    if path in {'/api/structure/task-create','/api/structure/task-update','/api/structure/task-conclusion'}:
        from .review_work import ReviewWork
        work=ReviewWork(workspace,q['project_id'])
        action={'task-create':work.create,'task-update':work.update,'task-conclusion':work.conclude}[path.rsplit('/',1)[1]]
        handler.send(action(**body))
    elif path.endswith('/build'):
        handler.send(service.build(body.get('doc_id'),body.get('unit_limit',5),body.get('document_limit',3),body.get('retry_failed',False),body.get('start_unit')))
    elif path.endswith('/review'):
        allowed={'cell_id','reader','observed_text','state','method','request_id','reason','expected_revision'}
        if set(body)-allowed:raise ValueError('Unknown review field')
        handler.send(service.review(**body))
    else:
        from .structure_analysis import StructureAnalysis
        if '_db' in body:raise ValueError('Unknown analysis field')
        handler.send(StructureAnalysis(workspace,q['project_id']).save(**body))
