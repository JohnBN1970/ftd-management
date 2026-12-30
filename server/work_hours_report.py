"""Read-only hours report for one work and date range. No financial rates."""
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4

def report(c, work, start, end, status='all'):
    try:
        start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
        if start_date > end_date or (end_date-start_date).days > 366:
            raise ValueError('Ongeldige periode')
    except (TypeError, ValueError):
        raise ValueError('Ongeldige periode')
    labels={'open':'Open','submitted':'Ingediend','approved':'Goedgekeurd'}
    if status not in ('all',*labels): raise ValueError('Ongeldige status')
    start,end=start_date.isoformat(),end_date.isoformat()
    row=c.execute('SELECT name FROM works WHERE id=?',(work,)).fetchone()
    if not row: raise LookupError('Onbekend werk')
    entries=c.execute("""SELECT p.name,h.day,h.hours,h.status
       FROM hours h JOIN people p ON p.id=h.person
       WHERE h.work=? AND h.day BETWEEN ? AND ? AND (?='all' OR h.status=?)
       ORDER BY p.name,h.day,h.id""",(work,start,end,status,status)).fetchall()
    styles=getSampleStyleSheet()
    p=lambda value: Paragraph(escape(str(value)),styles['Normal'])
    story=[Paragraph('Urenrapport per werk',styles['Title']),p('Werk: '+row['name']),
           p('Periode: '+start+' t/m '+end),p('Selectie: '+labels.get(status,'Alle statussen')),Spacer(1,14)]
    data=[['Medewerker','Datum','Uren','Status']]
    totals={}
    status_totals={key:0 for key in labels}
    for entry in entries:
        name,day,hours,status=entry['name'],entry['day'],entry['hours'],entry['status']
        data.append([p(name),day,str(hours),labels.get(status,status)])
        if status in status_totals: status_totals[status]+=hours
        totals[name]=totals.get(name,0)+hours
    if not entries: data.append(['Geen uren in deze periode','','',''])
    table=Table(data,repeatRows=1,colWidths=[225,100,75,90])
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#a62688')),
        ('TEXTCOLOR',(0,0),(-1,0),colors.white),('VALIGN',(0,0),(-1,-1),'TOP'),
        ('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    story.extend([table,Spacer(1,16),Paragraph('Totalen per medewerker',styles['Heading2'])])
    for name,hours in totals.items(): story.append(p(name+': '+str(round(hours,2))+' uur'))
    story.append(p('Totaal selectie: '+str(round(sum(totals.values()),2))+' uur'))
    for key,label in labels.items(): story.append(p(label+': '+str(round(status_totals[key],2))+' uur'))
    out=BytesIO()
    SimpleDocTemplate(out,pagesize=A4,leftMargin=40,rightMargin=40).build(story)
    return out.getvalue()
