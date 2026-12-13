// Offline checkpoint and continuation planner. A trusted host supplies verified
// receipts, revision and availability. No external calls, no deployment.
const isId=x=>typeof x==="string"&&/^[A-Z][A-Z0-9_-]{0,39}$/.test(x);
const isSha=x=>typeof x==="string"&&/^[0-9a-f]{40}$/.test(x);
const phases=["WORK","REVIEW","VERIFY"];
const statuses=["VERIFIED","PARTIAL","PENDING","UNCERTAIN"];
const modes=["MODEL","OFFLINE"];
function plan(job,env){
 const invalid=()=>({action:"QUARANTINE",reason:"INVALID_CHECKPOINT",keep:true,unrelated:"CONTINUE_IF_AUTHORIZED"});
 if(!env||env.ownerStop!==false)return {action:"STOP_ALL",keep:true,unrelated:"STOP"};
 if(!job||!isId(job.id)||!isSha(job.revision)||job.revision!==env.revision||!isSha(job.inputHash)||!Number.isSafeInteger(job.generation)||job.generation<0||job.generation>8||!phases.includes(job.phase)||!Array.isArray(job.parts)||job.parts.length===0||job.parts.length>32)return invalid();
 const ids=new Set();
 for(const p of job.parts){
  if(!p||!isId(p.id)||ids.has(p.id)||!statuses.includes(p.status)||!modes.includes(p.mode))return invalid();
  ids.add(p.id);
  if(p.status==="VERIFIED"&&(!isSha(p.receipt)||p.boundInput!==job.inputHash))return invalid();
 }
 if(env.checkpointVerified!==true||env.leaseVerified!==true)return invalid();
 const verified=job.parts.filter(p=>p.status==="VERIFIED").map(p=>p.id);
 const uncertain=job.parts.filter(p=>p.status==="UNCERTAIN").map(p=>p.id);
 const remaining=job.parts.filter(p=>p.status==="PARTIAL"||p.status==="PENDING");
 const offline=remaining.filter(p=>p.mode==="OFFLINE").map(p=>p.id);
 const model=remaining.filter(p=>p.mode==="MODEL").map(p=>p.id);
 const common={job:job.id,revision:job.revision,generation:job.generation,keep:verified,quarantine:uncertain,unrelated:"CONTINUE_IF_AUTHORIZED"};
 if(verified.length===job.parts.length)return {...common,action:"READY_FOR_INDEPENDENT_ACCEPTANCE"};
 if(job.generation>=8)return {...common,action:"ESCALATE_LIMIT",defer:remaining.map(p=>p.id)};
 // Uncertain requests are never resubmitted. An account-wide problem blocks all
 // inference, but independent offline units may continue using a fresh lease.
 const canModel=env.labStop===false&&env.accountReconciled===true&&env.modelAuthorized===true&&uncertain.length===0;
 if(canModel&&env.originalAvailable===true&&model.length)return {...common,action:"PROPOSE_RESUME",nextGeneration:job.generation+1,units:model,defer:offline};
 if(canModel&&env.replacementAvailable===true&&env.replacementAuthorized===true&&env.replacementIndependent===true&&model.length)return {...common,action:"PROPOSE_HANDOFF",nextGeneration:job.generation+1,units:model,defer:offline};
 if(offline.length)return {...common,action:"PROPOSE_OFFLINE_CONTINUATION",nextGeneration:job.generation+1,units:offline,defer:[...model,...uncertain]};
 return {...common,action:"DEFER_BLOCKED_UNITS",defer:[...model,...uncertain]};
}
function selftest(){
 let n=0;const eq=(a,b)=>{if(JSON.stringify(a)!==JSON.stringify(b))throw Error("assertion "+(n+1));n++;};
 const sha="a".repeat(40),input="b".repeat(40),receipt="c".repeat(40);
 const j={id:"TASK-01",revision:sha,inputHash:input,generation:1,phase:"WORK",parts:[{id:"A",status:"VERIFIED",mode:"OFFLINE",receipt,boundInput:input},{id:"B",status:"PENDING",mode:"MODEL"},{id:"C",status:"PARTIAL",mode:"OFFLINE"}]};
 const e={ownerStop:false,revision:sha,checkpointVerified:true,leaseVerified:true,labStop:false,accountReconciled:true,modelAuthorized:true,originalAvailable:false,replacementAvailable:true,replacementAuthorized:true,replacementIndependent:true};
 let r=plan(j,e);eq(r.action,"PROPOSE_HANDOFF");eq(r.keep,["A"]);eq(r.units,["B"]);eq(r.defer,["C"]);eq(r.nextGeneration,2);
 r=plan(j,{...e,originalAvailable:true});eq(r.action,"PROPOSE_RESUME");
 for(const key of ["replacementAvailable","replacementAuthorized","replacementIndependent","accountReconciled","modelAuthorized"]){r=plan(j,{...e,[key]:false});eq(r.action,"PROPOSE_OFFLINE_CONTINUATION");eq(r.units,["C"]);eq(r.defer,["B"]);eq(r.keep,["A"]);}
 r=plan(j,{...e,labStop:true});eq(r.action,"PROPOSE_OFFLINE_CONTINUATION");
 r=plan(j,{...e,ownerStop:true});eq(r.action,"STOP_ALL");eq(r.unrelated,"STOP");
 for(const key of ["checkpointVerified","leaseVerified"]){eq(plan(j,{...e,[key]:false}).action,"QUARANTINE");}
 eq(plan(j,{...e,revision:"d".repeat(40)}).action,"QUARANTINE");
 eq(plan({...j,generation:8},e).action,"ESCALATE_LIMIT");
 eq(plan({...j,parts:[j.parts[0],j.parts[0]]},e).action,"QUARANTINE");
 eq(plan({...j,parts:[{...j.parts[0],boundInput:"e".repeat(40)}]},e).action,"QUARANTINE");
 eq(plan({...j,parts:[{...j.parts[0],receipt:null}]},e).action,"QUARANTINE");
 r=plan({...j,parts:[j.parts[0],{...j.parts[1],status:"UNCERTAIN"},j.parts[2]]},e);
 eq(r.action,"PROPOSE_OFFLINE_CONTINUATION");eq(r.quarantine,["B"]);eq(r.units,["C"]);eq(r.keep,["A"]);
 r=plan({...j,parts:j.parts.slice(0,2)},{...e,accountReconciled:false});eq(r.action,"DEFER_BLOCKED_UNITS");eq(r.defer,["B"]);
 eq(plan({...j,parts:[j.parts[0]]},e).action,"READY_FOR_INDEPENDENT_ACCEPTANCE");
 eq(plan(j,{}).action,"STOP_ALL");
 eq(plan(j,e).keep,["A"]);eq(j.generation,1);
 return n;
}
export {plan,selftest};
