"""One-shot GitHub-backed pilot candidate; template is NOT an active workflow.
The separately approved deployment revision and account reconciliation must be
confirmed by the owner in repository settings. No live CLI from the test path.
"""
import json
import os
import re
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
import lab
from integrated_pilot import provider, key_check, parse_response, encoded, oracle, IDS
from batch_validation import validate, compare
from durable_host import MODELS

ROLES=("WORK","REVIEW")
OLD_SHA="488dcc5dc31b2643d757ec8f84f4631d7a5d2290"
OLD_EVENTS={"LAB-0001":7681587553,"LAB-DRY1":7681741638,"LAB-0002":7682147485,"LAB-0003":7682155300}
OLD_STATES={"LAB-0001":("MOCK_OK",None),"LAB-DRY1":("DRY_OK",7681741638),
            "LAB-0002":("MODEL_MATCH",7682147485),"LAB-0003":("MODEL_UNAVAILABLE",7682155300)}
OLD_RUNS={"49172068220","49173126001","49175870112","49175925143"}
OLD_RECEIPTS=tuple(
    f"LAB_RESULT {task} {state}\nEvent: {ev}\nRun: {run}\nRevision: {OLD_SHA}"
    for task,state,ev,run in (
        ("LAB-0002","MODEL_MATCH",7682147485,49175870112),
        ("LAB-0003","MODEL_UNAVAILABLE",7682155300,49175925143)))
PAT=r"(WORK|REVIEW) ([1-9][0-9]*) ([1-9][0-9]*) ([0-9a-f]{40})"
CLAIM=re.compile("PAIR_CLAIM V1 "+PAT)
RESULT=re.compile("PAIR_RESULT V1 "+PAT+r" (OK|HALT) (.+)")
REASONS=frozenset(("NO_KEY","KEY_OR_COST","COST_UNKNOWN_OR_NONZERO","WRONG_MODEL","RESPONSE",
                   "HTTP_401","HTTP_402","HTTP_403","HTTP_429","HTTP_OTHER","TRANSPORT_OR_JSON",
                   "REDIRECT","SIZE","QUOTA_UNKNOWN","QUOTA_LIMIT","QUOTA_POLICY","UNKNOWN_FAILURE"))

def require(ok,code):
    lab.check(ok,code)

def trusted(c):
    return c.get("user",{}).get("id")==lab.BOT_ID and c.get("user",{}).get("type")=="Bot"

def ledger(rows):
    c,r=lab.ledger(rows)
    require(c==OLD_EVENTS and r==OLD_STATES,"OLD_LEDGER_CHANGED")
    bodies={x.get("body") for x in rows if trusted(x)}
    require(all(x in bodies for x in OLD_RECEIPTS),"INCIDENT_BINDING")
    claims,results={},{}
    events={str(e) for e in OLD_EVENTS.values()}
    runs=set(OLD_RUNS)
    for row in rows:
        if not trusted(row):continue
        body=row.get("body") or ""
        m=CLAIM.fullmatch(body)
        if m:
            role,event,run,rev=m.groups()
            require(role not in claims and event not in events and run not in runs,"REPLAY")
            require(role=="WORK" or results.get("WORK",{}).get("state")=="OK","ORDER")
            claims[role]=(event,run,rev);events.add(event);runs.add(run)
        else:
            m=RESULT.fullmatch(body)
            if m:
                role,event,run,rev,state,value=m.groups()
                require(claims.get(role)==(event,run,rev) and role not in results,"RESULT_BINDING")
                require((state=="OK" and encoded(validate(value,IDS))==value) or
                        (state=="HALT" and value in REASONS),"RESULT_SCHEMA")
                results[role]={"state":state,"value":value,"stamp":row.get("created_at")}
            elif body.startswith(("PAIR_CLAIM","PAIR_RESULT")):
                raise lab.Denied("PAIR_LEDGER_INVALID")
    return claims,results

def role_for(e,env):
    require(env.get("GITHUB_REPOSITORY")=="miixtom/agent-lab" and
            env.get("GITHUB_EVENT_NAME")=="issue_comment" and env.get("GITHUB_RUN_ATTEMPT")=="1"
            and env.get("LAB_LIVE")=="1" and env.get("LAB_STOP")!="1","DISABLED")
    rev=env.get("GITHUB_SHA","")
    require(re.fullmatch(r"[a-f0-9]{40}",rev) and env.get("LAB_PAIR_APPROVED_SHA")==rev,"REVISION_APPROVAL")
    require(e.get("action")=="created","EVENT")
    r,i,c,s=(e[k] for k in ("repository","issue","comment","sender"))
    require(r["id"]==lab.REPO_ID and r["private"] is False and r["owner"]["id"]==lab.OWNER_ID,"REPO")
    require(i["number"]==1 and i["title"]==lab.TITLE and i["state"]=="open"
            and i["user"]["id"]==lab.OWNER_ID and not i.get("pull_request"),"ISSUE")
    require(c["user"]["id"]==s["id"]==lab.OWNER_ID and c["user"]["type"]==s["type"]=="User"
            and c["author_association"]=="OWNER","ACTOR")
    m=re.fullmatch(r"/lab PAIR-(WORK|REVIEW|CHECK)",c.get("body",""))
    require(m is not None and type(c["id"]) is int and c["id"]>0,"COMMAND")
    run=env.get("GITHUB_RUN_ID","")
    require(re.fullmatch(r"[1-9][0-9]*",run),"RUN")
    return m.group(1),str(c["id"]),run,rev

def claim_plan(rows,role,event,run,rev,now):
    c,r=ledger(rows)
    require(role in ROLES and role not in c and set(c)==set(r),"UNRESOLVED_OR_REPEAT")
    require(all(v["state"]=="OK" for v in r.values()),"HALTED")
    require(event not in {str(e) for e in OLD_EVENTS.values()}|{x[0] for x in c.values()}
            and run not in OLD_RUNS|{x[1] for x in c.values()},"REPLAY")
    require(all(x[2]==rev for x in c.values()),"REVISION_CHANGED")
    if role=="WORK":
        require(not c,"ORDER")
        return "-"
    require(set(c)=={"WORK"},"WORK_REQUIRED")
    try:
        stamp=datetime.fromisoformat(r["WORK"]["stamp"].replace("Z","+00:00"))
        require(stamp.tzinfo is not None and now-stamp.timestamp()>=15,"PACE")
    except (ValueError,TypeError,AttributeError,KeyError):
        raise lab.Denied("TIMESTAMP") from None
    return r["WORK"]["value"]

def output(name,value):
    require(name in ("role","proposal","state","value") and isinstance(value,str)
            and "\n" not in value and "\r" not in value and len(value)<=1024,"OUTPUT")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:f.write(name+"="+value+"\n")

def do_work(role,proposal,key,transport_factory=provider):
    if not key:return "HALT","NO_KEY"
    try:
        transport=transport_factory(key)
        key_check(transport("key"),needed=2 if role=="WORK" else 1)
        response=transport("chat",role,None if role=="WORK" else proposal)
        value=parse_response(response,MODELS[role=="REVIEW"])
        key_check(transport("key"))
        return "OK",value
    except Exception as e:
        # Fixed allowlist only; never output raw response or exception details.
        return "HALT",str(e) if str(e) in REASONS else "UNKNOWN_FAILURE"

def check_only(key,transport_factory=provider):
    # No inference, no claim, no raw account metadata in logs.
    require(bool(key),"NO_KEY")
    key_check(transport_factory(key)("key"),needed=2)
    return True

def main(mode):
    env=os.environ
    e=lab.strict_json(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    role,event,run,rev=role_for(e,env)
    if mode=="check":
        require(role=="CHECK" and not env.get("GH_TOKEN"),"ISOLATION")
        check_only(env.get("OPENROUTER_API_KEY"))
        print("PAIR_KEY_ZERO_POLICY_OK")
        return
    require(role in ROLES,"ROLE")
    if mode=="claim":
        token=env["GH_TOKEN"]
        proposal=claim_plan(lab.read_ledger(token),role,event,run,rev,time.time())
        lab.post(f"PAIR_CLAIM V1 {role} {event} {run} {rev}",token)
        # Read back the durable claim before permitting any model request.
        c,r=ledger(lab.read_ledger(token))
        require(c.get(role)==(event,run,rev) and set(c)-set(r)=={role},"CLAIM_READBACK")
        output("role",role);output("proposal",proposal)
    elif mode=="work":
        require(not env.get("GH_TOKEN") and env.get("LAB_ROLE")==role,"ISOLATION")
        proposal=env.get("LAB_PROPOSAL","")
        require((role=="WORK" and proposal=="-") or
                (role=="REVIEW" and encoded(validate(proposal,IDS))==proposal),"PROPOSAL")
        state,value=do_work(role,proposal,env.get("OPENROUTER_API_KEY"))
        output("state",state);output("value",value)
    elif mode=="publish":
        require(not env.get("OPENROUTER_API_KEY") and env.get("LAB_ROLE")==role,"ISOLATION")
        token=env["GH_TOKEN"];c,r=ledger(lab.read_ledger(token))
        require(c.get(role)==(event,run,rev) and set(c)-set(r)=={role},"CLAIM_BINDING")
        state,value=env.get("LAB_RESULT_STATE"),env.get("LAB_RESULT_VALUE")
        require((state=="OK" and encoded(validate(value,IDS))==value) or
                (state=="HALT" and value in REASONS),"RESULT_SCHEMA")
        lab.post(f"PAIR_RESULT V1 {role} {event} {run} {rev} {state} {value}",token)
        c,r=ledger(lab.read_ledger(token))
        require(r.get(role,{}).get("value")==value and r[role]["state"]==state,"RESULT_READBACK")
        if role=="REVIEW" and state=="OK":
            summary=compare(validate(r["WORK"]["value"],IDS),validate(value,IDS),oracle())
            print("PAIR_VERIFIED",sum(v=="VERIFIED" for _,v in summary),"OF",len(IDS))
    else:raise lab.Denied("MODE")

def bot(body):
    return {"user":{"id":lab.BOT_ID,"type":"Bot"},"body":body,"created_at":"2026-12-14T00:00:00Z"}

def fixture():
    rows=[bot("LAB_CLAIM LAB-0001 7681587553"),
          bot("LAB_RESULT LAB-0001 MOCK_OK\nRun: 49172068220\nRevision: "+"a"*40),
          bot("LAB_CLAIM LAB-DRY1 7681741638"),
          bot("LAB_RESULT LAB-DRY1 DRY_OK\nEvent: 7681741638\nRun: 49173126001\nRevision: "+"a"*40),
          bot("LAB_CLAIM LAB-0002 7682147485"),bot(OLD_RECEIPTS[0]),
          bot("LAB_CLAIM LAB-0003 7682155300"),bot(OLD_RECEIPTS[1])]
    return rows

class Tests(unittest.TestCase):
    rev="a"*40
    now=datetime.fromisoformat("2026-12-14T00:01:00+00:00").timestamp()
    def claim(self,rows,role="WORK",event="9001",run="9002",rev=None,now=None):
        return claim_plan(rows,role,event,run,rev or self.rev,self.now if now is None else now)
    def worker(self,state="OK",value=None):
        return fixture()+[bot(f"PAIR_CLAIM V1 WORK 9001 9002 {self.rev}"),
          bot(f"PAIR_RESULT V1 WORK 9001 9002 {self.rev} {state} "+(value or encoded(oracle())))]
    def test_old_incident_preserved(self):
        self.assertEqual(self.claim(fixture()),"-")
        with self.assertRaises(lab.Denied):self.claim(fixture()[:-1])
        with self.assertRaises(lab.Denied):self.claim(fixture()[:-1]+[bot(OLD_RECEIPTS[1].replace(OLD_SHA,"b"*40))])
    def test_review_from_durable_result(self):
        self.assertEqual(self.claim(self.worker(),"REVIEW","9003","9004"),encoded(oracle()))
        with self.assertRaises(lab.Denied):self.claim(self.worker(),"REVIEW","9003","9004",rev="b"*40)
        with self.assertRaises(lab.Denied):self.claim(self.worker(),"REVIEW","9003","9004",now=self.now-55)
    def test_unresolved_or_halt(self):
        for rows in (self.worker()[:-1],self.worker("HALT","HTTP_429"),fixture()):
            with self.assertRaises(lab.Denied):self.claim(rows,"REVIEW","9003","9004")
    def test_repeat_and_reused_event(self):
        with self.assertRaises(lab.Denied):self.claim(self.worker())
        with self.assertRaises(lab.Denied):self.claim(self.worker(),"REVIEW","9001","9004")
        with self.assertRaises(lab.Denied):self.claim(self.worker(),"REVIEW","9003","9002")
    def test_spoof(self):
        rows=self.worker()[:-1]+[{"user":{"id":999,"type":"User"},"body":self.worker()[-1]["body"]}]
        with self.assertRaises(lab.Denied):self.claim(rows,"REVIEW","9003","9004")
    def test_bad_result_binding(self):
        for body in (self.worker()[-1]["body"].replace("9002","9009"),"PAIR_RESULT V1 junk"):
            with self.assertRaises(lab.Denied):self.claim(self.worker()[:-1]+[bot(body)],"REVIEW","9003","9004")
    def test_no_key(self):
        self.assertEqual(do_work("WORK","-",None),("HALT","NO_KEY"))
    def test_safe_error(self):
        def factory(key):
            def transport(*args):raise ValueError("fake-secret")
            return transport
        self.assertEqual(do_work("WORK","-","FAKE",factory),("HALT","UNKNOWN_FAILURE"))
    def test_mock_pair_work_and_review(self):
        calls=[]
        def factory(key):
            def transport(kind,role=None,proposal=None):
                calls.append((kind,role,proposal))
                if kind=="key":
                    from integrated_pilot import FIELDS
                    return {"data":{"is_free_tier":True,"is_management_key":False,
                                    "is_provisioning_key":False,**dict.fromkeys(FIELDS,0),"free_model_daily_requests":{"limit":50,"used":2,"remaining":48}}}
                return {"model":MODELS[role=="REVIEW"],"usage":{"cost":0},
                        "choices":[{"finish_reason":"stop","message":{"role":"assistant",
                                     "content":encoded(oracle())}}]}
            return transport
        self.assertEqual(do_work("WORK","-","FAKE",factory),("OK",encoded(oracle())))
        self.assertEqual(do_work("REVIEW",encoded(oracle()),"FAKE",factory),("OK",encoded(oracle())))
        self.assertEqual(calls[4],("chat","REVIEW",encoded(oracle())))
    def test_quota_prevents_inference(self):
        calls=[]
        from integrated_pilot import FIELDS
        def factory(key):
            def transport(kind,*a):
                calls.append(kind)
                return {"data":{"is_free_tier":True,"is_management_key":False,
                               "is_provisioning_key":False,**dict.fromkeys(FIELDS,0),
                               "free_model_daily_requests":{"limit":50,"used":49,"remaining":1}}}
            return transport
        self.assertEqual(do_work("WORK","-","FAKE",factory),("HALT","QUOTA_LIMIT"))
        self.assertEqual(calls,["key"])
    def test_readonly_diagnostic(self):
        calls=[]
        from integrated_pilot import FIELDS
        def factory(key):
            def transport(kind,*a):
                calls.append(kind)
                return {"data":{"is_free_tier":True,"is_management_key":False,
                               "is_provisioning_key":False,**dict.fromkeys(FIELDS,0),"free_model_daily_requests":{"limit":50,"used":2,"remaining":48}}}
            return transport
        self.assertTrue(check_only("FAKE",factory))
        self.assertEqual(calls,["key"])
        with self.assertRaises(lab.Denied):check_only(None,factory)
    def test_authorization(self):
        u={"id":lab.OWNER_ID,"type":"User"}
        e={"action":"created","repository":{"id":lab.REPO_ID,"private":False,"owner":u},
           "issue":{"number":1,"title":lab.TITLE,"state":"open","user":u},
           "comment":{"id":9001,"body":"/lab PAIR-WORK","user":u,"author_association":"OWNER"},"sender":u}
        env={"GITHUB_REPOSITORY":"miixtom/agent-lab","GITHUB_EVENT_NAME":"issue_comment","GITHUB_RUN_ATTEMPT":"1",
             "LAB_LIVE":"1","LAB_STOP":"0","GITHUB_SHA":self.rev,"LAB_PAIR_APPROVED_SHA":self.rev,"GITHUB_RUN_ID":"9002"}
        self.assertEqual(role_for(e,env),("WORK","9001","9002",self.rev))
        for key,value in (("LAB_PAIR_APPROVED_SHA","b"*40),("LAB_STOP","1"),("LAB_LIVE","0"),("GITHUB_RUN_ATTEMPT","2")):
            with self.assertRaises(lab.Denied):role_for(e,env|{key:value})

if __name__=="__main__":
    if sys.argv[1:]==["test"]:
        unittest.main(argv=[sys.argv[0]])
    else:
        try:main(sys.argv[1])
        except Exception:
            print("PAIR_DENIED_OR_FAILED")
            sys.exit(1)
