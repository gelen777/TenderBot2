"""Тестовые копии сайтов (устройство как у настоящих на 23.11.2026): okmot (JSON), donors, gostender, procurement, camp."""
import json, threading, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
H='<html><head><meta charset="utf-8"></head><body>'
# ---------- okmot (SPA + JSON) port 8801
REC=[{"id":f"6b04{i:020d}","number":f"2026112336487{i:05d}","companyName":f"Айыл окмоту №{i}","type":"PRODUCT","name":n,"method":"REQUEST_FOR_QUOTATION","amount":a,"datePublished":"2026-11-23 18:18","dateContest":"2026-11-27 09:00","status":"VERIFIED_PUBLISHED"} for i,(n,a) in enumerate([("Дизельное топливо",2554400),("Установка видеонаблюдения",108400),("Услуги по изготовлению бланочной продукции",31000),("Ремонтные работы зданий РСК",900000),("Канцелярские товары",45000),("Продукты питания",700700)])]
SPA=H+'''<div id="root"></div><script>
async function load(u){const j=await (await fetch(u)).json();document.getElementById('root').innerHTML='<input id=q><button id=b>Издөө</button>'+j.content.map(r=>`<div class="c"><a href="/public/order/view/${r.id}?tab=bids">${r.name}</a><div>${r.companyName}</div><div>${r.amount||r.total} Сом</div></div>`).join('');
document.getElementById('b').onclick=()=>{history.pushState({},'','/public/order/list');load('/api/public_search/search/published?first=0&rows=20&q='+encodeURIComponent(document.getElementById('q').value))}}
load('/api/public_tender/published?first=0&rows=6')</script></body></html>'''
def okmot(path,q):
    if path.startswith('/api/public_tender/published'):
        f=int(q.get('first',['0'])[0]); return 'json',{"content":REC if f==0 else [],"totalElements":6}
    if path.startswith('/api/public_search/search/published'):
        return 'json',{"content":[{"id":"6afc1947b3ddd14ac147cde7","number":"202611173491166069","name":"покупка уголь","companyName":"ДЭУ №37","total":65000,"datePublished":"2026-11-17T16:42:04.231","dateContest":"2026-11-20T19:31:00"}]}
    if path.startswith('/supplier') or path.startswith('/auth'):
        return 'html',H+'<form><input name=login><input type=password name=p><button>Войти</button></form></body></html>'
    return 'html',SPA
# ---------- donors 8802
def donors(path,q):
    arts=''.join(f'<div class="col-12 col-md-6 mb"><article class="category post"><div><div class="published">2{i} ноября 2026 г.</div></div><h2 class="list-title">{t}</h2>Проект «Экологическое управление» ПРИГЛАШЕНИЕ К ПОДАЧЕ...<a class="list-link d-block" href="/ru/ob-yavleniya/{slug}-{i}/">Узнать больше</a></article></div>' for i,(t,slug) in enumerate([("КОНСУЛЬТАЦИОННЫЕ УСЛУГИ: Институциональная реформа Водоканала","konsultacionnye-uslugi"),("Тендер: Доступ к зелёному финансированию","tender-dostup"),("Запрос ценовых предложений на поставку офисного оборудования","zapros-cenovyh"),("Тендер по предоставлению услуг по мониторингу СМИ","tender-monitoring")]))
    if path.startswith('/ru/ob-yavleniya'):
        return 'html',H+'<nav><a href="/ru/">Главная</a></nav><div class="row">'+arts+'</div><a href="/ru/ob-yavleniya/page/2/">2</a></body></html>'
    return 'html',H+'<a href="/ru/ob-yavleniya/">Объявления</a><a href="/ru/vakansii/">Вакансии</a>'+'текст '*100+''.join(f'<a href="/x{i}">x</a>' for i in range(8))+'</body></html>'
# ---------- gostender 8803 (hub -> categories)
def gost(path,q):
    if path=='/tendery':
        return 'html',H+'<main><h1>Тендеры и госзакупки</h1>'+''.join(f'<a href="/tendery/{c}">{t}<span>{n}</span></a>' for c,t,n in [("remont","Ремонт",171),("toplivo","Топливо и ГСМ",146),("stroitelstvo","Строительство",92)])+'</main>'+''.join(f'<a href="/x{i}">x</a>' for i in range(8))+'</body></html>'
    if path.startswith('/tendery/'):
        lis=''.join(f'<li class="item"><h3><a href="/okmot/3004947{i}">Товары для ремонта водопроводной системы {path[9:]} {i}</a></h3><div class="meta"><span><a href="/zakazchik/mp-besh-tash">Муниципальное предприятие "Беш-Таш"</a></span><span class="amount">32{i}&nbsp;500 сом</span><span>Приём заявок до 2{i} ноября 2026 г. в 09:00</span><span class="tag">zakupki.okmot.kg</span><span class="tag">Товары</span></div></li>' for i in range(5))
        return 'html',H+'<main><ul>'+lis+'</ul></main></body></html>'
    return 'html',H+'<div id="app"></div><a href="/feed">Найти тендеры</a><a href="/tendery">Каталог тендеров</a><a href="/gid">Гайды по госзакупкам</a><a href="/tendery/remont">Тендеры на ремонт</a>'+'текст '*100+''.join(f'<a href="/x{i}">x</a>' for i in range(8))+'</body></html>'
# ---------- procurement 8804
def proc(path,q):
    tiles=''.join(f'<li class="flex"><a href="/catalog/regions/{r}"><span>Тендеры {t}</span><span><span>124 775</span> закупок<span>последняя - 23.11.2026</span></span></a></li>' for r,t in [("bishkek","Бишкека"),("osh","Оша"),("chuy","Чуйская область")])
    lis=''.join(f'<li><a href="/tenders/116857{i}">{n}</a><p>24.11.2026 · {a} сом</p></li>' for i,(n,a) in enumerate([("Приобретение товаров для кухни санатория Джергалан","334 650"),("Закуп материал для ремонт стены детский сад","167 800"),("Хозтовары, канцтовары, зимние автошины","616 610"),("Приобретение выставочных шатров","3 000 000"),("Запорная арматура и комплектующие","9 495 920")]))
    return 'html',H+'<ul>'+tiles+'</ul><div><h2>Свежие закупки</h2><ul>'+lis+'</ul></div>'+'текст '*50+'</body></html>'
# ---------- camp 8805
def camp(path,q):
    cards=''.join(f'<div class="col-md-4"><div class="card"><div class="body"><h5> {t} </h5><p>ОФ «CAMP Aлатоо» объявляет конкурс в рамках проекта ПРООН-ГЭФ.</p></div><div class="loc"> г. Бишкек </div><div></div><div class="f"><a href="https://camp.example/tendery/{s}">Просмотр</a></div></div></div>' for t,s in [("Тендер на услуги инженера","tender-na-uslugi-inzhenera"),("Тендер на услуги консультанта по строительству","tender-na-uslugi-konsultanta"),("Тендер на покупку солнечной панели SQ1250W","tender-na-pokupku-solnechnoy-paneli"),("Тендер на покупку аппарата для изготовления курута","tender-na-pokupku-apparata")])
    cards=cards.replace('https://camp.example','')
    return 'html',H+'<nav><a href="/">Главная</a></nav><h1>Тендеры</h1><div class="row">'+cards+'</div><p>Адрес <a href="https://maps.example/x">пер. Кокандский, 7 г. Бишкек Кыргызская Республика</a></p></body></html>'
SITES={8801:okmot,8802:donors,8803:gost,8804:proc,8805:camp}
def mk(fn):
    class Hd(BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def do_GET(self):
            u=urlparse(self.path); kind,body=fn(u.path,parse_qs(u.query))
            b=(json.dumps(body,ensure_ascii=False) if kind=='json' else body).encode()
            self.send_response(200); self.send_header('Content-Type','application/json; charset=utf-8' if kind=='json' else 'text/html; charset=utf-8'); self.end_headers(); self.wfile.write(b)
    return Hd
def start():
    for port,fn in SITES.items():
        threading.Thread(target=ThreadingHTTPServer(('127.0.0.1',port),mk(fn)).serve_forever,daemon=True).start()

if __name__=='__main__':
    start(); threading.Event().wait()
