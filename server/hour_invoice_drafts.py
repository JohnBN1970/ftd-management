"""Shared, server-generated weekly regie concepts; no invoice is issued here."""
import json
from datetime import date
from billing import contract_mode, eligible_rows, preview

def install(c):
    columns={r[1] for r in c.execute('PRAGMA table_info(invoice_drafts)')}
    for name,kind in (('auto_work','INTEGER REFERENCES works(id)'),('auto_year','INTEGER'),('auto_week','INTEGER'),('auto_source','TEXT')):
        if name not in columns:
            c.execute('ALTER TABLE invoice_drafts ADD COLUMN '+name+' '+kind)
    c.execute('''CREATE UNIQUE INDEX IF NOT EXISTS auto_hour_draft_active
                 ON invoice_drafts(auto_work,auto_year,auto_week)
                 WHERE archived=0 AND auto_work IS NOT NULL''')

def period_payload(c,work,year,week):
    if contract_mode(c,work)!='regie':
        return None,None
    start=date.fromisocalendar(year,week,1)
    end=date.fromisocalendar(year,week,7)
    if not eligible_rows(c,work,start,end):
        return None,None
    data=preview(c,work,week,year)
    if not data['lines']: return None,None
    if len(data['commercial_lines'])>100: raise ValueError('Meer dan 100 factuurregels; handmatige controle vereist')
    s=c.execute('SELECT * FROM billing_settings WHERE work=?',(work,)).fetchone()
    if not s['customer'].strip(): raise ValueError('Klant ontbreekt')
    address={k:s[k] for k in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email')}
    payload=dict(type='uren',work=work,customer=s['customer'],vat=s['vat'],g_percent=s['g_percent'],
                 term=s['term'],year=year,week=week,lines=data['commercial_lines'],billing_address=address)
    return payload,data['lines']

def sync_period(c,work,year,week,actor):
    old=c.execute('SELECT * FROM invoice_drafts WHERE auto_work=? AND auto_year=? AND auto_week=? AND archived=0',
                  (work,year,week)).fetchone()
    warning=None
    try:
        payload,source=period_payload(c,work,year,week)
    except ValueError as exc:
        payload=source=None
        warning=str(exc)
    if payload is None:
        if old:
            c.execute('UPDATE invoice_drafts SET archived=1,updated=CURRENT_TIMESTAMP WHERE id=?',(old['id'],))
            c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'Automatisch urenconcept vervallen '+str(old['id'])))
        return warning
    raw=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    source_raw=json.dumps(source,ensure_ascii=False,sort_keys=True)
    if old:
        if old['payload']!=raw or old['auto_source']!=source_raw:
            c.execute('UPDATE invoice_drafts SET payload=?,auto_source=?,updated=CURRENT_TIMESTAMP WHERE id=?',
                      (raw,source_raw,old['id']))
            c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'Automatisch urenconcept bijgewerkt '+str(old['id'])))
    else:
        ident=c.execute('INSERT INTO invoice_drafts(actor,payload,auto_work,auto_year,auto_week,auto_source) VALUES(?,?,?,?,?,?)',
                        (actor,raw,work,year,week,source_raw)).lastrowid
        c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'Automatisch urenconcept aangemaakt '+str(ident)))
    return warning

def sync_hour(c,ident,actor):
    row=c.execute('SELECT work,day FROM hours WHERE id=?',(ident,)).fetchone()
    if row:
        year,week,_=date.fromisoformat(row['day']).isocalendar()
        sync_period(c,row['work'],year,week,actor)

def sync_all(c,actor,only_work=None):
    periods={(r['auto_work'],r['auto_year'],r['auto_week']) for r in c.execute(
        'SELECT auto_work,auto_year,auto_week FROM invoice_drafts WHERE auto_work IS NOT NULL AND archived=0')}
    for row in c.execute("""SELECT DISTINCT h.work,h.day FROM hours h
             WHERE h.status='approved' AND h.hours>0 AND (? IS NULL OR h.work=?)
             AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id)""",(only_work,only_work)):
        year,week,_=date.fromisoformat(row['day']).isocalendar()
        periods.add((row['work'],year,week))
    warnings=[]
    for work,year,week in sorted(periods):
        if only_work is not None and work!=only_work: continue
        warning=sync_period(c,work,year,week,actor)
        mode=contract_mode(c,work)
        if mode is None: warning='Facturatiemethode ontbreekt; kies regie of aangenomen werk'
        elif mode=='gemengd': warning='Gemengd werk: regie-uren nog afzonderlijk classificeren'
        if warning: warnings.append(dict(work=work,year=year,week=week,message=warning))
    return warnings

def assert_current(c,row,data):
    if row['auto_work'] is None: return
    try:
        payload,source=period_payload(c,row['auto_work'],row['auto_year'],row['auto_week'])
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    if (payload is None or payload!=json.loads(row['payload']) or source!=json.loads(row['auto_source'])
            or data.get('commercial_lines')!=payload['lines']
            or data.get('expected_ids')!=[line['id'] for line in source]):
        raise RuntimeError('Automatisch concept gewijzigd; open het actuele concept opnieuw')
