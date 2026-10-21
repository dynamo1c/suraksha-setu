"""What the live demo needs to play each past disaster as if it were happening now (services/demo.py):
where people live, the flood / landslide / surge zones an official would draw, the rescue teams, the
time of the warning, the places the real phones pretend to be. Pure data, no database.

Every area is a city-scale tactical focus inside the disaster's region (core/scenarios.py), like
Chennai for Michaung. Zones, homes and team bases are APPROXIMATE demo values drawn around real places.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

LatLon = tuple[float, float]


@dataclass(frozen=True)
class Zone:
    name: str
    center: LatLon
    rx_km: float
    ry_km: float
    severity: float
    kind: str = "flood"                 # flood | landslide | surge
    sos_after_h: float = 9.0            # when the households who stayed here start pressing SOS


@dataclass(frozen=True)
class HomeArea:
    name: str
    center: LatLon
    spread_km: float
    share: float
    pincode: str


@dataclass(frozen=True)
class DemoSpec:
    scenario: str
    warning_at: datetime                # the replay starts here: forecast in, nothing declared yet
    bbox: tuple[float, float, float, float]          # south, west, north, east (tactical focus)
    zones: tuple[Zone, ...]
    homes: tuple[HomeArea, ...]
    teams: tuple[tuple[str, str, int, LatLon], ...]  # name, kind, seats, base
    victim_place: LatLon                # the real victim phone's demo location (inside the worst zone)
    victim_label: str
    real_team_base: LatLon              # team "Alpha" (the real rescue phone) waits here
    team_label: str
    replay_from: datetime               # the replay window (SMS log / outbox stamped in it)
    replay_to: datetime
    outage_zone: str                    # the zone whose data network dies (apps fall back to SMS)
    outage_after_h: float
    language: str
    female: tuple[str, ...]
    male: tuple[str, ...]
    families: tuple[str, ...]
    initials: str = "ABCDGJKMNPRSTV"
    people: int = 500
    # official shelters when the directory (OpenStreetMap) has too few named buildings in the area
    shelters: tuple[tuple[str, LatLon, str, int], ...] = ()
    # unregistered feature phones that text the gateway: (hours after the declaration, text)
    feature_texts: tuple[tuple[float, str], ...] = ()
    sos_texts: tuple[str, ...] = ("water rising", "trapped", "water rising", "medical")
    team_kinds_note: str = "NDRF boats, fire, ambulance, supply"
    declare_name: str = "Cyclone Michaung - Chennai"    # what the warning card suggests to declare
    declare_kind: str = "cyclone"
    sensor: tuple[str, str, LatLon] = ("DEMO-SN1", "Velachery Main Rd subway (demo node)", (12.9878, 80.22307))
    # forecast severity that makes the warning card recommend a boundary. The rain / river model alone
    # underrates terrain it cannot see (steep slopes, a floodplain, a surge coast): lower there.
    warn_threshold: float = 0.4
    terrain_note: str = ""
    merge_parts: bool = False           # danger zones far apart (a coast): one boundary around all of them
    min_shelters: int = 3               # the recommended boundary takes in at least this many official shelters


def _utc(*a) -> datetime:
    return datetime(*a, tzinfo=timezone.utc)


TAMIL_F = ("Lakshmi", "Priya", "Kavitha", "Meena", "Divya", "Anitha", "Revathi", "Sangeetha", "Deepa", "Saranya", "Malar",
           "Selvi", "Gowri", "Nithya", "Janani", "Bhavani", "Kalaivani", "Shanthi", "Vasuki", "Ramya", "Ayesha", "Fathima",
           "Mary", "Jency")
TAMIL_M = ("Karthik", "Suresh", "Ramesh", "Murugan", "Senthil", "Arun", "Vignesh", "Prakash", "Mani", "Rajesh", "Kumar",
           "Saravanan", "Balaji", "Ganesh", "Dinesh", "Velu", "Anand", "Siva", "Raja", "Selvam", "Imran", "Abdul", "John", "Joseph")
TAMIL_FAM = ("Raman", "Krishnan", "Subramanian", "Pillai", "Nadar", "Mudaliar", "Iyer", "Basha", "Fernando", "Reddy")


def _feature(pins: tuple[str, str, str], landslide: bool = False) -> tuple[tuple[float, str], ...]:
    a, b, c = pins
    return ((3.0, f"SHELTER {a}"), (3.6, f"HELP {a} water in house 2 old people"), (5.1, "SAFE"),
            (6.6, f"HELP {b} {'house buried 3 people' if landslide else 'roof 4 people'}"), (7.2, f"SHELTER {b}"),
            (8.1, f"HELP {b} baby fever no {'road' if landslide else 'boat'}"), (9.3, "STATUS"),
            (10.4, f"HELP {c} wall fell 1 injured"))


MICHAUNG = DemoSpec(
    "michaung_2023", _utc(2023, 12, 3, 2, 30), (12.75, 79.95, 13.30, 80.40),
    zones=(
        Zone("Velachery (approx.)", (12.977, 80.218), 1.4, 1.2, 0.90, sos_after_h=3.2),
        Zone("Pallikaranai marsh & neighbourhood (approx.)", (12.940, 80.210), 1.6, 1.7, 0.90, sos_after_h=6.4),
        Zone("Madipakkam (approx.)", (12.963, 80.200), 1.0, 0.9, 0.80, sos_after_h=6.4),
        Zone("Mudichur (approx.)", (12.915, 80.072), 1.3, 1.1, 0.85),
        Zone("Tambaram - West Tambaram low areas (approx.)", (12.925, 80.110), 1.5, 1.0, 0.70),
        Zone("Perumbakkam (approx.)", (12.895, 80.197), 1.3, 1.1, 0.75),
        Zone("Manali / Ennore creek (approx.)", (13.167, 80.265), 1.6, 1.4, 0.80),
    ),
    homes=(
        HomeArea("Velachery", (12.978, 80.218), 1.5, 0.15, "600042"), HomeArea("Pallikaranai", (12.938, 80.208), 1.6, 0.10, "600100"),
        HomeArea("Madipakkam", (12.962, 80.199), 1.1, 0.08, "600091"), HomeArea("Mudichur", (12.915, 80.072), 1.3, 0.06, "600048"),
        HomeArea("Tambaram", (12.925, 80.115), 1.6, 0.07, "600045"), HomeArea("Perumbakkam", (12.896, 80.198), 1.3, 0.05, "600100"),
        HomeArea("Manali", (13.166, 80.262), 1.6, 0.06, "600068"), HomeArea("Adambakkam", (12.990, 80.205), 1.0, 0.05, "600088"),
        HomeArea("Guindy", (13.010, 80.215), 1.2, 0.05, "600032"), HomeArea("T Nagar", (13.040, 80.234), 1.3, 0.06, "600017"),
        HomeArea("Saidapet", (13.022, 80.222), 1.0, 0.05, "600015"), HomeArea("Chromepet", (12.951, 80.143), 1.3, 0.05, "600044"),
        HomeArea("Medavakkam", (12.918, 80.192), 1.2, 0.05, "600100"), HomeArea("Thoraipakkam", (12.940, 80.236), 1.0, 0.04, "600097"),
        HomeArea("Kolathur", (13.122, 80.212), 1.2, 0.04, "600099"),
    ),
    teams=(("NDRF Boat 1", "boat", 8, (12.990, 80.220)), ("NDRF Boat 2", "boat", 8, (12.945, 80.200)),
           ("Fire & Rescue Boat 3", "boat", 6, (12.925, 80.100)), ("TNFRS Rescue Van", "vehicle", 10, (13.008, 80.212)),
           ("108 Ambulance A", "medical", 4, (12.982, 80.230)), ("Relief Supply Truck", "supply", 2, (13.020, 80.225))),
    victim_place=(12.9745, 80.2205), victim_label="Velachery", real_team_base=(13.0105, 80.2135), team_label="Guindy",
    replay_from=_utc(2023, 11, 25), replay_to=_utc(2023, 12, 15),
    outage_zone="Pallikaranai", outage_after_h=6.17, language="ta",
    female=TAMIL_F, male=TAMIL_M, families=TAMIL_FAM,
    feature_texts=_feature(("600042", "600100", "600091")),
)

FENGAL = DemoSpec(
    "fengal_2024", _utc(2024, 11, 30, 2, 30), (11.70, 79.70, 12.02, 79.88),
    zones=(
        Zone("Krishna Nagar - Puducherry low areas (approx.)", (11.935, 79.813), 1.2, 1.0, 0.90, sos_after_h=10.5),
        Zone("Ariyankuppam river banks (approx.)", (11.895, 79.806), 1.2, 1.0, 0.85, sos_after_h=11.5),
        Zone("Villianur - Sankarabarani banks (approx.)", (11.916, 79.764), 1.3, 1.1, 0.80, sos_after_h=12.5),
        Zone("Cuddalore old town - Gadilam (approx.)", (11.745, 79.765), 1.4, 1.1, 0.85, sos_after_h=12.0),
        Zone("Thenpennai bank, Cuddalore north (approx.)", (11.776, 79.770), 1.2, 1.0, 0.75),
        Zone("Lawspet - Muthialpet low areas (approx.)", (11.956, 79.824), 1.0, 0.9, 0.70),
    ),
    homes=(
        HomeArea("Puducherry town", (11.934, 79.830), 1.2, 0.14, "605001"), HomeArea("Muthialpet", (11.950, 79.830), 1.0, 0.08, "605003"),
        HomeArea("Lawspet", (11.958, 79.815), 1.0, 0.08, "605008"), HomeArea("Krishna Nagar", (11.937, 79.812), 0.9, 0.09, "605008"),
        HomeArea("Villianur", (11.917, 79.762), 1.3, 0.08, "605110"), HomeArea("Ariyankuppam", (11.897, 79.808), 1.0, 0.08, "605007"),
        HomeArea("Mudaliarpet", (11.920, 79.818), 1.0, 0.08, "605004"), HomeArea("Reddiarpalayam", (11.935, 79.795), 1.0, 0.06, "605010"),
        HomeArea("Cuddalore Old Town", (11.745, 79.765), 1.3, 0.10, "607001"), HomeArea("Cuddalore New Town", (11.760, 79.750), 1.2, 0.07, "607002"),
        HomeArea("Thirupapuliyur", (11.752, 79.745), 1.0, 0.06, "607002"), HomeArea("Bahour", (11.808, 79.750), 1.0, 0.05, "607402"),
    ),
    teams=(("NDRF Boat 1", "boat", 8, (11.935, 79.825)), ("NDRF Boat 2", "boat", 8, (11.755, 79.760)),
           ("Fire & Rescue Boat 3", "boat", 6, (11.915, 79.775)), ("PDY Fire Rescue Van", "vehicle", 10, (11.945, 79.815)),
           ("108 Ambulance A", "medical", 4, (11.930, 79.822)), ("Relief Supply Truck", "supply", 2, (11.950, 79.800))),
    victim_place=(11.9370, 79.8140), victim_label="Krishna Nagar, Puducherry", real_team_base=(11.9460, 79.8010), team_label="Reddiarpalayam",
    replay_from=_utc(2024, 11, 22), replay_to=_utc(2024, 12, 6),
    outage_zone="Ariyankuppam", outage_after_h=12.0, language="ta",
    female=TAMIL_F, male=TAMIL_M, families=TAMIL_FAM,
    feature_texts=_feature(("605008", "607001", "605110")),
    declare_name="Cyclone Fengal - Puducherry & Cuddalore",
    sensor=("DEMO-FNG1", "Ariyankuppam bridge (demo node)", (11.8970, 79.8120)),
)

KERALA = DemoSpec(
    "kerala_2024", _utc(2024, 7, 29, 12, 30), (11.45, 76.02, 11.66, 76.22),
    zones=(
        Zone("Mundakkai landslide zone (approx.)", (11.484, 76.147), 0.9, 1.3, 0.95, "landslide", sos_after_h=7.2),
        Zone("Chooralmala (approx.)", (11.472, 76.129), 0.9, 0.8, 0.95, "landslide", sos_after_h=7.4),
        Zone("Punchirimattam (approx.)", (11.495, 76.158), 0.7, 0.7, 0.85, "landslide", sos_after_h=7.0),
        Zone("Attamala (approx.)", (11.462, 76.112), 0.8, 0.8, 0.75, "landslide", sos_after_h=8.5),
        Zone("Meppadi low areas (approx.)", (11.553, 76.132), 0.9, 0.8, 0.60, sos_after_h=10.0),
    ),
    homes=(
        HomeArea("Mundakkai", (11.485, 76.148), 0.8, 0.13, "673577"), HomeArea("Chooralmala", (11.473, 76.130), 0.8, 0.13, "673577"),
        HomeArea("Punchirimattam", (11.496, 76.158), 0.6, 0.05, "673577"), HomeArea("Attamala", (11.463, 76.113), 0.7, 0.05, "673577"),
        HomeArea("Meppadi", (11.556, 76.135), 1.0, 0.17, "673577"), HomeArea("Kalpetta", (11.608, 76.083), 1.2, 0.21, "673121"),
        HomeArea("Muttil", (11.640, 76.060), 0.9, 0.08, "673122"), HomeArea("Chundale", (11.580, 76.060), 0.9, 0.09, "673123"),
        HomeArea("Vythiri", (11.548, 76.035), 0.8, 0.09, "673576"),
    ),
    teams=(("NDRF Rescue Team 1", "foot", 10, (11.556, 76.135)), ("NDRF Rescue Team 2", "foot", 10, (11.520, 76.138)),
           ("Army Engineer Unit", "vehicle", 12, (11.608, 76.083)), ("Fire & Rescue Van", "vehicle", 8, (11.560, 76.130)),
           ("108 Ambulance A", "medical", 4, (11.600, 76.085)), ("Relief Supply Truck", "supply", 2, (11.610, 76.080))),
    victim_place=(11.4735, 76.1310), victim_label="Chooralmala, Wayanad", real_team_base=(11.5560, 76.1350), team_label="Meppadi",
    replay_from=_utc(2024, 7, 22), replay_to=_utc(2024, 8, 5),
    outage_zone="Mundakkai", outage_after_h=7.0, language="ml",
    female=("Anjali", "Sreeja", "Lakshmi", "Divya", "Remya", "Sneha", "Fathima", "Shabna", "Mary", "Aswathy", "Bindu", "Jisha",
            "Sumi", "Ramla", "Shilpa", "Asha"),
    male=("Rajesh", "Biju", "Shaji", "Anoop", "Arun", "Vishnu", "Muhammed", "Ashraf", "Jose", "Thomas", "Sajeev", "Manoj",
          "Rahul", "Nishad", "Faisal", "Babu"),
    families=("Nair", "Menon", "Kurian", "Varghese", "Haji", "Kutty", "Pillai", "Thomas", "Chacko", "Panicker"),
    feature_texts=_feature(("673577", "673577", "673121"), landslide=True),
    sos_texts=("trapped", "house buried", "trapped", "medical"),
    team_kinds_note="NDRF teams on foot, Army engineers, ambulance, supply",
    warn_threshold=0.3, terrain_note="landslide-prone slopes: warning from MODERATE-HIGH rain",
    declare_name="Landslides - Wayanad (Meppadi)", declare_kind="landslide",
    sensor=("DEMO-WYD1", "Chooralmala bridge, Punnappuzha (demo node)", (11.4770, 76.1330)),
)

ASSAM = DemoSpec(
    "assam_2024", _utc(2024, 7, 1, 2, 30), (27.40, 94.82, 27.53, 95.02),
    zones=(
        Zone("Mohanaghat - Maijan, Brahmaputra bank (approx.)", (27.494, 94.878), 1.2, 0.8, 0.90, sos_after_h=5.0),
        Zone("Dibrugarh town low areas (approx.)", (27.478, 94.905), 1.4, 1.0, 0.85, sos_after_h=7.0),
        Zone("Chowkidinghee - Thana Charali (approx.)", (27.471, 94.919), 1.0, 0.8, 0.80, sos_after_h=8.0),
        Zone("Jalan Nagar (approx.)", (27.466, 94.895), 0.9, 0.7, 0.75, sos_after_h=9.0),
        Zone("Lahowal low lands (approx.)", (27.440, 94.985), 1.2, 1.0, 0.65),
    ),
    homes=(
        HomeArea("Dibrugarh town", (27.478, 94.905), 1.2, 0.24, "786001"), HomeArea("Chowkidinghee", (27.472, 94.918), 0.8, 0.12, "786001"),
        HomeArea("Jalan Nagar", (27.466, 94.895), 0.8, 0.10, "786005"), HomeArea("Mohanaghat", (27.494, 94.878), 0.8, 0.10, "786001"),
        HomeArea("Milan Nagar", (27.462, 94.925), 0.8, 0.10, "786003"), HomeArea("Lahowal", (27.440, 94.985), 1.2, 0.12, "786010"),
        HomeArea("Khanikar", (27.455, 94.935), 0.9, 0.10, "786004"), HomeArea("Graham Bazar", (27.483, 94.920), 0.7, 0.12, "786001"),
    ),
    teams=(("SDRF Boat 1", "boat", 8, (27.478, 94.900)), ("SDRF Boat 2", "boat", 8, (27.466, 94.920)),
           ("NDRF Boat 3", "boat", 8, (27.446, 94.975)), ("Fire & Emergency Van", "vehicle", 10, (27.475, 94.915)),
           ("108 Ambulance A", "medical", 4, (27.470, 94.905)), ("Relief Supply Truck", "supply", 2, (27.460, 94.930))),
    victim_place=(27.4660, 94.8960), victim_label="Jalan Nagar, Dibrugarh", real_team_base=(27.4750, 94.9120), team_label="Dibrugarh town",
    replay_from=_utc(2024, 6, 22), replay_to=_utc(2024, 7, 15),
    outage_zone="Mohanaghat", outage_after_h=6.0, language="as",
    female=("Anjali", "Pranita", "Rimpi", "Nilakshi", "Barnali", "Jyoti", "Momi", "Rupa", "Dipali", "Gitanjali", "Rumi", "Sabina",
            "Mamoni", "Pallavi", "Kakoli", "Juri"),
    male=("Pranjal", "Bikash", "Dhruba", "Rupam", "Hemanta", "Manoj", "Pankaj", "Bhaskar", "Dipankar", "Jayanta", "Abdul",
          "Rahul", "Nayan", "Biren", "Kishore", "Utpal"),
    families=("Gogoi", "Bora", "Saikia", "Baruah", "Das", "Phukan", "Hazarika", "Konwar", "Ali", "Dutta"),
    shelters=(("Dibrugarh Govt Boys HS School", (27.4805, 94.9120), "786001", 500),
              ("DHSK College Auditorium", (27.4790, 94.9050), "786001", 600),
              ("Dibrugarh University Hall", (27.4520, 94.8960), "786004", 800),
              ("Relief Camp, Lahowal HS School", (27.4330, 94.9930), "786010", 300),
              ("Relief Camp, Khanikar Higher Secondary School", (27.4560, 94.9400), "786004", 400),
              ("Relief Camp, Milan Nagar School", (27.4600, 94.9280), "786003", 300),
              ("Relief Camp, Graham Bazar Community Hall", (27.4850, 94.9230), "786001", 250),
              ("Relief Camp, Chowkidinghee Field Hall", (27.4700, 94.9180), "786001", 300)),
    feature_texts=_feature(("786001", "786005", "786010")),
    team_kinds_note="SDRF / NDRF boats, fire, ambulance, supply",
    warn_threshold=0.3, terrain_note="Brahmaputra floodplain: warning from MODERATE-HIGH rain",
    declare_name="Brahmaputra floods - Dibrugarh", declare_kind="flood",
    sensor=("DEMO-DIB1", "AT Road, Chowkidinghee (demo node)", (27.4740, 94.9150)),
)

DANA = DemoSpec(
    "dana_2024", _utc(2024, 10, 24, 2, 30), (20.70, 86.45, 21.15, 86.98),
    zones=(
        Zone("Dhamra port & villages (approx.)", (20.795, 86.925), 2.0, 1.8, 0.90, "surge", sos_after_h=17.5),
        Zone("Chandbali - Baitarani mouth (approx.)", (20.775, 86.745), 1.8, 1.5, 0.85, "surge", sos_after_h=18.0),
        Zone("Basudevpur coast (approx.)", (21.115, 86.735), 2.0, 1.6, 0.80, "surge", sos_after_h=18.5),
        Zone("Talachua - Bhitarkanika edge (approx.)", (20.725, 86.855), 1.8, 1.5, 0.85, "surge", sos_after_h=17.8),
        Zone("Bhadrak town low areas (approx.)", (21.055, 86.505), 1.2, 1.0, 0.60, sos_after_h=20.0),
    ),
    homes=(
        HomeArea("Dhamra", (20.795, 86.925), 1.5, 0.14, "756171"), HomeArea("Chandbali", (20.775, 86.745), 1.4, 0.16, "756133"),
        HomeArea("Basudevpur", (21.115, 86.735), 1.6, 0.14, "756125"), HomeArea("Bhadrak", (21.055, 86.500), 1.6, 0.22, "756100"),
        HomeArea("Dhamnagar", (20.915, 86.465), 1.2, 0.09, "756117"), HomeArea("Tihidi", (20.990, 86.620), 1.0, 0.09, "756130"),
        HomeArea("Talachua", (20.725, 86.850), 1.0, 0.08, "754225"), HomeArea("Kasia", (20.840, 86.875), 1.0, 0.08, "756171"),
    ),
    teams=(("ODRAF Boat 1", "boat", 8, (20.780, 86.750)), ("ODRAF Boat 2", "boat", 8, (20.800, 86.905)),
           ("NDRF Boat 3", "boat", 8, (21.110, 86.740)), ("Fire Service Van", "vehicle", 10, (21.055, 86.500)),
           ("108 Ambulance A", "medical", 4, (20.780, 86.735)), ("Relief Supply Truck", "supply", 2, (20.920, 86.470))),
    victim_place=(20.7760, 86.7440), victim_label="Chandbali", real_team_base=(20.7900, 86.7300), team_label="Chandbali",
    replay_from=_utc(2024, 10, 18), replay_to=_utc(2024, 10, 30),
    outage_zone="Dhamra", outage_after_h=17.0, language="or",
    female=("Sasmita", "Puspa", "Laxmi", "Sabita", "Mamata", "Rashmi", "Jyotsna", "Sunita", "Pramila", "Gitanjali", "Bijayalaxmi",
            "Nirupama", "Kabita", "Sanjukta", "Pinki", "Sujata"),
    male=("Prasanta", "Bikash", "Sanjay", "Manoj", "Debasis", "Ranjan", "Subrat", "Ashok", "Pradeep", "Bijay", "Niranjan",
          "Sarat", "Ramesh", "Prakash", "Santosh", "Akshaya"),
    families=("Das", "Behera", "Sahoo", "Nayak", "Mohanty", "Jena", "Rout", "Panda", "Mallick", "Swain"),
    shelters=(("Multipurpose Cyclone Shelter, Dhamra", (20.8000, 86.9150), "756171", 600),
              ("Multipurpose Cyclone Shelter, Kasia", (20.8350, 86.8800), "756171", 500),
              ("Multipurpose Cyclone Shelter, Chandbali", (20.7720, 86.7350), "756133", 600),
              ("Multipurpose Cyclone Shelter, Talachua", (20.7300, 86.8450), "754225", 500),
              ("Multipurpose Cyclone Shelter, Basudevpur", (21.1200, 86.7250), "756125", 600),
              ("Multipurpose Cyclone Shelter, Tihidi", (20.9900, 86.6150), "756130", 500),
              ("Multipurpose Cyclone Shelter, Dhamnagar", (20.9180, 86.4700), "756117", 500),
              ("Govt High School, Bhadrak", (21.0580, 86.4950), "756100", 700),
              ("Multipurpose Cyclone Shelter, Ratanpur", (20.8900, 86.7900), "756133", 400),
              ("Multipurpose Cyclone Shelter, Aradi", (20.9600, 86.7300), "756130", 400)),
    feature_texts=_feature(("756133", "756171", "756125")),
    team_kinds_note="ODRAF / NDRF boats, fire, ambulance, supply",
    warn_threshold=0.3, terrain_note="storm-surge coast: warning before the rain peaks", merge_parts=True,
    declare_name="Cyclone Dana - Bhadrak & Kendrapara coast",
    sensor=("DEMO-DNA1", "Chandbali - Baitarani bank (demo node)", (20.7760, 86.7480)),
)

SPECS: dict[str, DemoSpec] = {s.scenario: s for s in (MICHAUNG, FENGAL, KERALA, ASSAM, DANA)}


def for_scenario(sid: Optional[str]) -> DemoSpec:
    """The demo of this scenario (Michaung for the live monitor / anything unknown)."""
    return SPECS.get(sid or "", MICHAUNG)
