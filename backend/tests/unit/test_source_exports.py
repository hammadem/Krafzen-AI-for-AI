from io import StringIO,BytesIO
from zipfile import ZipFile
from hashlib import sha256
import csv,json
import ezdxf
import pytest
from app.services.source_export_service import inspect_source,build_source_artifact
def test_source_exports_roundtrip():
    doc=ezdxf.new("R2010");doc.units=4;doc.layers.new("=unsafe")
    doc.modelspace().add_line((0,0),(1000,0),dxfattribs={"layer":"=unsafe"})
    stream=StringIO();doc.write(stream);raw=stream.getvalue().encode()
    info=inspect_source(raw,"dxf");assert info["insunits"]==4
    def make(fmt):return build_source_artifact(raw,"dxf",fmt,project_id="p",file_id="f",version=3,inspection=info)[0]
    assert make("dxf")==raw
    row=list(csv.DictReader(StringIO(make("csv").decode())))[0]
    assert row["layer_or_quantity"]=="'=unsafe" and row["value"]=="1"
    assert json.loads(make("json"))["source_version"]==3
    with ZipFile(BytesIO(make("zip"))) as z:
        assert z.testzip() is None and z.read("source.dxf")==raw
        assert json.loads(z.read("manifest.json"))["source_sha256"]==sha256(raw).hexdigest()
    with pytest.raises(ValueError):make("revit_package")
def test_real_ifc_source_exchange(tmp_path):
    from tests.unit.test_ifc_native_coordination import create_real_solid
    path=tmp_path/"source.ifc";create_real_solid(path)
    raw=path.read_bytes();info=inspect_source(raw,"ifc")
    assert info["entity_counts"]["IfcWall"]==1
    content,meta=build_source_artifact(raw,"ifc","ifc",project_id="p",file_id="f",version=1,inspection=info)
    assert content==raw and not meta["native_rvt_generated"]
    content,_=build_source_artifact(raw,"ifc","revit_package",project_id="p",file_id="f",version=1,inspection=info)
    with ZipFile(BytesIO(content)) as z:
        assert z.read("source.ifc")==raw and "README.txt" in z.namelist()
    with pytest.raises(ValueError):inspect_source(b"fake","ifc")
