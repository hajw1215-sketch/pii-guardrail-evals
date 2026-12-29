const $ = id => document.getElementById(id);
const savedReports = JSON.parse($('reports').textContent);
const pageSize = 10;
let ko = navigator.language.startsWith('ko');
const t = (en,kr) => ko ? kr : en;
const n = value => value.toLocaleString('en-US');
const pct = value => (100*value).toFixed(2).replace(/\.?0+$/,'')+'%';
const ruleFields = [$('before'),$('after')];
const workerURL = URL.createObjectURL(new Blob([$('worker').textContent], {type:'text/javascript'}));
let cases, sample = 0, dirty = false, archived = false, view = 0;
let result, running, timer, filter = 'all', page = 0, selectedGroup = '';
const views = [
  ['--demo card','years_row','valid_cards'],
  ['--demo rrn','random_13_digits','issued_after_2020_10'],
  ['--before examples.rules:old --after examples.rules:new --cases examples/cases.jsonl','support','support']
];

function node(tag,text,cls) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
function label(kind) {
  return {new:t('New error','새 오류'),fixed:t('Fixed','해결'),persistent:t('Still wrong','남은 오류'),
    correct:t('Correct','정상')}[kind];
}
function stop() {
  clearTimeout(timer);
  running?.terminate();
  running = null;
}
function invalidate() {
  stop();
  $('ticketDone').hidden = $('nextStep').hidden = true;
  $('copyState').textContent = '';
  result = null;
  $('export').disabled = true;
  $('error').hidden = true;
  $('comparison').setAttribute('aria-busy','true');
  $('rows').querySelectorAll('.computed').forEach(td => td.textContent = '…');
}
function error(message) {
  invalidate();
  $('comparison').hidden = true;
  $('error').textContent = message;
  $('error').hidden = false;
}
function update(delay=120) {
  invalidate();
  if (archived) {
    const report = savedReports[view];
    const [args,neg,pos] = views[view];
    $('command').textContent = 'python -m guardrail_evals diff '+args;
    $('summary').textContent = [
      t('Four years look like a card number. The charts compare rows of years with synthetic 16-digit cards.',
        '연도 네 개를 카드번호로 오인하는 사례입니다. 연도 행과 합성 16자리 카드번호 그룹을 비교합니다.'),
      t('A legacy check digit misses 18,057 IDs. The charts show random 13-digit strings and IDs with randomized tails.',
        '기존 검증번호 검사로 18,057건을 놓칩니다. 무작위 13자리 숫자와 뒷자리가 무작위인 합성 번호를 비교합니다.'),
      t('Requiring a TKT- prefix keeps dates and prices visible.','TKT- 접두사를 확인해 날짜와 가격을 그대로 둡니다.')
    ][view]+' · '+n(report.total)+t(' synthetic cases','개 합성 사례');
    [...$('views').children].forEach((b,i)=>b.setAttribute('aria-pressed',i===view));
    display({report, totals:{false_positives:report.groups[neg].false_positives,recall:report.groups[pos].recall}});
    return;
  }
  timer = setTimeout(() => {
    const timeout = t('Comparison stopped. Simplify the pattern or reduce the input size.',
      '시간이 초과됐습니다. 정규식을 단순화하거나 입력을 줄여 주세요.');
    const workerError = t('This browser could not start the comparison worker.','이 브라우저에서 비교 작업을 시작할 수 없습니다.');
    try {
      const worker = running = new Worker(workerURL);
      worker.onerror = () => { if (running===worker) error(workerError); };
      worker.onmessage = ({data}) => {
        if (running !== worker) return;
        stop();
        if (data.error) {
          const which = data.side ? t('After','변경 후') : t('Before','변경 전');
          return error(which+' · '+({
            empty:t('Enter a pattern.','정규식을 입력하세요.'),
            invalid:t('Invalid JavaScript regular expression.','유효하지 않은 JavaScript 정규식입니다.'),
            long:t('Use at most 512 characters.','최대 512자로 입력하세요.')
          })[data.error]);
        }
        display(data);
      };
      timer = setTimeout(()=>error(timeout),1500);
      worker.postMessage({rules:ruleFields.map(field=>field.value),cases,strict:$('strict').checked});
    } catch { error(workerError); }
  },delay);
}

function chart(metric,misses) {
  const panel = node('div',undefined,'chart');
  const head = node('div',undefined,'flex');
  const count = side => misses ? metric.total-metric[side] : metric[side];
  const delta = count('after')-count('before');
  const title = misses ? t('Missed matches','미탐') : t('False positives','오탐');
  head.append(node('span',title));
  if (metric.total) head.append(node('span',delta ? (delta>0?'+':'')+n(delta) : t('No change','변화 없음'),
    'badge '+(delta>0?'bad':delta<0?'good':'correct')));
  panel.append(head);
  if (!metric.total) {
    panel.append(node('p',misses?t('N/A · No positive cases','측정 불가 · 양성 사례 없음'):
      t('N/A · No negative cases','측정 불가 · 음성 사례 없음')));
    return panel;
  }
  for (const side of ['before','after']) {
    const bar = node('div',undefined,'bar');
    const track = node('span',undefined,'track');
    const fill = node('i',undefined,side==='before'?'old':delta>0?'worse':'now');
    fill.style.width = (100*count(side)/metric.total)+'%';
    track.append(fill);
    bar.append(node('span',side==='before'?t('Before','변경 전'):t('After','변경 후')),track,
      node('b',n(count(side))+' / '+n(metric.total)));
    panel.append(bar);
  }
  return panel;
}
function display(data) {
  result = data;
  const {report,totals} = result;
  const fail = report.status === 'FAIL';
  $('comparison').hidden = false;
  $('comparison').setAttribute('aria-busy','false');
  $('export').disabled = false;
  $('status').className = fail?'fail':'pass';
  $('status').textContent = fail?t('FAIL','실패'):t('PASS','통과');
  const solved = !archived && !fail && sample === 0 &&
    isTicketWalkthrough(cases, $('before').value, $('after').value);
  $('ticketDone').hidden = !solved;
  $('nextStep').hidden = archived || !dirty || solved;
  $('charts').replaceChildren(chart(totals.false_positives,false),chart(totals.recall,true));
  $('counts').replaceChildren(...['new','fixed','persistent'].map(k=>node('span',
    (k==='new'?t('New errors','새 오류'):label(k))+' '+n(report[k].count))));
  const rows = $('rates');
  rows.replaceChildren();
  const worse = [];
  const rate = m => m.total ? pct(m.before/m.total)+' → '+pct(m.after/m.total) : 'N/A';
  for (const [group,{false_positives:f,recall:r}] of Object.entries(report.groups)) {
    const tr = rows.insertRow();
    for(const val of [group,n(f.total),rate(f),n(r.total),rate(r)]) tr.insertCell().textContent=val;
    if (f.after>f.before || r.after<r.before) {
      worse.push(group);
      tr.className='bad';
    }
  }
  $('decision').textContent = worse.length ? t('Regression in ','성능이 떨어진 그룹 · ')+worse.join(', ')
    : fail?t('Strict mode caught a new error despite stable or improved group rates.','그룹 지표가 나빠지지 않았지만 새 오류가 있어 실패했습니다.')
    : report.new.count?t('Group rates passed. Check new errors before merging.','그룹 지표는 통과했습니다. 새 오류를 확인하세요.')
    : t('No new errors in this comparison.','이 비교에서 새로 발생한 오류가 없습니다.');
  const separators = samples[sample].group==='separators';
  if (!archived && !dirty && (sample===0 || separators)) {
    const fix = node('button',separators
      ? t('Allow only a hyphen or one space','하이픈 또는 공백 한 칸만 허용하기')
      : t('Accept spaces after TKT','TKT 뒤 공백도 허용하기'),'fix');
    fix.onclick=()=>{
      $('after').value=fixedTicketRule;
      filter='all'; selectedGroup=''; page=0;
      invalidate(); renderCases();
      dirty=true;
      update(0);
    };
    $('decision').textContent=separators
      ? t('The new rule also accepts a tab and a line break. ','새 규칙은 탭과 줄바꿈까지 허용합니다. ')
      : t('The new rule misses “TKT 452891”. ','새 규칙은 “TKT 452891”을 놓칩니다. ');
    $('decision').append(fix);
  }
  $('sampleIds').replaceChildren();
  if (archived) {
    for(const key of ['new','fixed','persistent']) {
      if(report[key].ids.length) $('sampleIds').append(node('p',label(key)+' · '+report[key].ids.join(', ')));
    }
  } else if ((filter==='all' || $('rows').contains(document.activeElement)) && $('rows').querySelector('tr[data-index]')) {
    paintRows();
  } else renderCases();
}
function paintRows() {
  if (!result?.outcomes) return;
  for (const tr of $('rows').querySelectorAll('tr[data-index]')) {
    const i = Number(tr.dataset.index), item = result.outcomes[i];
    for(const [column,key] of [[2,'before'],[3,'after']]) {
      const cell = tr.cells[column];
      cell.textContent = item[key]?t('Match','탐지'):t('Clear','통과');
      cell.className = 'computed prediction'+(item[key]!==cases[i].expected?' miss':'');
    }
    tr.cells[4].replaceChildren(node('span',label(item.kind),'badge '+item.kind));
  }
}
function renderCases() {
  const tbody = $('rows');
  const indexes = cases.map((_,i)=>i).filter(i=>
    (!selectedGroup || cases[i].group===selectedGroup) &&
    (filter==='all' || result?.outcomes?.[i].kind===filter));
  const pages = Math.ceil(indexes.length/pageSize);
  page = Math.max(0,Math.min(page,pages-1));
  $('total').textContent = n(cases.length);
  $('add').disabled = cases.length>=1000;
  $('group').replaceChildren(new Option(t('All groups','모든 그룹'),''),
    ...[...new Set(cases.map(c=>c.group))].map(name=>new Option(name,name)));
  $('group').value = selectedGroup;
  for (const b of $('filters').children) b.setAttribute('aria-pressed',filter===b.value);
  $('pages').hidden = pages<=1;
  $('page').textContent = (page+1)+' / '+pages;
  $('prev').disabled = page===0;
  $('next').disabled = page>=pages-1;
  tbody.replaceChildren();
  if (!indexes.length) {
    const empty = tbody.insertRow().insertCell();
    empty.colSpan=6;
    empty.textContent = t('No matching cases.','해당하는 사례가 없습니다.');
  }
  for (const i of indexes.slice(page*pageSize,(page+1)*pageSize)) {
    const row = cases[i], tr = tbody.insertRow();
    tr.dataset.index = i;
    const input = node('textarea');
    input.value=row.text;
    input.rows = Math.min(4,Math.max(1,row.text.split('\n').length));
    input.maxLength=4096;
    input.spellcheck=false;
    input.autocomplete='off';
    input.placeholder = t('Enter test input','테스트 문장 입력');
    input.setAttribute('aria-label',row.id);
    input.onblur = () => {
      if (filter!=='all' && result?.outcomes?.[i].kind!==filter) {
        // Defer until a click on another cell or control has completed.
        setTimeout(()=>{ if (!tbody.contains(document.activeElement) && !archived) renderCases(); },150);
      }
    };
    input.oninput = () => {
      row.text = input.value;
      dirty = true;
      update();
    };
    tr.insertCell().append(input,node('small',row.id+' · '+row.group));
    const check = node('input');
    check.type='checkbox';
    check.checked=row.expected;
    check.setAttribute('aria-label',t('Should match ','탐지 대상 ')+row.id);
    check.onchange = ()=>{row.expected=check.checked;dirty=true;update(0);};
    const truth = tr.insertCell();
    truth.dataset.title=t('Expected','정답');
    truth.append(check);
    for (const name of [t('Before','변경 전'),t('After','변경 후'),t('Outcome','결과')]) {
      const td=tr.insertCell();
      td.className='computed';
      td.dataset.title=name;
      td.textContent='…';
    }
    const del = node('button','×','remove');
    del.disabled=cases.length===1;
    del.setAttribute('aria-label',t('Remove ','삭제 ')+row.id);
    del.onclick=()=>{
      cases.splice(i,1); dirty=true;
      if (!cases.some(c=>c.group===selectedGroup)) selectedGroup='';
      invalidate(); renderCases(); update(0);
    };
    tr.insertCell().append(del);
  }
  paintRows();
}
function replaceCases(rows) {
  invalidate();
  cases=rows; page=0; filter='all'; selectedGroup='';
  renderCases(); update(0);
}
function loadSample(i) {
  if (dirty && !confirm(t('Replace edited rules and cases with this sample?','변경한 규칙과 사례를 예제로 교체할까요?'))) {
    $('preset').selectedIndex=sample;
    return;
  }
  dirty=false; sample=i;
  const s=samples[i];
  $('preset').selectedIndex=i;
  ruleFields.forEach((field,index)=>field.value=s.rules[index]);
  $('strict').checked=false;
  replaceCases(sampleCases(s));
}
let privacy=location.hash==='#ai';
function layout() {
  document.documentElement.lang=ko?'ko':'en';
  for (const item of document.querySelectorAll('[data-ko]')) {
    item.dataset.en ??= item.textContent;
    item.textContent=ko?item.dataset.ko:item.dataset.en;
  }
  $('lang').textContent=ko?'English':'한국어';
  $('pythonGuide').href = 'https://github.com/hajw1215-sketch/pii-guardrail-evals' +
    (ko ? '/blob/main/README.ko.md#python으로-같은-예제-실행하기' : '#run-the-same-check-in-python');
  $('title').textContent=archived?t('Benchmark reports','벤치마크 보고서'):t('Compare detection rules','탐지 규칙 비교');
  $('intro').textContent=archived?t('Saved Python results on synthetic examples.','Python으로 합성 데이터를 비교한 저장 결과입니다.'):
    t('Edit either regex or a test case to see what changes. Check Expected for text that should match.',
      '정규식이나 예문을 수정해 보세요. 탐지해야 하는 문장은 정답에 체크하세요.');
  $('editor').hidden=$('casePanel').hidden=archived;
  $('archive').hidden=!archived;
  $('live').setAttribute('aria-pressed',!archived);
  $('saved').setAttribute('aria-pressed',archived);
  $('rulePanel').hidden=privacy;
  $('aiPanel').hidden=!privacy;
  $('ai').setAttribute('aria-pressed',privacy);
  if (privacy) {
    $('live').setAttribute('aria-pressed',false);
    $('saved').setAttribute('aria-pressed',false);
    replyPanel($,t,ko);
  }
  $('groups').open=archived;
  if (cases) {
    invalidate();
    if (!archived) renderCases();
    update(0);
  }
}

function switchTool(mode) {
  privacy=mode==='ai';archived=mode==='saved';
  try { history.replaceState(null,'',privacy?'#ai':mode==='saved'?'#saved':'#live'); } catch {}
  layout();
}
$('live').onclick=()=>switchTool('live');
$('ai').onclick=()=>switchTool('ai');
$('saved').onclick=()=>switchTool('saved');
$('lang').onclick=()=>{ko=!ko;layout();};
[...$('views').children].forEach((b,i)=>b.onclick=()=>{view=i;update();});
$('preset').onchange=()=>loadSample($('preset').selectedIndex);
$('reset').onclick=()=>loadSample(sample);
$('tryOwn').onclick=()=>$('add').click();
$('copyRecipe').onclick=async()=>{
  try {
    await navigator.clipboard.writeText($('recipe').textContent);
    $('copyState').textContent=t('Copied','복사했습니다');
  } catch {
    $('copyState').textContent=t('Select and copy the commands above.','위 명령을 직접 선택해 복사하세요.');
  }
};
for(const field of ruleFields) field.oninput=()=>{dirty=true;update();};
$('strict').onchange=()=>{dirty=true;update(0);};
$('group').onchange=()=>{selectedGroup=$('group').value;page=0;renderCases();};
for(const b of $('filters').children) b.onclick=()=>{filter=b.value;page=0;renderCases();};
$('prev').onclick=()=>{page--;renderCases();};
$('next').onclick=()=>{page++;renderCases();};
$('add').onclick=()=>{
  const ids=new Set(cases.map(c=>c.id));
  let j=cases.length+1;
  while (ids.has('case-'+j)) j++;
  const group=selectedGroup || cases[0].group;
  cases.push({id:'case-'+j,group,text:'',expected:false});
  filter='all';selectedGroup='';dirty=true;page=Math.floor((cases.length-1)/pageSize);
  invalidate();renderCases();update(0);
  $('rows').lastElementChild.querySelector('textarea').focus();
};
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
$('import').onclick=()=>{
  $('source').value=$('file').value=$('warning').textContent='';
  $('io').showModal();
};
$('fill').onclick=()=>{
  $('source').value=cases.map(row=>JSON.stringify(row)).join('\n');
  $('warning').textContent='';
};
const sizeWarning = ()=>t('Maximum 1 MB and 1,000 cases.','최대 1MB, 1,000행까지 가능합니다.');
$('file').onchange=async()=>{
  const file=$('file').files[0];
  if (!file) return;
  $('source').value='';
  $('warning').textContent='';
  if(file.size>1000000) { $('warning').textContent=sizeWarning();return; }
  try { $('source').value=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer()); }
  catch { $('warning').textContent=t('Select a UTF-8 file.','UTF-8 파일을 선택하세요.'); }
};
$('apply').onclick=()=>{
  try {
    const value=$('source').value;
    if (new Blob([value]).size>1000000) throw Error('size');
    const rows=parseCases(value);
    dirty=true;replaceCases(rows);$('io').close();
  } catch (err) {
    const dup=/^duplicate:(\d+)$/.exec(err.message);
    $('warning').textContent=err.message==='size'?sizeWarning():err.message==='none'?
      t('Enter at least one case.','사례를 하나 이상 입력하세요.'):dup?
      t('Duplicate case ID on line '+dup[1],'사례 ID 중복 · '+dup[1]+'행'):
      t('Invalid JSONL or duplicate ID on line ','JSONL 형식 오류 또는 중복 ID가 있는 행 · ')+err.message;
  }
};
$('io').onclose=()=>{ $('source').value=$('file').value=''; };
$('export').onclick=()=>$('download').showModal();
function save(asJSON) {
  if (!result) return;
  const body=asJSON?JSON.stringify(result.report,null,2):markdown(result.report);
  const blob=new Blob([body],{type:asJSON?'application/json':'text/markdown;charset=utf-8'});
  const link=node('a');
  link.href=URL.createObjectURL(blob);
  link.download='redactdiff-'+(archived?['card','rrn','tickets'][view]:'report')+(asJSON?'.json':'.md');
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  $('download').close();
}
$('json').onclick=()=>save(true);
$('md').onclick=()=>save(false);
layout();
loadSample(0);
