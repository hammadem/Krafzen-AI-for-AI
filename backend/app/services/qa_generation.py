"""Credential-free synthetic workflow fixture, never a design or AI model.

Allowed only on the explicitly identified integration QA database or disposable
loopback test stack. No request-selected mode, provider network calls, inference
or payment overrides. The label is persisted in assistant text and raster.
"""
import base64
import io
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont

QA_PROJECT_REF = "nykzdyzbjbigapnmohsn"
QA_GENERATION_MODE = "synthetic_qa"
QA_NOTICE = (
    "SYNTHETIC QA ONLY - NOT AI-GENERATED. Fixed sample floor plan for "
    "testing persistence, previews and raster exports. Not based on your "
    "prompt; dimensions, scale and compliance are NOT verified."
)


def qa_generation_allowed(settings):
    if not settings.QA_SYNTHETIC_GENERATION:
        return False
    environment = settings.ENVIRONMENT.strip().lower()
    project = settings.SUPABASE_PROJECT_ID
    try:
        url = urlsplit(settings.SUPABASE_URL)
        if url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
            return False
        if environment == "test" and project == "local-ci":
            return url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1") and url.port is not None
        return (
            environment in ("staging", "test")
            and project == QA_PROJECT_REF
            and url.scheme == "https"
            and url.hostname == QA_PROJECT_REF + ".supabase.co"
            and url.port in (None, 443)
        )
    except (ValueError, AttributeError, TypeError):
        return False


def synthetic_floor_plan():
    """Produce deterministic high-contrast PNG with a visible QA watermark."""
    image = Image.new("RGB", (1000, 760), "white")
    draw = ImageDraw.Draw(image)
    try:
        title = ImageFont.truetype("DejaVuSans-Bold.ttf", 32)
        label = ImageFont.truetype("DejaVuSans.ttf", 20)
    except OSError:
        title = ImageFont.load_default(size=28)
        label = ImageFont.load_default(size=18)
    draw.text((45, 26), "SYNTHETIC QA ONLY - NOT FOR CONSTRUCTION", font=title, fill="black")
    draw.text((45, 70), "Fixed floor-plan fixture | No verified dimensions or scale", font=label, fill="black")
    draw.rectangle((100, 145, 900, 620), outline="black", width=12)
    draw.line((490, 151, 490, 400), fill="black", width=10)
    draw.line((490, 465, 490, 614), fill="black", width=10)
    draw.line((106, 405, 320, 405), fill="black", width=10)
    draw.line((390, 405, 490, 405), fill="black", width=10)
    draw.line((495, 355, 650, 355), fill="black", width=10)
    draw.line((720, 355, 894, 355), fill="black", width=10)
    draw.rectangle((155, 205, 330, 350), outline="black", width=5)
    draw.rectangle((560, 190, 830, 255), outline="black", width=5)
    draw.rectangle((560, 435, 830, 555), outline="black", width=5)
    draw.arc((320, 335, 460, 475), 180, 270, fill="black", width=4)
    draw.arc((490, 395, 630, 535), 90, 180, fill="black", width=4)
    for at, text in [((155, 163), "ROOM A"), ((550, 278), "ROOM B"), ((150, 475), "ROOM C"), ((560, 380), "ROOM D")]:
        draw.text(at, text, font=label, fill="black")
    draw.text((45, 655), "QA FIXTURE | NOT AI-GENERATED | NO ENGINEERING APPROVAL", font=label, fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
