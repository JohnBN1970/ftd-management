"""Browser smoke test using Flask's actual template and static assets."""
from threading import Thread
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from server import app

def main():
    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for width in (390, 768, 1440):
                page = browser.new_page(viewport={"width": width, "height": 900})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                assert page.request.get(f"http://127.0.0.1:{server.server_port}/static/ftd.css").ok
                assert page.locator("#login").is_visible()
                # Synthetic workspace fixtures: layout only, no authentication bypass
                # on the server and no operational data.
                page.evaluate("""() => {
                    document.querySelector('#login').hidden = true;
                    document.querySelector('#workspace').hidden = false;
                    document.querySelector('#nav').innerHTML = '<strong>Test</strong>' +
                        '<button type="button">Klanten</button>'.repeat(9);
                    document.querySelector('#data').innerHTML =
                        '<form><label>Naam<input></label><label>Adres<input></label><label>Stad<input></label></form>';
                }""")
                if width == 390:
                    assert not page.locator("#nav").is_visible()
                    page.locator("#nav-toggle").click()
                    assert page.locator("#nav").is_visible()
                else:
                    assert page.locator("#nav").is_visible()
                columns = page.locator("#data form").evaluate(
                    "(el) => getComputedStyle(el).gridTemplateColumns.split(' ').length"
                )
                assert columns == (1 if width == 390 else 2 if width == 768 else 3)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not errors, errors
                page.close()
            browser.close()
    finally:
        server.shutdown()

if __name__ == "__main__":
    main()
