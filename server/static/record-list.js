async function renderRecordList(module, label, rights, ticket) {
  const panel = el('actions'), output = el('data');
  const search = node('input', undefined, node('label', 'Zoeken ', panel));
  search.type = 'search';
  const filter = node('select', undefined, node('label', 'Status ', panel));
  filter.setAttribute('aria-label','Status');
  for (const [value, title] of [['active','Actief'], ['archived','Gearchiveerd'], ['all','Alle']])
    node('option', title, filter).value = value;
  const editor = node('div', undefined, panel);
  let items = [], revision = 0;
  const captions = {name:'Naam', inkoop:'Inkooptarief', verkoop:'Opslagtarief', customer_sell:'Verkooptarief'};
  const billingLabels={regie:'Regie',aanneemsom:'Aangenomen werk',gemengd:'Gemengd',archived:'Contract gearchiveerd'};
  const canOpenBilling=()=>['directie','administratie'].includes(role)&&screenRights.invoices!==false&&moduleRights.invoices?.view&&!denied.includes('billing_contracts_read');
  const openBilling=row=>{selectedBillingWork=row.id;return show('/billing/contracts','Facturatiemethode per werk')};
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
    for (const caption of ['Naam',...rateKeys.map(k=>captions[k]),...(module==='works'?['Facturatiemethode']:[]),'Status','Acties']) node('th',caption,head);
    const body = node('tbody',undefined,table);
    for (const row of items.filter(r => r.name.toLocaleLowerCase().includes(search.value.toLocaleLowerCase()))) {
      const tr = node('tr',undefined,body);
      node('td',row.name,tr);
      for(const key of rateKeys)node('td',row[key]==null?'Niet ingesteld':Number(row[key]).toLocaleString('nl-NL',{style:'currency',currency:'EUR'}),tr);
      if(module==='works')node('td',billingLabels[row.billing_mode]||'Nog niet ingesteld',tr);
      node('td',row.archived ? 'Gearchiveerd' : 'Actief',tr);
      const cell = node('td',undefined,tr);
      button(cell,'Bekijken',() => open(row,false));
      if(module==='works'&&!row.archived&&canOpenBilling())button(cell,'Facturatiemethode',()=>openBilling(row));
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
    const result = await api('/'+module+'?status='+filter.value);
    if (ticket !== epoch || version !== revision) return;
    items = result; editor.replaceChildren(); draw();
  }
  if (rights.add) button(panel,'＋ Toevoegen',() => open(null,true));
  search.oninput = draw;
  filter.onchange = run(reload);
  await reload();
}
