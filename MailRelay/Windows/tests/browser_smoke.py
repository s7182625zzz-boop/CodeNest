"""Optional GUI regression. Uses only a temporary database and loopback server."""
import os, sys, tempfile, secrets, threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app_gui

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    mgr = app_gui.MonitorManager(root/'config.json',root/'state.json',db_path=root/'data.db',
        history_path=root/'history.json',token_dir=root/'tokens',providers_meta=app_gui.PROVIDER_META)
    server = app_gui.AppHTTPServer(('127.0.0.1',0),mgr,app_gui.MemoryLogHandler(maxlen=20),
        lambda:None,lambda:None,session_token=secrets.token_urlsafe(),ui_dir=ROOT/'ui')
    import traceback
    server_errors=[]
    def capture_error(request, address):
        server_errors.append(traceback.format_exc())
    server.handle_error=capture_error
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        for i in range(245):
            mgr.storage.insert_event({'account':'产品团队','subject':'每日报告 %03d'%i,
                'full_body':'早期记录 100% 优先' if not i else '内部测试摘要',
                'sender':'测试邮箱','filter_reason':'不在提醒时间内'})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel="msedge",headless=True)
            errors=[]
            for w,h,scheme in [(1180,790,'light'),(390,844,'dark')]:
                page=browser.new_page(viewport={'width':w,'height':h},color_scheme=scheme)
                page.set_default_timeout(4500)
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto('http://127.0.0.1:%d/'%server.server_port,wait_until='domcontentloaded')
                expect(page.locator('#homeHistoryCount')).to_have_text('245 条')
                if os.getenv('RELAY_SCREEN'):page.screenshot(animations='disabled',path=f'home{w}.png')
                page.locator('button[data-tab="history"]:visible').first.click()
                expect(page.locator('#historyRange')).to_contain_text('1–40')
                page.locator('#histNext').click()
                expect(page.locator('#historyRange')).to_contain_text('41–80')
                page.locator('#histSearch').fill('早期记录')
                expect(page.locator('#historyRange')).to_have_text('第 1–1 条，共 1 条')
                if os.getenv('RELAY_SCREEN'):page.screenshot(animations='disabled',path=f'history{w}.png')
                page.locator('#historyContainer [data-action="open-detail"]').click()
                expect(page.locator('#detailModal')).to_be_visible()
                page.keyboard.press("Escape")
                page.locator('#histClearBtn').click()
                expect(page.locator('#historyRange')).to_contain_text('245 条')
                page.locator('[data-hstatus="QUEUE"]').click()
                expect(page.locator('#historyRange')).to_have_text('没有匹配的记录')
                page.locator('button[data-tab="home"]:visible').first.click()
                expect(page.locator('#homeSpotlight .relay-step')).to_have_count(2)
                page.locator('#homeSpotlight .relay-step').first.click()
                expect(page.locator('#accountModal')).to_be_visible()
                page.keyboard.press('Escape')
                page.locator('button[data-tab="settings"]:visible').first.click()
                toggle=page.locator('#setProtectContent')
                with page.expect_response(lambda r:r.request.method=="POST" and '/api/' in r.url):
                    toggle.evaluate("el => el.click()")
                assert mgr.get_config().get('protect_content') == (w==1180)
                page.reload(wait_until="domcontentloaded")
                expect(page.locator('#homeHistoryCount')).to_have_text('245 条')
                page.locator('button[data-tab="settings"]:visible').first.click()
                if w==1180: expect(toggle).to_be_checked()
                else: expect(toggle).not_to_be_checked()
                page.close()
                print(w,scheme,'OK')
            browser.close()
            assert not errors,errors
    finally:
        server.shutdown()
        server.server_close()
        mgr.shutdown()


    assert not server_errors,server_errors
