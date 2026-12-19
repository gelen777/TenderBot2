"""Каждый адрес, который телефон просит у компьютера (pcCall / pcRaw в offline.html), разрешён в MainActivity.pc —
иначе приложение отвечает «адрес не разрешён» (так было в 1.38.0 с /api/market/products)."""
import os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
html = open(os.path.join(ROOT, "android", "res", "raw", "offline.html"), encoding="utf-8").read()
java = open(os.path.join(ROOT, "android", "src", "kg", "tenderbot", "app", "MainActivity.java"), encoding="utf-8").read()

m = re.search(r"public void pc\(final String method.*?адрес не разрешён", java, re.S)
assert m, "не нашёл проверку адресов в MainActivity.pc"
rule = m.group(0)
starts = re.findall(r'path\.startsWith\("([^"]+)"\)', rule)
equals = re.findall(r'path\.equals\("([^"]+)"\)', rule)


def allowed(p):
    return any(p.startswith(s) for s in starts) or p in equals


# адрес — первая строка-аргумент после метода: pcCall('GET','/api/...'+...) — берём постоянную часть
calls = re.findall(r"pc(?:Call|Raw)\(\s*'(?:GET|POST)'\s*,\s*['`]([^'`$]+)", html)
assert len(calls) >= 5, calls
bad = []
for p in set(calls):
    # если дальше идёт «?» или параметры, проверяем и с «?» (так адрес уйдёт на компьютер)
    if not (allowed(p) or allowed(p + "?")):
        bad.append(p)
assert not bad, f"телефон зовёт адреса, которых нет в MainActivity.pc: {bad}"
print("OK test_phone_paths", len(set(calls)), "адресов")
