from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uvyazka.core import Workspace
from uvyazka.file_classification import ClassificationConflict, FileClassification
from uvyazka.project_registers import ProjectRegisters


class RegisterTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        root = Path(area.name)
        files = root / "files"
        files.mkdir()
        workspace = Workspace(root / "state")
        workspace.create_project("test", "Synthetic", files)
        self.registers = ProjectRegisters(workspace, "test")
        self.fields = [{"id": key, "label": title} for key, title in (
            ("object", "Объект"), ("stage", "Этап"), ("note", "Примечание"),
        )]
        self.rows = [
            {"id": "B10", "cells": ["Здание 10", "II", "=literal"], "sources": [
                {"path": "letters.xlsx", "sheet": "Вх.", "row": 8, "sha256": "a" * 64}]},
            {"id": "B2", "cells": ["Здание 2", "I", "Протокол"]},
            {"id": "B3", "cells": ["здание 2", "II", "Письмо"]},
        ]
        self.registers.save("catalog", "Реестр", self.fields, self.rows, ["stage"])

    def test_global_lookup(self):
        from uvyazka.lookup import Lookup
        for query in ("проткол", "проткоол", "протоколы", "протокол здание"):
            result = self.registers.search(query)
            self.assertEqual([x["row_id"] for x in result["items"]], ["B2"])
        self.assertEqual(Lookup("елки").rank("Ёлки"), 0)
        self.assertIsNone(Lookup("АБ-153").rank("АБ-135"))
        self.assertEqual(self.registers.view("catalog", query="проткол")["total"], 1)
        self.assertEqual(self.registers.search("здание", 3)["items"], [])

    def test_group_order_search_and_optimistic_revision(self):
        result = self.registers.view("catalog", ["object", "stage"], offset=1, limit=1)
        self.assertEqual(result["rows"][0]["id"], "B3")
        self.assertEqual(result["rows"][0]["group_counts"], [2, 1])
        self.assertEqual(result["next_offset"], 2)
        selection = self.registers.view("catalog", [], query="протокол", filters={"object": "здание 2"})
        self.assertEqual(selection["total"], 1)
        self.assertEqual(selection["rows"][0]["id"], "B2")
        with self.assertRaises(ValueError):
            self.registers.save("catalog", "Реестр", self.fields, [], [])
        self.assertEqual(self.registers.list()["registers"][0]["row_count"], 3)

    def test_excel_uses_selected_columns_and_preserves_sources_as_literal_values(self):
        try:
            from openpyxl import load_workbook
        except ImportError:
            self.skipTest("openpyxl unavailable")
        _, payload = self.registers.xlsx("catalog", ["object"], filters={"stage": "II"}, visible=["note", "object"])
        book = load_workbook(BytesIO(payload))
        self.addCleanup(book.close)
        table = book["Реестр"]
        rows = list(table.values)
        self.assertEqual(rows[0], ("Примечание", "Объект", "Код строки"))
        self.assertEqual(rows[1:], [("Письмо", "здание 2", "B3"), ("=literal", "Здание 10", "B10")])
        self.assertEqual(table["A3"].data_type, "s")
        self.assertEqual(book["Источники"]["A2"].value, "B10")
        self.assertEqual(book["Источники"]["B2"].value, "letters.xlsx")
        self.assertEqual(table.auto_filter.ref, "A1:C3")
        _, plain = self.registers.xlsx("catalog", [], visible=["object"], include_sources=False)
        second = load_workbook(BytesIO(plain))
        self.addCleanup(second.close)
        self.assertEqual(second.sheetnames, ["Реестр", "Отбор"])

    def test_links_resolve_by_row_id_in_both_directions(self):
        self.registers.save("people", "Команда", [{"id":"name","label":"ФИО"}],
                            [{"id":"person-1","cells":["Петров Пётр"]}])
        links = [{"left_row":"person-1","right_row":"B2","basis":"Проверено по контакт-листу"}]
        self.assertEqual(self.registers.replace_links("people","catalog",links)["linked"],1)
        self.assertEqual(self.registers.record("catalog","B2")["related"][0]["row_id"],"person-1")
        self.assertEqual(self.registers.record("people","person-1")["related"][0]["row_id"],"B2")
        with self.assertRaises(ValueError):
            self.registers.replace_links("people","catalog",[{**links[0],"right_row":"missing"}])
        self.assertEqual(len(self.registers.record("people","person-1")["related"]),1)

    def test_file_classification_updates_catalog_review_and_links_atomically(self):
        source = {"path": "scan.pdf", "page": 2, "sha256": "a" * 64}
        keys = ["file","stage","object","object_id","discipline","document_kind","scope_basis"]
        fields = [{"id": key, "label": key} for key in keys]
        self.registers.save("documents", "Архив", fields, [
            {"id": "D1", "cells": ["scan.pdf", "I", "Архивное название", None, None, "Письмо", "По папке"],
             "sources": [source]},
        ])
        self.registers.save("archive-review", "Разбор", fields + [
            {"id": key, "label": key} for key in ("file_id", "review", "basis")
        ], [{"id": "R1", "cells": ["scan.pdf", "I", "Архивное название", None, None, "Письмо", None,
                                  "D1", "Проверить", "По заголовку"], "sources": [source]}])
        self.registers.save("objects", "Объекты", self.fields[:2], [
            {"id": "A", "cells": ["Блок А", "II"]}, {"id": "B", "cells": ["Блок Б", "II"]},
        ])
        classifier = FileClassification(self.registers.workspace, self.registers.project_id)
        first = classifier.read("archive-review", "R1")
        self.assertEqual(first["file"]["object_ids"], [])
        self.assertEqual(first["options"]["document_kind"], ["Письмо"])
        classifier.update("documents", "D1", first["revision"], {"document_kind": "ППР"}, "Класс указан на титуле")
        document = self.registers.record("documents", "D1")
        self.assertEqual(document["row"]["cells"][2:7], ["Архивное название", None, None, "ППР", "По папке"])
        self.assertEqual(document["row"]["sources"], [source])
        with self.assertRaises(ClassificationConflict):
            classifier.update("archive-review", "R1", first["revision"], {"stage": "II"}, "Старая карточка")
        second = classifier.read("archive-review", "R1")
        with self.assertRaisesRegex(ValueError, "отсутствует"):
            classifier.update("archive-review", "R1", second["revision"],
                              {"stage": "II", "object_ids": ["unknown"]}, "Объект не существует")
        self.assertEqual(classifier.read("documents", "D1")["file"]["stage"], "I")
        classifier.update("archive-review", "R1", second["revision"],
                          {"stage": "II", "discipline": "РД", "object_ids": ["B", "A"]}, "Оба блока на титуле")
        document = self.registers.record("documents", "D1")
        review = self.registers.record("archive-review", "R1")
        self.assertEqual(document["row"]["cells"][1:6], ["II", "Блок А / Блок Б", None, "РД", "ППР"])
        self.assertEqual(review["row"]["cells"][1:6], document["row"]["cells"][1:6])
        self.assertEqual(review["row"]["cells"][-2:], ["Уточнено вручную", "Оба блока на титуле"])
        self.assertEqual(review["row"]["sources"], [source])
        self.assertEqual({row["row_id"] for row in document["related"]}, {"A", "B"})
        self.assertEqual(self.registers.record("objects", "A")["related"][0]["name"], "scan.pdf")
        final = classifier.read("documents", "D1")
        self.assertEqual(final["history"][0]["before"]["object"], "Архивное название")
        self.assertEqual(final["history"][0]["after"]["object_ids"], ["A", "B"])
        classifier.update("documents", "D1", final["revision"], {"stage": None, "object_ids": []}, "Снята привязка")
        document = self.registers.record("documents", "D1")
        self.assertEqual(document["row"]["cells"][1:4], [None, None, None])
        self.assertEqual(document["related"], [])


if __name__ == "__main__":
    unittest.main()
