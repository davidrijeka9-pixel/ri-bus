import csv, io, json, math, os, re, time, urllib.request
API = "https://data.rijeka.hr/api/3/action/package_show?id=at-vozni-redovi"
DAYS = {"radni": "radni", "subota": "subota", "nedjelja": "nedjelja"}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "rijeka-bus"})
    return urllib.request.urlopen(req, timeout=120).read().decode("utf-8-sig", "replace")

def rows(url):
    text = get(url).strip()
    if text[0] in "[{":
        data = json.loads(text)
        return data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))
    delim = max(";,\t", key=text.split("\n")[0].count)
    return list(csv.DictReader(io.StringIO(text), delimiter=delim))

def num(v): return float(str(v).replace(",", "."))

def km(a, b):
    return 111 * math.hypot(a[0] - b[0], (a[1] - b[1]) * 0.7)

def build(data):
    stops, trips = {}, {}
    for r in data:
        t = re.search(r"(\d{1,2}):(\d{2})", str(r.get("Polazak", "")))
        try:
            x, y = num(r["GpsX"]), num(r["GpsY"])
            order = int(num(r["RedniBrojStanice"]))
        except (KeyError, ValueError):
            continue
        if not t or not x or not y:
            continue
        sid = str(r["StanicaId"])
        stops[sid] = [r["Naziv"], max(x, y), min(x, y)]
        trip = trips.setdefault(str(r["PolazakId"]), {"l": str(r["BrojLinije"]), "n": r.get("NazivVarijanteLinije", ""), "s": {}})
        trip["s"][order] = (sid, int(t[1]) * 60 + int(t[2]))
    out = []
    for trip in trips.values():
        seq = [trip["s"][k] for k in sorted(trip["s"])]
        if len(seq) < 2:
            continue
        est = len({m for _, m in seq}) == 1  # only the start time is known
        res, now, prev = [], seq[0][1], None
        for sid, m in seq:
            if prev:
                if est:  # ~20 km/h, road ~30% longer than a straight line, 20 s per stop
                    now += km(stops[prev][1:], stops[sid][1:]) * 1.3 / 20 * 60 + 0.33
                else:
                    while m < now - 720: m += 1440
                    now = max(now, m)
            res.append([sid, round(now, 1)])
            prev = sid
        out.append([trip["l"], trip["n"], res, int(est)])
    return {"stops": stops, "trips": out}

OSRM = "https://router.project-osrm.org/route/v1/driving/"

def old_shapes():  # reuse roads from the previously published site
    try:
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
        root = "" if repo.lower() == f"{owner}.github.io".lower() else f"{repo}/"
        return json.loads(get(f"https://{owner.lower()}.github.io/{root}shapes.json"))
    except Exception:
        return {}

def add_shapes(result, shapes):
    stops = result["stops"]
    for seq in {tuple(s[0] for s in t[2]) for t in result["trips"]}:
        for i in range(0, len(seq) - 1, 24):
            part = seq[i:i + 25]
            if all(f"{a}|{b}" in shapes for a, b in zip(part, part[1:])):
                continue
            coords = ";".join(f"{stops[s][2]},{stops[s][1]}" for s in part)
            try:
                time.sleep(1.1)  # the free server allows about 1 request per second
                legs = json.loads(get(f"{OSRM}{coords}?steps=true&geometries=geojson&overview=false&continue_straight=false"))["routes"][0]["legs"]
            except Exception as e:
                print("Trasa nije dohvacena:", e)
                continue
            for a, b, leg in zip(part, part[1:], legs):
                line = []
                for step in leg["steps"]:
                    for lon, lat in step["geometry"]["coordinates"]:
                        p = [round(lat, 5), round(lon, 5)]
                        if not line or line[-1] != p:
                            line.append(p)
                straight = km(stops[a][1:], stops[b][1:])
                # a huge detour usually means a badly placed stop: keep the straight line
                if len(line) > 1 and leg["distance"] / 1000 <= straight * 3 + 0.4:
                    shapes[f"{a}|{b}"] = line
                else:
                    shapes[f"{a}|{b}"] = [stops[a][1:], stops[b][1:]]

shapes = old_shapes()
os.makedirs("site", exist_ok=True)
BASE = "http://e-usluge2.rijeka.hr/OpenData/ATvoznired-"
FILES = {"radni": "tjedan", "subota": "subota", "nedjelja": "nedjelja"}

def load(day):
    for name in (f"{day}.json", f"{day}.csv"):  # files added by hand win
        if os.path.exists(name):
            with open(name, "rb") as f:
                return rows("file://" + os.path.abspath(f.name))
    try:
        return rows(f"{BASE}{FILES[day]}.json")
    except Exception as e:
        print("Izravno preuzimanje nije uspjelo:", day, e)
    resources = json.loads(get(API.replace("https:", "http:")))["result"]["resources"]
    found = [r for r in resources if day in r["name"].lower()]
    found.sort(key=lambda r: r["format"].upper() != "JSON")
    return rows(found[0]["url"])

for day in DAYS:
    result = build(load(day))
    assert result["trips"], f"Nema voznji za '{day}', provjeri podatke"
    add_shapes(result, shapes)
    with open(f"site/{day}.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    print(day, len(result["trips"]), "voznji,", sum(t[3] for t in result["trips"]), "s procijenjenim vremenima")
with open("site/shapes.json", "w") as f:
    json.dump(shapes, f, separators=(",", ":"))
print(len(shapes), "dionica ceste")
