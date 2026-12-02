"""Real local HTTP test of private scanner with actual current ClamAV signatures.
No external scanner, credentials, paid calls or customer data.
"""
import hashlib
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import requests

def main():
    token=secrets.token_urlsafe(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    root=Path(__file__).resolve().parents[1]
    base=f"http://127.0.0.1:{port}"
    env={**os.environ,"PRIVATE_SCANNER_TOKEN":token}
    process=subprocess.Popen([sys.executable,"-m","uvicorn","server:app","--host","127.0.0.1",
        "--port",str(port),"--no-access-log"],cwd=root/"private_scanner",env=env)
    try:
        for _ in range(50):
            if process.poll() is not None:raise RuntimeError("Scanner process exited")
            try:
                if requests.get(base+"/healthz",timeout=1).status_code==200:break
            except requests.RequestException:pass
            time.sleep(.2)
        else:raise RuntimeError("Scanner startup timed out")
        assert requests.get(base+"/health",timeout=3).status_code==401
        headers={"Authorization":"Bearer "+token}
        r=requests.get(base+"/health",headers=headers,timeout=130)
        assert r.status_code==200, f"Real self-test failed: HTTP {r.status_code}"
        status=r.json()
        assert status["status"]=="verified" and status["benign"]=="clean" and status["eicar"]=="rejected"
        assert requests.get(base+"/docs",timeout=3).status_code==404
        data=b"Private scanner disposable synthetic benign input."
        assert requests.post(base+"/scan",data=data,timeout=3).status_code==401
        assert requests.post(base+"/scan",data=data,headers=headers,timeout=3).status_code==415
        h={**headers,"Content-Type":"application/octet-stream"}
        assert requests.post(base+"/scan",data=b"",headers=h,timeout=3).status_code==413
        for sample,want in [(data,"clean"),(b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*","rejected")]:
            r=requests.post(base+"/scan",data=sample,headers=h,timeout=90)
            assert r.status_code==200, f"Scanner HTTP {r.status_code}"
            result=r.json()
            assert result["verdict"]==want
            assert result["bytes"]==len(sample) and result["sha256"]==hashlib.sha256(sample).hexdigest()
        print("PASS: Real ClamAV private scanner HTTP authentication, genuine clean/EICAR detection, size and media guards, and returned byte identity.")
    finally:
        process.terminate()
        try:process.wait(timeout=15)
        except subprocess.TimeoutExpired:process.kill();process.wait()
if __name__=="__main__":main()
