"""TenderBot — локальное приложение для поиска тендеров и подготовки документов."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
import re
import os
import shutil
import zipfile
import secrets
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

import requests
from flask import Flask, jsonify, make_response, redirect, request, send_file, send_from_directory

sys.path.insert(0, os.path.dirname(__file__))
import autofill  # noqa: E402
import crypto  # noqa: E402
import licensing  # noqa: E402
import documents  # noqa: E402
import library  # noqa: E402
import phone  # noqa: E402
import tunnel as tunnel_mod  # noqa: E402
import scraper  # noqa: E402
import categories as catlib  # noqa: E402
import market  # noqa: E402
import marketdb  # noqa: E402
import mygoods  # noqa: E402
import autosearch as autos  # noqa: E402
import guar as guarlib  # noqa: E402
import pdfconv  # noqa: E402
import tpledit  # noqa: E402
import universal  # noqa: E402
import docwizard  # noqa: E402
import results as tresults  # noqa: E402
import samples  # noqa: E402
import search  # noqa: E402
import errlog  # noqa: E402
import accounts  # noqa: E402
from html import escape as _hesc  # noqa: E402
import vault  # noqa: E402

try:
    VERSION = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "version.txt")).read().strip()
except Exception:
    VERSION = "?"

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _user_root():
    """Где хранить данные: рядом с программой (портативный режим) или в профиле пользователя."""
    if os.environ.get("TENDERBOT_HOME"):
        return os.environ["TENDERBOT_HOME"]
    if os.path.exists(os.path.join(APP_DIR, "installed.flag")) or not os.access(APP_DIR, os.W_OK):
        if sys.platform.startswith("win"):
            docs = os.path.join(os.path.expanduser("~"), "Documents")
            return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "TenderBot")
        return os.path.join(os.path.expanduser("~"), "TenderBot")
    return APP_DIR


ROOT = _user_root()
DATA = os.path.join(ROOT, "data")
TEMPLATES = os.path.join(DATA, "templates")
COMPANY_FILES = os.path.join(ROOT, "Документы_компании")
PRICES = os.path.join(ROOT, "Мои прайсы")             # сюда кладут прайсы, счета, КП — программа читает сама
mygoods.PATH = os.path.join(DATA, "mygoods.json")
mygoods.PICKS = os.path.join(DATA, "mygoods_picks.json")
OUTPUT = os.path.join(ROOT, "Готовые_пакеты")
PROFILES = os.path.join(DATA, "browser_profiles")
for d in (DATA, TEMPLATES, OUTPUT, PROFILES):
    os.makedirs(d, exist_ok=True)
library.ensure_folder(COMPANY_FILES)
_old = os.path.join(DATA, "company_files")  # перенос со старой версии
if os.path.isdir(_old):
    import shutil as _sh
    for _f in os.listdir(_old):
        try:
            _sh.move(os.path.join(_old, _f), os.path.join(COMPANY_FILES, "08_Прочее", _f))
        except Exception:
            pass
    try:
        os.rmdir(_old)
    except OSError:
        pass

F_PROFILE = os.path.join(DATA, "profile.json")
F_SETTINGS = os.path.join(DATA, "settings.json")
F_CACHE = os.path.join(DATA, "tenders_cache_v2.json")  # v2: разбор под реальную вёрстку портала
for _old in ("tenders_cache.json",):
    try:
        os.remove(os.path.join(DATA, _old))
    except OSError:
        pass
F_HISTORY = os.path.join(DATA, "history.json")
F_TRACK = os.path.join(DATA, "track.json")          # тендеры, за итогами которых следим
F_NOTIFY = os.path.join(DATA, "notifications.json")  # уведомления (победа, вскрытие) для окна и телефона
F_SITES = os.path.join(DATA, "sites.json")
F_FAV = os.path.join(DATA, "favorites.json")
F_ORGBANK = os.path.join(DATA, "org_bank.json")
F_ORGBUYER = os.path.join(DATA, "org_buyer.json")
F_AUTO = os.path.join(DATA, "autosearch.json")      # задания автопоиска и находки
F_GUAR = os.path.join(DATA, "guarantees.json")      # ГОКЗ / ГОИД по объявлениям (из карточек)
F_DELETED = os.path.join(DATA, "deleted.json")      # удалённые вручную — чтобы поиск не вернул их обратно
TRASH = os.path.join(ROOT, "Корзина")               # удалённые папки пакетов, хранятся 30 дней
TEMPLATES_AFTER = os.path.join(DATA, "templates_after")
os.makedirs(TEMPLATES_AFTER, exist_ok=True)
DOC_COUNTER = documents.OutNumber(os.path.join(DATA, "doc_counter.json"))
_seed_a = os.path.join(os.path.dirname(os.path.abspath(__file__)), "default_templates_after")
_seed_a_flag = os.path.join(DATA, "templates_after_seeded.flag")
if os.path.isdir(_seed_a) and not os.path.exists(_seed_a_flag):
    import shutil as _sh3
    for _f in os.listdir(_seed_a):
        if not os.path.exists(os.path.join(TEMPLATES_AFTER, _f)):
            _sh3.copy2(os.path.join(_seed_a, _f), os.path.join(TEMPLATES_AFTER, _f))
    open(_seed_a_flag, "w").close()
COUNTER = documents.OutNumber(os.path.join(DATA, "counters.json"))
# ваши шаблоны, подготовленные заранее, кладём в папку шаблонов при первом запуске
_seed = os.path.join(os.path.dirname(os.path.abspath(__file__)), "default_templates")
_seed_flag = os.path.join(DATA, "templates_seeded.flag")
if os.path.isdir(_seed) and not os.path.exists(_seed_flag):
    import shutil as _sh2
    for _f in os.listdir(_seed):
        if not os.path.exists(os.path.join(TEMPLATES, _f)):
            _sh2.copy2(os.path.join(_seed, _f), os.path.join(TEMPLATES, _f))
    open(_seed_flag, "w").close()
DEBUG = os.path.join(DATA, "debug")
F_LIBCACHE = os.path.join(DATA, "library_index.json")

DEFAULT_SETTINGS = {
    "categories": [],  # свои категории; готовые — в categories.py
    "pages": 20, "only_open": True, "min_amount": 0, "max_amount": 0,
    "auto_minutes": 0,
    "bg_minutes": 60,   # фоновая проверка сайтов: свежие объявления раз в N минут (0 — выключено)
    "activation_url": "",  # адрес вашего сервера активации и поддержки — впишите до раздачи программы
    "pdf_auto": True,        # после формирования документов сделать PDF-копии рядом с Word/Excel
    "docs_dir": "",          # куда сохранять документы (пусто — папка программы «Готовые_пакеты»)
    "docs_layout": "month",  # month: «2026 ноябрь / Организация № номер»; flat: всё в одной папке
    "docs_roots": [],        # прежние папки документов (чтобы находить старые пакеты)
}

MONTHS_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
             "ноябрь", "декабрь"]


def _settings():
    st = dict(DEFAULT_SETTINGS)
    st.update(load(F_SETTINGS, {}))
    return st


def out_root(st=None):
    """Папка, куда сейчас сохраняются документы."""
    d = ((st or _settings()).get("docs_dir") or "").strip()
    if d and os.path.isabs(d):
        try:
            os.makedirs(d, exist_ok=True)
            return d
        except OSError:
            pass
    return OUTPUT


def doc_roots():
    """Все папки, где могут лежать пакеты: текущая, по умолчанию и прежние."""
    st = _settings()
    roots = [out_root(st), OUTPUT] + [r for r in st.get("docs_roots", []) if r]
    return list(dict.fromkeys(os.path.abspath(r) for r in roots))


def _month_dir(when=None):
    when = when or datetime.now()
    return f"{when.year} {MONTHS_RU[when.month - 1]}"


def pkg_folder(t, when=None, root=None, layout=None):
    """Папка пакета тендера: <папка документов>/2026 ноябрь/<Организация> № <номер>."""
    st = _settings()
    root = root or out_root(st)
    layout = layout or st.get("docs_layout", "month")
    if layout == "flat":
        return os.path.join(root, f'{t.get("number")}_{documents.safe_name(t.get("name", ""), 50)}')
    org = _dir_name(t.get("org") or "", 70) or "Без заказчика"
    num = _dir_name(str(t.get("number") or t.get("id") or ""), 30)
    return os.path.join(root, _month_dir(when), f"{org} № {num}" if num else org)


def _dir_name(s, n):
    """Читаемое имя папки для Windows: без запрещённых знаков, с пробелами."""
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s or "")
    s = re.sub(r"\s+", " ", s).strip()[:n]
    return s.rstrip(" .")

app = Flask(__name__, static_folder=os.path.join(os.path.dirname(__file__), "static"))
state = {"running": False, "log": "", "found": 0, "last_run": None, "error": "", "root": ROOT}
_last_ping = [time.time()]
_notices: list = []
_worker = [None]


def notify(msg):
    _notices.append({"t": time.time(), "msg": msg})
    del _notices[:-20]


def get_site(site_id):
    return next((x for x in load(F_SITES, []) if x["id"] == site_id), None)


def get_password(site_id):
    site = get_site(site_id) or {}
    return vault.decrypt(site.get("password_enc", ""))


def worker():
    if _worker[0] is None or not _worker[0].is_alive():
        _worker[0] = autofill.BrowserWorker(PROFILES, get_site, get_password, notify)
        _worker[0].start()
    return _worker[0]
session = requests.Session()


# Чувствительные файлы шифруются на диске (реквизиты, сайты с паролями, история, уведомления).
# Кэш объявлений и индекс библиотеки не шифруем — это публичные данные с сайтов, и так быстрее.
_PLAIN = {"tenders_cache_v2.json", "library_index.json"}


def _sensitive(path):
    return os.path.basename(path) not in _PLAIN


def load(path, default):
    if _sensitive(path):
        return crypto.secure_load(path, default)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, data):
    if _sensitive(path):
        crypto.secure_save(path, data)
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------- лицензия
F_SEC = os.path.join(DATA, "security.json")
LIC = licensing.License(DATA)
ACC = accounts.Accounts(DATA)
_UNLOCKED: set = set()   # токены сессий, прошедших пароль (в памяти — после перезапуска нужен вход заново)
# что недоступно без действующей лицензии (пробного периода/ключа)
# Без лицензии блокируем только главные действия (поиск и подготовку документов).
# Просмотр избранного, результатов и настройки остаются доступны, чтобы можно было открыть «Лицензию».
_LOCKED_PREFIXES = ("/api/search", "/api/prepare", "/api/autofill", "/api/afterwin", "/api/auto/run")


def lic_state():
    return LIC.status()


def _has_password():
    return bool(load(F_SEC, {}).get("password"))


def _is_unlocked():
    return not _has_password() or request.cookies.get("tb_unlock", "") in _UNLOCKED


# ---------------------------------------------------------------- доступ с телефона
PH: list = [None]


def phone_access():
    if PH[0] is None:
        PH[0] = phone.PhoneAccess(app, DATA)
        PH[0].extra_token = ACC.phone_token
    return PH[0]


# ---------------------------------------------------------------- телефон через интернет
TUN: list = [None]


def tunnel():
    if TUN[0] is None:
        TUN[0] = tunnel_mod.Tunnel(os.path.join(ROOT, "tools"), phone.PHONE_PORT, on_url=_inet_new_url)
    return TUN[0]


def _inet_url():
    ph = phone_access()
    if not ph.cfg.get("inet"):
        return ""
    return (ph.cfg.get("fixed_url") or "").rstrip("/") or (TUN[0].url if TUN[0] else "")


def _inet_apply():
    """Включить/выключить туннель по настройкам телефона."""
    ph = phone_access()
    want = ph.enabled and ph.cfg.get("inet") and not ph.cfg.get("fixed_url")
    if want:
        tunnel().start()
    elif TUN[0]:
        TUN[0].stop()
    if ph.enabled and ph.cfg.get("inet") and ph.cfg.get("fixed_url"):
        threading.Thread(target=_relay_push, args=(ph.cfg["fixed_url"],), daemon=True).start()
        threading.Thread(target=_beacon_push, args=(ph.cfg["fixed_url"],), daemon=True).start()


def _relay_push(url):
    """Сообщаем свой новый адрес серверу поддержки — телефон спросит его там."""
    ph = phone_access()
    ph.ensure_ids()
    act = _act_url()
    if not act:
        return False
    try:
        return requests.post(f"{act}/api/relay", json={"id": ph.cfg["link_id"], "key": ph.cfg["relay_key"], "url": url},
                             timeout=20).ok
    except Exception:
        return False


BEACON_HOST = "https://ntfy.sh"   # бесплатный открытый сервис сообщений: «маяк» с текущим адресом компьютера


def _beacon():
    """Тема и ключ маяка: тема — из link_id (знает только сопряжённый телефон), подпись — HMAC ключом relay_key.
    Адрес сам по себе ничего не даёт без токена телефона; подпись не даёт подсунуть телефону чужой адрес."""
    import hashlib
    ph = phone_access()
    ph.ensure_ids()
    return {"topic": "tb-" + hashlib.sha256(("tenderbot:" + ph.cfg["link_id"]).encode()).hexdigest()[:28],
            "key": ph.cfg["relay_key"]}


def _beacon_push(url):
    """Публикуем новый адрес «через интернет» в маяк — телефон узнает его даже без Wi-Fi и без своего сервера."""
    import hmac, hashlib
    try:
        b = _beacon()
        t = int(time.time())
        sig = hmac.new(b["key"].encode(), f"{url}|{t}".encode(), hashlib.sha256).hexdigest()
        r = requests.post(f"{BEACON_HOST}/{b['topic']}", data=json.dumps({"url": url, "t": t, "sig": sig}).encode(),
                          headers={"Cache": "yes"}, timeout=15)
        return r.ok
    except Exception:
        return False


def _acc_beacon_push():
    """Маяк аккаунта: телефон, вошедший в тот же аккаунт, находит компьютер сам (без QR и кода).
    Адреса подписаны секретом аккаунта; без ключа телефона они ничего не открывают."""
    try:
        topic = ACC.beacon_topic()
        ph = phone_access()
        if not topic or not ph.enabled or not ACC.active():
            return False
        url, lan, t = _inet_url(), ph.lan_urls(), int(time.time())
        msg = {"url": url, "lan": lan, "t": t, "sig": ACC.sign(f"{url}|{','.join(lan)}|{t}")}
        return requests.post(f"{BEACON_HOST}/{topic}", data=json.dumps(msg).encode(), headers={"Cache": "yes"}, timeout=15).ok
    except Exception:
        return False


def _acc_link_up():
    """После входа в аккаунт: включаем доступ телефона (Wi-Fi и через интернет) и публикуем адреса в маяк аккаунта."""
    try:
        ph = phone_access()
        if not ACC.active() or ph.cfg.get("acc_link") is False:
            return
        if not ph.enabled:
            ph.start()
        if not ph.cfg.get("inet"):
            ph.set_opt(inet=True)
        _inet_apply()
        _acc_beacon_push()
    except Exception:
        errlog.exc(source="Связь с телефоном через аккаунт", cat="phone", level="warn")


def _acc_beacon_loop():
    """Раз в 10 минут проверяем адреса: изменились — сразу в маяк, иначе повторяем раз в 6 часов."""
    time.sleep(15)
    _acc_link_up()
    last, sent = None, 0.0
    while True:
        try:
            ph = phone_access()
            cur = (_inet_url(), tuple(ph.lan_urls()), ACC.beacon_topic())
            if ACC.active() and ph.enabled and (cur != last or time.time() - sent > 6 * 3600):
                if _acc_beacon_push():
                    last, sent = cur, time.time()
        except Exception:
            pass
        time.sleep(600)


def _beacon_loop():
    """Маяк хранит сообщения ~12 часов — повторяем текущий адрес каждые 6 часов."""
    while True:
        time.sleep(6 * 3600)
        try:
            u = _inet_url()
            if u and phone_access().enabled:
                _beacon_push(u)
        except Exception:
            pass


def _inet_new_url(url):
    ph = phone_access()
    threading.Thread(target=_beacon_push, args=(url,), daemon=True).start()
    threading.Thread(target=_acc_beacon_push, daemon=True).start()
    pushed = _relay_push(url)
    last = ph.cfg.get("last_inet_url")
    ph.set_opt(last_inet_url=url)
    if last and last != url and not pushed:
        telegram_send("📱 TenderBot: адрес для телефона через интернет изменился (компьютер перезапускался).\n"
                      "Если телефон не подключается сам — откройте на телефоне эту ссылку:\n" + ph.connect_link(url))


def _phone_info():
    ph = phone_access()
    inet = TUN[0].info() if TUN[0] else {"state": "off"}
    if ph.cfg.get("fixed_url"):
        inet = {"state": "on", "url": ph.cfg["fixed_url"], "fixed": True}
    d = ph.info(_inet_url(), inet)
    d["relay"] = bool(_act_url())
    return d


def _phone_links():
    ph = phone_access()
    ph.ensure_ids()
    b = _beacon()
    return {"lan": ph.lan_urls(), "inet": _inet_url(), "link_id": ph.cfg["link_id"], "relay": _act_url(),
            "beacon": BEACON_HOST + "/" + b["topic"], "beacon_key": b["key"]}


_FREE_PATHS = ("/favicon.ico", "/manifest.json", "/icon.svg", "/TenderBot.apk", "/m/ping")
_UNLOCK_OK = ("/api/lock", "/api/unlock", "/unlock", "/api/ping", "/icon.svg", "/api/notify", "/m/link",
              "/api/phone/snapshot", "/api/phone/sync", "/api/search/stop")


@app.before_request
def _gate_lock():
    """Пароль на вход: пока не ввели пароль — доступ закрыт (и на компьютере, и с телефона)."""
    p = request.path
    if p.startswith("/static") or p in _FREE_PATHS or p in _UNLOCK_OK or p.startswith(("/m/login", "/m/connect")):
        return None
    if not _is_unlocked():
        if p.startswith("/api/"):
            return jsonify(error="locked", need_password=True), 401
        if request.method == "GET" and not p.startswith("/api/"):
            return redirect("/unlock")
    return None


@app.before_request
def _gate_license():
    """Блокировка работы по истечении пробного периода без лицензии."""
    if any(request.path.startswith(x) for x in _LOCKED_PREFIXES) and not LIC.active():
        return jsonify(error="license", locked=True,
                       message="Пробный период закончился. Оплатите подписку картой в разделе «Подписка»."), 402
    return None


@app.before_request
def _guard_remote():
    ph = PH[0]
    if ph is None or not ph.is_remote(request):
        if request.remote_addr not in ("127.0.0.1", "::1", None) and ph is None:
            return "Доступ запрещён", 403
        return None
    if request.path.startswith(("/m/login", "/m/connect")) or request.path in ("/favicon.ico", "/manifest.json", "/icon.svg", "/TenderBot.apk", "/m/ping"):
        return None
    if not ph.enabled:
        return "Доступ с телефона выключен на компьютере", 403
    if ph.authorized(request):
        if request.path in ("/api/quit", "/api/phone"):
            return jsonify(error="Недоступно с телефона"), 403
        return None
    if request.path.startswith("/api/"):
        return jsonify(error="Нужен вход по коду"), 401
    return redirect("/m/login")


_ACC_OK = ("/login", "/api/account", "/api/account/login", "/api/ping", "/icon.svg", "/favicon.ico", "/manifest.json",
           "/m/ping", "/m/link", "/api/search/stop")


@app.before_request
def _gate_account():
    """Вход по аккаунту: без входа программа не работает (аккаунты выдаёт владелец программы)."""
    p = request.path
    if p.startswith(("/static", "/m/login", "/m/connect")) or p in _ACC_OK:
        return None
    st = ACC.status()
    if st.get("ok"):
        return None
    if p.startswith("/api/"):
        return jsonify(error="account", need_account=True, message=st.get("msg") or "Войдите в аккаунт"), 401
    return redirect("/login")


@app.get("/login")
def account_login_page():
    st = ACC.status()
    if st.get("ok"):
        return redirect("/")
    return LOGIN_HTML.replace("__MSG__", _hesc(st.get("msg", "")))


@app.get("/api/account")
def account_info():
    return jsonify(ACC.status())


@app.post("/api/account/login")
def account_login():
    b = request.json or {}
    ok, err = ACC.login(b.get("login", ""), b.get("password", ""))
    if not ok:
        return jsonify(ok=False, error=err), 400
    threading.Thread(target=_acc_link_up, daemon=True).start()
    return jsonify(ACC.status())


@app.post("/api/account/logout")
def account_logout():
    ACC.logout()
    return jsonify(ok=True)


LOGIN_HTML = """<!doctype html><html lang=ru><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>TenderBot — вход в аккаунт</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#14201c;font-family:system-ui,Segoe UI,sans-serif;color:#15211d}
.box{background:#fff;border-radius:16px;padding:32px 28px;width:340px;max-width:calc(100vw - 32px);box-sizing:border-box;box-shadow:0 20px 60px rgba(0,0,0,.4)}
h1{margin:0 0 4px;font-size:26px;text-align:center}.s{color:#0f6e56}.sub{color:#56635e;font-size:14px;margin-bottom:18px;text-align:center}
label{display:block;font-size:13px;font-weight:600;color:#56635e;margin:0 0 5px}
input{width:100%;box-sizing:border-box;padding:12px 13px;font-size:17px;border:1.5px solid #c9d1ca;border-radius:10px;margin-bottom:12px;font-family:inherit}
input:focus{outline:2px solid #0f6e56;border-color:#0f6e56}
button{width:100%;padding:13px;font-size:16px;font-weight:700;color:#fff;background:#0f6e56;border:0;border-radius:10px;cursor:pointer}
button:disabled{opacity:.6}.e{color:#b42318;font-size:14px;min-height:18px;margin-bottom:8px}
.n{font-size:13px;color:#56635e;margin-top:14px;line-height:1.45;text-align:center}</style></head>
<body><div class=box><h1>Tender<span class=s>Bot</span></h1><div class=sub>Вход в аккаунт</div>
<form onsubmit="return go(event)"><label for=l>Логин</label><input id=l autocomplete=username autocapitalize=off spellcheck=false autofocus>
<label for=p>Пароль</label><input id=p type=password autocomplete=current-password><div class=e id=e>__MSG__</div>
<button id=b>Войти</button></form>
<div class=n>Логин и пароль выдаёт продавец программы. Интернет нужен для входа и проверки аккаунта раз в час; без связи программа работает до 7 дней.</div>
<script>async function go(ev){ev.preventDefault();const b=document.getElementById('b'),e=document.getElementById('e');b.disabled=true;b.textContent='Проверяю…';e.textContent='';
try{const r=await fetch('/api/account/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({login:document.getElementById('l').value,password:document.getElementById('p').value})});
const j=await r.json();if(j.ok){location.href='/';return false}e.textContent=j.error||j.msg||'Не удалось войти'}catch(x){e.textContent='Нет связи с программой'}
b.disabled=false;b.textContent='Войти';document.getElementById('p').select();return false}</script>
</div></body></html>"""


@app.route("/m/login", methods=["GET", "POST"])
def phone_login():
    ph = phone_access()
    code = request.values.get("code", "")
    err = ""
    if code:
        if ph.via_internet(request):
            err = ("Через интернет вход по коду закрыт для защиты. Откройте на телефоне ссылку или QR-код "
                   "«Через интернет» из программы на компьютере (Настройки → Телефон).")
        elif ph.blocked(request):
            err = "Слишком много попыток. Подождите 5 минут."
        elif ph.try_code(request, code):
            return _phone_cookie(make_response(redirect("/")))
        else:
            err = "Неверный код. Посмотрите код в программе на компьютере."
    html = phone.LOGIN_HTML.replace("__ERR__", f'<div class="e">{err}</div>' if err else "")
    return html


def _https(req):
    return req.is_secure or req.headers.get("X-Forwarded-Proto", "") == "https" or "https" in req.headers.get("Cf-Visitor", "")


def _phone_cookie(resp):
    ph = phone_access()
    resp.set_cookie(phone.COOKIE, ph.cfg["token"], max_age=365 * 86400, httponly=True,
                    samesite="Lax", secure=_https(request))
    return resp


CONNECT_BAD = """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TenderBot</title><style>body{margin:0;font:16px/1.5 system-ui,sans-serif;background:#17231f;color:#fff;min-height:100vh;display:flex;
align-items:center;justify-content:center;padding:24px;box-sizing:border-box}.c{max-width:380px}h1 span{color:#7fd1b4}</style></head>
<body><div class="c"><h1>Tender<span>Bot</span></h1><p>Ссылка устарела. Откройте на компьютере TenderBot → Настройки → Телефон
и наведите камеру телефона на новый QR-код.</p></div></body></html>"""


@app.get("/m/connect")
def phone_connect():
    """Ссылка-приглашение из QR-кода: вход без ввода кода (по Wi-Fi и через интернет)."""
    ph = phone_access()
    if not ph.try_pair(request, request.args.get("pair", "")):
        return CONNECT_BAD, 403
    return _phone_cookie(make_response(redirect("/")))


@app.get("/m/connect.json")
def phone_connect_json():
    """То же для приложения Android: отдаёт ключ доступа и все адреса компьютера."""
    ph = phone_access()
    if not ph.try_pair(request, request.args.get("pair", "")):
        return jsonify(error="Ссылка устарела — покажите новый QR-код на компьютере"), 403
    return _phone_cookie(jsonify(token=ph.cfg["token"], **_phone_links()))


@app.get("/m/ping")
def phone_ping():
    """Телефон проверяет, доступен ли компьютер по этому адресу."""
    return jsonify(app="tenderbot", on=bool(PH[0] and PH[0].enabled))


@app.get("/m/link")
def phone_link():
    """Подключённый телефон узнаёт текущие адреса (адрес через интернет меняется)."""
    return jsonify(_phone_links())


UNLOCK_HTML = """<!doctype html><html lang=ru><head><meta charset=utf-8>
<meta name=viewport content=\"width=device-width,initial-scale=1\"><title>TenderBot — вход</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#17231f;font-family:system-ui,Segoe UI,sans-serif}
.box{background:#fff;border-radius:16px;padding:34px 30px;width:330px;box-shadow:0 20px 60px rgba(0,0,0,.4);text-align:center}
h1{margin:0 0 4px;font-size:26px}.s{color:#0f6e56}.sub{color:#6b7a74;font-size:14px;margin-bottom:18px}
input{width:100%;box-sizing:border-box;padding:13px 14px;font-size:20px;text-align:center;letter-spacing:2px;border:2px solid #e2e7e4;border-radius:10px;margin-bottom:12px}
button{width:100%;padding:13px;font-size:16px;font-weight:700;color:#fff;background:#0f6e56;border:0;border-radius:10px;cursor:pointer}
.e{color:#c0392b;font-size:14px;min-height:18px;margin-bottom:8px}</style></head>
<body><div class=box><h1>Tender<span class=s>Bot</span></h1><div class=sub>Введите пароль для входа</div>
<form onsubmit=\"return go(event)\"><input id=p type=password autofocus placeholder=\"Пароль\"><div class=e id=e></div>
<button>Войти</button></form>
<script>async function go(e){e.preventDefault();const r=await fetch('/api/unlock',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:document.getElementById('p').value})});
if(r.ok){location.href='/'}else{document.getElementById('e').textContent='Неверный пароль';document.getElementById('p').select()}return false}</script>
</div></body></html>"""


@app.get("/api/phone")
def phone_info():
    return jsonify(_phone_info())


# ---------------------------------------------------------------- лицензия и активация
@app.get("/api/license")
def api_license():
    st = lic_state()
    st["server_url"] = _act_url()
    st["has_password"] = _has_password()
    st["update"] = _upd["data"]
    return jsonify(st)


@app.post("/api/license/url")
def api_license_url():
    s = load(F_SETTINGS, {})
    s["activation_url"] = (request.json or {}).get("url", "").strip()
    save(F_SETTINGS, s)
    return jsonify(ok=True)


# ---------------------------------------------------------------- пароль на вход
@app.get("/api/lock")
def api_lock_status():
    return jsonify(has_password=_has_password(), unlocked=_is_unlocked())


@app.post("/api/unlock")
def api_unlock():
    pwd = (request.json or {}).get("password", "")
    sec = load(F_SEC, {})
    if not sec.get("password"):
        return jsonify(ok=True)
    if crypto.check_password(pwd, sec["password"]):
        tok = secrets.token_urlsafe(24)
        _UNLOCKED.add(tok)
        r = make_response(jsonify(ok=True))
        r.set_cookie("tb_unlock", tok, max_age=7 * 86400, httponly=True, samesite="Lax")
        return r
    return jsonify(ok=False, error="Неверный пароль"), 401


@app.post("/api/password")
def api_password():
    """Установить, сменить или снять пароль на вход."""
    b = request.json or {}
    sec = load(F_SEC, {})
    cur = sec.get("password")
    if cur and not crypto.check_password(b.get("current", ""), cur):
        return jsonify(ok=False, error="Текущий пароль неверный"), 401
    new = b.get("new", "")
    if b.get("remove"):
        sec.pop("password", None)
        save(F_SEC, sec)
        _UNLOCKED.clear()
        return jsonify(ok=True, has_password=False)
    if len(new) < 4:
        return jsonify(ok=False, error="Пароль слишком короткий (хотя бы 4 символа)"), 400
    sec["password"] = crypto.hash_password(new)
    save(F_SEC, sec)
    tok = secrets.token_urlsafe(24)
    _UNLOCKED.clear()
    _UNLOCKED.add(tok)
    r = make_response(jsonify(ok=True, has_password=True))
    r.set_cookie("tb_unlock", tok, max_age=7 * 86400, httponly=True, samesite="Lax")
    return r


@app.get("/unlock")
def unlock_page():
    return UNLOCK_HTML


@app.post("/api/phone")
def phone_set():
    ph = phone_access()
    act = (request.json or {}).get("action")
    try:
        b = request.json or {}
        if act == "enable":
            ph.start()
            ph.set_opt(acc_link=True)
            threading.Thread(target=_acc_beacon_push, daemon=True).start()
        elif act == "disable":
            ph.stop()
            ph.set_opt(acc_link=False)   # выключили сами — не включать снова при входе в аккаунт
        elif act == "newcode":
            ph.new_code()
        elif act == "inet_on":
            ph.set_opt(inet=True)
        elif act == "inet_off":
            ph.set_opt(inet=False)
        elif act == "fixed":
            u = (b.get("url") or "").strip().rstrip("/")
            if u and not re.match(r"^https://[a-z0-9.-]+\.[a-z]{2,}(:\d+)?$", u, re.I):
                return jsonify(error="Адрес должен быть вида https://tender.вашдомен.kg"), 400
            ph.set_opt(fixed_url=u)
        _inet_apply()
    except OSError as e:
        return jsonify(error=f"Не удалось открыть доступ (порт {phone.PHONE_PORT} занят?): {e}"), 500
    return jsonify(_phone_info())


def _ver_tuple(v):
    try:
        return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])
    except Exception:
        return ()


def _apk_pick():
    """Самый новый файл приложения для телефона: из папки программы (версия программы) или из «Загрузок»
    (TenderBot_1.26.9.apk — туда кладутся новые версии). Android сам не поставит файл с чужой подписью."""
    best = None
    for d in (APP_DIR, os.path.join(APP_DIR, "android")):
        f = os.path.join(d, "TenderBot.apk")
        if os.path.exists(f):
            best = (_ver_tuple(VERSION), VERSION, f)
            break
    dl = os.path.join(os.path.expanduser("~"), "Downloads")
    try:
        for n in os.listdir(dl):
            m = re.fullmatch(r"TenderBot_(\d+\.\d+(?:\.\d+)?)\.apk", n)
            if m and (best is None or _ver_tuple(m.group(1)) > best[0]):
                best = (_ver_tuple(m.group(1)), m.group(1), os.path.join(dl, n))
    except OSError:
        pass
    return best


@app.get("/TenderBot.apk")
def apk():
    b = _apk_pick()
    if b:
        return send_file(b[2], as_attachment=True, download_name=f"TenderBot_{b[1]}.apk",
                         mimetype="application/vnd.android.package-archive")
    return "Файл приложения не найден", 404


@app.get("/manifest.json")
def manifest():
    return jsonify({"name": "TenderBot", "short_name": "TenderBot", "start_url": "/", "display": "standalone",
                    "background_color": "#f3f5f2", "theme_color": "#17231f",
                    "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]})


@app.get("/icon.svg")
def icon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><rect x="8" y="8" width="240" height="240" rx="52" fill="#0f6e56"/>'
           '<rect x="70" y="46" width="116" height="164" rx="12" fill="#fff"/><rect x="90" y="92" width="76" height="10" rx="5" fill="#b4d6c9"/>'
           '<rect x="90" y="118" width="76" height="10" rx="5" fill="#b4d6c9"/><circle cx="170" cy="170" r="35" fill="#7fd1b4" stroke="#17231f" stroke-width="14"/>'
           '<line x1="200" y1="200" x2="232" y2="232" stroke="#17231f" stroke-width="20" stroke-linecap="round"/></svg>')
    return app.response_class(svg, mimetype="image/svg+xml")


# ---------------------------------------------------------------- страницы
@app.route("/")
def index():
    # без кэша: после обновления окно программы сразу показывает новый интерфейс, а не сохранённую старую страницу
    r = send_from_directory(app.static_folder, "index.html", max_age=0)
    r.headers["Cache-Control"] = "no-store, must-revalidate"
    return r


@app.get("/api/settings")
def get_settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(load(F_SETTINGS, {}))
    s["tg_connected"] = bool(s.get("tg_token") and s.get("tg_chat"))
    s.pop("tg_token", None)
    s.pop("tg_chat", None)
    return jsonify(s)


@app.post("/api/settings")
def set_settings():
    new = dict(request.json or {})
    old = load(F_SETTINGS, {})
    new.pop("tg_connected", None)
    for k in ("tg_token", "tg_chat"):  # Telegram настраивается отдельно — не затираем
        if k in old:
            new[k] = old[k]
    save(F_SETTINGS, new)
    return jsonify(ok=True)


@app.get("/api/profile")
def get_profile():
    return jsonify(load(F_PROFILE, {}))


@app.post("/api/profile")
def set_profile():
    save(F_PROFILE, request.json)
    return jsonify(ok=True)


# ---------------------------------------------------------------- поиск
def _all_keywords(settings, extra):
    kws = list(extra)
    for cat in settings.get("categories", []):
        if cat.get("active", True):
            kws += cat.get("keywords", [])
    return [k for k in dict.fromkeys(k.strip() for k in kws) if k]


def _session_age_h(site_id):
    try:
        d = crypto.secure_load(os.path.join(PROFILES, site_id, "tb_session.json"), {})
        return (time.time() - d["t"]) / 3600 if d.get("t") else 1e9
    except Exception:
        return 1e9


def auto_login_before_search(max_age_h=12, wait_s=120):
    """Перед поиском: на сайты с сохранёнными логином и паролем входим сами (невидимым браузером),
    если вход старше max_age_h часов. Пароль не покидает компьютер; не вышло — ищем как гость и пишем в журнал."""
    todo = [x for x in load(F_SITES, []) if x.get("search") and x.get("url") and x.get("login") and x.get("password_enc")
            and x.get("auto_login", True) is not False and _session_age_h(x["id"]) > max_age_h]
    out = {}
    for x in todo:
        if scraper.STOP.is_set():
            break
        name = x.get("name") or x["url"]
        state.update(log=f"Вхожу на сайт «{name}»…")
        try:
            w = worker()
            jid = w.submit("auto_login", site_id=x["id"])
            end = time.time() + wait_s
            while time.time() < end and (w.jobs.get(jid) or {}).get("state") in ("queued", "running"):
                time.sleep(0.5)
            j = w.jobs.get(jid) or {}
            rep = j.get("report") or {"ok": False, "msg": j.get("msg") or "не дождался входа"}
        except Exception as e:
            rep = {"ok": False, "msg": str(e)[:200]}
        out[x["id"]] = rep
        key = "autologin|" + x["id"]
        if rep.get("ok"):
            errlog.resolve(key, "Вход на сайт снова работает.")
        else:
            errlog.record(f"Не получилось войти на «{name}» перед поиском",
                          ("Войдите один раз сами: «Сайты и пароли» → «Войти / открыть». Дальше программа будет держать вход сама."
                           if rep.get("need_user") else "Проверьте логин и пароль в «Сайты и пароли». Пока поиск на этом сайте идёт как гость."),
                          rep.get("msg", ""), "sites", f"Вход · {name}", level="warn", key=key)
    return out


def run_search(settings, query="", mode="refresh"):
    """mode=query — поиск по словам пользователя через поиск сайта;
    mode=refresh — свежие объявления + поиск сайта по словам активных категорий."""
    state.update(running=True, error="", warn="", log="Запуск…", report={}, query=query if mode == "query" else "")
    scraper.STOP.clear()
    try:
        terms = []
        for phrase in (query or "").split(","):
            terms += search.site_terms(phrase)
        cache_age = (time.time() - os.path.getmtime(F_CACHE)) / 60 if os.path.exists(F_CACHE) else 1e9
        if mode == "refresh":
            for cat in settings.get("categories", []):
                if cat.get("active", True):
                    for kw in cat.get("keywords", []):
                        terms += search.site_terms(kw)
        terms = list(dict.fromkeys(t for t in terms if t))[:20]
        latest = mode == "refresh" or cache_age > 60
        pages = int(settings.get("pages", 20)) if mode == "refresh" else 4
        try:
            auto_login_before_search()
        except Exception:
            errlog.exc(source="Вход на сайты перед поиском", cat="sites", level="warn")
        srcs = search_sources()
        if not srcs:
            raise RuntimeError("Не выбрано ни одного сайта для поиска. Откройте «Сайты и пароли» и отметьте «Искать тендеры».")
        items, report = scraper.fetch_all(srcs, pages=pages, keywords=terms, progress=lambda m: state.update(log=m),
                                          kw_pages=3 if mode == "query" else 1, debug_dir=DEBUG, latest=latest,
                                          headless=not settings.get("show_browser"))
        state["report"] = report
        _save_learned(report, srcs)
        _merge_cache(items)
        errs = [f'{r["name"]}: {r["error"]}' for r in report.values() if r.get("error")]
        for sid, r in report.items():
            key = f"site:{sid}"
            if r.get("error"):
                title, fix = errlog.humanize(str(r["error"]), "sites")
                errlog.record(title, fix, str(r["error"]), "sites", f"Поиск · {r.get('name') or sid}", key=key)
            else:
                errlog.resolve(key, "Сайт снова ответил — объявления получены.")
        if errs and items:
            state["warn"] = "Не со всех сайтов удалось получить объявления — " + "; ".join(errs)
        if not items:
            state.update(error="Ни с одного сайта не удалось получить объявления. " + "; ".join(errs)
                         + ". Проверьте интернет. Снимки страниц сохранены в папке " + DEBUG + ".")
        per = " · ".join(f'{r["name"]}: {r["new"]}' for r in report.values())
        stopped = scraper.STOP.is_set()
        if stopped:
            state.update(error="", warn="")
        state.update(found=len(items), last_run=time.strftime("%d.%m.%Y %H:%M"),
                     log=(f"⏹ Поиск остановлен. Найдено до остановки: {len(items)}" if stopped else
                          f"Готово, получено объявлений: {len(items)}" + (f" ({per})" if per else "")))
    except Exception as e:
        errlog.exc()
        msg = str(e)
        if "net::" in msg or "Timeout" in msg or "ERR_" in msg:
            msg = ("Нет связи с сайтом zakupki.gov.kg. Проверьте интернет и откройте сайт в браузере — "
                   "если он открывается, нажмите «Найти» ещё раз (сайт иногда отвечает медленно).")
        elif "браузер" in msg:
            pass
        else:
            msg = f"{e.__class__.__name__}: {msg.splitlines()[0][:300]}"
        state.update(error=msg, log="Ошибка поиска")
    finally:
        state["running"] = False
        try:
            _phone_search_done(query, mode)
        except Exception:
            errlog.exc()
        _run_queued()


F_PSEARCH = os.path.join(DATA, "phone_search.json")


def _phone_search_done(query, mode):
    """Поиск, заказанный с телефона, закончился — запоминаем найденное, телефон покажет его во вкладке «Указания»."""
    ps = load(F_PSEARCH, {})
    if mode != "query" or not ps.get("q") or ps.get("done") or ps["q"].strip().lower() != (query or "").strip().lower():
        return
    q = search.Query(query)
    now = datetime.now()
    hits = []
    for t in load(F_CACHE, []):
        try:
            if not _is_open(t, now):
                continue
        except Exception:
            pass
        sc, _ = search.matches(t, q)
        if not sc:
            sc, _ = search.matches({"name": t.get("org", "")}, q)
        if sc:
            hits.append((sc, t["id"]))
    hits.sort(key=lambda x: -x[0])
    ps.update(done=time.strftime("%d.%m.%Y %H:%M"), ids=[i for _, i in hits[:150]], log=state.get("log", ""), error=state.get("error", ""))
    save(F_PSEARCH, ps)
    notify(f"📱 Поиск с телефона «{ps['q']}» готов: найдено {len(hits)}")


def _run_queued():
    """Пока шла загрузка, нажали «Найти» — выполняем этот запрос сразу после."""
    qd = state.pop("_queued", None)
    if qd and not state["running"]:
        state.update(running=True, log=f"Ищу на сайтах «{qd[0]}»…")   # сразу «идёт», чтобы окно не решило, что всё закончилось
        settings = dict(DEFAULT_SETTINGS)
        settings.update(load(F_SETTINGS, {}))
        threading.Thread(target=run_search, args=(settings, qd[0], qd[1]), daemon=True).start()


@app.post("/api/search")
def search_site():
    body = request.json or {}
    if state["running"]:
        q0 = (body.get("query") or "").strip()
        if q0 and body.get("mode") != "refresh":
            state["_queued"] = (q0, "query")
            return jsonify(ok=True, queued=True, msg=f"Идёт загрузка с сайтов — поиск «{q0}» на сайтах начнётся сразу после неё. "
                                                     "Что уже есть в базе — показано ниже.")
        return jsonify(ok=False, msg="Загрузка с сайтов уже идёт — подождите")
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    q = (body.get("query") or "").strip()
    mode = "query" if q and body.get("mode") != "refresh" else "refresh"
    threading.Thread(target=run_search, args=(settings, q, mode), daemon=True).start()
    return jsonify(ok=True, mode=mode)


@app.get("/api/ping")
def ping():
    _last_ping[0] = time.time()
    return jsonify(ok=True)


@app.post("/api/quit")
def quit_app():
    if TUN[0]:
        TUN[0].stop()
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return jsonify(ok=True)


@app.get("/api/status")
def status():
    st = {k: v for k, v in state.items() if not k.startswith("_")}
    st["output"] = out_root()
    st["version"] = VERSION
    st["detail_log"] = state.get("detail_log", "")
    st["remote"] = bool(PH[0] and PH[0].is_remote(request))
    st["library"] = COMPANY_FILES
    since = float(request.args.get("since") or 0)
    st["notices"] = [n for n in _notices if n["t"] > since]
    st["now"] = time.time()
    st["first_run"] = not os.path.exists(F_PROFILE)
    st["lic"] = lic_state()
    st["has_password"] = _has_password()
    st["update"] = _upd["data"]
    tr = load(F_TRACK, {})
    st["wins"] = [k for k, v in tr.items() if (v.get("summary") or {}).get("win")]
    st["opened"] = [k for k, v in tr.items() if v.get("stage") in ("opened", "evaluated")]
    st["tracked"] = list(tr.keys())
    st["alerts"] = [n for n in load(F_NOTIFY, []) if not n.get("read")][-5:]
    au = load(F_AUTO, {})
    st["auto_new"] = sum(1 for f in au.get("finds", {}).values() if f.get("new") and not f.get("hidden"))
    st["auto_active"] = sum(1 for j in au.get("jobs", []) if j.get("active"))
    st["auto_running"] = _auto["running"]
    if time.time() - _cards.get("cnt_t", 0) > 60:
        _cards.update(cnt=len(os.listdir(CARDS)) if os.path.isdir(CARDS) else 0, cnt_t=time.time())
    st["store"] = {"cards": _cards["cnt"], "checked": _cards["checked"], "changed": _cards["changed"], "info": _cards["info"],
                   "now": _cards["now"], "last": time.strftime("%H:%M", time.localtime(_cards["last"])) if _cards["last"] else "",
                   "bg": _bg["running"], "bg_log": _bg["log"], "bg_at": _bg["at"], "bg_found": _bg["found"]}
    st["cache_age_min"] = round((time.time() - os.path.getmtime(F_CACHE)) / 60) if os.path.exists(F_CACHE) else None
    if st["cache_age_min"] is not None and not st.get("last_run"):
        st["last_run"] = time.strftime("%d.%m.%Y %H:%M", time.localtime(os.path.getmtime(F_CACHE)))
    return jsonify(st)


def _cat_names(t, cats):
    """Категории тендера: ваши (из «Что я продаю») + готовые."""
    mine = [c["name"] for c in cats if scraper.match_tender(t, c.get("keywords", []), c.get("exclude", []))]
    return mine + [n for n in catlib.tags(t) if n not in mine]


_catcount = {"key": None, "data": None}


@app.get("/api/categories")
def api_categories():
    """Готовые и ваши категории со счётчиками открытых тендеров в базе."""
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    try:
        key = (os.path.getmtime(F_CACHE), json.dumps(settings["categories"], ensure_ascii=False))
    except OSError:
        key = (0, "")
    if _catcount["key"] != key:
        tenders = load(F_CACHE, [])
        now = datetime.now()
        open_ = [t for t in tenders if not (scraper.parse_date(t.get("deadline", "")) or now) < now
                 and (t.get("status") in (None, "", "Приём заявок"))]
        ids = {t["id"] for t in open_}
        pc = catlib.counts(open_, ids)
        uc = {c["name"]: sum(1 for t in open_ if scraper.match_tender(t, c.get("keywords", []), c.get("exclude", [])))
              for c in settings["categories"]}
        _catcount.update(key=key, data={"presets": pc, "mine": uc, "open": len(open_)})
    d = _catcount["data"]
    return jsonify(presets=[{"id": p["id"], "icon": p["icon"], "name": p["name"], "type": p["type"],
                             "count": d["presets"].get(p["id"], 0), "words": [w.rstrip("=") for w in p["kw"]][:12]}
                            for p in catlib.PRESETS],
                   mine=[{"name": c["name"], "count": d["mine"].get(c["name"], 0), "active": c.get("active", True) is not False,
                          "words": c.get("keywords", [])} for c in settings["categories"]],
                   open=d["open"])


def _in_cat(t, cat, user_cats):
    """cat: 'p:<id>' — готовая, 'u:<название>' — ваша, 'mine' — все ваши включённые."""
    if not cat:
        return True
    if cat.startswith("p:"):
        p = catlib.BY_ID.get(cat[2:])
        return bool(p and catlib.match(t, p))
    if cat == "mine":
        return any(scraper.match_tender(t, c.get("keywords", []), c.get("exclude", []))
                   for c in user_cats if c.get("active", True) is not False)
    name = cat[2:] if cat.startswith("u:") else cat
    c = next((c for c in user_cats if c["name"] == name), None)
    return bool(c and scraper.match_tender(t, c.get("keywords", []), c.get("exclude", [])))


_PLACES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "places.json"), encoding="utf-8"))
REGIONS = [(r["id"], r["name"], r["rx"]) for r in _PLACES["regions"]]
REG_EXTRA = [("rep", "Республиканские"), ("none", "Не указано")]
_REG_RX = [(r["id"], re.compile(r["rx"], re.I), [(c[0], re.compile(c[1], re.I)) for c in r["cities"]]) for r in _PLACES["regions"]]
_REP_RX = re.compile(_PLACES["rep_rx"], re.I)
_PLACE_IDX = {}   # копия справочника на запрос: id → порядок, для сортировки «по месту»
for _i, (_k, _n, _r) in enumerate(REGIONS + [(x[0], x[1], "") for x in REG_EXTRA]):
    _PLACE_IDX[_k] = _i


def place_of(t):
    """(область, город) тендера: город по любому полю (он однозначно даёт область), иначе область по полю
    «Город / область», заказчику, названию; без области — «rep» (республиканские: министерства, национальные) или «none»."""
    srcs = [(x or "").lower().replace("ё", "е") for x in (t.get("region"), t.get("org"), t.get("name"))]
    reg = ""
    for low in srcs:
        for k, rx, cities in _REG_RX:
            for cn, crx in cities:
                if crx.search(low):
                    return k, cn
            if not reg and rx.search(low):
                reg = k
        if reg:
            break
    if reg:
        return reg, ""
    if _REP_RX.search(srcs[1] + " " + srcs[2]):
        return "rep", ""
    return "none", ""


def region_of(t):
    """Область тендера (bish, osh, …, rep, none)."""
    return place_of(t)[0]


@app.post("/api/results")
def results():
    """Поиск по базе объявлений: слово И категория вместе (любое можно не задавать)."""
    b = request.json or {}
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    query = (b.get("query") or "").strip()
    cats_all = settings["categories"]
    cat = b.get("cat") or ""
    if not cat and b.get("categories"):  # старый формат: список ваших категорий
        cat = "u:" + b["categories"][0] if len(b["categories"]) == 1 else "mine"
    excl = [x for x in (b.get("exclude") or "").split(",") if x.strip()]
    tenders = load(F_CACHE, [])
    out = []
    for phrase in (query.split(",") if query else [""]):
        out += scraper.filter_and_sort(
            tenders, [], excl, float(b.get("min_amount") or 0), float(b.get("max_amount") or 0),
            b.get("types") or [], False, b.get("sort", "relevance"), query=phrase, match_all=True)
    seen, uniq = set(), []
    for t in out:
        if t["id"] not in seen and _in_cat(t, cat, cats_all):
            seen.add(t["id"])
            uniq.append(t)
    if b.get("sort", "relevance") == "relevance" and not query:  # без слова — сначала новые
        uniq.sort(key=lambda x: -((scraper.parse_date(x.get("published", "")) or datetime(2000, 1, 1)) - datetime(2000, 1, 1)).total_seconds())
    src_counts = {}
    for t in uniq:
        k = t.get("source") or "gov"
        src_counts[k] = src_counts.get(k, 0) + 1
    want = b.get("sources")
    if want:
        uniq = [t for t in uniq if (t.get("source") or "gov") in want]
    max_days = float(b.get("max_days") or 0)
    if max_days:
        uniq = [t for t in uniq if t.get("days_left") is not None and t["days_left"] <= max_days]
    reg_counts, city_counts = {}, {}
    want_reg = b.get("regions") or []
    for t in uniq:
        t["reg"], t["city"] = place_of(t)
        reg_counts[t["reg"]] = reg_counts.get(t["reg"], 0) + 1
        if t["city"] and t["reg"] in want_reg:
            city_counts[t["city"]] = city_counts.get(t["city"], 0) + 1
    if want_reg:
        uniq = [t for t in uniq if t["reg"] in want_reg]
    want_city = b.get("cities") or []
    if want_city:
        uniq = [t for t in uniq if t["city"] in want_city]
    if b.get("sort") == "place":   # по месту: области по порядку, внутри — по сроку
        uniq.sort(key=lambda x: (_PLACE_IDX.get(x["reg"], 99), x.get("city") == "", x.get("city") or "",
                                 x.get("days_left") if x.get("days_left") is not None else 9999))
    gstore = load(F_GUAR, {})
    attach_guar(uniq, gstore)
    gf = b.get("guar") or ""
    guar_pending = 0
    if gf:
        unknown = [t for t in uniq if t["guar"] is None and _is_open(t)]
        guar_pending = len(unknown)
        if unknown:   # проверим их в первую очередь
            q = [t["id"] for t in unknown if t["id"] not in _guar["queue"]]
            _guar["queue"] = q[:200] + _guar["queue"]

        def gk(t):
            return ((t.get("guar") or {}).get("gokz") or {}).get("kind")
        uniq = [t for t in uniq if (gk(t) == "decl") == (gf == "nogokz") and gk(t)]
    hist, fav = load(F_HISTORY, {}), load(F_FAV, {})
    for t in uniq:
        t.setdefault("source_name", "Госзакупки КР")
        t["site_category"] = t.get("category", "")
        t["category"] = ", ".join(_cat_names(t, cats_all))
        t["prepared"] = hist.get(t["id"])
        t["fav"] = t["id"] in fav
    open_, closed = [], []
    for t in uniq:
        st = t.get("status") or ""
        is_closed = (t.get("days_left") is not None and t["days_left"] < 0) or (st and st != "Приём заявок")
        (closed if is_closed else open_).append(t)
    if not b.get("only_open", True):
        open_, closed = open_ + closed, []
    lim = max(100, min(20000, int(b.get("limit") or 500)))
    try:   # пометка из своей базы рынка: «план выше рынка на 12 %» / «рынок: обычно −8 % от плана»
        mc = mdb()
        for t in open_[:lim]:
            m = marketdb.tender_mark(mc, t)
            if m:
                t["mkt"] = m
    except Exception:
        errlog.exc()
    return jsonify(items=open_[:lim], total_open=len(open_), closed=closed[:150], total_cached=len(tenders), query=query, cat=cat,
                   src_counts=src_counts, sources=[{"id": x["id"], "name": x["name"]} for x in search_sources(False)],
                   guar_pending=guar_pending, reg_counts=reg_counts,
                   regions=[{"id": k, "name": n} for k, n, _ in REGIONS] + [{"id": k, "name": n} for k, n in REG_EXTRA],
                   city_counts=city_counts,
                   cities=[{"reg": r["id"], "name": c[0]} for r in _PLACES["regions"] for c in r["cities"] if r["id"] in want_reg])


# ---------------------------------------------------------------- наборы фильтров поиска («Мои наборы»)
F_PRESETS = os.path.join(DATA, "search_presets.json")
_PRESET_KEYS = ("query", "cat", "sources", "types", "guar", "min_amount", "max_amount", "exclude", "only_open", "sort",
                "max_days", "regions", "cities")


@app.get("/api/presets")
def presets_list():
    return jsonify(items=load(F_PRESETS, []))


@app.post("/api/presets")
def presets_add():
    b = request.json or {}
    f = {k: v for k, v in (b.get("f") or {}).items() if k in _PRESET_KEYS}
    name = (b.get("name") or "Набор").strip()[:60]
    items = [x for x in load(F_PRESETS, []) if x.get("name") != name]
    items.append({"name": name, "f": f})
    save(F_PRESETS, items[-20:])
    return jsonify(ok=True, items=items[-20:])


@app.post("/api/presets/del")
def presets_del():
    i = int((request.json or {}).get("i", -1))
    items = load(F_PRESETS, [])
    if 0 <= i < len(items):
        items.pop(i)
        save(F_PRESETS, items)
    return jsonify(ok=True, items=items)


# ---------------------------------------------------------------- избранное
def _fav_groups(t, cats):
    from datetime import datetime as _dt
    names = _cat_names(t, cats)
    dl = scraper.parse_date(t.get("deadline", ""))
    if dl is None:
        st = "Срок не указан"
    else:
        d = (dl - _dt.now()).total_seconds() / 86400
        st = "Приём закрыт" if d < 0 else "Срочно (до 3 дней)" if d < 3 else "Идёт приём заявок"
    return {"category": names or ["Без категории"], "type": t.get("type") or "Вид не указан",
            "org": t.get("org") or "—",
            "method": scraper.METHODS_RU.get(t.get("method", ""), t.get("method") or "—"),
            "status": st, "site": t.get("source_name") or "Госзакупки КР"}


@app.post("/api/fav/<tid>")
def fav_toggle(tid):
    fav = load(F_FAV, {})
    b = request.json or {}
    if tid in fav and "note" not in b:
        fav.pop(tid)
        on = False
    else:
        t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None) or fav.get(tid)
        if not t:
            return jsonify(error="Тендер не найден"), 404
        fav[tid] = {**fav.get(tid, {}), **{k: v for k, v in t.items() if k != "detail"},
                    "added": fav.get(tid, {}).get("added") or time.strftime("%d.%m.%Y %H:%M")}
        if "note" in b:
            fav[tid]["note"] = b["note"]
        on = True
    save(F_FAV, fav)
    return jsonify(ok=True, fav=on)


@app.get("/api/favorites")
def favorites():
    from datetime import datetime as _dt
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    hist = load(F_HISTORY, {})
    items = []
    for tid, t in load(F_FAV, {}).items():
        t = dict(t)
        t["groups"] = _fav_groups(t, settings["categories"])
        dl = scraper.parse_date(t.get("deadline", ""))
        t["days_left"] = round((dl - _dt.now()).total_seconds() / 86400, 1) if dl else None
        t["method_ru"] = scraper.METHODS_RU.get(t.get("method", ""), t.get("method", ""))
        t["prepared"] = hist.get(tid)
        items.append(t)
    attach_guar(items)
    items.sort(key=lambda x: (x["days_left"] is None or x["days_left"] < 0,
                              x["days_left"] if x["days_left"] is not None else 1e9))
    return jsonify(items=items, refreshing=state.get("fav_running", False), log=state.get("fav_log", ""))


def _refresh_fav_from(items):
    fav = load(F_FAV, {})
    by = {t["id"]: t for t in items}
    changed = False
    for tid in fav:
        if tid in by:
            fav[tid].update({k: v for k, v in by[tid].items()
                             if k in ("deadline", "amount", "name", "org", "method", "type")})
            changed = True
    if changed:
        save(F_FAV, fav)


def _refresh_favorites():
    state.update(fav_running=True, fav_log="Обновляю избранное…")
    fav = load(F_FAV, {})
    ok = 0
    try:
        for i, (tid, t) in enumerate(list(fav.items()), 1):
            state["fav_log"] = f"Проверяю {i} из {len(fav)}: {t.get('name', '')[:60]}"
            try:
                det = scraper.fetch_detail(t, session)
                guar_put({**t, "id": tid}, det)
                f = det.get("fields", {})
                if f.get("_deadline"):
                    t["deadline"] = f["_deadline"]
                for key in ("Статус", "Status", "status", "Статус объявления"):
                    if f.get(key):
                        t["site_status"] = f[key]
                t["updated"] = time.strftime("%d.%m.%Y %H:%M")
                t.pop("update_error", None)
                ok += 1
            except Exception:
                t["update_error"] = time.strftime("%d.%m.%Y %H:%M")
        save(F_FAV, fav)
    finally:
        state.update(fav_running=False, fav_log=f"Обновлено: {ok} из {len(fav)} ({time.strftime('%H:%M')})")


@app.post("/api/favorites/refresh")
def favorites_refresh():
    if not state.get("fav_running"):
        threading.Thread(target=_refresh_favorites, daemon=True).start()
    return jsonify(ok=True)


# ---------- карточки объявлений: хранятся на компьютере, сверяются с сайтом в фоне ----------
CARDS = os.path.join(DATA, "cards")
CARD_FRESH = 6 * 3600          # открытую карточку старше 6 ч — перепроверить в фоне
_cache_lock = threading.RLock()
_cards = {"queue": [], "now": "", "checked": 0, "changed": 0, "last": 0, "fail": {}, "inn_q": [], "info": 0, "purged": 0}
_bg = {"running": False, "last": 0, "log": "", "found": 0, "at": ""}


def _card_path(tid):
    return os.path.join(CARDS, re.sub(r"[^\w.-]", "_", str(tid))[:120] + ".json")


def card_get(tid):
    try:
        with open(_card_path(tid), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def _card_sig(det):
    f = det.get("fields") or {}
    status = next((str(f[k]) for k in ("Статус", "Status", "status", "Статус объявления") if f.get(k)), "")
    return {"deadline": str(f.get("_deadline") or ""), "status": status[:80],
            "lots": [[str(l.get("number") or i + 1), (l.get("name") or "").strip()[:150], str(l.get("amount") or "")]
                     for i, l in enumerate(det.get("lots") or [])],
            "files": sorted({(a.get("name") or "").strip() for a in det.get("attachments") or [] if isinstance(a, dict)} - {""}),
            "req": len(det.get("requirements") or [])}


def card_diff(a, b):
    """Что изменилось в объявлении между двумя проверками — понятными словами."""
    out = []
    if a.get("deadline") and b.get("deadline") and a["deadline"] != b["deadline"]:
        out.append(f"Срок подачи: {a['deadline']} → {b['deadline']}")
    if a.get("status") and b.get("status") and a["status"] != b["status"]:
        out.append(f"Статус: {a['status']} → {b['status']}")
    la, lb = {x[0]: x for x in a.get("lots") or []}, {x[0]: x for x in b.get("lots") or []}
    if la and lb and len(la) != len(lb):
        out.append(f"Лотов было {len(la)}, стало {len(lb)}")
    for n, x in lb.items():
        y = la.get(n)
        if not y:
            continue
        if y[2] and x[2] and y[2] != x[2]:
            out.append(f"Лот {n}: сумма {y[2]} → {x[2]}")
        if y[1] and x[1] and y[1] != x[1]:
            out.append(f"Лот {n}: изменено название — {x[1][:80]}")
    fa, fb = set(a.get("files") or []), set(b.get("files") or [])
    out += [f"Добавлен файл: {x}" for x in sorted(fb - fa)[:5]]
    out += [f"Убран файл: {x}" for x in sorted(fa - fb)[:5]]
    if a.get("req") and b.get("req") and a["req"] != b["req"]:
        out.append(f"Требований было {a['req']}, стало {b['req']}")
    return out


def card_put(t, det):
    """Сохранить свежую карточку; вернуть (запись, список изменений). Неполную карточку хорошей не затираем."""
    if det.get("warning") or not (det.get("fields") or det.get("lots")):
        return None, []
    old = card_get(t["id"]) or {}
    sig = _card_sig(det)
    ch = card_diff(old["sig"], sig) if old.get("sig") else []
    now = time.time()
    hist = old.get("changes") or []
    if ch:
        hist = ([{"at": now, "time": time.strftime("%d.%m.%Y %H:%M"), "what": ch}] + hist)[:20]
    rec = {"id": t["id"], "name": t.get("name", ""), "url": t.get("url", ""), "at": now, "first": old.get("first") or now,
           "sig": sig, "changes": hist, "det": det}
    os.makedirs(CARDS, exist_ok=True)
    pth = _card_path(t["id"])
    with open(pth + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, default=str)
    os.replace(pth + ".tmp", pth)
    return rec, ch


def card_info(rec, fetched):
    """Короткая справка для окна: когда сохранено, из базы или только что с сайта, что менялось."""
    if not rec:
        return {"at": 0, "fetched": fetched, "changes": []}
    return {"at": rec.get("at", 0), "time": time.strftime("%d.%m.%Y %H:%M", time.localtime(rec.get("at", 0))),
            "fetched": fetched, "changes": (rec.get("changes") or [])[:5]}


def card_queue(tid):
    if tid not in _cards["queue"]:
        _cards["queue"].insert(0, tid)
        del _cards["queue"][50:]


def _detail_fetch(t, progress=None, headless=True):
    if _is_tk(t):
        if progress:
            progress("Открываю объявление и читаю его файлы…")
        return _tk_card(t)
    return scraper.fetch_detail_full(t, progress=progress, headless=headless, save_dir=os.path.join(DATA, "letters"))


def _cache_patch(tid, upd):
    """Поправить одно объявление в списке, не затирая то, что параллельно дописал поиск."""
    with _cache_lock:
        cache = load(F_CACHE, [])
        for x in cache:
            if x["id"] == tid:
                x.update(upd)
                save(F_CACHE, cache)
                return True
    return False


def _card_apply(t, det, ch):
    """Изменения с сайта — в список, избранное и уведомления."""
    f = det.get("fields") or {}
    upd = {}
    if f.get("_deadline"):
        upd["deadline"] = f["_deadline"]
    st_ = _card_sig(det)["status"]
    if st_:
        upd["site_status"] = st_
    if upd:
        _cache_patch(t["id"], upd)
    fav = load(F_FAV, {})
    if t["id"] in fav:
        fav[t["id"]].update(upd, updated=time.strftime("%d.%m.%Y %H:%M"))
        save(F_FAV, fav)
    if ch and (t["id"] in fav or t["id"] in load(F_AUTO, {}).get("finds", {})):
        push_notice("changed", t["id"], f"Изменилось объявление: {t.get('name', '')[:80]}", "; ".join(ch)[:400])


def card_refresh(t):
    """Фоном перечитать карточку с сайта и сверить с сохранённой."""
    tid = t["id"]
    try:
        det = _detail_fetch(dict(t), headless=True)
    except Exception:  # noqa: BLE001 — сайт не ответил: попробуем позже
        _cards["fail"][tid] = time.time()
        return None
    rec, ch = card_put(t, det)
    if not rec:
        _cards["fail"][tid] = time.time()
        return None
    _cards["fail"].pop(tid, None)
    _cards["checked"] += 1
    _cards["last"] = time.time()
    try:
        if det.get("fields"):
            guar_put(t, det)
    except Exception:  # noqa: BLE001
        errlog.exc()
    if ch:
        _cards["changed"] += 1
    _card_apply(t, det, ch)
    return ch


def _cards_todo():
    """Что перечитать: сначала открытое пользователем, избранное и находки (раз в 3 ч), потом уже сохранённые (раз в 12 ч),
    потом новые открытые объявления за последнюю неделю (один раз)."""
    now_ts, now = time.time(), datetime.now()
    cache = {t["id"]: t for t in load(F_CACHE, [])}
    fav = load(F_FAV, {})
    finds = load(F_AUTO, {}).get("finds", {})

    def age(tid):
        try:
            return now_ts - os.path.getmtime(_card_path(tid))
        except OSError:
            return 1e12

    def ok(t):
        return t and (t.get("kind") or "") != "generic" and t.get("url") and now_ts - _cards["fail"].get(t["id"], 0) > 3 * 3600

    out, seen = [], set()

    def add(t, max_age):
        if ok(t) and t["id"] not in seen and age(t["id"]) > max_age:
            seen.add(t["id"])
            out.append(t)
    for tid in list(_cards["queue"]):
        add(cache.get(tid) or fav.get(tid) and {**fav[tid], "id": tid}, 60)
        _cards["queue"].remove(tid)
    for tid in list(fav) + list(finds):
        t = cache.get(tid) or (fav.get(tid) and {**fav[tid], "id": tid})
        if t and _is_open(t, now):
            add(t, 3 * 3600)
    open_ = [t for t in cache.values() if _is_open(t, now)]
    for t in open_:
        if os.path.exists(_card_path(t["id"])):
            add(t, 12 * 3600)
    week = now - timedelta(days=7)
    fresh = sorted((t for t in open_ if (scraper.parse_date(t.get("published", "")) or datetime(2000, 1, 1)) >= week),
                   key=lambda x: -((scraper.parse_date(x.get("published", "")) or datetime(2000, 1, 1)) - datetime(2000, 1, 1)).total_seconds())
    for t in fresh:
        add(t, 1e11)
    return out


def _company_info_fetch(ckey, inn, name=""):
    import contacts
    import egz
    info = contacts.egz_company(egz.Egz(), inn)
    marketdb.company_info_save(mdb(), ckey, name, inn, info)
    _cards["info"] += 1


def _company_info_tick():
    """Понемногу дозагружаем открытые сведения об участниках рынка (кто часто участвует — первым)."""
    q = _cards["inn_q"][:]
    del _cards["inn_q"][:]
    try:
        todo = q + [x for x in marketdb.companies_need_info(mdb(), 10) if x[0] not in {y[0] for y in q}]
    except Exception:  # noqa: BLE001 — база рынка ещё не создана
        todo = q
    for ckey, name, inn in todo[:10]:
        if state["running"] or _auto["running"]:
            break
        try:
            _company_info_fetch(ckey, inn, name)
        except Exception:  # noqa: BLE001 — портал не ответил: в следующий раз
            pass
        time.sleep(1)


def _cards_purge():
    """Раз в сутки убираем карточки объявлений, которых больше нет в списке и избранном и которые старше 60 дней."""
    if time.time() - _cards["purged"] < 86400 or not os.path.isdir(CARDS):
        return
    _cards["purged"] = time.time()
    keep = {_card_path(t["id"]) for t in load(F_CACHE, [])} | {_card_path(k) for k in load(F_FAV, {})}
    for fn in os.listdir(CARDS):
        pth = os.path.join(CARDS, fn)
        try:
            if pth not in keep and time.time() - os.path.getmtime(pth) > 60 * 86400:
                os.remove(pth)
        except OSError:
            pass


def cards_loop():
    """Фоновая работа: сверяем сохранённые карточки с сайтом, дозагружаем новые, сведения об участниках.
    Не мешает: пока идёт поиск или автопоиск — ждёт; между объявлениями — пауза."""
    time.sleep(45)
    while True:
        try:
            if state["running"] or _auto["running"] or _bg["running"] or state.get("fav_running"):
                time.sleep(15)
                continue
            _cards_purge()
            if not _mg["busy"]:
                try:
                    os.makedirs(PRICES, exist_ok=True)
                    got = mygoods.scan_folder(PRICES)
                    if got:
                        _mg["last"] = got
                except Exception:
                    errlog.exc(source="Мои товары: папка «Мои прайсы»")
            _company_info_tick()
            todo = _cards_todo()
            if not todo:
                _cards["now"] = ""
                time.sleep(60)
                continue
            for t in todo[:5]:
                if state["running"] or _auto["running"] or _bg["running"]:
                    break
                _cards["now"] = (t.get("name") or "")[:80]
                card_refresh(t)
                time.sleep(4)
            _cards["now"] = ""
        except Exception:
            errlog.exc()
            time.sleep(60)


def bg_list_refresh():
    """Фоновая проверка сайтов: свежие объявления (3 страницы) по активным категориям — в список.
    Без окна «идёт поиск»: кнопки поиска не блокируются."""
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    srcs = search_sources()
    if not srcs or not LIC.active():
        return
    terms = []
    for cat in settings.get("categories", []):
        if cat.get("active", True):
            for kw in cat.get("keywords", [])[:3]:
                terms += search.site_terms(kw)
    _bg.update(running=True, log="проверяю сайты…")
    try:
        items, report = scraper.fetch_all(srcs, pages=3, keywords=list(dict.fromkeys(terms))[:10], kw_pages=1,
                                          progress=lambda m: _bg.update(log=m), debug_dir=DEBUG, latest=True, headless=True)
        if items:
            before = {t["id"] for t in load(F_CACHE, [])}
            _merge_cache(items)
            _bg["found"] = sum(1 for t in items if t["id"] not in before)
        _bg.update(at=time.strftime("%d.%m.%Y %H:%M"), log=f"новых объявлений: {_bg['found']}")
    except Exception:
        errlog.exc(source="Фоновая проверка сайтов", cat="sites", level="warn")
    finally:
        _bg.update(running=False, last=time.time())


def _bg_due():
    st_ = dict(DEFAULT_SETTINGS)
    st_.update(load(F_SETTINGS, {}))
    mins = int(st_.get("bg_minutes") or 0)
    if mins <= 0 or state["running"] or _auto["running"] or _bg["running"]:
        return False
    if not _bg.get("list_t"):     # когда список последний раз пополнялся с сайтов (до запуска — по дате файла)
        _bg["list_t"] = os.path.getmtime(F_CACHE) if os.path.exists(F_CACHE) else 1
    return time.time() - _bg["last"] > mins * 60 and time.time() - _bg["list_t"] > mins * 60


@app.get("/api/detail/<tid>")
def detail(tid):
    """Карточка объявления: из хранилища на компьютере (мгновенно); с сайта — только если её ещё нет или нажали «Обновить»."""
    t = _tender_any(tid)
    if not t:
        return jsonify(error="Тендер не найден в базе"), 404
    rec = None if request.args.get("force") == "1" else card_get(tid)
    fetched = not (rec and rec.get("det"))
    if not fetched:
        det = rec["det"]
        if time.time() - rec.get("at", 0) > CARD_FRESH and _is_open(t):
            card_queue(tid)
    else:
        try:
            st_ = dict(DEFAULT_SETTINGS)
            st_.update(load(F_SETTINGS, {}))
            det = _detail_fetch(t, progress=lambda m: state.update(detail_log=m), headless=not st_.get("show_browser"))
        except Exception as e:
            det = {"fields": {}, "lots": [{"number": "1", "name": t["name"], "amount": t["amount"]}],
                   "requirements": [], "attachments": [], "warning": f"Карточку не удалось загрузить: {e}"}
        rec, ch = card_put(t, det)
        if rec:
            _card_apply(t, det, ch)
        else:
            rec = card_get(tid)       # сайт не открылся — покажем сохранённую ранее, если есть
            if rec and rec.get("det"):
                det = {**rec["det"], "warning": "С сайта сейчас не загрузилось — показана сохранённая карточка."}
    t["card"] = card_info(rec, fetched)
    t["detail"] = det
    g = guar_put(t, det) if det.get("fields") else None
    t["guar"] = g
    pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", (det.get("fields") or {}).get("_gopp", "") or "")
    gk = (g or {}).get("gokz") or {}
    pct_v = pct.group(1).replace(",", ".") if pct else (str(gk["pct"]) if gk.get("kind") == "pct" else "")
    pre = {"percent": pct_v, **load(F_ORGBANK, {}).get(t.get("org", ""), {})}
    if gk.get("kind") == "sum":
        pre["amount"] = gk["sum"]
    pre["decl"] = gk.get("kind") == "decl"
    remembered = load(F_ORGBANK, {}).get(t.get("org", ""), {})
    bk = det.get("bank") or {}
    if bk.get("found"):  # найденное к этому тендеру надёжнее запомненного
        pre.update({k: bk[k] for k in ("account", "bank", "bik") if bk.get(k)})
        pre["from_letter"] = True
        pre["source"] = bk.get("source") or "письмо заказчика"
    elif any(remembered.get(k) for k in ("account", "bik")):
        pre["source"] = "сохранённые ранее реквизиты этой организации"
        (det.setdefault("bank_tried", [])).append({"source": "Сохранённые реквизиты", "ok": True, "note": "вы вводили их раньше для этой организации"})
    oc = det.get("org_card") or {}
    if oc:  # адрес/ИНН/телефон заказчика — пригодятся для договора после победы
        ob = load(F_ORGBUYER, {})
        cur = ob.get(t.get("org", ""), {})
        for k_src, k_dst in (("inn", "buyer_inn"), ("address", "buyer_address"), ("head", "buyer_fio")):
            if oc.get(k_src) and not cur.get(k_dst):
                cur[k_dst] = oc[k_src]
        if cur:
            ob[t.get("org", "")] = cur
            save(F_ORGBUYER, ob)
    t["gopp_prefill"] = pre
    t["out_number"] = COUNTER.peek()
    t["req_analysis"] = _req_analysis(det)
    _cache_patch(tid, {k: t[k] for k in ("detail", "guar", "gopp_prefill", "out_number", "req_analysis") if k in t})
    return jsonify(t)


def _req_analysis(det):
    st_ = dict(DEFAULT_SETTINGS)
    st_.update(load(F_SETTINGS, {}))
    tpls = [f for f in os.listdir(TEMPLATES) if not f.startswith(("~$", "."))]
    std = st_.get("std_docs", "auto") == "always" or (st_.get("std_docs", "auto") == "auto" and not tpls)
    try:
        lib_items = library.scan(COMPANY_FILES, F_LIBCACHE)
    except Exception:
        lib_items = []
    return samples.analyze(det.get("requirements") or [], lib_items, tpls, std)


@app.post("/api/prepare/<tid>")
def prepare(tid):
    t = _tender_any(tid)
    if not t:
        return jsonify(error="Тендер не найден"), 404
    b = request.json or {}
    det = t.get("detail") or {"fields": {}, "lots": [], "requirements": [], "attachments": []}
    lots = []
    for l in b.get("lots", []):
        price = float(l.get("price") or 0)
        lots.append({"number": l.get("number", ""), "name": l.get("name", ""),
                     "qty": float(l.get("qty") or 1), "unit": l.get("unit") or "компл.",
                     "price": price, "planned": float(l.get("planned") or 0)})
    g = b.get("gopp") or {}
    offer = {"lots": lots, "total": sum(l["price"] for l in lots),
             "delivery": b.get("delivery", ""), "warranty": b.get("warranty", ""), "gopp": g}
    if t.get("org") and any(g.get(k) for k in ("account", "bank", "bik")):
        ob = load(F_ORGBANK, {})
        ob[t["org"]] = {k: g.get(k, "") for k in ("account", "bank", "bik")}
        save(F_ORGBANK, ob)
    t["method_ru"] = scraper.METHODS_RU.get(t.get("method", ""), t.get("method", ""))
    company = load(F_PROFILE, {})
    att = (lambda folder: scraper.download_attachments(det, folder, session)) if b.get("download", True) else None
    lib = library.select_for_tender(library.scan(COMPANY_FILES, F_LIBCACHE), t, det.get("requirements", []))
    try:
        st_ = dict(DEFAULT_SETTINGS)
        st_.update(load(F_SETTINGS, {}))
        ana = _req_analysis(det)
        want = b["sample_keys"] if "sample_keys" in b else ana["samples"]
        keys = [k for k in ana["samples"] if k in want] if b.get("samples", True) else []
        for row in ana["rows"]:
            msgs = []
            for dd in row["docs"]:
                if dd["status"] == "sample" and dd["key"] in keys:
                    msgs.append(f'Образец подготовлен: «{dd["name"]}» (папка Образцы_недостающих_документов)')
                elif dd["status"] in ("get", "expired"):
                    msgs.append(f'НУЖНО ПОЛУЧИТЬ: {dd["name"]}. {dd["note"]}')
            if msgs:
                lib.setdefault("notes", {})[row["req"]] = "; ".join(msgs)
        extra = (lambda folder: samples.generate(keys, t, det, company, offer,
                                                  os.path.join(folder, "Образцы_недостающих_документов"))) if keys else None
        prev = (load(F_HISTORY, {}).get(tid) or {}).get("folder")
        target = prev if prev and os.path.isdir(prev) and _in_output(prev) else pkg_folder(t)
        folder, zpath, files = documents.build_package(t, det, company, offer, out_root(), TEMPLATES, att, lib,
                                                       std_docs=st_.get("std_docs", "auto"), counter=COUNTER,
                                                       extra_func=extra, folder=target)
    except Exception as e:
        errlog.exc()
        return jsonify(error=str(e)), 500
    hist = load(F_HISTORY, {})
    old = dict(hist.get(tid) or {})          # при повторной подготовке не теряем отметку «ГОКЗ вернули»
    hist[tid] = {"date": time.strftime("%d.%m.%Y %H:%M"), "folder": folder, "zip": zpath,
                 "total": offer["total"], "name": t.get("name", ""), "number": t.get("number", ""),
                 "org": t.get("org", ""), "deadline": t.get("deadline", ""), "url": t.get("url", ""),
                 "prices": [l["price"] for l in lots], "delivery": offer["delivery"], "warranty": offer["warranty"],
                 "lots": lots, "place": next((l.get("place") for l in det.get("lots", []) if l.get("place")), ""),
                 "lib_files": [{"path": f["path"], "type": f["type"]} for f in lib["files"]]}
    # ГОКЗ: что внесли за участие — держим в отчётах, пока не вернут
    gl = (t.get("guar") or load(F_GUAR, {}).get(tid) or {})
    gk = gl.get("gokz") or {}
    try:
        g_amt = float(str(g.get("amount") or "").replace(" ", "").replace(",", ".") or 0)
    except ValueError:
        g_amt = 0
    g_pct = g.get("percent") or (gk.get("pct") if gk.get("kind") == "pct" else "")
    if not g_amt and g_pct:
        try:
            g_amt = round(float(t.get("amount") or 0) * float(str(g_pct).replace(",", ".")) / 100, 2)
        except ValueError:
            g_amt = 0
    if not g_amt and gk.get("kind") == "sum":
        g_amt = gk["sum"]
    hist[tid]["gokz"] = old.get("gokz") if (old.get("gokz") or {}).get("returned") else (
        {"sum": g_amt, "pct": g_pct, "returned": False} if g_amt or g_pct else {"decl": True} if gk.get("kind") == "decl" else None)
    gi = gl.get("goik") or {}
    hist[tid]["goik"] = old.get("goik") or ({"pct": gi.get("pct"), "returned": False} if gi.get("kind") == "pct" else
                                            {"sum": gi.get("sum"), "returned": False} if gi.get("kind") == "sum" else None)
    save(F_HISTORY, hist)
    track_add(tid, t, auto=True)
    pdf = pdf_start(tid) if _settings().get("pdf_auto", True) else ""
    return jsonify(pdf=pdf, folder=folder, zip=_rel_zip(zpath), files=[os.path.relpath(f, folder) for f in files],
                   lib_missing=lib["missing"],
                   lib_files=[{"file": f["file"], "type_name": f["type_name"], "why": f.get("why", "")} for f in lib["files"]])


def _hist_guar(tid, h, gstore=None):
    """ГОКЗ/ГОИД пакета: сохранённые при подготовке, а для старых пакетов — из карточки объявления."""
    gstore = load(F_GUAR, {}) if gstore is None else gstore
    gk = h.get("gokz") if "gokz" in h else None
    if "gokz" not in h:
        c = (gstore.get(tid) or {}).get("gokz") or {}
        if c.get("kind") in ("pct", "sum"):
            planned = sum(float(l.get("planned") or 0) for l in h.get("lots", [])) or 0
            gk = {"pct": c.get("pct", ""), "sum": guarlib.amount(c, planned), "returned": False, "guess": True}
        elif c.get("kind") == "decl":
            gk = {"decl": True}
    gi = h.get("goik") if "goik" in h else (gstore.get(tid) or {}).get("goik")
    if gi and "returned" not in gi:
        gi = {"pct": gi.get("pct"), "sum": gi.get("sum"), "returned": False}
    if gi and gi.get("pct") and not gi.get("sum") and h.get("total"):
        gi = {**gi, "sum": round(float(h["total"]) * float(gi["pct"]) / 100, 2)}   # ГОИД — от цены договора
    return gk, gi or None


@app.get("/api/history")
def history():
    hist = load(F_HISTORY, {})
    items = []
    tr = load(F_TRACK, {})
    gstore = load(F_GUAR, {})
    for tid, h in hist.items():
        if os.path.exists(h.get("folder", "")):
            it = {"id": tid, **h, "zip": _rel_zip(h.get("zip", "")) if h.get("zip") else ""}
            it["won"] = bool(((tr.get(tid) or {}).get("summary") or {}).get("win"))
            it["gokz"], it["goik"] = _hist_guar(tid, h, gstore)
            items.append(it)
    items.sort(key=lambda x: x.get("date", "")[6:10] + x.get("date", "")[3:5] + x.get("date", "")[:2] + x.get("date", "")[11:], reverse=True)
    owe = [(i, k) for i in items for k in ("gokz", "goik")
           if (i.get(k) or {}).get("returned") is False and not (i.get(k) or {}).get("decl") and (k == "gokz" or i["won"])]
    return jsonify(items=items, owe_count=len(owe), owe_sum=sum(float((i[k] or {}).get("sum") or 0) for i, k in owe))


@app.post("/api/history/<tid>/guar")
def history_guar(tid):
    """Отметить: ГОКЗ / ГОИД вернули (или не вернули), поправить сумму."""
    b = request.json or {}
    kind = b.get("kind")
    if kind not in ("gokz", "goik"):
        return jsonify(error="?"), 400
    hist = load(F_HISTORY, {})
    h = hist.get(tid)
    if not h:
        return jsonify(error="Пакет не найден"), 404
    g = dict(_hist_guar(tid, h)[0 if kind == "gokz" else 1] or {})
    if "returned" in b:
        g["returned"] = bool(b["returned"])
        g["returned_at"] = time.strftime("%d.%m.%Y") if g["returned"] else ""
    if "sum" in b:
        try:
            g["sum"] = max(0.0, float(str(b["sum"]).replace(" ", "").replace(",", ".")))
            g.pop("guess", None)
            g.pop("decl", None)
            g.setdefault("returned", False)
        except ValueError:
            return jsonify(error="Сумма — числом"), 400
    if b.get("paid_at"):
        g["paid_at"] = str(b["paid_at"])[:10]
    h[kind] = g
    save(F_HISTORY, hist)
    return jsonify(ok=True, guar=g)


# ---------------------------------------------------------------- удаление тендеров
def _closed_days(t, now=None):
    """Сколько дней назад закончился приём заявок (None — ещё открыт / срок неизвестен)."""
    now = now or datetime.now()
    dl = scraper.parse_date(t.get("deadline", ""))
    st = t.get("status") or ""
    if dl and dl < now:
        return (now - dl).days
    if st and st != "Приём заявок":      # завершён / отменён раньше срока
        return 0 if dl else 9999
    return None


def _in_output(path):
    try:
        if not path:
            return False
        ap = os.path.abspath(path)
        for r in doc_roots():
            try:
                if os.path.commonpath([ap, r]) == r and ap != r:
                    return True
            except ValueError:
                continue
        return False
    except ValueError:
        return False


def _footprint(tid, stores):
    """Что есть в программе по этому тендеру."""
    cache, fav, hist, tr, finds = stores
    h = hist.get(tid) or {}
    gk, gi = _hist_guar(tid, h, stores_guar[0]) if h else (None, None)
    won = bool(((tr.get(tid) or {}).get("summary") or {}).get("win"))
    t = cache.get(tid) or fav.get(tid) or h or tr.get(tid) or (finds.get(tid) or {}).get("t") or {}
    return {
        "id": tid, "name": t.get("name", ""), "number": t.get("number", ""), "org": t.get("org", ""),
        "deadline": t.get("deadline", ""),
        "in": [n for n, ok in (("base", tid in cache), ("fav", tid in fav), ("packs", tid in hist),
                                ("track", tid in tr), ("finds", tid in finds)) if ok],
        "folder": h.get("folder") if _in_output(h.get("folder")) and os.path.isdir(h.get("folder", "")) else "",
        "zip": h.get("zip") if _in_output(h.get("zip")) and os.path.isfile(h.get("zip", "")) else "",
        "owe": bool(gk and gk.get("returned") is False and not gk.get("decl")) or bool(won and gi and gi.get("returned") is False),
        "won": won,
    }


stores_guar = [{}]


def _stores():
    stores_guar[0] = load(F_GUAR, {})
    return ({t["id"]: t for t in load(F_CACHE, [])}, load(F_FAV, {}), load(F_HISTORY, {}), load(F_TRACK, {}),
            load(F_AUTO, {}).get("finds", {}))


def _to_trash(path):
    os.makedirs(TRASH, exist_ok=True)
    dst = os.path.join(TRASH, time.strftime("%Y-%m-%d_%H%M%S_") + os.path.basename(path.rstrip("/\\")))
    n = 1
    while os.path.exists(dst):
        dst = f"{dst}_{n}"
        n += 1
    shutil.move(path, dst)
    return dst


def _trash_purge(days=30):
    if not os.path.isdir(TRASH):
        return
    for n in os.listdir(TRASH):
        pth = os.path.join(TRASH, n)
        try:
            if time.time() - os.path.getmtime(pth) > days * 86400:
                shutil.rmtree(pth) if os.path.isdir(pth) else os.remove(pth)
        except OSError:
            pass


def delete_tenders(ids, mode="list", where=None):
    """mode: list — убрать тендер из программы, документы на диске остаются;
    all — вместе со всеми данными: папка пакета, ZIP, «после победы» → Корзина, уведомления, ГОКЗ.
    where — из каких разделов (по умолчанию — отовсюду)."""
    where = set(where or ("base", "fav", "packs", "track", "finds"))
    ids = set(ids)
    if not ids:
        return {"count": 0, "files": 0}
    hist = load(F_HISTORY, {})
    files = 0
    if mode == "all" and "packs" in where:
        for tid in ids:
            h = hist.get(tid) or {}
            for key in ("folder", "zip"):
                pth = h.get(key)
                if _in_output(pth) and os.path.exists(pth):
                    try:
                        _to_trash(pth)
                        files += 1
                    except OSError:
                        errlog.exc()
    if "packs" in where:
        save(F_HISTORY, {k: v for k, v in hist.items() if k not in ids})
    if "fav" in where:
        fav = load(F_FAV, {})
        if ids & set(fav):
            save(F_FAV, {k: v for k, v in fav.items() if k not in ids})
    if "track" in where:
        tr = load(F_TRACK, {})
        if ids & set(tr):
            save(F_TRACK, {k: v for k, v in tr.items() if k not in ids})
    if "finds" in where:
        au = load(F_AUTO, {})
        if ids & set(au.get("finds", {})):
            au["finds"] = {k: v for k, v in au["finds"].items() if k not in ids}
            save(F_AUTO, au)
    if "base" in where:
        cache = load(F_CACHE, [])
        if any(t["id"] in ids for t in cache):
            save(F_CACHE, [t for t in cache if t["id"] not in ids])
        gone = load(F_DELETED, {})
        now = time.time()
        gone.update({tid: now for tid in ids})
        save(F_DELETED, {k: v for k, v in gone.items() if now - v < 180 * 86400})
    if mode == "all":
        g = load(F_GUAR, {})
        if ids & set(g):
            save(F_GUAR, {k: v for k, v in g.items() if k not in ids})
        nt = load(F_NOTIFY, [])
        if any(n.get("tid") in ids for n in nt):
            save(F_NOTIFY, [n for n in nt if n.get("tid") not in ids])
    return {"count": len(ids), "files": files}


def _old_ids(days, where, keep_owe=True, keep_won=True):
    stores = _stores()
    cache, fav, hist, tr, finds = stores
    now = datetime.now()
    sets = {"base": cache, "fav": fav, "packs": hist, "track": tr, "finds": {k: (v.get("t") or {}) for k, v in finds.items()}}
    out = {}
    for w in where:
        for tid, t in sets.get(w, {}).items():
            if tid in out:
                continue
            src = cache.get(tid) or t
            if not src.get("deadline") and w == "packs":
                src = {**src, "deadline": hist[tid].get("deadline", "")}
            d = _closed_days(src, now)
            if d is None or d < days:
                continue
            out[tid] = _footprint(tid, stores)
    skipped = {"owe": 0, "won": 0}
    res = []
    for f in out.values():
        if keep_owe and f["owe"]:
            skipped["owe"] += 1
            continue
        if keep_won and f["won"]:
            skipped["won"] += 1
            continue
        res.append(f)
    return res, skipped


@app.post("/api/cleanup/preview")
def cleanup_preview():
    b = request.json or {}
    if b.get("ids"):   # один / несколько выбранных
        stores = _stores()
        return jsonify(items=[_footprint(t, stores) for t in b["ids"]])
    items, skipped = _old_ids(int(b.get("days") or 30), b.get("where") or ["base", "fav", "packs", "track", "finds"],
                              b.get("keep_owe", True), b.get("keep_won", True))
    by = {w: sum(1 for f in items if w in f["in"]) for w in ("base", "fav", "packs", "track", "finds")}
    return jsonify(count=len(items), by=by, skipped=skipped, folders=sum(1 for f in items if f["folder"]),
                   sample=[{k: f[k] for k in ("name", "number", "deadline")} for f in items[:8]])


@app.post("/api/cleanup")
def cleanup():
    b = request.json or {}
    mode = "all" if b.get("mode") == "all" else "list"
    where = b.get("where") or ["base", "fav", "packs", "track", "finds"]
    if b.get("ids"):
        ids = b["ids"]
    else:
        items, _ = _old_ids(int(b.get("days") or 30), where, b.get("keep_owe", True), b.get("keep_won", True))
        ids = [f["id"] for f in items]
    r = delete_tenders(ids, mode, where)
    return jsonify(ok=True, **r)


# ---------------------------------------------------------------- PDF-копии документов
_pdf = {"lock": threading.Lock(), "running": set()}


def _hist_set(tid, **kw):
    hist = load(F_HISTORY, {})
    if tid in hist:
        hist[tid].setdefault("pdf", {}).update(kw)
        save(F_HISTORY, hist)


def _rezip(folder):
    """Пересобрать ZIP пакета, чтобы в нём были и PDF."""
    zpath = folder + ".zip"
    tmp = zpath + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(folder):
            for fn in files:
                if fn.startswith("~$"):
                    continue
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, os.path.dirname(folder)))
    os.replace(tmp, zpath)
    after = os.path.join(folder, "После_победы")
    az = folder + "_после_победы.zip"
    if os.path.isdir(after) and os.path.isfile(az):
        with zipfile.ZipFile(az + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
            for fn in sorted(os.listdir(after)):
                if os.path.isfile(os.path.join(after, fn)) and not fn.startswith("~$"):
                    z.write(os.path.join(after, fn), fn)
        os.replace(az + ".tmp", az)


def _pdf_job(tid):
    try:
        with _pdf["lock"]:          # Word открывается по одному разу — пакеты по очереди
            h = load(F_HISTORY, {}).get(tid) or {}
            folder = h.get("folder", "")
            if not (folder and os.path.isdir(folder)):
                _hist_set(tid, state="error", error="Папки пакета нет на месте")
                return
            files = pdfconv.files_to_convert(folder, only_missing=True)
            _hist_set(tid, state="running", total=len(files), error="")
            r = pdfconv.convert(files)
            try:
                _rezip(folder)
            except OSError as e:
                r["failed"].append(("ZIP", str(e)))
            all_pdf = len([1 for x in pdfconv.files_to_convert(folder) if os.path.isfile(os.path.splitext(x)[0] + ".pdf")])
            _hist_set(tid, state="done" if not r["failed"] else "partial", done=all_pdf, failed=r["failed"][:20],
                      engine=r["engine"], at=time.strftime("%d.%m.%Y %H:%M"), error="")
    except Exception as e:
        errlog.exc()
        _hist_set(tid, state="error", error=str(e)[:300])
    finally:
        _pdf["running"].discard(tid)


def pdf_start(tid):
    if tid in _pdf["running"]:
        return "running"
    if not pdfconv.engine_name():
        _hist_set(tid, state="error", error="Нет Word и LibreOffice — PDF сделать нечем")
        return "noengine"
    _pdf["running"].add(tid)
    _hist_set(tid, state="queued", error="")
    threading.Thread(target=_pdf_job, args=(tid,), daemon=True).start()
    return "started"


@app.get("/api/pdf/<tid>")
def pdf_status(tid):
    h = load(F_HISTORY, {}).get(tid) or {}
    return jsonify(pdf=h.get("pdf") or {}, running=tid in _pdf["running"])


@app.post("/api/pdf/<tid>")
def pdf_make(tid):
    if tid not in load(F_HISTORY, {}):
        return jsonify(error="Пакет не найден"), 404
    r = pdf_start(tid)
    if r == "noengine":
        return jsonify(error="Для PDF нужен Microsoft Word или бесплатный LibreOffice (libreoffice.org) — "
                             "на этом компьютере их нет. Установите один из них и нажмите ещё раз."), 400
    return jsonify(ok=True, state=r)


@app.get("/api/pdf_settings")
def pdf_settings():
    return jsonify(auto=_settings().get("pdf_auto", True), engine=pdfconv.engine_name())


@app.post("/api/pdf_settings")
def pdf_settings_set():
    s_ = load(F_SETTINGS, {})
    s_["pdf_auto"] = bool((request.json or {}).get("auto"))
    save(F_SETTINGS, s_)
    return pdf_settings()


# ---------------------------------------------------------------- где лежат документы тендера
DOC_SECTIONS = [
    ("", "📄 Ваши документы для подачи", "заявка, ценовое предложение, квалификация, декларация, письма"),
    ("Документация_заказчика", "📥 Документация заказчика", "файлы, скачанные из объявления"),
    ("Документы_компании", "🏢 Копии документов компании", "свидетельство, устав, лицензии и т. п. — копии из папки «Документы компании»"),
    ("Образцы_недостающих_документов", "📝 Образцы недостающих документов", "заполните и подпишите сами"),
    ("После_победы", "🏆 После победы", "договор, накладная, счёт, счёт-фактура, акт"),
]


def _ls(folder, rel=""):
    out = []
    try:
        for n in sorted(os.listdir(os.path.join(folder, rel))):
            pth = os.path.join(folder, rel, n)
            if os.path.isfile(pth):
                st = os.stat(pth)
                out.append({"name": n, "rel": os.path.join(rel, n).replace(os.sep, "/"), "path": pth, "size": st.st_size,
                            "time": time.strftime("%d.%m.%Y %H:%M", time.localtime(st.st_mtime))})
    except OSError:
        pass
    return out


@app.get("/api/docs/<tid>")
def tender_docs(tid):
    """Где лежат все документы по тендеру: папка пакета по разделам, ZIP, документы компании, письма, корзина."""
    h = load(F_HISTORY, {}).get(tid) or {}
    t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None) or load(F_FAV, {}).get(tid) or h \
        or load(F_TRACK, {}).get(tid) or (load(F_AUTO, {}).get("finds", {}).get(tid) or {}).get("t") or {}
    folder = h.get("folder") if _in_output(h.get("folder")) and os.path.isdir(h.get("folder", "")) else ""
    sections = []
    if folder:
        known = {d for d, _, _ in DOC_SECTIONS if d}
        for d, title, note in DOC_SECTIONS:
            files = _ls(folder, d)
            if files:
                sections.append({"dir": d, "title": title, "note": note, "path": os.path.join(folder, d) if d else folder,
                                 "files": files})
        for d in sorted(os.listdir(folder)):   # другие подпапки (если вы что-то положили сами)
            if os.path.isdir(os.path.join(folder, d)) and d not in known:
                files = _ls(folder, d)
                if files:
                    sections.append({"dir": d, "title": "📁 " + d.replace("_", " "), "note": "", "path": os.path.join(folder, d),
                                     "files": files})
    zp = h.get("zip") if _in_output(h.get("zip")) and os.path.isfile(h.get("zip", "")) else ""
    lib = [{"name": os.path.basename(f["path"]), "path": f["path"], "type": f.get("type", "")}
           for f in h.get("lib_files", []) if os.path.isfile(f.get("path", ""))]
    letters = []
    ldir = os.path.join(DATA, "letters")
    num = str(t.get("number") or "")
    if os.path.isdir(ldir) and (num or tid):
        letters = [{"name": n} for n in sorted(os.listdir(ldir)) if (num and num in n) or tid in n]
    trash = []
    if os.path.isdir(TRASH) and h.get("folder"):
        base = os.path.basename(h["folder"].rstrip("/\\"))
        trash = [n for n in os.listdir(TRASH) if base and base in n]
    planned = pkg_folder(t) if not h else ""
    return jsonify(tid=tid, name=t.get("name", ""), number=t.get("number", ""), org=t.get("org", ""),
                   prepared=bool(h), date=h.get("date", ""), folder=folder, folder_missing=bool(h.get("folder")) and not folder,
                   zip=zp, zip_name=_rel_zip(zp) if zp else "", zip_size=os.path.getsize(zp) if zp else 0,
                   sections=sections, lib=lib, company_dir=COMPANY_FILES, letters=letters, letters_dir=ldir,
                   trash=trash, trash_dir=TRASH, planned=planned, total=sum(len(x["files"]) for x in sections),
                   local=not phone_access().is_remote(request))


@app.get("/api/docs/<tid>/file")
def tender_doc_file(tid):
    """Скачать файл пакета (с телефона, где папку не открыть)."""
    h = load(F_HISTORY, {}).get(tid) or {}
    folder = h.get("folder", "")
    rel = request.args.get("rel", "")
    pth = os.path.abspath(os.path.join(folder, rel))
    if not _in_output(folder) or not pth.startswith(os.path.abspath(folder) + os.sep) or not os.path.isfile(pth):
        return jsonify(error="Файл не найден"), 404
    return send_file(pth, as_attachment=True, download_name=os.path.basename(pth))


def _pack_path(tid, rel):
    h = load(F_HISTORY, {}).get(tid) or {}
    folder = h.get("folder", "")
    if not folder or not _in_output(folder) or not os.path.isdir(folder):
        raise ValueError("Папка пакета не найдена на компьютере")
    base = os.path.abspath(folder)
    pth = os.path.abspath(os.path.join(base, rel or ""))
    if pth != base and not pth.startswith(base + os.sep):
        raise ValueError("Недопустимый путь")
    return base, pth


def _to_trash(pth):
    os.makedirs(TRASH, exist_ok=True)
    dst = os.path.join(TRASH, time.strftime("%Y%m%d_%H%M%S_") + os.path.basename(pth))
    shutil.move(pth, dst)
    try:
        os.utime(dst)   # 30 дней в корзине считаем с момента удаления
    except OSError:
        pass
    return dst


@app.post("/api/docs/<tid>/upload")
def tender_doc_upload(tid):
    """С телефона: добавить файл в пакет или заменить исправленным. Старая версия уходит в корзину программы (30 дней)."""
    import base64
    b = request.json or {}
    name = re.sub(r'[\\/:*?"<>|\r\n]', "_", (b.get("name") or "").strip()).strip(" .")[:150]
    if not name:
        return jsonify(error="Нет имени файла"), 400
    try:
        data = base64.b64decode(b.get("data") or "", validate=False)
    except Exception:
        return jsonify(error="Файл повреждён при передаче"), 400
    if not data or len(data) > 40 * 1024 * 1024:
        return jsonify(error="Файл пустой или больше 40 МБ"), 400
    try:
        if b.get("replace"):
            base, pth = _pack_path(tid, b["replace"])
            if not os.path.isfile(pth):
                return jsonify(error="Заменяемый файл не найден"), 404
            if os.path.splitext(name)[1].lower() == os.path.splitext(pth)[1].lower():
                target = pth                      # то же расширение — кладём под прежним именем
            else:
                target = os.path.join(os.path.dirname(pth), name)
            _to_trash(pth)
        else:
            base, d = _pack_path(tid, b.get("dir") or "")
            os.makedirs(d, exist_ok=True)
            target = os.path.join(d, name)
            stem, ext = os.path.splitext(target)
            i = 2
            while os.path.exists(target):
                target = f"{stem} ({i}){ext}"
                i += 1
    except ValueError as e:
        return jsonify(error=str(e)), 400
    with open(target, "wb") as f:
        f.write(data)
    notify(f"📱 С телефона {'заменён' if b.get('replace') else 'добавлен'} документ: {os.path.basename(target)}")
    return jsonify(ok=True, name=os.path.basename(target), rel=os.path.relpath(target, base).replace(os.sep, "/"))


@app.post("/api/docs/<tid>/delete")
def tender_doc_delete(tid):
    try:
        base, pth = _pack_path(tid, (request.json or {}).get("rel", ""))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if pth == base or not os.path.isfile(pth):
        return jsonify(error="Файл не найден"), 404
    _to_trash(pth)
    return jsonify(ok=True)


# ------------------------------------------------ поиск по участникам (Портал ЭГЗ), с 1.28.7
F_PARTS_CACHE = os.path.join(DATA, "egz_participants.json")
F_PARTS_RES = os.path.join(DATA, "egz_participants_result.json")


@app.get("/api/participants")
def participants_get():
    import participants
    j = participants.JOB
    res = j.get("result") or load(F_PARTS_RES, None)
    return jsonify(running=j["running"], msg=j["msg"], done=j["done"], total=j["total"], error=j["error"], q=j["q"],
                   presets=[{"id": k, "label": v[0]} for k, v in participants.PRESETS.items()], result=res)


@app.post("/api/participants")
def participants_start():
    import participants
    q = ((request.json or {}).get("q") or "").strip()
    if not q:
        return jsonify(error="Напишите, кого искать среди участников"), 400
    ok = participants.start(q, F_PARTS_CACHE, F_PARTS_RES)
    return jsonify(ok=ok, busy=not ok)


@app.get("/api/folders")
def app_folders():
    """Папки программы на этом компьютере."""
    rows = [("📦 Готовые пакеты документов", out_root(), "по папке на каждый тендер: ваши документы, документация заказчика, «После победы»"),
            ("🏢 Документы компании", COMPANY_FILES, "ваши свидетельство, устав, лицензии — программа берёт их в пакеты"),
            ("📝 Шаблоны документов", TEMPLATES, "ваши шаблоны заявки и писем"),
            ("📑 Шаблоны после победы", TEMPLATES_AFTER, "договор, накладная, счёт, акт"),
            ("💾 Резервные копии", BACKUP_DIR, "файлы .tbbak из «Сохранить все данные»"),
            ("🗑 Корзина", TRASH, "удалённые пакеты — хранятся 30 дней"),
            ("🏦 Письма с реквизитами", os.path.join(DATA, "letters"), "скачанные письма заказчиков о банковских реквизитах")]
    out = []
    for title, pth, note in rows:
        n = size = 0
        if os.path.isdir(pth):
            for r, _, fs in os.walk(pth):
                for f in fs:
                    n += 1
                    try:
                        size += os.path.getsize(os.path.join(r, f))
                    except OSError:
                        pass
        out.append({"title": title, "path": pth, "note": note, "exists": os.path.isdir(pth), "files": n, "size": size})
    return jsonify(root=ROOT, folders=out, local=not phone_access().is_remote(request))


@app.get("/api/docs_dir")
def docs_dir_info():
    st = _settings()
    hist = load(F_HISTORY, {})
    now = datetime.now()
    sample = pkg_folder({"org": "Айыл окмоту Ак-Жол", "number": "26111055"}, now)
    return jsonify(path=out_root(st), custom=bool(st.get("docs_dir")), default=OUTPUT, layout=st.get("docs_layout", "month"),
                   example=sample, month=_month_dir(now), local=not phone_access().is_remote(request),
                   to_move=len(_reorg_plan()), packages=len(hist), win=sys.platform.startswith("win"),
                   pdf_auto=st.get("pdf_auto", True), pdf_engine=pdfconv.engine_name())


def _check_dir(d):
    d = os.path.abspath(os.path.expandvars(os.path.expanduser(d.strip().strip('"'))))
    if os.path.abspath(d).startswith(os.path.abspath(DATA)):
        raise ValueError("Эта папка — служебная папка программы, выберите другую")
    os.makedirs(d, exist_ok=True)
    test = os.path.join(d, ".tenderbot_test")
    with open(test, "w") as f:
        f.write("ok")
    os.remove(test)
    return d


@app.post("/api/docs_dir")
def docs_dir_set():
    """Куда сохранять документы и как раскладывать."""
    if phone_access().is_remote(request):
        return jsonify(error="Папку для документов меняют на компьютере"), 400
    b = request.json or {}
    s_ = load(F_SETTINGS, {})
    if "layout" in b:
        s_["docs_layout"] = "flat" if b["layout"] == "flat" else "month"
    if "path" in b:
        old = out_root()
        new = (b.get("path") or "").strip()
        if new:
            try:
                new = _check_dir(new)
            except Exception as e:
                return jsonify(error=f"Не получается сохранять в эту папку: {e}"), 400
        if os.path.abspath(new or OUTPUT) == os.path.abspath(OUTPUT):
            new = ""
        roots = [r for r in s_.get("docs_roots", []) if r]
        if os.path.abspath(old) not in [os.path.abspath(r) for r in roots]:
            roots.append(old)                     # старые пакеты остаются видны программе
        s_["docs_roots"] = roots[-20:]
        s_["docs_dir"] = new
    save(F_SETTINGS, s_)
    return docs_dir_info()


@app.get("/api/fs")
def fs_list():
    """Выбор папки внутри программы: диски, быстрые места и подпапки."""
    if phone_access().is_remote(request):
        return jsonify(error="Папку выбирают на компьютере"), 400
    path = (request.args.get("path") or "").strip()
    home = os.path.expanduser("~")
    if not path:
        places = []
        for title, pth in (("🖥 Рабочий стол", os.path.join(home, "Desktop")), ("📄 Документы", os.path.join(home, "Documents")),
                           ("🏠 Папка пользователя", home), ("📦 Сейчас документы здесь", out_root())):
            if os.path.isdir(pth):
                places.append({"name": title, "path": pth})
        if os.name == "nt":
            import string
            for L in string.ascii_uppercase:
                d = f"{L}:\\"
                if os.path.exists(d):
                    places.append({"name": f"💽 Диск {L}:", "path": d})
        else:
            places.append({"name": "💽 /", "path": "/"})
        return jsonify(path="", parent=None, dirs=places, root=True)
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        return jsonify(error="Такой папки нет"), 404
    dirs = []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir() and not e.name.startswith(("$", ".")) and e.name not in ("System Volume Information", "Windows", "ProgramData", "Recovery"):
                        dirs.append({"name": e.name, "path": e.path})
                except OSError:
                    continue
    except PermissionError:
        return jsonify(error="Нет доступа к этой папке"), 403
    dirs.sort(key=lambda x: x["name"].lower())
    parent = os.path.dirname(path.rstrip("\\/")) or None
    if parent == path or (os.name == "nt" and len(path) <= 3):
        parent = ""
    return jsonify(path=path, parent=parent, dirs=dirs[:500], root=False)


@app.post("/api/fs/mkdir")
def fs_mkdir():
    if phone_access().is_remote(request):
        return jsonify(error="Папку создают на компьютере"), 400
    b = request.json or {}
    name = _dir_name(b.get("name") or "", 80)
    base = os.path.abspath(b.get("path") or "")
    if not name or not os.path.isdir(base):
        return jsonify(error="Впишите название новой папки"), 400
    new = os.path.join(base, name)
    try:
        os.makedirs(new, exist_ok=True)
    except OSError as e:
        return jsonify(error=f"Не получилось создать папку: {e}"), 400
    return jsonify(path=new)


@app.post("/api/docs_dir/pick")
def docs_dir_pick():
    """Окно Windows «Выбор папки»."""
    if phone_access().is_remote(request) or not sys.platform.startswith("win"):
        return jsonify(error="Выбор папки окном работает на компьютере с Windows — впишите путь вручную"), 400
    start = out_root().replace("'", "''")
    ps = ("Add-Type -AssemblyName System.Windows.Forms;"
          "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
          "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
          "$d.Description='Куда сохранять документы TenderBot';$d.ShowNewFolderButton=$true;"
          f"$d.SelectedPath='{start}';"
          "$w=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
          "if($d.ShowDialog($w) -eq 'OK'){$d.SelectedPath}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", ps],
                           capture_output=True, timeout=600, creationflags=0x08000000)
        path = r.stdout.decode("utf-8", "replace").strip().splitlines()
        return jsonify(path=path[-1].strip() if path else "")
    except Exception as e:
        return jsonify(error=f"Окно выбора папки не открылось: {e}"), 500


def _reorg_plan():
    """Какие готовые пакеты лежат не там, где должны по текущей схеме."""
    plan = []
    for tid, h in load(F_HISTORY, {}).items():
        f = h.get("folder") or ""
        if not (f and os.path.isdir(f) and _in_output(f)):
            continue
        try:
            when = datetime.strptime(h.get("date", "")[:10], "%d.%m.%Y")
        except ValueError:
            when = datetime.fromtimestamp(os.path.getmtime(f))
        target = pkg_folder(h, when)
        if os.path.abspath(target) != os.path.abspath(f):
            plan.append((tid, f, target))
    return plan


@app.post("/api/docs_dir/reorganize")
def docs_dir_reorganize():
    """Перенести готовые пакеты в текущую папку и разложить: год-месяц / организация № номер."""
    if phone_access().is_remote(request):
        return jsonify(error="Переносить папки можно только на компьютере"), 400
    hist = load(F_HISTORY, {})
    moved, errors = 0, []
    for tid, src, dst in _reorg_plan():
        h = hist.get(tid)
        try:
            final = dst
            n = 2
            while os.path.exists(final):
                final = f"{dst} ({n})"
                n += 1
            os.makedirs(os.path.dirname(final), exist_ok=True)
            shutil.move(src, final)
            h["folder"] = final
            for z_old, suffix in ((src + ".zip", ".zip"), (src + "_после_победы.zip", "_после_победы.zip")):
                if os.path.isfile(z_old):
                    shutil.move(z_old, final + suffix)
                    if suffix == ".zip":
                        h["zip"] = final + suffix
            moved += 1
        except Exception as e:
            errors.append(f'{h.get("name", tid)[:60]}: {e}')
        save(F_HISTORY, hist)
    return jsonify(ok=True, moved=moved, errors=errors[:10])


@app.post("/api/open_path")
def open_any_path():
    """Открыть папку или файл программы в Проводнике (только внутри папки TenderBot)."""
    if phone_access().is_remote(request):
        return jsonify(ok=False, error="Папки открываются только на компьютере"), 400
    pth = (request.json or {}).get("path") or ""
    if not os.path.exists(pth):
        return jsonify(ok=False, error="Такой папки или файла уже нет"), 404
    if (request.json or {}).get("select") and sys.platform.startswith("win") and os.path.isfile(pth):
        if not (os.path.abspath(pth).startswith(os.path.abspath(ROOT)) or _in_output(pth)):
            return jsonify(ok=False), 400
        subprocess.Popen(["explorer", "/select,", os.path.abspath(pth)])
        return jsonify(ok=True)
    return _open_path(pth)


@app.get("/api/download/<path:name>")
def download(name):
    for r in doc_roots():
        pth = os.path.abspath(os.path.join(r, name))
        if pth.startswith(r + os.sep) and os.path.isfile(pth):
            return send_file(pth, as_attachment=True, download_name=os.path.basename(pth))
    base = os.path.basename(name)
    for h in load(F_HISTORY, {}).values():
        z = h.get("zip") or ""
        if os.path.basename(z) == base and _in_output(z) and os.path.isfile(z):
            return send_file(z, as_attachment=True, download_name=base)
    return jsonify(error="Файл не найден — возможно, его удалили или перенесли"), 404


def _rel_zip(z):
    for r in doc_roots():
        if os.path.abspath(z).startswith(r + os.sep):
            return os.path.relpath(z, r).replace(os.sep, "/")
    return os.path.basename(z)


def _attach_dir(t):
    """Загрузки/TenderBot/<Организация № номер> — туда программа кладёт документацию заказчика."""
    dl = os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(dl):
        dl = os.path.expanduser("~")
    nm = f"{(t.get('org') or 'Заказчик')[:60]} № {t.get('number') or t.get('id', '')}"
    nm = re.sub(r'[\\/:*?"<>|\r\n]', "_", nm).strip(" .") or "Тендер"
    return os.path.join(dl, "TenderBot", nm)


@app.post("/api/attach/<tid>")
def attach_download(tid):
    """Скачивает документацию заказчика самой программой (без браузера) и открывает файл/папку."""
    t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None)
    if not t:
        return jsonify(ok=False, error="Тендер не найден"), 404
    b = request.json or {}
    atts = ((t.get("detail") or {}).get("attachments") or [])
    idx = b.get("i")
    pick = [atts[int(idx)]] if idx is not None and 0 <= int(idx) < len(atts) else atts
    if not pick:
        return jsonify(ok=False, error="В объявлении нет файлов")
    folder = _attach_dir(t)
    saved, errors = [], []
    tk = _tk_client(t) if _is_tk(t) else None
    for a in pick:
        try:
            if tk:
                saved.append(tk.download(a, folder, referer=t.get("url", "")))
                continue
            saved.append(scraper.download_one(a, folder, session, referer=t.get("url", "")))
        except Exception as e:
            # ключи popp живут, пока жива сессия сайта — обновляем карточку и пробуем ещё раз
            try:
                det = scraper.fetch_detail(t, session)
                fresh = next((x for x in det.get("attachments") or [] if x.get("name") == a.get("name")), None)
                if not fresh:
                    raise e
                saved.append(scraper.download_one(fresh, folder, session, referer=t.get("url", "")))
            except Exception as e2:
                errors.append(f"{a.get('name')}: {e2}")
    if saved and b.get("open", True):
        try:
            target = saved[0] if len(saved) == 1 else folder
            if sys.platform.startswith("win"):
                os.startfile(target)  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target])
            else:
                subprocess.Popen(["xdg-open", target])
        except Exception:
            pass
    return jsonify(ok=bool(saved), saved=saved, folder=folder, errors=errors)


@app.post("/api/attach_folder/<tid>")
def attach_folder(tid):
    t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None)
    if not t:
        return jsonify(ok=False), 404
    folder = _attach_dir(t)
    os.makedirs(folder, exist_ok=True)
    try:
        if sys.platform.startswith("win"):
            os.startfile(folder)  # noqa
        else:
            subprocess.Popen(["xdg-open", folder])
    except Exception:
        return jsonify(ok=False, folder=folder)
    return jsonify(ok=True, folder=folder)


@app.post("/api/open_folder")
def open_folder():
    return _open_path((request.json or {}).get("path") or out_root())


def _open_path(path):
    if not (os.path.abspath(path).startswith(os.path.abspath(ROOT)) or _in_output(path) or os.path.abspath(path) in doc_roots()):
        return jsonify(ok=False), 400
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        return jsonify(ok=False, path=path)
    return jsonify(ok=True, path=path)


# ---------------------------------------------------------------- шаблоны и файлы компании
def _dir(kind):
    if kind == "after":
        return TEMPLATES_AFTER
    return TEMPLATES if kind == "templates" else os.path.join(COMPANY_FILES, "08_Прочее")


@app.get("/api/counter")
def counter_get():
    st_ = dict(DEFAULT_SETTINGS)
    st_.update(load(F_SETTINGS, {}))
    return jsonify(next=COUNTER.peek(), std_docs=st_.get("std_docs", "auto"))


@app.post("/api/counter")
def counter_set():
    b = request.json or {}
    if b.get("next"):
        COUNTER.set_next(int(b["next"]), b.get("pad"))
    if b.get("std_docs"):
        st_ = load(F_SETTINGS, {})
        st_["std_docs"] = b["std_docs"]
        save(F_SETTINGS, st_)
    return counter_get()


@app.get("/api/templates_info")
def templates_info():
    import officefill
    out = []
    folder = TEMPLATES_AFTER if request.args.get("kind") == "after" else TEMPLATES
    for fn in sorted(os.listdir(folder)):
        path = os.path.join(folder, fn)
        if fn.startswith(("~$", ".")) or not os.path.isfile(path):
            continue
        try:
            if fn.lower().endswith(".docx"):
                marks = sorted(officefill.docx_placeholders(path))
            elif fn.lower().endswith((".xlsx", ".xlsm")):
                marks = sorted(officefill.xlsx_placeholders(path))
            else:
                marks = []
        except Exception:
            marks = []
        out.append({"file": fn, "marks": marks})
    return jsonify(items=out)


# ---------------------------------------------------------------- редактор шаблонов
def _tpl_path(kind, name):
    folder = TEMPLATES_AFTER if kind == "after" else TEMPLATES
    name = os.path.basename(name or "")
    path = os.path.join(folder, name)
    if not name or name.startswith((".", "~$")) or not os.path.isfile(path):
        return None, folder
    return path, folder


def _tpl_marks(kind):
    """Метки, которые можно вставить в шаблон, с примером значения."""
    demo_t = {"name": "Поставка компьютерной техники", "number": "26111055", "org": "Айыл окмоту Ак-Жол", "amount": 450000}
    company = load(F_PROFILE, {})
    try:
        if kind == "after":
            v = documents.deal_values(demo_t, company, {"contract_no": "26/14", "contract_date": "", "doc_date": ""},
                                      [{"name": "Ноутбук", "qty": 2, "price": 45000}])
        else:
            v = documents.placeholders(demo_t, {"fields": {}}, company, {"total": 450000, "lots": [{"name": "Ноутбук"}]})
    except Exception:
        errlog.exc()
        v = {}
    out = [{"key": k, "example": str(x)[:80]} for k, x in v.items() if not str(k).startswith("_")]
    if kind == "after":
        out += [{"key": f"т.{k}", "example": "строка таблицы товаров"} for k in ("№", "Наименование", "Ед", "Кол", "Цена", "Сумма")]
    return out


def _tpl_read(path):
    return tpledit.docx_read(path) if path.lower().endswith(".docx") else tpledit.xlsx_read(path)


@app.get("/api/tpl/<kind>/<path:name>")
def tpl_open(kind, name):
    path, _ = _tpl_path(kind, name)
    if not path:
        return jsonify(error="Шаблон не найден"), 404
    if not path.lower().endswith((".docx", ".xlsx", ".xlsm")):
        return jsonify(error="Править в программе можно файлы Word (.docx) и Excel (.xlsx). Этот откройте в Word."), 400
    try:
        data = _tpl_read(path)
    except Exception as e:
        return jsonify(error=f"Не получилось открыть файл: {e}"), 400
    return jsonify(file=os.path.basename(path), data=data, versions=tpledit.versions(path), marks=_tpl_marks(kind),
                   local=not phone_access().is_remote(request), pdf=bool(pdfconv.engine_name()), path=path)


@app.post("/api/tpl/<kind>/<path:name>")
def tpl_save(kind, name):
    path, _ = _tpl_path(kind, name)
    if not path:
        return jsonify(error="Шаблон не найден"), 404
    b = request.json or {}
    try:
        tpledit.backup(path)
        if path.lower().endswith(".docx"):
            n = tpledit.docx_save(path, b.get("changes"), b.get("inserts"), b.get("deletes"))
        else:
            n = tpledit.xlsx_save(path, b.get("cells"))
    except PermissionError:
        return jsonify(error="Файл сейчас открыт в Word или Excel — закройте его и сохраните ещё раз."), 409
    except Exception as e:
        errlog.exc()
        return jsonify(error=f"Не получилось сохранить: {e}"), 500
    return jsonify(ok=True, changed=n, data=_tpl_read(path), versions=tpledit.versions(path))


@app.get("/api/tpl/<kind>/<path:name>/preview")
def tpl_preview(kind, name):
    path, _ = _tpl_path(kind, name)
    if not path:
        return "Шаблон не найден", 404
    marks = {m["key"]: m["example"] for m in _tpl_marks(kind)}
    body = tpledit.preview_html(_tpl_read(path), marks)
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<style>body{font:14px/1.45 'Times New Roman',serif;max-width:800px;margin:0 auto;padding:24px;background:#fff;color:#111}"
            "p{margin:0 0 6px}table{border-collapse:collapse;width:100%;margin:8px 0}td{border:1px solid #999;padding:4px 6px;vertical-align:top}"
            ".mk{background:#fff1b8;border-radius:3px;padding:0 2px;font-family:Consolas,monospace;font-size:12px}</style></head><body>"
            + body + "</body></html>")


@app.get("/api/tpl/<kind>/<path:name>/pdf")
def tpl_pdf(kind, name):
    """Вид как в Word: PDF-копия шаблона (во временной папке, шаблон не меняется)."""
    path, _ = _tpl_path(kind, name)
    if not path:
        return jsonify(error="Шаблон не найден"), 404
    import tempfile
    tmp = tempfile.mkdtemp(prefix="tb_tplpdf_")
    src = os.path.join(tmp, os.path.basename(path))
    shutil.copy2(path, src)
    try:
        pdfconv.convert([src])
    except Exception as e:
        return jsonify(error=str(e)), 400
    pdf = os.path.splitext(src)[0] + ".pdf"
    if not os.path.isfile(pdf):
        return jsonify(error="Не получилось сделать PDF для просмотра"), 500
    return send_file(pdf, mimetype="application/pdf")


@app.post("/api/tpl/<kind>/<path:name>/restore")
def tpl_restore(kind, name):
    path, _ = _tpl_path(kind, name)
    if not path:
        return jsonify(error="Шаблон не найден"), 404
    try:
        tpledit.restore(path, (request.json or {}).get("file", ""))
    except Exception as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True, data=_tpl_read(path), versions=tpledit.versions(path))


@app.post("/api/tpl/<kind>/<path:name>/copy")
def tpl_copy(kind, name):
    path, folder = _tpl_path(kind, name)
    if not path:
        return jsonify(error="Шаблон не найден"), 404
    ext = os.path.splitext(path)[1]
    new = _dir_name((request.json or {}).get("name") or "", 80)
    if not new:
        return jsonify(error="Впишите название"), 400
    dst = os.path.join(folder, new if new.lower().endswith(ext) else new + ext)
    if os.path.exists(dst):
        return jsonify(error="Шаблон с таким названием уже есть"), 400
    shutil.copy2(path, dst)
    return jsonify(ok=True, file=os.path.basename(dst))


@app.post("/api/tpl/<kind>/new")
def tpl_new(kind):
    """Новый пустой шаблон Word с заголовком."""
    folder = TEMPLATES_AFTER if kind == "after" else TEMPLATES
    new = _dir_name((request.json or {}).get("name") or "", 80)
    if not new:
        return jsonify(error="Впишите название"), 400
    dst = os.path.join(folder, new if new.lower().endswith(".docx") else new + ".docx")
    if os.path.exists(dst):
        return jsonify(error="Шаблон с таким названием уже есть"), 400
    import docx
    from docx.shared import Pt
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    h = d.add_paragraph(new.replace(".docx", "").upper())
    h.alignment = 1
    h.runs[0].bold = True
    d.add_paragraph("")
    d.add_paragraph("Текст документа. Нажмите «＋ абзац ниже», чтобы добавить, и вставляйте метки справа.")
    d.save(dst)
    return jsonify(ok=True, file=os.path.basename(dst))


# ------------------------------------------------------------------ Мастер документов
WIZ = os.path.join(DATA, "wizard")


def _ai_conf():
    st = load(F_SETTINGS, {})
    key = vault.decrypt(st.get("ai_key_enc", "")) if st.get("ai_key_enc") else ""
    return ({"key": key, "model": st.get("ai_model") or "claude-sonnet-5-5"} if key else None), st


@app.get("/api/ai")
def ai_get():
    conf, st = _ai_conf()
    k = conf["key"] if conf else ""
    return jsonify(has_key=bool(k), hint=(k[:10] + "…" + k[-4:]) if k else "", model=st.get("ai_model") or "claude-sonnet-5-5",
                   use=bool(st.get("ai_use", True)))


@app.post("/api/ai")
def ai_set():
    if phone_access().is_remote(request):
        return jsonify(error="Ключ меняется только на компьютере"), 400
    b = request.json or {}
    st = load(F_SETTINGS, {})
    if b.get("clear"):
        st.pop("ai_key_enc", None)
    if (b.get("key") or "").strip():
        st["ai_key_enc"] = vault.encrypt(b["key"].strip())
    if b.get("model"):
        st["ai_model"] = b["model"].strip()
    if "use" in b:
        st["ai_use"] = bool(b["use"])
    save(F_SETTINGS, st)
    return jsonify(ok=True)


@app.post("/api/ai/test")
def ai_test_route():
    conf, _ = _ai_conf()
    if not conf:
        return jsonify(ok=False, msg="Ключ не указан")
    try:
        ok, msg = docwizard.ai_test(conf["key"], conf["model"])
    except Exception as e:
        ok, msg = False, f"Нет связи: {e.__class__.__name__}"
    return jsonify(ok=ok, msg=msg)


def _wiz_dir(wid):
    wid = re.sub(r"[^a-z0-9]", "", wid or "")
    d = os.path.join(WIZ, wid)
    return d if wid and os.path.isdir(d) else None


@app.get("/api/wizard/tender/<tid>")
def wizard_tender_items(tid):
    """Товары для мастера из подготовленного тендера (цены предложения) или из лотов."""
    t = _find_tender(tid)
    if not t:
        return jsonify(items=[])
    h = load(F_HISTORY, {}).get(tid, {})
    items = []
    for l in h.get("lots") or []:
        q = float(l.get("qty") or 1) or 1
        items.append({"name": l.get("name", ""), "unit": l.get("unit") or "шт", "qty": q,
                      "price": round(float(l.get("price") or 0) / q, 2)})
    return jsonify(items=items, name=t.get("name", ""), org=t.get("org", ""), number=t.get("number", ""))


@app.post("/api/wizard/analyze")
def wizard_analyze():
    """Загрузить документ и получить предложения правок."""
    import uuid
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Выберите документ Word (.docx) или Excel (.xlsx)"), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext == ".doc":
        return jsonify(error="Старый формат .doc — откройте его в Word и сохраните как .docx, затем загрузите снова"), 400
    if ext == ".xls":
        return jsonify(error="Старый формат .xls — откройте в Excel и сохраните как .xlsx, затем загрузите снова"), 400
    if ext not in (".docx", ".xlsx", ".xlsm"):
        return jsonify(error="Мастер понимает Word (.docx) и Excel (.xlsx)"), 400
    try:
        meta = json.loads(request.form.get("meta") or "{}")
    except ValueError:
        meta = {}
    try:                                   # старые черновики мастера (старше недели) — убираем
        for x in os.listdir(WIZ):
            px = os.path.join(WIZ, x)
            if os.path.isdir(px) and time.time() - os.path.getmtime(px) > 7 * 86400:
                shutil.rmtree(px, ignore_errors=True)
    except OSError:
        pass
    wid = uuid.uuid4().hex[:12]
    d = os.path.join(WIZ, wid)
    os.makedirs(d, exist_ok=True)
    src = os.path.join(d, "orig" + ext)
    f.save(src)
    json.dump({"name": f.filename, "meta": meta, "t": time.time()}, open(os.path.join(d, "info.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    t = _find_tender(meta.get("tender")) if meta.get("tender") else None
    company = load(F_PROFILE, {})
    ctx, items, total = docwizard.context(t, (t or {}).get("detail") or {}, company, meta.get("items") or [], meta.get("total"))
    conf, st = _ai_conf()
    ai = conf if (conf and meta.get("ai", True) and st.get("ai_use", True)) else None
    try:
        res = docwizard.analyze(src, ctx, items, total, ai=ai)
    except Exception as e:
        errlog.exc()
        return jsonify(error=f"Не удалось прочитать документ: {e}"), 400
    preview = tpledit.docx_read(src) if res["kind"] == "docx" else tpledit.xlsx_read(src)
    json.dump({"ctx": ctx, "items": items, "total": total}, open(os.path.join(d, "ctx.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    missing = [k for k in ("company_name", "inn", "director_name", "bank_account") if not company.get(k)]
    return jsonify(wid=wid, kind=res["kind"], suggestions=res["suggestions"], note=res["note"], ai=bool(ai),
                   preview=tpledit.preview_html(preview), missing=missing, name=f.filename)


def _wiz_out_dir(meta):
    t = _find_tender(meta.get("tender")) if meta.get("tender") else None
    if t:
        return pkg_folder(t)
    return os.path.join(out_root(), "Мастер документов", time.strftime("%Y-%m-%d"))


@app.post("/api/wizard/<wid>/apply")
def wizard_apply(wid):
    d = _wiz_dir(wid)
    if not d:
        return jsonify(error="Документ устарел — загрузите его ещё раз"), 404
    b = request.json or {}
    info = json.load(open(os.path.join(d, "info.json"), encoding="utf-8"))
    src = next(os.path.join(d, x) for x in os.listdir(d) if x.startswith("orig"))
    base, ext = os.path.splitext(info["name"])
    out_dir = _wiz_out_dir(info.get("meta") or {})
    os.makedirs(out_dir, exist_ok=True)
    name = _dir_name(b.get("name") or (base + " — заполнено"), 100) + ext
    dst = os.path.join(out_dir, name)
    i = 2
    while os.path.exists(dst):
        dst = os.path.join(out_dir, f"{os.path.splitext(name)[0]} ({i}){ext}")
        i += 1
    try:
        n = docwizard.apply(src, dst, [s for s in b.get("accepted") or [] if s.get("on", True)])
    except Exception as e:
        errlog.exc()
        return jsonify(error=f"Не удалось сохранить: {e}"), 400
    pdf = None
    if b.get("pdf"):
        try:
            r = pdfconv.convert([dst])
            pdf = (r.get("done") or [None])[0]
        except Exception:
            pdf = None
    shutil.copyfile(dst, os.path.join(d, "result" + ext))
    data = tpledit.docx_read(dst) if ext == ".docx" else tpledit.xlsx_read(dst)
    return jsonify(ok=True, path=dst, folder=out_dir, changed=n, pdf=pdf, preview=tpledit.preview_html(data))


@app.post("/api/wizard/<wid>/template")
def wizard_template(wid):
    """Сделать образец: свои данные → метки, сохранить в шаблоны («для заявки» или «после победы»)."""
    d = _wiz_dir(wid)
    if not d:
        return jsonify(error="Документ устарел — загрузите его ещё раз"), 404
    b = request.json or {}
    info = json.load(open(os.path.join(d, "info.json"), encoding="utf-8"))
    ctx = json.load(open(os.path.join(d, "ctx.json"), encoding="utf-8"))["ctx"]
    src = next((os.path.join(d, x) for x in os.listdir(d) if x.startswith("result")), None) or \
        next(os.path.join(d, x) for x in os.listdir(d) if x.startswith("orig"))
    ext = os.path.splitext(src)[1]
    folder = TEMPLATES_AFTER if b.get("kind") == "after" else TEMPLATES
    os.makedirs(folder, exist_ok=True)
    name = _dir_name(b.get("name") or os.path.splitext(info["name"])[0], 80) + ext
    dst = os.path.join(folder, name)
    if os.path.exists(dst):
        return jsonify(error="Шаблон с таким названием уже есть — впишите другое"), 400
    n, used = docwizard.make_template(src, dst, ctx)
    return jsonify(ok=True, file=name, marks=used, replaced=n, kind="after" if b.get("kind") == "after" else "docs")


@app.get("/api/files/<kind>")
def list_files(kind):
    d = _dir(kind)
    return jsonify(files=sorted(f for f in os.listdir(d) if not f.startswith("~$")),
                   placeholders=documents.PLACEHOLDER_HELP)


@app.post("/api/files/<kind>")
def upload_files(kind):
    d = _dir(kind)
    for f in request.files.getlist("files"):
        name = os.path.basename(f.filename)
        if name:
            f.save(os.path.join(d, name))
    return jsonify(ok=True)


@app.delete("/api/files/<kind>/<name>")
def delete_file(kind, name):
    path = os.path.join(_dir(kind), os.path.basename(name))
    if os.path.exists(path):
        os.remove(path)
    return jsonify(ok=True)


@app.get("/api/library")
def library_list():
    items = library.scan(COMPANY_FILES, F_LIBCACHE)
    summ = library.summary(items)
    for i in items:
        i.pop("text", None)
    summ["expired"] = [{"file": e["file"], "type_name": e["type_name"], "age_days": e["age_days"]} for e in summ["expired"]]
    return jsonify(items=items, summary=summ, root=COMPANY_FILES,
                   folders=library.FOLDERS, types={k: v[0] for k, v in library.DOC_TYPES.items()})


@app.post("/api/library/open")
def library_open():
    sub = (request.json or {}).get("sub") or ""
    path = os.path.join(COMPANY_FILES, sub) if sub in library.FOLDERS else COMPANY_FILES
    return _open_path(path)


# ---------------------------------------------------------------- сайты и автозаполнение
SITE_FIELDS = ("name", "url", "login_url", "login", "mode", "keepalive", "keepalive_url", "ok_marker",
               "logout_marker", "sel_login", "sel_password", "sel_submit", "rules", "search", "kind", "list_url", "auto_login")


DEFAULT_SITES = [
    {"id": "zakupki", "name": "Госзакупки КР", "url": "https://zakupki.gov.kg/popp/", "mode": "manual",
     "keepalive": "10", "login": "", "rules": "", "search": True, "kind": "popp", "src": "gov"},
    {"id": "okmot", "name": "Муниципальные закупки", "url": "https://zakupki.okmot.kg/popp/", "mode": "manual",
     "keepalive": "10", "login": "", "rules": "", "search": True, "kind": "popp", "src": "okmot"},
    {"id": "tenderskg", "name": "Tenders.kg", "url": "https://www.tenders.kg/", "mode": "auto",
     "keepalive": "10", "login": "", "rules": "", "search": True, "kind": "tenderskg", "src": "tenderskg"},
    {"id": "egz", "name": "Портал ЭГЗ (goszakupki.okmot.kg)", "url": "https://goszakupki.okmot.kg/public/home",
     "login_url": "https://goszakupki.okmot.kg/auth/login", "mode": "manual",
     "keepalive": "10", "login": "", "rules": "", "search": True, "kind": "egz", "src": "egz"},
    {"id": "bico", "name": "Бикотендер (только Кыргызстан)", "url": "https://www.bicotender.ru/",
     "login_url": "https://www.bicotender.ru/login/", "mode": "manual",
     "keepalive": "10", "login": "", "rules": "", "search": True, "kind": "bico", "src": "bico"},
]


def _migrate_sites():
    sites = load(F_SITES, None)
    if sites is None:
        save(F_SITES, DEFAULT_SITES)
        return
    changed = False
    for x in sites:
        k = scraper.detect_kind(x.get("url", ""))
        if x.get("kind") != k:          # тип сайта пересчитываем (была ошибка: goszakupki.okmot.kg считался старым порталом)
            x["kind"] = k
            if k in ("generic", "egz", "bico") and x.get("url"):
                x["search"] = True
                x.pop("learn", None)
            changed = True
        if "search" not in x:
            x["search"] = x["kind"] in ("popp", "tenderskg", "egz", "bico")
            changed = True
        if scraper.detect_kind(x.get("url", "")) == "egz" and x.get("kind") != "egz":
            x["kind"], x["learn"] = "egz", None     # раньше шёл как «любой сайт» и упирался во вход /supplier
            x["search"] = True
            changed = True
        if x.get("id") == "zakupki" and not x.get("src"):
            x["src"] = "gov"
            changed = True
    hosts = {(scraper._up(x.get("url", "")).hostname or "").replace("www.", "") for x in sites}
    for d in DEFAULT_SITES:
        h = (scraper._up(d["url"]).hostname or "").replace("www.", "")
        if h not in hosts:
            sites.append(dict(d))
            changed = True
    if changed:
        save(F_SITES, sites)


def search_sources(for_search=True):
    _migrate_sites()
    out = []
    for x in load(F_SITES, []):
        if x.get("search") and x.get("url"):
            kind = scraper.detect_kind(x["url"])
            d = {"id": x.get("src") or x["id"], "name": x.get("name") or x["url"], "url": x["url"], "kind": kind}
            if kind == "generic" and not for_search:
                out.append(d)
                continue
            if kind == "generic":
                lp = x.get("learn") or {}
                if lp.get("v") != universal.VERSION:
                    learn_site(x["id"])      # ещё не изучен — изучаем в фоне, в этот поиск не берём (иначе поиск ждёт минутами)
                    continue
                if not lp.get("found") and not x.get("list_url"):
                    continue                 # изучен, но объявлений не нашлось — не тратим время на каждом поиске
                d.update(learn=lp, list_url=x.get("list_url", ""), cookies=_site_cookies(x["id"]),
                         site_id=x["id"])
            elif kind in ("tenderskg", "bico"):
                d["cookies"] = _site_cookies(x["id"])
            out.append(d)
    return out


def _site_storage(site_id, url=""):
    """localStorage сайта из окна «Войти / открыть» (там Портал ЭГЗ хранит вход) — только для адреса этого сайта."""
    try:
        d = crypto.secure_load(os.path.join(PROFILES, site_id, "tb_session.json"), {})
        if not d or time.time() - d.get("t", 0) >= 7 * 86400:
            return []
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").removeprefix("www.")
        out = []
        for o in d.get("origins") or []:
            oh = (urlparse(o.get("origin", "")).hostname or "").removeprefix("www.")
            if host and (oh == host or oh.endswith("." + host) or host.endswith("." + oh)) and o.get("localStorage"):
                out.append({"origin": o["origin"], "items": [[i.get("name"), i.get("value")] for i in o["localStorage"] if i.get("name")]})
        return out
    except Exception:
        return []


def _site_login_time(site_id):
    try:
        d = crypto.secure_load(os.path.join(PROFILES, site_id, "tb_session.json"), {})
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(d["t"])) if d.get("t") else ""
    except Exception:
        return ""


def _site_cookies(site_id):
    """Сохранённый вход на сайт (из окна «Войти / открыть») — чтобы искать и под вашим аккаунтом."""
    try:
        d = crypto.secure_load(os.path.join(PROFILES, site_id, "tb_session.json"), {})
        if d and time.time() - d.get("t", 0) < 7 * 86400:
            return d.get("cookies", [])
    except Exception:
        pass
    return []


def _is_tk(t):
    return t.get("kind") == "tenderskg" or "tenders.kg" in (t.get("url") or "")


def _tk_client(t):
    """tenders.kg: ваш сохранённый вход (если есть), иначе гостевой заход — так сайт отдаёт файлы."""
    return scraper.TendersKg(scraper._origin(t.get("url") or "https://www.tenders.kg/") + "/", cookies=_site_cookies("tenderskg"))


def _tk_card(t):
    """Карточка tenders.kg + чтение её файлов: товары и количество, срок, адрес, контакты заказчика."""
    import docread
    tk = _tk_client(t)
    det = tk.detail(t)
    try:
        docread.enrich(det, t, tk.s, _attach_dir(t), download=lambda a, fo, s_: tk.download(a, fo, referer=t.get("url", "")))
    except Exception as e:  # noqa: BLE001
        det["docs_error"] = f"файлы не прочитаны: {e.__class__.__name__}"
    return det


_learn = {"msg": {}, "running": set()}


def _save_learned(report, srcs):
    """Сайт, который программа изучила во время поиска, — запоминаем, чтобы не изучать каждый раз."""
    learned = {s_["id"]: r["learn"] for s_ in srcs for sid, r in report.items() if sid == s_["id"] and r.get("learn")}
    if not learned:
        return
    sites = load(F_SITES, [])
    for x in sites:
        k = x.get("src") or x["id"]
        if k in learned:
            x["learn"] = learned[k]
    save(F_SITES, sites)


def learn_site(site_id):
    """Изучить сайт в фоне: где тендеры, как устроен список, есть ли поиск."""
    if site_id in _learn["running"]:
        return
    _learn["running"].add(site_id)

    def run():
        pw = br = page = None
        try:
            site = next((x for x in load(F_SITES, []) if x["id"] == site_id), None)
            if not site:
                return
            cookies = _site_cookies(site_id)

            plain = scraper.make_fetch(None, cookies)
            st = {}

            def browser():
                nonlocal pw, br, page
                if page is None:
                    from playwright.sync_api import sync_playwright
                    pw = sync_playwright().start()
                    br = scraper.launch_browser(pw, True)
                    page = br.new_page(locale="ru-RU", user_agent=scraper.HEADERS["User-Agent"])
                    page.set_default_timeout(45000)
                    for c in cookies:
                        try:
                            page.context.add_cookies([{k: c[k] for k in ("name", "value", "domain", "path") if k in c}])
                        except Exception:
                            pass
                    st["f"] = scraper.make_fetch(page, cookies)
                return st["f"]

            def fetch(url, use_browser=False):
                return browser()(url, True) if use_browser else plain(url, False)
            fetch.json = lambda u: (st["f"] if "f" in st else plain).json(u)
            fetch.captured = lambda: st["f"].captured() if "f" in st else []

            prof = universal.learn(site.get("list_url") or site["url"], fetch,
                                   say=lambda m: _learn["msg"].__setitem__(site_id, m),
                                   browser_search=lambda u, kw: scraper._browser_search(browser() and page)(u, kw))
        except Exception as e:
            errlog.exc()
            prof = {"found": 0, "note": f"Сайт не открылся: {str(e).splitlines()[0][:200]}", "learned": time.strftime("%d.%m.%Y %H:%M"),
                    "v": universal.VERSION}
        finally:
            for x in (br, ):
                try:
                    x and x.close()
                except Exception:
                    pass
            try:
                pw and pw.stop()
            except Exception:
                pass
            _learn["running"].discard(site_id)
            _learn["msg"].pop(site_id, None)
        sites = load(F_SITES, [])
        for x in sites:
            if x["id"] == site_id:
                x["learn"] = prof
        save(F_SITES, sites)
    threading.Thread(target=run, daemon=True).start()


@app.post("/api/sites/<sid>/learn")
def sites_learn(sid):
    if not any(x["id"] == sid for x in load(F_SITES, [])):
        return jsonify(error="Сайт не найден"), 404
    learn_site(sid)
    return jsonify(ok=True)


@app.get("/api/sites")
def sites_list():
    _migrate_sites()
    w = _worker[0]
    out = []
    for x in load(F_SITES, []):
        y = {k: x.get(k, "") for k in SITE_FIELDS}
        y["id"] = x["id"]
        y["src"] = x.get("src") or x["id"]
        y["has_password"] = bool(x.get("password_enc"))
        y["login_time"] = _site_login_time(x["id"])
        lp = x.get("learn") or {}
        y["learn"] = {k: lp.get(k) for k in ("found", "list_urls", "feeds", "search", "browser", "note", "learned", "sample")} if lp else None
        if lp:
            y["learn"]["api"] = bool(lp.get("api"))
            y["learn"]["more"] = len(lp.get("more_lists") or [])
        if (x.get("kind") or scraper.detect_kind(x.get("url", ""))) == "generic" and x.get("search") and x.get("url") \
                and (lp or {}).get("v") != universal.VERSION and x["id"] not in _learn["running"]:
            learn_site(x["id"])          # добавлен раньше или программа научилась новому — изучаем заново
        y["learning"] = x["id"] in _learn["running"]
        y["learn_msg"] = _learn["msg"].get(x["id"], "")
        y["status"] = (w.status.get(x["id"]) if w else None) or {"state": "idle", "msg": "Окно не открыто"}
        out.append(y)
    return jsonify(items=out)


@app.post("/api/sites")
def sites_save():
    b = request.json or {}
    sites = load(F_SITES, [])
    site = next((x for x in sites if x["id"] == b.get("id")), None)
    if site is None:
        site = {"id": "s" + str(int(time.time() * 1000))[-9:]}
        sites.append(site)
    for k in SITE_FIELDS:
        if k in b:
            site[k] = b[k]
    site["kind"] = scraper.detect_kind(site.get("url", ""))
    if not site.get("src"):
        h = scraper._up(site.get("url", "")).hostname or ""
        site["src"] = {"zakupki.gov.kg": "gov", "zakupki.okmot.kg": "okmot", "tenders.kg": "tenderskg",
             "goszakupki.okmot.kg": "egz"}.get(
            h.replace("www.", ""), site["id"])
    if b.get("password"):
        site["password_enc"] = vault.encrypt(b["password"])
    if b.get("clear_password"):
        site["password_enc"] = ""
    relearn = site["kind"] == "generic" and site.get("search") and (
        not site.get("learn") or "url" in b and b["url"] != site.get("_learned_url") or "list_url" in b and b.get("list_url") != site.get("_learned_list"))
    if relearn:
        site["learn"] = None
        site["_learned_url"], site["_learned_list"] = site.get("url"), site.get("list_url", "")
    save(F_SITES, sites)
    if relearn:
        learn_site(site["id"])
    return jsonify(ok=True, id=site["id"])


@app.delete("/api/sites/<sid>")
def sites_delete(sid):
    save(F_SITES, [x for x in load(F_SITES, []) if x["id"] != sid])
    import shutil as _sh
    _sh.rmtree(os.path.join(PROFILES, sid), ignore_errors=True)
    return jsonify(ok=True)


@app.post("/api/sites/<sid>/login")
def sites_login(sid):
    return jsonify(job=worker().submit("login", site_id=sid))


@app.post("/api/sites/<sid>/autologin")
def sites_autologin(sid):
    """Проверить тихий вход (как перед поиском) прямо сейчас."""
    return jsonify(job=worker().submit("auto_login", site_id=sid))


@app.post("/api/sites/<sid>/close")
def sites_close(sid):
    return jsonify(job=worker().submit("close", site_id=sid))


@app.get("/api/jobs/<jid>")
def job_status(jid):
    w = _worker[0]
    return jsonify((w.jobs.get(jid) if w else None) or {"state": "error", "msg": "Задание не найдено"})


def site_for_tender(t):
    """Сайт из «Сайты и пароли», на котором опубликован тендер (по источнику или адресу)."""
    _migrate_sites()
    sites = load(F_SITES, [])
    for x in sites:     # сначала — по адресу страницы тендера
        if t.get("url") and x.get("url") and autofill.same_site(t["url"], x["url"]):
            return x
    src = t.get("source") or "gov"
    for x in sites:
        if (x.get("src") or x["id"]) == src:
            return x
    return None


@app.post("/api/autofill/<tid>")
def autofill_start(tid):
    b = request.json or {}
    t = _find_tender(tid) or {}
    own = site_for_tender(t)
    site = get_site(b.get("site_id", "")) or own
    if not site:
        return jsonify(error="Выберите сайт"), 400
    url = (b.get("url") or "").strip()
    # тендер с другого сайта — открываем его сайт, а не выбранный по ошибке
    if own and url and not autofill.same_site(url, site.get("url", "")) and autofill.same_site(url, own.get("url", "")):
        site = own
    h = load(F_HISTORY, {}).get(tid, {})
    company = load(F_PROFILE, {})
    files = []
    if h.get("folder") and os.path.isdir(h["folder"]):
        for root, _, fns in os.walk(h["folder"]):
            for fn in fns:
                files.append({"path": os.path.join(root, fn), "type": ""})
    for f in h.get("lib_files", []):
        files.append(f)
    for f in files:  # тип для файлов компании
        if not f.get("type"):
            f["type"] = next((x["type"] for x in h.get("lib_files", []) if os.path.basename(x["path"]) == os.path.basename(f["path"])), "")
    offer = {"total": sum(h.get("prices") or [0]), "delivery": h.get("delivery", ""), "warranty": h.get("warranty", "")}
    data = {"profile": company, "prices": h.get("prices") or [], "delivery": h.get("delivery", ""),
            "warranty": h.get("warranty", ""), "files": files, "rules": site.get("rules", ""),
            "placeholders": documents.placeholders(t, {"fields": {}}, company, offer)}
    return jsonify(job=worker().submit("fill", site_id=site["id"], url=url, data=data), site=site.get("name", ""))


@app.get("/api/tender_site/<tid>")
def tender_site(tid):
    s_ = site_for_tender(_find_tender(tid) or {})
    return jsonify(site_id=(s_ or {}).get("id", ""), name=(s_ or {}).get("name", ""))


@app.post("/api/open_url")
def open_url_own_browser():
    """Открыть страницу в вашем обычном браузере (Edge/Chrome), где вы уже вошли в кабинет."""
    if phone_access().is_remote(request):
        return jsonify(error="Откройте ссылку прямо на телефоне"), 400
    u = ((request.json or {}).get("url") or "").strip()
    if not re.match(r"^https?://", u):
        return jsonify(error="Нет адреса страницы"), 400
    import webbrowser
    webbrowser.open(u)
    return jsonify(ok=True)


# ---------------------------------------------------------------- после победы
def _tender_any(tid):
    """Тендер из поиска, избранного или подготовленных пакетов (старые тендеры уходят из поиска, но пакет остаётся)."""
    t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None)
    h = load(F_HISTORY, {}).get(tid)
    if not t:
        t = load(F_FAV, {}).get(tid) or h
        if not t:
            return None
        t = dict(t)
        t["id"] = tid
        if not isinstance(t.get("amount"), (int, float)):
            t["amount"] = float(t.get("total") or 0) or sum(float(l.get("amount") or l.get("price") or 0) for l in (t.get("lots") or []))
        if "kind" not in t and "popp" in (t.get("url") or ""):
            t["kind"] = "popp"
    else:
        t = dict(t)
    if h:
        t["prepared"] = {"date": h.get("date", ""), "total": h.get("total"),
                         "lots": [{"number": str(l.get("number") or ""), "name": l.get("name", ""), "price": l.get("price"),
                                   "qty": l.get("qty"), "unit": l.get("unit")} for l in (h.get("lots") or [])]}
    return t


def _find_tender(tid):
    t = next((x for x in load(F_CACHE, []) if x["id"] == tid), None)
    return t or load(F_FAV, {}).get(tid) or load(F_HISTORY, {}).get(tid)


@app.get("/api/afterwin/<tid>")
def afterwin_get(tid):
    t = _find_tender(tid)
    if not t:
        return jsonify(error="Тендер не найден"), 404
    h = load(F_HISTORY, {}).get(tid, {})
    items = []
    for l in h.get("lots") or []:
        q = float(l.get("qty") or 1) or 1
        items.append({"name": l.get("name", ""), "unit": l.get("unit") or "шт", "qty": q,
                      "price": round(float(l.get("price") or 0) / q, 2)})
    if not items:
        items = [{"name": t.get("name", ""), "unit": "шт", "qty": 1, "price": t.get("amount", 0)}]
    det = t.get("detail") or {}
    by_no = {l.get("number"): l for l in det.get("lots", [])}
    if h.get("lots") and det.get("lots"):
        items = []
        for l in h["lots"]:
            src = by_no.get(l.get("number")) or {}
            prods = src.get("products") or []
            if prods:
                for pr in prods:
                    items.append({"name": pr["name"], "unit": pr["unit"], "qty": pr["qty"],
                                  "price": round(float(l.get("price") or 0) / pr["qty"], 2) if len(prods) == 1 and pr["qty"] else ""})
            else:
                q = float(l.get("qty") or 1) or 1
                items.append({"name": l.get("name", ""), "unit": l.get("unit") or "шт", "qty": q,
                              "price": round(float(l.get("price") or 0) / q, 2)})
    buyer = dict(load(F_ORGBUYER, {}).get(t.get("org", ""), {}))
    oi, bk = det.get("org_info") or {}, det.get("bank") or {}
    buyer.setdefault("buyer_address", oi.get("address", ""))
    if not bk.get("found"):  # реквизиты, найденные/введённые раньше для этой организации
        rem = load(F_ORGBANK, {}).get(t.get("org", ""), {})
        if rem.get("account") or rem.get("bik"):
            bk = {**rem, "found": True}
    if bk.get("found"):
        buyer.setdefault("buyer_account", bk.get("account", ""))
        buyer.setdefault("buyer_bik", bk.get("bik", ""))
        buyer.setdefault("buyer_bank", bk.get("bank", ""))
        if bk.get("inn"):
            buyer.setdefault("buyer_inn", bk["inn"])
    today = time.strftime("%d.%m.%Y")
    deal = {"contract_no": "", "contract_date": today, "doc_no": DOC_COUNTER.peek(), "doc_date": today,
            "subject": t.get("name", ""), "delivery_address": h.get("place", ""),
            "buyer": t.get("org", ""), **buyer}
    tpls = sorted(f for f in os.listdir(TEMPLATES_AFTER) if not f.startswith(("~$", ".")))
    return jsonify(tender={k: t.get(k) for k in ("id", "number", "name", "org", "amount", "deadline")},
                   deal=deal, items=items, templates=tpls)


@app.post("/api/afterwin/<tid>")
def afterwin_build(tid):
    import zipfile
    t = _find_tender(tid)
    if not t:
        return jsonify(error="Тендер не найден"), 404
    b = request.json or {}
    deal, items = b.get("deal") or {}, [i for i in (b.get("items") or []) if (i.get("name") or "").strip()]
    if not items:
        return jsonify(error="Добавьте хотя бы одну позицию"), 400
    if deal.get("doc_no") == DOC_COUNTER.peek():
        deal["doc_no"] = DOC_COUNTER.take()
    keys = ("buyer_address", "buyer_inn", "buyer_bik", "buyer_bank", "buyer_account", "buyer_position",
            "buyer_fio", "buyer_by", "buyer_basis")
    if t.get("org"):
        ob = load(F_ORGBUYER, {})
        ob[t["org"]] = {k: deal.get(k, "") for k in keys if deal.get(k)} | {"buyer": deal.get("buyer", "")}
        save(F_ORGBUYER, ob)
    h = load(F_HISTORY, {}).get(tid, {})
    base = h.get("folder") if h.get("folder") and os.path.isdir(h["folder"]) else pkg_folder(t)
    folder = os.path.join(base, "После_победы")
    try:
        files, vals = documents.build_after_win(t, load(F_PROFILE, {}), deal, items, folder, TEMPLATES_AFTER, COUNTER)
    except Exception as e:
        errlog.exc()
        return jsonify(error=f"Не удалось сформировать: {e}"), 500
    zpath = base + "_после_победы.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, os.path.basename(f))
    pdf = pdf_start(tid) if _settings().get("pdf_auto", True) and tid in load(F_HISTORY, {}) else ""
    return jsonify(pdf=pdf, folder=folder, zip=_rel_zip(zpath), files=[os.path.basename(f) for f in files],
                   total=vals["ИтогоТекст"], doc_no=deal.get("doc_no"))


@app.get("/api/sample_template")
def sample_template():
    """Пример шаблона с метками, чтобы было видно, как это работает."""
    from docx import Document
    path = os.path.join(DATA, "Пример_шаблона.docx")
    d = Document()
    d.add_heading("Сопроводительное письмо", 1)
    d.add_paragraph("Кому: {{Заказчик}}")
    d.add_paragraph("{{ОПФ}} «{{Компания}}» (ИНН {{ИНН}}) направляет конкурсную заявку по закупке "
                    "№ {{НомерТендера}} «{{НазваниеТендера}}» на сумму {{ЦенаПредложения}} сом "
                    "({{ЦенаПрописью}}).")
    d.add_paragraph("{{Должность}} ______________ {{Руководитель}}        {{Дата}}")
    d.save(path)
    return send_file(path, as_attachment=True)


# ---------------------------------------------------------------- автопоиск

# ---------------------------------------------------------------- вскрытие и итоги
_rcheck = {"busy": set(), "log": {}}
CHECK_EVERY_MIN = 30     # как часто проверять итоги в фоне
TRACK_DAYS = 45          # сколько дней после срока подачи следить


def track_add(tid, t, auto=False):
    tr = load(F_TRACK, {})
    old = tr.get(tid, {})
    tr[tid] = {**old, "tid": tid, "number": t.get("number", ""), "name": t.get("name", ""), "org": t.get("org", ""),
               "url": t.get("url", ""), "kind": t.get("kind", ""), "src": t.get("src", ""),
               "deadline": t.get("deadline", ""), "added": old.get("added") or time.strftime("%d.%m.%Y %H:%M"),
               "auto": old.get("auto", auto), "stage": old.get("stage", "wait")}
    save(F_TRACK, tr)
    return tr[tid]


def push_notice(kind, tid, title, text):
    items = load(F_NOTIFY, [])
    nid = (items[-1]["id"] + 1) if items else 1
    items.append({"id": nid, "t": time.time(), "time": time.strftime("%d.%m.%Y %H:%M"), "kind": kind, "tid": tid,
                  "title": title, "text": text, "read": False})
    save(F_NOTIFY, items[-200:])
    notify(f"{title}. {text}")
    threading.Thread(target=telegram_send, args=(f"{title}\n{text}",), daemon=True).start()
    if kind == "win" and time.time() - _last_ping[0] > 90 and not os.environ.get("TENDERBOT_NO_BROWSER"):
        try:  # окно программы закрыто — открываем его, чтобы сообщение о победе было видно
            open_window(f"http://127.0.0.1:{os.environ.get('TENDERBOT_PORT', 8765)}/#win")
        except Exception:
            pass


def _money(x):
    return f"{x:,.2f}".replace(",", " ").replace(".00", "") if x else "—"


def check_results(tid, manual=False, owned=False):
    """Проверяет протокол вскрытия и итоги по одному тендеру, сохраняет и при изменениях шлёт уведомления."""
    rec0 = load(F_TRACK, {}).get(tid)
    t = _find_tender(tid) or rec0
    if not t:
        _rcheck["busy"].discard(tid)
        return {"error": "Тендер не найден — откройте его из поиска ещё раз."}
    if tid in _rcheck["busy"] and not owned:
        return {"error": "Уже проверяю, подождите…"}
    _rcheck["busy"].add(tid)
    try:
        def say(m):
            _rcheck["log"][tid] = m
        res = tresults.fetch_results(t, progress=say)
    except Exception as e:
        errlog.exc()
        res = {"error": f"Не удалось открыть сайт: {e}", "opening": None, "evaluation": None,
               "checked": time.strftime("%d.%m.%Y %H:%M"), "supported": True}
    finally:
        _rcheck["busy"].discard(tid)
        _rcheck["log"].pop(tid, None)
    summ = tresults.summarize(res.get("opening"), res.get("evaluation"), tresults.my_names(load(F_PROFILE, {})))
    if tid not in load(F_TRACK, {}):
        track_add(tid, t, auto=not manual)
    tr = load(F_TRACK, {})
    rec = tr[tid]
    prev_stage = rec.get("stage", "wait")
    if res.get("opening") or res.get("evaluation") or not res.get("error"):
        rec.update({"opening": res.get("opening"), "evaluation": res.get("evaluation"), "summary": summ,
                    "site_status": res.get("status", ""), "stage": summ["stage"] if summ["stage"] != "none" else "wait"})
    rec["last_check"] = res.get("checked")
    rec["error"] = res.get("error", "")
    rec["supported"] = res.get("supported", True)
    nm = f'№ {rec.get("number", "")} «{(rec.get("name") or "")[:80]}»'
    sent = rec.setdefault("sent", {})
    if summ["stage"] in ("opened", "evaluated") and not sent.get("opened"):
        n = len((res.get("opening") or {}).get("participants", []))
        mine = summ["my_lots"]
        txt = f"{nm}: участников — {n}." + (" Ваше место по цене: " + ", ".join(
            f'{m["lot"]} — {m["rank"]} из {m["of"]} ({_money(m["price"])} сом)' for m in mine) if mine else "")
        if summ["stage"] == "opened":
            push_notice("opened", tid, "Тендер вскрыт", txt)
        sent["opened"] = True
    if summ["stage"] == "evaluated" and not sent.get("result"):
        if summ["win"]:
            txt = f"{nm}. Выигранные лоты: " + "; ".join(f'{w["lot"]} {w["name"]} — {_money(w["price"])} сом' for w in summ["won_lots"])
            push_notice("win", tid, "🏆 Вы выиграли тендер!", txt)
        elif summ["participated"]:
            parts = []
            if summ["reserve_lots"]:
                parts.append("вы в резерве: " + ", ".join(f'{r["lot"]} — {r["place"]} место' for r in summ["reserve_lots"]))
            if summ["lost_lots"]:
                parts.append("победил: " + "; ".join(f'{l["lot"]} — {l["winner"] or "нет"}' for l in summ["lost_lots"]))
            push_notice("result", tid, "Итоги тендера", f"{nm}: " + ("; ".join(parts) or "победа не у вас"))
        else:
            push_notice("result", tid, "Итоги тендера опубликованы", nm)
        sent["result"] = True
    tr = load(F_TRACK, {})
    tr[tid] = {**tr.get(tid, {}), **rec}
    save(F_TRACK, tr)
    try:
        market_refresh([tid])
    except Exception:
        errlog.exc()
    return {"ok": True, **tr[tid]}


def results_loop():
    """Фоновая проверка: после срока подачи — раз в 30 минут, пока не появятся итоги."""
    time.sleep(40)
    while True:
        try:
            if load(F_SETTINGS, {}).get("watch_results", True):
                for tid, rec in list(load(F_TRACK, {}).items()):
                    if (rec.get("sent") or {}).get("result") or rec.get("supported") is False:
                        continue
                    if not tresults.deadline_passed(rec):
                        continue
                    d = scraper.parse_any_date(rec.get("deadline", ""))
                    try:
                        if d and (datetime.now() - datetime.strptime(d[:10], "%d.%m.%Y")).days > TRACK_DAYS:
                            continue
                    except ValueError:
                        pass
                    if time.time() - rec.get("_ts", 0) < CHECK_EVERY_MIN * 60:
                        continue
                    tr = load(F_TRACK, {})
                    if tid in tr:
                        tr[tid]["_ts"] = time.time()
                        save(F_TRACK, tr)
                    check_results(tid)
        except Exception:
            errlog.exc()
        time.sleep(20 if CHECK_EVERY_MIN == 0 else 120)


@app.get("/api/track")
def track_list():
    tr = load(F_TRACK, {})

    def key(r):
        a = r.get("added", "")
        return (0 if (r.get("summary") or {}).get("win") else 1, "".join(reversed([a[6:10], a[3:5], a[:2], a[11:]])))
    items = sorted(tr.values(), key=key)
    items.sort(key=lambda r: 0 if (r.get("summary") or {}).get("win") else 1)
    return jsonify(items=items)


@app.post("/api/track/<tid>")
def track_toggle(tid):
    b = request.json or {}
    tr = load(F_TRACK, {})
    if b.get("off"):
        tr.pop(tid, None)
        save(F_TRACK, tr)
        return jsonify(ok=True, tracked=False)
    t = _find_tender(tid)
    if not t:
        return jsonify(error="Тендер не найден"), 404
    track_add(tid, t)
    return jsonify(ok=True, tracked=True)


@app.post("/api/opening/<tid>")
def opening_check(tid):
    """Кнопка «Посмотреть вскрытие»: проверить сейчас (в фоне); ответ забирается через GET."""
    if tid not in _rcheck["busy"]:
        t = _find_tender(tid)
        if t and tid not in load(F_TRACK, {}):
            track_add(tid, t)
        _rcheck["busy"].add(tid)

        threading.Thread(target=check_results, args=(tid, True, True), daemon=True).start()
    return jsonify(ok=True)


# ------------------------------------------------------------------ анализ тендера (цены, участники, заказчик)
F_ANALYSIS = os.path.join(DATA, "analysis.json")
F_PHONEDET = os.path.join(DATA, "phone_detail.json")


_popp_lock = threading.Lock()


_popp_jobs = {}


@app.post("/api/phone/popp")
def phone_popp():
    """Запасной поиск для телефона: если сайт госзакупок (popp) отдаёт телефону свою страницу ошибки,
    компьютер ищет сам в невидимом браузере (фоном) и отдаёт страницы списка — телефон разберёт их как обычно.
    Ответ сразу: {busy: true} — телефон спрашивает ещё раз, пока не придёт {html} или {error}."""
    b = request.json or {}
    host = str(b.get("host") or "")
    if host not in ("zakupki.gov.kg", "zakupki.okmot.kg"):
        return jsonify(error="неизвестный сайт"), 400
    q = str(b.get("q") or "")[:200]
    key = host + "|" + q
    j = _popp_jobs.get(key)
    if j and not j["busy"] and time.time() - j["ts"] < 300:
        if b.get("poll"):
            _popp_jobs.pop(key, None)
        return jsonify(j["res"])
    if not (j and j["busy"]):
        _popp_jobs[key] = {"busy": True, "ts": time.time()}

        def work():
            try:
                res = _popp_search(host, q)
            except Exception as e:  # noqa: BLE001
                res = {"error": f"компьютер не смог открыть сайт: {e.__class__.__name__}"}
            _popp_jobs[key] = {"busy": False, "ts": time.time(), "res": res}
        threading.Thread(target=work, daemon=True).start()
    return jsonify(busy=True)


def _popp_search(host, q):
    maxp = 30 if q.strip() else 10
    if not _popp_lock.acquire(timeout=200):
        return {"error": "компьютер занят другим поиском"}
    try:
        import time as _t
        from playwright.sync_api import sync_playwright
        t_end = _t.time() + 150
        out = []
        with sync_playwright() as pw:
            br = scraper.launch_browser(pw, True)
            try:
                pg = br.new_page(locale="ru-RU", user_agent=scraper.HEADERS["User-Agent"])
                pg.set_default_timeout(60000)
                pg.goto(f"https://{host}/popp/view/order/list.xhtml", wait_until="load")
                links = 'a[href*="view.xhtml?id="]'
                sig = lambda: pg.eval_on_selector_all(links, "e=>e.map(a=>a.getAttribute('href')).join('|')")
                if q.strip():
                    box = pg.wait_for_selector('input[id$="search-field"]', timeout=60000)
                    box.fill(q)
                    before = sig()
                    pg.evaluate("""()=>{const f=document.querySelector('input[id$="search-field"]').closest('form');
                        const b=f&&f.querySelector('button[type=submit],input[type=submit],button');if(b)b.click()}""")
                    for _ in range(60):
                        pg.wait_for_timeout(500)
                        try:
                            if pg.evaluate("document.readyState") == "complete" and sig() != before:
                                break
                        except Exception:  # noqa: BLE001 — страница перезагружается
                            pass
                pg.wait_for_load_state("load")
                pg.wait_for_timeout(800)
                try:   # 50 объявлений на странице
                    if pg.evaluate("""()=>{const s=[...document.querySelectorAll('select')].find(s=>[...s.options].some(o=>o.text.trim()==='50'));
                        if(!s||(s.options[s.selectedIndex]||{text:''}).text.trim()==='50')return false;
                        s.value=[...s.options].find(o=>o.text.trim()==='50').value;s.dispatchEvent(new Event('change',{bubbles:true}));return true}"""):
                        before = sig()
                        for _ in range(30):
                            pg.wait_for_timeout(500)
                            if sig() != before:
                                break
                except Exception:  # noqa: BLE001
                    pass
                out.append(pg.content())
                opn = lambda: bool(re.search(r"Приём заявок|Кабыл алуу", pg.inner_text("body")))
                quiet = 0 if opn() else 1
                for _ in range(maxp):
                    nx = pg.query_selector("a.ui-paginator-next:not(.ui-state-disabled)")
                    if not nx or quiet >= 4 or _t.time() > t_end:   # телефон ждёт не дольше 3 минут
                        break
                    before = sig()
                    nx.click()
                    for _ in range(30):
                        pg.wait_for_timeout(500)
                        if sig() != before:
                            break
                    if sig() == before:
                        break
                    out.append(pg.content())
                    quiet = 0 if opn() else quiet + 1
            finally:
                br.close()
        if not any("view.xhtml?id=" in h for h in out):
            txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out[0] if out else ""))[:150]
            return {"error": "сайт и компьютеру ответил без списка: " + txt.strip()}
        return {"html": "\n<!--tbpage-->\n".join(out), "pages": len(out)}
    finally:
        _popp_lock.release()


@app.post("/api/phone/detail")
def phone_detail():
    """Карточка объявления для телефона (Госзакупки КР, Муниципальные и др.): компьютер сам открывает сайт
    и отдаёт лоты, условия, требования и файлы. Портал ЭГЗ телефон читает сам."""
    b = request.json or {}
    bt = b.get("tender") if isinstance(b.get("tender"), dict) else {}
    tid = str(bt.get("id") or "")
    t = _find_tender(tid) or (bt if bt.get("url") and bt.get("name") else None)
    rec = None if b.get("force") else card_get(tid) if tid else None
    if rec and rec.get("det") and ("docs" in rec["det"] or not _is_tk(bt)):   # из хранилища — мгновенно
        det, fetched = rec["det"], False
        if t and time.time() - rec.get("at", 0) > CARD_FRESH and _is_open(t):
            card_queue(tid)
    else:
        old = load(F_PHONEDET, {}).get(tid) if tid and not b.get("force") else None
        if old and ("docs" in old or not _is_tk(bt)):   # сохранённая прежними версиями
            return jsonify(detail=old)
        if not t:
            return jsonify(error="Объявление не найдено"), 404
        try:
            det, fetched = _detail_fetch(dict(t), headless=True), True
        except Exception as e:  # noqa: BLE001
            return jsonify(error=f"сайт не открылся: {e.__class__.__name__}")
        if tid:
            rec, ch = card_put({**t, "id": tid}, det)
            if rec:
                _card_apply({**t, "id": tid}, det, ch)
    slim = {"fields": {k: str(v)[:400] for k, v in (det.get("fields") or {}).items() if v and not str(k).startswith("_") and not re.match(r"(?i)rows per page|записей на стр", str(k))},
            "lots": [{k: l.get(k) for k in ("number", "name", "amount", "place", "delivery", "terms", "unit", "qty")}
                     | {"products": [{k: p.get(k) for k in ("name", "okgz", "unit", "qty")} for p in (l.get("products") or [])[:30]]}
                     for l in (det.get("lots") or [])[:60]],
            "requirements": [str(x)[:500] for x in (det.get("requirements") or [])[:40]],
            "attachments": [{"name": a.get("name", ""), "url": a.get("url", "")} for a in (det.get("attachments") or [])[:30]
                            if isinstance(a, dict) and a.get("url")],
            "docs": [{"name": d.get("name", ""), "how": d.get("how", ""), "text": (d.get("text") or "")[:3000],
                      "items": (d.get("items") or [])[:80]} for d in (det.get("docs") or [])[:8]],
            "doc_facts": det.get("doc_facts") or {},
            "warning": det.get("warning", ""), "card": card_info(rec, fetched)}
    return jsonify(detail=slim)


@app.post("/api/analysis/<tid>")
def analysis_start(tid):
    import analytics
    b = request.json or {}
    if b.get("stop"):   # кнопка «Остановить анализ»
        j = analytics.stop(tid)
        return jsonify(busy=j.get("busy"), stopping=True, log=j.get("log", ""), res=None, error="")
    t = _find_tender(tid) or (b.get("tender") if isinstance(b.get("tender"), dict) and b["tender"].get("name") else None)
    if not t:
        return jsonify(error="Тендер не найден"), 404
    # лоты с телефона (он уже открыл карточку на портале) — чтобы считать цену по каждому лоту отдельно
    bt = b.get("tender") if isinstance(b.get("tender"), dict) else {}
    plots = [l for l in ((bt.get("detail") or {}).get("lots") or []) if isinstance(l, dict) and (l.get("name") or "").strip()]
    force = bool(b.get("force"))
    if plots and len((t.get("detail") or {}).get("lots") or []) < len(plots):
        t = dict(t, detail=dict(t.get("detail") or {}, lots=plots))
    if len(plots) > 1:
        saved = load(F_ANALYSIS, {}).get(tid) or {}
        if saved and len(saved.get("lots") or []) != len(plots):
            force = True   # старый анализ считался одной суммой, без лотов
    j = analytics.start(tid, t, DATA, tresults.my_names(load(F_PROFILE, {})), F_ANALYSIS, force=force)
    try:   # после вскрытия программа сама сверит советуемую цену с итогом («Рынок и точность»)
        if tid not in load(F_TRACK, {}) and (scraper.parse_date(t.get("deadline", "")) or datetime(2100, 1, 1)) > datetime.now():
            track_add(tid, t, auto=True)
    except Exception:
        errlog.exc()
    return jsonify(busy=j.get("busy"), log=j.get("log", ""), res=_with_hint(j.get("res"), t), error=j.get("error", ""))


def _with_hint(res, t):
    """К анализу — подсказка из своей базы «Рынок и точность» (как снижают у заказчика и по похожему товару)."""
    if not isinstance(res, dict):
        return res
    try:
        h = market.hint(load(F_MARKET, {}), (t or {}).get("org") or (res.get("org") or {}).get("name", ""), (t or {}).get("name", ""))
    except Exception:
        errlog.exc()
        h = ""
    return {**res, "market_hint": h}


@app.get("/api/analysis/<tid>")
def analysis_get(tid):
    import analytics
    j = analytics.JOBS.get(tid) or {"busy": False, "res": load(F_ANALYSIS, {}).get(tid)}
    t = _find_tender(tid) or {}
    return jsonify(busy=j.get("busy"), log=j.get("log", ""), res=_with_hint(j.get("res"), t), error=j.get("error", ""), tender=t,
                   stopped=bool(j.get("stopped")))


# ------------------------------------------------------------------ контакты участников (телефон, WhatsApp, почта)
F_CONTACTS = os.path.join(DATA, "contacts.json")
_contacts_lock = threading.Lock()
_contacts_busy = {}


def _contact_inns(tid):
    """Участники из анализа тендера: [(название, ИНН)]. В старых анализах ИНН нет — ищем по названию в истории Портала ЭГЗ."""
    import analytics
    res = (analytics.JOBS.get(tid) or {}).get("res") or load(F_ANALYSIS, {}).get(tid) or {}
    comps = [c for c in (res.get("companies") or []) if not c.get("me")][:15]
    need = [c for c in comps if not c.get("inn")]
    by_name = {}
    if need:
        try:
            det = analytics._load(os.path.join(DATA, "egz_hist_det.json"), {})
            for rec in det.values():
                for p in rec.get("parts") or []:
                    if p.get("inn"):
                        by_name.setdefault(tresults.norm_name(analytics.short_name(p.get("n", ""))), p["inn"])
        except Exception:  # noqa: BLE001
            pass
    out = []
    for c in comps:
        inn = c.get("inn") or by_name.get(tresults.norm_name(c.get("name", "")), "")
        out.append((c.get("name", ""), str(inn)))
    return out


def _contacts_fill(tid, inns, names=()):
    """Фоном: ИНН по названию (если не знаем), быстрые карточки Портала ЭГЗ (телефон, адрес), потом почта из реестра zakupki.gov.kg."""
    import analytics
    import contacts
    import egz
    try:
        e = egz.Egz()
        if names:
            norm = lambda s: tresults.norm_name(analytics.short_name(s))
            found = {}
            for n in names:
                try:
                    found[n] = contacts.egz_find_inn(e, n, norm)
                except Exception:  # noqa: BLE001
                    continue
            with _contacts_lock:
                db = load(F_CONTACTS, {})
                db.setdefault("_names", {}).update(found)
                save(F_CONTACTS, db)
            inns = sorted(set(inns) | {i for i in found.values() if i and not contacts.fresh(db.get(i))})
        quick = {}
        for inn in inns:
            try:
                quick[inn] = contacts.egz_card(e, inn)
            except Exception:  # noqa: BLE001
                quick[inn] = {}
        with _contacts_lock:
            db = load(F_CONTACTS, {})
            for inn, a in quick.items():
                if not contacts.fresh(db.get(inn)):
                    db[inn] = dict(contacts.merge(a, {}), ts=time.time(), full=False)
            save(F_CONTACTS, db)
        try:
            full = contacts.popp_cards(inns)
        except Exception:  # noqa: BLE001 — нет браузера или сайт недоступен: остаются данные ЭГЗ
            full = {}
        with _contacts_lock:
            db = load(F_CONTACTS, {})
            for inn in inns:
                b = full.get(inn)
                if b is None:   # реестр не открылся — попробуем в следующий раз
                    continue
                db[inn] = dict(contacts.merge(quick.get(inn) or {}, b), ts=time.time(), full=True)
            save(F_CONTACTS, db)
    finally:
        _contacts_busy.pop(tid, None)


@app.get("/api/contacts")
def contacts_get():
    """Контакты участников из анализа тендера: {contacts: {название: {phones:[{n,tel,wa}], email, address, site}}, busy}."""
    import contacts
    tid = request.args.get("tid", "")
    db = load(F_CONTACTS, {})
    known = db.get("_names") or {}
    pairs = [(n, inn or known.get(n, "")) for n, inn in _contact_inns(tid)]
    names = [n for n, inn in pairs if not inn and n not in known]
    todo = sorted({inn for _, inn in pairs if inn and not contacts.fresh(db.get(inn))})
    if (todo or names) and tid not in _contacts_busy:
        _contacts_busy[tid] = True
        threading.Thread(target=_contacts_fill, args=(tid, todo, names), daemon=True).start()
    if names:
        todo = todo or ["?"]
    out = {}
    for name, inn in pairs:
        rec = db.get(inn) if inn else None
        out[name] = {k: rec.get(k) for k in ("phones", "email", "address", "site")} if rec else ({} if inn or name in names else {"none": True})
    return jsonify(contacts=out, busy=bool(todo) or tid in _contacts_busy)


# ------------------------------------------------------------------ рынок и точность анализа
F_MARKET = os.path.join(DATA, "market.json")
_market_lock = threading.Lock()


def _market_extra(t):
    reg, city = place_of(t)
    try:
        cats = catlib.tags(t)
    except Exception:
        cats = []
    return {"reg": reg, "city": city, "cats": cats, "amount": t.get("amount") or 0}


def market_refresh(tids=None):
    """Положить в базу итоги вскрытий (из слежки) и прошлые тендеры из анализов. Без tids — всё, что есть."""
    with _market_lock:
        db = load(F_MARKET, {})
        tr, an = load(F_TRACK, {}), load(F_ANALYSIS, {})
        for tid in (tids if tids is not None else list(tr)):
            rec = tr.get(tid)
            if not rec or not (rec.get("opening") or rec.get("evaluation")):
                continue
            t = _find_tender(tid) or {}
            market.ingest(db, tid, rec, an.get(tid), _market_extra({**rec, **t}))
        for a in an.values():
            market.ingest_history(db, a, _market_extra)
        save(F_MARKET, db)
        return db


@app.get("/api/market")
def market_get():
    db = market_refresh()
    out = market.summary(db, request.args.get("q", ""), request.args.get("reg", ""))
    try:
        out["auto"] = _mdb_status()
    except Exception:
        errlog.exc()
    return jsonify(out)


# ------------------------------------------------------------------ база рынка по товарам (все тендеры ЭГЗ, в фоне)
F_MDB = os.path.join(DATA, "market.db")
_MDB_STOP = threading.Event()


def mdb():
    return marketdb.connect(F_MDB)


def _mdb_status():
    s = marketdb.status(mdb())
    a = s.get("auto") or {}
    m = (a.get("methods") or {}).get(a.get("best") or "")
    s["auto_text"] = (f"Цену анализ считает {marketdb.METHOD_RU.get(a['best'], '')}: на прошлых тендерах попадание {m['hit']}%, "
                      f"обычная ошибка {str(m['err']).replace('.', ',')}% (проверено {m['n']} лотов, {a.get('time', '')}).") if m else ""
    s["methods"] = [{"name": marketdb.METHOD_RU.get(k, k), "best": k == a.get("best"), **v}
                    for k, v in sorted((a.get("methods") or {}).items(), key=lambda kv: -kv[1]["hit"])]
    return s


@app.get("/api/market/status")
def mdb_status():
    return jsonify(_mdb_status())


@app.post("/api/market/collect")
def mdb_collect():
    """Кнопка «Обновить сейчас»: внеочередной проход сборщика."""
    if marketdb.STATUS.get("running"):
        return jsonify(ok=True, busy=True, status=_mdb_status())

    def work():
        marketdb.STATUS.update(running=True, error="", log="Обновляю базу рынка…")
        try:
            marketdb.collect(DATA, place_of, _MDB_STOP, say=lambda m: marketdb.STATUS.update(log=m))
            marketdb.backtest(mdb())
            marketdb.STATUS.update(last=time.time(), log="")
        except Exception as e:  # noqa: BLE001
            marketdb.STATUS.update(error=f"сбор рынка не получился: {str(e)[:200]}", log="")
            errlog.exc()
        finally:
            marketdb.STATUS["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return jsonify(ok=True, busy=True)


@app.get("/api/market/products")
def mdb_products():
    try:
        r = marketdb.products(mdb(), request.args.get("q", ""), int(request.args.get("limit") or 60), request.args.get("grp", ""))
    except Exception as e:  # noqa: BLE001
        errlog.exc()
        return jsonify(error=f"База рынка не открылась: {e}"), 500
    return jsonify(**r, status=_mdb_status())


@app.get("/api/market/product")
def mdb_product():
    r = marketdb.product(mdb(), request.args.get("key", ""))
    for x in r.get("regions") or []:
        x["name"] = dict([(k, n) for k, n, _ in REGIONS] + REG_EXTRA).get(x["reg"], "не указано")
    return jsonify(r)


def _reg_names(xs):
    names = dict([(k, n) for k, n, _ in REGIONS] + REG_EXTRA)
    for x in xs or []:
        x["name"] = names.get(x.get("reg"), "не указано")


@app.get("/api/market/company")
def mdb_company():
    """Карточка участника из базы рынка + открытые сведения о компании с Портала ЭГЗ (раз в 30 дней)."""
    key = request.args.get("key", "") or market.key(request.args.get("name", ""))
    c = mdb()
    inn = marketdb.company_info_need(c, key)
    if inn:   # сведений ещё нет — загрузка в фоне; ждём не больше 4 с, остальное покажется при следующем открытии
        def go():
            try:
                _company_info_fetch(key, inn, request_name)
            except Exception:  # noqa: BLE001 — нет связи с порталом: фоновая работа попробует позже
                pass
        request_name = request.args.get("name", "")
        th = threading.Thread(target=go, daemon=True)
        th.start()
        th.join(4)
    r = marketdb.company(c, key)
    if inn and not r.get("info"):
        r["info_pending"] = True
    _reg_names(r.get("regions"))
    db = load(F_CONTACTS, {})
    rec = db.get(r.get("inn") or "") or {}
    if rec.get("email"):
        r.setdefault("info", {})["email"] = rec["email"]
    return jsonify(r)


@app.get("/api/market/customer")
def mdb_customer():
    org = request.args.get("org", "")
    r = marketdb.customer(mdb(), org)
    if r.get("none") and org:   # имя из другого списка (сокращённое) — ищем того же заказчика по ключу
        r = marketdb.customer(mdb(), marketdb.org_by_name(mdb(), org) or org)
    if r.get("reg"):
        x = [{"reg": r["reg"]}]
        _reg_names(x)
        r["reg_name"] = x[0]["name"]
    return jsonify(r)


# ---------- мои товары: прайсы, счета, КП и ручной ввод; подбор к лотам и маржа ----------
_mg = {"busy": False, "log": "", "last": []}


def _mg_import(paths):
    _mg.update(busy=True, log="читаю файлы…")
    out = []
    try:
        for i, (pth, name) in enumerate(paths, 1):
            _mg["log"] = f"читаю {i} из {len(paths)}: {name}"
            st = os.stat(pth)
            out.append(mygoods.import_file(pth, name, f"{int(st.st_mtime)}-{st.st_size}"))
    except Exception:
        errlog.exc(source="Мои товары: чтение файла")
    finally:
        _mg.update(busy=False, log="", last=out)
    return out


def _mg_save_upload(name, data):
    os.makedirs(PRICES, exist_ok=True)
    name = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(name or "файл"))[:120] or "файл"
    pth = os.path.join(PRICES, name)
    with open(pth, "wb") as f:
        f.write(data)
    return pth, name


@app.get("/api/mygoods")
def mg_list():
    r = mygoods.listing(request.args.get("q", ""), request.args.get("grp", ""), int(request.args.get("limit") or 400))
    r.update(busy=_mg["busy"], log=_mg["log"], folder=PRICES, exts=list(mygoods.EXTS))
    return jsonify(r)


@app.post("/api/mygoods/upload")
def mg_upload():
    """Файлы с компьютера: кладём в папку «Мои прайсы» и читаем (несколько — в фоне)."""
    paths = [_mg_save_upload(f.filename, f.read()) for f in request.files.getlist("files")]
    if not paths:
        return jsonify(error="Файлы не получены"), 400
    if len(paths) == 1:
        return jsonify(ok=True, reports=_mg_import(paths))
    threading.Thread(target=_mg_import, args=(paths,), daemon=True).start()
    return jsonify(ok=True, queued=len(paths))


@app.post("/api/mygoods/upload_b64")
def mg_upload_b64():
    """Файл с телефона (base64)."""
    import base64
    b = request.json or {}
    try:
        data = base64.b64decode((b.get("data") or "").split(",")[-1])
    except Exception:  # noqa: BLE001
        return jsonify(error="Файл повреждён"), 400
    if not data or len(data) > 25 * 1024 * 1024:
        return jsonify(error="Файл пустой или больше 25 МБ"), 400
    return jsonify(ok=True, reports=_mg_import([_mg_save_upload(b.get("name"), data)]))


@app.post("/api/mygoods/item")
def mg_item():
    r = mygoods.put_item(request.json or {})
    return jsonify(ok=bool(r), item=r, error="" if r else "Нужны название и цена закупки")


@app.post("/api/mygoods/delete")
def mg_delete():
    b = request.json or {}
    if b.get("file"):
        mygoods.forget_file(b["file"])
    if b.get("ids"):
        mygoods.delete(b["ids"])
    return jsonify(ok=True)


@app.post("/api/mygoods/settings")
def mg_settings():
    return jsonify(ok=True, settings=mygoods.set_settings(request.json or {}))


@app.post("/api/mygoods/rescan")
def mg_rescan():
    if not _mg["busy"]:
        threading.Thread(target=lambda: _mg.update(last=mygoods.scan_folder(PRICES)), daemon=True).start()
    return jsonify(ok=True)


@app.post("/api/mygoods/folder")
def mg_folder():
    os.makedirs(PRICES, exist_ok=True)
    return _open_path(PRICES)


@app.post("/api/mygoods/match")
def mg_match():
    """Позиции тендера → подходящие мои товары, цена рынка; сохранённый ранее выбор по этому тендеру."""
    b = request.json or {}
    try:
        mc = mdb()
    except Exception:  # noqa: BLE001
        mc = None
    r = mygoods.match(b.get("positions") or [], mc)
    r["picks"] = mygoods.picks_get(str(b.get("tid") or ""))
    return jsonify(r)


@app.post("/api/mygoods/pick")
def mg_pick():
    b = request.json or {}
    if b.get("tid"):
        mygoods.picks_put(str(b["tid"]), b.get("picks") or {})
    return jsonify(ok=True)


@app.get("/api/mygoods.csv")
def mg_csv():
    resp = make_response(mygoods.csv_text())
    resp.headers["Content-Type"] = "text/csv; charset=utf-8"
    resp.headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + requests.utils.quote("Мои товары.csv")
    return resp


@app.get("/api/market/products.csv")
def mdb_csv():
    """Цены всех участников по товарам (за единицу) — таблица для Excel."""
    import csv
    import io
    buf = io.StringIO()
    csv.writer(buf, delimiter=";").writerows(marketdb.csv_rows(mdb(), request.args.get("q", ""), request.args.get("grp", "")))
    r = make_response("\ufeff" + buf.getvalue())
    r.headers["Content-Type"] = "text/csv; charset=utf-8"
    r.headers["Content-Disposition"] = "attachment; filename=TenderBot_tovary.csv"
    return r


@app.get("/api/market.csv")
def market_csv():
    """Все цены участников по лотам — таблица для Excel."""
    db = load(F_MARKET, {})
    rows = [["Дата вскрытия", "Заказчик", "Область", "Объявление", "Лот", "План, сом", "Участник", "Цена, сом",
             "% к плану", "Победитель", "Отметка", "Советуемая цена", "Сверка анализа"]]
    names = {k: n for k, n, _ in REGIONS}
    names.update(dict(REG_EXTRA))
    for t in sorted((db.get("tenders") or {}).values(), key=lambda x: -x.get("opened", 0)):
        for L in t["lots"]:
            v = L.get("verdict") or {}
            for p in L["parts"] or [{"name": "", "price": 0, "win": False, "mark": ""}]:
                pct = round((p["price"] / L["plan"] - 1) * 100, 1) if p.get("price") and L.get("plan") else ""
                rows.append([t.get("date", ""), t.get("org", ""), names.get(t.get("reg", ""), ""), t.get("name", ""), L.get("name", ""),
                             L.get("plan") or "", p.get("name", ""), p.get("price") or "", pct, "да" if p.get("win") else "",
                             p.get("mark", "") or L.get("cancel", ""), L.get("advice") or "", v.get("text", "")])
    import csv
    import io
    buf = io.StringIO()
    csv.writer(buf, delimiter=";").writerows(rows)
    r = make_response("\ufeff" + buf.getvalue())
    r.headers["Content-Type"] = "text/csv; charset=utf-8"
    r.headers["Content-Disposition"] = "attachment; filename=TenderBot_rynok.csv"
    return r


@app.get("/api/opening/<tid>")
def opening_get(tid):
    rec = load(F_TRACK, {}).get(tid) or {}
    return jsonify(busy=tid in _rcheck["busy"], log=_rcheck["log"].get(tid, ""), rec=rec,
                   tender=_find_tender(tid) or {})


# ------------------------------------------------------------------ телефон без компьютера
F_PHONE_SYNC = os.path.join(DATA, "phone_sync.json")
_SLIM = ("id", "number", "name", "org", "amount", "deadline", "published", "type", "method", "source", "source_name", "url", "status")


def _slim(t, gstore=None):
    d = {k: t.get(k) for k in _SLIM if t.get(k) not in (None, "")}
    G = t.get("guar") or (gstore or {}).get(t.get("id"), {}) or {}
    for key in ("gokz", "goik"):
        g = G.get(key) or {}
        if g:
            d[key] = {k: g.get(k) for k in ("kind", "pct", "sum", "guess") if g.get(k) is not None}
    if G.get("na"):
        d["gna"] = True
    return d


def _phone_openings():
    """Вскрытие и итоги отслеживаемых тендеров — чтобы смотреть с телефона без компьютера и без сайтов."""
    out = {}
    for tid, r in list(load(F_TRACK, {}).items())[-300:]:
        op, ev = r.get("opening") or {}, r.get("evaluation") or {}
        if not op.get("participants") and not ev.get("lots") and not r.get("last_check"):
            continue
        out[tid] = {"checked": r.get("last_check", ""), "error": r.get("error", ""), "date": op.get("date", ""),
                    "parts": [{"name": p.get("name", ""), "me": bool(p.get("me")),
                               "lots": [{"lot": l.get("lot", ""), "price": l.get("price") or 0} for l in p.get("lots", [])]}
                              for p in op.get("participants", [])],
                    "eval": [{"lot": l.get("lot", ""), "name": l.get("name", ""), "price": l.get("price") or 0,
                              "cancel": l.get("cancel", ""),
                              "winners": [{"name": w.get("name", ""), "place": w.get("place", 0), "win": bool(w.get("win")),
                                           "me": bool(w.get("me"))} for w in l.get("winners", [])]}
                             for l in ev.get("lots", [])],
                    "published": ev.get("published", ""), "summary": r.get("summary") or {}}
    return out


def _phone_sites():
    """Все сайты с компьютера — для телефона: открыть сайт и искать на нём без компьютера."""
    out = []
    for x in load(F_SITES, []):
        url = (x.get("url") or "").strip()
        if not url:
            continue
        kind = x.get("kind") or ""
        q = ""
        if kind == "tenderskg":
            q = "https://www.tenders.kg/Announcements_list.php?pagesize=100&orderby=dPublishDate&qs={q}"
        else:
            srch = ((x.get("learn") or {}).get("search") or {})
            if srch.get("type") == "get" and "{q}" in (srch.get("url") or ""):
                q = srch["url"]
        # вход на сайт с компьютера (сохранённая сессия «Войти / открыть», до 7 дней) — телефон переносит её в свой браузер
        # и сразу убирает из файла копии; пароли не передаются
        ck = [{k: c.get(k) for k in ("name", "value", "domain", "path", "secure") if c.get(k) is not None}
              for c in _site_cookies(x.get("id")) if c.get("name")]
        # обычная сессия программы (вход логином/паролем через requests, напр. tenders.kg) — тоже на телефон
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").removeprefix("www.")
        if host and (x.get("login") or x.get("password_enc")):
            have = {(c.get("name"), c.get("domain")) for c in ck}
            for c in session.cookies:
                d = (c.domain or "").lstrip(".").removeprefix("www.")
                if d and (d == host or d.endswith("." + host) or host.endswith("." + d)) and (c.name, c.domain) not in have:
                    ck.append({"name": c.name, "value": c.value, "domain": c.domain, "path": c.path or "/", "secure": bool(c.secure)})
        st = _site_storage(x.get("id"), url)
        out.append({"id": x.get("id"), "name": x.get("name") or url, "url": url, "kind": kind,
                    "on": x.get("search", True) is not False, "q": q, "login_url": x.get("login_url") or url,
                    "has_login": bool(x.get("login") or x.get("password_enc") or ck or st), "cookies": ck, "storage": st,
                    "login_t": _site_login_time(x.get("id")) if (ck or st) else ""})
    return out


def _phone_psearch(gstore):
    ps = load(F_PSEARCH, {})
    if not ps.get("q"):
        return None
    by = {t["id"]: t for t in load(F_CACHE, [])}
    items = [_slim(by[i], gstore) for i in ps.get("ids", []) if i in by]
    return {"q": ps["q"], "asked": ps.get("asked", ""), "done": ps.get("done", ""), "error": ps.get("error", ""), "items": items}


@app.get("/api/phone/snapshot")
def phone_snapshot():
    """Всё, что телефон показывает, когда компьютер выключен: объявления, избранное, находки, пакеты."""
    gstore = load(F_GUAR, {})
    now = datetime.now()
    cache = load(F_CACHE, [])
    def is_open(t):
        try:
            return _is_open(t, now)
        except Exception:
            return True
    tenders = [_slim(t, gstore) for t in cache if is_open(t)]
    tenders.sort(key=lambda x: (x.get("published") or "")[6:10] + (x.get("published") or "")[3:5] + (x.get("published") or "")[:2], reverse=True)
    fav = load(F_FAV, {})
    store = load(F_AUTO, {})
    finds = []
    for tid, f in list(store.get("finds", {}).items())[-600:]:
        if f.get("hidden"):
            continue
        t = {**(f.get("t") or {}), "id": tid}
        finds.append({**_slim(t, gstore), "new": bool(f.get("new")), "found": f.get("found") or f.get("first", "")})
    hist = load(F_HISTORY, {})
    cache_by = {x.get("id"): x for x in load(F_CACHE, [])}
    packs = []
    for tid, h in hist.items():
        gk, gi = _hist_guar(tid, h, gstore)
        packs.append({"id": tid, "number": h.get("number", ""), "name": h.get("name", ""), "org": h.get("org", ""),
                      "deadline": h.get("deadline", ""), "date": h.get("date", ""), "gokz": gk, "goik": gi,
                      "url": h.get("url") or (cache_by.get(tid) or {}).get("url", "")})
    st = load(F_SETTINGS, {})
    return jsonify(t=time.time(), time=time.strftime("%d.%m.%Y %H:%M"), version=VERSION,
                   company=load(F_PROFILE, {}).get("company_name", ""),
                   tenders=tenders[:4000], fav=[_slim(v, gstore) | {"id": k, "note": v.get("note", "")} for k, v in fav.items()],
                   finds=finds[::-1], packs=packs[::-1],
                   cats=[c.get("name") for c in (st.get("categories") or []) if c.get("name")],
                   sites=_phone_sites(), openings=_phone_openings(), searching=bool(state.get("running")),
                   search_log=state.get("log", "") if state.get("running") else "", psearch=_phone_psearch(gstore),
                   apk=(lambda b: {"version": b[1]} if b else None)(_apk_pick()))


@app.post("/api/search/stop")
def search_stop():
    """Кнопка «⏹ Остановить»: прерывает загрузку с сайтов и очередь поиска; найденное до остановки сохраняется."""
    state.pop("_queued", None)
    if state.get("running"):
        scraper.STOP.set()
        state["log"] = "⏹ Останавливаю поиск…"
        return jsonify(ok=True, stopping=True)
    return jsonify(ok=True, stopping=False)


_prep_lock = threading.Lock()


def _phone_prepare(a, txt=""):
    """«Подготовить документы» с телефона: компьютер сам открывает объявление, берёт выбранные лоты
    (цена = плановая сумма, как подставляет окно подготовки на ПК) и формирует пакет. Подписывает и подаёт — человек."""
    tid = a.get("tid", "")
    t0 = a.get("t") or {}
    name = t0.get("name") or tid
    c = app.test_client()
    with _prep_lock:
        try:
            cache = load(F_CACHE, [])
            if not any(x["id"] == tid for x in cache):
                if not t0.get("url"):
                    raise RuntimeError("объявления нет в базе компьютера")
                cache.append({k: v for k, v in t0.items() if not k.startswith("_")} | {"id": tid})
                save(F_CACHE, cache)
            state["detail_log"] = f"📱 Готовлю документы: {name}"
            r = c.get(f"/api/detail/{tid}")
            t = r.get_json() or {}
            if r.status_code != 200:
                raise RuntimeError(t.get("error") or f"код {r.status_code}")
            det = t.get("detail") or {}
            want = {str(x).strip() for x in (a.get("lots") or []) if str(x).strip()}
            lots = []
            for i, l in enumerate(det.get("lots") or []):
                num = str(l.get("number") or i + 1).strip()
                if want and num not in want:
                    continue
                amt = float(l.get("amount") or 0)
                lots.append({"number": num, "name": l.get("name", ""), "qty": l.get("qty") or 1, "unit": l.get("unit") or "шт",
                             "price": amt, "planned": amt})
            if not lots:
                lots = [{"number": "1", "name": t.get("name", ""), "qty": 1, "unit": "компл.",
                         "price": float(t.get("amount") or 0), "planned": float(t.get("amount") or 0)}]
            # цена, которую вписали на телефоне (за все выбранные лоты): делим по лотам пропорционально плановым суммам
            try:
                want_total = float(a.get("price") or 0)
            except (TypeError, ValueError):
                want_total = 0
            plan_total = sum(float(l.get("planned") or 0) for l in lots)
            lp = a.get("lot_prices") if isinstance(a.get("lot_prices"), dict) else {}
            got = 0
            for l in lots:   # цена по каждому лоту, как поставили на телефоне
                try:
                    v = float(lp.get(l["number"]) or 0)
                except (TypeError, ValueError):
                    v = 0
                if v > 0:
                    l["price"] = round(v, 2)
                    got += 1
            if got:
                want_total = sum(float(l["price"] or 0) for l in lots)
            elif want_total > 0:
                if plan_total > 0:
                    k = want_total / plan_total
                    for l in lots:
                        l["price"] = round(float(l.get("planned") or 0) * k, 2)
                else:
                    lots[0]["price"] = want_total
            r = c.post(f"/api/prepare/{tid}", json={"lots": lots, "gopp": t.get("gopp_prefill") or {}, "download": True})
            j = r.get_json() or {}
            if r.status_code != 200 or j.get("error"):
                raise RuntimeError(j.get("error") or f"код {r.status_code}")
            push_notice("phone", tid, "📱 Пакет документов готов (заказан с телефона)",
                        f"{name}. Лотов: {len(lots)}. " + (f"Цена: {want_total:,.0f} сом (как вписали на телефоне)".replace(",", " ")
                                                             if want_total > 0 else "Цены поставлены плановые — проверьте и исправьте перед подачей.")
                        + (f" Указание: {txt}" if txt else ""))
            notify(f"📱 Пакет документов готов: {name}")
        except Exception as e:
            errlog.exc()
            push_notice("phone", tid, "📱 С телефона: подготовить документы — не получилось",
                        f"{name}: {e}. Откройте тендер на компьютере и нажмите «Подготовить документы»." + (f" Указание: {txt}" if txt else ""))
            notify(f"📱 Не удалось подготовить документы: {name} — {e}")
        finally:
            state["detail_log"] = ""


@app.post("/api/phone/sync")
def phone_sync():
    """Указания, сделанные на телефоне без компьютера: выполняем по порядку, каждое — один раз."""
    acts = (request.json or {}).get("actions") or []
    done_store = load(F_PHONE_SYNC, {"done": []})
    seen = set(done_store.get("done", []))
    c = app.test_client()
    done, results = [], []
    for a in acts[:200]:
        aid, typ = str(a.get("id", "")), a.get("type")
        if not aid or aid in seen:
            done.append(aid)
            continue
        msg = ""
        try:
            if typ in ("fav_add", "fav_del"):
                fav = load(F_FAV, {})
                tid = a.get("tid", "")
                if typ == "fav_add" and tid not in fav:
                    if not next((x for x in load(F_CACHE, []) if x["id"] == tid), None) and a.get("t"):
                        fav[tid] = {**{k: v for k, v in (a.get("t") or {}).items() if k in _SLIM}, "id": tid,
                                    "added": time.strftime("%d.%m.%Y %H:%M"), "note": a.get("note", "")}
                        save(F_FAV, fav)
                    else:
                        c.post(f"/api/fav/{tid}", json={"note": a.get("note", "")})
                    msg = "добавлено в избранное"
                elif typ == "fav_del" and tid in fav:
                    fav.pop(tid)
                    save(F_FAV, fav)
                    msg = "убрано из избранного"
            elif typ == "search":
                q = (a.get("q") or "").strip()
                if q:
                    save(F_PSEARCH, {"q": q, "asked": time.strftime("%d.%m.%Y %H:%M"), "done": "", "ids": []})
                    if state["running"]:
                        state["_queued"] = (q, "query")
                        msg = f"поиск «{q}»: компьютер сейчас занят другим поиском — начнёт сразу после него"
                    else:
                        state.update(running=True, query=q, log=f"📱 Поиск с телефона: «{q}»…")
                        st = dict(DEFAULT_SETTINGS)
                        st.update(load(F_SETTINGS, {}))
                        threading.Thread(target=run_search, args=(st, q, "query"), daemon=True).start()
                        msg = f"поиск «{q}» запущен на компьютере — результат придёт сюда, во вкладку «Указания»"
                    notify(f"📱 С телефона: поиск «{q}»")
            elif typ == "site":
                sid = a.get("sid", "")
                if any(x.get("id") == sid for x in load(F_SITES, [])):
                    c.post("/api/sites", json={"id": sid, "search": bool(a.get("on"))})
                    msg = f"сайт «{a.get('name') or sid}»: " + ("ищем" if a.get("on") else "не ищем")
                else:
                    msg = "сайт не найден на компьютере"
            elif typ == "opening":
                tid = a.get("tid", "")
                t = _find_tender(tid) or ({**(a.get("t") or {}), "id": tid} if a.get("t") else None)
                if t:
                    track_add(tid, t)
                    if tid not in _rcheck["busy"]:
                        _rcheck["busy"].add(tid)
                        threading.Thread(target=check_results, args=(tid, True, True), daemon=True).start()
                    msg = f"проверяю вскрытие: {t.get('name', '')[:60]} — результат придёт на телефон при следующей связи"
                else:
                    msg = "тендер не найден на компьютере"
            elif typ == "guar":
                c.post(f"/api/history/{a.get('tid', '')}/guar", json={"kind": a.get("kind", "gokz"), "returned": bool(a.get("returned"))})
                msg = "отметка ГОКЗ/ГОИД сохранена"
            elif typ in ("note", "prepare"):
                txt = (a.get("text") or "").strip()[:1000]
                if typ == "prepare":
                    t = a.get("t") or {}
                    fav = load(F_FAV, {})
                    if a.get("tid") and a["tid"] not in fav:
                        c.post(f"/api/fav/{a['tid']}", json={"note": "📱 подготовить документы"})
                    threading.Thread(target=_phone_prepare, args=(a, txt), daemon=True).start()
                    msg = "компьютер готовит пакет документов — он появится во вкладке «Пакеты»"
                elif txt:
                    push_notice("phone", a.get("tid", ""), "📱 Указание с телефона", txt)
                msg = msg or "передано на компьютер"
        except Exception as e:
            msg = f"не получилось: {e}"
        done.append(aid)
        seen.add(aid)
        results.append({"id": aid, "msg": msg, "at": a.get("at", "")})
    done_store["done"] = list(seen)[-2000:]
    save(F_PHONE_SYNC, done_store)
    if results:
        state["log"] = f"С телефона получено указаний: {len(results)}"
    return jsonify(ok=True, done=done, results=results)


@app.get("/api/notify")
def notify_list():
    since = int(request.args.get("since") or 0)
    allx = load(F_NOTIFY, [])
    return jsonify(items=[n for n in allx if n["id"] > since][-20:], last=allx[-1]["id"] if allx else 0)


@app.post("/api/notify/read")
def notify_read():
    b = request.json or {}
    items = load(F_NOTIFY, [])
    for n in items:
        if b.get("all") or n["id"] in (b.get("ids") or []):
            n["read"] = True
    save(F_NOTIFY, items)
    return jsonify(ok=True)


# ---------- Telegram (необязательно: уведомления где угодно, не только в домашнем Wi-Fi)
def telegram_send(text):
    s = load(F_SETTINGS, {})
    tok, chat = (s.get("tg_token") or "").strip(), str(s.get("tg_chat") or "").strip()
    if not tok or not chat:
        return False
    try:
        return requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                             json={"chat_id": chat, "text": text}, timeout=20).ok
    except Exception:
        return False


@app.post("/api/telegram")
def telegram_setup():
    b = request.json or {}
    s = load(F_SETTINGS, {})
    if b.get("off"):
        s["tg_token"], s["tg_chat"] = "", ""
        save(F_SETTINGS, s)
        return jsonify(ok=True, connected=False)
    if b.get("token"):
        s["tg_token"], s["tg_chat"] = b["token"].strip(), ""
    tok = s.get("tg_token", "")
    if not tok:
        return jsonify(error="Вставьте токен бота")
    save(F_SETTINGS, s)
    try:
        r = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=20).json()
    except Exception as e:
        return jsonify(error=f"Нет связи с Telegram: {e}")
    if not r.get("ok"):
        return jsonify(error="Токен неверный — скопируйте его из @BotFather ещё раз")
    chats = [u["message"]["chat"]["id"] for u in r.get("result", []) if u.get("message", {}).get("chat")]
    if not chats:
        return jsonify(error="Токен принят. Теперь откройте своего бота в Telegram, нажмите «Старт» и снова нажмите «Подключить»")
    s["tg_chat"] = chats[-1]
    save(F_SETTINGS, s)
    ok = telegram_send("✅ TenderBot подключён. Сюда будут приходить сообщения о вскрытии и победах в тендерах.")
    return jsonify(ok=ok, connected=True)


# ---------- работа в фоне и автозапуск вместе с Windows
def _startup_link():
    return os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "TenderBot (проверка итогов).lnk")


@app.post("/api/autostart")
def autostart():
    b = request.json or {}
    if not sys.platform.startswith("win"):
        return jsonify(error="Только для Windows")
    link = _startup_link()
    if not b.get("on"):
        if os.path.exists(link):
            os.remove(link)
        return jsonify(ok=True, on=False)
    script = os.path.abspath(__file__)
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TB_LNK);$s.TargetPath=$env:TB_EXE;"
          "$s.Arguments='\"'+$env:TB_SCR+'\" --background';$s.WorkingDirectory=$env:TB_WD;$s.WindowStyle=7;$s.Save()")
    env = dict(os.environ, TB_LNK=link, TB_EXE=sys.executable, TB_SCR=script, TB_WD=os.path.dirname(script))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], env=env,
                       capture_output=True, timeout=60, creationflags=0x08000000)
    return jsonify(ok=os.path.exists(link), on=os.path.exists(link), err=(r.stderr or b"").decode("cp866", "ignore")[:300])


@app.get("/api/autostart")
def autostart_get():
    return jsonify(on=sys.platform.startswith("win") and os.path.exists(_startup_link()),
                   windows=sys.platform.startswith("win"), awake=load(F_SETTINGS, {}).get("keep_awake", True))


def _awake_apply():
    """Пока программа работает — Windows не уходит в сон (экран гаснуть может), чтобы телефон всегда был на связи."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        on = load(F_SETTINGS, {}).get("keep_awake", True)
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_AWAYMODE = 0x80000000, 0x00000001, 0x00000040
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_AWAYMODE if on else 0))
    except Exception:
        pass


def _awake_loop():
    while True:
        _awake_apply()
        time.sleep(60)


@app.post("/api/keep_awake")
def keep_awake():
    st = load(F_SETTINGS, {})
    st["keep_awake"] = bool((request.json or {}).get("on"))
    save(F_SETTINGS, st)
    _awake_apply()
    return jsonify(ok=True, on=st["keep_awake"])




# ---------------------------------------------------------------- обратная связь и обновления
F_MYFB = os.path.join(DATA, "my_feedback.json")
_upd = {"t": 0, "data": None}


def _act_url():
    return (load(F_SETTINGS, {}).get("activation_url") or DEFAULT_SETTINGS.get("activation_url") or "").strip().rstrip("/")


_SCRUB = [(re.compile(r"(?i)(password|пароль|token|токен|cookie|secret|ключ)\s*[=:]\s*\S+"), r"\1=***"),
          (re.compile(r"[A-Za-z0-9+/_\-]{40,}={0,2}"), "***"),
          (re.compile(r"\b\d{12,16}\b"), "***")]  # длинные номера (счета, ИНН) не отправляем
errlog.init(DATA, _SCRUB + [(re.compile(r"\+?996[\s\-]?\d{3}[\s\-]?\d{3}[\s\-]?\d{3}"), "***")])


@app.get("/api/errors")
def errors_list():
    rep = state.get("report") or {}
    sites = [{"name": r.get("name") or k, "ok": not r.get("error"), "new": r.get("new", 0),
              "note": (errlog.humanize(str(r["error"]), "sites")[0] if r.get("error") else f"получено {r.get('new', 0)}")}
             for k, r in rep.items()]
    return jsonify(items=errlog.items(), cats=errlog.CATS, sites=sites, last_run=state.get("last_run") or "")


@app.post("/api/errors/clear")
def errors_clear():
    errlog.clear()
    return jsonify(ok=True)


# ------------------------------------------------------------------ MCP: Claude пользуется программой
def _mcp_cmd():
    py = sys.executable
    if os.path.basename(py).lower() == "pythonw.exe":
        py = os.path.join(os.path.dirname(py), "python.exe")
    return py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_server.py")


def _claude_cfg_paths():
    """Где Claude Desktop хранит настройки: обычная установка и установка из Microsoft Store (MSIX)."""
    out = []
    ad, la = os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", "")
    pk = os.path.join(la, "Packages")
    if la and os.path.isdir(pk):
        for d in os.listdir(pk):
            if d.lower().startswith("claude_"):
                out.append(os.path.join(pk, d, "LocalCache", "Roaming", "Claude", "claude_desktop_config.json"))
    if ad and (os.path.isdir(os.path.join(ad, "Claude")) or not out):
        out.append(os.path.join(ad, "Claude", "claude_desktop_config.json"))
    return out


@app.get("/api/mcp")
def mcp_info():
    py, srv = _mcp_cmd()
    entry = {"command": py, "args": ["-I", srv]}
    done = []
    for f in _claude_cfg_paths():
        try:
            if (json.load(open(f, encoding="utf-8")).get("mcpServers") or {}).get("tenderbot"):
                done.append(f)
        except Exception:
            pass
    return jsonify(entry=entry, json=json.dumps({"mcpServers": {"tenderbot": entry}}, ensure_ascii=False, indent=2),
                   code=f'claude mcp add tenderbot --scope user -- "{py}" -I "{srv}"', installed=done)


@app.post("/api/mcp/install")
def mcp_install():
    """Добавить TenderBot в настройки Claude Desktop (остальные настройки не трогаем, старый файл — в .bak)."""
    if PH[0] is not None and PH[0].is_remote(request):
        return jsonify(error="Только на компьютере"), 403
    py, srv = _mcp_cmd()
    entry = {"command": py, "args": ["-I", srv]}
    written, errs = [], []
    for f in _claude_cfg_paths():
        try:
            cfg = {}
            if os.path.exists(f):
                raw = open(f, encoding="utf-8").read()
                cfg = json.loads(raw) if raw.strip() else {}
                shutil.copy2(f, f + ".bak")
            cfg.setdefault("mcpServers", {})["tenderbot"] = entry
            os.makedirs(os.path.dirname(f), exist_ok=True)
            tmp = f + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, f)
            written.append(f)
        except Exception as e:
            errs.append(f"{f}: {e}")
    if not written:
        return jsonify(error="Не получилось записать настройки Claude: " + "; ".join(errs)), 500
    return jsonify(ok=True, files=written, errors=errs)


@app.get("/api/errors/file")
def errors_file():
    """Журнал ошибок текстовым файлом (UTF-8 с BOM — Блокнот откроет кириллицу)."""
    from urllib.parse import quote as _qq
    name = time.strftime("TenderBot_журнал_%Y-%m-%d_%H-%M.txt")
    body = "\ufeff" + f"Версия TenderBot: {VERSION}\n\n" + errlog.as_text()
    r = make_response(body.encode("utf-8"))
    r.headers["Content-Type"] = "text/plain; charset=utf-8"
    r.headers["Content-Disposition"] = "attachment; filename=TenderBot_errors.txt; filename*=UTF-8''" + _qq(name)
    return r


@app.get("/api/errors/text")
def errors_text():
    return jsonify(text=f"Версия TenderBot: {VERSION}\n\n" + errlog.as_text())


def _diag_text():
    import platform
    lic = lic_state()
    lines = [f"Версия TenderBot: {VERSION}", f"Windows: {platform.platform()}", f"Python: {platform.python_version()}",
             f"Лицензия: {lic.get('state')}", f"Сайтов добавлено: {len(load(F_SITES, []))}",
             f"Шаблонов: {len([f for f in os.listdir(TEMPLATES) if not f.startswith(('~$', '.'))]) if os.path.isdir(TEMPLATES) else 0}",
             f"Последний поиск: {state.get('last_run') or '—'}", f"Ошибка поиска: {state.get('error') or '—'}", "",
             "--- последние строки журнала ---"]
    try:
        with open(os.path.join(DATA, "tenderbot.log"), encoding="utf-8", errors="ignore") as f:
            tail = f.readlines()[-80:]
        tail = [l for l in tail if '"GET /api/' not in l and '"POST /api/' not in l and '"GET /' not in l]
        lines += [l.rstrip() for l in tail[-60:]]
    except Exception:
        lines.append("(журнал пуст)")
    lines += ["", "--- журнал ошибок ---", errlog.as_text(20)]
    text = "\n".join(lines)
    for rx, rep in _SCRUB:
        text = rx.sub(rep, text)
    return text


@app.get("/api/feedback/diag")
def fb_diag():
    return jsonify(text=_diag_text())


@app.post("/api/feedback")
def fb_send():
    b = request.json or {}
    url = _act_url()
    if not url:
        return jsonify(ok=False, error="Не задан адрес сервера поддержки (раздел «Лицензия» → «Настройка»)."), 400
    prof = load(F_PROFILE, {})
    payload = {"kind": b.get("kind", "bug"), "text": (b.get("text") or "").strip(), "contact": (b.get("contact") or "").strip(),
               "version": VERSION, "mid": LIC.mid,
               "client": f'{prof.get("legal_form", "")} {prof.get("company_name", "")}'.strip(),
               "diag": _diag_text() if b.get("diag") else ""}
    if len(payload["text"]) < 5:
        return jsonify(ok=False, error="Опишите проблему подробнее"), 400
    try:
        r = requests.post(url + "/api/feedback", json=payload, timeout=30)
        j = r.json()
    except Exception as e:
        return jsonify(ok=False, error=f"Нет связи с сервером поддержки: {e}"), 502
    if not j.get("ok"):
        return jsonify(ok=False, error=j.get("error", "Не удалось отправить")), 400
    mine = load(F_MYFB, [])
    mine.append({"id": j["id"], "time": time.strftime("%d.%m.%Y %H:%M"), "kind": payload["kind"],
                 "text": payload["text"][:500], "status": "new"})
    save(F_MYFB, mine[-100:])
    return jsonify(ok=True, id=j["id"])


@app.get("/api/feedback/mine")
def fb_mine():
    mine = load(F_MYFB, [])
    url = _act_url()
    open_ids = [m["id"] for m in mine if m.get("status") != "done"]
    if url and open_ids:
        try:
            st = requests.get(url + "/api/feedback/status", params={"ids": ",".join(open_ids)}, timeout=15).json()["items"]
            for m in mine:
                if m["id"] in st:
                    m["status"] = st[m["id"]]["status"]
                    m["reply"] = st[m["id"]].get("reply", "")
            save(F_MYFB, mine)
        except Exception:
            pass
    return jsonify(items=list(reversed(mine)))


# ---------------------------------------------------------------- обновления через GitHub (с 1.27.9)
# Код проекта в закрытом репозитории; готовые установщики публикуются в ОТКРЫТОМ репозитории только с релизами
# (без кода): gelen777/TenderBot-releases. В каждом релизе: TenderBot_Setup_<версия>.exe, TenderBot_<версия>.apk
# и SHA256SUMS.txt. Программа скачивает файл только с github.com и ставит его только при совпадении SHA-256.
UPDATE_REPO = "gelen777/TenderBot-releases"
_GH_HOSTS = ("github.com", "raw.githubusercontent.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
             "cdn.jsdelivr.net")   # зеркало того же репозитория; файл всё равно сверяется с SHA-256


def _upd_repo():
    r = (load(F_SETTINGS, {}).get("update_repo") or UPDATE_REPO).strip().strip("/")
    return r if re.fullmatch(r"[\w.-]+/[\w.-]+", r) else UPDATE_REPO


def _gh_manifest():
    """Основной способ (с 1.28.5): в открытом репозитории лежит latest.json и файлы в папке files/ —
    {version, notes, exe:{name,sha256,size}, apk:{name,sha256,size}}. Контрольные суммы — в самом latest.json."""
    repo = _upd_repo()
    r = None
    for raw in (f"https://raw.githubusercontent.com/{repo}/main/", f"https://cdn.jsdelivr.net/gh/{repo}@main/"):
        try:
            r = requests.get(raw + "latest.json", timeout=20, params={"t": int(time.time() // 300)},
                             headers={"User-Agent": "TenderBot/" + VERSION, "Cache-Control": "no-cache"})
            if r.status_code == 200:
                break
        except requests.RequestException:
            if raw.startswith("https://cdn."):
                raise
    if r.status_code == 404:
        return None
    r.raise_for_status()
    j = r.json()
    ver = ".".join(str(x) for x in _ver_tuple(j.get("version", "")))
    if not ver:
        return None
    f = lambda k: (j.get(k) and re.fullmatch(r"[0-9a-fA-F]{64}", j[k].get("sha256", "")) and
                   {"name": j[k]["name"], "url": raw + "files/" + requests.utils.quote(j[k]["name"]),
                    "size": j[k].get("size", 0), "sha256": j[k]["sha256"].lower()}) or None
    return {"version": ver, "notes": (j.get("notes") or "").strip(), "page": f"https://github.com/{repo}",
            "exe": f("exe"), "apk": f("apk"), "sums": None}


def _gh_latest():
    """Последняя версия на GitHub: latest.json в репозитории, иначе — раздел Releases."""
    try:
        m = _gh_manifest()
        if m:
            return m
    except Exception:
        pass
    r = requests.get(f"https://api.github.com/repos/{_upd_repo()}/releases/latest", timeout=20,
                     headers={"Accept": "application/vnd.github+json", "User-Agent": "TenderBot/" + VERSION})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    j = r.json()
    ver = ".".join(str(x) for x in _ver_tuple(j.get("tag_name") or j.get("name") or ""))
    if not ver:
        return None
    a = {x["name"]: x for x in j.get("assets") or []}
    pick = lambda rx: next((v for k, v in a.items() if re.fullmatch(rx, k, re.I)), None)
    exe, apk, sums = pick(r"TenderBot_Setup.*\.exe"), pick(r"TenderBot_\d.*\.apk"), pick(r"SHA256SUMS(\.txt)?")
    return {"version": ver, "notes": (j.get("body") or "").strip(), "page": j.get("html_url", ""),
            "exe": exe and {"name": exe["name"], "url": exe["browser_download_url"], "size": exe.get("size", 0)},
            "apk": apk and {"name": apk["name"], "url": apk["browser_download_url"], "size": apk.get("size", 0)},
            "sums": sums and sums["browser_download_url"]}


def _gh_get(url, timeout=300):
    from urllib.parse import urlparse
    if urlparse(url).scheme != "https" or not any(urlparse(url).hostname == h or (urlparse(url).hostname or "").endswith("." + h) for h in _GH_HOSTS):
        raise RuntimeError("адрес обновления не с GitHub")
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "TenderBot/" + VERSION}, allow_redirects=True)
    from urllib.parse import urlparse as up
    if not any((up(r.url).hostname or "") == h or (up(r.url).hostname or "").endswith("." + h) for h in _GH_HOSTS):
        raise RuntimeError("GitHub перенаправил на чужой адрес")
    r.raise_for_status()
    return r.content


def _gh_fetch_verified(rel, kind, folder):
    """Скачивает exe/apk из релиза, сверяет SHA-256 с SHA256SUMS.txt; без совпадения файл не сохраняется."""
    import hashlib
    asset = rel.get(kind)
    if not asset:
        raise RuntimeError("в релизе нет файла " + kind)
    if asset.get("sha256"):
        data = _gh_get(asset["url"])
        if hashlib.sha256(data).hexdigest() != asset["sha256"]:
            raise RuntimeError("файл с GitHub не совпал с контрольной суммой — не устанавливаю")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, asset["name"])
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)
        return path
    if not rel.get("sums"):
        raise RuntimeError("в релизе нет SHA256SUMS.txt — без проверки ставить нельзя")
    sums = {}
    for line in _gh_get(rel["sums"], 30).decode("utf-8", "replace").splitlines():
        m = re.match(r"([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
        if m:
            sums[m.group(2).strip()] = m.group(1).lower()
    want = sums.get(asset["name"])
    if not want:
        raise RuntimeError("в SHA256SUMS.txt нет строки для " + asset["name"])
    data = _gh_get(asset["url"])
    if hashlib.sha256(data).hexdigest() != want:
        raise RuntimeError("файл с GitHub не совпал с контрольной суммой — не устанавливаю")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, asset["name"])
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    return path


def check_update(force=False):
    if not force and time.time() - _upd["t"] < 6 * 3600:
        return _upd["data"]
    _upd["t"] = time.time()
    data = None
    try:
        rel = _gh_latest()
        if rel and _ver_tuple(rel["version"]) > _ver_tuple(VERSION):
            data = {"newer": True, "source": "github", "version": rel["version"], "notes": rel["notes"],
                    "url": rel["page"], "size": (rel.get("exe") or {}).get("size", 0), "can_install": bool(rel.get("exe") and (rel.get("sums") or rel["exe"].get("sha256")))}
        _upd["gh"] = rel
        _upd["err"] = ""
    except Exception as e:
        _upd["err"] = f"GitHub не ответил: {e}"
    url = _act_url()
    if not data and url:   # запасной путь — свой сервер обновлений (если настроен)
        try:
            j = requests.get(url + "/api/update", params={"v": VERSION}, timeout=20).json()
            data = j if j.get("newer") else None
        except Exception:
            pass
    _upd["data"] = data
    _phone_apk_from_github()
    return data


def _phone_apk_from_github():
    """Есть на GitHub приложение новее, чем лежит на компьютере, — скачиваем его в «Загрузки» (с проверкой SHA-256),
    тогда телефон при связи предложит «Обновить» (см. _apk_pick)."""
    rel = _upd.get("gh")
    try:
        if not rel or not rel.get("apk"):
            return
        have = _apk_pick()
        if have and have[0] >= _ver_tuple(rel["version"]):
            return
        dl = os.path.join(os.path.expanduser("~"), "Downloads")
        p = _gh_fetch_verified(rel, "apk", dl)
        want = os.path.join(dl, f"TenderBot_{rel['version']}.apk")
        if p != want:
            os.replace(p, want)
        log(f"📱 С GitHub скачано приложение для телефона {rel['version']}")
    except Exception as e:
        _upd["apk_err"] = str(e)


_inst = {"state": "", "msg": ""}


@app.post("/api/update/install")
def update_install():
    """Кнопка «Скачать и установить»: качает установщик с GitHub, сверяет SHA-256 и открывает его.
    Установку подтверждает пользователь (Windows / мастер установки); программа закроется сама."""
    if _inst["state"] in ("work", "run"):
        return jsonify(ok=True, state=_inst["state"], msg=_inst.get("msg", ""))
    try:
        check_update(force=True)   # свежий список версий: кнопку могли нажать сразу после выхода новой версии
    except Exception:
        pass
    rel = _upd.get("gh")
    if not rel or _ver_tuple(rel["version"]) <= _ver_tuple(VERSION):
        return jsonify(ok=False, error="Новой версии на GitHub нет — у вас последняя " + VERSION), 400

    def work():
        _inst.update(state="work", msg=f"Скачиваю версию {rel['version']} с GitHub…", version=rel["version"])
        try:
            p = _gh_fetch_verified(rel, "exe", os.path.join(DATA, "updates"))
            if sys.platform.startswith("win"):
                # тихая установка (/S): без окон и кнопок «Далее»; установщик закроет программу, заменит код и запустит её снова.
                # Запуск через «start»: установщик не считается дочерним процессом программы, и закрытие программы его не прервёт.
                _inst.update(state="run", msg=f"Проверено ✓ Устанавливаю {rel['version']} — программа закроется и через минуту откроется уже новой версией.")
                subprocess.Popen(f'cmd /c start "" "{p}" /S', shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                 close_fds=True)
            else:
                _inst.update(state="done", msg="Файл скачан и проверен: " + p)
        except Exception as e:
            _inst.update(state="error", msg=f"Не получилось: {e}")
    threading.Thread(target=work, daemon=True).start()
    return jsonify(ok=True, state="work")


@app.get("/api/update/install")
def update_install_status():
    return jsonify(**_inst)


@app.get("/api/update")
def api_update():
    return jsonify(update=check_update(force=request.args.get("force") == "1"), version=VERSION,
                   repo=_upd_repo(), error=_upd.get("err", ""))


def update_loop():
    time.sleep(30)
    while True:
        try:
            check_update()
        except Exception:
            pass
        time.sleep(3600)




# ---------------------------------------------------------------- подписка: оплата картой
_pay = {"order": None}


def _cur_exp():
    try:
        return licensing.payload_exp(open(LIC.f_lic, encoding="utf-8").read()) if os.path.exists(LIC.f_lic) else -1
    except Exception:
        return -1


def _take_license(text):
    """Ставит лицензию с сервера, если она новее текущей."""
    if not text:
        return False
    if licensing.payload_exp(text) <= _cur_exp() and LIC.status()["state"] == "licensed":
        return False
    return bool(LIC.install(text).get("ok"))


def sync_license():
    url = _act_url()
    if not url:
        return None
    try:
        j = requests.get(url + "/api/license/fetch", params={"mid": LIC.mid}, timeout=20).json()
        if j.get("license"):
            _take_license(j["license"])
        return j
    except Exception:
        return None


def license_loop():
    time.sleep(8)
    while True:
        sync_license()
        time.sleep(6 * 3600)


@app.get("/api/sub/plans")
def sub_plans():
    url = _act_url()
    if not url:
        return jsonify(ok=False, error="Оплата ещё не настроена (нет адреса сервера).")
    try:
        return jsonify(requests.get(url + "/api/plans", timeout=20).json())
    except Exception as e:
        return jsonify(ok=False, error=f"Нет связи с сервером оплаты: {e}")


@app.post("/api/sub/pay")
def sub_pay():
    b = request.json or {}
    url = _act_url()
    if not url:
        return jsonify(ok=False, error="Оплата ещё не настроена (нет адреса сервера).")
    prof = load(F_PROFILE, {})
    try:
        j = requests.post(url + "/api/pay/create", timeout=40, json={
            "mid": LIC.mid, "plan": b.get("plan", ""), "email": b.get("email") or prof.get("email", ""),
            "phone": b.get("phone") or prof.get("phone", ""),
            "client": f'{prof.get("legal_form", "")} {prof.get("company_name", "")}'.strip()}).json()
    except Exception as e:
        return jsonify(ok=False, error=f"Нет связи с сервером оплаты: {e}")
    if j.get("ok"):
        _pay["order"] = j["order"]
        if not (PH[0] and PH[0].is_remote(request)):  # на компьютере — открыть страницу оплаты в браузере
            try:
                webbrowser.open(j["url"])
                j["opened"] = True
            except Exception:
                pass
    return jsonify(j)


@app.get("/api/sub/status")
def sub_status():
    oid = request.args.get("order") or _pay["order"]
    url = _act_url()
    if not (oid and url):
        return jsonify(ok=False, status="none")
    try:
        j = requests.get(url + "/api/pay/status", params={"order": oid, "mid": LIC.mid}, timeout=20).json()
    except Exception:
        return jsonify(ok=False, status="offline")
    if j.get("status") == "paid":
        _take_license(j.get("license"))
        _pay["order"] = None
    return jsonify(ok=True, status=j.get("status"), lic=lic_state())


@app.post("/api/sub/sync")
def sub_sync():
    j = sync_license()
    return jsonify(ok=j is not None, lic=lic_state())




# ---------------------------------------------------------------- реквизиты заказчиков: поиск по названию/ИНН
_oq = {}


@app.post("/api/orgreq")
def orgreq_start():
    import orgreq
    b = request.json or {}
    q = (b.get("query") or "").strip()
    if len(q) < 3:
        return jsonify(ok=False, error="Введите название организации или ИНН"), 400
    site = b.get("site") or "gov"
    jid = secrets.token_hex(4)
    _oq[jid] = {"busy": True, "log": "Запускаю браузер…", "result": None}
    st_ = dict(DEFAULT_SETTINGS)
    st_.update(load(F_SETTINGS, {}))

    def run():
        try:
            res = orgreq.find_by_name(q, site, save_dir=os.path.join(DATA, "letters"), debug_dir=os.path.join(DATA, "debug"),
                                      progress=lambda m: _oq[jid].update(log=m), headless=not st_.get("show_browser"))
            name = ((res.get("card") or {}).get("name") or q)
            rem = load(F_ORGBANK, {}).get(name, {}) or load(F_ORGBANK, {}).get(q, {})
            if rem and not (res.get("card") or {}).get("found"):
                res["remembered"] = rem
            _oq[jid].update(result=res)
        except Exception as e:  # noqa: BLE001
            errlog.exc()
            _oq[jid].update(result={"error": f"Не удалось открыть сайт: {e}"})
        finally:
            _oq[jid]["busy"] = False
    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True, job=jid)


@app.get("/api/orgreq/<jid>")
def orgreq_get(jid):
    j = _oq.get(jid)
    if not j:
        return jsonify(error="нет такой задачи"), 404
    return jsonify(j)


@app.post("/api/orgreq/save")
def orgreq_save():
    b = request.json or {}
    org = (b.get("org") or "").strip()
    if not org:
        return jsonify(ok=False, error="Нет названия организации"), 400
    ob = load(F_ORGBANK, {})
    ob[org] = {k: (b.get(k) or "").strip() for k in ("account", "bank", "bik")}
    save(F_ORGBANK, ob)
    buy = load(F_ORGBUYER, {})
    cur = buy.get(org, {})
    for src, dst in (("inn", "buyer_inn"), ("address", "buyer_address"), ("head", "buyer_fio"), ("phone", "buyer_phone")):
        if (b.get(src) or "").strip():
            cur[dst] = b[src].strip()
    cur.update({"buyer_account": ob[org]["account"], "buyer_bik": ob[org]["bik"], "buyer_bank": ob[org]["bank"]})
    buy[org] = cur
    save(F_ORGBUYER, buy)
    return jsonify(ok=True)


@app.get("/api/orgreq/saved")
def orgreq_saved():
    ob, buy = load(F_ORGBANK, {}), load(F_ORGBUYER, {})
    out = []
    for org in sorted(set(ob) | set(buy)):
        a, c = ob.get(org, {}), buy.get(org, {})
        if not any((a.get("account"), a.get("bik"), c.get("buyer_inn"))):
            continue
        out.append({"org": org, "account": a.get("account") or c.get("buyer_account", ""), "bik": a.get("bik") or c.get("buyer_bik", ""),
                    "bank": a.get("bank") or c.get("buyer_bank", ""), "inn": c.get("buyer_inn", ""), "address": c.get("buyer_address", ""),
                    "head": c.get("buyer_fio", ""), "phone": c.get("buyer_phone", "")})
    return jsonify(items=out)


@app.post("/api/orgreq/delete")
def orgreq_delete():
    org = (request.json or {}).get("org", "")
    for f in (F_ORGBANK, F_ORGBUYER):
        d = load(f, {})
        if d.pop(org, None) is not None:
            save(f, d)
    return jsonify(ok=True)




# ---------------------------------------------------------------- резервная копия всех данных
BACKUP_DIR = os.path.join(ROOT, "Резервные_копии")
_bk_pending = {}


def _bk_ctx():
    return {"data": DATA, "load": load, "save": save, "decrypt_pwd": vault.decrypt, "encrypt_pwd": vault.encrypt,
            "folders": {"templates": TEMPLATES, "templates_after": TEMPLATES_AFTER, "company": COMPANY_FILES}}


@app.get("/api/backup/info")
def bk_info():
    import backup
    return jsonify(docs_mb=backup.folder_size_mb(COMPANY_FILES), folder=BACKUP_DIR)


@app.post("/api/backup/export")
def bk_export():
    import backup
    b = request.json or {}
    pwd = b.get("password") or ""
    if len(pwd) < 6:
        return jsonify(ok=False, error="Пароль для файла — минимум 6 символов"), 400
    try:
        blob = backup.export(_bk_ctx(), pwd, with_passwords=b.get("passwords", True), with_templates=b.get("templates", True),
                             with_docs=b.get("docs", False), version=VERSION)
    except ImportError:
        return jsonify(ok=False, error="Не хватает модуля шифрования — переустановите программу"), 500
    os.makedirs(BACKUP_DIR, exist_ok=True)
    name = time.strftime("TenderBot_%Y-%m-%d_%H-%M.tbbak")
    path = os.path.join(BACKUP_DIR, name)
    with open(path, "wb") as f:
        f.write(blob)
    if sys.platform.startswith("win") and not (PH[0] and PH[0].is_remote(request)):
        try:
            subprocess.Popen(["explorer", "/select,", path])
        except Exception:
            pass
    return jsonify(ok=True, name=name, path=path, size_mb=round(len(blob) / 1048576, 2), url=f"/api/backup/download/{name}")


@app.get("/api/backup/download/<name>")
def bk_download(name):
    if not re.fullmatch(r"TenderBot_[\d_-]+\.tbbak", name):
        return "Нет файла", 404
    return send_file(os.path.join(BACKUP_DIR, name), as_attachment=True, download_name=name)


@app.post("/api/backup/inspect")
def bk_inspect():
    import backup
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, error="Выберите файл .tbbak"), 400
    try:
        raw = backup.decrypt(f.read(), request.form.get("password", ""))
        info = backup.inspect(raw)
    except ImportError:
        return jsonify(ok=False, error="Не хватает модуля шифрования — переустановите программу"), 500
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e)), 400
    tok = secrets.token_hex(8)
    _bk_pending.clear()  # держим в памяти только последний проверенный файл
    _bk_pending[tok] = {"raw": raw, "t": time.time()}
    return jsonify(ok=True, token=tok, **{k: info.get(k) for k in ("created", "version", "computer", "parts", "site_passwords")})


@app.post("/api/backup/restore")
def bk_restore():
    import backup
    b = request.json or {}
    p = _bk_pending.pop(b.get("token", ""), None)
    if not p or time.time() - p["t"] > 1800:
        return jsonify(ok=False, error="Проверьте файл ещё раз"), 400
    parts = b.get("parts") or []
    if not parts:
        return jsonify(ok=False, error="Отметьте, что загрузить"), 400
    res = backup.restore(p["raw"], _bk_ctx(), parts, "replace" if b.get("mode") == "replace" else "merge")
    _catcount["key"] = None
    return jsonify(ok=True, **res)



# ---------------------------------------------------------------- ГОКЗ / ГОИД
_guar = {"lock": threading.Lock(), "queue": [], "now": "", "checked": 0}


def _guar_can_guess(t):
    k = t.get("kind") or scraper.detect_kind(t.get("url", ""))
    return k not in ("tenderskg", "generic") and "tenders.kg" not in t.get("url", "")


def guar_put(t, det):
    """Запомнить ГОКЗ/ГОИД по карточке объявления."""
    g = guarlib.parse(det, can_guess=_guar_can_guess(t))
    if not det.get("fields") and det.get("warning"):
        g["na"] = True               # сайт без карточек — смотреть в объявлении
    g["at"] = time.time()
    with _guar["lock"]:
        store = load(F_GUAR, {})
        store[t["id"]] = g
        if len(store) > 8000:   # старые проверки — убираем
            for k in sorted(store, key=lambda x: store[x].get("at", 0))[:len(store) - 6000]:
                store.pop(k)
        save(F_GUAR, store)
    return g


def _guar_get(store, t):
    g = store.get(t["id"])
    if g and not g.get("err"):
        return g
    return None


def attach_guar(items, store=None):
    store = load(F_GUAR, {}) if store is None else store
    for t in items:
        t["guar"] = _guar_get(store, t)
    return items


def guar_fetch(t):
    try:
        det = scraper.fetch_detail(t, session)
        return guar_put(t, det)
    except Exception as e:
        with _guar["lock"]:
            store = load(F_GUAR, {})
            store[t["id"]] = {"err": str(e)[:120], "at": time.time()}
            save(F_GUAR, store)
        return None


def guar_ensure(tenders, limit=40):
    """Для автопоиска: сразу проверить ГОКЗ у объявлений, где он ещё неизвестен."""
    store = load(F_GUAR, {})
    n = 0
    for t in tenders:
        if _guar_get(store, t) is None and n < limit:
            guar_fetch(t)
            n += 1
            time.sleep(0.5)
    return attach_guar(tenders)


def _is_open(t, now=None):
    now = now or datetime.now()
    dl = scraper.parse_date(t.get("deadline", ""))
    st = t.get("status") or ""
    return (not dl or dl >= now) and (not st or st == "Приём заявок")


def guar_loop():
    """Фоном читаем карточки открытых объявлений и запоминаем ГОКЗ/ГОИД (вежливо: по одному, с паузой)."""
    time.sleep(20)
    while True:
        try:
            if state["running"] or _auto["running"]:
                time.sleep(10)
                continue
            store = load(F_GUAR, {})
            now_ts, now = time.time(), datetime.now()
            cache = {t["id"]: t for t in load(F_CACHE, [])}

            def need(tid):
                g = store.get(tid)
                return g is None or (g.get("err") and now_ts - g.get("at", 0) > 6 * 3600)
            order = list(dict.fromkeys(_guar["queue"] + list(load(F_FAV, {}))
                                       + list(load(F_AUTO, {}).get("finds", {}))))
            rest = sorted((t for t in cache.values() if _is_open(t, now)),
                          key=lambda x: -((scraper.parse_date(x.get("published", "")) or datetime(2000, 1, 1)) - datetime(2000, 1, 1)).total_seconds())
            todo = [cache[i] for i in order if i in cache and need(i)] + [t for t in rest if need(t["id"]) and t["id"] not in order]
            todo = [t for t in todo if (t.get("kind") or "") != "generic"][:15]
            if not todo:
                time.sleep(30)
                continue
            for t in todo:
                if state["running"] or _auto["running"]:
                    break
                _guar["now"] = t["id"]
                guar_fetch(t)
                _guar["checked"] += 1
                if t["id"] in _guar["queue"]:
                    _guar["queue"].remove(t["id"])
                time.sleep(1.5)
            _guar["now"] = ""
        except Exception:
            errlog.exc()
            time.sleep(30)


@app.post("/api/guar/check")
def guar_check():
    """Проверить ГОКЗ: один — сразу (нажали «ГОКЗ ?»), много — вперёд очереди."""
    ids = (request.json or {}).get("ids") or []
    if len(ids) == 1:
        t = next((x for x in load(F_CACHE, []) if x["id"] == ids[0]), None) or load(F_FAV, {}).get(ids[0])
        if not t:
            return jsonify(error="Объявление не найдено"), 404
        g = guar_fetch(t)
        return jsonify(guar=g, error="" if g else "Карточка не открылась — попробуйте позже")
    q = [i for i in ids if i not in _guar["queue"]]
    _guar["queue"] = q[:300] + _guar["queue"]
    return jsonify(ok=True, queued=len(_guar["queue"]))


# ---------------------------------------------------------------- автопоиск
_auto = {"running": "", "log": "", "lock": threading.Lock(), "kick": set()}


def _merge_cache(items):
    with _cache_lock:
        cache = {t["id"]: t for t in load(F_CACHE, [])}
        gone = load(F_DELETED, {})
        items = [t for t in items if t["id"] not in gone]
        for t in items:
            old = cache.get(t["id"], {})
            fb = list(dict.fromkeys(old.get("found_by", []) + t.get("found_by", [])))
            cache[t["id"]] = {**old, **t, "found_by": fb}
        save(F_CACHE, list(cache.values()))
    _bg["list_t"] = time.time()
    _refresh_fav_from(items)
    return list(cache.values())


def _job_terms(job, user_cats):
    """Что спрашивать у поиска сайтов: слова задания + главные слова его категорий."""
    terms = []
    for phrase in (job.get("words") or "").split(","):
        terms += search.site_terms(phrase)
    for c in job.get("cats", []):
        if c.startswith("p:") and c[2:] in catlib.BY_ID:
            terms += [w.rstrip("=") for w in catlib.BY_ID[c[2:]]["kw"] if len(w.rstrip("=")) >= 4][:4]
        elif c == "mine":
            for uc in user_cats:
                if uc.get("active", True) is not False:
                    terms += uc.get("keywords", [])[:3]
        else:
            uc = next((x for x in user_cats if "u:" + x["name"] == c), None)
            if uc:
                terms += uc.get("keywords", [])[:5]
    return list(dict.fromkeys(t.strip() for t in terms if t and t.strip()))[:20]


def _job_hits(job, tenders, user_cats):
    """Объявления из базы, подходящие заданию: любая из категорий ИЛИ любое из слов + фильтры."""
    excl = [x for x in (job.get("exclude") or "").split(",") if x.strip()]
    base = scraper.filter_and_sort(tenders, [], excl, job.get("min") or 0, job.get("max") or 0, job.get("types") or [],
                                   True, "published", match_all=True)
    sites = set(job.get("sites") or [])
    phrases = [p.strip() for p in (job.get("words") or "").split(",") if p.strip()]
    by_word = set()
    for ph in phrases:
        by_word |= {t["id"] for t in scraper.filter_and_sort(base, [], [], 0, 0, [], False, "published", query=ph, match_all=True)}
    out = []
    for t in base:
        if sites and (t.get("source") or "gov") not in sites:
            continue
        st = t.get("status") or ""
        if st and st != "Приём заявок":
            continue
        if t["id"] in by_word or any(_in_cat(t, c, user_cats) for c in job.get("cats", [])):
            out.append(t)
    return out


def _auto_notify(job, fresh, initial):
    n = job.get("notify") or {}
    if not fresh:
        return
    tot = sum(t.get("amount") or 0 for t in fresh)
    if initial:
        title = f"🔎 Автопоиск «{job['name']}» запущен"
        text = f"Сразу нашлось подходящих тендеров: {len(fresh)}" + (f" на {_money(tot)} сом" if tot else "")
    elif len(fresh) == 1:
        t = fresh[0]
        title = f"🔎 Новый тендер: {job['name']}"
        text = f"{t.get('name', '')[:150]} — {_money(t.get('amount') or 0)} сом, до {t.get('deadline', '')} ({t.get('source_name') or 'Госзакупки КР'})"
    else:
        title = f"🔎 Автопоиск «{job['name']}»: новых тендеров {len(fresh)}"
        text = "; ".join(f"{t.get('name', '')[:60]} — {_money(t.get('amount') or 0)}" for t in fresh[:3])
        if len(fresh) > 3:
            text += f" и ещё {len(fresh) - 3}"
        if tot:
            text += f". Всего на {_money(tot)} сом"
    if n.get("phone", True):
        items = load(F_NOTIFY, [])
        nid = (items[-1]["id"] + 1) if items else 1
        items.append({"id": nid, "t": time.time(), "time": time.strftime("%d.%m.%Y %H:%M"), "kind": "auto",
                      "tid": fresh[0]["id"] if len(fresh) == 1 else "", "title": title, "text": text, "read": True})
        save(F_NOTIFY, items[-200:])
    if n.get("popup", True):
        notify(f"{title}. {text}")
    if n.get("telegram", True):
        threading.Thread(target=telegram_send, args=(f"{title}\n{text}",), daemon=True).start()


def run_auto_job(jid, manual=False):
    """Один проход задания: свежие объявления + поиск сайтов по словам → отбор → находки."""
    with _auto["lock"]:
        if state["running"] or _auto["running"]:
            return False
        _auto["running"] = jid
    st_set = False
    try:
        store = load(F_AUTO, {})
        job = next((j for j in store.get("jobs", []) if j["id"] == jid), None)
        if not job:
            return False
        settings = dict(DEFAULT_SETTINGS)
        settings.update(load(F_SETTINGS, {}))
        user_cats = settings.get("categories", [])
        srcs = search_sources()
        if job.get("sites"):
            srcs = [x for x in srcs if x["id"] in job["sites"]] or srcs
        err = ""
        items = []
        if not LIC.active():
            err = "Пробный период закончился — автопоиск остановлен. Оплатите подписку."
        elif not srcs:
            err = "Не выбрано ни одного сайта для поиска («Сайты и пароли» → «Искать тендеры»)."
        else:
            state.update(running=True, error="", warn="", log=f"Автопоиск «{job['name']}»…", report={})
            st_set = True
            try:
                scraper.STOP.clear()
                try:
                    auto_login_before_search()
                    srcs = search_sources() or srcs
                except Exception:
                    errlog.exc(source="Вход на сайты перед поиском", cat="sites", level="warn")
                items, report = scraper.fetch_all(
                    srcs, pages=3 if job.get("initial_done") else 6, keywords=_job_terms(job, user_cats),
                    progress=lambda m: (state.update(log=f"Автопоиск «{job['name']}»: {m}"), _auto.update(log=m)),
                    kw_pages=1, debug_dir=DEBUG, latest=True, headless=not settings.get("show_browser"))
                _save_learned(report, srcs)
                errs = [f'{r["name"]}: {r["error"]}' for r in report.values() if r.get("error")]
                if errs and not items:
                    err = "Сайты не ответили: " + "; ".join(errs)[:300]
            except Exception as e:
                errlog.exc()
                err = f"Ошибка поиска: {str(e).splitlines()[0][:200]}"
        tenders = _merge_cache(items) if items else load(F_CACHE, [])
        hits = _job_hits(job, tenders, user_cats)
        if job.get("guar") == "nogokz":   # только без ГОКЗ: неизвестные проверяем сразу
            _auto["log"] = "проверяю ГОКЗ в карточках…"
            guar_ensure(hits, limit=40)
            hits = [t for t in hits if ((t.get("guar") or {}).get("gokz") or {}).get("kind") == "decl"]
        store = load(F_AUTO, {})                         # перечитываем: пока искали, могли поменять
        job = next((j for j in store.get("jobs", []) if j["id"] == jid), None)
        if not job:
            return False
        initial = not job.get("initial_done")
        fresh = autos.add_finds(store, jid, hits)
        job.update(last_run=time.time(), runs=job.get("runs", 0) + 1, last_new=len(fresh), last_error=err,
                   found=sum(1 for f in store["finds"].values() if jid in f["jobs"]), initial_done=True)
        save(F_AUTO, store)
        _auto_notify(job, fresh, initial)
        if st_set:
            state.update(found=len(items), last_run=time.strftime("%d.%m.%Y %H:%M"),
                         log=f"Автопоиск «{job['name']}»: новых {len(fresh)}" + (f" — {err}" if err else ""))
        return True
    finally:
        if st_set:
            state["running"] = False
            _run_queued()
        _auto["running"] = ""


def _auto_migrate():
    """Старая настройка «Проверять сайт автоматически» → задание автопоиска."""
    s = load(F_SETTINGS, {})
    mins = int(s.get("auto_minutes") or 0)
    if mins <= 0:
        return
    store = load(F_AUTO, {})
    if not store.get("jobs") and s.get("categories"):
        try:
            j = autos.normalize({"name": "Мои категории", "cats": ["mine"], "interval": mins, "duration": "forever"})
            store["jobs"] = [j]
            save(F_AUTO, store)
        except ValueError:
            pass
    s["auto_minutes"] = 0
    save(F_SETTINGS, s)


def auto_loop():
    time.sleep(30)
    try:
        _auto_migrate()
    except Exception:
        errlog.exc()
    while True:
        try:
            store = load(F_AUTO, {})
            changed = False
            now = time.time()
            for j in store.get("jobs", []):
                if j.get("active") and autos.expired(j, now):
                    j["active"] = False
                    changed = True
                    found = sum(1 for f in store.get("finds", {}).values() if j["id"] in f["jobs"])
                    push_notice("auto_end", "", f"Автопоиск «{j['name']}» завершён",
                                f"Срок ({autos.DUR_RU.get(j['duration'], '')}) закончился. Всего найдено: {found}.")
            if changed:
                save(F_AUTO, store)
            kick = [k for k in list(_auto["kick"])]
            due = kick + [j["id"] for j in sorted(store.get("jobs", []), key=lambda x: x.get("last_run", 0))
                          if autos.due(j, now) and j["id"] not in kick]
            for jid in due:
                if state["running"] or _auto["running"]:
                    break
                _auto["kick"].discard(jid)
                run_auto_job(jid, manual=jid in kick)
            if not due and _bg_due():
                bg_list_refresh()
        except Exception:
            errlog.exc()
        time.sleep(15)


def _job_names():
    return {j["id"]: j["name"] for j in load(F_AUTO, {}).get("jobs", [])}


@app.get("/api/auto")
def auto_list():
    store = load(F_AUTO, {})
    finds = store.get("finds", {})
    jobs = []
    for j in store.get("jobs", []):
        d = autos.describe(j, _auto["running"])
        mine = [f for f in finds.values() if j["id"] in f["jobs"] and not f.get("hidden")]
        d["count"] = len(mine)
        d["new"] = sum(1 for f in mine if f.get("new"))
        d["sum"] = sum((f.get("t") or {}).get("amount") or 0 for f in mine)
        d["queued"] = j["id"] in _auto["kick"]
        jobs.append(d)
    return jsonify(jobs=jobs, running=_auto["running"], log=_auto["log"] if _auto["running"] else "",
                   sources=[{"id": x["id"], "name": x["name"]} for x in search_sources(False)],
                   intervals=list(autos.INTERVALS), busy=state["running"] and not _auto["running"])


@app.post("/api/auto/job")
def auto_save():
    b = request.json or {}
    store = load(F_AUTO, {})
    jobs = store.setdefault("jobs", [])
    old = next((j for j in jobs if j["id"] == b.get("id")), None) if b.get("id") else None
    try:
        j = autos.normalize(b, old)
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    if old:
        jobs[jobs.index(old)] = j
    else:
        if len(jobs) >= 30:
            return jsonify(error="Слишком много заданий (до 30). Удалите ненужные."), 400
        jobs.append(j)
        _auto["kick"].add(j["id"])                   # новое задание — сразу первый поиск
    save(F_AUTO, store)
    return jsonify(ok=True, job=autos.describe(j, _auto["running"]))


@app.post("/api/auto/job/<jid>/<act>")
def auto_act(jid, act):
    store = load(F_AUTO, {})
    j = next((x for x in store.get("jobs", []) if x["id"] == jid), None)
    if not j:
        return jsonify(error="Задание не найдено"), 404
    if act == "pause":
        j["active"] = False
    elif act == "resume":
        try:
            j.update(autos.normalize({**j, "active": True}, {**j, "active": False}))
        except ValueError as e:
            return jsonify(error=str(e)), 400
    elif act == "delete":
        store["jobs"] = [x for x in store["jobs"] if x["id"] != jid]
        if (request.json or {}).get("with_finds"):
            for tid in [k for k, f in store.get("finds", {}).items() if f["jobs"] == [jid]]:
                store["finds"].pop(tid)
        else:
            for f in store.get("finds", {}).values():
                if jid in f["jobs"] and len(f["jobs"]) > 1:
                    f["jobs"].remove(jid)
    else:
        return jsonify(error="?"), 400
    save(F_AUTO, store)
    return jsonify(ok=True)


@app.post("/api/auto/run/<jid>")
def auto_run_now(jid):
    if not any(j["id"] == jid for j in load(F_AUTO, {}).get("jobs", [])):
        return jsonify(error="Задание не найдено"), 404
    _auto["kick"].add(jid)
    wait = bool(state["running"] or _auto["running"])
    return jsonify(ok=True, queued=wait)


def _finds_items(args):
    store = load(F_AUTO, {})
    names = {j["id"]: j["name"] for j in store.get("jobs", [])}
    settings = dict(DEFAULT_SETTINGS)
    settings.update(load(F_SETTINGS, {}))
    cache = {t["id"]: t for t in load(F_CACHE, [])}
    hist, fav = load(F_HISTORY, {}), load(F_FAV, {})
    gstore = load(F_GUAR, {})
    now = datetime.now()
    job, site, q = args.get("job", ""), args.get("site", ""), (args.get("q") or "").strip().lower()
    only_new = args.get("only_new") in ("1", "true")
    show_closed = args.get("closed") in ("1", "true")
    out = []
    for tid, f in store.get("finds", {}).items():
        if f.get("hidden") and args.get("hidden") not in ("1", "true"):
            continue
        if job and job not in f["jobs"]:
            continue
        t = {**(f.get("t") or {}), **{k: v for k, v in cache.get(tid, {}).items() if k in autos.SNAP}, "id": tid}
        t.setdefault("source_name", "Госзакупки КР")
        if site and (t.get("source") or "gov") != site:
            continue
        if q and q not in (t.get("name", "") + " " + t.get("org", "") + " " + str(t.get("number", ""))).lower():
            continue
        if only_new and not f.get("new"):
            continue
        dl = scraper.parse_date(t.get("deadline", ""))
        t["days_left"] = round((dl - now).total_seconds() / 86400, 1) if dl else None
        st = t.get("status") or ""
        t["closed"] = (t["days_left"] is not None and t["days_left"] < 0) or bool(st and st != "Приём заявок")
        if t["closed"] and not show_closed:
            continue
        t["method_ru"] = scraper.METHODS_RU.get(t.get("method", ""), t.get("method", ""))
        t["site_category"] = t.get("category", "")
        t["cat_list"] = _cat_names(t, settings["categories"])
        t["category"] = ", ".join(t["cat_list"])
        t["jobs"] = f["jobs"]
        t["job_names"] = [names.get(j, "") for j in f["jobs"] if names.get(j)]
        t["is_new"] = bool(f.get("new"))
        t["hidden"] = bool(f.get("hidden"))
        t["found_ts"] = f["found"]
        t["found_ru"] = datetime.fromtimestamp(f["found"]).strftime("%d.%m %H:%M")
        t["prepared"] = hist.get(tid)
        t["fav"] = tid in fav
        t["guar"] = _guar_get(gstore, t)
        out.append(t)
    sort = args.get("sort", "found")
    keyf = {"found": lambda x: -x["found_ts"], "amount": lambda x: -(x.get("amount") or 0),
            "deadline": lambda x: x["days_left"] if x["days_left"] is not None else 1e9}.get(sort, lambda x: -x["found_ts"])
    out.sort(key=keyf)
    return out, names


@app.get("/api/auto/finds")
def auto_finds():
    items, names = _finds_items(request.args)
    return jsonify(items=items[:1000], total=len(items), stats=autos.stats(items, names), jobs=names,
                   running=_auto["running"], log=_auto["log"] if _auto["running"] else "")


@app.get("/api/auto/export")
def auto_export():
    items, names = _finds_items(request.args)
    data = autos.to_csv(items, names)
    r = make_response(data)
    r.headers["Content-Type"] = "text/csv; charset=utf-8"
    r.headers["Content-Disposition"] = f"attachment; filename=TenderBot_nahodki_{time.strftime('%Y-%m-%d')}.csv"
    return r


@app.post("/api/auto/mark")
def auto_mark():
    """seen — просмотрено (убрать «новое»), hide/unhide — скрыть из списка, clear — очистить список."""
    b = request.json or {}
    store = load(F_AUTO, {})
    finds = store.get("finds", {})
    ids = b.get("ids") or []
    act = b.get("act")
    if act == "seen_all":
        for f in finds.values():
            if not b.get("job") or b["job"] in f["jobs"]:
                f["new"] = False
    elif act == "clear":
        for tid in [k for k, f in finds.items() if not b.get("job") or f["jobs"] == [b["job"]]]:
            finds.pop(tid)
    else:
        for tid in ids:
            f = finds.get(tid)
            if not f:
                continue
            if act == "seen":
                f["new"] = False
            elif act == "hide":
                f["hidden"], f["new"] = True, False
            elif act == "unhide":
                f["hidden"] = False
    save(F_AUTO, store)
    return jsonify(ok=True)


@app.get("/finds")
def finds_window():
    """Находки автопоиска в отдельном окне (та же программа, без бокового меню)."""
    return redirect("/?view=finds")


_PS_WIN = r"""
$p = $env:TB_WIN_PROFILE.ToLower()
Get-CimInstance Win32_Process -Filter "Name='msedge.exe' or Name='chrome.exe'" |
  Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($p) -and $_.CommandLine -notmatch '--type=' } |
  ForEach-Object { $_.ProcessId }
"""


def _close_windows(profile):
    """Окно программы должно быть одно: закрываем прежние окна (после обновления, повторного запуска)."""
    if not sys.platform.startswith("win"):
        return 0
    nw = 0x08000000
    try:
        env = dict(os.environ, TB_WIN_PROFILE=profile)
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_WIN],
                             capture_output=True, text=True, timeout=25, env=env, creationflags=nw).stdout
        pids = [x.strip() for x in out.split() if x.strip().isdigit()]
        for pid in pids:
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, timeout=15, creationflags=nw)
        if pids:
            time.sleep(1.5)
        return len(pids)
    except Exception:  # noqa: BLE001
        return 0


def open_window(url):
    """Открывает программу в отдельном окне (Edge/Chrome в режиме приложения), иначе в браузере."""
    if sys.platform.startswith("win"):
        cands = []
        for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("LOCALAPPDATA", "")):
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
        for exe in cands:
            if exe and os.path.exists(exe):
                profile = os.path.join(DATA, "window_profile")
                _close_windows(profile)
                subprocess.Popen([exe, f"--app={url}", "--window-size=1366,860",
                                  f"--user-data-dir={profile}", "--no-first-run", "--hide-crash-restore-bubble",
                                  "--disable-session-crashed-bubble", "--disable-features=Translate"])
                return
    webbrowser.open(url)


BACKGROUND = "--background" in sys.argv


def watchdog():
    """Если окно программы закрыто и автопоиск выключен — тихо завершаемся."""
    while True:
        time.sleep(20)
        s = load(F_SETTINGS, {})
        watching = s.get("watch_results", True) and s.get("bg_run", True) and any(
            not (r.get("sent") or {}).get("result") for r in load(F_TRACK, {}).values())
        auto_on = any(j.get("active") for j in load(F_AUTO, {}).get("jobs", []))
        if watching or BACKGROUND or auto_on or int(s.get("auto_minutes") or 0) > 0 or state["running"] or (_worker[0] and _worker[0].has_open()) or (PH[0] and PH[0].enabled):
            continue
        if time.time() - _last_ping[0] > 120:
            if TUN[0]:
                TUN[0].stop()
            os._exit(0)


def main():
    import socket
    port = int(os.environ.get("TENDERBOT_PORT", 8765))
    url = f"http://127.0.0.1:{port}"
    with socket.socket() as sock:
        busy = sock.connect_ex(("127.0.0.1", port)) == 0
    if busy:  # программа уже запущена — просто показываем окно
        open_window(url)
        return
    if sys.stdout is None or "pythonw" in os.path.basename(sys.executable).lower():
        log = open(os.path.join(DATA, "tenderbot.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    threading.Thread(target=auto_loop, daemon=True).start()
    threading.Thread(target=guar_loop, daemon=True).start()
    threading.Thread(target=cards_loop, daemon=True).start()
    threading.Thread(target=_trash_purge, daemon=True).start()
    threading.Thread(target=results_loop, daemon=True).start()
    threading.Thread(target=_beacon_loop, daemon=True).start()
    threading.Thread(target=_acc_beacon_loop, daemon=True).start()
    threading.Thread(target=update_loop, daemon=True).start()
    threading.Thread(target=_awake_loop, daemon=True).start()
    threading.Thread(target=license_loop, daemon=True).start()
    threading.Thread(target=marketdb.run_forever, args=(DATA, place_of, _MDB_STOP), daemon=True).start()   # база рынка по товарам
    phone_access()
    try:
        _inet_apply()
    except Exception as e:
        print("Телефон через интернет:", e, flush=True)
    import atexit
    atexit.register(lambda: TUN[0] and TUN[0].stop())
    if not os.environ.get("TENDERBOT_NO_BROWSER"):
        threading.Thread(target=watchdog, daemon=True).start()
        if not BACKGROUND:
            threading.Timer(1.2, lambda: open_window(url)).start()
    print(f"TenderBot запущен: {url}  (данные: {ROOT})", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
