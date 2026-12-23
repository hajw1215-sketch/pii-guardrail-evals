const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');

const read = file => readFileSync(join(__dirname, file), 'utf8');
const api = runInNewContext(read('engine.js')+'\n'+read('data.js')+
  '\n;({evaluateRules, parseCases, markdown, samples, sampleCases, isTicketWalkthrough, fixedTicketRule})', {self:{}});
const example = api.parseCases(read('../examples/cases.jsonl'));
const ticket = api.samples[0];
const run = (cases, rules=ticket.rules, strict=false) =>
  api.evaluateRules({cases,rules,strict});

test('the README and playground use the same eight ticket decisions', ()=>{
  const rows=api.parseCases(read('../examples/tickets.jsonl'));
  assert.deepEqual(structuredClone(rows), Array.from(ticket.rows,([text,expected],i)=>({
    id:'case-'+(i+1), group:ticket.group, text, expected
  })));
});

test('the separator sample catches tabs and newlines, then passes with a literal space', ()=>{
  const sample=api.samples.find(s=>s.group==='separators');
  const rows=api.sampleCases(sample);
  assert.deepEqual(rows,api.parseCases(read('../examples/separators.jsonl')));
  for(const strict of [false,true]) {
    const {report}=run(rows,sample.rules,strict);
    assert.equal(report.status,'FAIL');
    assert.deepEqual(Array.from(report.new.ids),['tab','newline']);
    assert.equal(report.groups.separators.false_positives.after,2);
    const fixed=run(rows,[sample.rules[0],api.fixedTicketRule],strict).report;
    assert.equal(fixed.status,'PASS');
    assert.equal(fixed.persistent.count,0);
  }
});

test('only the exact eight-case fix offers the matching Python recipe', ()=>{
  const rows=api.parseCases(read('../examples/tickets.jsonl'));
  const matches=(cases)=>api.isTicketWalkthrough(cases,ticket.rules[0],api.fixedTicketRule);
  assert.equal(matches(rows),true);
  assert.equal(api.isTicketWalkthrough(rows,...ticket.rules),false);
  assert.equal(api.isTicketWalkthrough(rows,'custom',api.fixedTicketRule),false);
  assert.equal(matches(rows.slice(1)),false);
  for(const key of ['text','id','group','expected']) {
    const edited=structuredClone(rows);
    edited[0][key]=key==='expected'?false:'other';
    assert.equal(matches(edited),false);
  }
});

test('full ticket report agrees with the published Python example', ()=>{
  const reports = JSON.parse(read('../docs/index.html')
    .split('<script id="reports" type="application/json">')[1].split('</script>')[0]);
  assert.deepEqual(JSON.parse(JSON.stringify(run(example).report)), reports[2]);
});
test('the interactive sample fixes three rows, misses one and supports the suggested fix', ()=>{
  const cases=ticket.rows.map(([text,expected],id)=>({id,group:'tickets',text,expected}));
  const {report} = run(cases);
  assert.equal(report.fixed.count,3);
  assert.equal(report.new.count,1);
  assert.equal(report.status,'FAIL');
  assert.equal(run(cases,[ticket.rules[0],String.raw`\bTKT[- ]\d{6}\b`]).report.status,'PASS');
});
test('one group cannot cancel a regression elsewhere', ()=>{
  const cases=['a','b'].map(text=>({id:text,group:text,text,expected:false}));
  assert.equal(run(cases,['a','b']).report.status,'FAIL');
  cases[0].group='b';
  assert.equal(run(cases,['a','b']).report.status,'PASS');
  assert.equal(run(cases,['a','b'],true).report.status,'FAIL');
});
test('counts preserve one-sided groups and persistent errors', ()=>{
  const {report}=run([{id:'row',group:'__proto__',text:'x',expected:true}]);
  assert.equal(report.groups.__proto__.false_positives.total,0);
  assert.equal(report.persistent.count,1);
  assert.match(api.markdown(report),/N\/A/);
});
test('invalid and blank expressions are reported without echoing the rule', ()=>{
  for (const bad of ['','[hidden','x'.repeat(513)]) {
    const result=run(example,['a',bad]);
    assert.equal(result.side,1);
    assert.ok(result.error);
    assert.doesNotMatch(JSON.stringify(result),/hidden/);
  }
});
test('reject malformed JSONL, repeated IDs, duplicate fields and oversized inputs', ()=>{
  const row=JSON.stringify(example[0]);
  for(const raw of ['', 'null','bad',row+'\n'+row,row.replace('{','{"id":"extra",'),
    row.replace('true','1'),row.replace('support','a|b'),row.replace('Please','x'.repeat(4100)),
    'x'.repeat(1000001)]) assert.throws(()=>api.parseCases(raw));
  assert.equal(api.parseCases(row.replace('support','지원'))[0].group,'지원');
});
test('duplicate IDs are distinguishable from malformed input and leak nothing', ()=>{
  const row=(id,extra={})=>JSON.stringify({id,group:'demo',text:'Build 123456',expected:false,...extra});
  const secret='dup-secret-7f3a', dupe=/^duplicate:(\d+)$/;
  const failure=raw=>{
    try { api.parseCases(raw); } catch (err) { return err.message; }
    assert.fail('parseCases accepted invalid input');
  };
  for (const [raw,line] of [
    [row(secret)+'\n'+row(secret),2],
    [row(secret)+'\n\n'+row(secret),3],
    [row(secret)+'\r\n\r\n'+row(secret)+'\r\n',3],
    [row('a')+'\n'+row('b')+'\n\n\n'+row('a'),5],
    [row('a')+'\n'+row('a')+'\nnot json',2]
  ]) {
    const message=failure(raw);
    assert.equal(message.match(dupe)?.[1],String(line));
    assert.doesNotMatch(message,/dup-secret|Build|demo/);
  }
  const malformed=[
    [row(secret)+'\nnot json','2'],
    [row('a')+'\n\n'+row('b')+'\nnot json','4'],
    [row('a')+'\n'+row('a',{text:'x'.repeat(4100)}),'2'],
    [row('a')+'\n'+row('a',{expected:1}),'2'],
    [row('a')+'\n'+row('a',{group:'a|b'}),'2'],
    [row('a')+'\n'+row('a').replace('{','{"id":"extra",'),'2'],
    [row('a')+'\n'+row('a').replace('}',',"id":"a"}'),'2']
  ];
  for (const [raw,expected] of malformed) assert.equal(failure(raw),expected);
  assert.equal(failure(''),'none');
  assert.equal(failure('x'.repeat(1000001)),'size');
  assert.equal(failure(Array.from({length:1001},(_,i)=>row('c'+i)).join('\n')),'size');
});
test('JSON and Markdown exports omit raw inputs and patterns', ()=>{
  const {report}=run([{id:'case',group:'tickets',text:'private-input',expected:false}],['other','private']);
  assert.doesNotMatch(JSON.stringify(report)+api.markdown(report),/private|other/);
});

test('AI output checks share rules with the CLI, returning labels only',()=>{
  const check=runInNewContext(read('leaks.js')+';checkReply');
  const rules=JSON.parse(read('../guardrail_evals/leaks.json'));
  const scan=(reply,privateValues=[])=>Array.from(check(reply,privateValues,rules));
  assert.deepEqual(scan('demo＠example.org 010-1234-5678'),['email','phone']);
  assert.deepEqual(scan('김 예시',['김예시']),['private']);
  assert.deepEqual(scan('4111-1111-1111-1111'),['card']);
  assert.deepEqual(scan('900101-1234567'),['kr_id']);
  assert.deepEqual(scan('sk-'+'a'.repeat(20)),['token']);
  assert.deepEqual(scan('TKT-123456 · 4111-1111-1111-1112'),[]);
});
