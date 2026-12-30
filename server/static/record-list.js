async function renderRecordList(module, label, rights, ticket) {
  const panel = el('actions'), output = el('data');
  const search = node('input', undefined, node('label', 'Zoeken ', panel));
  search.type = 'search';
  const filter = node('select', undefined, node('label', 'Status ', panel));
  filter.setAttribute('aria-label','Status');
  for (const [value, title] of [['active','Actief'], ['archived','Gearchiveerd'], ['all','Alle']])
    node('option', title, filter).value = value;
  const editor = node('div', undefined, panel);
  if(module==='people'&&role==='uitvoerder'&&rights.verkoop_view)node('p','Opslagtarief is het totale FTD-kostentarief per uur inclusief toeslag (niet alleen de toeslag).',panel);
  let items = [], revision = 0, contracts = new Map(), projectRates = new Map(), projectResults = new Map();
  const captions = {name:'Naam', inkoop:'Inkooptarief', verkoop:'Opslagtarief', customer_sell:'Verkooptarief'};
  const billingLabels={regie:'Regie',aanneemsom:'Aangenomen werk',gemengd:'Gemengd',archived:'Contract gearchiveerd'};
  const canOpenBilling=()=>['directie','administratie'].includes(role)&&screenRights.invoices!==false&&moduleRights.invoices?.view&&!denied.includes('billing_contracts_read');
  const openBilling=row=>{selectedBillingWork=row.id;return show('/billing/contracts','Facturatiemethode per werk')};
  const canViewProjectRate=()=>module==='works'&&role==='directie';
  const canViewProjectPrice=()=>module==='works'&&canOpenBilling();
  const moneyCents=value=>value==null?'Niet ingesteld':(value/100).toLocaleString('nl-NL',{style:'currency',currency:'EUR'});
  const projectPrice=row=>{
    const c=contracts.get(row.id);
    return !c||c.archived?'Niet ingesteld':c.mode==='regie'?'— (regie)':moneyCents(c.fixed_price_cents);
  };
  const projectRate=row=>row.archived?'—':moneyCents(projectRates.get(row.id)?.rate_cents);
  function openResult(row){
    editor.replaceChildren();
    const card=node('section',undefined,editor);card.className='dashboard-panel';card.id='project-result';
    renderProjectResults(card,[projectResults.get(row.id)].filter(Boolean),'Projectresultaat · '+row.name);
    button(card,'Sluiten',()=>editor.replaceChildren());
  }
  const canCreateContract=()=>canViewProjectPrice()&&moduleRights.invoices?.edit&&!denied.includes('billing_contracts_write');
  const canEditContract=c=>role==='directie'&&moduleRights.invoices?.contract_edit&&!denied.includes('billing_contract_edit')&&!c.archived&&!(c.changes||[]).length&&(c.terms||[]).every(t=>t.status==='planned');
  async function reopenPricing(id){
    await reload();
    if(ticket!==epoch)return;
    const updated=items.find(r=>r.id===id);
    if(updated)openPricing(updated);
  }
  function openPricing(row){
    editor.replaceChildren();
    const card=node('section',undefined,editor);
    card.className='content-card';
    card.id='project-pricing';
    node('h3','Prijsafspraken · '+row.name,card);
    if(canViewProjectPrice()){
      const c=contracts.get(row.id);
      node('p','Facturatiemethode: '+(billingLabels[row.billing_mode]||'Nog niet ingesteld'),card);
      node('p','Projectprijs excl. btw: '+projectPrice(row),card);
      if(!row.archived&&(!c?canCreateContract():canEditContract(c))){
        const f=node('form',undefined,card);
        f.className='project-contract-form';
        const mode=node('select',undefined,node('label','Facturatiemethode ',f));
        mode.setAttribute('aria-label','Projectfacturatiemethode');
        mode.required=true;
        node('option','Maak een keuze',mode).value='';
        for(const m of ['regie','aanneemsom','gemengd'])node('option',billingLabels[m],mode).value=m;
        mode.value=c?.mode||'';
        const amount=node('input',undefined,node('label','Projectprijs excl. btw ',f));
        amount.setAttribute('aria-label','Projectprijs excl. btw');
        amount.type='number';amount.min='0.01';amount.step='0.01';
        amount.value=c&&c.mode!=='regie'?(c.fixed_price_cents/100).toFixed(2):'';
        const terms=node('input',undefined,node('label','Termijnen in procenten ',f));
        terms.setAttribute('aria-label','Projecttermijnen in procenten');
        terms.placeholder='20;30;50';
        terms.value=(c?.terms||[]).map(t=>t.basis_points/100).join(';');
        node('p','Bij aangenomen of gemengd werk moeten de termijnen samen 100% zijn. Scheid percentages met puntkomma’s.',f);
        const save=node('button','Projectprijs opslaan',f);save.type='submit';
        const refresh=()=>{
          const fixed=['aanneemsom','gemengd'].includes(mode.value);
          amount.disabled=terms.disabled=!fixed;
          amount.required=terms.required=fixed;
        };
        mode.onchange=refresh;refresh();
        f.onsubmit=run(async()=>{
          if(!f.reportValidity())return;
          const fixed=mode.value!=='regie';
          const values=fixed?terms.value.split(';').map(v=>v.trim().replace(',','.')):[];
          if(fixed&&(!values.length||values.some(v=>!/^\d+(?:\.\d{1,2})?$/.test(v))))throw Error('Voer geldige termijnpercentages in, gescheiden door puntkomma’s.');
          const schedule=values.map((v,i)=>({basis_points:Math.round(Number(v)*100),label:c?.terms?.[i]?.label||'Termijn '+(i+1)}));
          if(fixed&&(schedule.some(t=>t.basis_points<=0)||schedule.reduce((n,t)=>n+t.basis_points,0)!==10000))throw Error('Termijnen moeten positief zijn en samen 100% bedragen.');
          const data={mode:mode.value,fixed_price:fixed?amount.value:0,terms:schedule};
          save.disabled=true;
          try{
            if(c)await api('/billing/contracts/'+c.id+'/edit',{...data,expected:{mode:c.mode,fixed_price_cents:c.fixed_price_cents,archived:Number(c.archived||0),terms:c.terms||[]}});
            else await api('/billing/contracts',{...data,work:row.id});
            await reopenPricing(row.id);
          }finally{save.disabled=false}
        });
      }else if(c&&!c.archived){
        node('p','Contractprijs is alleen-lezen wanneer wijziging niet is toegestaan of de facturatieketen al is gestart.',card);
      }
      if(!row.archived)button(card,'Volledig contract bekijken',()=>openBilling(row));
    }
    if(canViewProjectRate()){
      const r=projectRates.get(row.id);
      const f=node('form',undefined,card);
      f.className='project-rate-form';
      const input=node('input',undefined,node('label','Uurtarief excl. btw ',f));
      input.setAttribute('aria-label','Projectuurtarief excl. btw');
      input.type='number';input.min='0.01';input.max='100000';input.step='0.01';
      input.value=r?.rate_cents==null?'':(r.rate_cents/100).toFixed(2);
      input.readOnly=row.archived||!r;
      node('p','Dit verkooptarief geldt per uur en heeft voorrang op het medewerkerstarief. Eerder vastgelegde uren blijven ongewijzigd.',f);
      if(!input.readOnly){
        const save=node('button','Uurtarief opslaan',f);save.type='submit';
        const amount=()=>input.value===''?null:Math.round(input.valueAsNumber*100);
        const refresh=()=>{save.disabled=!input.checkValidity()||amount()===r.rate_cents};
        input.oninput=refresh;refresh();
        f.onsubmit=run(async()=>{
          if(!input.checkValidity()||amount()===r.rate_cents)return;
          save.disabled=true;
          try{
            await api('/works/sales-rates',{work:r.work,generation:r.generation,rate_cents:amount(),expected_rate_cents:r.rate_cents,assign_existing_sales:false});
            await reopenPricing(row.id);
          }finally{refresh()}
        });
      }
    }
    button(card,'Sluiten',()=>editor.replaceChildren());
  }
  const actions = {archive:'Archiveren', activate:'Activeren', delete:'Verwijderen'};
  function open(row, editable) {
    editor.replaceChildren();
    const form = node('form', undefined, editor);
    for (const [key, caption] of Object.entries(captions)) {
      if (key !== 'name' && (module !== 'people' || !rights[key+'_view'])) continue;
      const input = node('input', undefined, node('label', caption+' ', form));
      input.name = key;
      input.value = row?.[key] ?? '';
      input.readOnly = !editable || (key !== 'name' && !rights[key+'_edit']);
      input.required = !input.readOnly && key !== 'customer_sell';
      if (key !== 'name') { input.type = 'number'; input.step = '0.01'; input.min = key==='customer_sell'?'0.01':'0';input.setAttribute('aria-label',caption); }
      if(key==='customer_sell') input.placeholder='Nog niet ingesteld';
    }
    if(module==='works'&&row){
      node('p','Facturatiemethode: '+(billingLabels[row.billing_mode]||'Nog niet ingesteld'),form);
      if(canViewProjectPrice())node('p','Projectprijs excl. btw: '+projectPrice(row),form);
      if(canViewProjectRate())node('p','Uurtarief excl. btw: '+projectRate(row),form);
      if(canViewProjectPrice()||canViewProjectRate())button(form,'Prijsafspraken',()=>openPricing(row));
      if(!row.archived&&canOpenBilling())button(form,'Facturatiemethode instellen / bekijken',()=>openBilling(row));
    }
    if (editable) {
      node('button','Opslaan',form).type = 'submit';
      form.onsubmit = run(async () => {
        const data = row ? {id:row.id, generation:row.generation, expected:row, expected_name:row.name} : {};
        for (const input of form.querySelectorAll('input'))
          if (!input.readOnly) data[input.name] = input.type === 'number' ? (input.name==='customer_sell'&&input.value===''?null:input.valueAsNumber) : input.value;
        const result=await api('/'+module+'/manage', data);
        await reload();
        if(module==='works'&&!row&&canOpenBilling()&&moduleRights.invoices?.edit){selectedBillingWork=result.id;return show('/billing/contracts','Facturatiemethode per werk')}
      });
    }
    button(form, editable ? 'Annuleren' : 'Sluiten', () => editor.replaceChildren());
  }
  function draw() {
    output.replaceChildren();
    const table = node('table', undefined, output);
    const head = node('tr',undefined,node('thead',undefined,table));
    const rateKeys=module==='people'?['inkoop','verkoop','customer_sell'].filter(k=>rights[k+'_view']):[];
    for (const caption of ['Naam',...rateKeys.map(k=>captions[k]),...(module==='works'?['Facturatiemethode']:[]),...(canViewProjectPrice()?['Projectprijs excl. btw']:[]),...(canViewProjectRate()?['Uurtarief excl. btw','Resultaat excl. btw','Marge']:[]),'Status','Acties']) node('th',caption,head);
    const body = node('tbody',undefined,table);
    for (const row of items.filter(r => r.name.toLocaleLowerCase().includes(search.value.toLocaleLowerCase()))) {
      const tr = node('tr',undefined,body);
      node('td',row.name,tr);
      for(const key of rateKeys)node('td',row[key]==null?'Niet ingesteld':Number(row[key]).toLocaleString('nl-NL',{style:'currency',currency:'EUR'}),tr);
      if(module==='works')node('td',billingLabels[row.billing_mode]||'Nog niet ingesteld',tr);
      if(canViewProjectPrice())node('td',projectPrice(row),tr);
      if(canViewProjectRate()){
        node('td',projectRate(row),tr);
        const result=projectResults.get(row.id);
        node('td',result?.result_cents==null?'Onvolledig':moneyCents(result.result_cents),tr);
        node('td',formatProjectMargin(result),tr);
      }
      node('td',row.archived ? 'Gearchiveerd' : 'Actief',tr);
      const cell = node('td',undefined,tr);
      button(cell,'Bekijken',() => open(row,false));
      if(module==='works'&&!row.archived&&canOpenBilling())button(cell,'Facturatiemethode',()=>openBilling(row));
      if(canViewProjectPrice()||canViewProjectRate())button(cell,'Prijsafspraken',()=>openPricing(row));
      if(canViewProjectRate())button(cell,'Marge bekijken',()=>openResult(row));
      if (rights.edit && !row.archived) {
        button(cell,'✎ Bewerken',() => open(row,true));
        tr.ondblclick = e => { if (!e.target.closest('button')) open(row,true); };
      }
      for (const action of [row.archived ? 'activate' : 'archive','delete']) {
        if (!rights[action]) continue;
        button(cell,actions[action],async () => {
          if (action !== 'activate' && !confirm(row.name+' '+actions[action].toLowerCase()+'?')) return;
          await api('/records/'+module+'/'+row.id+'/'+action,{generation:row.generation});
          await reload();
        });
      }
      if (rights.history) button(cell,'Historie',async () => {
        const events = await api('/records/'+module+'/'+row.id+'/history');
        if (ticket !== epoch) return;
        editor.replaceChildren();
        node('strong','Historie · '+row.name,editor);
        for (const event of events) node('p',event.stamp+' UTC · '+event.actor+' · '+event.action,editor);
        if (!events.length) node('p','Geen geregistreerde wijzigingen',editor);
      });
    }
  }
  async function reload() {
    const version = ++revision;
    const [result, prices, rates, margins] = await Promise.all([api('/'+module+'?status='+filter.value),canViewProjectPrice()?api('/billing/contracts'):[],canViewProjectRate()?api('/works/sales-rates'):[],canViewProjectRate()?api('/finance/project-results'):[]]);
    if (ticket !== epoch || version !== revision) return;
    contracts=new Map(prices.map(c=>[c.work,c]));projectRates=new Map(rates.map(r=>[r.work,r]));
    projectResults=new Map(margins.map(r=>[r.work,r]));
    items = result; editor.replaceChildren(); draw();
  }
  if (rights.add) button(panel,'＋ Toevoegen',() => open(null,true));
  search.oninput = draw;
  filter.onchange = run(reload);
  await reload();
}
