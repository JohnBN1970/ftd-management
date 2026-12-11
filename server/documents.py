import io, hashlib, json
from datetime import date,timedelta
from email.message import EmailMessage
from xml.sax.saxutils import escape
from pathlib import Path
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from company_config import company

def money(c): return ('EUR %.2f'%(c/100)).replace('.',',')
def render(s,issued,weekstaat=False):
 cfg=company()
 b=io.BytesIO(); styles=getSampleStyleSheet(); p=lambda x:Paragraph(escape(str(x)),styles['Normal'])
 story=[]
 if cfg.get('logo'):
  logo=Image(str(Path(cfg['logo']))); logo._restrictSize(150,65); logo.hAlign='CENTER'; story.append(logo)
 story.extend([Paragraph(('Weekstaat' if weekstaat else 'Creditnota' if s.get('kind')=='credit' else 'Factuur')+' '+escape(s['number']),styles['Title']),p(s['customer']),*[p(value) for value in (s.get('invoice_contact',''),s.get('invoice_address',''),' '.join(filter(None,(s.get('invoice_postcode'),s.get('invoice_city')))),s.get('invoice_email','')) if value],p('Datum: '+issued+(' | Week: '+str(s['week']) if s.get('week') is not None else '')),Spacer(1,16)])
 if s.get('kind')=='credit':
  story.extend([p('Correctie op factuur '+s['credit_for']),p('Reden: '+s['credit_reason']),Spacer(1,12)])
 if s.get('kind') in ('termijn','meerwerk','handmatig','regie','overig','credit') or ('source_hours' in s and not weekstaat):
  detailed=any('quantity' in line for line in s['lines'])
  rows=[['Omschrijving','Aantal','Eenheid','Tarief','Bedrag'] if detailed else ['Omschrijving','Bedrag']]
  for line in s['lines']:
   if detailed:
    rows.append([p(line['description']),p(line.get('quantity','1')),p(line.get('unit','st')),p(line.get('rate',str(line['amount_cents']/100))),money(line['amount_cents'])])
   else:
    rows.append([p(line['description']),money(line['amount_cents'])])
  t=Table(rows,repeatRows=1,colWidths=[225,55,60,75,80] if detailed else [350,145])
  t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#a62688')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
  story.extend([t,Spacer(1,18)])
 else:
  rows=[['Medewerker','Datum','Uren']+([] if weekstaat else ['Tarief','Bedrag'])]
  source=s.get('source_hours',s['lines'])
  for r in source: rows.append([p(r['name']),r['day'],str(r['hours'])]+([] if weekstaat else [money(r['rate_cents']),money(r['amount_cents'])]))
  t=Table(rows,repeatRows=1,colWidths=[220,90,65] if weekstaat else [180,80,45,75,75]); t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#a62688')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),('BOTTOMPADDING',(0,0),(-1,-1),8)])); story.extend([t,Spacer(1,18),p('Totaal uren: '+str(sum(r['hours'] for r in source)))])
 if not weekstaat:
  totals=[]
  for label,key in [('Subtotaal excl. btw','net_cents'),('BTW ('+s['vat_regime']+')','vat_cents'),('G-rekening '+cfg['g_iban'],'g_cents'),('Reguliere rekening '+cfg['iban'],'regular_cents'),('Totaal incl. btw','total_cents')]:
   if key in ('g_cents','regular_cents') and not s.get('g_cents'): continue
   totals.append([p(label),money(s[key])])
  summary=Table(totals,colWidths=[245,110],hAlign='RIGHT')
  summary.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('ALIGN',(1,0),(1,-1),'RIGHT'),('LINEBELOW',(0,0),(-1,-2),0.4,colors.HexColor('#dddddd')),('BACKGROUND',(0,-1),(-1,-1),colors.HexColor('#f0e5ee')),('FONTNAME',(1,-1),(1,-1),'Helvetica-Bold'),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
  story.extend([summary,Spacer(1,12)])
  if s.get('kind')!='credit': story.append(p('Vervaldatum: '+str(date.fromisoformat(issued)+timedelta(days=s['term']))))
 def footer(c,d):
  c.setStrokeColor(colors.HexColor('#a62688')); c.line(42,62,A4[0]-42,62)
  c.setFont('Helvetica',8)
  c.drawCentredString(A4[0]/2,49,cfg['name']+' | '+', '.join(cfg['address'].splitlines()))
  c.drawCentredString(A4[0]/2,38,' | '.join(filter(None,[cfg.get('phone'),cfg['email'],'KvK '+cfg['kvk'],'BTW '+cfg['vat']])))
  c.drawCentredString(A4[0]/2,27,'IBAN '+cfg['iban']+(' | G-rekening '+cfg['g_iban'] if s.get('g_cents') else ''))
  c.drawRightString(A4[0]-42,15,str(d.page))
 SimpleDocTemplate(b,pagesize=A4,leftMargin=42,rightMargin=42,bottomMargin=78).build(story,onFirstPage=footer,onLaterPages=footer); return b.getvalue()
def archive(c,number):
 c.execute('CREATE TABLE IF NOT EXISTS invoice_documents(number TEXT PRIMARY KEY, invoice BLOB NOT NULL, weekstaat BLOB NOT NULL, invoice_hash TEXT NOT NULL, week_hash TEXT NOT NULL)')
 r=c.execute('SELECT invoice,weekstaat,invoice_hash,week_hash FROM invoice_documents WHERE number=?',(number,)).fetchone()
 if not r:
  row=c.execute('SELECT snapshot,issued FROM invoices WHERE number=?',(number,)).fetchone()
  if not row: raise ValueError('Onbekende factuur')
  s=json.loads(row[0]); a=render(s,row[1]); b=a if s.get('kind') in ('termijn','meerwerk','handmatig','regie','overig','credit') else render(s,row[1],True); r=(a,b,hashlib.sha256(a).hexdigest(),hashlib.sha256(b).hexdigest()); c.execute('INSERT INTO invoice_documents VALUES(?,?,?,?,?)',(number,*r))
 if any(hashlib.sha256(r[i]).hexdigest()!=r[i+2] for i in range(2)): raise RuntimeError('Documentintegriteit')
 return r[0],r[1]
def draft(c,number,include_weekstaat=True):
 a,b=archive(c,number); row=c.execute('SELECT snapshot FROM invoices WHERE number=?',(number,)).fetchone(); contract=json.loads(row[0]).get('kind') in ('termijn','meerwerk','handmatig','regie','overig','credit'); contract=contract or not include_weekstaat; m=EmailMessage(); m['Subject']='FTD factuur '+number; m.set_content('Geachte heer/mevrouw,\n\nBijgaand de factuur'+('.' if contract else ' en bijbehorende weekstaat.')+'\n\nMet vriendelijke groet,\n'+company()['name'])
 snapshot=json.loads(row[0])
 recipient=snapshot.get('invoice_email','').strip()
 if recipient and '\r' not in recipient and '\n' not in recipient:
  m['To']=recipient
 for name,data in ([('Factuur',a)] if contract else [('Factuur',a),('Weekstaat',b)]): m.add_attachment(data,maintype='application',subtype='pdf',filename=f'{name}-{number}.pdf')
 return m.as_bytes()
