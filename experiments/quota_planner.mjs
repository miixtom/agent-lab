// Offline admission/batching planner. Trusted host must verify metadata, quota,
// leases, receipts and classification; this module never authorizes or sends requests.
const DAY_CAP=40, ROUTINE_CAP=30, OUTSIDE_RESERVE=10, RECOVERY_RESERVE=10, BATCH=4, MIN_SPACING_MS=15000;
const families=["counterexample","test-design","architecture","review","training"];
const modes=["single","pair"];
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const nn=x=>Number.isSafeInteger(x)&&x>=0;
function plan(s,tasks){
 const empty=(reason)=>({reason,batches:[],offline:[],cached:[],deferred:[],quarantine:[],plannedCalls:0,mayInfer:false});
 if(!s||s.ownerStop!==false||s.labStop!==false||s.accountVerified!==true||s.quotaFresh!==true||s.ledgerVerified!==true||s.noInFlight!==true)return empty("UNVERIFIED_OR_STOP");
 if(!nn(s.used)||!nn(s.remaining)||!nn(s.quotaLimit)||s.used+s.remaining!==s.quotaLimit||s.quotaLimit>50||!nn(s.localAttempts)||s.localAttempts>s.used||!nn(s.now)||!nn(s.lastAttempt)||s.now<s.lastAttempt||!Array.isArray(tasks)||tasks.length>1000)return empty("INVALID_STATE");
 let budget=Math.max(0,Math.min(ROUTINE_CAP-s.localAttempts,s.remaining-OUTSIDE_RESERVE-RECOVERY_RESERVE));
 const r=empty("PLANNED");r.budget=budget;
 const map=new Map(),conflicts=new Set();
 for(const t of tasks){
  if(!t||!sha(t.key)||!families.includes(t.family)||!modes.includes(t.mode)||!nn(t.priority)||t.priority>100||typeof t.deterministic!=="boolean"||typeof t.cachedVerified!=="boolean"||t.syntheticVerified!==true){r.quarantine.push("INVALID_TASK");continue;}
  const canonical=JSON.stringify([t.family,t.mode,t.deterministic,t.cachedVerified]);
  if(map.has(t.key)&&map.get(t.key).canonical!==canonical){conflicts.add(t.key);continue;}
  if(!map.has(t.key)||t.priority>map.get(t.key).task.priority)map.set(t.key,{task:t,canonical});
 }
 const pending=[];
 for(const [key,{task:t}] of map){
  if(conflicts.has(key)){r.quarantine.push(key);continue;}
  if(t.cachedVerified){r.cached.push(key);continue;}
  if(t.deterministic){r.offline.push(key);continue;}
  pending.push(t);
 }
 pending.sort((a,b)=>b.priority-a.priority||a.key.localeCompare(b.key));
 if(s.now-s.lastAttempt<MIN_SPACING_MS){r.reason="PACE";r.deferred=pending.map(t=>t.key);return r;}
 // Same family/role only; keep reviewer distinct in host. Plan reserves both calls
 // up front. It does not imply actual calls are parallel or safe to send yet.
 const claimed=new Set();
 for(const t of pending){
  if(claimed.has(t.key))continue;
  const cost=t.mode==="pair"?2:1;
  if(cost>budget){claimed.add(t.key);r.deferred.push(t.key);continue;}
  const group=pending.filter(x=>!claimed.has(x.key)&&x.family===t.family&&x.mode===t.mode).slice(0,BATCH);
  for(const x of group)claimed.add(x.key);
  r.batches.push({family:t.family,mode:t.mode,keys:group.map(x=>x.key),reservedCalls:cost});
  budget-=cost;r.plannedCalls+=cost;
 }
 return r;
}
function selftest(){
 let n=0;const eq=(a,b)=>{if(JSON.stringify(a)!==JSON.stringify(b))throw Error("assertion "+(n+1)+": "+JSON.stringify(a));n++};
 const s={ownerStop:false,labStop:false,accountVerified:true,quotaFresh:true,ledgerVerified:true,noInFlight:true,used:0,remaining:50,quotaLimit:50,localAttempts:0,now:60000,lastAttempt:0};
 const t=(i,extra={})=>({key:i.toString(16).padStart(64,"0"),family:"counterexample",mode:"pair",priority:50,deterministic:false,cachedVerified:false,syntheticVerified:true,...extra});
 const tasks=Array.from({length:16},(_,i)=>t(i+1));
 let r=plan(s,tasks);eq(r.batches.length,4);eq(r.plannedCalls,8);eq(r.batches.map(b=>b.keys.length),[4,4,4,4]);eq(r.mayInfer,false);
 r=plan(s,[t(1),t(1),t(2,{deterministic:true}),t(3,{cachedVerified:true})]);eq(r.plannedCalls,2);eq(r.offline,[t(2).key]);eq(r.cached,[t(3).key]);
 r=plan(s,[t(1),t(1,{mode:"single"})]);eq(r.quarantine,[t(1).key]);eq(r.plannedCalls,0);
 r=plan(s,[t(1,{syntheticVerified:false})]);eq(r.quarantine,["INVALID_TASK"]);eq(r.plannedCalls,0);
 r=plan(s,[t(1,{mode:"single"}),t(2,{family:"review"})]);eq(r.plannedCalls,3);eq(r.batches.length,2);
 r=plan({...s,used:29,remaining:21,localAttempts:29},[t(1),t(2,{mode:"single"})]);eq(r.plannedCalls,1);eq(r.deferred,[t(1).key]);
 for(const k of ["accountVerified","quotaFresh","ledgerVerified","noInFlight"]){r=plan({...s,[k]:false},tasks);eq(r.plannedCalls,0);eq(r.mayInfer,false);}
 for(const k of ["ownerStop","labStop"]){r=plan({...s,[k]:true},tasks);eq(r.plannedCalls,0);}
 for(const bad of [{remaining:49},{used:-1},{localAttempts:1},{quotaLimit:51},{lastAttempt:70000}])eq(plan({...s,...bad},tasks).reason,"INVALID_STATE");
 r=plan({...s,now:1000},[t(1),t(2,{deterministic:true})]);eq(r.reason,"PACE");eq(r.offline,[t(2).key]);eq(r.plannedCalls,0);
 r=plan(s,[t(1,{priority:1}),t(2,{priority:99})]);eq(r.batches[0].keys,[t(2).key,t(1).key]);
 for(let used=0;used<=50;used++){r=plan({...s,used,remaining:50-used,localAttempts:used},tasks);eq(r.plannedCalls<=Math.max(0,30-used),true);eq(r.mayInfer,false);}
 return n;
}
export {plan,selftest};
