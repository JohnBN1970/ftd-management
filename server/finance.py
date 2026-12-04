import json
from datetime import date,timedelta

def init_finance(c):
 c.execute('''CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL REFERENCES invoices(id), reference TEXT NOT NULL UNIQUE, day TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>0), account TEXT NOT NULL CHECK(account IN ('regular','g')), actor TEXT NOT NULL)''')

def ledger(c,today=None):
 today=today or date.today(); out=[]
 for r in c.execute('SELECT id,number,work,issued,snapshot FROM invoices ORDER BY id'):
  s=json.loads(r['snapshot']); due=date.fromisoformat(r['issued'])+timedelta(days=s['term']); paid=dict(c.execute('SELECT account,SUM(amount_cents) FROM payments WHERE invoice_id=? GROUP BY account',(r['id'],)).fetchall()); regular=s['regular_cents']-paid.get('regular',0); g=s['g_cents']-paid.get('g',0); balance=regular+g
  out.append(dict(number=r['number'],work=r['work'],customer=s['customer'],issued=r['issued'],due=str(due),net_cents=s['net_cents'],total_cents=s['total_cents'],paid_cents=s['total_cents']-balance,open_cents=balance,regular_open_cents=regular,g_open_cents=g,status='betaald' if not balance else 'vervallen' if due<today else 'open'))
 return out

def payment(c,number,reference,day,amount,account,actor):
 if type(amount) is not int or amount<=0 or account not in ('regular','g') or not isinstance(reference,str) or not reference.strip(): raise ValueError('Ongeldige betaling')
 day=date.fromisoformat(day)
 if day>date.today(): raise ValueError('Toekomstige betaling')
 c.execute('BEGIN IMMEDIATE')
 r=next((x for x in ledger(c) if x['number']==number),None)
 if not r or day<date.fromisoformat(r['issued']) or amount>r[account+'_open_cents']: raise ValueError('Betaling buiten openstaand saldo of datum')
 c.execute('INSERT INTO payments(invoice_id,reference,day,amount_cents,account,actor) SELECT id,?,?,?,?,? FROM invoices WHERE number=?',(reference.strip(),str(day),amount,account,actor,number)); c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'betaling '+number))

def dashboard(c):
 rows=ledger(c); return {k:sum(r[k] for r in rows) for k in ('net_cents','total_cents','paid_cents','open_cents')} | {'overdue_cents':sum(r['open_cents'] for r in rows if r['status']=='vervallen'),'invoice_count':len(rows)}
