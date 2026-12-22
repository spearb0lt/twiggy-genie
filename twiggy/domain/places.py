"""The six cities Twiggy serves, with a few well-known localities for the address picker.

Coordinates are approximate locality centres; users can also share their exact location.
"""

from datetime import timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))  # India has one time zone and no daylight saving

CITIES: dict[str, dict[str, tuple[float, float]]] = {
    "Bengaluru": {
        "MG Road": (12.9756, 77.6068), "Koramangala": (12.9352, 77.6245), "Indiranagar": (12.9784, 77.6408),
        "Jayanagar": (12.9308, 77.5838), "Malleshwaram": (13.0031, 77.5643),
    },
    "Mumbai": {
        "Bandra": (19.0596, 72.8295), "Andheri": (19.1136, 72.8697), "Kurla": (19.0726, 72.8845),
        "Powai": (19.1176, 72.9060), "Dadar": (19.0178, 72.8478),
    },
    "Delhi": {
        "Connaught Place": (28.6315, 77.2167), "Karol Bagh": (28.6519, 77.1909), "Lajpat Nagar": (28.5677, 77.2433),
        "Civil Lines": (28.6814, 77.2226), "Hauz Khas": (28.5494, 77.2001),
    },
    "Hyderabad": {
        "Abids": (17.3930, 78.4730), "Banjara Hills": (17.4156, 78.4347), "Secunderabad": (17.4399, 78.4983),
        "Charminar": (17.3616, 78.4747), "Ameerpet": (17.4375, 78.4483),
    },
    "Chennai": {
        "Egmore": (13.0732, 80.2609), "T. Nagar": (13.0418, 80.2341), "Mylapore": (13.0368, 80.2676),
        "Anna Nagar": (13.0850, 80.2101), "Perambur": (13.1210, 80.2326),
    },
    "Pune": {
        "Shivajinagar": (18.5308, 73.8475), "Koregaon Park": (18.5362, 73.8940), "Hadapsar": (18.5089, 73.9260),
        "Kothrud": (18.5074, 73.8077), "Camp": (18.5122, 73.8860),
    },
}  # fmt: skip
_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai", "poona": "Pune"}


def find_city(raw: str) -> str | None:
    key = raw.strip().lower()
    return _ALIASES.get(key) or next((c for c in CITIES if c.lower() == key), None)


def default_area(city: str) -> tuple[str, tuple[float, float]]:
    return next(iter(CITIES[city].items()))
