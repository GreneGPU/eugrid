"""Terminals to log, and names for other places where tankers stop.

Boxes are (south, north, west, east), drawn around the quays where tankers moor. The Danish list
follows the ports with most liquid bulk in the state's port atlas (2018-2022 averages):
https://www.trm.dk/media/m1fmf1gi/havneatlas.pdf
"""

TERMINALS = {
    "Kalundborg": (55.655, 55.682, 11.075, 11.110),
    "Fredericia": (55.545, 55.572, 9.715, 9.780),
    "Stigsnæs": (55.190, 55.220, 11.230, 11.290),
    "Copenhagen (Prøvestenen)": (55.668, 55.692, 12.620, 12.650),
    "Aabenraa and Ensted": (55.010, 55.050, 9.410, 9.450),
    "Aarhus": (56.138, 56.162, 10.205, 10.250),
    "Aalborg": (57.035, 57.075, 9.920, 10.060),
}

# Approximate centres, used only to say which known place a stop was near.
PLACES = {
    "Gothenburg": (57.69, 11.85),
    "Brofjorden (Lysekil)": (58.35, 11.42),
    "Stenungsund": (58.08, 11.81),
    "Halmstad": (56.65, 12.85),
    "Helsingborg": (56.03, 12.69),
    "Malmö": (55.62, 13.00),
    "Trelleborg": (55.37, 13.15),
    "Karlshamn": (56.16, 14.86),
    "Skagen": (57.72, 10.60),
    "Frederikshavn": (57.43, 10.55),
    "Hirtshals": (57.60, 9.97),
    "Esbjerg": (55.47, 8.43),
    "Rønne": (55.10, 14.69),
    "Nyborg": (55.30, 10.79),
    "Odense (Lindø)": (55.47, 10.54),
    "Grenaa": (56.41, 10.93),
    "Randers": (56.46, 10.05),
    "Vejle": (55.71, 9.55),
    "Studstrup": (56.25, 10.35),
    "Svendborg": (55.06, 10.62),
    "Gedser": (54.57, 11.93),
    "Nykøbing Falster": (54.76, 11.87),
    "Kiel": (54.35, 10.15),
    "Brunsbüttel": (53.89, 9.15),
    "Hamburg": (53.53, 9.93),
    "Rostock": (54.15, 12.10),
    "Lübeck": (53.93, 10.85),
    "Slagen (Tønsberg)": (59.32, 10.52),
    "Fredrikstad": (59.20, 10.95),
    "Oslo": (59.90, 10.74),
    "Mongstad": (60.81, 5.03),
    "Swinoujscie": (53.91, 14.26),
    "Gdansk": (54.38, 18.68),
}
NEAR_KM = 7
