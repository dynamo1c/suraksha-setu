"""Builds docs/Suraksha_Setu_Project_Overview.pdf.

    pip install reportlab        (a virtual environment is fine)
    python docs/build_overview.py

Uses Windows fonts (Segoe UI, Consolas) and the screenshots in docs/img/.
Update the text below when the project changes, then re-run.
"""
from datetime import date
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

HERE = Path(__file__).resolve().parent
OUT = str(HERE / "Suraksha_Setu_Project_Overview.pdf")
SHOT_MAP = str(HERE / "img" / "dashboard_map.jpg")
SHOT_SHELTER = str(HERE / "img" / "dashboard_shelter.jpg")
SHOT_TRACK = str(HERE / "img" / "dashboard_cyclone_track.jpg")

pdfmetrics.registerFont(TTFont("UI", r"C:\Windows\Fonts\segoeui.ttf"))
pdfmetrics.registerFont(TTFont("UI-Bold", r"C:\Windows\Fonts\segoeuib.ttf"))
pdfmetrics.registerFont(TTFont("Mono", r"C:\Windows\Fonts\consola.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily  # noqa: E402
registerFontFamily("UI", normal="UI", bold="UI-Bold", italic="UI", boldItalic="UI-Bold")

INK = colors.HexColor("#1d2433")
MUTED = colors.HexColor("#5d6575")
ACCENT = colors.HexColor("#1e5bb8")
RED = colors.HexColor("#c62835")
LIGHT = colors.HexColor("#eef2f8")
LINE = colors.HexColor("#d5dae3")

S = {
    "body": ParagraphStyle("body", fontName="UI", fontSize=9.6, leading=13.6, textColor=INK, spaceAfter=5),
    "small": ParagraphStyle("small", fontName="UI", fontSize=8.2, leading=11, textColor=MUTED),
    "h1": ParagraphStyle("h1", fontName="UI-Bold", fontSize=17, leading=21, textColor=ACCENT, spaceBefore=4, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="UI-Bold", fontSize=12, leading=15, textColor=INK, spaceBefore=9, spaceAfter=4),
    "bullet": ParagraphStyle("bullet", fontName="UI", fontSize=9.6, leading=13.4, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=2),
    "cell": ParagraphStyle("cell", fontName="UI", fontSize=8.4, leading=11, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="UI-Bold", fontSize=8.4, leading=11, textColor=colors.white),
    "quote": ParagraphStyle("quote", fontName="UI", fontSize=9.4, leading=13.4, textColor=MUTED, leftIndent=14,
                            rightIndent=14, spaceBefore=4, spaceAfter=6),
    "code": ParagraphStyle("code", fontName="Mono", fontSize=8, leading=10.6, textColor=INK, backColor=LIGHT,
                           borderPadding=5, leftIndent=4, spaceBefore=3, spaceAfter=7),
}

story = []
P = lambda t, s="body": story.append(Paragraph(t, S[s]))  # noqa: E731
H1 = lambda t: story.append(Paragraph(t, S["h1"]))  # noqa: E731
H2 = lambda t: story.append(Paragraph(t, S["h2"]))  # noqa: E731


def B(items):
    for t in items:
        story.append(Paragraph(t, S["bullet"], bulletText="•"))


def T(rows, widths, head=True, zebra=True):
    data = [[Paragraph(str(c), S["cellb" if (head and i == 0) else "cell"]) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if head else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if head:
        style.append(("BACKGROUND", (0, 0), (-1, 0), ACCENT))
    if zebra:
        for i in range(1 if head else 0, len(rows)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f6f8fb")))
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 7))


def code(t):
    story.append(Paragraph(t.replace(" ", "&nbsp;").replace("\n", "<br/>"), S["code"]))


def callout(text, color=ACCENT):
    t = Table([[Paragraph(text, S["body"])]], colWidths=[170 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("LINEBEFORE", (0, 0), (0, -1), 3, color),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story.append(t)
    story.append(Spacer(1, 8))


def shot(path, width_mm, caption):
    img = Image(path)
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth, img.drawHeight = width_mm * mm, width_mm * mm * ratio
    story.append(KeepTogether([img, Paragraph(caption, S["small"]), Spacer(1, 8)]))


# ---------------------------------------------------------------- architecture diagram
def architecture():
    W, Hh = 170 * mm, 112 * mm
    d = Drawing(W, Hh)

    def box(x, y, w, h, title, lines, fill):
        d.add(Rect(x, y, w, h, rx=6, ry=6, fillColor=fill, strokeColor=INK, strokeWidth=0.6))
        d.add(String(x + w / 2, y + h - 13, title, fontName="UI-Bold", fontSize=8.6, textAnchor="middle", fillColor=INK))
        for i, ln in enumerate(lines):
            d.add(String(x + w / 2, y + h - 25 - i * 10, ln, fontName="UI", fontSize=7.2, textAnchor="middle",
                         fillColor=MUTED))

    def arrow(x1, y1, x2, y2, label=None, dx=0, dy=4):
        d.add(Line(x1, y1, x2, y2, strokeColor=INK, strokeWidth=0.8))
        import math
        a = math.atan2(y2 - y1, x2 - x1)
        s = 5
        d.add(Polygon([x2, y2, x2 - s * math.cos(a - 0.4), y2 - s * math.sin(a - 0.4),
                       x2 - s * math.cos(a + 0.4), y2 - s * math.sin(a + 0.4)], fillColor=INK, strokeColor=INK))
        if label:
            d.add(String((x1 + x2) / 2 + dx, (y1 + y2) / 2 + dy, label, fontName="UI", fontSize=6.6,
                         textAnchor="middle", fillColor=ACCENT))

    blue, green, amber, grey, pink = (colors.HexColor(c) for c in ("#dce8fb", "#dff3e4", "#fff1d6", "#eceff3", "#fbe1e4"))
    # top row: data sources
    box(4, 262, 150, 50, "Official / public data", ["IMD-style cyclone track (IBTrACS)", "Weather (Open-Meteo, ECMWF)",
                                                      "Rivers (GloFAS flood model)"], grey)
    box(176, 262, 130, 50, "Field sensors", ["ESP32 + waterproof ultrasonic", "LoRa radio, no cell network"], amber)
    box(328, 262, 150, 50, "Map data", ["OpenStreetMap (Chennai)", "routing graph for walk + car"], grey)
    # middle: brain
    box(80, 150, 320, 82, "BACKEND  \"the brain\"  (FastAPI + PostgreSQL/PostGIS)",
        ["Shelter allocator  -  families kept together, capacity, danger-first",
         "Stranded detector  -  explainable score, outage-aware, rescue clustering",
         "Area severity  -  rain + gusts + river flow   |   Reconciliation",
         "Safe routing (GraphHopper)  -  avoids blocked / flooded roads",
         "Replay clock  -  plays Cyclone Michaung as if live"], blue)
    # bottom: users
    box(4, 18, 140, 92, "Command dashboard", ["officials + rescue teams (web)", "live map, severity, shelters,",
                                              "mark roads, declare emergency,", "rescue queue, who is safe?"], green)
    box(170, 18, 140, 92, "Citizen app (Android)", ["normal mode: alerts, prep, family", "emergency mode: shelter, offline",
                                                    "route, I'm Safe / Need Help,", "1-tap 112/108/101/1070/1077"], green)
    box(336, 18, 140, 92, "SMS gateway phone", ["feature phones: SAFE, HELP,", "SHELTER <pincode>, STATUS",
                                                 "app pings by SMS when", "there is no mobile data"], pink)
    arrow(79, 262, 170, 233, "forecasts", dx=-24)
    arrow(241, 262, 241, 233, "water level", dx=24)
    arrow(403, 262, 330, 233, "roads", dx=32)
    arrow(100, 150, 100, 111, "live updates", dx=-24)
    arrow(125, 111, 125, 150, "actions", dx=18)
    arrow(230, 150, 230, 111, "shelter, route", dx=-30)
    arrow(250, 111, 250, 150, "pings, SOS", dx=28)
    arrow(360, 150, 360, 111, "replies", dx=-18)
    arrow(385, 111, 385, 150, "SMS in", dx=20)
    d.scale(W / 482, Hh / 316)
    d.width, d.height = W, Hh
    return d


# ================================================================ CONTENT
# ---- cover
story.append(Spacer(1, 40 * mm))
story.append(Paragraph("SURAKSHA SETU", ParagraphStyle("t", fontName="UI-Bold", fontSize=34, leading=40,
                                                        textColor=ACCENT, alignment=TA_CENTER)))
story.append(Paragraph("Integrated cyclone &amp; flood disaster management", ParagraphStyle(
    "t2", fontName="UI", fontSize=15, leading=20, textColor=INK, alignment=TA_CENTER, spaceAfter=6)))
story.append(Paragraph("From official warning to rescue: one system for officials, rescue teams and citizens,<br/>"
                       "built to keep working when the network does not.", ParagraphStyle(
    "t3", fontName="UI", fontSize=10.5, leading=15, textColor=MUTED, alignment=TA_CENTER)))
story.append(Spacer(1, 22 * mm))
cover = [["Competition", "Seva First Innovation Challenge 2026, South Zone edition (Ministry of Education / MIC)"],
         ["Level / Track", "Level 2 (ITI / Polytechnic), Track A: Product / Technology (working prototype)"],
         ["Theme", "Theme 05: Surakshit Bharat (safety systems, digital services)"],
         ["Demo event", "Cyclone Michaung, Chennai, December 2023 (replayed with real data)"],
         ["Team", "Solo developer, polytechnic diploma student"],
         ["Submission deadline", "24 October 2026 (target: 23 October)"],
         ["Document status", f"Project overview as of {date(2026, 10, 8).strftime('%d %B %Y')} (work in progress)"]]
T(cover, [42, 128], head=False, zebra=True)
story.append(PageBreak())

# ---- contents
H1("Contents")
toc = ["1. Summary", "2. The problem", "3. The idea", "4. Who uses it", "5. System architecture",
       "6. The components in detail", "7. How the decisions are made (algorithms)", "8. Privacy and safety by design",
       "9. Data sources", "10. The demo: Cyclone Michaung replay", "11. What it looks like (dashboard)",
       "12. Technology stack", "13. Current status (what is built and tested)", "14. Schedule to submission",
       "15. Cost", "16. Scalability to other districts", "17. How it meets the judging criteria",
       "18. Risks, limits and open questions", "19. How to run it", "20. Glossary"]
for t in toc:
    P(t)
story.append(PageBreak())

# ---- 1 summary
H1("1. Summary")
P("<b>Suraksha Setu</b> (\"safety bridge\") is a disaster-management system for <b>cyclones and floods</b> that works "
  "<b>alongside existing government infrastructure</b>. It does not try to out-predict the India Meteorological "
  "Department. It takes official forecasts and observations and turns them into <b>action</b>: where people should "
  "go, which roads are unsafe, who is stranded, and whether everyone is accounted for.")
P("It has two phases:")
B(["<b>Before the disaster</b>: one dashboard brings together the cyclone track, rainfall, wind, pressure and river "
   "levels, and turns them into an explainable severity score for every area.",
   "<b>During the disaster</b>: officials declare an emergency zone; citizens' phones start sharing location "
   "(only then, only inside the zone); everyone is assigned a nearby shelter with families kept together; safe "
   "routes avoid flooded or blocked roads; phones that go silent in danger areas trigger rescue tasks; and a live "
   "count shows who has reached safety."])
P("Four parts work together: a <b>command dashboard</b> (web, for officials and rescue teams), a <b>citizen app</b> "
  "(Android, with a battery-saving emergency mode that works with little or no network), an <b>SMS layer</b> (so "
  "feature phones and phones without data can still report), and low-cost <b>field sensors</b> (ESP32 + LoRa) that "
  "detect water on roads and mark them flooded automatically.")
callout("<b>What makes it different:</b> it is designed for the moment the network fails. When towers go down and "
        "thousands of phones go silent together, a naive system floods rescuers with false alerts. Suraksha Setu "
        "recognises area-wide silence as a likely outage, weighs each person by the danger at their last known "
        "location, merges nearby people into one rescue task per boat team, explains every alert in plain words, and "
        "falls back to SMS when mobile data is gone.")
P("The prototype is demonstrated by <b>replaying Cyclone Michaung (Chennai, 3 to 5 December 2023)</b> with real "
  "historical weather, river and cyclone-track data, as if it were happening live, with simulated citizens.")

# ---- 2 problem
H1("2. The problem")
P("Cyclones and the floods they bring hit India's east coast almost every year. Chennai has flooded badly several "
  "times, most recently during Cyclone Michaung in December 2023, when heavy rain inundated low-lying areas such as "
  "Velachery, Pallikaranai, Madipakkam, Mudichur, Tambaram, Perumbakkam and Manali and many residents were stranded "
  "in their homes.")
P("Forecasting is already good: IMD issues cyclone warnings days ahead. The weak points are <b>what happens after "
  "the warning</b>:")
T([["Problem on the ground", "Why it matters"],
   ["Warnings, rainfall, river and road information are spread across many sources", "Officials cannot see the whole picture in one place, so decisions are slow"],
   ["People do not know which shelter to go to; some shelters overflow while others stay empty", "Overcrowding, families separated, people turned away"],
   ["Roads flood or get blocked during evacuation", "People walk into danger; rescue vehicles get stuck"],
   ["Mobile towers and power fail", "Phones go silent; it is impossible to tell who is in trouble and who simply has no network"],
   ["No reliable count of who is safe", "Rescue teams cannot target the people who still need help"],
   ["Many people use feature phones or have no data", "App-only solutions leave them out"]],
  [80, 90])

# ---- 3 idea
H1("3. The idea")
P("One integrated system, from warning to rescue, that plugs into what already exists instead of replacing it.")
H2("Phase 1: before the disaster")
B(["Pull official/public data: cyclone track, hourly rain, wind and gusts, pressure, humidity, river discharge.",
   "Show it on one dashboard, replayed in time so officials can see how the situation develops.",
   "Compute an <b>explainable severity score</b> per area (e.g. \"very heavy rain: 161 mm in 24 h; Adyar at 4.4x "
   "normal flow, 5 km away\").",
   "When a warning is issued, the citizen app downloads an <b>offline pack</b> (shelters, contacts, hazard zones, "
   "map tiles, safe route) while the network still works."])
H2("Phase 2: during the disaster")
B(["Officials <b>declare an emergency zone</b>. Only then do citizen phones inside that zone start sharing location.",
   "The system <b>assigns every family or group to a shelter</b>: never splitting a family, never exceeding capacity, "
   "placing people in the most dangerous areas first, and re-balancing when a shelter closes or a road floods.",
   "Citizens get a <b>safe route</b> that avoids blocked or flooded roads (marked by officials, survivor reports or "
   "field sensors).",
   "Arrival is <b>checked in automatically</b> when the phone reaches the shelter, plus a \"Have you reached?\" prompt.",
   "The <b>stranded detector</b> watches for phones that stay in danger zones too long or go silent, and creates "
   "ranked, explained <b>rescue tasks</b> for teams.",
   "<b>Reconciliation</b> shows, by area, how many people are in shelters, safe elsewhere, need rescue, or are "
   "unaccounted for, and flags families where some members are safe and others are not."])
P("The founder's own words from planning:", "small")
story.append(Paragraph("\"Officials can mark all the allocated shelters and the people can see these allocated shelters "
                       "and be led to them ... and a location logger in case someone or a group has been stranded: their "
                       "location has been logged in the danger zone for some time, or it was logged once at the start and "
                       "then stopped coming. These conditions can trigger an alert for the rescue teams ... and recheck "
                       "whether everyone whose data is present has made it to some shelter.\"", S["quote"]))

# ---- 4 users
H1("4. Who uses it")
T([["User", "Tool", "What they do"],
   ["District officials / control room", "Command dashboard (web)", "Watch the hazard data, declare the emergency zone, manage shelters, mark roads, trigger allocation, follow reconciliation"],
   ["Rescue teams (NDRF, fire, police)", "Command dashboard (rescue queue)", "Take ranked rescue tasks, see why each task exists, update status: assigned, en route, done, false alarm"],
   ["Citizens with smartphones", "Citizen app (normal + emergency mode)", "Get alerts and preparation info, create a family code, see their shelter and offline route, press I'm Safe / Need Help, one-tap emergency calls"],
   ["Citizens with feature phones or no data", "Plain SMS", "Text SAFE, HELP &lt;message&gt;, SHELTER &lt;pincode&gt; or STATUS to the gateway number"],
   ["Field sensors on flood-prone roads", "ESP32 + ultrasonic + LoRa", "Report water depth without any mobile network; roads are auto-marked flooded above a threshold"]],
  [38, 42, 90])

# ---- 5 architecture
story.append(KeepTogether([Paragraph("5. System architecture", S["h1"]), architecture(), Spacer(1, 6)]))
P("Everything talks to one backend (\"the brain\"). The dashboard receives live updates over a WebSocket. Phones "
  "send location pings over mobile data; if there is no data, the app sends the same ping as a short SMS "
  "(<font name='Mono'>SS &lt;lat&gt; &lt;lon&gt; &lt;battery&gt; &lt;time&gt;</font>) to an Android phone acting as an "
  "SMS gateway; if even SMS fails, pings are queued on the phone and uploaded later. Field sensors reach the backend "
  "through a LoRa radio link, which needs no mobile network at all.")

# ---- 6 components
H1("6. The components in detail")
H2("6.1 Command dashboard (web)")
B(["Live (or replayed) map of Chennai with: severity grid, official flood zones, emergency zone, cyclone track and "
   "current position, river flow badges (\"Adyar 22x normal\"), shelters coloured by how full they are, blocked / "
   "flooded / risky roads, sensors, tracked people, and rescue tasks.",
   "Replay clock with one-click jumps to key moments of the cyclone and speed control (1x to 1800x).",
   "Cyclone card (IMD grade, wind, pressure, distance from Chennai), area severity ranking with reasons, river gauges.",
   "Map tools: mark a road blocked / flooded / risky by clicking; add a shelter; declare an emergency by drawing its "
   "zone. Click any shelter to close/reopen it or change capacity (people are re-allocated automatically).",
   "Rescue queue: ranked tasks with people count, priority and reasons; assign a team; update status.",
   "\"Accounted for?\" panel: in shelter / safe elsewhere / needs rescue / watch / unaccounted, by area, plus split "
   "families. SMS call-back list for help requests that arrived without a location.",
   "Map legend with layer on/off switches."])
H2("6.2 Citizen app (Android, Flutter)  -  planned 12 to 15 October")
T([["Normal mode (good network)", "Emergency mode (little or no network)"],
   ["Forecasts and alerts", "Stripped-down, battery-saving screen"],
   ["Preparedness information", "Assigned shelter and offline route on an offline map"],
   ["Emergency contacts", "Big \"I'm Safe\" and \"Need Help\" buttons"],
   ["Family / group code (keeps the family together)", "One-tap calls: 112, 108, 101, 1070, 1077"],
   ["Downloads the offline pack when a warning is issued", "\"Have you reached the shelter?\" prompt"],
   ["", "Location pings: mobile data, then SMS fallback, then queued"]], [85, 85])
P("Pitch: the app could be <b>preloaded on phones</b> sold in coastal districts, like emergency apps on new phones.")
H2("6.3 SMS layer")
P("A normal Android phone with a SIM card acts as the gateway: it forwards every incoming SMS to the backend and "
  "sends back the reply. Commands (case-insensitive):")
T([["Text", "Meaning", "Reply"],
   ["SAFE", "I am safe", "Confirmation and advice"],
   ["HELP [message]", "I need rescue (SOS)", "Confirmation; the person appears in the rescue queue or, without a location, in the call-back list"],
   ["SHELTER &lt;pincode&gt;", "Which shelter should I go to?", "Name, address and phone of an open shelter for that pincode"],
   ["STATUS", "What is my assignment?", "My assigned shelter"],
   ["SS lat lon battery time", "Automatic location ping from the app when there is no data", "No reply (saves the sender's battery and credit)"]],
  [38, 52, 80])
H2("6.4 Backend (\"the brain\")")
P("Python FastAPI with PostgreSQL + PostGIS. About 45 API endpoints for the app, dashboard, SMS gateway, sensors and "
  "hazard data. The decision logic (allocator, stranded detector, severity, reconciliation, SMS parsing) is kept in "
  "pure Python with no database or web code, so it can be unit-tested and explained line by line.")
H2("6.5 Field hardware  -  planned 19 to 20 October")
P("A sensor node on a flood-prone road or underpass: <b>ESP32</b> microcontroller + <b>JSN-SR04T</b> waterproof "
  "ultrasonic distance sensor (measures water depth from above) + <b>SX1278 LoRa</b> radio + battery. A second ESP32 "
  "+ LoRa acts as the receiving gateway connected to the backend. When water rises above a threshold (default 30 cm) "
  "the road is automatically marked <b>flooded</b>, routes avoid it, and the dashboard updates. It clears again only "
  "when water falls below 70% of the threshold (hysteresis, so it does not flicker on/off).")

# ---- 7 algorithms
H1("7. How the decisions are made")
P("Every decision is <b>explainable</b>: each score comes with plain-language reasons, so an official can see why "
  "and overrule it. This matters to judges and to real officials.")
H2("7.1 Shelter allocation")
B(["<b>Families / groups are never split</b> across shelters (the user's decision). Elderly, disabled and pregnant "
   "counts are recorded for aftermath and supplies, but deliberately <b>not</b> used in allocation.",
   "<b>Capacity is never exceeded.</b>",
   "<b>Most dangerous areas are placed first</b> (hazard severity at the group's location), then bigger groups.",
   "Each group goes to a nearby shelter with a <b>real, safe walking route</b> (routing engine, avoiding blocked "
   "roads), with a mild preference for emptier shelters so one shelter does not jam.",
   "<b>Minimal-change re-balancing</b>: when a shelter closes or fills, or a road floods, only the affected people "
   "are moved; everyone whose assignment is still valid keeps it, so people already walking are not confused."])
H2("7.2 Stranded-person detection")
P("Each person gets a 0 to 100 score from several signals. Each signal adds a reason in plain words.")
T([["Signal", "Points", "Reason shown"],
   ["SOS pressed (app or SMS HELP)", "100 (top priority)", "\"SOS pressed\""],
   ["Last known location inside a hazard zone", "45 x zone severity", "\"last seen inside flood zone (severity 90%)\""],
   ["Silence: no ping for 2+ expected intervals (15 min each)", "up to 30 (full after 2 h)", "\"silent 3 h\""],
   ["Seen only once, at the start of the emergency", "+10", "\"seen only once ...\""],
   ["Low battery (15% or less) at last ping", "+5", "\"battery was 9% (phone likely dead)\""],
   ["Still pinging but staying inside a hazard zone (dwell)", "10 after 2 h, rising to 25 at 6 h", "\"stuck in hazard zone 5 h\""],
   ["Area-wide silence (likely tower / power outage)", "silence points halved", "\"(area-wide outage likely)\""],
   ["In a shelter or marked safe", "0", "\"checked in at shelter\" / \"marked safe\""]],
  [72, 40, 58])
P("Score 60 or more = <b>RESCUE</b>, 30 or more = <b>WATCH</b>. In a severe (90%) flood zone, someone who stays put "
  "goes on the watch list after about 2 hours and needs rescue after about 4.5 hours; a silent phone there escalates "
  "faster.")
P("<b>Mass outages.</b> The city is divided into ~500 m cells (a stand-in for a mobile tower's coverage). If at least "
  "5 phones are in a cell and 60% or more go silent together, the cell is treated as a likely outage: the silence "
  "signal is weighted down and the task is labelled, so rescuers do not chase hundreds of phones that are simply "
  "offline, while people with SOS, low battery or high hazard still rank high.")
P("<b>Rescue tasks.</b> Flagged people are grouped into tasks of at most 300 m radius (one team or boat can cover "
  "it). The most urgent person seeds each task. (A simpler \"chain\" method was rejected because it merged 100 people "
  "into 3 huge tasks.) Task priority = highest score + 10 x log2(people) + 25 if anyone pressed SOS, so a confirmed "
  "SOS outranks risk inferred from silence. \"SOS pressed\" is always listed first; repeated reasons are merged "
  "(e.g. \"silent up to 14 h x3\"). Task numbers stay the same between detector runs (every 60 s) so an official "
  "never loses a task mid-click.")
H2("7.3 Area severity")
T([["Component", "Weight", "How it is measured"],
   ["Rain in the last 24 h", "45%", "Banded like IMD categories: heavy 64.5 mm, very heavy 115.6 mm, extremely heavy 204.5 mm"],
   ["Heaviest hourly rain in the last 3 h", "15%", "Sudden downpours (7.5 mm/h and up)"],
   ["Strongest gust in the last 3 h", "15%", "Gale from 62 km/h, storm 89 to 118 km/h"],
   ["River flow vs its normal", "25%", "Nearest river's discharge / pre-event (November) median, log scale 1.5x to 10x, fading from 3 km to 8 km distance"]],
  [55, 18, 97])
P("Levels: LOW below 0.2, MODERATE 0.2+, HIGH 0.4+, SEVERE 0.6+. The score is <b>advice</b>: official hazard zones "
  "stay under officials' control.")
H2("7.4 Safe routing")
P("A self-hosted <b>GraphHopper</b> routing engine on the Chennai OpenStreetMap, with walking and car profiles. Every "
  "blocked or flooded area is sent with each route request, so a road marked blocked is avoided on the very next "
  "route (tested: a 3.9 km walking route became 4.0 km and avoided the block). A shelter inside a blocked area is "
  "treated as unreachable. If the routing engine is down, the system falls back to straight-line distance x 1.3 and "
  "refuses any straight path through a blocked area.")
H2("7.5 Reconciliation")
P("Everyone in the emergency is put in one bucket: <b>in shelter</b>, <b>safe elsewhere</b>, <b>needs rescue</b>, "
  "<b>watch</b> or <b>unaccounted</b>, broken down by area (pincode) and sorted so the worst areas come first. Families "
  "with some members safe and others not are flagged.")

# ---- 8 privacy
H1("8. Privacy and safety by design")
B(["Location permission is given in advance, but <b>location is only accepted and stored while an emergency is "
   "declared, and only inside the emergency zone</b>. Outside an emergency the server refuses to store pings "
   "(this is tested automatically).",
   "Phones are identified by a random device token; official, SMS-gateway and sensor endpoints use separate secrets "
   "(an official login is still to be added before the demo).",
   "Health-related counts (elderly, disabled, pregnant) are used only for supplies and aftermath, never to rank "
   "people for shelters.",
   "Every automated decision is explained and can be overruled by an official.",
   "Demo data is clearly labelled: shelters are marked \"DEMO\" and flood zones \"approx.\" so nobody mistakes them "
   "for official information."])

# ---- 9 data
H1("9. Data sources (free, no API key)")
T([["Data", "Source", "Used for"],
   ["Cyclone track (time, position, wind, pressure, IMD grade)", "IBTrACS v4, North Indian basin (NOAA NCEI); IMD New Delhi values where available", "Track on the map, cyclone card"],
   ["Hourly rain, wind, gusts, pressure, humidity", "Open-Meteo historical archive, ECMWF IFS 9 km model; 30-point grid over Chennai, 1 to 7 Dec 2023", "Severity score, weather layers"],
   ["Daily river discharge", "Open-Meteo Flood API (GloFAS v4, ~5 km grid), 1 Nov to 10 Dec 2023", "River gauges, severity"],
   ["Roads and places", "OpenStreetMap (Geofabrik South India extract, clipped to Chennai, 23 MB)", "Routing, base map"],
   ["Elevation (planned)", "SRTM", "Road-risk score"]],
  [50, 72, 48])
P("All downloads are cached locally so the demo runs without internet. In a real deployment these would be replaced "
  "by official feeds (IMD, INCOIS storm surge, CWC river gauges, state disaster control rooms).")

# ---- 10 demo
H1("10. The demo: Cyclone Michaung replay")
P("The system's clock is set back to December 2023 and played forward, so every screen behaves as if the cyclone "
  "were happening now. Verified numbers from the loaded data:")
T([["When (IST)", "What the data shows", "What the system does"],
   ["2 Dec, noon", "Deep depression ~414 km out at sea; all of Chennai LOW", "Phase 1 monitoring"],
   ["3 Dec, 17:30", "Red alert; storm approaching", "Emergency declared; phones start reporting; shelters allocated; people walk to shelters and are checked in automatically"],
   ["4 Dec, morning", "Severe Cyclonic Storm (55 kt, 986 hPa), closest ~74 km from Chennai; gusts ~97 km/h; rivers 4 to 5x normal", "Most of the city rated HIGH; phones in flood zones start to escalate"],
   ["4 Dec, ~17:30", "Peak severity: 190 to 235 mm of rain in the day", "Rescue tasks, SOS, SMS help requests, reconciliation"],
   ["5 Dec", "Rain eases but rivers peak: Adyar 22x, Cooum 28x, Kosasthalaiyar 32x normal", "Shelter closures and re-routing, roads marked flooded by sensors"]],
  [26, 76, 68])
P("<b>Demo setting:</b> 7 approximate flood zones (Velachery, Pallikaranai, Madipakkam, Mudichur, Tambaram, Perumbakkam, "
  "Manali), 36 DEMO shelters with 15,650 places, and simulated citizens (families and individuals) who evacuate, stay "
  "home, go silent, press SOS or text HELP. The final demo will use about 2,000 simulated people plus the real app on a "
  "phone, the SMS gateway phone and a live sensor node.")

# ---- 11 screenshots
H1("11. What it looks like (dashboard, working prototype)")
shot(SHOT_MAP, 165, "Command dashboard, replay at 4 Dec 2023 08:30 IST: emergency zone (red dashes), severity grid, "
     "flood zones and rescue tasks (red), 36 DEMO shelters (blue), river badges, legend with layer switches.")
shot(SHOT_SHELTER, 120, "Clicking a shelter: details on the map and a Selected panel to close/reopen it or change capacity.")
shot(SHOT_TRACK, 120, "Hazard data tab: Cyclone Michaung's track from Sri Lanka towards Chennai; IMD grade, wind, pressure "
     "and distance; area severity with reasons.")

# ---- 12 stack
H1("12. Technology stack")
T([["Part", "Technology", "Why"],
   ["Backend API", "Python 3.12, FastAPI, SQLAlchemy", "Fast to build, automatic API docs, easy to read"],
   ["Database", "PostgreSQL 16 + PostGIS 3.4", "Reliable, real map geometry (zones, distances)"],
   ["Routing", "GraphHopper 11.1 (self-hosted, OpenStreetMap)", "Per-request blocked areas, works offline, ~10 ms per route"],
   ["Live updates", "WebSocket", "Dashboard changes the moment something happens"],
   ["Dashboard", "React 19 + MapLibre 6 (Vite)", "Fast interactive maps, open source"],
   ["Citizen app", "Flutter (Android)", "One codebase, offline maps and storage, SMS"],
   ["SMS gateway", "Android phone + SIM", "No paid SMS service needed"],
   ["Sensors", "ESP32, JSN-SR04T, SX1278 LoRa", "Cheap, low power, long range, no network needed"],
   ["Packaging", "Docker Compose (database + API + routing)", "One command to start everything"]],
  [32, 62, 76])

# ---- 13 status
H1("13. Current status (8 October 2026)")
T([["Part", "Status", "Evidence"],
   ["Backend: allocator, stranded detector, severity, reconciliation, SMS", "Built and tested", "34 unit tests pass"],
   ["Backend: database + full API", "Built and tested", "End-to-end smoke test: 26 of 26 checks pass (with and without the routing engine)"],
   ["Safe routing (GraphHopper on Chennai map)", "Working", "Route demo: walking and car routes go around a blocked road"],
   ["Michaung data loader (track, weather, rivers)", "Working", "49 track points, 30 x 168 hourly weather records, 4 rivers; runs offline from cache"],
   ["Demo seed (emergency, flood zones, shelters)", "Working", "Re-runnable without duplicates"],
   ["Replay clock", "Working", "Survives an API restart; rewinding shows the past correctly"],
   ["Command dashboard", "Version 1 working", "Checked in the browser: map, layers, tools, rescue queue, reconciliation"],
   ["Citizen simulator", "Early version", "200 people in about 30 s; 2,000-person version planned"],
   ["Citizen app (Flutter)", "Not started", "Toolchain installed and tested (debug APK builds)"],
   ["SMS gateway phone app", "Not started", "Backend side ready and tested"],
   ["Sensor node (ESP32 + LoRa)", "Not started", "Backend side ready and tested; parts to be ordered"],
   ["Official login, road-risk model", "Not started", "Planned"]],
  [62, 28, 80])
P("Engineering practice: everything is in git with small, described commits; core logic is pure Python and "
  "unit-tested; bugs found during testing are fixed at the root (for example, a confirmed SOS was being hidden in "
  "the rescue queue and the replay clock was lost on restart; both fixed and covered by tests).")

# ---- 14 schedule
H1("14. Schedule to submission")
T([["Dates", "Work"],
   ["7 to 8 Oct", "Done: backend verified, routing, data loader, demo seed, dashboard v1, early simulator, Android toolchain"],
   ["9 to 11 Oct", "Dashboard polish, official login, remaining dashboard features"],
   ["12 to 15 Oct", "Citizen app: normal mode, family groups, emergency mode, offline map and route, pings, check-in, SOS, contacts"],
   ["16 to 17 Oct", "Wire re-allocation and the detector into the app end to end"],
   ["18 Oct", "SMS gateway phone app + feature-phone commands"],
   ["19 to 20 Oct", "ESP32 + LoRa sensor node to dashboard; road-risk model"],
   ["21 Oct", "Simulator with ~2,000 citizens; full end-to-end rehearsal"],
   ["22 Oct", "Record the demo video"],
   ["23 Oct", "Pitch deck (PDF, under 20 MB) and abstract; submit (deadline 24 Oct)"]],
  [28, 142])

# ---- 15 cost
H1("15. Cost")
P("Rough estimates for planning; to be confirmed with real quotes before the pitch.", "small")
T([["Item", "Approx. cost", "Notes"],
   ["Sensor node: ESP32, JSN-SR04T, SX1278, battery + small solar panel, waterproof box", "Rs. 2,000 to 3,000 per node", "Retail prices; lower in bulk. One gateway node per area"],
   ["SMS gateway", "An Android phone + SIM with an SMS plan", "Existing district phones can be used"],
   ["Server (API, database, routing)", "One mid-size cloud or state-data-centre server", "A city the size of Chennai fits on one machine; open-source software, no licence fees"],
   ["Citizen app", "Free to citizens", "Distributed via app stores, or preloaded on phones"],
   ["Data", "Free for the prototype", "In deployment: official IMD / CWC / INCOIS feeds"]],
  [62, 45, 63])
P("<b>Who pays:</b> the district / state disaster management authority (DDMA / SDMA) as part of preparedness "
  "budgets; sensor nodes can be co-funded through smart-city or CSR programmes. Running cost per cyclone season is "
  "mainly the server and SMS plan.")

# ---- 16 scale
H1("16. Scalability to other districts")
B(["Nothing is hard-coded to Chennai: a new district needs its OpenStreetMap extract (minutes to prepare), its "
   "shelter list, its flood-prone zones and the official data feeds for its area.",
   "The same engine handles floods and cyclones today; landslide and storm-surge zones are already supported as "
   "hazard types.",
   "The backend is stateless apart from the database, so it can be scaled by adding servers; routing is ~10 ms per "
   "request on one machine.",
   "SMS and LoRa sensors keep working where mobile data does not, which matters most in rural coastal districts.",
   "Multilingual text is planned in the app (the user record already stores a language)."])

# ---- 17 criteria
H1("17. How it meets the judging criteria")
T([["Criterion", "How Suraksha Setu addresses it"],
   ["Problem clarity", "Focuses on the gap after the warning: where to go, which roads are safe, who is stranded, who is safe; grounded in Cyclone Michaung"],
   ["Originality", "Outage-aware stranded detection with explainable scores; family-preserving, minimal-change shelter allocation; SMS and LoRa fallbacks; privacy-by-design tracking only during an emergency"],
   ["Demonstrated feasibility", "Working backend, routing and dashboard replaying real Michaung data; automated tests; hardware sensor node; real app on a phone"],
   ["Cost", "Open-source software; sensor nodes in the low thousands of rupees; one server per city; SMS via a normal phone"],
   ["Beneficiary impact", "Citizens in flood-prone areas (Chennai metro alone has over a crore people), rescue teams (fewer false alarms, clear priorities), officials (one picture)"],
   ["Scalability", "District-by-district roll-out with only local data needed; works on low-end phones and feature phones"]],
  [35, 135])

# ---- 18 risks
H1("18. Risks, limits and open questions")
T([["Risk / limit", "Mitigation"],
   ["Tight deadline (solo, 24 Oct) with app, SMS gateway and hardware still to build", "Backend finished early; each piece has a simple version first; schedule has a buffer"],
   ["Demo data is historical and partly approximate (flood zones, shelters)", "Clearly labelled DEMO / approx.; real weather, river and track data"],
   ["The model can flag too many people in a huge flood", "Thresholds are tunable and explained; WATCH tier before RESCUE; outage handling; officials can mark false alarms"],
   ["Pallikaranai marsh has no channel in the river model", "Uses the nearest real channel (its inflow catchment, 4.5 km away) and says so"],
   ["Feature-phone SMS has no location", "Pincode in the message; listed for call-back by the control room"],
   ["Security of official tools", "Official login to be added before the demo"],
   ["Hardware parts arrive late", "Sensor can be demonstrated with the backend sensor API and a simulated reading"]],
  [80, 90])

# ---- 19 run
H1("19. How to run it (for a developer)")
P("Needs Docker Desktop, Python 3.10+ and Node.js. The repository is at <font name='Mono'>C:\\dev\\suraksha-setu</font>.")
code("docker compose up -d --build          # database + API + routing engine\n"
     "python scripts/load_michaung.py --offline   # cyclone, weather, river data\n"
     "python scripts/seed_demo.py           # emergency, flood zones, shelters\n"
     "python scripts/simulate.py --people 200    # simulated citizens\n"
     "npm --prefix dashboard run dev        # dashboard at http://localhost:5173")
P("API documentation: http://localhost:8000/docs. Tests: <font name='Mono'>python -m unittest discover -s tests</font> "
  "(in backend/) and <font name='Mono'>python scripts/smoke_test.py</font> on a fresh database.")
T([["Folder", "Contents"],
   ["backend/app/core", "The decision logic (pure Python): allocator, stranded detector, severity, reconciliation, SMS"],
   ["backend/app/routers, services", "API endpoints; database glue, routing client, replay clock, live updates"],
   ["graphhopper/", "Routing engine image and configuration"],
   ["dashboard/", "React + MapLibre command dashboard"],
   ["scripts/", "Data loader, demo seed, simulator, smoke test, route demo"],
   ["data/ (not in git)", "Map extract and cached raw data"]],
  [52, 118])

# ---- 20 glossary
H1("20. Glossary")
T([["Term", "Meaning"],
   ["IMD", "India Meteorological Department: issues cyclone warnings"],
   ["D / DD / CS / SCS", "IMD cyclone grades: Depression, Deep Depression, Cyclonic Storm, Severe Cyclonic Storm"],
   ["IBTrACS", "International best-track archive of tropical cyclones (NOAA)"],
   ["GloFAS", "Global Flood Awareness System: model of river discharge"],
   ["Discharge (m3/s)", "Volume of water flowing in a river each second"],
   ["ECMWF IFS", "European weather model; the source of the historical hourly weather used"],
   ["PostGIS", "Map/geometry extension for the PostgreSQL database"],
   ["GraphHopper", "Open-source routing engine (finds paths on the road map)"],
   ["LoRa", "Long-range, low-power radio; works without mobile networks"],
   ["ESP32", "Low-cost microcontroller with Wi-Fi"],
   ["Ping", "A short location report from a phone"],
   ["Reconciliation", "Checking that everyone is accounted for"],
   ["NDRF / SDRF", "National / State Disaster Response Force"],
   ["DDMA / SDMA", "District / State Disaster Management Authority"]],
  [38, 132])


# ---------------------------------------------------------------- page decoration
def deco(canvas, doc):
    canvas.saveState()
    if doc.page > 1:
        canvas.setFont("UI", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 12 * mm, "Suraksha Setu: project overview")
        canvas.drawRightString(190 * mm, 12 * mm, f"Page {doc.page}")
        canvas.setStrokeColor(LINE)
        canvas.line(20 * mm, 15 * mm, 190 * mm, 15 * mm)
    else:
        canvas.setFillColor(ACCENT)
        canvas.rect(0, A4[1] - 14 * mm, A4[0], 14 * mm, stroke=0, fill=1)
        canvas.setFillColor(RED)
        canvas.rect(0, 0, A4[0], 6 * mm, stroke=0, fill=1)
    canvas.restoreState()


doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                        bottomMargin=20 * mm, title="Suraksha Setu - Project Overview",
                        author="Suraksha Setu", subject="Integrated cyclone and flood disaster management")
doc.build(story, onFirstPage=deco, onLaterPages=deco)
print("written", OUT)
