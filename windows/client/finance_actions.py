from tkinter import simpledialog,messagebox
from datetime import date
from decimal import Decimal

def issue_invoice(client):
    try:
        work=client.choose('/works','Werk kiezen')
        if work is None: return
        week=simpledialog.askinteger('Facturatie','Weeknummer',minvalue=1,maxvalue=52)
        if week is None: return
        start=date.fromisocalendar(2027,week,1)
        end=date.fromisocalendar(2027,week,7)
        billed={line['id'] for inv in client.api.call('/invoices') for line in inv['lines']}
        rows=[r for r in client.api.call('/hours') if r['work']==work and r['status']=='approved' and r['hours']>0 and str(start)<=r['day']<=str(end) and r['id'] not in billed]
        if not rows:
            messagebox.showinfo('Facturatie','Geen factureerbare uren')
            return
        if not messagebox.askyesno('Definitieve factuur',f"{sum(r['hours'] for r in rows)} uur definitief factureren voor week {week}?"): return
        result=client.api.call('/invoices',dict(work=work,week=week,expected_ids=[r['id'] for r in rows]))
        messagebox.showinfo('Facturatie','Factuur '+result['number']+' aangemaakt')
        from financial_ui import show_finance
        show_finance(client,'/invoices')
    except Exception as e: messagebox.showerror('Facturatie',str(e))

def register_payment(client):
    try:
        number=simpledialog.askstring('Betaling','Factuurnummer')
        if not number: return
        row=next((r for r in client.api.call('/finance/ledger') if r['number']==number),None)
        if not row: raise ValueError('Onbekende factuur')
        account=simpledialog.askstring('Betaling','Rekening: regular of g')
        if account is None: return
        if account not in ('regular','g'): raise ValueError('Ongeldige rekening')
        amount=simpledialog.askstring('Betaling',f"Bedrag EUR (open: {row[account+'_open_cents']/100:.2f})")
        if amount is None: return
        cents=Decimal(amount.replace(',','.'))*100
        if not cents.is_finite() or cents!=cents.to_integral_value() or not 0<cents<=row[account+'_open_cents']: raise ValueError('Ongeldig bedrag')
        reference=simpledialog.askstring('Betaling','Unieke bankreferentie')
        if not reference: return
        day=simpledialog.askstring('Betaling','Boekdatum JJJJ-MM-DD',initialvalue=str(date.today()))
        if not day: return
        if not messagebox.askyesno('Betaling',f'Betaling EUR {cents/100:.2f} registreren?'): return
        client.api.call('/finance/payments',dict(number=number,reference=reference,day=day,amount_cents=int(cents),account=account))
        from financial_ui import show_finance
        show_finance(client,'/finance/ledger')
    except Exception as e: messagebox.showerror('Betaling',str(e))
