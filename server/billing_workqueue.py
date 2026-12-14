"""Read-only, source-backed billing work queue. No draft or invoice creation here."""
from datetime import date
import json
from billing_contracts import allocate_fixed_price
from hour_invoice_drafts import period_payload

def work_queue(c):
    groups={}
    for h in c.execute("""SELECT h.work,h.day,h.hours,h.status,w.name,
        a.rate_cents,s.archived,k.mode,k.archived AS contract_archived
        FROM hours h JOIN works w ON w.id=h.work
        JOIN record_state s ON s.module='works' AND s.record_id=w.id AND s.deleted=0
        LEFT JOIN billing_contracts k ON k.work=w.id
        LEFT JOIN approved_hour_sales a ON a.hour_id=h.id
        WHERE h.hours>0 AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id)
        ORDER BY h.day,h.work,h.id"""):
        year,week,_=date.fromisoformat(h['day']).isocalendar()
        mode='archived' if h['contract_archived'] else h['mode']
        row=groups.setdefault((h['work'],year,week),dict(
            kind='uren',work=h['work'],work_name=h['name'],year=year,week=week,
            mode=mode,work_archived=bool(h['archived']),approved_hours=0,
            pending_hours=0,missing_sales_hours=0,net_cents=None,draft_id=None))
        if h['status']=='approved':
            row['approved_hours']+=h['hours']
            if h['rate_cents'] is None or h['rate_cents']<=0:
                row['missing_sales_hours']+=h['hours']
        else:
            row['pending_hours']+=h['hours']
    result=[]
    for row in groups.values():
        def mark(status,message):
            row.update(status=status,message=message)
        mode=row['mode']
        if row['work_archived'] or mode=='archived':
            mark('blocked','Werk of contract gearchiveerd')
        elif mode is None:
            mark('blocked','Facturatiemethode ontbreekt')
        elif mode=='aanneemsom':
            continue
        elif mode=='gemengd':
            mark('blocked','Gemengd werk: regie-uren nog afzonderlijk classificeren')
        elif not row['approved_hours']:
            mark('pending','Uren nog niet goedgekeurd')
        elif row['missing_sales_hours']:
            mark('blocked','Vastgelegd verkooptarief ontbreekt voor '+format(row['missing_sales_hours'],'g')+' uur')
        else:
            try:
                payload,source=period_payload(c,row['work'],row['year'],row['week'])
                if payload is None or source is None:
                    mark('blocked','Geen actuele factureerbare bronregels')
                else:
                    row['net_cents']=sum(x['amount_cents'] for x in source)
                    draft=c.execute("""SELECT id,payload,auto_source FROM invoice_drafts
                        WHERE auto_work=? AND auto_year=? AND auto_week=? AND archived=0 AND issued_number IS NULL""",
                        (row['work'],row['year'],row['week'])).fetchone()
                    if draft and json.loads(draft['payload'])==payload and json.loads(draft['auto_source'])==source:
                        row['draft_id']=draft['id']
                        mark('concept','Automatisch concept beschikbaar')
                    else:
                        mark('ready','Goedgekeurd; concept bijwerken')
            except ValueError as exc:
                mark('blocked',str(exc))
        result.append(row)
    for contract in c.execute("""SELECT k.*,w.name,b.customer FROM billing_contracts k
        JOIN works w ON w.id=k.work
        JOIN record_state s ON s.module='works' AND s.record_id=w.id AND s.deleted=0
        LEFT JOIN billing_settings b ON b.work=k.work
        WHERE k.archived=0 AND s.archived=0"""):
        terms=[dict(t) for t in c.execute('SELECT * FROM billing_milestones WHERE contract_id=? ORDER BY sequence',(contract['id'],))]
        amounts=allocate_fixed_price(contract['fixed_price_cents'],terms) if terms else []
        items=[('termijn',t['id'],t['label'],n,t['status']) for t,n in zip(terms,amounts) if t['status'] in ('ready','invoiced')]
        items.extend(('meerwerk',x['id'],x['description'],x['amount_cents'],x['status']) for x in c.execute(
            "SELECT * FROM billing_change_orders WHERE contract_id=? AND archived=0 AND status IN ('approved','invoiced')",(contract['id'],)))
        for kind,ident,label,amount,status in items:
            reserved=c.execute("""SELECT i.amount_cents,l.invoice_id FROM billing_issued_items i
                LEFT JOIN billing_invoice_links l ON l.item_id=i.id WHERE i.kind=? AND i.source_id=?""",(kind,ident)).fetchone()
            if reserved and reserved['invoice_id'] is not None:
                continue
            if reserved:
                amount=reserved['amount_cents']
            if status=='invoiced' and not reserved:
                state,message='blocked','Reservering ontbreekt; controleer contract'
            elif not (contract['customer'] or '').strip():
                state,message='blocked','Factuurinstellingen of klant ontbreken'
            else:
                state,message=('reserved','Gereserveerd; factuur nog niet uitgegeven') if reserved else ('ready','Vrijgegeven; verwerk via contract')
            result.append(dict(kind=kind,work=contract['work'],work_name=contract['name'],
                mode=contract['mode'],year=None,week=None,description=label,
                approved_hours=None,pending_hours=None,missing_sales_hours=None,
                net_cents=amount,status=state,message=message,draft_id=None))
    return sorted(result,key=lambda r:(r['work_name'].casefold(),r['year'] or 0,r['week'] or 0,r['kind']))
