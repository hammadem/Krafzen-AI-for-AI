"""Licensed, hash-pinned IFC benchmark sources. No customer data.
The holdout source groups are fixed before any training scores are observed.
"""
from pathlib import Path
from hashlib import sha256
from urllib.parse import quote
import requests

REPO="buildingsmart-community/Community-Sample-Test-Files"
REV="31eb1dd0a0406fb9ebf0ebd823b48e1ec95afc08"
PREFIX="IFC 2.3.0.1 (IFC 2x3)/"
SOURCES=[
 {"group":"duplex","path":PREFIX+"Duplex Apartment/Duplex_A_20110907.ifc","size":2380763,"sha256":"b347a2c8aa8fff6db896a4417a9c50c22ac0ccd7c5cfc22b99b8d29336c606ed","attribution":'BSI (2020) "Duplex Apartment Test Files," buildingSMART International',"license":"CC BY 4.0","license_path":PREFIX+"Duplex Apartment/README.md","repo":REPO,"revision":REV},
 {"group":"esplanades","path":PREFIX+"Esplanades/1807_EP_AR_v18.ifc","size":12109172,"sha256":"b97db10a2cb679a6543ccf4e34cfa8e77753f14e67f51b403e6cd9a819e3748f","attribution":"(c) Esplan http://www.esplan.ee/en","license":"CC BY 4.0","license_path":PREFIX+"Esplanades/readme.md","repo":REPO,"revision":REV},
 {"group":"clinic","path":PREFIX+"Medical-Dental Clinic/Clinic_Architectural.ifc","size":13003205,"sha256":"2ac970ce065ecac4e0c9e5f453a257169e90d0067f419b7e33533a64ef837880","attribution":'BSI (2020) "Medical-Dental Test Files," buildingSMART International',"license":"CC BY 4.0","license_path":PREFIX+"Medical-Dental Clinic/README.md","repo":REPO,"revision":REV},
 {"group":"revit","path":"IFC Exports/2024_Core_Interior_slim.ifc","size":1665968,"sha256":"bfdf36ffb0bb768f3409d818403990e64d4c262c6780603be87f8077387ad86d","attribution":"Copyright (c) 2021 magnetar-io","license":"MIT","license_path":"LICENSE","repo":"magnetar-io/revit-test-datasets","revision":"fd755e18cec40ed016d06b082f420d796571fef1"},
]
def fetch(source,folder):
    destination=Path(folder)/(source["group"]+".ifc")
    if destination.exists():
        raw=destination.read_bytes()
        if len(raw)==source["size"] and sha256(raw).hexdigest()==source["sha256"]:return destination
        destination.unlink()
    url="https://media.githubusercontent.com/media/"+source["repo"]+"/"+source["revision"]+"/"+quote(source["path"],safe="/")
    h=sha256();n=0
    with requests.get(url,stream=True,timeout=(20,120),allow_redirects=False) as r:
        r.raise_for_status()
        with destination.open("wb") as out:
            for chunk in r.iter_content(65536):
                n+=len(chunk)
                if n>source["size"]:raise ValueError("Unexpected source size")
                h.update(chunk);out.write(chunk)
    if n!=source["size"] or h.hexdigest()!=source["sha256"]:raise ValueError("Source identity mismatch")
    return destination

def manifest(source):
    return {**source,"url":"https://github.com/"+source["repo"]+"/blob/"+source["revision"]+"/"+quote(source["path"],safe="/"),
      "license_url":"https://github.com/"+source["repo"]+"/blob/"+source["revision"]+"/"+quote(source["license_path"],safe="/")}
