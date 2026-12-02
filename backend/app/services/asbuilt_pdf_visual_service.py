"""Bounded page-index visual PDF comparison. Render in a separate process.
No dimensions, semantic entities, registration or physical site claims.
"""
from hashlib import sha256
from math import isfinite
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 25
MAX_EDGE = 1600

def compare_pdf_bytes(original: bytes, revised: bytes) -> dict:
    for raw in (original, revised):
        if not isinstance(raw, bytes) or not raw.startswith(b"%PDF-") or len(raw) > MAX_BYTES:
            raise ValueError("Expected two valid PDF files, each at most 25 MB")
    with tempfile.TemporaryDirectory(prefix="krafzen-pdf-diff-") as tmp:
        a, b = Path(tmp)/"a.pdf", Path(tmp)/"b.pdf"
        a.write_bytes(original)
        b.write_bytes(revised)
        # Never pass payment, storage or AI credentials into a native parser.
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "LD_LIBRARY_PATH", "LANG", "LC_ALL") if key in os.environ}
        try:
            proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(a), str(b)],
                                  capture_output=True, timeout=35, env=env, cwd=tmp, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("PDF comparison exceeded processing budget") from exc
        if proc.returncode != 0 or len(proc.stdout) > 100000:
            raise ValueError("PDF cannot be compared safely within the supported page and memory limits")
        try:
            result = json.loads(proc.stdout)
        except (ValueError, UnicodeError) as exc:
            raise ValueError("PDF renderer returned invalid evidence") from exc
    return {**result, "source_hash_sha256": sha256(original).hexdigest(),
            "revised_hash_sha256": sha256(revised).hexdigest()}

def _render(doc, index):
    page = doc[index]
    try:
        w, h = page.get_size()
        if not all(isfinite(x) and 1 <= x <= 20000 for x in (w, h)):
            raise ValueError("Unsupported page dimensions")
        scale = min(2.0, MAX_EDGE / max(w, h))
        bitmap = page.render(scale=scale, may_draw_forms=False)
        try:
            return bitmap.to_pil().convert("RGB").copy(), [round(w, 4), round(h, 4)]
        finally:
            bitmap.close()
    finally:
        page.close()

def _compare(a, b):
    import pypdfium2 as pdfium
    from PIL import ImageChops
    from contextlib import ExitStack
    with ExitStack() as stack:
        old = stack.enter_context(pdfium.PdfDocument(a))
        new = stack.enter_context(pdfium.PdfDocument(b))
        if not 1 <= len(old) <= MAX_PAGES or not 1 <= len(new) <= MAX_PAGES:
            raise ValueError("Only 1 to 25 pages per PDF are supported")
        pages = []
        for index in range(max(len(old), len(new))):
            row = {"page": index+1}
            if index >= len(old):
                row["status"] = "added_page"
            elif index >= len(new):
                row["status"] = "removed_page"
            else:
                im_a, size_a = _render(old, index)
                im_b, size_b = _render(new, index)
                row.update(original_size_points=size_a, revised_size_points=size_b)
                if size_a != size_b or im_a.size != im_b.size:
                    row["status"] = "page_size_changed"
                else:
                    r,g,b = ImageChops.difference(im_a, im_b).split()
                    mask = ImageChops.lighter(ImageChops.lighter(r,g),b)
                    changed = im_a.width*im_a.height - mask.histogram()[0]
                    box = mask.getbbox()
                    row.update(status="changed" if changed else "unchanged",
                               rendered_size=list(im_a.size), changed_pixels=changed,
                               changed_fraction=changed/(im_a.width*im_a.height),
                               difference_bbox_pixels=list(box) if box else None)
            pages.append(row)
        return {"method":"pdf_page_visual_diff_v1", "pages":pages,
                "original_page_count":len(old), "revised_page_count":len(new),
                "unchanged_count":sum(p["status"]=="unchanged" for p in pages),
                "added_count":sum(p["status"]=="added_page" for p in pages),
                "removed_count":sum(p["status"]=="removed_page" for p in pages),
                "changed_count":sum(p["status"] in ("changed","page_size_changed") for p in pages),
                "comparison_complete":False, "requires_professional_review":True,
                "limitations":"Page-index raster comparison only, at up to 1600 pixels per edge. No automatic page matching, registration, semantic entity extraction, scale verification, interactive form evaluation or physical construction confirmation. Small or hidden changes may be missed; rendering differences are not engineering deviations."}

if __name__ == "__main__":
    if os.name == "posix":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        resource.setrlimit(resource.RLIMIT_AS, (1024*1024*1024, 1024*1024*1024))
    print(json.dumps(_compare(sys.argv[1], sys.argv[2]), allow_nan=False))
