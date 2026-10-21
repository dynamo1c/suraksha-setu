"""Operating modes: the live All-India monitor and the past-disaster archive (pure data).

Each archive scenario is replayed from real public data (IBTrACS track, Open-Meteo / ECMWF
weather, GloFAS rivers; loaded by scripts/load_archive.py, Michaung by load_michaung.py).
Flood / surge / landslide zones and shelters are ROUGH, APPROXIMATE DEMO polygons and
points around the places reported worst hit. They are not survey boundaries or official
relief centres.

Times are UTC unless a field says IST.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

LatLon = tuple[float, float]


def blob(lat: float, lon: float, rx_km: float, ry_km: float, wobble: float = 0.15, n: int = 10) -> list[LatLon]:
    """Rough, irregular polygon around a centre (deterministic). Same shape rule as seed_demo.py."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        k = 1 + wobble * math.sin(3 * a + lat * 7)
        pts.append((round(lat + k * ry_km / 111.32 * math.sin(a), 5),
                    round(lon + k * rx_km / (111.32 * math.cos(math.radians(lat))) * math.cos(a), 5)))
    return pts


@dataclass(frozen=True)
class Hazard:
    name: str
    center: LatLon
    rx_km: float
    ry_km: float
    severity: float
    kind: str = "flood"

    @property
    def polygon(self) -> list[LatLon]:
        return blob(self.center[0], self.center[1], self.rx_km, self.ry_km)


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    short: str
    when: str                                  # e.g. "Dec 2023"
    badge: str                                 # LIVE | SEVERE | EXTREME ...
    kind: str                                  # live | cyclone | flood | landslide
    bbox: tuple[float, float, float, float]    # camera: west, south, east, north
    summary: str = ""
    storm: Optional[str] = None                # StormPoint.storm label (IBTrACS name + season)
    ibtracs: Optional[tuple[str, str]] = None  # (NAME, SEASON) in the IBTrACS North Indian file
    start: str = ""                            # data window (dates)
    end: str = ""
    default_at: str = ""                       # replay time the scenario opens at
    declared_at: str = ""                      # emergency declaration time
    zone: tuple[LatLon, ...] = ()              # emergency zone (lat, lon) corners
    hazards: tuple[Hazard, ...] = ()
    grid: Optional[dict] = None                # weather grid {lat0, lat1, lon0, lon1, step}
    rivers: tuple[tuple[str, LatLon, str], ...] = ()
    chapters: tuple[tuple[str, str, str], ...] = ()   # (IST local time, label, what)
    shelters: tuple[tuple[str, LatLon, str, int], ...] = ()
    tactical: bool = False                     # full Phase-2 simulation (citizens) exists
    gauges: tuple[str, ...] = field(default=())  # related live gauges (hydro.GAUGES ids)


def _box(w: float, s: float, e: float, n: float) -> tuple[LatLon, ...]:
    return ((s, w), (s, e), (n, e), (n, w))


LIVE = Scenario(
    "live", "Live All-India Flood & Weather Monitor", "Live India monitor", "Real time", "LIVE", "live",
    (68.0, 7.0, 97.0, 35.0),
    "Real-time wind, rain, gusts and pressure over India, and 20 river gauges with 7-day forecasts.",
)

MICHAUNG = Scenario(
    "michaung_2023", "Cyclone Michaung — Chennai", "Cyclone Michaung", "Dec 2023", "SEVERE", "cyclone",
    (79.95, 12.75, 80.40, 13.30),
    "Severe cyclonic storm passing Chennai; extreme rain and urban flooding in Velachery and Pallikaranai. "
    "Full Phase-2 simulation: shelters, road risk, citizens and rescue.",
    storm="MICHAUNG 2023", default_at="2023-12-04T12:00:00Z",
    chapters=(("2023-12-02T12:00", "2 Dec noon", "Deep depression"),
              ("2023-12-03T17:30", "3 Dec eve", "Red alert"),
              ("2023-12-04T08:00", "4 Dec AM", "Storm closest"),
              ("2023-12-04T17:30", "4 Dec eve", "Peak severity"),
              ("2023-12-05T12:00", "5 Dec noon", "Rivers peak")),
    tactical=True, gauges=("adyar-chennai", "cooum-chennai", "kosa-ennore", "pallikaranai"),
)

FENGAL = Scenario(
    "fengal_2024", "Cyclone Fengal — Puducherry & North TN", "Cyclone Fengal", "Nov–Dec 2024", "SEVERE", "cyclone",
    (79.20, 11.40, 80.40, 13.20),
    "Cyclonic storm crossing the coast near Puducherry; extreme rain over Puducherry, Villupuram and "
    "Cuddalore and a Thenpennai river surge.",
    storm="FENGAL 2024", ibtracs=("FENGAL", "2024"), start="2024-11-25", end="2024-12-03",
    default_at="2024-11-30T15:00:00Z", declared_at="2024-11-29T06:00:00Z",
    zone=_box(79.20, 11.40, 80.40, 13.20),
    hazards=(Hazard("Puducherry low-lying areas (approx.)", (11.925, 79.800), 3.0, 3.0, 0.90),
             Hazard("Cuddalore - Thenpennai / Gadilam banks (approx.)", (11.745, 79.735), 4.0, 3.0, 0.85),
             Hazard("Villupuram - Thenpennai (approx.)", (11.935, 79.470), 3.0, 2.5, 0.70),
             Hazard("Marakkanam coast (approx.)", (12.195, 79.935), 2.5, 3.0, 0.60, "surge")),
    grid={"lat0": 11.4, "lat1": 13.2, "lon0": 79.2, "lon1": 80.4, "step": 0.2},
    rivers=(("Thenpennai (Cuddalore)", (11.770, 79.770), "Thenpennai near its mouth at Cuddalore"),
            ("Sankarabarani (Puducherry)", (11.950, 79.790), "Sankarabarani / Varahanadi near Puducherry"),
            ("Palar (Chengalpattu)", (12.680, 79.980), "Palar river near Chengalpattu"),
            ("Adyar (Saidapet, Fengal)", (13.020, 80.225), "Adyar river, Chennai")),
    chapters=(("2024-11-27T12:00", "27 Nov", "Deep depression"),
              ("2024-11-29T17:30", "29 Nov eve", "Cyclone forms"),
              ("2024-11-30T21:00", "30 Nov night", "Landfall near Puducherry"),
              ("2024-12-01T12:00", "1 Dec", "Extreme rain"),
              ("2024-12-02T12:00", "2 Dec", "River surge")),
    shelters=(("DEMO Govt School, Lawspet (Puducherry)", (11.958, 79.815), "605008", 400),
              ("DEMO Community Hall, Villianur", (11.918, 79.762), "605110", 300),
              ("DEMO College Hall, Villupuram", (11.952, 79.505), "605602", 500),
              ("DEMO Govt School, Thiruvandipuram (Cuddalore)", (11.792, 79.695), "607401", 400),
              ("DEMO Marriage Hall, Panruti", (11.776, 79.552), "607106", 350),
              ("DEMO Govt School, Tindivanam", (12.234, 79.655), "604001", 400)),
    tactical=True,
)

KERALA = Scenario(
    "kerala_2024", "Wayanad & Kerala Monsoon Deluge", "Wayanad landslides", "Jul 2024", "EXTREME", "landslide",
    (75.60, 10.90, 76.60, 11.90),
    "Extreme Western Ghats rain; landslides at Mundakkai and Chooralmala (Wayanad) and a Chaliyar river surge.",
    start="2024-07-25", end="2024-08-02", default_at="2024-07-29T21:00:00Z", declared_at="2024-07-29T06:00:00Z",
    zone=_box(75.60, 10.90, 76.60, 11.90),
    hazards=(Hazard("Mundakkai - Chooralmala landslide zone (approx.)", (11.470, 76.140), 1.5, 2.5, 0.95, "landslide"),
             Hazard("Chaliyar floodplain, Nilambur (approx.)", (11.280, 76.230), 3.0, 2.5, 0.75),
             Hazard("Lower Chaliyar, Mavoor - Feroke (approx.)", (11.230, 75.900), 3.0, 2.0, 0.60)),
    grid={"lat0": 10.9, "lat1": 11.9, "lon0": 75.6, "lon1": 76.6, "step": 0.2},
    rivers=(("Chaliyar (Mavoor)", (11.270, 75.930), "Chaliyar, which drains the Wayanad slopes"),
            ("Chaliyar (Nilambur)", (11.280, 76.230), "Chaliyar upstream, Nilambur"),
            ("Bharathapuzha (Kuttippuram)", (10.840, 76.030), "Bharathapuzha near Kuttippuram")),
    chapters=(("2024-07-28T12:00", "28 Jul", "Heavy rain"),
              ("2024-07-29T17:30", "29 Jul eve", "Extreme rain"),
              ("2024-07-30T02:00", "30 Jul 2 AM", "Landslides"),
              ("2024-07-30T12:00", "30 Jul", "Chaliyar surge"),
              ("2024-07-31T12:00", "31 Jul", "Rescue operations")),
    shelters=(("DEMO Govt School, Meppadi", (11.556, 76.135), "673577", 300),
              ("DEMO Town Hall, Kalpetta", (11.608, 76.083), "673121", 500),
              ("DEMO Govt School, Mananthavady", (11.801, 76.004), "670645", 400),
              ("DEMO College Hall, Sulthan Bathery", (11.665, 76.260), "673592", 400),
              ("DEMO Govt School, Manjeri", (11.120, 76.120), "676121", 400)),
    gauges=("chaliyar-mavoor", "periyar-aluva"),
    tactical=True,
)

ASSAM = Scenario(
    "assam_2024", "Assam Brahmaputra Floods", "Assam floods", "Jul 2024", "EXTREME", "flood",
    (90.50, 25.70, 95.60, 27.90),
    "Brahmaputra basin floods; Kaziranga, Dibrugarh, Morigaon and Dhemaji under water.",
    start="2024-06-25", end="2024-07-12", default_at="2024-07-04T06:00:00Z", declared_at="2024-07-01T00:00:00Z",
    zone=_box(90.50, 25.70, 95.60, 27.90),
    hazards=(Hazard("Kaziranga - Bokakhat floodplain (approx.)", (26.620, 93.400), 15.0, 6.0, 0.90),
             Hazard("Dibrugarh town (approx.)", (27.470, 94.900), 6.0, 4.0, 0.80),
             Hazard("Morigaon (approx.)", (26.250, 92.340), 10.0, 6.0, 0.85),
             Hazard("Dhemaji (approx.)", (27.480, 94.580), 8.0, 5.0, 0.80)),
    grid={"lat0": 25.7, "lat1": 27.9, "lon0": 90.5, "lon1": 95.5, "step": 0.5},
    rivers=(("Brahmaputra (Guwahati)", (26.190, 91.740), "Brahmaputra at Guwahati"),
            ("Brahmaputra (Neamatighat)", (26.850, 94.240), "Brahmaputra near Jorhat"),
            ("Brahmaputra (Dibrugarh)", (27.490, 94.910), "Brahmaputra at Dibrugarh")),
    chapters=(("2024-06-29T12:00", "29 Jun", "Rivers rising"),
              ("2024-07-02T12:00", "2 Jul", "Second flood wave"),
              ("2024-07-04T12:00", "4 Jul", "Kaziranga submerged"),
              ("2024-07-06T12:00", "6 Jul", "Peak window"),
              ("2024-07-09T12:00", "9 Jul", "Receding")),
    shelters=(("DEMO Relief Camp, Jorhat", (26.750, 94.203), "785001", 600),
              ("DEMO Relief Camp, Tezpur", (26.633, 92.800), "784001", 500),
              ("DEMO Relief Camp, Nagaon", (26.346, 92.684), "782001", 500),
              ("DEMO Relief Camp, Golaghat", (26.515, 93.960), "785621", 400),
              ("DEMO Relief Camp, Dispur", (26.140, 91.790), "781006", 600)),
    gauges=("brahmaputra-guwahati", "brahmaputra-dibrugarh"),
    tactical=True,
)

DANA = Scenario(
    "dana_2024", "Severe Cyclone Dana — Odisha Coast", "Cyclone Dana", "Oct 2024", "SEVERE", "cyclone",
    (85.80, 20.00, 87.50, 21.90),
    "Severe cyclonic storm crossing the Odisha coast between Bhitarkanika and Dhamra; coastal storm surge "
    "and heavy rain in Kendrapara, Bhadrak and Balasore.",
    storm="DANA 2024", ibtracs=("DANA", "2024"), start="2024-10-21", end="2024-10-27",
    default_at="2024-10-24T19:00:00Z", declared_at="2024-10-23T06:00:00Z",
    zone=_box(85.80, 20.00, 87.50, 21.90),
    hazards=(Hazard("Bhitarkanika - Dhamra coast (approx.)", (20.750, 86.950), 8.0, 10.0, 0.90, "surge"),
             Hazard("Kendrapara coastal belt (approx.)", (20.500, 86.750), 8.0, 6.0, 0.75, "surge"),
             Hazard("Bhadrak - Basudevpur coast (approx.)", (21.100, 86.820), 7.0, 6.0, 0.80, "surge"),
             Hazard("Balasore coast (approx.)", (21.450, 87.050), 6.0, 6.0, 0.60, "surge")),
    grid={"lat0": 20.0, "lat1": 21.75, "lon0": 85.8, "lon1": 87.3, "step": 0.25},
    rivers=(("Baitarani (Akhuapada)", (21.030, 86.380), "Baitarani river"),
            ("Brahmani (Jenapur)", (20.890, 86.020), "Brahmani river"),
            ("Mahanadi (Cuttack)", (20.470, 85.880), "Mahanadi at Cuttack"),
            ("Subarnarekha (Rajghat)", (21.760, 87.180), "Subarnarekha near Balasore")),
    chapters=(("2024-10-22T12:00", "22 Oct", "Depression"),
              ("2024-10-23T12:00", "23 Oct", "Cyclone Dana"),
              ("2024-10-24T17:30", "24 Oct eve", "Severe cyclone"),
              ("2024-10-25T01:30", "25 Oct 1:30 AM", "Landfall"),
              ("2024-10-25T17:30", "25 Oct eve", "Heavy rain inland")),
    shelters=(("DEMO Cyclone Shelter, Bhadrak", (21.055, 86.496), "756100", 500),
              ("DEMO Cyclone Shelter, Kendrapara", (20.500, 86.420), "754211", 500),
              ("DEMO Cyclone Shelter, Chandbali", (20.775, 86.740), "756133", 400),
              ("DEMO Cyclone Shelter, Rajnagar", (20.617, 86.690), "754225", 400),
              ("DEMO Cyclone Shelter, Balasore", (21.494, 86.933), "756001", 600)),
    gauges=("mahanadi-cuttack",),
    tactical=True,
)

SCENARIOS: tuple[Scenario, ...] = (LIVE, MICHAUNG, FENGAL, KERALA, ASSAM, DANA)
BY_ID = {s.id: s for s in SCENARIOS}
ARCHIVE = tuple(s for s in SCENARIOS if s.id != "live")
