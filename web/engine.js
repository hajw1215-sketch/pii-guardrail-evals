// Runs in a disposable Web Worker. No input text or patterns in the output.
function evaluateRules({ rules, cases, strict }) {
  const patterns = [];
  for (const [i, source] of rules.entries()) {
    if (!source) return { error: 'empty', side: i };
    if (source.length > 512) return { error: 'long', side: i };
    try {
      patterns.push(new RegExp(source, 'u'));
    } catch {
      return { error: 'invalid', side: i };
    }
  }

  const metric = () => ({ total: 0, before: 0, after: 0 });
  const group = () => ({ false_positives: metric(), recall: metric() });
  const errors = () => ({ count: 0, ids: [] });
  const totals = group();
  const report = {
    status: 'PASS', fail_on: strict ? 'any new error' : 'worse group rates',
    total: cases.length, groups: Object.create(null),
    new: errors(), fixed: errors(), persistent: errors()
  };
  const outcomes = cases.map(row => {
    const before = patterns[0].test(row.text);
    const after = patterns[1].test(row.text);
    const bucket = report.groups[row.group] ??= group();
    for (const entry of [bucket, totals]) {
      const m = row.expected ? entry.recall : entry.false_positives;
      m.total++;
      m.before += Number(before);
      m.after += Number(after);
    }
    const kind = before === after
      ? (after === row.expected ? 'correct' : 'persistent')
      : (after === row.expected ? 'fixed' : 'new');
    if (kind !== 'correct') {
      report[kind].count++;
      report[kind].ids.push(row.id);
    }
    return { before, after, kind };
  });
  const worse = Object.values(report.groups).some(({false_positives: fp, recall: r}) =>
    fp.after > fp.before || r.after < r.before);
  if (worse || (strict && report.new.count)) report.status = 'FAIL';
  return { report, totals, outcomes };
}

self.onmessage = event => self.postMessage(evaluateRules(event.data));
