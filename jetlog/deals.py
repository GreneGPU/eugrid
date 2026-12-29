"""The mergers, the buyers' jets and the head offices.

The list of deals and the settings were fixed before any flight was looked at. Rule: a signed takeover
worth $2bn or more, announced October 2023 to June 2026, head offices at least 250 km apart, and a
buyer with jets registered in its own name in a 2024 or late-2026 copy of the registry.

One correction since: N8CB is Huntington's today but was Cadence Bank's, the target's, until the
merger, so it is left out. That leaves Huntington with no jet of its own to test.
"""

WINDOW, BASELINE, RADIUS_KM = 60, 300, 50

# buyer: (owner name to expect in the registry on the day, hex codes of its jets)
BUYERS = {
    "Chevron": ("CHEVRON", "A15DE5 A16534 A16AAD AC2D52"),
    "Johnson & Johnson": (
        "JOHNSON & JOHNSON",
        "A175B1 A31E60 A4AD69 A7C64D AAE2A5 ADF445 A63AB8 A7C807",
    ),
    "Union Pacific": ("UNION PACIFIC", "AB9085 AB943C AB97F3"),
    "Huntington": ("HUNTINGTON", "A63F2C"),
    "Fifth Third": ("FIFTH THIRD", "A10C3E A2998D"),
    "PNC": ("PNC", "A3323B A4DBE4 A66CEA A6EAD5 ABAF1C ABC566 A97C63"),
    "Walmart": (
        "WAL-?MART",
        "A0C82F A0EF95 A11921 A57061 A5707C ADC192 A14C0F A1B489 A35217 A4B8D1 A5719F A58501 A6512C AA0602 AA4A1A AAE955 ADD498",
    ),
    "NextEra": ("NEXTERA|FLORIDA POWER", "A345A0 A5BFE9 A774B7 AB7EA8"),
    "Martin Marietta": ("MARTIN MARIETTA", "A4BC9C"),
    "Constellation Energy": ("CONSTELLATION ENERGY", "A5F06E A5F7DC A5FF1A"),
    "ONEOK": ("ONEOK", "A32038 A347B7"),
    "Gallagher": ("GALLAGHER", "A172FC A65F7F A8EBE0 ACAA86 ACD832"),
    "Brown & Brown": ("BROWN & BROWN", "A48E09 A491C0 A4992E"),
    "Stryker": ("STRYKER", "A500E9 A68A81 A82A63"),
    "Quikrete": ("QUIKRETE", "A2CF5C A63F08 A6FE73 A55ADA A635DA AC708D"),
    "WM": ("WM CORP|WASTE MANAGEMENT", "A8E526 A8E8DD A8EC94"),
    "Lowe's": ("LOWE", "A54941 A39473 A6FE0F"),
    "Dick's": ("DSG|DICK", "A3D042 A73627 A7E1A1 A9966F A2CE5C"),
    "IBM": ("INTERNATIONAL BUSINESS|IBM", "AA9244 AAB8CD AAB97C"),
}

CITIES = {
    "New York": (40.756, -73.98),
    "Santa Clara": (37.383, -121.977),
    "Atlanta": (33.772, -84.387),
    "Houston": (29.758, -95.369),
    "Tupelo": (34.258, -88.703),
    "Dallas": (32.788, -96.799),
    "Denver": (39.745, -104.99),
    "Lakewood CO": (39.72, -105.13),
    "Irvine": (33.66, -117.75),
    "Richmond": (37.537, -77.436),
    "Fort Worth": (32.75, -97.34),
    "Orlando (Lake Mary)": (28.759, -81.318),
    "Boston": (42.36, -71.057),
    "Chicago (Bannockburn)": (42.193, -87.866),
    "Santa Ana": (33.745, -117.868),
    "San Francisco": (37.789, -122.397),
    "Mountain View": (37.386, -122.084),
}

# buyer, target, announced, where the target has its head office
DEALS = [
    ("Chevron", "Hess", "2023-10-23", ["New York"]),
    ("Walmart", "Vizio", "2024-02-20", ["Irvine"]),
    ("Johnson & Johnson", "Shockwave Medical", "2024-04-05", ["Santa Clara"]),
    ("IBM", "HashiCorp", "2024-04-24", ["San Francisco"]),
    ("WM", "Stericycle", "2024-06-03", ["Chicago (Bannockburn)"]),
    ("ONEOK", "EnLink", "2024-08-28", ["Dallas"]),
    ("Quikrete", "Summit Materials", "2024-11-25", ["Denver"]),
    ("Gallagher", "AssuredPartners", "2024-12-09", ["Orlando (Lake Mary)"]),
    ("Stryker", "Inari Medical", "2025-01-06", ["Irvine"]),
    ("Constellation Energy", "Calpine", "2025-01-10", ["Houston"]),
    ("Dick's", "Foot Locker", "2025-05-15", ["New York"]),
    ("Brown & Brown", "Accession", "2025-06-10", ["Boston"]),
    ("Union Pacific", "Norfolk Southern", "2025-07-29", ["Atlanta"]),
    ("Lowe's", "Foundation Building Materials", "2025-08-20", ["Santa Ana"]),
    ("PNC", "FirstBank", "2025-09-08", ["Lakewood CO"]),
    ("Fifth Third", "Comerica", "2025-10-06", ["Dallas"]),
    ("Huntington", "Cadence Bank", "2025-10-27", ["Houston", "Tupelo"]),
    ("IBM", "Confluent", "2025-12-08", ["Mountain View"]),
    ("NextEra", "Dominion Energy", "2026-05-18", ["Richmond"]),
    ("Martin Marietta", "Lhoist North America", "2026-06-29", ["Fort Worth"]),
]
