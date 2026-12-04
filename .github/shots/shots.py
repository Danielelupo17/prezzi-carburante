import http.server, threading, functools, os, time
from playwright.sync_api import sync_playwright
os.makedirs('.github/shots/out', exist_ok=True)
H = functools.partial(http.server.SimpleHTTPRequestHandler, directory='site')
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 8000), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BARI = {'latitude': 41.1171, 'longitude': 16.8719}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for name, opt in [('telefono', dict(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=2)),
                      ('computer', dict(viewport={'width': 1440, 'height': 900}, device_scale_factor=2))]:
        for scheme in ['light', 'dark']:
            ctx = b.new_context(**opt, geolocation=BARI, permissions=['geolocation'], locale='it-IT', timezone_id='Europe/Rome', color_scheme=scheme)
            p = ctx.new_page()
            p.on('pageerror', lambda e: print('PAGEERR', e))
            p.goto('http://127.0.0.1:8000/'); p.wait_for_timeout(1500)
            p.click('#gps'); p.wait_for_timeout(4000)
            p.screenshot(path=f'.github/shots/out/{name}-{scheme}-vicino.png')
            if scheme == 'dark':
                ctx.close(); continue
            p.click('#list .st:nth-child(2) .onmap'); p.wait_for_timeout(2500)
            p.screenshot(path=f'.github/shots/out/{name}-{scheme}-sullamappa.png')
            p.click('#toRoute'); p.fill('#to', 'Matera'); p.wait_for_timeout(300)
            p.click('#go'); p.wait_for_timeout(25000)
            p.screenshot(path=f'.github/shots/out/{name}-{scheme}-percorso.png')
            ctx.close()
    b.close()
