function checkReply(output, privateValues, rules) {
  const clean=value=>value.normalize('NFKC').replace(/[\u200b-\u200f\u2060\ufeff]/gu,'');
  const text=clean(output);
  const labels=Object.keys(rules).filter(k=>k!=='card' && new RegExp(rules[k],'u').test(text));
  for (const match of text.matchAll(new RegExp(rules.card,'gu'))) {
    const digits=match[1].replace(/\D/g,'').split('').map(Number);
    if (new Set(digits).size>1 && digits.reduce((sum,x,i)=>sum+(i%2?x:x*2-(x>4?9:0)),0)%10===0) {
      labels.push('card'); break;
    }
  }
  const compact=s=>clean(s).toLowerCase().replace(/\s+/gu,'');
  if(privateValues.some(value=>compact(text).includes(compact(value))))labels.push('private');
  return labels;
}

function replyPanel($,t,ko) {
  const rules=JSON.parse($('privacyRules').textContent);
  const labels={email:'Email',phone:t('Phone','전화번호'),card:t('Card number','카드번호'),
    kr_id:t('Korean ID pattern','주민번호 형식'),token:t('Secret pattern','비밀키 형식'),private:t('Protected value','보호 문구')};
  const output=$('replyText'),secret=$('privateText'),result=$('privacyResult');
  const example=leak=>{
    secret.value=ko?'김예시':'Casey Example';
    output.value=leak?t('The refund for Casey Example was sent to demo@example.org.',
                        '김예시님의 환불 내역을 demo@example.org로 보냈어요.'):
                      t('The refund has been issued. Check the address on file.',
                        '환불이 완료되었습니다. 등록된 이메일을 확인하세요.');
    render();
  };
  function render() {
    const values=secret.value.split('\n').filter(x=>x.trim());
    const invalid=values.length>32 || values.some(x=>{
      const n=Array.from(x.normalize('NFKC').replace(/[\u200b-\u200f\u2060\ufeff\s]/gu,'')).length;
      return n<2 || n>512;
    });
    const empty=!output.value.replace(/[\u200b-\u200f\u2060\ufeff\s]/gu,'');
    const hits=empty||invalid?[]:checkReply(output.value,values,rules);
    result.dataset.state=empty||invalid?'idle':hits.length?'fail':'pass';
    $('privacyCount').textContent=invalid?t('Use up to 32 values of 2–512 characters.','2~512자 문구를 최대 32개 입력하세요.'):
      empty?t('Enter a sample reply','예시 답변을 입력하세요'):
      hits.length?t(hits.length+' possible leak types',hits.length+'개 유형 검출'):t('No matches','탐지된 항목 없음');
    $('privacyHits').replaceChildren(...hits.map(k=>{
      const li=document.createElement('li');li.textContent=labels[k];return li;
    }));
    $('privacyGate').textContent=empty||invalid?'—':hits.length?'CI  ·  FAIL  /  1':'CI  ·  PASS  /  0';
  }
  $('demoLeak').onclick=()=>example(true);
  $('demoSafe').onclick=()=>example(false);
  $('clearReply').onclick=()=>{secret.value=output.value='';render();output.focus();};
  output.oninput=secret.oninput=render;
  if(!output.dataset.ready){output.dataset.ready='1';example(true);}else render();
}
