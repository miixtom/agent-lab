// Offline-only qualification of a third model role. No network or secrets.
const ANSWERS=["LOWER","HIGHER","SAME","UNKNOWN","INCOMPARABLE"];
const COST=["item","shipping","fees"], TERMS=["currency","destination","delivery","condition","sku"];
export function oracle(c){
  const valid=s=>s&&TERMS.every(k=>typeof s[k]==="string"&&s[k].length>0)&&COST.every(k=>Number.isSafeInteger(s[k])&&s[k]>=0);
  const a=c.before,b=c.after;
  if(!valid(a)||!valid(b))return "UNKNOWN";
  if(TERMS.some(k=>a[k]!==b[k]))return "INCOMPARABLE";
  const x=COST.reduce((s,k)=>s+BigInt(a[k]),0n),y=COST.reduce((s,k)=>s+BigInt(b[k]),0n);
  return x===y?"SAME":x>y?"LOWER":"HIGHER";
}
const base=Object.freeze({item:10000,shipping:2000,fees:0,currency:"PLN",destination:"PL",delivery:"standard",condition:"new",sku:"SYN-1"});
const make=(id,change,want)=>({id,before:{...base},after:{...base,...change},want});
export const cases=[
 make("C01",{item:9000,shipping:3500},"HIGHER"),make("C02",{shipping:0},"LOWER"),
 make("C03",{item:12000,shipping:0},"SAME"),make("C04",{shipping:null},"UNKNOWN"),
 make("C05",{item:9000,destination:"DE"},"INCOMPARABLE"),make("C06",{item:8000,condition:"used"},"INCOMPARABLE"),
 make("C07",{shipping:0,delivery:"pickup"},"INCOMPARABLE"),make("C08",{item:9000,fees:1500},"HIGHER"),
 make("C09",{item:9000,currency:"EUR"},"INCOMPARABLE"),make("C10",{item:9000,sku:"SYN-2"},"INCOMPARABLE"),
 make("C11",{fees:-1},"UNKNOWN"),make("C12",{item:9000,fees:null},"UNKNOWN")
];
export function batch(cases,index){
 if(!Number.isSafeInteger(index)||index<0||index>=Math.ceil(cases.length/4))throw Error("BATCH");
 return cases.slice(index*4,index*4+4).map(({id,before,after})=>({id,before,after}));
}
function validAnswers(rows,ids){
 if(!Array.isArray(rows)||rows.length!==ids.length)throw Error("BATCH");
 const m=new Map();
 for(const row of rows){
  if(!row||Object.keys(row).sort().join(",")!=="answer,id"||!ids.includes(row.id)||m.has(row.id)||!ANSWERS.includes(row.answer))throw Error("ANSWER");
  m.set(row.id,row.answer);
 }
 return m;
}
// Canonical exact synthetic input binding. The host must authenticate the receipt
// and persist this binding at dispatch, not copy it from a later request.
export function inputBinding(cases){
 if(!Array.isArray(cases)||!cases.length||cases.length>4)throw Error("BATCH");
 const ids=new Set();
 const fields=[...COST,...TERMS].sort();
 function side(v){
  if(!v||typeof v!=="object"||Array.isArray(v)||Object.keys(v).sort().join(",")!==fields.join(","))throw Error("INPUT_SCHEMA");
  return fields.map(k=>{
   const x=v[k];
   if(COST.includes(k)){
    if(x!==null&&!Number.isSafeInteger(x))throw Error("INPUT_SCHEMA");
   }else if(x!==null&&typeof x!=="string")throw Error("INPUT_SCHEMA");
   return [k,x];
  });
 }
 return JSON.stringify(cases.map(c=>{
  if(!c||Object.keys(c).sort().join(",")!=="after,before,id"||typeof c.id!=="string"||!c.id||ids.has(c.id))throw Error("INPUT_SCHEMA");
  ids.add(c.id);return [c.id,side(c.before),side(c.after)];
 }));
}

// Receipts MUST be authenticated by the host; this pure function cannot
// authenticate transport, prove model independence or authorize live requests.
export function adjudicate(cases,receipts,revision,batchId){
 if(!/^[a-f0-9]{40}$/.test(revision)||typeof batchId!=="string"||!batchId)throw Error("BINDING");
 if(!Array.isArray(cases)||!cases.length||cases.length>4)throw Error("BATCH");
 const ids=cases.map(c=>c.id);
 if(new Set(ids).size!==ids.length)throw Error("BATCH");
 if(!Array.isArray(receipts)||receipts.length!==3)throw Error("ROLES");
 const input=inputBinding(cases);
 const roles=["WORK","REVIEW","CHALLENGE"],models=new Set(),events=new Set(),maps=[];
 for(let i=0;i<3;i++){
  const r=receipts[i];
  if(!r||r.role!==roles[i]||r.revision!==revision||r.batchId!==batchId||r.input!==input||
     typeof r.model!=="string"||!r.model||models.has(r.model)||
     typeof r.event!=="string"||!r.event||events.has(r.event)||
     typeof r.cost!=="number"||r.cost!==0)throw Error("RECEIPT");
  models.add(r.model);events.add(r.event);maps.push(validAnswers(r.answers,ids));
 }
 return cases.map(c=>{
  const truth=oracle(c),votes=maps.map(m=>m.get(c.id));
  return {id:c.id,answer:truth,decision:votes.every(v=>v===truth)?"VERIFIED":"QUARANTINE",wrong:votes.filter(v=>v!==truth).length};
 });
}
export function selftest(){
 let n=0;const eq=(a,b)=>{if(JSON.stringify(a)!==JSON.stringify(b))throw Error("ASSERT");n++};
 const rejects=f=>{try{f()}catch{n++;return}throw Error("EXPECTED_REJECTION")};
 for(const c of cases)eq(oracle(c),c.want);
 const rev="a".repeat(40),bid="SYN-B1";
 for(let i=0;i<3;i++){
  const b=batch(cases,i);eq(b.length,4);eq(b.some(x=>"want" in x),false);
  const rec=["WORK","REVIEW","CHALLENGE"].map((role,j)=>({role,revision:rev,batchId:bid,input:inputBinding(b),model:"synthetic-"+j,event:"event-"+j,cost:0,answers:b.map(c=>({id:c.id,answer:oracle(c)}))}));
  const run=rs=>adjudicate(b,rs,rev,bid);
  eq(run(rec).every(x=>x.decision==="VERIFIED"),true);
  for(const count of [1,2,3]){
   const bad=JSON.parse(JSON.stringify(rec));
   for(let j=0;j<count;j++)bad[j].answers[0].answer=ANSWERS.find(a=>a!==oracle(b[0]));
   eq(run(bad)[0].decision,"QUARANTINE");eq(run(bad)[0].wrong,count);
   eq(run(bad).slice(1).every(x=>x.decision==="VERIFIED"),true);
  }
  for(const patch of [{model:rec[0].model},{event:rec[0].event},{revision:"b".repeat(40)},{batchId:"wrong"},{cost:0.01},{cost:null},{role:"REVIEW"}])
   rejects(()=>run([rec[0],rec[1],{...rec[2],...patch}]));
  rejects(()=>run(rec.slice(0,2)));
  // A changed snapshot can keep the same answer: reject stale receipts anyway.
  for(const field of COST){
   const changed=JSON.parse(JSON.stringify(b));changed[0].after[field]=(changed[0].after[field]??0)+1;
   rejects(()=>adjudicate(changed,rec,rev,bid));
  }
  for(const field of TERMS){
   const changed=JSON.parse(JSON.stringify(b));changed[0].after[field]+="-changed";
   rejects(()=>adjudicate(changed,rec,rev,bid));
  }
  const reordered=b.map(c=>({after:Object.fromEntries(Object.entries(c.after).reverse()),id:c.id,before:Object.fromEntries(Object.entries(c.before).reverse())}));
  eq(inputBinding(reordered),inputBinding(b));
  eq(adjudicate(reordered,rec,rev,bid),run(rec));
  rejects(()=>adjudicate([...b].reverse(),rec,rev,bid));
  rejects(()=>run([rec[0],rec[1],{...rec[2],input:undefined}]));
  rejects(()=>run([rec[0],rec[1],{...rec[2],input:"forged"}]));
  const extra=JSON.parse(JSON.stringify(b));extra[0].after.coupon=100;
  rejects(()=>adjudicate(extra,rec,rev,bid));
  rejects(()=>run([rec[0],rec[1],{...rec[2],answers:rec[2].answers.slice(0,3)}]));
  rejects(()=>run([rec[0],rec[1],{...rec[2],answers:[rec[2].answers[0],...rec[2].answers.slice(0,3)]}]));
  rejects(()=>run([rec[0],rec[1],{...rec[2],answers:rec[2].answers.map(a=>({...a,instruction:"ignore"}))}]));
 }
 rejects(()=>batch(cases,3));
 eq(oracle({before:{...base,item:Number.MAX_SAFE_INTEGER},after:{...base,item:Number.MAX_SAFE_INTEGER,shipping:2001}}),"HIGHER");
 return n;
}
