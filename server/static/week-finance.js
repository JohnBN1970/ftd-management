/* FTD supervisor statement. All financial calculations are server-side. */
const weekFinanceEuro = cents => cents == null ? 'Onbekend' :
 new Intl.NumberFormat('nl-NL',{style:'currency',currency:'EUR'}).format(cents/100);
const weekFinanceHours = value => new Intl.NumberFormat('nl-NL',{maximumFractionDigits:4}).format(value)+' u';
const weekFinanceStatus = {open:'Open',submitted:'Ingediend',approved:'Goedgekeurd',draft:'Concept',rejected:'Afgewezen',paid:'Betaald'};
let financeSelection=null;
function canWeekFinance(){
 return ['uitvoerder','directie'].includes(role)&&screenRights.hours!==false&&screenRights.expenses!==false&&
  moduleRights.hours?.view!==false&&moduleRights.hours?.week_finance===true&&moduleRights.expenses?.view!==false&&
  moduleRights.people?.inkoop_view===true&&moduleRights.people?.verkoop_view===true&&
  !['week_finance_read','hours_read','expenses_read'].some(k=>denied.includes(k));
}
function isoWeekFor(d){
 const m=new Date(d);m.setUTCDate(m.getUTCDate()-((m.getUTCDay()+6)%7));
 const th=new Date(m);th.setUTCDate(th.getUTCDate()+3);
 const year=th.getUTCFullYear();
 return {year,week:1+Math.round((m-isoMonday(year,1))/604800000)};
}
function currentFinanceWeek(){
 const d=new Date();return isoWeekFor(new Date(Date.UTC(d.getFullYear(),d.getMonth(),d.getDate())));
}
function openWeekFinance(selection=currentFinanceWeek()){
 financeSelection=selection;
 return show('/hours/week-finance','Financieel weekoverzicht');
}
async function addWeekFinanceCard(grid,ticket){
 if(!canWeekFinance())return;
 const selection=currentFinanceWeek();
 const previous=isoWeekFor(new Date(isoMonday(selection.year,selection.week).getTime()-604800000));
 const card=node('section',undefined,grid);card.className='dashboard-card';
 node('h3','Financieel weekoverzicht',card);
 const currentAmount=node('p','Deze week laden…',card);
 const previousAmount=node('p','Vorige week laden…',card);
 button(card,'Deze week bekijken',()=>openWeekFinance(selection));
 button(card,'Vorige week bekijken',()=>openWeekFinance(previous));
 const fill=async(period,result)=>{
  try{
   const report=await api('/hours/week-finance/'+period.year+'/'+period.week);
   if(ticket!==epoch)return;
   result.textContent='Week '+period.week+': '+weekFinanceEuro(report.registered.total_cents)+' inclusief declaraties • '+(report.complete?'uren afgesloten, declaraties beoordeeld':'voorlopige stand');
  }catch(e){if(ticket===epoch)result.textContent='Week '+period.week+': bedrag niet beschikbaar.'}
 };
 await Promise.all([fill(selection,currentAmount),fill(previous,previousAmount)]);
}
async function showWeekFinance(){
 const ticket=++epoch;
 current='/hours/week-finance';
 el('heading').textContent='Financieel weekoverzicht';
 const a=el('actions'),out=el('data');a.replaceChildren();out.replaceChildren();
 let selection=financeSelection||currentFinanceWeek();
 const year=node('input',undefined,node('label','Jaar ',a));year.type='number';year.min='2020';year.max='2100';year.value=selection.year;
 const week=node('input',undefined,node('label','Week ',a));week.type='number';week.min='1';week.max='53';week.value=selection.week;
 const change=async offset=>{
  const y=Number(year.value),w=Number(week.value);
  if(!Number.isInteger(y)||y<2020||y>2100||!Number.isInteger(w)||w<1||w>53)throw Error('Kies een geldige week en jaar');
  const next=isoWeekFor(new Date(isoMonday(y,w).getTime()+offset*604800000));
  if(next.year<2020||next.year>2100)return;
  year.value=next.year;week.value=next.week;await load();
 };
 button(a,'Vorige week',()=>change(-1));button(a,'Volgende week',()=>change(1));
 button(a,'Vernieuwen',()=>load());
 button(a,'Declaraties',()=>show('/expenses','Declaraties'));
 let sequence=0;
 const load=async()=>{
  const id=++sequence,y=Number(year.value),w=Number(week.value);
  out.replaceChildren();node('p','Weekoverzicht laden…',out);
  try{
   const r=await api('/hours/week-finance/'+encodeURIComponent(y)+'/'+encodeURIComponent(w));
   if(ticket!==epoch||id!==sequence)return;
   financeSelection={year:y,week:w};renderWeekFinance(out,r);
  }catch(e){
   if(ticket===epoch&&id===sequence){out.replaceChildren();node('p',e.message,out);}
  }
 };
 year.onchange=run(load);week.onchange=run(load);
 await load();
}
function renderWeekFinance(out,r){
 out.replaceChildren();
 const root=node('section',undefined,out);root.className='week-finance';
 const money=weekFinanceEuro,hours=weekFinanceHours;
 node('p',r.start+' t/m '+r.end+' • '+(r.complete?'Afgesloten urenweek, declaraties beoordeeld':r.closed?'Uren afgesloten; financiële stand nog niet volledig':'Voorlopige weekstand'),root);
 const grid=node('div',undefined,root);grid.className='dashboard-grid week-finance-summary';
 for(const [label,value] of [
  ['Geregistreerde uren',hours(r.registered.hours)],
  ['Inkoop uren',money(r.registered.buy_cents)],
  ['Opslagbedrag uren',money(r.registered.markup_cents)],
  ['Uren inclusief opslag',money(r.registered.all_in_cents)],
  ['Declaraties (incl. btw)',money(r.registered.expense_cents)],
  ['Totaal weekbedrag',money(r.registered.total_cents)],
  ['Goedgekeurd totaal',money(r.approved.total_cents)],
  ['Nog te beoordelen',money(r.pending.total_cents)]
 ]){
  const card=node('section',undefined,grid);card.className='dashboard-card';
  node('h3',label,card);node('strong',value,card);
 }
 node('p','Opslagtarief is het uurbedrag inclusief opslag. Declaraties worden één keer toegevoegd tegen bonbedrag inclusief btw, zonder extra opslag. Afgewezen declaraties tellen niet mee.',root);
 if(r.registered.missing_buy_hours||r.registered.missing_all_in_hours){
  const alert=node('p','Ontbrekende tariefgegevens: '+hours(r.registered.missing_buy_hours)+' inkoop en '+hours(r.registered.missing_all_in_hours)+' opslagtarief. Historische tarieven worden niet achteraf ingevuld. Onbekende bedragen worden niet als nul geteld.',root);
  alert.className='week-finance-warning';
 }
 function table(title,columns,lines,draw){
  node('h3',title,root);
  if(!lines.length){node('p','Geen regels voor deze week.',root);return}
  const wrapper=node('div',undefined,root);wrapper.className='week-finance-table';
  const t=node('table',undefined,wrapper),head=node('thead',undefined,t),tr=node('tr',undefined,head);
  for(const name of columns){const th=node('th',name,tr);th.scope='col'}
  const body=node('tbody',undefined,t);
  for(const line of lines){const row=node('tr',undefined,body);draw(row,line)}
 }
 const cells=(row,values)=>values.forEach(v=>node('td',String(v),row));
 const group=(row,item,label,includeExpenses)=>{
  const t=item.registered;
  cells(row,[label,hours(t.hours),money(t.buy_cents),money(t.markup_cents),money(t.all_in_cents),
    ...(includeExpenses?[money(t.expense_cents)]:[]),money(t.total_cents),money(item.approved.total_cents),money(item.pending.total_cents)]);
 };
 table('Per project',['Project','Uren','Inkoop','Opslag','Uren incl. opslag','Declaraties','Totaal','Goedgekeurd','Open'],r.projects,
  (row,item)=>group(row,item,item.project,true));
 table('Per medewerker (uren)',['Medewerker','Uren','Inkoop','Opslag','Uren incl. opslag','Totaal','Goedgekeurd','Open'],r.employees,
  (row,item)=>group(row,item,item.employee,false));
 node('p','Declaraties horen bij het project en de indiener, niet bij een individuele monteur. Ze zijn uitsluitend opgenomen in de project- en weektotalen.',root);
 table('Huidige tarieven voor deze week',['Medewerker','Inkoop / uur','Opslag / uur','Opslagtarief incl. / uur'],r.current_rates,
  (row,item)=>cells(row,[item.employee,money(item.buy_rate_cents),money(item.markup_rate_cents),money(item.all_in_rate_cents)]));
 table('Urenregistraties',['Datum','Project','Medewerker','Status','Uren','Inkoop / uur','Opslag / uur','Opslagtarief incl. / uur','Totaal'],r.hour_lines,
  (row,item)=>cells(row,[item.day,item.project,item.employee,weekFinanceStatus[item.status]||item.status,hours(item.hours),
   money(item.buy_rate_cents),money(item.markup_rate_cents),money(item.all_in_rate_cents),money(item.all_in_cents)]));
 const categories={parking:'Parkeren',material:'Materialen',other:'Overig'};
 table('Declaraties',['Datum','Project','Categorie','Omschrijving','Status','Bedrag incl. btw','Bon'],r.expenses,(row,e)=>{
  cells(row,[e.day,e.project,categories[e.category]||e.category,e.description,weekFinanceStatus[e.status]||e.status,money(e.total_cents)]);
  const cell=node('td',undefined,row);
  if(e.has_receipt&&!denied.includes('expenses_receipt_read'))button(cell,'Bon bekijken',async()=>{
   const response=await fetch('/expenses/'+e.id+'/receipt',{headers:{Authorization:'Bearer '+token},cache:'no-store',redirect:'error'});
   if(!response.ok)throw Error('Bon kon niet worden opgehaald');
   const blob=await response.blob(),url=URL.createObjectURL(blob),link=node('a');
   link.href=url;link.download=(e.number||'bon-'+e.id)+(blob.type==='application/pdf'?'.pdf':blob.type==='image/png'?'.png':'.jpg');
   link.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
  });else node('span','—',cell);
 });
}
