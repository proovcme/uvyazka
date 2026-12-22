"""Loopback adapter, protected by dashboard Host/Origin/token checks on writes."""
import json
from .project_structure import ProjectStructure


def serve_get(handler,workspace,token,path,q):
    if not path.startswith('/api/structure/'):return False
    if path=='/api/structure/config':handler.send({'write_token':token});return True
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
    if path not in {'/api/structure/build','/api/structure/review','/api/structure/analysis','/api/structure/task-create','/api/structure/task-update','/api/structure/task-conclusion','/api/structure/equipment-kit'}:raise ValueError('Unknown structure action')
    if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type','').split(';')[0]!='application/json':
        raise ValueError('JSON with Content-Length required')
    length=int(handler.headers.get('Content-Length',0))
    if not 2<=length<=160*1024:raise ValueError('Request exceeds 160 KiB')
    handler.connection.settimeout(60);raw=handler.rfile.read(length)
    if len(raw)!=length:raise ValueError('Incomplete request')
    def reject(value):raise ValueError('Nonfinite JSON value: '+value)
    body=json.loads(raw,parse_constant=reject)
    if not isinstance(body,dict):raise ValueError('JSON object required')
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
