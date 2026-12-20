import hashlib
import json

from uvyazka.core import Workspace
from uvyazka.project_library import library, pinned_pdf, mirror_pdf
from uvyazka.project_registers import ProjectRegisters


def test_project_library(tmp_path):
    base = tmp_path / "source"
    mirror = tmp_path / "mirror"
    original = tmp_path / "archive"
    for folder in (base, mirror, original):
        folder.mkdir()
    workspace = Workspace(tmp_path / "memory")
    workspace.create_project("p", "Plant", base)
    workspace.link_source_folder("p", "issued", str(original))
    config = workspace.db_path("p").with_name("document-mirrors.json")
    config.write_text(json.dumps({"issued": str(mirror)}), encoding="utf-8")
    data = b"%PDF-1.6 test fixture"
    digest = hashlib.sha256(data).hexdigest()
    (mirror / "sheet.pdf").write_bytes(data)
    registers = ProjectRegisters(workspace, "p")
    fields = [dict(id=k,label=k) for k in ("file","object_id","design_stage","section")]
    registers.save("objects","Objects",[dict(id="object",label="Name")],
                   [dict(id=k,cells=[k]) for k in ("a","b","c")])
    path = "issued/sheet.pdf"
    registers.save("documents","Archive",fields,[
        dict(id="sheet",cells=["sheet.pdf","a","РД","АР"],source_path=path,
             sources=[dict(path=path,page=2),dict(path=path,sha256=digest)]),
        dict(id="other",cells=["other.pdf","b",None,None],source_path="issued/other.pdf"),
        dict(id="m",cells=["model.ifc","a","РД","КР"],source_path="issued/model.ifc"),
        dict(id="conflict",cells=["old.pdf","a","ПД","АР"],source_path="issued/old.pdf",
             sources=[dict(path="issued/old.pdf",sha256=x) for x in (digest,"a"*64)]),
    ])
    registers.save("bim-models","Models",fields,[
        dict(id="m1",cells=["model.ifc","a","РД","КР"],source_path="issued/model.ifc"),
        dict(id="m2",cells=["second.ifc","a","РД","КР"],source_path="issued/second.ifc")])
    registers.replace_links("bim-models","objects",[dict(left_row=k,right_row="a",basis="Model") for k in ("m1","m2")])
    files = {f["name"]: f for f in library(workspace,"p","a")["items"]}
    assert len(files)==4 and "other.pdf" not in files
    assert files["sheet.pdf"]["pdf"]=="mirror" and files["sheet.pdf"]["source_page"]==2
    assert files["old.pdf"]["index_status"]=="source_changed" and "pdf" not in files["old.pdf"]
    assert files["model.ifc"]["model_id"]=="m1" and files["second.ifc"]["model_id"]=="m2"
    assert library(workspace,"p","c")["items"]==[]
    assert pinned_pdf(workspace,"p","documents","sheet",digest)==data
    assert pinned_pdf(workspace,"p","documents","sheet","0"*64) is None
    assert pinned_pdf(workspace,"p","documents","other",digest) is None
    assert mirror_pdf(workspace,"p",dict(relative_path=path,sha256=digest))==data
    (tmp_path / "outside.pdf").write_bytes(data)
    assert mirror_pdf(workspace,"p",dict(relative_path="issued/../outside.pdf",sha256=digest)) is None
    (mirror / "sheet.pdf").write_bytes(b"other version")
    assert pinned_pdf(workspace,"p","documents","sheet",digest) is None
    assert mirror_pdf(workspace,"p",dict(relative_path=path,sha256=digest)) is None
