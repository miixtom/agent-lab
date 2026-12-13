// Offline decision policy. A trusted host must authenticate every evidence field.
// This module proposes recovery; it never sends requests, grants authorization,
// changes the existing ledger, or replays an ambiguous attempt.
const MAX_DAILY=40, FRESH_MS=5*60*1000;
const zero=x=>typeof x==="number"&&x===0;
const integer=x=>Number.isSafeInteger(x)&&x>=0;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{40}$/.test(x);
const id=x=>typeof x==="string"&&/^[1-9][0-9]*$/.test(x);
const costFields=["usage","usage_daily","usage_weekly","usage_monthly","byok_usage","byok_usage_daily","byok_usage_weekly","byok_usage_monthly"];
function decide(s){
 const result=(action,reason)=>({action,reason,mayInfer:false,offline:"CONTINUE_IF_AUTHORIZED"});
 if(!s||s.ownerStop!==false)return {...result("STOP_ALL","OWNER_STOP"),offline:"STOP"};
 if(s.labStop!==false)return result("HOLD","LAB_STOP");
 if(s.ledgerVerified!==true||s.reviewedRevision!==true||!sha(s.revision)||s.authorizationVerified!==true)return result("HOLD","TRUST");
 const f=s.failed;
 if(!f||!id(f.event)||!id(f.run)||!sha(f.revision)||f.status!=="MODEL_UNAVAILABLE"||f.receiptVerified!==true||f.inFlight!==false)return result("HOLD","INCIDENT_UNRESOLVED");
 // A missing historical error code is not itself a permanent veto.
 // Keep the failed receipt, never retry it, and require fresh financial evidence.
 const e=s.evidence,d=e?.key?.data,q=d?.free_model_daily_requests;
 if(!e||e.authenticated!==true||e.accountUnfunded!==true||e.autoTopupOff!==true||e.dedicatedKeyVerified!==true||
    e.boundRun!==f.run||!integer(e.observedAt)||!integer(s.now)||s.now<e.observedAt||s.now-e.observedAt>FRESH_MS)return result("HOLD","EVIDENCE");
 if(d?.is_free_tier!==true||d.is_management_key!==false||d.is_provisioning_key!==false||!costFields.every(k=>zero(d[k])))return result("HOLD","COST_OR_KEY");
 if(!q||!integer(q.limit)||!integer(q.used)||!integer(q.remaining)||q.limit===0||q.used+q.remaining!==q.limit)return result("HOLD","QUOTA_UNKNOWN");
 if(q.remaining<1||q.used>=MAX_DAILY)return result("WAIT_QUOTA","DAILY_LIMIT");
 if(!integer(s.localAttemptsToday)||s.localAttemptsToday>=MAX_DAILY)return result("WAIT_QUOTA","LOCAL_LIMIT");
 if(s.accountThrottleCleared!==true)return result("WAIT_QUOTA","ACCOUNT_THROTTLE_UNKNOWN");
 if(!id(s.newEvent)||s.newEvent===f.event||s.newClaimVerified!==true||s.fixedFreeModelVerified!==true||s.zeroPricePolicyVerified!==true)return result("HOLD","NEW_CLAIM");
 return {...result("PROPOSE_SINGLE_FRESH_PROBE","OLD_ATTEMPT_ABANDONED"),quarantine:{event:f.event,run:f.run,revision:f.revision},maxInferenceAttempts:1,neverReplay:true};
}
function selftest(){
 let n=0;
 const eq=(a,b)=>{if(a!==b)throw Error("test "+(n+1)+": "+a+" != "+b);n++;};
 const rev="a".repeat(40);
 const d={is_free_tier:true,is_management_key:false,is_provisioning_key:false,...Object.fromEntries(costFields.map(k=>[k,0])),free_model_daily_requests:{limit:50,used:2,remaining:48}};
 const f={event:"10",run:"11",revision:rev,status:"MODEL_UNAVAILABLE",receiptVerified:true,inFlight:false};
 const e={authenticated:true,accountUnfunded:true,autoTopupOff:true,dedicatedKeyVerified:true,boundRun:"11",observedAt:1000,key:{data:d}};
 const s={ownerStop:false,labStop:false,ledgerVerified:true,reviewedRevision:true,revision:rev,authorizationVerified:true,failed:f,evidence:e,now:2000,localAttemptsToday:2,accountThrottleCleared:true,newEvent:"12",newClaimVerified:true,fixedFreeModelVerified:true,zeroPricePolicyVerified:true};
 let r=decide(s);eq(r.action,"PROPOSE_SINGLE_FRESH_PROBE");eq(r.mayInfer,false);eq(r.maxInferenceAttempts,1);eq(r.neverReplay,true);eq(r.quarantine.run,"11");
 eq(decide({...s,ownerStop:true}).offline,"STOP");
 for(const k of ["labStop","ledgerVerified","reviewedRevision","authorizationVerified","accountThrottleCleared","newClaimVerified","fixedFreeModelVerified","zeroPricePolicyVerified"]){eq(decide({...s,[k]:k==="labStop"}).mayInfer,false);eq(decide({...s,[k]:k==="labStop"}).action==="PROPOSE_SINGLE_FRESH_PROBE",false);}
 for(const k of ["authenticated","accountUnfunded","autoTopupOff","dedicatedKeyVerified"])eq(decide({...s,evidence:{...e,[k]:false}}).action,"HOLD");
 for(const k of costFields){for(const v of [undefined,false,0.001,-1])eq(decide({...s,evidence:{...e,key:{data:{...d,[k]:v}}}}).action,"HOLD");}
 for(const [k,v] of [["inFlight",true],["receiptVerified",false],["event","0"],["run","12"],["status","MODEL_COST_UNKNOWN"],["revision","bad"]])eq(decide({...s,failed:{...f,[k]:v}}).action,"HOLD");
 eq(decide({...s,now:301001}).action,"HOLD");eq(decide({...s,now:999}).action,"HOLD");eq(decide({...s,newEvent:"10"}).action,"HOLD");
 eq(decide({...s,localAttemptsToday:40}).action,"WAIT_QUOTA");
 for(const q of [{limit:50,used:50,remaining:0},{limit:50,used:40,remaining:10}])eq(decide({...s,evidence:{...e,key:{data:{...d,free_model_daily_requests:q}}}}).action,"WAIT_QUOTA");
 for(const q of [null,{limit:50,used:1,remaining:48},{limit:50,used:1.5,remaining:48.5}])eq(decide({...s,evidence:{...e,key:{data:{...d,free_model_daily_requests:q}}}}).action,"HOLD");
 eq(decide({...s,evidence:{...e,key:{data:{...d,is_free_tier:false}}}}).action,"HOLD");
 return n;
}
export {decide,selftest};
