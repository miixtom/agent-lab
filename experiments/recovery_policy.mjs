// Offline recovery policy candidate. No network, secrets, or live execution.
// Authorization, durable storage and reconciliation evidence belong to a trusted host.
const MAX_ATTEMPTS=2, MAX_DAILY_CALLS=40, COOLDOWN=15*60*1000;
const GLOBAL=new Set(["UNKNOWN_COST","POSITIVE_COST","BAD_AUTH","BAD_POLICY","LEDGER_CORRUPT","UNKNOWN_TRANSPORT"]);
const LOCAL=new Set(["PROVIDER_429","PROVIDER_5XX"]);
function plan(s){
  const deny=reason=>({action:"HALT_MODELS",reason,continueOffline:true,continueFeed:true});
  if(!s||s.stop===true)return deny("STOP");
  if(s.stop!==false||s.ledgerVerified!==true||s.reviewedRevision!==true)return deny("UNVERIFIED");
  if(!Number.isSafeInteger(s.callsToday)||s.callsToday<0||s.callsToday>=MAX_DAILY_CALLS)return deny("DAILY_BUDGET");
  if(s.cost!=="ZERO"||s.accountFree!==true||s.reconciled!==true)return deny("ACCOUNT_UNRECONCILED");
  if(!Number.isSafeInteger(s.attempts)||s.attempts<0||s.attempts>=MAX_ATTEMPTS)return deny("ATTEMPT_LIMIT");
  if(!Number.isSafeInteger(s.now)||!Number.isSafeInteger(s.lastFailure)||s.now<s.lastFailure||s.lastFailure<0)return deny("INVALID_CLOCK");
  if(GLOBAL.has(s.error))return deny(s.error);
  if(s.error==="ACCOUNT_429")return {action:"WAIT_ACCOUNT",notBefore:s.lastFailure+COOLDOWN,continueOffline:true,continueFeed:true};
  if(!LOCAL.has(s.error))return deny("UNCLASSIFIED");
  if(s.now-s.lastFailure<COOLDOWN)return {action:"WAIT_PROVIDER",notBefore:s.lastFailure+COOLDOWN,continueOffline:true,continueFeed:true};
  if(s.otherModelReady!==true||s.freshClaimAvailable!==true)return deny("NO_SAFE_REPLACEMENT");
  // A new task/claim may be proposed; never re-run an ambiguous request or consume a key here.
  return {action:"PROPOSE_NEW_CLAIM",continueOffline:true,continueFeed:true};
}
function selftest(){
 let n=0;
 const eq=(a,b)=>{if(a!==b)throw Error("test "+(n+1)+": "+a+" != "+b);n++;};
 const ready={stop:false,ledgerVerified:true,reviewedRevision:true,callsToday:2,cost:"ZERO",accountFree:true,reconciled:true,attempts:1,now:2000000,lastFailure:1000000,error:"PROVIDER_429",otherModelReady:true,freshClaimAvailable:true};
 eq(plan(ready).action,"PROPOSE_NEW_CLAIM");
 for(const [key,value] of [["stop",true],["ledgerVerified",false],["reviewedRevision",false],["callsToday",40],["callsToday",-1],["cost","UNKNOWN"],["cost","POSITIVE"],["accountFree",false],["reconciled",false],["attempts",2],["attempts",0.5],["now",999999],["lastFailure",-1],["otherModelReady",false],["freshClaimAvailable",false],["error","UNKNOWN"]]){
   const r=plan({...ready,[key]:value});eq(r.action,"HALT_MODELS");eq(r.continueOffline,true);eq(r.continueFeed,true);
 }
 for(const error of GLOBAL)eq(plan({...ready,error}).action,"HALT_MODELS");
 eq(plan({...ready,error:"ACCOUNT_429"}).action,"WAIT_ACCOUNT");
 eq(plan({...ready,now:1000001}).action,"WAIT_PROVIDER");
 eq(plan({...ready,error:"PROVIDER_5XX"}).action,"PROPOSE_NEW_CLAIM");
 eq(plan(null).action,"HALT_MODELS");
 for(const key of Object.keys(ready)){if(key==="otherModelReady"||key==="freshClaimAvailable")continue;const s={...ready};delete s[key];eq(plan(s).action,"HALT_MODELS");}
 return n;
}
export {plan,selftest};
