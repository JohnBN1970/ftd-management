from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
import math

def export_plan(api,path):
    works=api.call('/works'); plan=api.call('/planning')
    values={(r['work'],r['week']):r['count'] for r in plan}
    wb=Workbook(); ws=wb.active; ws.title='Jaarplanning 2027'
    ws.append(['Werk-ID','Werk']+list(range(1,53)))
    for r in works: ws.append([r['id'],r['name']]+[values.get((r['id'],w)) for w in range(1,53)])
    for c in ws[1]: c.fill=PatternFill('solid',fgColor='BD2393'); c.font=Font(color='FFFFFF',bold=True)
    ws.freeze_panes='C2'; ws.column_dimensions['A'].width=12; ws.column_dimensions['B'].width=45
    for i in range(3,55): ws.column_dimensions[get_column_letter(i)].width=8
    ws.auto_filter.ref=ws.dimensions
    wb.save(path)
    return values, {r['id'] for r in works}

def changes(path,snapshot,ids):
    wb=load_workbook(path,data_only=False); ws=wb['Jaarplanning 2027']; result=[]; seen=set()
    if [c.value for c in ws[1]][:54]!=['Werk-ID','Werk']+list(range(1,53)): raise ValueError('Kolommen gewijzigd')
    for row in ws.iter_rows(min_row=2,max_col=54,values_only=True):
        if all(v is None for v in row): continue
        ident=row[0]
        if type(ident) is not int or ident not in ids or ident in seen: raise ValueError('Ongeldig of dubbel werk-ID')
        seen.add(ident)
        for week,v in enumerate(row[2:],1):
            old=snapshot.get((ident,week))
            if v==old: continue
            if v is None: raise ValueError('Gebruik 0 om bezetting te verwijderen')
            if type(v) not in (int,float) or not math.isfinite(v) or v<0: raise ValueError('Ongeldige bezetting')
            result.append(dict(work=ident,week=week,count=v,expected=old))
    if seen!=ids: raise ValueError('Werkregels ontbreken')
    return result
