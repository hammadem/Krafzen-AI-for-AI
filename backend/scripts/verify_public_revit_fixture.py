"""Check published, hash-pinned RVT and IFC reference artifacts offline.

No customer imports, cloud conversion or native Revit execution. These
publisher-named candidates are not independently established matching revisions.
Only publisher license, byte identity, RVT container signature and IFC parser
evidence are asserted; no claim of native conversion or upload scanning.
"""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import ifcopenshell
import requests

REPOSITORY = "magnetar-io/revit-test-datasets"
REVISION = "fd755e18cec40ed016d06b082f420d796571fef1"
LICENSE_URL = f"https://github.com/{REPOSITORY}/blob/{REVISION}/LICENSE"
FIXTURES = (
    ("Revit/2024_Core_Interior.rvt",33718272,
     "c805df445d613b408e37337765572021265e3f5dfdc7d1fa53b22ba1600b8014"),
    ("Revit/2024_Core_Interior.ifc",20392,
     "d07c7462aee22640661faed5262cf802ce0fcbc663f312961a39be92bf857050"),
    ("IFC Exports/2024_Core_Interior_slim.ifc",1665968,
     "bfdf36ffb0bb768f3409d818403990e64d4c262c6780603be87f8077387ad86d"),
)


def fetch_fixture(name, size, digest, directory):
    source=f"https://media.githubusercontent.com/media/{REPOSITORY}/{REVISION}/{quote(name,safe='/')}"
    destination=directory/Path(name).name
    sha=hashlib.sha256()
    received=0
    with requests.get(source,stream=True,timeout=(10,60),allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError(f"Public fixture download failed: HTTP {response.status_code}")
        with destination.open("wb") as target:
            for chunk in response.iter_content(65536):
                received+=len(chunk)
                if received>size:
                    raise RuntimeError("Unexpected public fixture size")
                sha.update(chunk)
                target.write(chunk)
    if received!=size or sha.hexdigest()!=digest:
        raise RuntimeError("Public fixture failed pinned byte identity verification")
    return destination


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    result={"source_repository":REPOSITORY,"revision":REVISION,
            "license":"MIT","license_url":LICENSE_URL,
            "copyright":"Copyright (c) 2021 magnetar-io",
            "scope":"Public fixture identity and IFC parser only",
            "native_revit_executed":False,"source_relationship_verified":False,
            "scanner_import_verified":False,"fixtures":[]}
    with TemporaryDirectory(prefix="public-revit-fixture-") as tmp:
        for name,size,digest in FIXTURES:
            file=fetch_fixture(name,size,digest,Path(tmp))
            record={"path":name,"bytes":size,"sha256":digest}
            if file.suffix==".rvt":
                with file.open("rb") as stream:
                    record["compound_file_signature"]=stream.read(8)==bytes.fromhex("D0CF11E0A1B11AE1")
                assert record["compound_file_signature"]
            else:
                model=ifcopenshell.open(str(file))
                projects=model.by_type("IfcProject")
                assert projects,"Public IFC has no project"
                record.update(schema=model.schema,project_count=len(projects),
                    wall_count=len(model.by_type("IfcWall")),
                    application_metadata=[{"name":a.ApplicationFullName,"version":a.Version,
                        "identifier":a.ApplicationIdentifier} for a in model.by_type("IfcApplication")])
            result["fixtures"].append(record)
            args.output.write_text(json.dumps(result,indent=2),encoding="utf-8")
            print("PUBLIC FIXTURE PASS: "+name,flush=True)


if __name__=="__main__":
    main()
