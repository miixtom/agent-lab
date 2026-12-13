// Offline rehearsal with deterministic simulated roles, not real model outputs.
// Trusted harness supplies identity, revision and oracle; persistence and real transport are out of scope.
function exercise(){
  // A deliberately small coordinator for rehearsal; actor identity is supplied by a trusted harness.
  const allowedActors=["worker-A","worker-B","checker"];
  const fixtures=[{id:"T01",before:120,after:100,expected:"LOWER"},{id:"T02",before:100,after:120,expected:"HIGHER"},{id:"T03",before:100,after:100,expected:"SAME"},{id:"T04",before:100,after:null,expected:"UNKNOWN"}];
  const resultSet=["LOWER","HIGHER","SAME","UNKNOWN"];
  function initial(f){return {id:f.id,phase:"READY",rev:0,round:0,worker:null,reviewer:null,answer:null,events:[]};}
  function transition(s,e,f){
    const fail=()=>{throw Error("INVALID_TRANSITION")};
    if(!e||!allowedActors.includes(e.actor)||e.task!==s.id||e.rev!==s.rev||!Number.isSafeInteger(e.rev)||typeof e.event!=="string"||!/^E[0-9]{1,6}$/.test(e.event)||s.events.includes(e.event))fail();
    const keys={claim:["actor","task","rev","event","kind"],submit:["actor","task","rev","event","kind","answer"],review:["actor","task","rev","event","kind","verdict"],verify:["actor","task","rev","event","kind"]};
    if(!Object.hasOwn(keys,e.kind)||Object.keys(e).sort().join()!==keys[e.kind].sort().join())fail();
    const n={...s,rev:s.rev+1,events:[...s.events,e.event]};
    if(e.kind==="claim"&&s.phase==="READY"&&e.actor!=="checker"&&s.round<2){n.worker=e.actor;n.round++;n.phase="WORK";}
    else if(e.kind==="submit"&&s.phase==="WORK"&&e.actor===s.worker&&resultSet.includes(e.answer)){n.answer=e.answer;n.phase="REVIEW";}
    else if(e.kind==="review"&&s.phase==="REVIEW"&&e.actor!==s.worker&&e.actor!=="checker"&&["ACCEPT","REVISE"].includes(e.verdict)){n.reviewer=e.actor;n.phase=e.verdict==="ACCEPT"?"VERIFY":s.round<2?"READY":"FAILED";if(n.phase==="READY"){n.worker=null;n.answer=null;}}
    else if(e.kind==="verify"&&s.phase==="VERIFY"&&e.actor==="checker"){n.phase=s.answer===f.expected?"DONE":"FAILED";}
    else fail();
    return n;
  }
  function rehearsal(){
    let tests=0;const receipts=[];
    const eq=(a,b)=>{if(a!==b)throw Error(`assertion ${tests+1}: ${a} != ${b}`);tests++;};
    const reject=(s,e,f)=>{let blocked=false;try{transition(s,e,f)}catch(err){blocked=err.message==="INVALID_TRANSITION"}eq(blocked,true);};
    for(const f of fixtures){
      let s=initial(f),id=0;
      const event=(actor,kind,extra={})=>({actor,kind,task:f.id,rev:s.rev,event:"E"+(++id),...extra});
      const step=(actor,kind,extra)=>{s=transition(s,event(actor,kind,extra),f);};
      const a="worker-A",b="worker-B";
      const claim=event(a,"claim");s=transition(s,claim,f);eq(s.phase,"WORK");reject(s,claim,f);
      reject(s,event(b,"submit",{answer:f.expected}),f);
      reject(s,event(a,"submit",{answer:f.expected,extra:"untrusted command"}),f);
      step(a,"submit",{answer:f.id==="T01"?"HIGHER":f.expected});eq(s.phase,"REVIEW");
      reject(s,event(a,"review",{verdict:"ACCEPT"}),f);
      reject(s,event("checker","verify"),f);
      if(f.id==="T01"){
        step(b,"review",{verdict:"REVISE"});eq(s.phase,"READY");
        step(a,"claim");step(a,"submit",{answer:f.expected});eq(s.round,2);
      }
      step(b,"review",{verdict:"ACCEPT"});eq(s.phase,"VERIFY");
      reject(s,event(b,"verify"),f);step("checker","verify");eq(s.phase,"DONE");
      reject(s,event(a,"claim"),f);
      receipts.push({task:f.id,phase:s.phase,rounds:s.round,transitions:s.rev});
    }
    const f=fixtures[0];let s=initial(f),i=0;
    const run=(actor,kind,extra={})=>{s=transition(s,{actor,kind,task:f.id,rev:s.rev,event:"E"+(++i),...extra},f);};
    run("worker-A","claim");run("worker-A","submit",{answer:"HIGHER"});run("worker-B","review",{verdict:"ACCEPT"});run("checker","verify");eq(s.phase,"FAILED");
    receipts.push({task:"T01-wrong-consensus",phase:s.phase,rounds:s.round,transitions:s.rev});
    s=initial(f);i=0;
    for(let n=0;n<2;n++){run("worker-A","claim");run("worker-A","submit",{answer:"HIGHER"});run("worker-B","review",{verdict:"REVISE"});}
    eq(s.phase,"FAILED");reject(s,{actor:"worker-A",kind:"claim",task:f.id,rev:s.rev,event:"E99"},f);
    receipts.push({task:"T01-revision-limit",phase:s.phase,rounds:s.round,transitions:s.rev});
    return {tests,receipts};
  }
  return rehearsal();
}
console.log(JSON.stringify(exercise(),null,2));
