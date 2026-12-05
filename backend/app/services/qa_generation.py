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
    "prompt; dimensions, scale and compliance are NOT verified. Layered DXF uses declared synthetic test geometry."
)


def qa_generation_allowed(settings):
    return bool(settings.QA_SYNTHETIC_GENERATION and qa_database_allowed(settings))


def qa_database_allowed(settings):
    """Exact isolated QA project or disposable loopback test database."""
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
    for a, b in [((200,145),(350,145)),((710,620),(850,620))]:
        draw.line((a,b), fill="gray", width=6)
        draw.line(((a[0],a[1]+5),(b[0],b[1]+5)), fill="black", width=2)
    draw.rectangle((350,490,450,590), outline="black", width=3)
    for y in range(500,590,10):
        draw.line((350,y,450,y),fill="black",width=2)
    for x,y in [(125,170),(865,170),(125,585),(865,585)]:
        draw.rectangle((x,y,x+15,y+15),fill="black")
    draw.rectangle((520,490,550,550),outline="black",width=2)
    for y in range(495,545,8):
        draw.line((520,y,550,min(y+10,550)),fill="black",width=1)
    draw.line((75,120,75,645),fill="gray",width=1)
    draw.line((75,645,925,645),fill="gray",width=1)
    draw.text((425,625),"8.00 m (fixture)",font=label,fill="black")
    draw.text((100,110),"4.75 m (fixture depth)",font=label,fill="black")
    draw.text((45, 655), "QA FIXTURE | NOT AI-GENERATED | NO ENGINEERING APPROVAL", font=label, fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


# Native vector geometry uses the same fixed canvas coordinate system as the
# preview. One hundred fixture pixels represent one declared test metre.
# No measurement is inferred from an AI image.
QA_LAYERS = {
    "A-WALL": 7, "A-DOOR": 2, "A-GLAZ": 4, "A-FURN": 3,
    "A-DIMS": 6, "A-TEXT": 7, "A-STRS": 30, "A-COLS": 1,
    "A-HATCH": 8, "A-GRID": 5, "QA-NOTICE": 1,
}


def write_layered_fixture(path):
    import ezdxf
    from ezdxf import units

    doc = ezdxf.new("R2013", setup=True)
    doc.units = units.M
    for name, color in QA_LAYERS.items():
        doc.layers.new(name, dxfattribs={"color": color})
    m = doc.modelspace()

    def xy(p):
        return ((p[0] - 100) / 100, (620 - p[1]) / 100)

    def line(a, b, layer):
        m.add_line(xy(a), xy(b), dxfattribs={"layer": layer})

    def rect(a, b, layer):
        x, y = a
        u, v = b
        m.add_lwpolyline([xy(p) for p in [(x,y),(u,y),(u,v),(x,v)]],
                        close=True, dxfattribs={"layer": layer})

    def label(p, value, layer="A-TEXT", height=.18):
        m.add_text(value, dxfattribs={"layer": layer, "height": height,
                                     "insert": xy(p)})

    rect((100,145),(900,620),"A-WALL")
    rect((112,157),(888,608),"A-WALL")
    for a,b in [((490,151),(490,400)),((490,465),(490,614)),
                ((106,405),(320,405)),((390,405),(490,405)),
                ((495,355),(650,355)),((720,355),(894,355))]:
        line(a,b,"A-WALL")
    for center, radius, start, end in [((320,405),.70,0,90),
                                        ((490,465),.65,0,90)]:
        m.add_arc(xy(center),radius,start,end,dxfattribs={"layer":"A-DOOR"})
        x,y=center
        line((x,y),(x,y-100*radius),"A-DOOR")
    for a,b in [((200,145),(350,145)),((710,620),(850,620))]:
        line(a,b,"A-GLAZ")
        line((a[0],a[1]+5),(b[0],b[1]+5),"A-GLAZ")
    for a,b in [((155,205),(330,350)),((560,190),(830,255)),
                ((560,435),(830,555))]:
        rect(a,b,"A-FURN")
    for p,t in [((155,163),"ROOM A"),((550,278),"ROOM B"),
                ((150,475),"ROOM C"),((560,380),"ROOM D")]:
        label(p,t)
    rect((350,490),(450,590),"A-STRS")
    for y in range(500,590,10):
        line((350,y),(450,y),"A-STRS")
    for x,y in [(125,170),(865,170),(125,585),(865,585)]:
        rect((x,y),(x+15,y+15),"A-COLS")
    hatch=m.add_hatch(dxfattribs={"layer":"A-HATCH"})
    hatch.set_pattern_fill("ANSI31",scale=.05)
    hatch.paths.add_polyline_path([xy(p) for p in [(520,490),(550,490),(550,550),(520,550)]],is_closed=True)
    line((75,120),(75,645),"A-GRID")
    line((75,645),(925,645),"A-GRID")
    for p1,p2,base,angle in [((0,0),(8,0),(0,-.45),0),
                               ((0,0),(0,4.75),(-.45,0),90)]:
        dim=m.add_linear_dim(base=base,p1=p1,p2=p2,angle=angle,
                             dxfattribs={"layer":"A-DIMS"},
                             override={"dimtxt":.15,"dimasz":.12,"dimdec":2})
        dim.render()
    label((100,80),"SYNTHETIC QA ONLY - NOT FOR CONSTRUCTION","QA-NOTICE",.25)
    label((100,700),"FIXTURE GEOMETRY ONLY - NO ENGINEERING APPROVAL","QA-NOTICE",.2)
    doc.saveas(path)
