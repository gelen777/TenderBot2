"""«Где»: таблица мест одинаковая на компьютере (app/places.json) и в телефоне (offline.html), и определяет место одинаково."""
import json, os, re, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
P = json.load(open(os.path.join(ROOT, "app", "places.json"), encoding="utf-8"))
html = open(os.path.join(ROOT, "android", "res", "raw", "offline.html"), encoding="utf-8").read()
m = re.search(r"^const PLACES=(\{.*\});$", html, re.M)
assert m, "в offline.html нет const PLACES"
assert json.loads(m.group(1)) == {"regions": P["regions"], "rep_rx": P["rep_rx"]}, "таблица мест в телефоне устарела: скопируйте app/places.json"

src = open(os.path.join(ROOT, "app", "server.py"), encoding="utf-8").read()
ns = {"re": re, "json": json, "os": os, "__file__": os.path.join(ROOT, "app", "server.py")}
exec(src[src.index("_PLACES = json"):src.index('@app.post("/api/results")')], ns)
place_of = ns["place_of"]

CASES = [
    ({"org": "Мэрия города Каракол"}, ("issyk", "Каракол")),
    ({"org": "Айыл окмоту Кара-Суу, Ошская область"}, ("osh", "Кара-Суу")),
    ({"org": "МП «Ошсвет»"}, ("osh", "г. Ош")),
    ({"region": "Ошская область", "org": "Школа"}, ("osh", "")),
    ({"region": "Бишкек", "org": "МП Бишкекгорлифт"}, ("bish", "")),
    ({"region": "Киргизия / Джалал-Абадская область / Джалал-Абад"}, ("jal", "Джалал-Абад")),
    ({"region": "Джалал-Абадская область"}, ("jal", "")),
    ({"org": "Министерство здравоохранения Кыргызской Республики"}, ("rep", "")),
    ({"org": "Талды-Булак айыл окмоту"}, ("none", "")),
    ({"org": "Кыргызско-Турецкий университет Манас"}, ("none", "")),
    ({"org": "Таш-Комурское городское управление Социального фонда Кыргызской Республики"}, ("jal", "Таш-Кумыр")),
    ({"org": "Асфальтобетонный завод Токмок"}, ("chui", "Токмок")),
    ({"org": "Чон-Алайская районная больница"}, ("osh", "Чон-Алай")),
]
for t, want in CASES:
    got = place_of(t)
    assert got == want, f"{t}: {got} вместо {want}"
print("OK   компьютер", len(CASES))

node = shutil.which("node")
if node:   # то же в телефоне (JS: \b без кириллицы заменён своей границей слова)
    js = html[html.index("const PLACES="):html.index("function placeOk(")]
    js += "\nconst C=" + json.dumps([c[0] for c in CASES], ensure_ascii=False) + ";console.log(JSON.stringify(C.map(t=>placeOf(t))));"
    out = subprocess.run([node, "-"], input=js, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    got = [tuple(x) for x in json.loads(out.stdout)]
    for (t, want), g in zip(CASES, got):
        assert g == want, f"телефон {t}: {g} вместо {want}"
    print("OK   телефон", len(CASES))
print("ГОТОВО: места")
