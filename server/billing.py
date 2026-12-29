from decimal import Decimal, ROUND_HALF_UP
from datetime import date
import json

def init_billing(c):
 from rate_levels import init_sales_rates
 init_sales_rates(c)
 c.executescript('''CREATE TABLE IF NOT EXISTS billing_settings(work INTEGER PRIMARY KEY REFERENCES works(id), customer TEXT NOT NULL, g_percent INTEGER NOT NULL CHECK(g_percent BETWEEN 0 AND 100), vat TEXT NOT NULL CHECK(vat IN ('verlegd','21','9','0')), term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 365)); CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, work INTEGER NOT NULL REFERENCES works(id), issued TEXT NOT NULL, actor TEXT NOT NULL, snapshot TEXT NOT NULL); CREATE TABLE IF NOT EXISTS invoice_hours(hour_id INTEGER PRIMARY KEY REFERENCES hours(id), invoice_id INTEGER NOT NULL REFERENCES invoices(id));''')

 for field in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email'):
  if field not in {row[1] for row in c.execute('PRAGMA table_info(billing_settings)')}:
   c.execute(f"ALTER TABLE billing_settings ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")

def cents(x):
 return int((Decimal(str(x))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))

def table_exists(c,name):
 return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None

def contract_mode(c,work):
 if not table_exists(c,'billing_contracts'): return None
 row=c.execute('SELECT mode,archived FROM billing_contracts WHERE work=?',(work,)).fetchone()
 return ('archived' if row[1] else row[0]) if row else None

def assert_hours_billable(c,work):
 mode=contract_mode(c,work)
 if mode in ('aanneemsom','archived'):
  raise ValueError('Dit werk wordt niet op uren gefactureerd')
 if mode=='gemengd':
  raise ValueError('Gemengd werk: regie-uren moeten afzonderlijk worden aangeduid')

def eligible_rows(c,work,start,end):
 # No fallback to Opslag, legacy annual rate or mutable employee rate.
 rate='a.rate_cents'
 join=' LEFT JOIN approved_hour_sales a ON a.hour_id=h.id'
 return c.execute(
  'SELECT h.id,h.day,h.hours,p.name,'+rate+',h.person FROM hours h JOIN people p ON p.id=h.person'+join+
  " WHERE h.work=? AND h.day BETWEEN ? AND ? AND h.status='approved' AND h.hours>0 AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id) ORDER BY h.id",
  (work,str(start),str(end))).fetchall()

def source_lines(rows):
 lines=[]
 for r in rows:
  if r[4] is None or r[4]<=0: raise ValueError('Vastgelegd verkooptarief ontbreekt voor '+r[3]+'; controleer het project- of medewerkerstarief in Beheer')
  rate=int(r[4])
  amount=int((Decimal(str(r[2]))*rate).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
  lines.append(dict(id=r[0],day=r[1],hours=r[2],name=r[3],rate_cents=rate,amount_cents=amount))
 return lines

def commercial_hour_lines(rows,lines,week):
 # Group by employee ID and frozen rate; preserve source-cent rounding exactly.
 groups={}
 for row,line in zip(rows,lines):
  groups.setdefault((row[5],line['name'],line['rate_cents']),[]).append(line)
 result=[]
 def add(name,rate,quantity,amount,description):
  result.append(dict(description=description,quantity=format(quantity,'f'),unit='uur',
                     rate=format(Decimal(rate)/100,'.2f'),amount=format(Decimal(amount)/100,'.2f')))
 for (_,name,rate),group in groups.items():
  qty=sum((Decimal(str(x['hours'])) for x in group),Decimal(0))
  amount=sum(x['amount_cents'] for x in group)
  if int((qty*rate).quantize(Decimal('1'),rounding=ROUND_HALF_UP))==amount:
   add(name,rate,qty,amount,'Werkzaamheden - '+name+' - week '+str(week))
  else:
   for line in group:
    add(name,rate,Decimal(str(line['hours'])),line['amount_cents'],'Werkzaamheden - '+name+' - '+line['day'])
 return result

def preview(c,work,week,year=2027):
 if type(year) is not int or not 2020<=year<=2100 or type(week) is not int or not 1<=week<=53: raise ValueError('Ongeldig jaar of week')
 try:
  start=date.fromisocalendar(year,week,1); end=date.fromisocalendar(year,week,7)
 except ValueError: raise ValueError('Ongeldige ISO-week')
 s=c.execute('SELECT * FROM billing_settings WHERE work=?',(work,)).fetchone()
 if not s: raise ValueError('Factuurinstellingen ontbreken')
 assert_hours_billable(c,work)
 rows=eligible_rows(c,work,start,end)
 lines=source_lines(rows)
 net=sum(r['amount_cents'] for r in lines); vat=0 if s['vat']=='verlegd' else cents(Decimal(net)*Decimal(s['vat'])/10000); gross=net+vat
 g=cents(Decimal(net)*s['g_percent']/10000)
 total_hours=sum((Decimal(str(line['hours'])) for line in lines),Decimal(0))
 suggested_rate=str((Decimal(net)/100/total_hours).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)) if total_hours else '0.00'
 return dict(total_hours=str(total_hours),suggested_rate=suggested_rate,commercial_lines=commercial_hour_lines(rows,lines,week),lines=lines,net_cents=net,vat_cents=vat,total_cents=gross,g_cents=g,regular_cents=gross-g,customer=s['customer'],term=s['term'],vat_regime=s['vat'])

def issue(c,work,week,actor,expected_ids,year=2027,commercial_lines=None,g_percent=None):
 if type(year) is not int or not 2020<=year<=2100 or type(week) is not int or not 1<=week<=53: raise ValueError('Ongeldig jaar of week')
 try:
  start=date.fromisocalendar(year,week,1); end=date.fromisocalendar(year,week,7)
 except ValueError: raise ValueError('Ongeldige ISO-week')
 if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
 s=c.execute('SELECT * FROM billing_settings WHERE work=?',(work,)).fetchone()
 if not s: raise ValueError('Factuurinstellingen ontbreken')
 assert_hours_billable(c,work)
 rows=eligible_rows(c,work,start,end)
 if not rows or [r[0] for r in rows]!=sorted(expected_ids): raise RuntimeError('Uren gewijzigd of reeds gefactureerd')
 lines=source_lines(rows)
 source=lines
 if commercial_lines is not None:
  from manual_invoice import line_amount
  if not isinstance(commercial_lines,list) or not 1<=len(commercial_lines)<=100: raise ValueError('Factuurregels ontbreken')
  lines=[]
  for line in commercial_lines:
   description=line.get('description')
   if not isinstance(description,str) or not description.strip() or len(description)>1000: raise ValueError('Omschrijving ontbreekt')
   lines.append(dict(description=description.strip(),**line_amount(line)))
 net=sum(r['amount_cents'] for r in lines); vat=0 if s['vat']=='verlegd' else cents(Decimal(net)*Decimal(s['vat'])/10000); gross=net+vat
 if g_percent is not None and (type(g_percent) is not int or not 0<=g_percent<=100): raise ValueError('Ongeldig G-rekeningpercentage')
 g=cents(Decimal(net)*(s['g_percent'] if g_percent is None else g_percent)/10000)
 seq=c.execute('SELECT COALESCE(MAX(id),0)+1 FROM invoices').fetchone()[0]; number=f'{date.today().year}{seq:03d}'
 snap=dict(number=number,customer=s['customer'],week=week,year=year,kind='uren',lines=lines,net_cents=net,vat_cents=vat,total_cents=gross,g_cents=g,regular_cents=gross-g,vat_regime=s['vat'],term=s['term'])
 if commercial_lines is not None:
  snap['source_hours']=source
  snap['approved_hours']=str(sum((Decimal(str(r['hours'])) for r in source),Decimal(0)))
 snap.update({key:s[key] for key in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email')})
 cur=c.execute('INSERT INTO invoices(number,work,issued,actor,snapshot) VALUES(?,?,?,?,?)',(number,work,str(date.today()),actor,json.dumps(snap)))
 c.executemany('INSERT INTO invoice_hours VALUES(?,?)',[(r['id'],cur.lastrowid) for r in source]); c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'factuur '+number)); return snap
