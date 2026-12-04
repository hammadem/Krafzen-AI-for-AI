def capture_qa_screen(page, folder, name):
    """Capture an asserted local browser workflow; never a live customer page."""
    from hashlib import sha256
    from pathlib import Path
    from urllib.parse import urlsplit
    if urlsplit(page.url).hostname not in ("localhost","127.0.0.1"):
        raise RuntimeError("QA screenshots require loopback")
    if not folder:return None
    if not name.replace("-","").isalnum():raise ValueError("Invalid screenshot label")
    root=Path(folder);root.mkdir(parents=True,exist_ok=True)
    path=root/(name+".png")
    # All records belong to disposable QA accounts. Mask credential inputs
    # and signed download hyperlinks even in this isolated environment.
    page.screenshot(path=str(path),animations="disabled",timeout=15000,
                    mask=[page.locator('input[type="password"],input[type="email"],a[href*="token="],a[href*="/object/sign/"]')])
    return {"file":path.name,"sha256":sha256(path.read_bytes()).hexdigest(),"path":urlsplit(page.url).path}
