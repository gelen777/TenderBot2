"""Работа с сайтами: вход по логину/паролю, удержание сессии, повторный вход
после автоматического выхода и заполнение форм данными компании.

Все действия браузера выполняются в одном фоновом потоке (Playwright не
потокобезопасен). Окно браузера видно пользователю: программа заполняет поля
и прикрепляет файлы, но НЕ нажимает «Подписать»/«Отправить» — это делает человек.
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
import traceback

import errlog
import uuid
from urllib.parse import urlparse

LOGIN_WORDS = re.compile(r"^\s*(вход|войти|кирүү|login|log in|sign in|авторизац|личный кабинет)\s*$", re.I)
CAPTCHA_SEL = 'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], img[src*="captcha" i], input[name*="captcha" i], .g-recaptcha'
PASS_SEL = 'input[type="password"]:visible'
SESSION_HOURS = 24      # сколько держим сохранённый вход (сайт может «выкинуть» и раньше)
LOGOUT_WORDS = re.compile(r"(^|\s)(выйти|выход|чыгуу|logout|log out|sign out)(\s|$)", re.I)

# --- правила сопоставления подписей полей с данными (порядок важен) ---
FIELD_RULES = [
    (r"\bинн\b|идентификационн.*номер налог|\btin\b", "inn"),
    (r"окпо", "okpo"),
    (r"бик|\bbic\b|swift", "bank_bik"),
    (r"расч[её]тн.*сч|р/с|\bсч[её]т\b|номер сч|account", "bank_account"),
    (r"банк", "bank_name"),
    (r"e-?mail|эл.*почт|электронн.*адрес", "email"),
    (r"телефон|\bтел\b|моб|phone", "phone"),
    (r"юрид.*адрес", "legal_address"),
    (r"факт.*адрес|почтов.*адрес", "actual_address"),
    (r"адрес", "legal_address"),
    (r"должност", "director_position"),
    (r"фио|руковод|директор|ф\.и\.о|подписант|уполномоч", "director_name"),
    (r"рег.*номер|номер.*регистрац", "reg_number"),
    (r"дата.*регистрац", "reg_date"),
    (r"(наименован|название).*(организац|компан|участник|поставщик|юр)|организац|компания|поставщик|участник", "company_full"),
    (r"срок.*(поставк|выполн|исполн)|delivery", "delivery"),
    (r"гарант", "warranty"),
    (r"цена|стоимост|сумм|price|amount", "price"),
    (r"бенефициар", "beneficiaries"),
]
# --- какие файлы прикреплять к полям загрузки ---
FILE_RULES = [
    (r"ценов|ценовое|price", ["02_Ценовое_предложение"]),
    (r"заявк", ["01_Заявка"]),
    (r"квалиф|анкет", ["03_Сведения"]),
    (r"опыт|аналогич", ["04_Опыт", "type:contract", "type:act"]),
    (r"деклар|конфликт|аффил", ["05_Декларация"]),
    (r"гарант", ["06_Гарантийное"]),
    (r"налог|гнс|салык", ["type:tax"]),
    (r"страх|социал|соцфонд", ["type:social"]),
    (r"устав", ["type:ustav"]),
    (r"свидетельств|регистрац", ["type:registration"]),
    (r"приказ|назначен", ["type:order"]),
    (r"лиценз|разрешен", ["type:license"]),
    (r"сертиф", ["type:certificate"]),
    (r"бенефиц", ["type:beneficiary"]),
    (r"банк", ["type:bank"]),
    (r"отзыв|рекоменд", ["type:reference"]),
    (r"каталог|фото|спецификац|техническ", ["type:catalog"]),
]

JS_COLLECT = r"""
() => {
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none') || el.type === 'file'; };
  const txt = el => (el && el.innerText || el && el.textContent || '').replace(/\s+/g,' ').trim();
  const out = [];
  document.querySelectorAll('input, textarea, select').forEach((el, i) => {
    const t = (el.type || '').toLowerCase();
    if (['hidden','submit','button','image','reset','password','checkbox','radio','search'].includes(t)) return;
    if (el.disabled || el.readOnly || !vis(el)) return;
    let label = '';
    if (el.id) { const l = document.querySelector('label[for="'+CSS.escape(el.id)+'"]'); if (l) label = txt(l); }
    if (!label && el.closest('label')) label = txt(el.closest('label'));
    if (!label) { const td = el.closest('td'); if (td && td.previousElementSibling) label = txt(td.previousElementSibling); }
    if (!label) { let p = el.previousElementSibling; for (let k=0; p && k<3 && !label; k++, p = p.previousElementSibling) label = txt(p); }
    if (!label) { const par = el.parentElement; if (par) label = txt(par).slice(0,120); }
    const desc = [label, el.getAttribute('aria-label'), el.placeholder, el.name, el.id, el.title].filter(Boolean).join(' | ');
    el.setAttribute('data-tb', String(i));
    out.push({idx: String(i), tag: el.tagName.toLowerCase(), type: t, desc: desc.slice(0,300), label: label.slice(0,120),
              value: el.tagName === 'SELECT' ? '' : (el.value || ''), file: t === 'file'});
  });
  return out;
}
"""

JS_BANNER = r"""
([n, m, miss]) => {
  let b = document.getElementById('tb-banner');
  if (!b) { b = document.createElement('div'); b.id = 'tb-banner'; document.body.appendChild(b); }
  b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f6e56;color:#fff;font:15px Segoe UI,sans-serif;padding:10px 16px;box-shadow:0 2px 8px rgba(0,0,0,.3)';
  b.innerHTML = '<b>TenderBot</b>: заполнено полей — ' + n + ', прикреплено файлов — ' + m +
    (miss ? '. Не распознано полей: ' + miss + ' (выделены жёлтым)' : '') +
    '. <b>Проверьте всё и сами нажмите «Подписать / Отправить».</b> <span style="float:right;cursor:pointer" onclick="this.parentNode.remove()">✕</span>';
}
"""


def _norm(s):
    return (s or "").lower().replace("ё", "е")


def same_site(a: str, b: str) -> bool:
    ha, hb = urlparse(a).hostname or "", urlparse(b).hostname or ""
    return bool(ha) and (ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha))


class SiteSession:
    def __init__(self, site, context, page):
        self.site, self.context, self.page = site, context, page
        self.last_keepalive = time.time()
        self.last_url = page.url
        self.last_fill = None     # (url, data) — чтобы перезаполнить после выхода
        self.closed = False
        self.verified = False
        context.on("close", lambda *_: setattr(self, "closed", True))


class BrowserWorker(threading.Thread):
    """Фоновый поток с браузером. Общается с сервером через очередь заданий."""

    def __init__(self, profiles_dir, get_site, get_password, notify=None):
        super().__init__(daemon=True)
        self.q: queue.Queue = queue.Queue()
        self.profiles_dir = profiles_dir
        self.get_site, self.get_password = get_site, get_password
        self.notify = notify or (lambda msg: None)
        self.sessions: dict[str, SiteSession] = {}
        self.status: dict[str, dict] = {}      # site_id -> {"state", "msg", "time"}
        self.jobs: dict[str, dict] = {}
        self._pw = None

    # ---------- API для сервера (вызывается из других потоков) ----------
    def submit(self, kind, **kw) -> str:
        jid = uuid.uuid4().hex[:10]
        self.jobs[jid] = {"id": jid, "kind": kind, "state": "queued", "msg": "В очереди…", "report": None}
        self.q.put((jid, kind, kw))
        return jid

    def has_open(self) -> bool:
        return any(not s.closed for s in self.sessions.values())

    def _set(self, site_id, state, msg):
        self.status[site_id] = {"state": state, "msg": msg, "time": time.strftime("%H:%M:%S")}

    def _job(self, jid, **kw):
        if jid in self.jobs:
            self.jobs[jid].update(kw)

    # ---------- основной цикл ----------
    def run(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            self._pw = pw
            while True:
                try:
                    jid, kind, kw = self.q.get(timeout=15)
                except queue.Empty:
                    self._tick()
                    continue
                try:
                    self._job(jid, state="running", msg="Выполняю…")
                    if kind == "login":
                        ok = self._ensure_login(kw["site_id"], jid)
                        self._job(jid, state="done" if ok else "error",
                                  msg=self.status.get(kw["site_id"], {}).get("msg", ""))
                    elif kind == "auto_login":
                        res = self._quiet_login(kw["site_id"])
                        self._job(jid, state="done" if res["ok"] else "error", msg=res["msg"], report=res)
                    elif kind == "fill":
                        rep = self._fill(jid, **kw)
                        self._job(jid, state="done", msg="Готово", report=rep)
                    elif kind == "close":
                        s = self.sessions.pop(kw["site_id"], None)
                        if s and not s.closed:
                            s.context.close()
                        self._set(kw["site_id"], "closed", "Окно закрыто")
                        self._job(jid, state="done", msg="Закрыто")
                except Exception as e:
                    errlog.exc()
                    self._job(jid, state="error", msg=f"{e.__class__.__name__}: {str(e).splitlines()[0][:300]}")
                self._tick()

    # ---------- браузер ----------
    def _session(self, site) -> SiteSession:
        s = self.sessions.get(site["id"])
        if s and not s.closed:
            return s
        prof = os.path.join(self.profiles_dir, site["id"])
        os.makedirs(prof, exist_ok=True)
        ctx, err = None, []
        for ch in ("msedge", "chrome", None):
            try:
                kw = dict(headless=False, viewport=None, accept_downloads=True,
                          args=["--start-maximized"], locale="ru-RU")
                if ch:
                    kw["channel"] = ch
                ctx = self._pw.chromium.launch_persistent_context(prof, **kw)
                break
            except Exception as e:
                err.append(str(e).splitlines()[0])
        if ctx is None:
            raise RuntimeError("Не удалось открыть браузер (нужен Microsoft Edge или Chrome): " + " | ".join(err))
        self._restore_cookies(site["id"], ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(30000)
        s = SiteSession(site, ctx, page)
        self.sessions[site["id"]] = s
        return s

    # ---------- запоминаем вход: куки сессии (зашифрованы) ----------
    def _cookie_file(self, site_id):
        return os.path.join(self.profiles_dir, site_id, "tb_session.json")

    def _save_cookies(self, s):
        try:
            import crypto
            origins = []
            try:   # вход на новых сайтах (Портал ЭГЗ) хранится не в куки, а в localStorage — его тоже запоминаем
                origins = s.context.storage_state().get("origins", [])
            except Exception:
                pass
            crypto.secure_save(self._cookie_file(s.site["id"]), {"t": time.time(), "cookies": s.context.cookies(), "origins": origins})
        except Exception:
            errlog.exc()

    def _restore_cookies(self, site_id, ctx):
        """Браузер при закрытии теряет «сеансовые» куки — из-за этого вход каждый раз пропадал.
        Возвращаем их, и если сайт ещё помнит сессию — окно сразу открывается в вашем кабинете."""
        try:
            import crypto
            d = crypto.secure_load(self._cookie_file(site_id), {})
            if not d or time.time() - d.get("t", 0) > SESSION_HOURS * 3600:
                return
            keep = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")
            cookies = [{k: c[k] for k in keep if k in c} for c in d.get("cookies", [])]
            cookies = [c for c in cookies if c.get("expires", -1) in (-1, None) or c["expires"] > time.time()]
            for c in cookies:
                if c.get("expires") in (-1, None):
                    c.pop("expires", None)
            if cookies:
                ctx.add_cookies(cookies)
        except Exception:
            errlog.exc()

    def forget(self, site_id):
        try:
            os.remove(self._cookie_file(site_id))
        except OSError:
            pass

    def _logged_out(self, page, site) -> bool:
        try:
            if page.locator(PASS_SEL).count() > 0:
                return True
            marker = (site.get("logout_marker") or "").strip()
            if marker and page.get_by_text(marker, exact=False).count() > 0:
                return True
            lu = site.get("login_url") or ""
            if lu and urlparse(page.url).path and urlparse(page.url).path == urlparse(lu).path:
                return True
        except Exception:
            return False
        return False

    def _logged_in(self, page, site) -> bool:
        try:
            if page.locator(PASS_SEL).count():
                return False
            m = (site.get("ok_marker") or "").strip()
            pat = re.compile(re.escape(m), re.I) if m else LOGOUT_WORDS
            return page.get_by_text(pat).count() > 0
        except Exception:
            return False

    def _open_login_form(self, page, site):
        url = site.get("login_url") or site.get("url")
        page.goto(url, wait_until="domcontentloaded")
        self._settle(page)
        if page.locator(PASS_SEL).count():
            return True
        # ищем кнопку/ссылку «Вход»
        for loc in (page.get_by_role("link", name=LOGIN_WORDS), page.get_by_role("button", name=LOGIN_WORDS),
                    page.locator("a, button").filter(has_text=re.compile(r"вход|войти|login|кабинет", re.I))):
            try:
                if loc.count():
                    loc.first.click()
                    self._settle(page)
                    if page.locator(PASS_SEL).count():
                        return True
            except Exception:
                continue
        return page.locator(PASS_SEL).count() > 0

    def _settle(self, page, ms=1200):
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(ms)

    def _wait_user_login(self, s, seconds=300) -> bool:
        end = time.time() + seconds
        while time.time() < end and not s.closed:
            s.page.wait_for_timeout(2000)
            if self._logged_in(s.page, s.site):
                return True
        return False

    def _ensure_login(self, site_id, jid=None) -> bool:
        site = self.get_site(site_id)
        if not site:
            raise RuntimeError("Сайт не найден в настройках")
        s = self._session(site)
        s.site = site
        page = s.page
        try:
            page.bring_to_front()
        except Exception:
            pass
        if page.url in ("about:blank", "") or not same_site(page.url, site["url"]):
            page.goto(site["url"], wait_until="domcontentloaded")
            self._settle(page)
        if s.verified and not self._logged_out(page, site):
            self._set(site_id, "ok", "Вход выполнен")
            return True

        if self._logged_in(page, site):
            s.verified = True
            self._set(site_id, "ok", "Уже вошли в ваш кабинет (вход сохранён)")
            self._save_cookies(s)
            return True
        has_form = self._open_login_form(page, site)
        if self._logged_in(page, site):
            self._set(site_id, "ok", "Уже вошли в ваш кабинет (вход сохранён)")
            s.verified = True
            self._save_cookies(s)
            return True

        # логин и пароль сохранены — входим сами (даже если раньше был выбран «вручную»)
        has_creds = bool(site.get("login")) and bool(self.get_password(site_id))
        if not has_creds or not has_form:
            why = "" if has_form or site.get("mode") == "manual" else "Форма входа с паролем не найдена. "
            self._set(site_id, "wait", why + "Войдите вручную в открывшемся окне (ЭЦП / SMS / код). Жду до 5 минут…")
            if jid:
                self._job(jid, msg=self.status[site_id]["msg"])
            ok = self._wait_user_login(s)
            s.verified = ok
            self._set(site_id, "ok" if ok else "error", "Вход выполнен — запомнил его" if ok else "Вход не выполнен — время вышло")
            if ok:
                self._save_cookies(s)
            return ok

        pwd = self.get_password(site_id)
        self._set(site_id, "busy", "Вхожу автоматически…")
        user_sel = site.get("sel_login") or ""
        pass_sel = site.get("sel_password") or PASS_SEL
        p_loc = page.locator(pass_sel).first
        if user_sel:
            u_loc = page.locator(user_sel).first
        else:
            # текстовое поле прямо перед полем пароля
            u_loc = page.locator('input[type="text"]:visible, input[type="email"]:visible, input[type="tel"]:visible, input:not([type]):visible').first
        u_loc.fill(site.get("login", ""))
        p_loc.fill(pwd)
        if site.get("sel_submit"):
            page.locator(site["sel_submit"]).first.click()
        else:
            btn = page.locator('button[type="submit"]:visible, input[type="submit"]:visible').first
            if btn.count():
                btn.click()
            else:
                p_loc.press("Enter")
        self._settle(page, 2000)

        if page.locator(CAPTCHA_SEL).count() or re.search(r"капч|captcha|я не робот", _norm(page.content())):
            self._set(site_id, "wait", "Сайт просит капчу или код — введите в окне браузера. Жду до 5 минут…")
            ok = self._wait_user_login(s)
        else:
            ok = self._logged_in(page, site)
            if not ok:  # возможно второй шаг (SMS/код)
                self._set(site_id, "wait", "Нужно подтверждение (код/SMS) — завершите вход в окне браузера…")
                ok = self._wait_user_login(s, 180)
        s.verified = ok
        self._set(site_id, "ok" if ok else "error", "Вход выполнен" if ok else "Не удалось войти — проверьте логин и пароль")
        if ok:
            self._save_cookies(s)
        if ok and site.get("url") and not same_site(page.url, site["url"]):
            page.goto(site["url"], wait_until="domcontentloaded")
        return ok

    # ---------- тихий вход перед поиском (без окна) ----------
    def _quiet_login(self, site_id) -> dict:
        """Войти на сайт сохранённым логином и паролем в невидимом браузере и запомнить вход.
        Капча / SMS / ЭЦП — без человека не пройти: тогда {ok: False, need_user: True}."""
        site = self.get_site(site_id)
        if not site:
            return {"ok": False, "msg": "Сайт не найден в настройках"}
        s = self.sessions.get(site_id)
        if s and not s.closed:      # окно этого сайта уже открыто — входим в нём
            ok = self._ensure_login(site_id)
            return {"ok": ok, "msg": self.status.get(site_id, {}).get("msg", "")}
        pwd = self.get_password(site_id)
        if not (site.get("login") and pwd):
            return {"ok": False, "msg": "Логин или пароль не сохранены"}
        prof = os.path.join(self.profiles_dir, site_id)
        os.makedirs(prof, exist_ok=True)
        ctx, err = None, []
        for ch in ("msedge", "chrome", None):
            try:
                kw = dict(headless=True, locale="ru-RU", accept_downloads=False)
                if ch:
                    kw["channel"] = ch
                ctx = self._pw.chromium.launch_persistent_context(prof, **kw)
                break
            except Exception as e:
                err.append(str(e).splitlines()[0])
        if ctx is None:
            return {"ok": False, "msg": "Не удалось запустить браузер: " + " | ".join(err)[:200]}
        tmp = SiteSession(site, ctx, ctx.pages[0] if ctx.pages else ctx.new_page())
        try:
            self._restore_cookies(site_id, ctx)
            page = tmp.page
            page.set_default_timeout(45000)
            self._set(site_id, "busy", "Вхожу на сайт перед поиском…")
            for attempt in range(2):   # медленные сайты (tenders.kg): вторая попытка с ожиданием до 90 с
                try:
                    page.goto(site["url"], wait_until="domcontentloaded", timeout=45000 if attempt == 0 else 90000)
                    break
                except Exception as e:
                    if attempt == 1 or "Timeout" not in str(e):
                        raise RuntimeError("сайт долго не открывался (ждали 2 раза: 45 и 90 секунд) — похоже, он сейчас перегружен") from e
                    self._set(site_id, "busy", "Сайт медленно отвечает — пробую ещё раз…")
            self._settle(page)
            if self._logged_in(page, site):
                self._save_cookies(tmp)
                self._set(site_id, "ok", f"Вход есть (проверено в {time.strftime('%H:%M')})")
                return {"ok": True, "msg": "Вход уже был — обновил"}
            if not self._open_login_form(page, site):
                if self._logged_in(page, site):
                    self._save_cookies(tmp)
                    return {"ok": True, "msg": "Вход уже был — обновил"}
                return {"ok": False, "need_user": True, "msg": "На сайте не нашлась форма входа с паролем (вход по ЭЦП / SMS?) — войдите кнопкой «Войти / открыть»"}
            self._submit_login(page, site, pwd)
            if page.locator(CAPTCHA_SEL).count() or re.search(r"капч|captcha|я не робот", _norm(page.content())):
                return {"ok": False, "need_user": True, "msg": "Сайт просит капчу — войдите один раз кнопкой «Войти / открыть»"}
            if self._logged_in(page, site):
                self._save_cookies(tmp)
                self._set(site_id, "ok", f"Вошёл сам перед поиском в {time.strftime('%H:%M')}")
                return {"ok": True, "msg": "Вошёл"}
            if page.locator(PASS_SEL).count():
                return {"ok": False, "msg": "Сайт не принял логин или пароль — проверьте их в «Сайты и пароли»"}
            return {"ok": False, "need_user": True, "msg": "Сайт просит подтверждение (код / SMS) — войдите кнопкой «Войти / открыть»"}
        except Exception as e:
            return {"ok": False, "msg": f"{e.__class__.__name__}: {str(e).splitlines()[0][:200]}"}
        finally:
            try:
                ctx.close()
            except Exception:
                pass

    def _submit_login(self, page, site, pwd):
        user_sel = site.get("sel_login") or ""
        p_loc = page.locator(site.get("sel_password") or PASS_SEL).first
        u_loc = page.locator(user_sel).first if user_sel else page.locator(
            'input[type="text"]:visible, input[type="email"]:visible, input[type="tel"]:visible, input:not([type]):visible').first
        u_loc.fill(site.get("login", ""))
        p_loc.fill(pwd)
        if site.get("sel_submit"):
            page.locator(site["sel_submit"]).first.click()
        else:
            btn = page.locator('button[type="submit"]:visible, input[type="submit"]:visible').first
            if btn.count():
                btn.click()
            else:
                p_loc.press("Enter")
        self._settle(page, 2000)

    # ---------- удержание сессии и повторный вход ----------
    def _tick(self):
        for sid, s in list(self.sessions.items()):
            if s.closed:
                self.sessions.pop(sid, None)
                self._set(sid, "closed", "Окно закрыто")
                continue
            mins = float(s.site.get("keepalive") or 0)
            if mins <= 0 or time.time() - s.last_keepalive < mins * 60:
                continue
            s.last_keepalive = time.time()
            try:
                # фоновый запрос с куками — страницу пользователя не трогаем
                url = s.site.get("keepalive_url") or s.site["url"]
                r = s.context.request.get(url, timeout=20000)
                html = r.text()[:300000] if r.ok else ""
                body = _norm(html)
                text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html)))
                m = (s.site.get("ok_marker") or "").strip()
                has_ok = (m.lower() in text.lower()) if m else bool(LOGOUT_WORDS.search(text))
                out_m = (s.site.get("logout_marker") or "").strip()
                kicked = (not r.ok or 'type="password"' in body or "type='password'" in body or not has_ok
                          or (out_m and out_m.lower() in text.lower())
                          or (s.site.get("login_url") and urlparse(r.url).path == urlparse(s.site["login_url"]).path))
                on_page_out = self._logged_out(s.page, s.site)
                if kicked or on_page_out:
                    self._relogin(s)
                else:
                    self._set(sid, "ok", f"Сессия активна (проверено в {time.strftime('%H:%M')})")
                    self._save_cookies(s)
            except Exception as e:
                self._set(sid, "warn", f"Не удалось проверить сессию: {str(e)[:120]}")

    def _relogin(self, s: SiteSession):
        sid = s.site["id"]
        self.notify(f"Сайт «{s.site['name']}» вышел из аккаунта — вхожу заново")
        self._set(sid, "busy", "Сайт вышел из аккаунта — вхожу заново…")
        s.verified = False
        tab = s.context.new_page()       # вход в отдельной вкладке
        old = s.page
        s.page = tab
        ok = self._ensure_login(sid)
        s.page = old
        try:
            tab.close()
        except Exception:
            pass
        if ok and s.last_fill and self._logged_out(old, s.site):
            url, data = s.last_fill
            old.goto(url, wait_until="domcontentloaded")
            self._settle(old)
            self._fill_page(old, data)
            self.notify(f"«{s.site['name']}»: вошёл заново и перезаполнил форму")
        self._set(sid, "ok" if ok else "error", "Вошёл заново ✓" if ok else "Повторный вход не удался — войдите вручную")

    # ---------- заполнение ----------
    def _fill(self, jid, site_id, url, data):
        if not self._ensure_login(site_id, jid):
            raise RuntimeError(self.status.get(site_id, {}).get("msg", "Не удалось войти"))
        s = self.sessions[site_id]
        page = s.page
        if url:
            self._job(jid, msg="Открываю страницу…")
            page.goto(url, wait_until="domcontentloaded")
            self._settle(page)
            if self._logged_out(page, s.site):  # сайт выкинул при переходе
                s.verified = False
                self._ensure_login(site_id, jid)
                page.goto(url, wait_until="domcontentloaded")
                self._settle(page)
        self._job(jid, msg="Заполняю поля…")
        rep = self._fill_page(page, data)
        s.last_fill = (page.url, data)
        s.last_keepalive = time.time()
        page.bring_to_front()
        return rep

    def _value_for(self, key, data, price_idx):
        p = data.get("profile", {})
        if key == "company_full":
            return " ".join(x for x in (p.get("legal_form", ""), p.get("company_name", "")) if x).strip()
        if key == "price":
            prices = data.get("prices") or []
            if price_idx[0] < len(prices):
                v = prices[price_idx[0]]
                price_idx[0] += 1
                return f"{v:.2f}".rstrip("0").rstrip(".")
            return ""
        if key in ("delivery", "warranty"):
            return data.get(key, "")
        return p.get(key, "")

    def _pick_file(self, desc, data):
        d = _norm(desc)
        files = data.get("files", [])  # [{"path","name","type"}]
        for pat, wants in FILE_RULES:
            if re.search(pat, d):
                out = []
                for w in wants:
                    if w.startswith("type:"):
                        out += [f["path"] for f in files if f.get("type") == w[5:]]
                    else:
                        out += [f["path"] for f in files if os.path.basename(f["path"]).startswith(w)]
                seen, uniq = set(), []
                for x in out:
                    if os.path.exists(x) and os.path.basename(x) not in seen:
                        seen.add(os.path.basename(x))
                        uniq.append(x)
                out = uniq
                if out:
                    return out
        return []

    def _fill_page(self, page, data) -> dict:
        frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame]
        filled, attached, unknown = [], [], []
        custom = []
        for line in (data.get("rules") or "").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if k.strip():
                    custom.append((_norm(k.strip()), v.strip()))
        price_idx = [0]
        for fr in frames:
            try:
                fields = fr.evaluate(JS_COLLECT)
            except Exception:
                continue
            for f in fields:
                desc = _norm(f["desc"])
                loc = fr.locator(f'[data-tb="{f["idx"]}"]').first
                if f["file"]:
                    paths = self._pick_file(desc, data)
                    if paths:
                        try:
                            use = paths if _multi(loc) else paths[:1]
                            loc.set_input_files(use)
                            attached.append({"field": f["label"] or f["desc"][:60], "files": [os.path.basename(x) for x in use]})
                        except Exception:
                            unknown.append(f["label"] or f["desc"][:60])
                    else:
                        unknown.append((f["label"] or f["desc"][:60]) + " (файл)")
                    continue
                if f["value"].strip():
                    continue  # не перезаписываем то, что уже заполнено
                val, key = "", ""
                for k, v in custom:
                    if k in desc:
                        val, key = _apply_placeholders(v, data), "своё правило"
                        break
                if not val:
                    for pat, k in FIELD_RULES:
                        if re.search(pat, desc):
                            val, key = self._value_for(k, data, price_idx), k
                            break
                if not val:
                    if f["label"] or f["desc"]:
                        unknown.append(f["label"] or f["desc"][:60])
                        try:
                            loc.evaluate("el => el.style.outline = '3px solid #f5b400'")
                        except Exception:
                            pass
                    continue
                try:
                    if f["tag"] == "select":
                        _select_like(loc, val)
                    else:
                        loc.fill(str(val))
                    loc.evaluate("el => { el.style.outline = '3px solid #2e9b78'; el.dispatchEvent(new Event('change', {bubbles:true})); }")
                    filled.append({"field": f["label"] or f["desc"][:60], "value": str(val)[:80], "rule": key})
                except Exception:
                    unknown.append(f["label"] or f["desc"][:60])
        try:
            page.evaluate(JS_BANNER, [len(filled), len(attached), len(unknown)])
        except Exception:
            pass
        return {"filled": filled, "attached": attached, "unknown": unknown[:40], "url": page.url}


def _multi(loc) -> bool:
    try:
        return bool(loc.evaluate("el => el.multiple"))
    except Exception:
        return False


def _select_like(loc, val):
    opts = loc.evaluate("el => [...el.options].map(o => o.text)")
    v = _norm(val)
    for o in opts:
        if v and (v in _norm(o) or _norm(o) in v) and o.strip():
            loc.select_option(label=o)
            return
    raise ValueError("нет подходящего варианта")


def _apply_placeholders(v, data):
    m = data.get("placeholders", {})
    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", lambda x: str(m.get(x.group(1), x.group(0))), v)
