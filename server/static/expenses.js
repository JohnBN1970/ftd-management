let expenseReturn=[];
async function showExpenses(){
 if(current!=='/expenses')return;
 const old=document.getElementById('expense-panel');
 if(old)old.remove();

 const panel=document.createElement('section');
 panel.id='expense-panel';
 panel.className='expense-panel';
 el('data').append(panel);

 const make=(tag,parent,value)=>{
  const e=document.createElement(tag);
  if(value!==undefined)e.textContent=value;
  parent.append(e);
  return e;
 };

 const btn=(parent,label,fn)=>{
  const b=make('button',parent,label);
  b.type='button';
  b.onclick=async()=>{
   b.disabled=true;
   try{await fn()}
   catch(e){alert(e.message)}
   finally{b.disabled=false}
  };
  return b;
 };

 const field=(parent,label,type='text')=>{
  const wrap=make('label',parent);
  make('span',wrap,label);
  const input=make('input',wrap);
  input.type=type;
  input.setAttribute('aria-label',label);
  return input;
 };

 const money=c=>new Intl.NumberFormat('nl-NL',{
  style:'currency',currency:'EUR'
 }).format(c/100);

 const today=()=>{
  const d=new Date();
  return d.getFullYear()+'-'+
   String(d.getMonth()+1).padStart(2,'0')+'-'+
   String(d.getDate()).padStart(2,'0');
 };

 const rights=moduleRights.expenses||{};
 const can=(op,endpoint)=>
  rights[op]!==false&&!denied.includes(endpoint);

 const labels={
  parking:'Parkeren',
  material:'Materialen',
  other:'Overige'
 };

 const statuses={
  draft:'Concept',
  submitted:'Ingediend',
  approved:'Goedgekeurd',
  rejected:'Afgekeurd',
  paid:'Betaald'
 };

 btn(panel,'Sluiten',()=>{const [path,label]=expenseReturn;const fallback=menus.find(([l,p,allowed])=>p!=='/expenses'&&allowed()&&screenRights[screenForPath[p]]!==false&&!denied.includes(menuEndpoint[p]));return path?show(path,label):fallback?show(fallback[1],fallback[0]):undefined;});

 const list=await api('/expenses');
 if(!panel.isConnected)return;

 const cards=make('div',panel);
 cards.className='expense-grid';

 for(const [status,label] of Object.entries(statuses)){
  const items=list.filter(r=>r.status===status);
  const card=make('section',cards);
  card.className='dashboard-card';
  make('small',card,label+' ('+items.length+')');
  make('h3',card,money(items.reduce(
   (n,r)=>n+r.total_cents,0
  )));
 }

 const formHost=make('div',panel);

 async function edit(record=null){
  formHost.replaceChildren();

  const f=make('form',formHost);
  f.className='expense-form';

  make('h3',f,record?'Declaratie wijzigen':'Nieuwe declaratie');

  const split=make('div',f);
  split.className='expense-receipt-workspace';
  const left=make('section',split);
  left.className='expense-receipt-pane';
  const right=make('div',split);
  right.className='expense-entry-pane';
  let category=record?.category||'parking';
  const types=make('div',f);
  types.className='expense-types';

  const typeButtons=[];
  for(const [key,label] of Object.entries(labels)){
   const b=btn(types,label,()=>{
    category=key;
    for(const [k,item] of typeButtons)
     item.classList.toggle('selected',k===category);
   });
   typeButtons.push([key,b]);
   b.classList.toggle('selected',key===category);
  }

  const projectLabel=make('label',f);
  make('span',projectLabel,'Project');
  const project=make('select',projectLabel);
  project.required=true;
  project.setAttribute('aria-label','Project');

  const blank=make('option',project,'Selecteer project');
  blank.value='';

  const available=await api('/works');
  for(const w of available){
   const o=make('option',project,w.name);
   o.value=w.id;
  }

  project.value=record?.work||'';

  const day=field(f,'Datum','date');
  day.value=record?.day||today();
  day.max=today();
  day.required=true;

  const supplier=field(f,'Leverancier / locatie');
  supplier.value=record?.supplier||'';
  supplier.maxLength=250;

  const description=field(f,'Omschrijving');
  description.value=record?.description||'';
  description.required=true;
  description.maxLength=2000;

  const total=field(f,'Bedrag inclusief btw (€)','number');
  total.min='0.01';
  total.max='100000';
  total.step='0.01';
  total.required=true;
  total.value=record?(record.total_cents/100).toFixed(2):'';

  const vat=field(f,'Btw-bedrag volgens bon (€)','number');
  vat.min='0';
  vat.step='0.01';
  vat.value=record?(record.vat_cents/100).toFixed(2):'0.00';

  const vatButtons=make('div',f);
  vatButtons.className='expense-types';

  for(const rate of [0,9,21]){
   btn(vatButtons,rate+'% btw',()=>{
    const cents=Math.round(Number(total.value)*100);
    vat.value=(Math.round(cents*rate/(100+rate))/100).toFixed(2);
   });
  }

  const net=make('strong',f);
  const calculate=()=>{
   net.textContent='Exclusief btw: '+money(
    Math.round(Number(total.value||0)*100)-
    Math.round(Number(vat.value||0)*100)
   );
  };
  total.oninput=calculate;
  vat.oninput=calculate;
  vatButtons.addEventListener('click',calculate);
  calculate();

  const receipt=field(left,'Bon fotograferen of toevoegen','file');
  receipt.accept='image/jpeg,image/png,application/pdf';

  const drop=make('button',left,'Sleep hier je bon naartoe of klik om te kiezen');
  drop.type='button';
  drop.className='expense-dropzone';
  drop.onclick=()=>receipt.click();
  const preview=make('div',left);
  preview.className='expense-receipt-preview';
  let previewUrl='',rotation=0,zoom=1;
  function showPreview(blob){
   if(previewUrl)URL.revokeObjectURL(previewUrl);
   previewUrl=URL.createObjectURL(blob);
   preview.replaceChildren();
   const isPdf=blob.type==='application/pdf';
   const item=make(isPdf?'iframe':'img',preview);
   item.src=previewUrl+(isPdf?'#view=FitH&zoom=page-width':'');
   item.title='Bonvoorbeeld';
   item.setAttribute('alt','Bonvoorbeeld');
   rotation=0;zoom=1;
   if(isPdf)return; // Native PDF toolbar handles zoom and page navigation.
   const controls=make('div',preview);
   controls.className='expense-types';
   for(const [label,change] of [['Vergroten',()=>zoom=Math.min(3,zoom+.25)],['Verkleinen',()=>zoom=Math.max(.5,zoom-.25)],['Draaien',()=>rotation+=90]]){
    btn(controls,label,()=>{change();item.className='receipt-zoom-'+Math.round(zoom*4)+' receipt-rotate-'+(rotation%360)});
   }
  }
  const observer=new MutationObserver(()=>{if(!f.isConnected){if(previewUrl)URL.revokeObjectURL(previewUrl);observer.disconnect()}});
  observer.observe(panel.parentElement,{childList:true,subtree:true});
  drop.ondragover=e=>{e.preventDefault()};
  drop.ondrop=e=>{e.preventDefault();if(e.dataTransfer.files.length){receipt.files=e.dataTransfer.files;receipt.dispatchEvent(new Event('change'))}};
  if(record?.has_receipt&&can('view','expenses_receipt_read')){
   fetch('/expenses/'+record.id+'/receipt',{headers:{Authorization:'Bearer '+token},cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.blob()}).then(b=>{if(f.isConnected&&!receipt.files.length)showPreview(b)}).catch(()=>{});
  }
  make('small',left,record?.has_receipt?
   'Bestaande bon aanwezig. Nieuwe upload vervangt deze.':
   'Een bon is verplicht bij indiening.');

  async function prepareReceipt(file){
   if(!file)return null;
   let blob=file;

   if(file.type.startsWith('image/')&&file.size>1000000){
    const bitmap=await createImageBitmap(file);
    const scale=Math.min(1,1600/Math.max(
     bitmap.width,bitmap.height
    ));
    const canvas=document.createElement('canvas');
    canvas.width=Math.max(1,Math.round(bitmap.width*scale));
    canvas.height=Math.max(1,Math.round(bitmap.height*scale));
    canvas.getContext('2d').drawImage(
     bitmap,0,0,canvas.width,canvas.height
    );
    bitmap.close();
    blob=await new Promise(resolve=>
     canvas.toBlob(resolve,'image/jpeg',0.75)
    );
   }

   if(!blob||blob.size>1400000)
    throw Error('Bon is te groot. Maximaal 1,4 MB.');

   const data=await new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=reject;
    reader.readAsDataURL(blob);
   });

   return {mime:blob.type,data};
  }

  const ocrStatus=make('small',left,'');
  const review=field(f,'Ik heb de herkende bongegevens gecontroleerd','checkbox');
  review.parentElement.className='expense-ocr-review';
  review.parentElement.hidden=true;
  let ocrUsed=false;
  let reading=false,sequence=0;
  async function readReceipt(){
   const file=receipt.files[0];
   if(!file)return;
   if(!can('edit','expenses_ocr'))return;
   if(!project.value){ocrStatus.textContent='Selecteer een project om de bon automatisch uit te lezen.';return}
   const run=++sequence;
   const work=project.value;
   reading=true;
   ocrStatus.textContent='Bon wordt uitgelezen...';
   try{
    const attachment=await prepareReceipt(file);
    const result=await api('/expenses/ocr',{...attachment,work:Number(project.value)});
    if(run!==sequence||receipt.files[0]!==file||project.value!==work||!f.isConnected)return;
    if(result.supplier)supplier.value=result.supplier;
    if(result.day)day.value=result.day;
    if(Number.isInteger(result.total_cents))total.value=(result.total_cents/100).toFixed(2);
    if(Number.isInteger(result.vat_cents))vat.value=(result.vat_cents/100).toFixed(2);
    calculate();
    ocrUsed=true;
    review.parentElement.hidden=false;
    review.checked=false;
    const missing=[];
    if(!result.supplier)missing.push('leverancier');
    if(!result.day)missing.push('datum');
    if(!Number.isInteger(result.total_cents))missing.push('totaalbedrag');
    if(!Number.isInteger(result.vat_cents))missing.push('btw-bedrag');
    ocrStatus.textContent=missing.length?'Niet herkend: '+missing.join(', ')+'. Vul deze gegevens zelf in en controleer de bon.':'Controleer alle herkende gegevens.';
   }catch(e){
    ocrStatus.textContent='Bon niet uitgelezen. Handmatige invoer blijft mogelijk.';
   }finally{if(run===sequence)reading=false}
  }
  receipt.addEventListener('change',()=>{
   sequence++;reading=false;review.checked=false;
   if(receipt.files[0]){showPreview(receipt.files[0]);readReceipt()}
  });
  project.addEventListener('change',()=>{sequence++;reading=false;if(receipt.files[0])readReceipt()});
  for(const node of [...f.children])if(node!==split&&node.tagName!=='H3')right.append(node);
  let saved=record;
  let receiptReady=!!record?.has_receipt;
  let busy=false;

  async function save(submit){
   if(busy||!f.reportValidity())return;
   if(reading)throw Error('Wacht tot de bon is uitgelezen.');
   if(submit&&ocrUsed&&!review.checked)throw Error('Controleer eerst de herkende bongegevens.');
   busy=true;
   for(const b of f.querySelectorAll('button'))b.disabled=true;

   try{
    const attachment=await prepareReceipt(receipt.files[0]);

    if(submit&&!attachment&&!receiptReady)
     throw Error('Voeg eerst een bon toe.');

    const gross=Math.round(Number(total.value)*100);
    const tax=Math.round(Number(vat.value)*100);

    if(tax<0||tax>gross)
     throw Error('Controleer het btw-bedrag.');

    const data={
     work:Number(project.value),
     category,
     day:day.value,
     supplier:supplier.value,
     description:description.value,
     total_cents:gross,
     vat_cents:tax
    };

    if(saved){
     data.id=saved.id;
     data.revision=saved.revision;
    }

    saved=await api('/expenses/save',data);

    if(attachment){
     const result=await api(
      '/expenses/'+saved.id+'/receipt',
      {...attachment,revision:saved.revision}
     );
     saved.revision=result.revision;
     receiptReady=true;
     receipt.value='';
    }

    if(submit){
     await api('/expenses/'+saved.id+'/submit',{
      revision:saved.revision
     });
    }

    await showExpenses();
   }finally{
    busy=false;
    for(const b of f.querySelectorAll('button'))b.disabled=false;
   }
  }

  f.onsubmit=e=>e.preventDefault();

  const actions=make('div',right);
  actions.className='expense-types';

  btn(actions,'Concept opslaan',()=>save(false));

  if(can('submit','expenses_submit'))
   btn(actions,'Indienen',()=>save(true)).className='expense-primary';

  btn(actions,'Annuleren',()=>formHost.replaceChildren());
 }

 if(['directie','uitvoerder'].includes(role)&&
    can('edit','expenses_save')){
  btn(panel,'+ Nieuwe declaratie',()=>edit())
   .className='expense-primary';
 }

 const filters=make('div',panel);
 filters.className='expense-types';

 const filter=make('select',filters);
 for(const [key,label] of [
  ['','Alle statussen'],...Object.entries(statuses)
 ]){
  const o=make('option',filter,label);
  o.value=key;
 }

 const search=make('input',filters);
 search.placeholder='Zoek project of declaratie';

 const host=make('div',panel);

 async function download(r){
  const response=await fetch(
   '/expenses/'+r.id+'/receipt',{
    headers:{Authorization:'Bearer '+token},
    cache:'no-store'
   }
  );

  if(!response.ok)throw Error('Bon niet beschikbaar');

  const blob=await response.blob();
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download=r.number+(
   blob.type==='application/pdf'?'.pdf':
   blob.type==='image/png'?'.png':'.jpg'
  );
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }

 function draw(){
  host.replaceChildren();

  const selected=list.filter(r=>
   (!filter.value||r.status===filter.value)&&
   [r.project,r.number,r.owner,r.description].join(' ')
    .toLowerCase().includes(search.value.toLowerCase())
  );

  if(!selected.length)
   make('p',host,'Geen declaraties gevonden.');

  for(const r of selected){
   const card=make('article',host);
   card.className='dashboard-panel';

   make('small',card,r.number+' · '+statuses[r.status]);
   make('h3',card,labels[r.category]+' — '+money(r.total_cents));
   make('p',card,r.project+' · '+r.day+' · '+r.owner);
   make('p',card,r.description);

   if(r.supplier)make('p',card,r.supplier);
   if(r.review_note)make('p',card,'Beoordeling: '+r.review_note);

   if(r.has_receipt&&can('view','expenses_receipt_read')){
    const split=make('div',card);
    split.className='expense-receipt-workspace';
    const left=make('section',split);
    left.className='expense-receipt-pane';
    const right=make('section',split);
    right.className='expense-entry-pane';
    for(const node of [...card.children])if(node!==split)right.append(node);
    make('strong',right,'Exclusief btw: '+money(r.total_cents-r.vat_cents));
    make('p',right,'Btw: '+money(r.vat_cents));
    const preview=make('div',left);
    preview.className='expense-receipt-preview';
    btn(left,'Bon tonen',async()=>{
     const response=await fetch('/expenses/'+r.id+'/receipt',{headers:{Authorization:'Bearer '+token},cache:'no-store'});
     if(!response.ok)throw Error('Bon niet beschikbaar');
     const blob=await response.blob();
     if(!card.isConnected)return;
     const url=URL.createObjectURL(blob);
     preview.replaceChildren();
     const item=make(blob.type==='application/pdf'?'iframe':'img',preview);
     item.src=url;item.title='Originele bon';item.alt='Originele bon';
     const observer=new MutationObserver(()=>{if(!item.isConnected){URL.revokeObjectURL(url);observer.disconnect()}});
     observer.observe(panel.parentElement,{childList:true,subtree:true});
    });
   }
   const actions=make('div',card.querySelector('.expense-entry-pane')||card);
   actions.className='expense-types';

   if(r.has_receipt&&can('view','expenses_receipt_read'))
    btn(actions,'Bon bekijken',()=>download(r));

   if(['draft','rejected'].includes(r.status)&&
      ['directie','uitvoerder'].includes(role)&&
      can('edit','expenses_save')){
    btn(actions,'Bewerken',()=>edit(r));
   }

   if(r.status==='submitted'&&role==='directie'&&
      r.owner!==accountName&&can('approve','expenses_review')){

    btn(actions,'Goedkeuren',async()=>{
     if(!confirm('Declaratie goedkeuren?'))return;
     await api('/expenses/'+r.id+'/review',{
      revision:r.revision,status:'approved'
     });
     await showExpenses();
    });

    btn(actions,'Afkeuren',async()=>{
     const note=prompt('Reden van afkeuring');
     if(!note?.trim())return;
     await api('/expenses/'+r.id+'/review',{
      revision:r.revision,status:'rejected',note
     });
     await showExpenses();
    });
   }

   if(r.status==='approved'&&
      ['directie','administratie'].includes(role)&&
      can('payment','expenses_paid')){

    btn(actions,'Betaald registreren',async()=>{
     const reference=prompt('Betaalreferentie');
     if(!reference?.trim())return;
     const day=prompt('Betaaldatum',today());
     if(!day)return;
     await api('/expenses/'+r.id+'/paid',{
      revision:r.revision,reference,day
     });
     await showExpenses();
    });
   }
  }
 }

 filter.onchange=draw;
 search.oninput=draw;
 draw();

 if(['directie','administratie'].includes(role)&&
    can('view','expenses_totals')){

  const totals=await api('/expenses/totals');
  make('h3',panel,'Goedgekeurde projectkosten');

  for(const r of totals){
   const card=make('section',panel);
   card.className='dashboard-panel';
   make('strong',card,r.project);
   make('p',card,'Totaal: '+money(r.total_cents));
   make('p',card,'Exclusief btw: '+money(r.net_cents));
   make('p',card,'Nog te vergoeden: '+money(r.open_cents));
  }
 }
}
