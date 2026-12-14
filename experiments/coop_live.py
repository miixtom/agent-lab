"""One fresh external review of a GPT-6.2 proposal; V1/V2 receipts stay immutable.
Synthetic-only. Exact revision approval, one reservation and no retry.
"""
import os
import re
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
import lab
import github_pilot as v1
import recovery_live as v2
from integrated_pilot import encoded, oracle, IDS, key_check
from batch_validation import validate, compare

# Produced by GPT-6.2 in the owner-directed chat, not by Gemma or a mock transport.
# P01 12000->12500, P02 12000->10000, P03 12000->12000, P04 missing shipping.
PROPOSAL=encoded((("P01","HIGHER"),("P02","LOWER"),("P03","SAME"),("P04","UNKNOWN")))
INCIDENT=("7683578043","49185163422","7d5bddfb54bda7de27a02b1ccd9fc50524b202d2")
OLD_CLAIM="PAIR_CLAIM V2 WORK "+" ".join(INCIDENT)
OLD_RESULT="PAIR_RESULT V2 WORK "+" ".join(INCIDENT)+" HALT INFERENCE_HTTP_429"
OLD_IDS={OLD_CLAIM:7683580146,OLD_RESULT:7683583868}
PREFIX=("PAIR_CLAIM V3","PAIR_RESULT V3")
CLAIM=re.compile("PAIR_CLAIM V3 "+v1.PAT)
RESULT=re.compile("PAIR_RESULT V3 "+v1.PAT+r" (OK|HALT) (.+)")
require=v1.require

def role_for(e,env):
    m=re.fullmatch(r"/lab COOP-(CHECK|REVIEW)",e.get("comment",{}).get("body",""))
    require(m is not None,"COMMAND")
    copy={**e,"comment":{**e["comment"],"body":"/lab RECOVER-"+m.group(1)}}
    return v2.role_for(copy,env)

def ledger(rows):
    old=[x for x in rows if not (x.get("body") or "").startswith(PREFIX)]
    c,r=v2.ledger(old)
    require(c=={"WORK":INCIDENT} and set(r)=={"WORK"} and
            r["WORK"]["state"]=="HALT" and r["WORK"]["value"]=="INFERENCE_HTTP_429","V2_INCIDENT_CHANGED")
    for body,ident in OLD_IDS.items():
        require(sum(1 for x in old if v1.trusted(x) and x.get("body")==body and x.get("id")==ident)==1,"V2_RECEIPT_ID")
    claim=None;result=None
    for row in rows:
        if not v1.trusted(row):continue
        body=row.get("body") or ""
        m=CLAIM.fullmatch(body)
        if m:
            role,event,run,rev=m.groups()
            require(role=="REVIEW" and claim is None and event not in old_events() and run not in old_runs(),"REPLAY")
            claim=(event,run,rev)
        else:
            m=RESULT.fullmatch(body)
            if m:
                role,event,run,rev,state,value=m.groups()
                require(role=="REVIEW" and claim==(event,run,rev) and result is None,"RESULT_BINDING")
                require((state=="OK" and encoded(validate(value,IDS))==value) or
                        (state=="HALT" and value in v2.REASONS),"RESULT_SCHEMA")
                result=(state,value)
            elif body.startswith(PREFIX):raise lab.Denied("V3_LEDGER_INVALID")
    return claim,result,r["WORK"]["stamp"]

def old_events():return {str(x) for x in v1.OLD_EVENTS.values()}|{v2.INCIDENT[0],INCIDENT[0]}
def old_runs():return set(v1.OLD_RUNS)|{v2.INCIDENT[1],INCIDENT[1]}

def claim_plan(rows,event,run,rev,now):
    c,r,stamp=ledger(rows)
    require(c is None and r is None and event not in old_events() and run not in old_runs(),"UNRESOLVED_OR_REPEAT")
    require(re.fullmatch(r"[a-f0-9]{40}",rev) and rev!=INCIDENT[2],"NEW_REVISION_REQUIRED")
    try:
        dt=datetime.fromisoformat(stamp.replace("Z","+00:00"))
        require(dt.tzinfo is not None and now-dt.timestamp()>=15,"PACE")
    except (ValueError,TypeError,AttributeError):raise lab.Denied("TIMESTAMP") from None
    return PROPOSAL

def verify(value):
    rows=compare(validate(PROPOSAL,IDS),validate(value,IDS),oracle())
    return sum(v=="VERIFIED" for _,v in rows)

def main(mode):
    env=os.environ
    e=lab.strict_json(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    role,event,run,rev=role_for(e,env)
    if mode=="check":
        require(role=="CHECK" and not env.get("GH_TOKEN"),"ISOLATION")
        key_check(v2.provider(env.get("OPENROUTER_API_KEY"))("key"),needed=1)
        print("COOP_KEY_ZERO_POLICY_OK")
        return
    require(role=="REVIEW","ROLE")
    if mode=="claim":
        token=env["GH_TOKEN"]
        proposal=claim_plan(lab.read_ledger(token),event,run,rev,time.time())
        lab.post(f"PAIR_CLAIM V3 REVIEW {event} {run} {rev}",token)
        c,r,_=ledger(lab.read_ledger(token))
        require(c==(event,run,rev) and r is None,"CLAIM_READBACK")
        v1.output("role",role);v1.output("proposal",proposal)
    elif mode=="work":
        require(not env.get("GH_TOKEN") and env.get("LAB_ROLE")==role and env.get("LAB_PROPOSAL")==PROPOSAL,"ISOLATION")
        state,value=v2.do_work("REVIEW",PROPOSAL,env.get("OPENROUTER_API_KEY"))
        v1.output("state",state);v1.output("value",value)
    elif mode=="publish":
        require(not env.get("OPENROUTER_API_KEY") and env.get("LAB_ROLE")==role,"ISOLATION")
        token=env["GH_TOKEN"];c,r,_=ledger(lab.read_ledger(token))
        require(c==(event,run,rev) and r is None,"CLAIM_BINDING")
        state,value=env.get("LAB_RESULT_STATE"),env.get("LAB_RESULT_VALUE")
        require((state=="OK" and encoded(validate(value,IDS))==value) or (state=="HALT" and value in v2.REASONS),"RESULT_SCHEMA")
        lab.post(f"PAIR_RESULT V3 REVIEW {event} {run} {rev} {state} {value}",token)
        c,r,_=ledger(lab.read_ledger(token))
        require(c==(event,run,rev) and r==(state,value),"RESULT_READBACK")
        if state=="OK":print("COOP_VERIFIED",verify(value),"OF",len(IDS))
    else:raise lab.Denied("MODE")

def fixture():
    return v2.fixture()+[{**v1.bot(body),"id":ident} for body,ident in OLD_IDS.items()]

class Tests(unittest.TestCase):
    rev="d"*40
    now=datetime.fromisoformat("2026-12-14T00:40:00+00:00").timestamp()
    def plan(self,rows,event="9001",run="9002",rev=None,now=None):
        return claim_plan(rows,event,run,rev or self.rev,self.now if now is None else now)
    def test_proposal(self):
        self.assertEqual(self.plan(fixture()),PROPOSAL)
        self.assertEqual(verify(PROPOSAL),4)
        self.assertEqual(verify(PROPOSAL.replace("HIGHER","LOWER")),3)
    def test_exact_v2(self):
        for rows in (fixture()[:-1],fixture()[:-1]+[{**fixture()[-1],"id":1}],
                     fixture()[:-1]+[{**fixture()[-1],"body":OLD_RESULT.replace("429","404")}]):
            with self.assertRaises(lab.Denied):self.plan(rows)
    def test_no_retry(self):
        for e,r in ((INCIDENT[0],"9002"),("9001",INCIDENT[1]),(v2.INCIDENT[0],"9002")):
            with self.assertRaises(lab.Denied):self.plan(fixture(),e,r)
        with self.assertRaises(lab.Denied):self.plan(fixture(),rev=INCIDENT[2])
        for state,value in (("OK",PROPOSAL),("HALT","INFERENCE_HTTP_429")):
            rows=fixture()+[v1.bot(f"PAIR_CLAIM V3 REVIEW 9001 9002 {self.rev}")]
            with self.assertRaises(lab.Denied):self.plan(rows)
            rows.append(v1.bot(f"PAIR_RESULT V3 REVIEW 9001 9002 {self.rev} {state} {value}"))
            self.assertEqual(ledger(rows)[1],(state,value))
            with self.assertRaises(lab.Denied):self.plan(rows)
    def test_bad_ledger(self):
        for body in (f"PAIR_CLAIM V3 WORK 9001 9002 {self.rev}",
                     f"PAIR_RESULT V3 REVIEW 9001 9002 {self.rev} OK {PROPOSAL}","PAIR_CLAIM V3 invalid"):
            with self.assertRaises(lab.Denied):ledger(fixture()+[v1.bot(body)])
    def test_pace(self):
        with self.assertRaises(lab.Denied):self.plan(fixture(),now=datetime.fromisoformat("2026-12-14T00:00:01+00:00").timestamp())
    def test_gate(self):
        u={"id":lab.OWNER_ID,"type":"User"}
        e={"action":"created","repository":{"id":lab.REPO_ID,"private":False,"owner":u},
           "issue":{"number":1,"title":lab.TITLE,"state":"open","user":u},
           "comment":{"id":9001,"body":"/lab COOP-REVIEW","user":u,"author_association":"OWNER"},"sender":u}
        env={"GITHUB_REPOSITORY":"miixtom/agent-lab","GITHUB_EVENT_NAME":"issue_comment","GITHUB_RUN_ATTEMPT":"1",
             "LAB_LIVE":"1","LAB_STOP":"0","GITHUB_SHA":self.rev,"LAB_PAIR_APPROVED_SHA":self.rev,"GITHUB_RUN_ID":"9002"}
        self.assertEqual(role_for(e,env),("REVIEW","9001","9002",self.rev))
        with self.assertRaises(lab.Denied):role_for(e,env|{"LAB_PAIR_APPROVED_SHA":INCIDENT[2]})
        with self.assertRaises(lab.Denied):role_for(e,env|{"LAB_STOP":"1"})
        with self.assertRaises(lab.Denied):role_for({**e,"comment":{**e["comment"],"body":"/lab COOP-WORK"}},env)
    def test_model_contract(self):
        p=v2.payload("REVIEW",PROPOSAL)
        self.assertEqual(p["model"],"meta/muse-ember-1.1:free")
        self.assertEqual(p["provider"]["data_collection"],"deny")
        self.assertEqual(p["provider"]["max_price"],{"prompt":0,"completion":0})
        self.assertFalse(p["provider"]["allow_fallbacks"])
        t,calls=v2.Tests().transport()
        self.assertEqual(v2.do_work("REVIEW",PROPOSAL,"FAKE",t),("OK",PROPOSAL))
        self.assertEqual(calls,["key","chat","key"])

if __name__=="__main__":
    if sys.argv[1:]==["test"]:unittest.main(argv=[sys.argv[0]])
    else:
        try:main(sys.argv[1])
        except Exception:
            print("COOP_DENIED_OR_FAILED")
            sys.exit(1)
