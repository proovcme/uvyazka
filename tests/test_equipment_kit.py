from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from uvyazka.core import Workspace, connection
from uvyazka.equipment_comparison import compare_equipment, extract_equipment
from uvyazka.equipment_kit import EquipmentKit
from uvyazka.ingest import scan
from uvyazka.project_registers import ProjectRegisters


def test_equipment_comparison_preserves_minimums_and_ambiguous_capacity():
    extracts = {
        'pd': extract_equipment('coolers', 'Закрытая градирня. 5 градирен — рабочие, 1 градирня — резервная.', {'page_number': 2}),
        'rd': extract_equipment('coolers', 'Спецификация оборудования\n1\nСухая градирня Q=750 кВт\nTEST-12\nшт.\n6\n'
                                          'Резервных градирен не предусмотрено.', {'page_number': 3}),
        'tz': extract_equipment('coolers', 'Установка сухих охладителей в количестве не менее 4 рабочих и 2 резервных.', {'page_number': 4}),
    }
    extracts['pd'].extend(extract_equipment('coolers', 'Закрытая градирня\nМодель: TEST-09\nХолодопроизводительность\n1,0 МВт', {'page_number': 5}))
    rows = {(item['left'],item['right'],item['field']):item for item in compare_equipment(extracts)}
    assert rows['pd','rd','type']['status'] == 'discrepancy'
    assert rows['pd','rd','mark']['status'] == 'discrepancy'
    assert rows['pd','rd','power']['status'] == 'ambiguous'
    assert rows['pd','rd','power']['left_evidence'][0]['value'] == '1000'
    assert rows['pd','rd','quantity']['status'] == 'match'
    assert rows['rd','tz','quantity']['status'] == 'match'
    assert rows['rd','tz','reserve']['status'] == 'discrepancy'
    assert rows['rd','tz','reserve']['left_evidence'][0]['value'] == 0
    assert rows['rd','tz','reserve']['right_evidence'][0]['qualifier'] == 'min'
    assert rows['rd','tz','working']['status'] == 'missing'
    assert rows['rd','tz','reserve']['left_evidence'][0]['source']['page_number'] == 3


def test_distinct_positions_do_not_become_a_single_quantity():
    chapter = 'Спецификация оборудования\n1\nЦиркуляционный насос\nTEST-12\nшт.\n1\n2\nДренажный насос\nTEST-13\nшт.\n1\n'
    pd = extract_equipment('pumps', chapter, {'page_number': 1})
    rd = extract_equipment('pumps', chapter.split('\n2\n')[0], {'page_number': 2})
    comparison = compare_equipment({'pd':pd, 'rd':rd, 'tz':[]})
    quantity = next(item for item in comparison if item['left']=='pd' and item['right']=='rd' and item['field']=='quantity')
    assert quantity['status'] == 'ambiguous'


def test_saved_kit_run_preserves_sources_and_reports_staleness():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        inputs = root/'inputs'; inputs.mkdir()
        for role in ('pd','rd','tz'):
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((50,50),f'Synthetic input {role}')
                pdf.save(inputs/(role+'.pdf'))
        workspace = Workspace(root/'state')
        workspace.create_project('project','Fixture',inputs)
        scan(workspace,'project')
        registers = ProjectRegisters(workspace,'project')
        registers.save('objects','Objects',[{'id':'object','label':'Object'}],[{'id':'plant','cells':['Plant']}])
        fields = [{'id':'file','label':'File'},{'id':'object_id','label':'Object ID'}]
        registers.save('documents','Archive',fields,[{'id':role,'cells':[role+'.pdf','plant'],'source_path':role+'.pdf'}
                                                   for role in ('pd','rd','tz')])
        kit = EquipmentKit(workspace,'project')
        view = kit.get('plant')
        selected = {doc['name'][:-4]:{key:doc[key] for key in ('doc_id','sha256')}|{'pages':[1]} for doc in view['documents']}
        result = kit.run('plant','coolers',selected)
        assert result == kit.run('plant','coolers',selected)
        assert not result['counts']['discrepancy'] and result['counts']['missing']==18
        assert kit.get('plant',result['run_id'])['latest']['sources']['rd']['stale'] is False
        from uvyazka.lifecycle import Lifecycle
        ledger = Lifecycle(workspace, 'project')
        ledger.save(title='Test', stage='RD', point='TPR', actor='Tester', reason='Synthetic',
                    request_id='kit', expected_revision=0, records=[
                        dict(id='test',kind='check',role='validation',basis='Test',title='Check',
                             object_id='plant',kit_run=result['run_id'])])
        state = ledger.read()['report']['external']['test']
        assert not state['matched'] and state['kit']['counts']['missing'] == 18
        with connection(workspace.db_path('project'),readonly=True) as db:
            assert db.execute('select count(*) from equipment_kit_runs').fetchone()[0]==1
        path=inputs/'rd.pdf'
        path.write_bytes(path.read_bytes()+b'\n% revision')
        assert kit.get('plant',result['run_id'])['latest']['sources']['rd']['stale'] is True
        assert ledger.read()['report']['external']['test']['stale']
