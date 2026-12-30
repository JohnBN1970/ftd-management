"""Browser smoke test using Flask's actual template and static assets."""
from threading import Thread
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
import tempfile
from pathlib import Path
import server as ftd
from werkzeug.security import generate_password_hash
from server import app

def choose_hours_option(page, caption, value):
    # Exercise the actual visible dropdown, not the underlying native select.
    picker = page.locator(f'[data-hours-search="{caption}"]')
    trigger = picker.locator('.relation-picker-trigger')
    trigger.wait_for(state='visible')
    select = page.locator('select').and_(page.get_by_label(caption, exact=True))
    label = select.locator(f'option[value="{value}"]').inner_text()
    trigger.click()
    search = picker.get_by_role('searchbox')
    search.fill('onbekende zoekterm xyz')
    picker.get_by_text('Geen overeenkomsten.', exact=True).wait_for()
    search.fill(label.lower())
    picker.get_by_role('button', name=label, exact=True).click()
    assert select.input_value() == str(value)
    assert label in trigger.inner_text()

def main():
    temp = tempfile.TemporaryDirectory()
    ftd.DB = str(Path(temp.name) / 'responsive.sqlite')
    ftd.init()
    with ftd.db() as conn:
        conn.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)', ('browser-test', generate_password_hash('local-test-password'), 'directie'))
    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for width in (390, 768, 1440):
                page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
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
                field = page.locator('#data input').first
                assert field.evaluate("(e) => getComputedStyle(e).borderRadius") == '9px'
                field.focus()
                assert field.evaluate("(e) => getComputedStyle(e).borderTopColor") == 'rgb(166, 38, 136)'
                field.evaluate("(e) => { e.disabled = true }")
                assert field.evaluate("(e) => getComputedStyle(e).cursor") == 'not-allowed'

                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not errors, errors
                page.reload()
                page.locator('#login input[name=name]').fill('browser-test')
                page.locator('#login input[name=password]').fill('local-test-password')
                page.locator('#login button').click()
                page.locator('#workspace').wait_for(state='visible')
                if width == 390:
                    notice=page.locator('#release-dialog')
                    notice.wait_for(state='visible')
                    assert notice.get_by_text('Wat is er nieuw in FTD?',exact=True).is_visible()
                    notice.get_by_role('button',name='Begrepen',exact=True).click()
                    notice.wait_for(state='detached')
                else:
                    page.get_by_role('heading',name='Openstaande taken',exact=True).wait_for()
                    assert page.locator('#release-dialog').count()==0
                for module in ('Klanten','Contactpersonen','Werken','Medewerkers','Jaarplanning','Uren','Facturatie','Debiteuren','Dashboard'):
                    if width == 390 and not page.locator('#nav').is_visible():
                        page.locator('#nav-toggle').click()
                    page.locator('#nav').get_by_role('button', name=module, exact=True).click()
                    page.wait_for_function("(name) => document.querySelector('#heading').textContent === name", arg=module)
                    page.wait_for_timeout(300)
                    assert not page.locator('#error').inner_text(), (module, page.locator('#error').inner_text())
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (module, width)
                    assert not errors, (module, errors)
                # Actual invoice UI with isolated transport fixtures; backend
                # transaction and duplicate prevention are tested separately.
                if not page.locator('#nav').is_visible():
                    page.locator('#nav-toggle').click()
                saved_drafts = []
                issued_payloads = []
                pdf_requests = []
                def invoice_route(route):
                    from urllib.parse import urlparse
                    req = route.request
                    path = urlparse(req.url).path
                    if path == '/works':
                        route.fulfill(json=[{'id': 1, 'name': 'Testwerk'}])
                    elif path == '/customers':
                        route.fulfill(json={'customers': [{'id': 1, 'name': 'Testklant'}, {'id': 2, 'name': 'Andere klant'}], 'contacts': [], 'links': [{'work': 1, 'customer': 1}]})
                    elif path == '/billing/settings':
                        route.fulfill(json=[{'work': 1, 'customer': 'Testklant', 'vat': '21', 'g_percent': 0, 'term': 30}])
                    elif path == '/invoices/drafts' and req.method == 'POST':
                        data = dict(req.post_data_json)
                        ident = data.pop('id', len(saved_drafts) + 1)
                        saved_drafts[:] = [d for d in saved_drafts if d['id'] != ident]
                        saved_drafts.append(dict(data, id=ident, archived=0, issued_number=None))
                        route.fulfill(json={'id': ident})
                    elif path == '/invoices/drafts':
                        route.fulfill(json=saved_drafts)
                    elif path == '/invoices/manual':
                        data = req.post_data_json
                        issued_payloads.append(data)
                        number = f'TEST{len(issued_payloads):03d}'
                        draft = next(d for d in saved_drafts if d['id'] == data['draft_id'])
                        assert not draft['archived']
                        draft.update(archived=1, issued_number=number)
                        route.fulfill(status=201, json={'number': number})
                    elif path == '/invoices' and req.method == 'GET':
                        route.fulfill(json=[dict(number=f'TEST{i:03d}',customer='Testklant',kind='overig',issued='2026-12-10',term=30,lines=[{'description':'Montage','amount_cents':10000}],net_cents=10000,vat_cents=2100,total_cents=12100) for i in range(1,len(issued_payloads)+1)])
                    elif path == '/finance/ledger':
                        route.fulfill(json=[dict(number='TEST001',customer='Testklant',issued='2026-12-10',due='2027-01-09',net_cents=10000,total_cents=12100,paid_cents=0,open_cents=12100,regular_open_cents=12100,g_open_cents=0,status='open')])
                    elif path.endswith('/documents/invoice'):
                        pdf_requests.append(path)
                        if 'TEST002' in path and pdf_requests.count(path) == 1:
                            route.fulfill(status=503, json={'error': 'PDF tijdelijk onbereikbaar'})
                        else:
                            route.fulfill(content_type='application/pdf', body=b'%PDF-1.4\n%%EOF\n')
                    else:
                        route.continue_()
                invoice_pattern = '**/*'
                page.route(invoice_pattern, invoice_route)
                page.locator('#nav').get_by_role('button', name='Facturatie', exact=True).click()
                editor = page.locator('.invoice-editor')
                page.get_by_role('heading',name='Conceptfacturen',exact=True).wait_for()
                assert not editor.is_visible()
                page.get_by_role('button',name='Nieuw',exact=True).click()
                editor.wait_for()
                search = editor.get_by_label('Klant zoeken', exact=True)
                search.fill('Andere')
                from playwright.sync_api import expect
                expect(editor.get_by_label('Klant uit klantenbestand', exact=True).locator('option[value="2"]')).to_have_count(1)
                assert search.evaluate("(e) => !!(e.compareDocumentPosition(document.querySelector('.invoice-lines')) & Node.DOCUMENT_POSITION_FOLLOWING)")
                search.fill('')
                editor.get_by_label('Soort factuur', exact=True).select_option('overig')
                editor.get_by_placeholder('Omschrijving').fill('Montage')
                editor.get_by_label('Tarief', exact=True).fill('100')
                page.get_by_role('button', name='Concept opslaan', exact=True).click()
                page.get_by_text('Concept 1 opgeslagen', exact=True).wait_for()
                assert editor.get_by_placeholder('Omschrijving').input_value() == 'Montage'
                page.once('dialog', lambda dialog: dialog.accept())
                with page.expect_download() as downloaded:
                    editor.get_by_role('button', name='Factuur maken', exact=True).click()
                assert downloaded.value.suggested_filename == 'Factuur-TEST001.pdf'
                page.get_by_text('Factuur TEST001 definitief aangemaakt.', exact=False).wait_for()
                assert issued_payloads[0]['draft_id'] == 1
                assert issued_payloads[0]['expected_draft']['lines'][0]['description'] == 'Montage'
                page.get_by_role('button', name='Nieuw', exact=True).click()
                editor.get_by_placeholder('Omschrijving').fill('Directe factuur')
                editor.get_by_label('Tarief', exact=True).fill('50')
                page.once('dialog', lambda dialog: dialog.accept())
                editor.get_by_role('button', name='Factuur maken', exact=True).click()
                page.get_by_text('Factuur TEST002 definitief aangemaakt.', exact=False).wait_for()
                assert len(issued_payloads) == 2
                assert issued_payloads[1]['draft_id'] == 2
                page.get_by_text('Factuur is definitief opgeslagen. PDF downloaden mislukt:', exact=False).wait_for()
                with page.expect_download() as retry:
                    page.get_by_role('button', name='Download factuur-PDF', exact=True).click()
                assert retry.value.suggested_filename == 'Factuur-TEST002.pdf'
                assert len(issued_payloads) == 2
                assert len(pdf_requests) == 3
                if not page.locator('#nav').is_visible():
                    page.locator('#nav-toggle').click()
                page.locator('#nav').get_by_role('button',name='Debiteuren',exact=True).click()
                page.get_by_role('columnheader',name='Factuurnummer',exact=True).wait_for()
                page.get_by_role('button',name='Te factureren',exact=True).click()
                page.get_by_role('heading',name='Te factureren per werk en week',exact=True).wait_for()
                assert page.get_by_role('columnheader',name='Status / blokkade',exact=True).is_visible()
                page.get_by_role('button',name='Concepten',exact=True).click()
                page.get_by_role('heading',name='Conceptfacturen',exact=True).wait_for()
                page.get_by_role('button',name='Gefactureerd',exact=True).click()
                page.get_by_role('button',name='Openen',exact=True).click()
                detail = page.locator('.invoice-detail')
                detail.get_by_role('heading',name='Factuur TEST001',exact=True).wait_for()
                assert detail.get_by_text('Montage',exact=True).is_visible()
                assert detail.get_by_role('button',name='Bewerken / corrigeren',exact=True).is_visible()
                assert detail.get_by_role('button',name='Verwijderen / crediteren',exact=True).is_visible()
                detail.get_by_role('button',name='PDF inzien',exact=True).click()
                expect(detail.locator('iframe')).to_have_attribute('title','Factuur-PDF TEST001')
                detail.get_by_role('button',name='Sluiten',exact=True).click()
                page.get_by_role('button',name='Betaling boeken',exact=True).click()
                assert page.get_by_label('Factuurnummer',exact=True).input_value() == 'TEST001'
                page.get_by_role('button',name='Annuleren',exact=True).click()
                page.unroute(invoice_pattern, invoice_route)
                assert not errors, errors
                # Expenses must replace the invoice workspace, not overlay it.
                for module in ('Facturatie','Declaraties'):
                    if not page.locator('#nav').is_visible():
                        page.locator('#nav-toggle').click()
                    page.locator('#nav').get_by_role('button',name=module,exact=True).click()
                    page.wait_for_function("(name) => document.querySelector('#heading').textContent === name",arg='Projectdeclaraties' if module=='Declaraties' else module)
                panel=page.locator('#data > #expense-panel')
                panel.wait_for()
                assert page.locator('.invoice-editor').count()==0
                assert page.locator('#actions').inner_text()==''
                assert panel.evaluate("(e) => getComputedStyle(e).position !== 'fixed'")
                page.wait_for_function("document.querySelectorAll('#expense-panel .expense-grid > .dashboard-card').length === 5")
                assert panel.locator('.expense-grid > .dashboard-card').count()==5
                assert page.locator('link[href="/static/expenses.css"]').count()==0
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                panel.get_by_role('button',name='+ Nieuwe declaratie',exact=True).click()
                form = panel.locator('.expense-form')
                form.wait_for()
                assert form.evaluate("(e) => e.getBoundingClientRect().width >= e.parentElement.clientWidth - 2"), width
                assert form.locator('.expense-receipt-workspace').evaluate(
                    "(e) => getComputedStyle(e).gridTemplateColumns.split(' ').length"
                ) == (1 if width < 768 else 2), width
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
                panel.get_by_role('button',name='Sluiten',exact=True).click()
                page.wait_for_function("document.querySelector('#heading').textContent === 'Facturatie'")
                assert page.locator('#expense-panel').count()==0
                if not page.locator('#nav').is_visible():
                    page.locator('#nav-toggle').click()
                page.locator('#nav').get_by_role('button',name='Dashboard',exact=True).click()
                tasks_tab = page.get_by_role('button', name='Openstaande taken & agenda', exact=True)
                page.get_by_role('button', name='Openstaande taken & agenda', exact=True, pressed=True).wait_for()
                assert tasks_tab.get_attribute('aria-pressed') == 'true'
                assert page.get_by_role('heading', name='Openstaande taken', exact=True).is_visible()
                assert page.get_by_role('heading', name='Agenda · komende 14 dagen', exact=True).is_visible()
                year = page.get_by_label('Dashboardjaar', exact=True)
                assert not year.is_visible()
                finance_tab = page.get_by_role('button', name='Financieel dashboard', exact=True)
                finance_tab.click()
                year.wait_for()
                assert finance_tab.get_attribute('aria-pressed') == 'true'
                assert page.get_by_text('Voorlopig resultaat (indicatief)', exact=True).is_visible()
                assert page.locator('#dashboard-project-results').is_visible()
                assert not page.get_by_role('heading', name='Openstaande taken', exact=True).is_visible()
                assert year.locator('option').count() == 2
                assert page.locator('.compact-chart').count() >= 6
                assert page.locator('.chart-empty').count() >= 1
                assert page.locator('#data details[open]').count() == 0
                year.select_option(index=1)
                page.get_by_label('Dashboardperiode', exact=True).select_option('w1')
                assert page.locator('.compact-chart').count() >= 6
                page.get_by_text('Urenvoortgang per werk', exact=True).click()
                assert page.get_by_text('Geen werkgegevens beschikbaar', exact=True).is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not errors, errors
                # Exercise real chart rendering with synthetic API response data.
                page.route('**/finance/dashboard', lambda route: route.fulfill(json={
                    **route.fetch().json(),
                    'paid_cents': 10000, 'open_cents': 5000, 'overdue_cents': 2000
                }))
                page.get_by_role('button', name='Vernieuwen', exact=True).click()
                page.locator('.compact-chart svg circle').first.wait_for()
                assert page.locator('.compact-chart svg circle').count() >= 3
                assert not errors, errors
                page.unroute('**/finance/dashboard')
                assert not page.locator('#nav').get_by_role('button',name='Beheer',exact=True).count()
                page.locator('#manage-toggle').click()
                page.wait_for_function("document.querySelector('#heading').textContent === 'Beheer'")
                page.locator('#management-work-billing').wait_for()
                assert not page.locator('#management-tariffs details').get_attribute('open')
                assert page.get_by_text('Historische algemene jaartarieven (alleen lezen)',exact=True).is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if width == 1440:
                    with ftd.db() as conn:
                        conn.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(90,'Beheer testpersoon',25,50)")
                        conn.execute("INSERT INTO works(id,name) VALUES(90,'Beheer testwerk')")
                    page.locator('#manage-toggle').click()
                    rate=page.get_by_label('Verkooptarief Beheer testpersoon',exact=True)
                    rate.wait_for()
                    assert rate.input_value()==''
                    assert page.get_by_label('Opslagtarief Beheer testpersoon',exact=True).input_value()=='50'
                    rate.fill('57.50')
                    with page.expect_response(lambda r: '/people/manage' in r.url and r.request.method=='POST') as saved:
                        page.locator('#management-tariffs').get_by_role('button',name='Tarieven opslaan',exact=True).click()
                    assert saved.value.ok
                    page.get_by_text('Beheer testpersoon · tarieven opgeslagen',exact=False).wait_for()
                    with ftd.db() as conn:
                        assert conn.execute('SELECT verkoop FROM people WHERE id=90').fetchone()[0]==50
                        assert conn.execute('SELECT rate_cents FROM employee_sales_rates WHERE person=90').fetchone()[0]==5750
                    project_rate=page.get_by_label('Projectverkooptarief Beheer testwerk',exact=True)
                    project_rate.fill('62.50')
                    with page.expect_response(lambda r:r.url.endswith('/works/sales-rates') and r.request.method=='POST') as saved:
                        page.locator('#management-project-tariffs').get_by_role('button',name='Projecttarief opslaan',exact=True).click()
                    assert saved.value.ok
                    with ftd.db() as conn:
                        assert conn.execute('SELECT rate_cents FROM work_sales_rates WHERE work=90').fetchone()[0]==6250
                    page.locator('#management-work-billing').get_by_role('button',name='Facturatiemethode instellen',exact=True).click()
                    page.get_by_label('Facturatiemethode',exact=True).wait_for()
                    assert page.locator('select').and_(page.get_by_label('Werk',exact=True)).input_value()=='90'
                    page.get_by_role('button',name='Terug naar werken',exact=True).click()
                    page.wait_for_function("document.querySelector('#heading').textContent === 'Werken'")
                    work_row=page.get_by_role('row').filter(has_text='Beheer testwerk')
                    work_row.get_by_role('button',name='Prijsafspraken',exact=True).click()
                    pricing=page.locator('#project-pricing')
                    pricing.get_by_label('Projectfacturatiemethode',exact=True).select_option('gemengd')
                    pricing.get_by_label('Projectprijs excl. btw',exact=True).fill('12500')
                    pricing.get_by_label('Projecttermijnen in procenten',exact=True).fill('40;60')
                    with page.expect_response(lambda r:r.url.endswith('/billing/contracts') and r.request.method=='POST') as saved:
                        pricing.get_by_role('button',name='Projectprijs opslaan',exact=True).click()
                    assert saved.value.status==201
                    work_row.get_by_text('€ 12.500,00',exact=True).wait_for()
                    pricing.get_by_label('Projectuurtarief excl. btw',exact=True).fill('65.00')
                    with page.expect_response(lambda r:r.url.endswith('/works/sales-rates') and r.request.method=='POST') as saved:
                        pricing.get_by_role('button',name='Uurtarief opslaan',exact=True).click()
                    assert saved.value.ok
                    work_row.get_by_text('€ 65,00',exact=True).wait_for()
                    pricing.get_by_label('Projectprijs excl. btw',exact=True).fill('13500')
                    with page.expect_response(lambda r:'/billing/contracts/' in r.url and r.url.endswith('/edit') and r.request.method=='POST') as saved:
                        pricing.get_by_role('button',name='Projectprijs opslaan',exact=True).click()
                    assert saved.value.ok
                    work_row.get_by_text('€ 13.500,00',exact=True).wait_for()
                    work_row.get_by_role('button',name='Marge bekijken',exact=True).click()
                    result=page.locator('#project-result')
                    result.get_by_role('heading',name='Projectresultaat · Beheer testwerk',exact=True).wait_for()
                    assert result.get_by_role('columnheader',name='Marge',exact=True).is_visible()
                    with ftd.db() as conn:
                        assert tuple(conn.execute('SELECT mode,fixed_price_cents FROM billing_contracts WHERE work=90').fetchone())==('gemengd',1350000)
                        assert conn.execute('SELECT rate_cents FROM work_sales_rates WHERE work=90').fetchone()[0]==6500
                        assert [r[0] for r in conn.execute('SELECT basis_points FROM billing_milestones WHERE contract_id=(SELECT id FROM billing_contracts WHERE work=90) ORDER BY sequence')]==[4000,6000]
                        conn.execute('DELETE FROM billing_milestones WHERE contract_id=(SELECT id FROM billing_contracts WHERE work=90)')
                        conn.execute('DELETE FROM billing_contracts WHERE work=90')
                    # Isolate these management fixtures from the subsequent supervisor
                    # tests, which deliberately use a single employee and work.
                    with ftd.db() as conn:
                        conn.execute("DELETE FROM people WHERE id=90 AND name='Beheer testpersoon'")
                        conn.execute("DELETE FROM works WHERE id=90 AND name='Beheer testwerk'")
                    page.locator('#manage-toggle').click()
                    page.locator('#management-tariffs').wait_for()
                assert not errors, errors
                page.locator('#profile-toggle').click()
                assert page.locator('#profile-panel').is_visible()
                assert page.locator('#profile-name').inner_text() == 'browser-test'
                page.keyboard.press('Escape')
                assert not page.locator('#profile-panel').is_visible()
                for module, action in (('Klanten','Nieuwe klant'),('Contactpersonen','Nieuwe contactpersoon')):
                    if width == 390 and not page.locator('#nav').is_visible():
                        page.locator('#nav-toggle').click()
                    page.locator('#nav').get_by_role('button', name=module, exact=True).click()
                    page.locator('#actions').get_by_role('button', name=action, exact=True).wait_for()
                    assert not page.locator('#data form:visible').count()
                    page.locator('#actions').get_by_role('button', name=action, exact=True).click()
                    assert page.locator('#data form:visible').count()==1
                    if module=='Klanten':
                        page.get_by_role('button',name='Financieel',exact=True).click()
                        assert page.get_by_text('Betaaltermijn',exact=True).is_visible()
                        page.get_by_role('button',name='Algemeen',exact=True).click()
                    else:
                        picker=page.locator('.contact-editor .relation-picker')
                        trigger=picker.locator('.relation-picker-trigger')
                        assert picker.locator('.relation-picker-popup').is_hidden()
                        trigger.click()
                        search=picker.get_by_label('Bedrijf zoeken',exact=True)
                        expect(search).to_be_focused()
                        assert picker.locator('.relation-picker-option').first.inner_text()=='+ Nieuw bedrijf aanmaken'
                        search.fill('onbekend-bedrijf-999')
                        assert picker.locator('.relation-picker-option').first.inner_text()=='+ Nieuw bedrijf aanmaken'
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        search.press('Escape')
                        assert picker.locator('.relation-picker-popup').is_hidden()
                        expect(trigger).to_be_focused()
                    page.get_by_role('button',name='Annuleren',exact=True).click()
                    assert not page.locator('#data form:visible').count()
                    assert not errors, errors
                if width==1440:
                    # Real API and database: create company from contact, then add
                    # another new contact and an existing contact from that company.
                    page.locator('#actions').get_by_role('button',name='Nieuwe contactpersoon',exact=True).click()
                    editor=page.locator('.contact-editor')
                    editor.get_by_label('Naam',exact=True).fill('Contact A')
                    editor.locator('.relation-picker-trigger').click()
                    editor.get_by_role('button',name='+ Nieuw bedrijf aanmaken',exact=True).click()
                    editor.get_by_label('Bedrijfsnaam',exact=True).fill('Contacttest BV')
                    editor.get_by_label('Functie',exact=True).fill('Administratie')
                    editor.get_by_label('Rol',exact=True).select_option('billing')
                    editor.get_by_role('button',name='Contactpersoon opslaan',exact=True).click()
                    editor.get_by_text('Contactpersoon en bedrijfskoppeling opgeslagen.',exact=True).wait_for()
                    editor.get_by_text('Contacttest BV · Administratie · Facturatie',exact=True).wait_for()
                    with ftd.db() as conn:
                        from customer_register import save_independent_contact
                        standalone=save_independent_contact(conn,{'name':'Contact C'},'test')
                        company_id=conn.execute("SELECT id FROM customers WHERE name='Contacttest BV'").fetchone()[0]
                    page.locator('#nav').get_by_role('button',name='Klanten',exact=True).click()
                    page.locator('.customer-list > div').filter(has_text='Contacttest BV').get_by_role('button',name='Bewerken',exact=True).click()
                    page.locator('#data .customer-tabs').get_by_role('button',name='Contactpersonen',exact=True).click()
                    page.get_by_role('heading',name='Gekoppelde contactpersonen (1)',exact=True).wait_for()
                    picker=page.locator('.contact-link-form .relation-picker')
                    picker.locator('.relation-picker-trigger').click()
                    assert picker.locator('.relation-picker-option').first.inner_text()=='+ Nieuwe contactpersoon aanmaken'
                    picker.get_by_role('button',name='+ Nieuwe contactpersoon aanmaken',exact=True).click()
                    link_form=page.locator('.contact-link-form')
                    assert page.locator('#heading').inner_text()=='Klanten'
                    link_form.get_by_label('Naam',exact=True).fill('Contact B')
                    link_form.get_by_label('Functie',exact=True).fill('Projectleider')
                    link_form.get_by_label('Rol',exact=True).select_option('project')
                    link_form.get_by_role('button',name='Contactpersoon opslaan',exact=True).click()
                    page.get_by_role('heading',name='Gekoppelde contactpersonen (2)',exact=True).wait_for()
                    picker.locator('.relation-picker-trigger').click()
                    picker.get_by_label('Contactpersoon zoeken',exact=True).fill('Contact C')
                    assert picker.locator('.relation-picker-option').first.inner_text()=='+ Nieuwe contactpersoon aanmaken'
                    assert picker.locator('[data-kind=record]').count()==1
                    picker.get_by_role('button',name='Contact C',exact=True).click()
                    link_form.get_by_role('button',name='Contactpersoon koppelen',exact=True).click()
                    page.get_by_role('heading',name='Gekoppelde contactpersonen (3)',exact=True).wait_for()
                    assert page.locator('.customer-contact-row').count()==3
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    with ftd.db() as conn:
                        assert conn.execute('SELECT COUNT(*) FROM contact_customer_links WHERE customer=?',(company_id,)).fetchone()[0]==3
                        assert conn.execute('SELECT COUNT(*) FROM customer_contacts WHERE customer=?',(company_id,)).fetchone()[0]==3
                    # Direct existing-company choice from a new contact, without a mode switch.
                    page.locator('#nav').get_by_role('button',name='Contactpersonen',exact=True).click()
                    page.locator('#actions').get_by_role('button',name='Nieuwe contactpersoon',exact=True).click()
                    editor.get_by_label('Naam',exact=True).fill('Contact D')
                    picker=editor.locator('.relation-picker')
                    picker.locator('.relation-picker-trigger').click()
                    picker.get_by_label('Bedrijf zoeken',exact=True).fill('Contacttest')
                    assert picker.locator('.relation-picker-option').first.inner_text()=='+ Nieuw bedrijf aanmaken'
                    picker.get_by_role('button',name='Contacttest BV',exact=True).click()
                    assert editor.get_by_label('Bedrijfsnaam',exact=True).is_hidden()
                    editor.get_by_role('button',name='Contactpersoon opslaan',exact=True).click()
                    editor.get_by_text('Contactpersoon en bedrijfskoppeling opgeslagen.',exact=True).wait_for()
                    with ftd.db() as conn:
                        assert conn.execute('SELECT COUNT(*) FROM contact_customer_links WHERE customer=?',(company_id,)).fetchone()[0]==4
                    assert not errors, errors
                page.locator('#profile-toggle').click()
                page.locator('#profile-logout').click()
                page.locator('#login').wait_for(state='visible')
                assert not page.locator('#header-tools').is_visible()
                assert not errors, errors
                page.close()
            with ftd.db() as conn:
                from employee_scope import save
                conn.execute("INSERT INTO users(name,password,role) VALUES(?,?,?)",('supervisor-test',generate_password_hash('local-test-password'),'uitvoerder'))
                conn.execute("INSERT INTO people(id,name) VALUES(101,'Test medewerker')")
                conn.execute("INSERT INTO works(id,name) VALUES(101,'Test werk')")
                conn.execute("INSERT INTO work_access VALUES('supervisor-test',101)")
                save(conn,'supervisor-test','all',[])
                # Deliberately no assignments: actual hours must not depend on planning.
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator('#login input[name=name]').fill('supervisor-test')
            page.locator('#login input[name=password]').fill('local-test-password')
            page.locator('#login button').click()
            page.locator('#workspace').wait_for(state='visible')
            notice=page.locator('#release-dialog')
            notice.wait_for(state='visible')
            assert notice.get_by_text('Projectprijs en projectuurtarief zijn rechtstreeks bij Werken in te stellen.',exact=True).count()==0
            notice.get_by_role('button',name='Begrepen',exact=True).click()
            notice.wait_for(state='detached')
            page.get_by_role('heading',name='Mijn taken',exact=True).wait_for()
            assert not page.locator('#nav').get_by_role('button',name='Werken',exact=True).count()
            assert not page.locator('#nav').get_by_role('button',name='Medewerkers',exact=True).count()
            assert not page.locator('#nav').get_by_role('button',name='Medewerkersbeheer',exact=True).count()
            page.locator('#nav').get_by_role('button',name='Uren',exact=True).click()
            page.get_by_label('Weergave',exact=True).wait_for()
            assert page.get_by_label('Weergave',exact=True).input_value()=='work'
            assert page.get_by_label('Weergave',exact=True).locator('option[value=work]').inner_text()=='Per project'
            choose_hours_option(page, 'Werk', '101')
            page.locator('#data .relation-picker').nth(1).locator('.relation-picker-trigger').wait_for()
            page.get_by_label('Jaar',exact=True).wait_for()
            page.get_by_label('Jaar',exact=True).select_option('2026')
            page.get_by_label('Weeknummer',exact=True).select_option('53')
            page.get_by_text('Week 53 (2026) · Week open',exact=True).wait_for()
            page.get_by_role('button',name='Dag indienen',exact=True).click()
            calendar=page.get_by_role('dialog',name='Dag indienen')
            assert calendar.get_by_role('button',name='Maandag 28-12-2026 – Geen open uren').is_disabled()
            assert calendar.get_by_role('button',name='Zondag 03-01-2027 – Geen open uren').is_disabled()
            calendar.get_by_role('button',name='Annuleren').click()
            if page.get_by_label('Jaar',exact=True).input_value()!='2027':
                page.get_by_label('Jaar',exact=True).select_option('2027')
            if page.get_by_label('Weeknummer',exact=True).input_value()!='1':
                page.get_by_label('Weeknummer',exact=True).select_option('1')
            employee_picker=page.locator('#data .relation-picker').nth(0)
            employee_picker.locator('.relation-picker-trigger').click()
            employee_picker.get_by_role('searchbox',name='Medewerker zoeken').fill('onbekend')
            employee_picker.get_by_text('Geen overeenkomsten.',exact=True).wait_for()
            employee_picker.get_by_role('searchbox',name='Medewerker zoeken').fill('medewerker')
            employee_picker.get_by_role('button',name='Test medewerker',exact=True).click()
            work_picker=page.locator('#data .relation-picker').nth(1)
            assert work_picker.locator('.relation-picker-trigger').is_disabled()
            assert 'Test werk' in work_picker.locator('.relation-picker-trigger').inner_text()
            page.get_by_role('button',name='+ Toevoegen',exact=True).click()
            field=page.get_by_label('Werkelijke uren 2027-01-05',exact=True)
            field.wait_for()
            assert field.is_enabled()
            field.fill('7')
            page.keyboard.press('Tab')
            page.wait_for_function("() => document.querySelector('[aria-label=\"Werkelijke uren 2027-01-05\"]')?.value === '7'")
            next_field=page.get_by_label('Werkelijke uren 2027-01-06',exact=True)
            assert next_field.evaluate("(el) => document.activeElement === el")
            next_field.fill('6')
            page.keyboard.press('Tab')
            third_field=page.get_by_label('Werkelijke uren 2027-01-07',exact=True)
            assert third_field.evaluate("(el) => document.activeElement === el")
            third_field.fill('5')
            page.keyboard.press('Shift+Tab')
            assert next_field.evaluate("(el) => document.activeElement === el")
            page.wait_for_function("() => ['05','06','07'].every(d => document.querySelector('[aria-label=\"Werkelijke uren 2027-01-'+d+'\"]')?.title === 'Opgeslagen')")
            assert next_field.evaluate("(el) => document.activeElement === el")
            with ftd.db() as conn:
                assert [r[0] for r in conn.execute("SELECT hours FROM hours WHERE person=101 AND work=101 AND day BETWEEN '2027-01-05' AND '2027-01-07' ORDER BY day")]==[7,6,5]
            page.set_viewport_size({"width":390,"height":844})
            page.get_by_role('button',name='Dag indienen',exact=True).click()
            calendar=page.get_by_role('dialog',name='Dag indienen')
            calendar.wait_for()
            assert calendar.locator('.hours-day-choices button').count()==7
            assert calendar.bounding_box()['width']<=390
            assert calendar.get_by_role('button',name='Maandag 04-01-2027 – Geen open uren').is_disabled()
            assert calendar.get_by_role('button',name='Zondag 10-01-2027 – Geen open uren').is_disabled()
            calendar.get_by_role('button',name='Annuleren').click()
            assert calendar.is_hidden()
            page.get_by_role('button',name='Dag indienen',exact=True).click()
            calendar.get_by_role('button',name='Dinsdag 05-01-2027 – 7 uur indienen').click()
            page.set_viewport_size({"width":1440,"height":900})
            page.get_by_label('Werkelijke uren 2027-01-05',exact=True).wait_for()
            page.wait_for_function("() => document.querySelector('[aria-label=\"Werkelijke uren 2027-01-05\"]')?.disabled === true")
            with ftd.db() as conn:
                assert [tuple(r) for r in conn.execute("SELECT day,status FROM hours WHERE person=101 AND work=101 ORDER BY day")]==[('2027-01-05','submitted'),('2027-01-06','open'),('2027-01-07','open')]
            page.once('dialog',lambda dialog: dialog.accept())
            page.get_by_role('button',name='Week indienen',exact=True).click()
            page.wait_for_timeout(500)
            with ftd.db() as conn:
                assert conn.execute("SELECT status FROM hours WHERE person=101 AND work=101 AND day='2027-01-05'").fetchone()[0]=='submitted'
            assert not page.get_by_role('button',name='Uur vrijgeven',exact=True).count()
            page.get_by_label('Weergave',exact=True).select_option('person')
            assert page.get_by_label('Weeknummer',exact=True).input_value()=='1'
            page.get_by_label('Weergave',exact=True).wait_for()
            assert page.get_by_label('Weergave',exact=True).input_value()=='person'
            work_picker=page.locator('#data .relation-picker').nth(1)
            work_picker.locator('.relation-picker-trigger').click()
            work_picker.get_by_role('searchbox',name='Werk zoeken').fill('onbekend')
            work_picker.get_by_text('Geen overeenkomsten.',exact=True).wait_for()
            work_picker.get_by_role('searchbox',name='Werk zoeken').fill('test werk')
            work_picker.get_by_role('button',name='Test werk',exact=True).click()
            if page.get_by_label('Weeknummer',exact=True).input_value()!='1':
                page.get_by_label('Weeknummer',exact=True).select_option('1')
            choose_hours_option(page, 'Medewerker', '101')
            page.get_by_label('Werkelijke uren 2027-01-05',exact=True).wait_for()
            assert page.get_by_label('Werkelijke uren 2027-01-05',exact=True).input_value()=='7'
            page.get_by_label('Weeknummer',exact=True).select_option('2')
            page.wait_for_timeout(300)
            page.once('dialog',lambda dialog: dialog.accept())
            page.get_by_role('button',name='Vorige week kopiëren',exact=True).click()
            page.wait_for_timeout(500)
            with ftd.db() as conn:
                copied=conn.execute("SELECT hours,status FROM hours WHERE person=101 AND work=101 AND day='2027-01-12'").fetchone()
                assert copied and tuple(copied)==(7,'open')
            page.get_by_label('Weergave',exact=True).select_option('work')
            choose_hours_option(page, 'Werk', '101')
            assert page.get_by_label('Werkelijke uren 2027-01-12',exact=True).input_value()=='7'
            page.locator('#nav').get_by_role('button',name='Dashboard',exact=True).click()
            page.get_by_label('Weekoverzicht').select_option('2027-01-11')
            page.get_by_role('button',name='Uren bekijken / boeken',exact=True).click()
            page.get_by_label('Werkelijke uren 2027-01-12',exact=True).wait_for()
            assert page.get_by_label('Weeknummer',exact=True).input_value()=='2'
            assert page.get_by_label('Werkelijke uren 2027-01-12',exact=True).input_value()=='7'

            page.locator('#nav').get_by_role('button',name='Declaraties',exact=True).click()
            panel=page.locator('#expense-panel')
            panel.get_by_role('button',name='+ Nieuwe declaratie',exact=True).click()
            panel.get_by_label('Project',exact=True).select_option('101')
            panel.get_by_label('Omschrijving',exact=True).fill('Parkeren browsertest')
            panel.get_by_label('Bedrag inclusief btw (€)',exact=True).fill('12.50')
            panel.get_by_label('Bon fotograferen of toevoegen',exact=True).set_input_files({
                'name':'bon.pdf','mimeType':'application/pdf','buffer':b'%PDF-1.4 test'
            })
            page.route('**/expenses/ocr', lambda route: route.fulfill(json={
                'supplier':'OCR testwinkel','day':'2025-12-09','total_cents':1250,
                'vat_cents':217,'review_required':True
            }))
            assert not panel.get_by_role('button',name='Bon uitlezen',exact=True).count()
            panel.get_by_label('Bon fotograferen of toevoegen',exact=True).set_input_files({'name':'bon.pdf','mimeType':'application/pdf','buffer':b'%PDF-1.4 test'})
            pdf_preview = panel.locator('.expense-receipt-preview iframe')
            pdf_preview.wait_for()
            assert pdf_preview.get_attribute('src').endswith('#view=FitH&zoom=page-width')
            assert panel.locator('.expense-dropzone').evaluate("(e) => e.getBoundingClientRect().height <= 70")
            from playwright.sync_api import expect
            expect(panel.get_by_label('Leverancier / locatie',exact=True)).to_have_value('OCR testwinkel')
            expect(panel.get_by_label('Btw-bedrag volgens bon (€)',exact=True)).to_have_value('2.17')
            review=panel.get_by_label('Ik heb de herkende bongegevens gecontroleerd',exact=True)
            expect(review).to_be_visible()
            assert not review.is_checked()
            assert review.evaluate("(e) => e.getBoundingClientRect().left < e.parentElement.querySelector('span').getBoundingClientRect().left")
            panel.get_by_role('button',name='Indienen',exact=True).click()
            with ftd.db() as conn:
                assert not conn.execute("SELECT 1 FROM expenses WHERE description='Parkeren browsertest'").fetchone()
            review.check()
            page.unroute('**/expenses/ocr')
            panel.get_by_role('button',name='Indienen',exact=True).click()
            panel.get_by_text('Parkeren browsertest',exact=True).wait_for()
            with ftd.db() as conn:
                assert conn.execute("SELECT status FROM expenses WHERE description='Parkeren browsertest'").fetchone()[0]=='submitted'
            page.close()
            page=browser.new_page(viewport={"width":390,"height":900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator('#login input[name=name]').fill('browser-test')
            page.locator('#login input[name=password]').fill('local-test-password')
            page.locator('#login button').click()
            page.locator('#workspace').wait_for(state='visible')
            if not page.locator('#nav').is_visible():
                page.locator('#nav-toggle').click()
            page.locator('#nav').get_by_role('button',name='Declaraties',exact=True).click()
            panel=page.locator('#expense-panel')
            record=panel.locator('.dashboard-panel').filter(has_text='Parkeren browsertest')
            page.once('dialog',lambda dialog: dialog.accept())
            record.get_by_role('button',name='Goedkeuren',exact=True).click()
            record.get_by_role('button',name='Betaald registreren',exact=True).wait_for()
            with ftd.db() as conn:
                assert conn.execute("SELECT status FROM expenses WHERE description='Parkeren browsertest'").fetchone()[0]=='approved'
            # Approve one previously submitted hour through the real endpoint.
            with ftd.db() as conn:
                hour_id=conn.execute("SELECT id FROM hours WHERE person=101 AND work=101 AND day='2027-01-05'").fetchone()[0]
            directie_login=page.request.post(f"http://127.0.0.1:{server.server_port}/login",data={'name':'browser-test','password':'local-test-password'})
            assert directie_login.ok
            headers={'Authorization':'Bearer '+directie_login.json()['token']}
            assert page.request.post(f"http://127.0.0.1:{server.server_port}/approve/{hour_id}",headers=headers,data={}).ok
            supervisor=browser.new_page(viewport={"width":1440,"height":900})
            supervisor.goto(f"http://127.0.0.1:{server.server_port}/")
            supervisor.locator('#login input[name=name]').fill('supervisor-test')
            supervisor.locator('#login input[name=password]').fill('local-test-password')
            supervisor.locator('#login button').click()
            supervisor.get_by_label('Weekoverzicht').wait_for()
            supervisor.get_by_label('Weekoverzicht').select_option('2027-01-04')
            summary=supervisor.locator('#supervisor-hours-summary')
            expect(summary.get_by_text('18 uur totaal',exact=True)).to_be_visible()
            expect(summary.get_by_text('Goedgekeurd: 7 uur',exact=True)).to_be_visible()
            expect(summary.get_by_text('Ingediend: 11 uur',exact=True)).to_be_visible()
            supervisor.get_by_label('Weekoverzicht').select_option('2025-12-08')
            expenses_summary=supervisor.locator('#supervisor-expenses-summary')
            expect(expenses_summary.get_by_text('Goedgekeurd (nog te ontvangen): € 12,50',exact=True)).to_be_visible()
            expense_row=supervisor.locator('#supervisor-expenses-history tbody tr').filter(has_text='Parkeren browsertest')
            expect(expense_row).to_have_count(1)
            expect(expense_row.get_by_text('Goedgekeurd',exact=True)).to_be_visible()
            expect(expense_row.get_by_text('€ 12,50',exact=True)).to_be_visible()
            supervisor.locator('#nav').get_by_role('button',name='Declaraties',exact=True).click()
            expect(supervisor.locator('#expense-panel').get_by_text('Parkeren browsertest',exact=True)).to_be_visible()
            supervisor.close()
            def payment_dialog(dialog):
                dialog.accept('TEST-REF' if 'referentie' in dialog.message.lower() else __import__('datetime').date.today().isoformat())
            page.on('dialog',payment_dialog)
            record.get_by_role('button',name='Betaald registreren',exact=True).click()
            record.get_by_text('Betaald',exact=False).first.wait_for()
            with ftd.db() as conn:
                assert conn.execute("SELECT status FROM expenses WHERE description='Parkeren browsertest'").fetchone()[0]=='paid'
            page.remove_listener('dialog',payment_dialog)
            supervisor=browser.new_page(viewport={"width":1440,"height":900})
            supervisor.goto(f"http://127.0.0.1:{server.server_port}/")
            supervisor.locator('#login input[name=name]').fill('supervisor-test')
            supervisor.locator('#login input[name=password]').fill('local-test-password')
            supervisor.locator('#login button').click()
            supervisor.get_by_label('Weekoverzicht').wait_for()
            supervisor.get_by_label('Weekoverzicht').select_option('2025-12-08')
            expenses_summary=supervisor.locator('#supervisor-expenses-summary')
            expect(expenses_summary.get_by_text('Betaald: € 12,50',exact=True)).to_be_visible()
            expense_row=supervisor.locator('#supervisor-expenses-history tbody tr').filter(has_text='Parkeren browsertest')
            expect(expense_row).to_have_count(1)
            expect(expense_row.get_by_text('Betaald',exact=True)).to_be_visible()
            expect(expenses_summary.get_by_text('Goedgekeurd (nog te ontvangen): € 0,00',exact=True)).to_be_visible()
            supervisor.close()
            panel.get_by_role('button',name='Sluiten',exact=True).click()
            # Management dashboard must open an entire ISO week, including unplanned
            # registrations across projects/owners and the calendar-year boundary.
            from playwright.sync_api import expect
            with ftd.db() as conn:
                p1=conn.execute("INSERT INTO people(name) VALUES('Weekproef A')").lastrowid
                p2=conn.execute("INSERT INTO people(name) VALUES('Weekproef B')").lastrowid
                p3=conn.execute("INSERT INTO people(name) VALUES('Weekproef Alleen planning')").lastrowid
                w1=conn.execute("INSERT INTO works(name) VALUES('Weekproef Werk A')").lastrowid
                w2=conn.execute("INSERT INTO works(name) VALUES('Weekproef Werk B')").lastrowid
                submitted_id=conn.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,?,'supervisor-test','submitted')",
                                          (p1,w1,'2020-12-28',8)).lastrowid
                conn.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,?,'browser-test','approved')",
                             (p2,w2,'2021-01-03',6))
                conn.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,?,'supervisor-test','open')",
                             (p2,w2,'2021-01-04',4))
                conn.execute("INSERT INTO assignments VALUES(?,?,?,?,1)",(p3,w2,'2020-12-29',5))
            def dashboard_week():
                if not page.locator('#nav').is_visible(): page.locator('#nav-toggle').click()
                page.locator('#nav').get_by_role('button',name='Dashboard',exact=True).click()
                page.get_by_role('button',name='Uren goedkeuren — Week 53 (2020) · 1 registraties',exact=True).click()
                expect(page.locator('.hoursmatrix')).to_be_visible()
                expect(page.get_by_label('Jaar',exact=True)).to_have_value('2020')
                expect(page.get_by_label('Weeknummer',exact=True)).to_have_value('53')
                expect(page.locator('select').and_(page.get_by_label('Werk',exact=True))).to_have_value('')
                expect(page.locator('select').and_(page.get_by_label('Medewerker',exact=True))).to_have_value('')
            dashboard_week()
            matrix=page.locator('.hoursmatrix')
            a=matrix.get_by_role('row').filter(has=page.get_by_text('Weekproef A',exact=True))
            b=matrix.get_by_role('row').filter(has=page.get_by_text('Weekproef B',exact=True))
            expect(a.get_by_label('Werkelijke uren 2020-12-28')).to_have_value('8')
            expect(a.get_by_text('Ingediend',exact=True)).to_be_visible()
            expect(b.get_by_label('Werkelijke uren 2021-01-03')).to_have_value('6')
            expect(b.get_by_text('Goedgekeurd',exact=True)).to_be_visible()
            expect(matrix.get_by_text('Weekproef Alleen planning',exact=True)).to_be_visible()
            expect(matrix.get_by_role('row').filter(has_text='Week totaal').locator('th').nth(-2)).to_have_text('14')
            choose_hours_option(page, 'Werk', str(w1))
            expect(matrix.get_by_text('Weekproef B',exact=True)).to_have_count(0)
            dashboard_week()  # explicit dashboard link clears both filters
            expect(matrix.get_by_text('Weekproef B',exact=True)).to_be_visible()
            page.once('dialog',lambda dialog:dialog.accept(str(submitted_id)))
            page.get_by_role('button',name='Ingediend uur goedkeuren (1 beschikbaar)',exact=True).click()
            expect(a.get_by_text('Goedgekeurd',exact=True)).to_be_visible()
            expect(page.get_by_label('Weeknummer',exact=True)).to_have_value('53')
            expect(page.get_by_label('Jaar',exact=True)).to_have_value('2020')
            page.once('dialog',lambda dialog:dialog.accept())
            page.get_by_role('button',name='Controleren en afsluiten',exact=True).click()
            expect(page.get_by_text('Week 53 (2020) · Week afgesloten',exact=True)).to_be_visible()
            expect(a.get_by_label('Werkelijke uren 2020-12-28')).to_be_disabled()
            expect(a.get_by_label('Werkelijke uren 2020-12-28')).to_have_value('8')
            expect(b.get_by_label('Werkelijke uren 2021-01-03')).to_have_value('6')
            # Real browser download (not a mocked PDF response) independent of the matrix filters.
            report=page.locator('#work-hours-report')
            choose_hours_option(page, 'Rapportwerk', str(w1))
            report.get_by_label('Rapport vanaf',exact=True).fill('2020-12-28')
            report.get_by_label('Rapport t/m',exact=True).fill('2021-01-03')
            report.get_by_label('Rapportstatus',exact=True).select_option('approved')
            with page.expect_download() as downloaded:
                report.get_by_role('button',name='Urenrapport downloaden',exact=True).click()
            assert downloaded.value.path().read_bytes().startswith(b'%PDF-')
            assert downloaded.value.suggested_filename.endswith('-approved.pdf')
            if not page.locator('#nav').is_visible(): page.locator('#nav-toggle').click()
            page.locator('#nav').get_by_role('button',name='Dashboard',exact=True).click()
            page.get_by_role('button',name='Financieel dashboard',exact=True).click()
            page.get_by_label('Dashboardjaar',exact=True).select_option('2020')
            page.get_by_label('Dashboardperiode',exact=True).select_option('w53')
            expect(page.locator('#dashboard-hours-totals').get_by_text('Goedgekeurd: 14 uur',exact=True)).to_be_visible()
            chart=page.get_by_role('img',name='Geplande, geboekte en goedgekeurde uren',exact=True)
            expect(chart.locator('circle[fill="#16845b"] title')).to_have_text('W53: 14 uur')
            page.get_by_label('Dashboardjaar',exact=True).select_option('2021')
            page.get_by_label('Dashboardperiode',exact=True).select_option('w1')
            expect(page.locator('#dashboard-hours-totals').get_by_text('Goedgekeurd: 0 uur',exact=True)).to_be_visible()
            # Existing correction workflow selects its intended week explicitly.
            with ftd.db() as conn:
                person=(conn.execute("INSERT INTO people(name) VALUES('Urenproef PR65')").lastrowid,)
                work=conn.execute("INSERT INTO works(name) VALUES('Weekregel PR65')").lastrowid
                conn.executemany("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,?,?,?)",
                                 [(person[0],work,'2027-01-0'+str(day),8,'browser-test',status)
                                  for day,status in [(4,'open'),(5,'open'),(6,'submitted')]])
            if not page.locator('#nav').is_visible():
                page.locator('#nav-toggle').click()
            page.locator('#nav').get_by_role('button',name='Uren',exact=True).click()
            page.get_by_label('Jaar',exact=True).select_option('2027')
            expect(page.get_by_text('Week 52 (2027) · Week open',exact=True)).to_be_visible()
            expect(page.get_by_label('Jaar',exact=True)).to_have_value('2027')
            page.get_by_label('Weeknummer',exact=True).select_option('1')
            expect(page.locator('.hoursmatrix')).to_be_visible()
            choose_hours_option(page, 'Werk', str(work))
            def correct_dialog(dialog):
                dialog.accept('6' if 'Gecorrigeerde' in dialog.message else 'Werkbon')
            page.on('dialog',correct_dialog)
            with page.expect_response(lambda r:r.url.endswith('/correct') and r.status==200):
                page.get_by_label('Werkelijke uren 2027-01-06').locator('..').get_by_role('button',name='Corrigeren',exact=True).click()
            page.remove_listener('dialog',correct_dialog)
            from playwright.sync_api import expect
            expect(page.get_by_label('Werkelijke uren 2027-01-06')).to_have_value('6')
            page.once('dialog',lambda dialog:dialog.accept())
            with page.expect_response(lambda r:r.url.endswith('/delete') and r.status==200):
                page.get_by_label('Uren verwijderen 2027-01-04').click()
            page.get_by_text('Wijzigingshistorie uren',exact=True).click()
            page.get_by_text('uren gecorrigeerd',exact=False).first.wait_for()
            if not page.locator('#nav').is_visible():
                page.locator('#nav-toggle').click()
            page.locator('#nav').get_by_role('button',name='Uren',exact=True).click()
            choose_hours_option(page, 'Werk', str(work))
            page.once('dialog',lambda dialog:dialog.accept())
            with page.expect_response(lambda r:r.url.endswith('/row/delete') and r.status==200):
                page.get_by_role('row').filter(has_text='Urenproef PR65').get_by_role('button',name='Regel verwijderen',exact=True).click()
            with ftd.db() as conn:
                assert not conn.execute('SELECT 1 FROM hours WHERE person=? AND work=?',(person[0],work)).fetchone()
            from employee_scope import read
            # New scoped employee and PDF chain, after existing isolated fixtures.
            with ftd.db() as conn:
                conn.execute("INSERT INTO users(name,password,role) VALUES(?,?,?)",
                             ('employee-manager-test',generate_password_hash('local-test-password'),'uitvoerder'))
                new_work=conn.execute("INSERT INTO works(name) VALUES('Uitvoerder rapportproef')").lastrowid
                conn.execute("INSERT INTO work_access VALUES('employee-manager-test',?)",(new_work,))
                save(conn,'employee-manager-test','selected',[])
            director_response=page.request.post(f"http://127.0.0.1:{server.server_port}/login",data={'name':'browser-test','password':'local-test-password'})
            assert director_response.ok
            headers={'Authorization':'Bearer '+director_response.json()['token']}
            assert page.request.post(f"http://127.0.0.1:{server.server_port}/roles/screens",headers=headers,data={'role':'uitvoerder','screen':'people','allowed':True}).ok
            for screen,operation in [('people',op) for op in ('add','edit','inkoop_view','inkoop_edit','verkoop_view','verkoop_edit')]+[('hours','report')]:
                assert page.request.post(f"http://127.0.0.1:{server.server_port}/roles/functions",headers=headers,data={'role':'uitvoerder','screen':screen,'function':operation,'allowed':True}).ok
            worker_page=browser.new_page(viewport={'width':390,'height':900})
            worker_page.goto(f"http://127.0.0.1:{server.server_port}/")
            worker_page.locator('#login input[name=name]').fill('employee-manager-test')
            worker_page.locator('#login input[name=password]').fill('local-test-password')
            worker_page.locator('#login button').click()
            notice=worker_page.locator('#release-dialog')
            notice.wait_for(state='visible')
            notice.get_by_role('button',name='Begrepen',exact=True).click()
            notice.wait_for(state='detached')
            worker_page.get_by_label('Weekoverzicht').wait_for()
            if not worker_page.locator('#nav').is_visible(): worker_page.locator('#nav-toggle').click()
            worker_page.locator('#nav').get_by_role('button',name='Medewerkersbeheer',exact=True).click()
            worker_page.get_by_role('heading',name='Medewerkersbeheer',exact=True).wait_for()
            worker_page.get_by_role('button',name='＋ Toevoegen',exact=True).click()
            form=worker_page.locator('#actions form')
            form.locator('input[name=name]').fill('Uitvoerder nieuwe medewerker')
            form.get_by_label('Inkooptarief',exact=True).fill('32')
            form.get_by_label('Opslagtarief',exact=True).fill('42')
            with worker_page.expect_response(lambda r:r.url.endswith('/people/manage') and r.request.method=='POST') as saved:
                form.get_by_role('button',name='Opslaan',exact=True).click()
            assert saved.value.ok
            new_person=saved.value.json()['id']
            row=worker_page.get_by_role('row').filter(has_text='Uitvoerder nieuwe medewerker')
            row.get_by_role('button',name='✎ Bewerken',exact=True).click()
            form.get_by_label('Opslagtarief',exact=True).fill('43')
            with worker_page.expect_response(lambda r:r.url.endswith('/people/manage') and r.request.method=='POST') as saved:
                form.get_by_role('button',name='Opslaan',exact=True).click()
            assert saved.value.ok
            worker_page.get_by_role('row').filter(has_text='Uitvoerder nieuwe medewerker').get_by_text('€ 43,00',exact=True).wait_for()
            assert worker_page.get_by_role('row').filter(has_text='Weekproef A').count()==0
            with ftd.db() as conn:
                assert tuple(conn.execute('SELECT inkoop,verkoop FROM people WHERE id=?',(new_person,)).fetchone())==(32,43)
                assert read(conn,'employee-manager-test')['people']==[new_person]
                conn.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,8,'employee-manager-test','submitted')",(new_person,new_work,'2026-12-21'))
                hour_id=conn.execute("SELECT id FROM hours WHERE person=? AND work=?",(new_person,new_work)).fetchone()[0]
            assert page.request.post(f"http://127.0.0.1:{server.server_port}/approve/{hour_id}",headers=headers,data={}).ok
            if not worker_page.locator('#nav').is_visible(): worker_page.locator('#nav-toggle').click()
            worker_page.get_by_role('button',name='Terug naar ureninvoer',exact=True).click()
            worker_page.get_by_label('Weergave',exact=True).wait_for()
            # Dashboard report opens the same worksheet in the chosen ISO week.
            if not worker_page.locator('#nav').is_visible(): worker_page.locator('#nav-toggle').click()
            worker_page.locator('#nav').get_by_role('button',name='Dashboard',exact=True).click()
            worker_page.get_by_label('Weekoverzicht').select_option('2026-12-21')
            worker_page.get_by_role('button',name='Urenrapporten',exact=True).click()
            worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).wait_for()
            assert worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).input_value()=='8'
            assert worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).is_disabled()
            assert worker_page.get_by_label('Weeknummer',exact=True).input_value()=='52'
            choose_hours_option(worker_page, 'Werk', str(new_work))
            worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).wait_for()
            worker_page.get_by_label('Weergave',exact=True).select_option('person')
            choose_hours_option(worker_page, 'Medewerker', str(new_person))
            worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).wait_for()
            assert worker_page.get_by_label('Weeknummer',exact=True).input_value()=='52'
            assert worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).input_value()=='8'
            # Clearing the searchable filter and dismissing it by keyboard must not change the week.
            picker=worker_page.locator('[data-hours-search="Medewerker"]')
            trigger=picker.locator('.relation-picker-trigger')
            trigger.click()
            search=picker.get_by_role('searchbox')
            search.fill('Weekproef A')
            picker.get_by_text('Geen overeenkomsten.',exact=True).wait_for()
            search.press('Escape')
            assert not search.is_visible()
            assert str(new_person)==worker_page.locator('select').and_(worker_page.get_by_label('Medewerker',exact=True)).input_value()
            trigger.click()
            picker.get_by_role('button',name='Alle medewerkers',exact=True).click()
            assert worker_page.locator('select').and_(worker_page.get_by_label('Medewerker',exact=True)).input_value()==''
            worker_page.get_by_label('Werkelijke uren 2026-12-21',exact=True).wait_for()
            assert worker_page.get_by_label('Weeknummer',exact=True).input_value()=='52'
            report=worker_page.locator('#work-hours-report')
            assert report.get_by_label('Rapport vanaf',exact=True).input_value()=='2026-12-21'
            assert report.get_by_label('Rapport t/m',exact=True).input_value()=='2026-12-27'
            choose_hours_option(worker_page, 'Rapportwerk', str(new_work))
            choose_hours_option(worker_page, 'Rapportmedewerker', str(new_person))
            report.get_by_label('Rapport vanaf',exact=True).fill('2026-12-21')
            report.get_by_label('Rapport t/m',exact=True).fill('2026-12-21')
            report.get_by_label('Rapportstatus',exact=True).select_option('approved')
            with worker_page.expect_download() as downloaded:
                report.get_by_role('button',name='Urenrapport downloaden',exact=True).click()
            assert downloaded.value.path().read_bytes().startswith(b'%PDF-')
            assert not worker_page.locator('#error').inner_text()
            assert worker_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            worker_page.close()
            page.close()
            browser.close()
    finally:
        server.shutdown()
        temp.cleanup()

if __name__ == "__main__":
    main()
