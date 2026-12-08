for (const panel of document.querySelectorAll('.data03-panel')) {
 const years=panel.dataset.scenario==='TRANSITIONS'?[2023,2024,2025]:[2025];
 const controls=document.createElement('div');controls.className='data03-controls';
 const selects=years.map(year=>{
  const label=document.createElement('label');label.textContent='Загрузка за '+year;
  const select=document.createElement('select');select.dataset.year=year;label.append(select);controls.append(label);return select;
 });
 const innLabel=panel.querySelector('.data03-inn').closest('label');innLabel.before(controls);controls.append(innLabel);
 function refresh(){for(const select of selects){const previous=select.value;select.replaceChildren();const year=Number(select.dataset.year);
  const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='Выберите загрузку';select.append(placeholder);
  for(const b of state.batches.filter(b=>b.status==='COMPLETED' && b.snapshot_date===`${year+1}-08-10`)){
   const opt=document.createElement('option');opt.value=String(b.batch_id);opt.textContent=`№ ${b.batch_id} | ${b.source_name}`;select.append(opt);
   if(b.source_name===`${year}_employers.csv`)select.value=opt.value;
  }if([...select.options].some(o=>o.value===previous)&&previous)select.value=previous;
 }}
 refresh();document.addEventListener('batches-loaded',refresh);
 const button=panel.querySelector('.data03-run'), out=panel.querySelector('.data03-output');
 const actions=RC3.el('div',null,'rc3-inline-actions'), savedSelect=RC3.el('select');savedSelect.setAttribute('aria-label','Сохраненный эксперимент');
 const reload=RC3.el('button','Обновить список моделей','secondary-button'), apply=RC3.el('button','Применить сохраненную модель','secondary-button');reload.type=apply.type='button';
 actions.append(savedSelect,reload,apply);button.after(actions);
 function clearSaved(){savedSelect.replaceChildren(new Option('Сохраненный эксперимент',''));apply.disabled=true;}
 clearSaved();for(const s of selects)s.addEventListener('change',clearSaved);
 async function refreshSaved(){const batch=selects.find(s=>s.dataset.year==='2025').value;clearSaved();if(!batch)return;try{const rows=await api('/api/data03/'+panel.dataset.scenario+'/saved?batch_2025='+encodeURIComponent(batch));if(batch!==selects.find(s=>s.dataset.year==='2025').value)return;const matching=rows.filter(row=>!row.batch_ids||selects.every(s=>String(row.batch_ids[s.dataset.year])===s.value));for(const row of matching)savedSelect.append(new Option('№ '+row.run_id+' · '+row.created_at.slice(0,10),row.run_id));if(matching.length){savedSelect.value=String(matching[0].run_id);apply.disabled=false;}}catch(e){out.textContent=e.message;}}
 reload.addEventListener('click',refreshSaved);savedSelect.addEventListener('change',()=>apply.disabled=!savedSelect.value);
 button.textContent='Обучить и сохранить модели';
 button.addEventListener('click',()=>calculate(false));apply.addEventListener('click',()=>calculate(true));
 async function calculate(useSaved) {
  const inn=panel.querySelector('.data03-inn').value.trim();
  if(inn && !/^\d{10}$/.test(inn)){out.textContent='Укажите десятизначный ИНН.';return;}
  if(!useSaved&&selects.some(s=>!s.value)){out.textContent='Выберите все требуемые загрузки.';return;}
  if(useSaved&&(!inn||!savedSelect.value)){out.textContent='Выберите сохраненный эксперимент и ИНН.';return;}
  const params=new URLSearchParams();for(const s of selects)params.set('batch_'+s.dataset.year,s.value);if(inn)params.set('inn',inn);
  button.disabled=true;apply.disabled=true; out.textContent=useSaved?'Применение модели…':'Выполняется обучение и проверка…';
  try {
   const base='/api/data03/'+panel.dataset.scenario;
   const r=useSaved?await api(base+'/saved/'+encodeURIComponent(savedSelect.value)+'/predict?inn='+encodeURIComponent(inn)):await api(base+'/train?'+params.toString(),{method:'POST'});
   out.replaceChildren();
   const add=(tag,txt,parent=out)=>{const n=document.createElement(tag);n.textContent=txt;parent.append(n);return n;};
   if(r.saved_run_id)add('p',`Эксперимент № ${r.saved_run_id} · ${r.applied_without_training?'Применение без обучения':'Модели сохранены'}`).className='rc3-source';
   add('p',`Обучение: ${r.train_count} (${r.train_period}). Проверка: ${r.test_count} (${r.test_period}).`);
   const wrap=add('div','');wrap.className='table-wrap';const table=add('table','',wrap);
   const transition=panel.dataset.scenario==='TRANSITIONS';
   const header=add('tr','',add('thead','',table));for(const t of ['Модель','Macro F1','Balanced accuracy','Recall по классам',...(transition?['Recall изменившихся']:[])])add('th',t,header);
   const body=add('tbody','',table);
   for(const s of r.scores){const row=add('tr','',body);for(const t of [RC3.label(s.model),s.macro_f1.toFixed(3),s.balanced_accuracy.toFixed(3),Object.entries(s.recall).map(([k,v])=>RC3.label(k)+': '+v.toFixed(3)).join('; '),...(transition?[s.changed_recall==null?'—':s.changed_recall.toFixed(3)]:[])])add('td',t,row);}
   out.append(RC3.bars('Сравнение Macro F1',r.scores.map(s=>({name:s.model,value:s.macro_f1,color:s.model==='DummyClassifier'?'#899bad':'#2867a5'}))));
   const matrices=RC3.el('div',null,'rc3-matrices');for(const s of r.scores)matrices.append(RC3.matrix(RC3.label(s.model),r.labels,s.confusion_matrix));out.append(matrices);
   if(r.predictions.length){add('h3','Расчет по ИНН '+inn+' · '+r.prediction_period);const cards=RC3.el('div',null,'rc3-predictions');for(const p of r.predictions){const card=RC3.el('div',null,'rc3-prediction');card.append(RC3.el('span',RC3.label(p.model)),RC3.el('strong',RC3.label(p.prediction)));cards.append(card);}out.append(cards);}
   add('p',r.limitations).className='muted';const provenance=add('details','');add('summary','Параметры и происхождение данных',provenance);add('p',`Источник: ${r.origin}. Режим: ${r.data_source}. Seed: ${r.random_state}. Загрузки: ${JSON.stringify(r.batch_ids || {})}.`,provenance);
   if(!useSaved&&r.saved_run_id){await refreshSaved();savedSelect.value=String(r.saved_run_id);}
  }catch(e){out.textContent=e.message||'Ошибка расчета.';}finally{button.disabled=false;apply.disabled=!savedSelect.value;}
 }
}
