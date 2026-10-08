"""Builds docs/Suraksha_Setu_Summary.pdf: a 2-page summary to share.

    pip install reportlab
    python docs/build_summary.py
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).resolve().parent
OUT = str(HERE / "Suraksha_Setu_Summary.pdf")
SHOT = str(HERE / "img" / "dashboard_map.jpg")

pdfmetrics.registerFont(TTFont("UI", r"C:\Windows\Fonts\segoeui.ttf"))
pdfmetrics.registerFont(TTFont("UI-Bold", r"C:\Windows\Fonts\segoeuib.ttf"))
registerFontFamily("UI", normal="UI", bold="UI-Bold", italic="UI", boldItalic="UI-Bold")

INK, MUTED = colors.HexColor("#1d2433"), colors.HexColor("#5d6575")
ACCENT, RED = colors.HexColor("#1e5bb8"), colors.HexColor("#c62835")
LIGHT, LINE = colors.HexColor("#eef2f8"), colors.HexColor("#d5dae3")

body = ParagraphStyle("body", fontName="UI", fontSize=9.3, leading=12.8, textColor=INK, spaceAfter=4)
small = ParagraphStyle("small", fontName="UI", fontSize=7.8, leading=10, textColor=MUTED)
h2 = ParagraphStyle("h2", fontName="UI-Bold", fontSize=11.5, leading=14, textColor=ACCENT, spaceBefore=7, spaceAfter=3)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=11, bulletIndent=1, spaceAfter=1.5)
cell = ParagraphStyle("cell", fontName="UI", fontSize=8.4, leading=11, textColor=INK)
cellh = ParagraphStyle("cellh", fontName="UI-Bold", fontSize=8.6, leading=11, textColor=colors.white)

story = []
P = lambda t, s=body: story.append(Paragraph(t, s))  # noqa: E731
H = lambda t: story.append(Paragraph(t, h2))  # noqa: E731


def B(items):
    for t in items:
        story.append(Paragraph(t, bullet, bulletText="•"))


def table(rows, widths, head=True):
    data = [[Paragraph(c, cellh if head and i == 0 else cell) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * mm for w in widths])
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), ACCENT))
    t.setStyle(TableStyle(st))
    story.append(t)
    story.append(Spacer(1, 4))


# ---------------------------------------------------------------- page 1
story.append(Paragraph("SURAKSHA SETU", ParagraphStyle("t", fontName="UI-Bold", fontSize=24, leading=28,
                                                        textColor=ACCENT, alignment=TA_CENTER)))
story.append(Paragraph("An integrated cyclone &amp; flood disaster management system: from official warning to rescue",
                       ParagraphStyle("t2", fontName="UI", fontSize=11.5, leading=15, textColor=INK, alignment=TA_CENTER)))
story.append(Paragraph("Seva First Innovation Challenge 2026 (South Zone) · Level 2 Polytechnic · Track A Product/Technology · "
                       "Theme 05 Surakshit Bharat", ParagraphStyle("t3", parent=small, alignment=TA_CENTER, spaceBefore=3,
                                                                   spaceAfter=6)))

H("The problem")
P("Cyclone forecasts in India are already good: IMD warns days ahead. What fails is <b>what happens after the "
  "warning</b>. In Chennai during Cyclone Michaung (December 2023), low-lying areas like Velachery and Pallikaranai "
  "flooded and many people were stranded in their homes. During such events:")
B(["People don't know which shelter to go to; some shelters overflow while others stay empty, and families get separated.",
   "Roads flood or get blocked while people are evacuating.",
   "Mobile towers and power fail, phones go silent, and nobody can tell who is in danger and who just has no network.",
   "There is no live count of who has reached safety and who is still missing."])

H("What I'm building")
P("<b>Suraksha Setu</b> (\"safety bridge\") is one system that works <b>alongside existing government "
  "infrastructure</b>. It doesn't try to out-predict IMD. It takes official forecasts and turns them into "
  "<b>action</b>: where each family should go, which roads are safe, who is stranded, and whether everyone is "
  "accounted for. It is built to <b>keep working when the network doesn't</b>.")

two = Table([[
    [Paragraph("<b>Before the disaster</b>", body),
     Paragraph("• One dashboard for the cyclone track, rain, wind, pressure and river levels.", bullet),
     Paragraph("• An explainable severity score for every area, e.g. \"very heavy rain: 161 mm in 24 h; Adyar river at "
               "4× normal, 5 km away\".", bullet),
     Paragraph("• When a warning is issued, citizens' phones download an offline pack: shelters, map, safe route, "
               "emergency contacts.", bullet)],
    [Paragraph("<b>During the disaster</b>", body),
     Paragraph("• Officials declare an emergency zone; only then do phones in it share location.", bullet),
     Paragraph("• Every family is assigned a nearby shelter, kept together, without overfilling any shelter.", bullet),
     Paragraph("• Safe routes avoid flooded or blocked roads.", bullet),
     Paragraph("• Phones that stay in danger or go silent become ranked rescue tasks for teams.", bullet),
     Paragraph("• A live count of who is in a shelter, safe, in danger or missing, by area.", bullet)],
]], colWidths=[85 * mm, 85 * mm])
two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
                         ("LINEAFTER", (0, 0), (0, 0), 0.6, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 7),
                         ("RIGHTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5),
                         ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
story.append(two)
story.append(Spacer(1, 4))

H("The four parts")
table([["Part", "Who uses it", "What it does"],
       ["<b>Command dashboard</b> (web)", "Officials, rescue teams",
        "Live map of the cyclone, severity, flood zones, shelters and their occupancy, blocked roads and people; mark "
        "roads, add or close shelters, declare the emergency; rescue queue (assign teams, track status); \"who is safe?\" by area."],
       ["<b>Citizen app</b> (Android)", "Citizens",
        "<b>Normal mode:</b> alerts, preparation tips, family code, emergency contacts. <b>Emergency mode</b> (little or no "
        "network): assigned shelter + offline route, big I'm Safe / Need Help buttons, one-tap 112/108/101/1070/1077, "
        "\"Have you reached the shelter?\" Could be preloaded on phones."],
       ["<b>SMS layer</b>", "Feature phones, phones with no data",
        "A normal Android phone acts as gateway. Anyone can text SAFE, HELP &lt;message&gt;, SHELTER &lt;pincode&gt; or "
        "STATUS. The app sends its location by SMS when mobile data is down."],
       ["<b>Field sensors</b>", "Installed on flood-prone roads",
        "ESP32 + waterproof ultrasonic sensor + LoRa radio (needs no mobile network). Water above 30 cm marks the road "
        "flooded automatically and routes avoid it."]],
      [34, 33, 103])

# ---------------------------------------------------------------- page 2
story.append(PageBreak())
H("What makes it different")
B(["<b>Built for network failure.</b> When thousands of phones go silent together, a simple system floods rescuers with "
   "false alarms. Suraksha Setu recognises area-wide silence as a likely tower or power outage, weighs each person by "
   "the danger at their last known location, and falls back to SMS and LoRa.",
   "<b>Explainable rescue alerts.</b> Every person gets a 0 to 100 risk score built from clear signals (SOS pressed, inside "
   "a flood zone, silent for hours, battery nearly dead, stuck in a danger zone). Nearby people are merged into one "
   "task per boat team (within 300 m), and each task says why, e.g. \"SOS pressed; silent up to 3 h ×4\".",
   "<b>Fair, stable shelter allocation.</b> Families are never split, shelters are never overfilled, people in the most "
   "dangerous areas are placed first, and when a shelter closes only its people are moved.",
   "<b>Privacy by design.</b> Location is stored only during a declared emergency and only inside its zone. Elderly, "
   "disabled and pregnant counts are recorded for supplies, never used to rank people.",
   "<b>Works with what exists.</b> It uses official data and existing phones, and adds low-cost sensors."])

H("The demo: Cyclone Michaung, Chennai, Dec 2023")
P("The whole system replays the real cyclone as if it were happening live, using real data: the cyclone track "
  "(IBTrACS / IMD: Severe Cyclonic Storm, 102 km/h, passing ~74 km from Chennai), hourly rain and wind (190 to 235 mm "
  "of rain on 4 December), and river flow (Adyar 22×, Cooum 28× and Kosasthalaiyar 32× normal at the peak). It runs "
  "with 7 flood zones, 36 demo shelters, about 2,000 simulated citizens, the real app on a phone, a real SMS gateway "
  "phone and a working sensor node.")

img = Image(SHOT)
img.drawWidth = 105 * mm
img.drawHeight = img.drawWidth * img.imageHeight / img.imageWidth
story.append(Table([[img]], colWidths=[170 * mm], style=[("ALIGN", (0, 0), (-1, -1), "CENTER")]))
P("The working command dashboard replaying Michaung: emergency zone, severity grid, flood zones, rescue tasks, "
  "shelters and river levels.", ParagraphStyle("cap", parent=small, alignment=TA_CENTER, spaceAfter=4))

H("Status (8 Oct 2026) and plan")
table([["Done and tested", "Next (submission 24 Oct)"],
       ["Backend with all the decision logic (34 automated tests + 26-step end-to-end test); safe routing on the Chennai "
        "road map; real Michaung data loaded; working command dashboard; early citizen simulator.",
        "Citizen app (12 to 15 Oct) · SMS gateway (18 Oct) · ESP32 + LoRa sensor node (19 to 20 Oct) · full 2,000-person "
        "run (21 Oct) · demo video (22 Oct) · pitch deck and submission (23 Oct)."]],
      [85, 85])
P("<b>Tech:</b> Python FastAPI, PostgreSQL/PostGIS, GraphHopper routing on OpenStreetMap, React + MapLibre "
  "dashboard, Flutter Android app, ESP32 + LoRa. All open source; the prototype's data is free and public.")
P("<b>Cost and scale:</b> open-source software on one server per city; a sensor node costs roughly Rs. 2,000 to 3,000 "
  "(estimate); SMS runs through an ordinary phone. Any district can adopt it with its own road map, shelter list and "
  "official data feeds, and it works on low-end and feature phones.")


def deco(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(ACCENT)
    canvas.rect(0, A4[1] - 7 * mm, A4[0], 7 * mm, stroke=0, fill=1)
    canvas.setFont("UI", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 9 * mm, "Suraksha Setu: project summary · demo shelters and flood zones are approximate")
    canvas.drawRightString(190 * mm, 9 * mm, f"{doc.page} / 2")
    canvas.restoreState()


SimpleDocTemplate(OUT, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=13 * mm, bottomMargin=14 * mm,
                  title="Suraksha Setu - Project Summary", author="Suraksha Setu").build(story, onFirstPage=deco,
                                                                                      onLaterPages=deco)
print("written", OUT)
