const fixedTicketRule = String.raw`\bTKT[- ]\d{6}\b`;
const samples = [
  {
    group: 'tickets',
    rules: [String.raw`\b\d{6}\b`, String.raw`\bTKT-\d{6}\b`],
    rows: [
      ['Please check TKT-123456.', true], ['Build date 240601', false],
      ['Legacy ticket TKT 452891', true], ['Order total 123456 KRW', false],
      ['Reopen TKT-987654', true], ['Invoice no. 305199', false],
      ['TKT-442200 closed', true], ['No tickets found', false]
    ]
  },
  {
    group: 'email',
    rules: [String.raw`[\w.]+@[\w.]+`, String.raw`[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b`],
    rows: [
      ['Send to sam@example.org', true], ['shell@localhost', false],
      ['mail+test@example.com', true], ['Add @ops to the channel', false],
      ['build@v1.2', false], ['a-b@example.net', true]
    ]
  },
  {
    group: 'years',
    rules: [String.raw`\b\d{4}(?: \d{4}){3}\b`, String.raw`\b[45]\d{3}(?: \d{4}){3}\b`],
    rows: [
      ['2023 2024 2025 2026', false], ['4111 1111 1111 1111', true],
      ['1998 1999 2000 2001', false], ['4000 3000 2000 1000 units', false],
      ['5555 5555 5555 4444', true], ['2027 2028 2029 2030', false]
    ]
  },
  {
    group: 'separators',
    rules: [fixedTicketRule, String.raw`\bTKT[-\s]\d{6}\b`],
    rows: [
      ['TKT-452891', true, 'hyphen'], ['TKT 452891', true, 'space'],
      ['TKT\t452891', false, 'tab'], ['TKT\n452891', false, 'newline'],
      ['TKT  452891', false, 'two-spaces'], ['TKT452891', false, 'none']
    ]
  }
];

function sampleCases(s) {
  return s.rows.map(([text,expected,id],j)=>({id:id ?? 'case-'+(j+1),group:s.group,text,expected}));
}

// The Python recipe is for the published fixture only. Never substitute user input.
function isTicketWalkthrough(rows, before, after) {
  const ticket = samples[0];
  return before === ticket.rules[0] && after === fixedTicketRule &&
    rows.length === ticket.rows.length && rows.every((row,i) =>
      row.id === 'case-'+(i+1) && row.group === ticket.group &&
      row.text === ticket.rows[i][0] && row.expected === ticket.rows[i][1]);
}

function parseCases(source) {
  const cases = [], seen = new Set();
  const label = value => typeof value === 'string' && /^[\p{L}\p{N}_.-]{1,80}$/u.test(value);
  if (source.length > 1000000) throw Error('size');
  for (const [i, line] of source.split(/\r?\n/).entries()) {
    if (!line.trim()) continue;
    let row;
    try {
      row = JSON.parse(line);
      // The four valid fields all hold primitive values. Count keys before
      // JSON.parse can silently replace a repeated field.
      const keys = line.match(/"(?:[^"\\]|\\.)*"\s*:/gu);
      if (keys?.length !== 4 || !label(row.id) || !label(row.group) ||
          typeof row.expected !== 'boolean' || typeof row.text !== 'string' ||
          row.text.length > 4096) throw Error();
    } catch {
      throw Error(String(i + 1));
    }
    if (seen.has(row.id)) throw Error('duplicate:' + (i + 1));
    seen.add(row.id);
    cases.push(row);
    if (cases.length > 1000) throw Error('size');
  }
  if (!cases.length) throw Error('none');
  return cases;
}

function markdown(report) {
  const pct = (m,k) => (m[k] * 100 / m.total).toFixed(2) + '%';
  const rate = m => m.total ? pct(m,'before')+' → '+pct(m,'after') : 'N/A';
  const lines = [
    '## RedactDiff | '+report.status+' | '+report.total+' cases', '',
    'Fail on '+report.fail_on+'.', '',
    '| Group | Negatives | False positive rate | Positives | Recall |',
    '| --- | ---: | --- | ---: | --- |'
  ];
  for (const [name,{false_positives: fp, recall: r}] of Object.entries(report.groups)) {
    lines.push('| \x60'+name+'\x60 | '+fp.total+' | '+rate(fp)+' | '+r.total+' | '+rate(r)+' |');
  }
  lines.push('');
  for (const key of ['new','fixed','persistent']) {
    const {count, ids} = report[key];
    lines.push('- '+key+': '+count+'  '+ids.map(id => '\x60'+id+'\x60').join(', '));
  }
  return lines.join('\n')+'\n';
}
