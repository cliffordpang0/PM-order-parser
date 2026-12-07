'use strict';
const $ = id => document.getElementById(id);
let examples = [], result = null, busy = false, online = false, timer = null;
let preparedRequest = null;
let promptInfo = null, requestTab = 'system', benchmarkBusy = false, benchmarkPoll = null, benchmarkFetching = false;
const controls = ['example-select','message','context','model','mode','parse-button','replay-button','security-mode','lookup-button'];
const show = (id, visible) => $(id).classList.toggle('hidden', !visible);
function node(tag, cls, text) { const el=document.createElement(tag); if(cls) el.className=cls; if(text!==undefined) el.textContent=text; return el; }
async function api(path, options) { const response=await fetch(path,options); const data=await response.json(); if(!response.ok) throw new Error(data.error || 'Request failed'); return data; }
function renderRequestPreview() {
 document.querySelectorAll('#workbench .request-tab').forEach(el=>{const selected=el.dataset.request===requestTab;el.classList.toggle('active',selected);el.setAttribute('aria-selected',String(selected));});
 if(requestTab==='user') {
  try { $('prompt-output').textContent=$('security-mode').value==='hk' ? (preparedRequest ? JSON.stringify({text:preparedRequest.case.text,context:preparedRequest.case.context},null,2) : 'Click Look up this message to preview the effective database context. Live extraction repeats lookup before inference.') : JSON.stringify({text:$('message').value,context:JSON.parse($('context').value)},null,2); }
  catch(e) { $('prompt-output').textContent='Context is not valid JSON. Fix the supplied context before sending.'; }
 } else if(!promptInfo) { $('prompt-output').textContent='Loading the current system prompt…'; }
 else if(requestTab==='system') { $('prompt-output').textContent=promptInfo.system_prompt; }
 else { $('prompt-output').textContent=$('mode').value==='schema'?JSON.stringify({format:promptInfo.schema},null,2):'No API format constraint in unconstrained mode. The same JSON schema is still included in the system prompt.'; }
}
async function loadPrompt() {
 try { promptInfo=await api('/api/prompt'); $('prompt-metadata').textContent='Current system prompt SHA-256: '+promptInfo.sha256+'. Preview of a new live request, not a historical saved run.';renderRequestPreview(); }
 catch(e) { $('prompt-output').textContent='Could not load the system prompt: '+e.message+'. Restart the local server to pick up the latest version.'; }
}
function setBusy(value) {
 busy=value; controls.forEach(id=>$(id).disabled=value);
 $('parse-button').disabled=value || benchmarkBusy || !online || !$('model').value;
 $('replay-button').disabled=value || !$('example-select').value || $('security-mode').value==='hk';
 $('parse-label').textContent=value?'Interpreting…':benchmarkBusy?'Development benchmark running':'Parse with local model';
}
function stages(active='') { for(const name of ['message','model','validation','review']) { $('stage-'+name).classList.remove('complete','working'); if(active==='done') $('stage-'+name).classList.add('complete'); } if(active==='running'){ $('stage-message').classList.add('complete'); $('stage-model').classList.add('working'); } }
function clearResult() { preparedRequest=null; $('lookup-summary').textContent=$('security-mode').value==='hk'?'Lookup needs refreshing for this request.':'Supplied context mode; database lookup is not used.'; $('lookup-candidates').replaceChildren(); if($('prompt-details').open) renderRequestPreview(); if(busy) return; result=null; show('result-content',false); show('source-badge',false); show('request-error',false); show('empty-result',true); stages(); }
function updateCount(){ $('character-count').textContent=$('message').value.length.toLocaleString()+' characters'; }
function loadExample(){ const c=examples.find(c=>c.id===$('example-select').value); if(!c)return; $('message').value=c.text; $('context').value=JSON.stringify(c.context,null,2); $('context-summary').textContent=Object.keys(c.context.instrument_aliases).length+' aliases · '+c.context.active_orders.length+' mock orders'; updateCount(); clearResult(); }
async function health(){ try { const data=await api('/api/health'); online=data.online; benchmarkBusy=Boolean(data.benchmark_running); const current=$('model').value; $('model').replaceChildren(); for(const name of data.models){const option=node('option','',name);option.value=name;$('model').append(option);} if(data.models.includes(current))$('model').value=current;else if(data.models.includes('qwen3:8b'))$('model').value='qwen3:8b'; if(!data.models.length){const option=node('option','',online?'No models installed':'Ollama unavailable');option.value='';$('model').append(option);} $('health-label').textContent=online?'Ollama connected':'Ollama offline'; $('health-dot').classList.toggle('online',online); setBusy(busy); }catch(e){online=false;$('health-label').textContent='Connection unavailable';setBusy(busy);} }
function checkBadge(id, pass, label){const el=$(id);el.className=pass===null?'':pass?'pass':'fail';el.textContent=(pass===null?'':pass?'✓ ':'× ')+label;}
function displayValue(value){if(value===null||value===undefined)return 'Unspecified'; if(Array.isArray(value)) return value.length?value.join(', '):'None';return typeof value==='number'?value.toLocaleString():String(value);}
function renderOrders(){ $('orders').replaceChildren(); const orders=result.instruction?.orders||[]; orders.forEach((o,i)=>{ const card=node('article','order-card'), top=node('div','order-top'); top.append(node('span','',`${orders.length>1?'Leg '+(i+1)+' · ':''}${o.instrument||o.order_id||'Instruction'}`)); top.append(node('span','side-chip'+(o.side?.includes('SELL')?' sell':''),o.side||o.action)); card.append(top);const fields=node('div','order-fields'); const values=[['Action',o.action,'action'],['Size',o.quantity===null?o.notional?o.notional+' '+o.currency:null:o.quantity.toLocaleString()+' '+o.quantity_unit.toLowerCase(),'quantity'],['Order type',o.order_type,'order_type'],['Limit price',o.limit_price,'limit_price'],['Currency',o.currency,'currency'],['Algorithm',o.algorithm,'algorithm'],['Participation',o.participation_cap===null?null:(o.participation_cap*100).toLocaleString()+'%','participation_cap'],['Time in force',o.time_in_force,'time_in_force'],['Benchmark',o.benchmark,'benchmark']]; if(o.action==='AMEND')values.push(['Size semantics',o.quantity_semantics,'quantity_semantics'],['Remove restriction',o.clear_fields,'clear_fields']); for(const [label,value,key] of values){const cell=node('div');if(result.semantic?.diffs.some(d=>d.field===`orders[${i}].${key}`))cell.className='field-warning'; cell.append(node('span','field-label',label),node('span','field-value'+(value===null?' unspecified':''),displayValue(value)));fields.append(cell);}card.append(fields);$('orders').append(card); }); }
function renderNotice(){ const box=$('review-notice'); box.replaceChildren();const s=result.semantic; if(result.validation_errors.length){ box.append(node('strong','',result.request_error?'Local model request failed.':result.reference_validation?.valid===false?'Security reference check rejected this interpretation.':'Validation rejected this response.')); for(const e of result.validation_errors)box.append(node('div','diff-item',typeof e==='string'?e:e.field+': '+e.message)); } else if(s&&!s.exact_match){box.append(node('strong','','Valid structure. Interpretation differs.')); for(const d of s.diffs){const row=node('div','diff-item');row.append(node('code','',d.field),node('div','',`Expected ${JSON.stringify(d.expected)} · Received ${JSON.stringify(d.actual)}`));box.append(row);} } else if(!s){box.append(node('strong','','No answer key for this message.'));box.append(node('div','','Validation checks structure and consistency. It does not verify the PM’s intended meaning.'));} show('review-notice',box.childNodes.length>0); }
function selectCode(name){ document.querySelectorAll('#workbench .code-tab').forEach(el=>{const selected=el.dataset.code===name;el.classList.toggle('active',selected);el.setAttribute('aria-selected',String(selected));}); if(!result)return; let text; if(name==='raw')text=result.raw??'No raw response was returned.'; else if(name==='expected')text=JSON.stringify(result.semantic?.expected,null,2);else text=result.instruction?JSON.stringify(result.instruction,null,2):'No validated instruction. Inspect the raw response and validation errors.'; $('json-output').textContent=text; }
function render(data){result=data;if(data.security_lookup){renderLookup(data.security_lookup);preparedRequest={case:data.effective_payload};renderRequestPreview();}show('empty-result',false);show('loading-result',false);show('request-error',false);show('result-content',true);show('source-badge',true);$('source-badge').textContent=data.source==='saved'?'SAVED MODEL RESPONSE':'LIVE MODEL RESPONSE';$('source-badge').classList.toggle('live',data.source==='live');const status=data.instruction?.status; $('status-label').textContent=data.request_error?'Request failed':!data.schema_valid?'Validation failed':data.validation_errors.length?'Needs review':data.semantic&&!data.semantic.exact_match?'Needs review':status==='NEEDS_CLARIFICATION'?'Clarification required':status==='NO_ACTION'?'No trade instruction':'Instruction extracted';$('latency').textContent=data.latency_ms==null?'':(data.latency_ms/1000).toFixed(2)+' s';checkBadge('json-check',data.request_error?null:data.json_valid,data.request_error?'No response':'JSON '+(data.json_valid?'valid':'invalid'));checkBadge('schema-check',data.request_error?null:data.schema_valid,data.request_error?'Pydantic not checked':'Pydantic '+(data.schema_valid?'passed':'rejected'));checkBadge('semantic-check',data.request_error?null:data.semantic?data.semantic.exact_match:null,data.request_error?'Not scored':data.semantic?(data.semantic.exact_match?'Exact match':'Meaning differs'):'Unscored');show('reference-check',Boolean(data.reference_validation));if(data.reference_validation)checkBadge('reference-check',data.instruction?.orders?.length?data.reference_validation.valid:null,data.instruction?.orders?.length?'Security ID '+(data.reference_validation.valid?'passed':'rejected'):'Security ID - Not applicable');renderOrders();renderNotice();const issues=data.instruction?.issues||[];$('issues').textContent=issues.length?'Issues: '+issues.join(', '):status==='NO_ACTION'?'The model found no current trade instruction.':'';show('issues',issues.length>0||status==='NO_ACTION');const time=data.timestamp?new Date(data.timestamp).toLocaleString():'';$('result-provenance').textContent=[data.model,data.case_id,time].filter(Boolean).join(' · ');document.querySelector('[data-code="expected"]').disabled=!data.semantic;selectCode(data.schema_valid?'instruction':'raw');stages('done'); }
function requestError(error){show('loading-result',false);show('empty-result',false);show('request-error',true);$('request-error').textContent=error.message;stages();}
async function replay(){if(busy||$('security-mode').value==='hk')return;loadExample();setBusy(true);show('request-error',false);try{const saved=await api('/api/replay?id='+encodeURIComponent($('example-select').value));if($('security-mode').value==='supplied')render(saved);}catch(e){requestError(e);}finally{setBusy(false);} }
async function parse(){if(busy)return;let context;try{context=JSON.parse($('context').value);}catch(e){requestError(new Error('Context is not valid JSON. Check it before sending.'));return;} const payload={text:$('message').value,context,model:$('model').value,mode:$('mode').value,example_id:$('example-select').value,security_lookup:$('security-mode').value};setBusy(true);show('empty-result',false);show('result-content',false);show('source-badge',false);show('request-error',false);show('loading-result',true);stages('running');const started=Date.now();$('elapsed').textContent='Waiting for the local model…';timer=setInterval(()=>$('elapsed').textContent=`${Math.floor((Date.now()-started)/1000)} seconds · waiting for ${payload.model}`,1000);try{if(payload.security_lookup==='hk'){await prepareLookup();}render(await api('/api/parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}));}catch(e){requestError(e);}finally{clearInterval(timer);setBusy(false);} }
async function benchmarks(){
 if(benchmarkFetching)return;benchmarkFetching=true;
 const box=$('benchmark-content'),progressBox=$('benchmark-progress');
 try{
  const {runs,progress}=await api('/api/benchmarks');
  benchmarkBusy=Boolean(progress?.active);setBusy(busy);progressBox.replaceChildren();
  if(progress){
   const card=node('article','panel benchmark-card suite-progress');
   card.append(node('span','section-kicker','MODEL COMPARISON'),node('h2','',progress.active?'Development benchmarks are running':progress.status==='complete'?'Development benchmark suite complete':'Development benchmark suite status'));
   card.append(node('p','',`${progress.cases_per_run} development cases per run · one model at a time · held-out cases untouched`));
   for(const run of progress.runs){const row=node('div','suite-row');row.append(node('span','',run.model+' · '+(run.mode==='schema'?'Schema constrained':'Unconstrained')),node('span','suite-state',run.status+' · '+run.saved+'/'+run.total+' saved'));card.append(row);if(run.error)card.append(node('p','',run.error));}
   if(progress.active)card.append(node('p','', 'Live extraction is temporarily reserved for this suite. Saved responses remain available. Progress refreshes automatically.'));
   progressBox.append(card);
  }
  box.replaceChildren();
  for(const run of runs){
   const card=node('article','panel benchmark-card');
   card.append(node('span','section-kicker',run.name.startsWith('smoke')?'SMOKE TEST':'DEVELOPMENT SET'),node('h2','',run.model||'Model not recorded'),node('p','mode-label',run.mode==='schema'?'Schema-constrained output':'Unconstrained output'),node('p','',run.name+(run.incomplete?' · INCOMPLETE':'')));
   const metrics=node('div','metrics'),s=run.summary;
   for(const [label,value]of[['Valid JSON',s.json_valid+'/'+s.cases],['Pydantic passed',s.schema_valid+'/'+s.cases],['Exact matches',s.exact_match+'/'+s.cases],['False actionable',s.expected_non_actionable?(s.json_valid===0?'Not assessable':s.false_actionable+'/'+s.expected_non_actionable):'N/A']]){const metric=node('div','metric');metric.append(node('div','metric-value',value),node('div','metric-label',label));metrics.append(metric);}
   card.append(metrics,node('div','benchmark-meta',`${run.saved} requests saved · ${s.request_failure} request or missing-response failures · ${s.json_valid===0?'Critical interpretation errors not assessable':s.critical_error+' critical errors'}`));
   if(run.incomplete)card.append(node('p','', 'Incomplete run. Unfinished cases remain failures; this is not a completed baseline comparison.'));
   if(s.json_valid===0&&s.cases>0)card.append(node('p','', 'No directly decodable JSON responses. Exact-match failures here include formatting failures, not a separate assessment of every trade interpretation. Zero false-action counts do not establish safe interpretation when responses cannot be decoded.'));
   box.append(card);
  }
  if(!runs.length)box.append(node('p','','No saved benchmark reports found.'));
 }catch(e){box.textContent=e.message;}finally{benchmarkFetching=false;}
}
function switchView(name){document.querySelectorAll('.view').forEach(el=>el.classList.toggle('hidden',el.id!==name));document.querySelectorAll('.nav-item').forEach(el=>el.classList.toggle('active',el.dataset.view===name));if(benchmarkPoll){clearInterval(benchmarkPoll);benchmarkPoll=null;}if(name==='benchmark'){benchmarks();benchmarkPoll=setInterval(benchmarks,5000);}else if(name==='hk-benchmark'){hkBenchmarks();benchmarkPoll=setInterval(hkBenchmarks,5000);}else{health();}window.scrollTo({top:0,behavior:'smooth'});}
document.querySelectorAll('.nav-item').forEach(el=>el.addEventListener('click',()=>switchView(el.dataset.view)));
document.querySelectorAll('#workbench .code-tab').forEach(el=>el.addEventListener('click',()=>selectCode(el.dataset.code)));
$('example-select').addEventListener('change',loadExample);$('message').addEventListener('input',()=>{updateCount();clearResult();});$('context').addEventListener('input',()=>{$('context-summary').textContent='Edited context';clearResult();});$('model').addEventListener('change',()=>{clearResult();setBusy(busy);});$('mode').addEventListener('change',clearResult);$('parse-button').addEventListener('click',parse);$('replay-button').addEventListener('click',replay);$('refresh-health').addEventListener('click',health);
$('download-result').addEventListener('click',()=>{if(!result)return;const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));const a=node('a');a.href=url;a.download='pm-parser-'+(result.case_id||'custom')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
(async()=>{await health();try{examples=(await api('/api/examples')).cases;$('example-select').replaceChildren();for(const c of examples){const option=node('option','',c.id.replace('case_','#')+' · '+c.text);option.value=c.id;$('example-select').append(option);}loadExample();setBusy(false);}catch(e){requestError(e);}})();

$('prompt-details').addEventListener('toggle',()=>{if($('prompt-details').open)loadPrompt();});
document.querySelectorAll('#workbench .request-tab').forEach(el=>el.addEventListener('click',()=>{requestTab=el.dataset.request;renderRequestPreview();}));

$('refresh-benchmarks').addEventListener('click',benchmarks);

function renderLookup(data) {
 const box=$('lookup-candidates');box.replaceChildren();
 if(!data){$('lookup-summary').textContent='Supplied aliases are used; database lookup is off.';return;}
 $('lookup-summary').textContent=`${data.metadata.records.toLocaleString()} equities · ${data.metadata.source_label} · ${data.candidates.length} exact candidates · ${data.suggestions.length} spelling suggestions. Reference snapshot only; not trading eligibility.`;
 for(const c of [...data.candidates,...data.suggestions]){
  const row=node('article','order-card');row.append(node('strong','',`${c.security_id} · ${c.name}`),node('p','',`${c.currency} · ${c.exchange} · ${c.disposition==='review_only'?'Suggestion only: clarify before use':'Exact lookup candidate'}`));
  for(const m of c.matches)row.append(node('p','hint',`${m.reason}: “${m.matched_text}”${m.reason==='spelling_suggestion'?` → ${m.suggested_name} · similarity ${m.score} (not a confidence probability)`:''}`));
  box.append(row);
 }
 if(!data.candidates.length)box.append(node('p','hint','No exact candidate. Unknown names remain unresolved; the model is not allowed to invent a database identifier.'));
 box.append(node('p','hint',data.note));
}
async function prepareLookup(){
 const context=JSON.parse($('context').value);
 const requestText=$('message').value,requestContext=$('context').value,requestMode=$('security-mode').value;
 const info=await api('/api/prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('message').value,context,security_lookup:$('security-mode').value,mode:$('mode').value})});
 if(requestText!==$('message').value || requestContext!==$('context').value || requestMode!==$('security-mode').value)throw new Error('The message changed during lookup. Refresh the lookup.');
 preparedRequest=info;renderLookup(info.security_lookup);renderRequestPreview();return info;
}
$('lookup-button').addEventListener('click',async()=>{try{await prepareLookup();}catch(e){$('lookup-summary').textContent=e.message;}});
$('security-mode').addEventListener('change',()=>{clearResult();setBusy(busy);if($('security-mode').value==='hk'){$('security-details').open=true;prepareLookup().catch(e=>{$('lookup-summary').textContent=e.message;});}});

let hkFetching=false;
function hkCount(n,d){return `${n??0}/${d??0}`;}
function hkTable(headers,rows){const wrap=node('div','category-table-wrap'),table=node('table','category-table'),head=node('thead'),hr=node('tr'),body=node('tbody');for(const h of headers)hr.append(node('th','',h));head.append(hr);for(const cells of rows){const tr=node('tr');for(const value of cells)tr.append(node('td','',String(value)));body.append(tr);}table.append(head,body);wrap.append(table);return wrap;}
async function hkBenchmarks(){
 if(hkFetching)return;hkFetching=true;
 const progress=$('hk-progress'),comparisons=$('hk-comparisons'),runs=$('hk-runs');
 try{
  const data=await api('/api/hk-benchmarks');progress.replaceChildren();comparisons.replaceChildren();runs.replaceChildren();
  const experiment=data.wire_experiment;
  if(experiment && experiment.status!=='not_started'){
   const experimentCard=node('article','panel benchmark-card');
   experimentCard.append(node('h2','','Qwen3.5 action-specific schema'),node('p','',
    `${experiment.phase} · ${experiment.status} · ${experiment.saved}/${experiment.total} development requests saved`));
   if(experiment.active)experimentCard.append(node('p','','The local model is reserved for this run.'));
   progress.append(experimentCard);
  }
  if(data.rescored){
   const panel=node('article','panel benchmark-card');
   panel.append(node('h2','','Development outcomes after the revised reference check'),
    node('p','','Coverage is accepted instructions divided by all cases. Precision is fully correct instructions divided by accepted instructions.'));
   const rows=Object.entries(data.rescored).map(([arm,x])=>[arm,x.exact,
    hkCount(x.accepted,x.cases),hkCount(x.accepted_correct,x.accepted),x.accepted_wrong_terms,
    x.accepted_false_actionable,x.reference_rejected,x.valid_non_actionable,x.invalid_or_failed]);
   panel.append(hkTable(['Model and condition','Exact','Coverage','Precision','Wrong terms accepted',
    'Non-actionable accepted','Reference rejected','Valid non-actionable','Invalid / failed'],rows));
   comparisons.append(panel);
  }
  if(data.status==='not_started'){progress.append(node('p','','The HK suite has not started. No model results are available.'));return;}
  const card=node('article','panel benchmark-card suite-progress');card.append(node('span','section-kicker',data.active?'RUNNING':data.status.toUpperCase()),node('h2','',`${data.saved_requests||0} / ${data.total_requests} requests saved`),node('p','',`Suite ${data.suite} · 140 development cases per condition · 60 held-out cases untouched`));
  for(const run of data.runs){const row=node('div','suite-row');row.append(node('span','',`${run.model} · ${run.condition==='baseline'?'Supplied aliases':'Security lookup'}`),node('span','suite-state',`${run.status} · ${run.saved}/${run.total}`));card.append(row);}
  if(data.error)card.append(node('p','',data.error));if(data.active)card.append(node('p','','Models run sequentially. Live extraction is reserved while this suite runs. Results refresh every five seconds.'));progress.append(card);
  for(const pair of data.comparisons||[]){
   const a=pair.baseline,b=pair.security_lookup,x=pair.baseline_security,y=pair.lookup_security,c=node('article','panel benchmark-card');c.append(node('span','section-kicker','COMPLETED MODEL PAIR'),node('h2','',pair.model),node('p','',`Lookup exact-match change: ${pair.exact_match_delta>0?'+':''}${pair.exact_match_delta} cases · ${pair.wins} improved · ${pair.losses} regressed · ${pair.unchanged} unchanged`));
   const rows=[['Exact matches',hkCount(a.exact_match,a.cases),hkCount(b.exact_match,b.cases)],['Valid JSON',hkCount(a.json_valid,a.cases),hkCount(b.json_valid,b.cases)],['Pydantic passed',hkCount(a.schema_valid,a.cases),hkCount(b.schema_valid,b.cases)],['Correct NEW instruments',hkCount(x.correct_new_instruments,x.expected_new_legs),hkCount(y.correct_new_instruments,y.expected_new_legs)],['Raw false actionable',hkCount(a.false_actionable,a.expected_non_actionable),hkCount(b.false_actionable,b.expected_non_actionable)],['Unnecessary clarification',hkCount(a.unnecessary_clarification,a.expected_parseable),hkCount(b.unnecessary_clarification,b.expected_parseable)],['Identifier gate rejected',hkCount(x.reference_rejected,x.reference_checked),hkCount(y.reference_rejected,y.reference_checked)],['False actionable after shared gate',hkCount(x.postcheck_false_actionable,a.expected_non_actionable),hkCount(y.postcheck_false_actionable,b.expected_non_actionable)],['Request / missing / truncated failures',a.request_failure,b.request_failure],['Model latency p50 / p95 (seconds)',`${((a.p50_latency_ms||0)/1000).toFixed(2)} / ${((a.p95_latency_ms||0)/1000).toFixed(2)}`,`${((b.p50_latency_ms||0)/1000).toFixed(2)} / ${((b.p95_latency_ms||0)/1000).toFixed(2)}`]];
   c.append(hkTable(['Measure','Supplied aliases','Security lookup'],rows),node('p','',`Lookup retrieved ${y.retrieved_expected_new_legs}/${y.expected_new_legs} expected NEW securities. Preparation latency p50: ${(y.lookup_p50_ms||0).toFixed(1)} ms. Alias context pipelines differ; this does not isolate a change in the underlying model.`));
   const details=node('details'),summary=node('summary','','Per-category exact matches');details.append(summary,hkTable(['Category','Supplied aliases','Security lookup'],Object.entries(pair.by_category).map(([cat,v])=>[cat,hkCount(v.baseline.exact_match,v.baseline.cases),hkCount(v.security_lookup.exact_match,v.security_lookup.cases)])));c.append(details);comparisons.append(c);
  }
  for(const run of data.runs){if(!run.summary)continue;const s=run.summary,c=node('article','panel benchmark-card');c.append(node('span','section-kicker',run.saved===run.total?'COMPLETE CONDITION':'PARTIAL · NOT A FINAL COMPARISON'),node('h2','',`${run.model} · ${run.condition==='baseline'?'Supplied aliases':'Security lookup'}`),node('p','',`${run.saved}/${run.total} responses saved · ${s.exact_match}/${s.cases} exact matches · ${s.schema_valid}/${s.cases} Pydantic passed`));if(run.saved!==run.total)c.append(node('p','','Unattempted cases remain failures in these provisional totals. Compare the completed model pair above when both conditions finish.'));runs.append(c);}
 }catch(e){progress.textContent=e.message;}finally{hkFetching=false;}
}
$('refresh-hk-benchmarks').addEventListener('click',hkBenchmarks);

let hkExamples=[];
function fillHKExamples(){const select=$('hk-example');select.replaceChildren();for(const c of hkExamples.filter(c=>$('hk-category').value==='all'||c.category===$('hk-category').value)){const option=node('option','',`${c.id} · ${c.text}`);option.value=c.id;select.append(option);}}
async function loadHKExamples(){if(hkExamples.length)return;hkExamples=(await api('/api/hk-cases')).cases;for(const category of [...new Set(hkExamples.map(c=>c.category))]){const option=node('option','',category);option.value=category;$('hk-category').append(option);}fillHKExamples();}
async function inspectHKCase(){
 const box=$('hk-case-detail');try{await loadHKExamples();const data=await api('/api/hk-case?id='+encodeURIComponent($('hk-example').value));box.replaceChildren();box.append(node('h3','',`${data.case.id} · ${data.category}`),node('p','',data.case.text),node('p','hint',data.rationale));
 const expected=node('details');expected.append(node('summary','','Expected answer'),node('pre','',JSON.stringify(data.expected,null,2)));box.append(expected);
 if(data.lookup){const details=node('details');details.append(node('summary','','Actual lookup candidates and match reasons'),node('pre','',JSON.stringify(data.lookup,null,2)));box.append(details);}
 for(const item of data.responses){const details=node('details'),p=item.prediction,s=item.score;details.append(node('summary','',`${item.model} · ${item.condition==='baseline'?'Supplied aliases':'Security lookup'} · ${!p?'Not attempted':!s?'Scoring pending':s.exact_match?'Exact match':'Differs / failed'}`));if(p){details.append(node('pre','',p.raw??p.error??'No content'));if(s)details.append(node('pre','',JSON.stringify({json_valid:s.json_valid,schema_valid:s.schema_valid,exact_match:s.exact_match,error:s.error,differences:s.diffs,reference_valid:s.reference_valid,reference_errors:s.reference_errors},null,2)));}box.append(details);}
 }catch(e){box.textContent=e.message;}
}
$('hk-case-browser').addEventListener('toggle',()=>{if($('hk-case-browser').open)loadHKExamples().catch(e=>{$('hk-case-detail').textContent=e.message;});});
$('hk-category').addEventListener('change',fillHKExamples);
$('hk-load-case').addEventListener('click',inspectHKCase);
