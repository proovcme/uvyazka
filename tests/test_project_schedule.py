import hashlib
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from uvyazka.core import Workspace
from uvyazka.project_registers import ProjectRegisters
from uvyazka.project_schedule import import_plan, list_plans, parse_mspdi


EXAMPLE = b'''<?xml version="1.0" encoding="UTF-8"?>
<Project xmlns="http://schemas.microsoft.com/project"><Tasks>
<Task><UID>0</UID><Name>Project summary</Name></Task>
<Task><UID>10</UID><Name>Work A</Name><OutlineNumber>1</OutlineNumber><OutlineLevel>1</OutlineLevel>
<Start>2026-03-01T08:00:00</Start><Finish>2026-03-05T17:00:00</Finish><PercentComplete>0</PercentComplete></Task>
<Task><UID>40</UID><Name>Milestone B</Name><Milestone>1</Milestone><ActualFinish>2026-03-09T15:00:00</ActualFinish>
<Start>2026-03-08T17:00:00</Start><Finish>2026-03-08T17:00:00</Finish>
<PredecessorLink><PredecessorUID>10</PredecessorUID><Type>1</Type></PredecessorLink></Task>
<Task><UID>77</UID><Name>Undated work</Name></Task>
</Tasks></Project>'''


class ProjectScheduleTest(unittest.TestCase):
    def test_import_register_provenance_and_revisions(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            workspace = Workspace(root / 'state')
            workspace.create_project('test', 'Test project', source)
            registers = ProjectRegisters(workspace, 'test')
            self.assertEqual(list_plans(registers), [])
            plan = import_plan(registers, 'plan.xml', EXAMPLE, '2026-03-01T08:00:00Z')
            self.assertEqual((plan['row_count'], plan['first_day'], plan['last_day']), (3, '2026-03-01', '2026-03-08'))
            self.assertEqual(plan['sha256'], hashlib.sha256(EXAMPLE).hexdigest())
            self.assertEqual(import_plan(registers, 'duplicate.xml', EXAMPLE), plan)
            changed = import_plan(registers, 'plan.xml', EXAMPLE.replace(b'Work A', b'Work X'))
            self.assertNotEqual(changed['register_id'], plan['register_id'])
            self.assertEqual(len(list_plans(registers)), 2)
            result = registers.view(plan['register_id'])
            first, milestone, undated = result['rows']
            self.assertEqual(first['cells'][4], 0)
            self.assertIn('UID 10', first['sources'][0]['note'])
            self.assertEqual(milestone['cells'][5:9], ['10 FS', 'Веха', None, '2026-03-09T15:00:00'])
            self.assertIsNone(undated['cells'][2])

    def test_xml_schema_and_no_dtd(self):
        with self.assertRaisesRegex(ValueError, 'MSPDI'):
            parse_mspdi(b'<Spreadsheet/>', {})
        with self.assertRaisesRegex(ValueError, 'DTD'):
            parse_mspdi(('<!DOCTYPE Project>' + EXAMPLE.decode().split('?>', 1)[1]).encode('utf-16'), {})
