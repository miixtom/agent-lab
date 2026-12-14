"""V2 bounded recovery after preserved V1 failure. No automatic replay.
The owner-approved exact revision gate, zero-cost policy and account preflight remain mandatory.
Only two fresh synthetic model attempts, one per role. V1 and legacy receipts are immutable inputs.
"""
import io
import json
import os
import re
import sys
import time
import unittest
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path
import lab
import github_pilot as v1
from integrated_pilot import (payload as base_payload, canonical, key_check, parse_response,
                              encoded, oracle, IDS, FIELDS, KEY_URL, CHAT_URL, NoRedirect)
from batch_validation import validate, compare, pairs, nonfinite

MODELS=("google/gemma-4-31b-it:free","meta/muse-ember-1.1:free")
PROVIDERS=(("google-ai-studio",),("meta","google-vertex"))
INCIDENT_SHA="fef113439c0176513a2b47a73b03c16a82e7c53b"
INCIDENT=("7683230207","49183097067",INCIDENT_SHA)
V1_CLAIM="PAIR_CLAIM V1 WORK "+" ".join(INCIDENT)
V1_RESULT="PAIR_RESULT V1 WORK "+" ".join(INCIDENT)+" HALT HTTP_OTHER"
V1_IDS={V1_CLAIM:7683233607,V1_RESULT:7683239279}
CLAIM=re.compile("PAIR_CLAIM V2 "+v1.PAT)
RESULT=re.compile("PAIR_RESULT V2 "+v1.PAT+r" (OK|HALT) (.+)")
HTTP_CODES={400,401,402,403,404,408,409,413,415,422,429}
ROUTE_CODES={"Filter by Max Price":"ROUTE_PRICE","Filter by Allowed Providers":"ROUTE_PROVIDER",
             "Filter by Data Collection":"ROUTE_PRIVACY","Filter by Data Policy":"ROUTE_PRIVACY"}
BASE_CODES=set(v1.REASONS)|{"KEY","HTTP_5XX","TIMEOUT","NETWORK","INVALID_JSON","ROUTE_PRICE",
                          "ROUTE_PROVIDER","ROUTE_PRIVACY"}|{"HTTP_"+str(x) for x in HTTP_CODES}
REASONS=frozenset(stage+"_"+code for stage in ("PRECHECK","INFERENCE","POSTCHECK") for code in BASE_CODES)
require=v1.require

def payload(role,proposal=None):
    require(role in v1.ROLES,"ROLE")
    p=base_payload(role,proposal)
    i=int(role=="REVIEW")
    p["model"]=MODELS[i]
    p["provider"]["only"]=list(PROVIDERS[i])
    p["response_format"]={"type":"json_object"}
    return p

def http_reason(exc):
    # Error bodies never leave memory. Only documented exact routing-step labels are emitted.
    if exc.code==404:
        try:
            raw=exc.read(16385)
            if len(raw)<=16384:
                obj=json.loads(raw,object_pairs_hook=pairs,parse_constant=nonfinite)
                step=obj["error"]["metadata"]["failed_routing_step"]
                if type(step) is str and step in ROUTE_CODES:
                    return ROUTE_CODES[step]
        except (OSError,ValueError,TypeError,KeyError,AttributeError):pass
    if type(exc.code) is int and exc.code in HTTP_CODES:return "HTTP_"+str(exc.code)
    if type(exc.code) is int and 500<=exc.code<=599:return "HTTP_5XX"
    return "HTTP_OTHER"

def provider(key):
    require(type(key) is str and bool(key),"KEY")
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}))
    def transport(kind,role=None,proposal=None):
        require(kind in ("key","chat"),"RESPONSE")
        body=payload(role,proposal) if kind=="chat" else None
        req=urllib.request.Request(CHAT_URL if kind=="chat" else KEY_URL,
            data=canonical(body).encode() if body is not None else None,
            headers={"Authorization":"Bearer "+key,"Accept":"application/json","Content-Type":"application/json"})
        try:
            with opener.open(req,timeout=60) as r:raw=r.read(1_000_001)
            require(len(raw)<=1_000_000,"SIZE")
            return json.loads(raw,object_pairs_hook=pairs,parse_constant=nonfinite)
        except urllib.error.HTTPError as e:raise lab.Denied(http_reason(e)) from None
        except TimeoutError:raise lab.Denied("TIMEOUT") from None
        except urllib.error.URLError as e:
            raise lab.Denied("TIMEOUT" if isinstance(e.reason,TimeoutError) else "NETWORK") from None
        except OSError:raise lab.Denied("NETWORK") from None
        except ValueError:raise lab.Denied("INVALID_JSON") from None
    return transport

def do_work(role,proposal,key,transport_factory=provider):
    stage="PRECHECK"
    if not key:return "HALT","PRECHECK_NO_KEY"
    try:
        require(role in v1.ROLES,"RESPONSE")
        t=transport_factory(key)
        key_check(t("key"),needed=2 if role=="WORK" else 1)
        stage="INFERENCE"
        raw=t("chat",role,None if role=="WORK" else proposal)
        value=parse_response(raw,MODELS[role=="REVIEW"])
        stage="POSTCHECK"
        key_check(t("key"))
        return "OK",value
    except Exception as e:
        # Exact allowlist only; unknown messages, raw data and keys cannot escape.
        code=str(e) if str(e) in BASE_CODES else "UNKNOWN_FAILURE"
        return "HALT",stage+"_"+code

def role_for(e,env):
    # Reuse original full actor/repository/issue/approval gate, never accept V1 commands.
    m=re.fullmatch(r"/lab RECOVER-(CHECK|WORK|REVIEW)",e.get("comment",{}).get("body",""))
    require(m is not None,"COMMAND")
    copy={**e,"comment":{**e["comment"],"body":"/lab PAIR-"+m.group(1)}}
    return v1.role_for(copy,env)

def ledger(rows):
    old_rows=[x for x in rows if not (x.get("body") or "").startswith(("PAIR_CLAIM V2","PAIR_RESULT V2"))]
    c,r=v1.ledger(old_rows)
    require(c=={"WORK":INCIDENT} and set(r)=={"WORK"} and
            r["WORK"]["state"]=="HALT" and r["WORK"]["value"]=="HTTP_OTHER","V1_INCIDENT_CHANGED")
    for body,ident in V1_IDS.items():
        matches=[x for x in old_rows if v1.trusted(x) and x.get("body")==body and x.get("id")==ident]
        require(len(matches)==1,"V1_RECEIPT_ID")
    claims,results={},{}
    events={str(e) for e in v1.OLD_EVENTS.values()}|{INCIDENT[0]}
    runs=set(v1.OLD_RUNS)|{INCIDENT[1]}
    for row in rows:
        if not v1.trusted(row):continue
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
            elif body.startswith(("PAIR_CLAIM V2","PAIR_RESULT V2")):
                raise lab.Denied("V2_LEDGER_INVALID")
    return claims,results

def claim_plan(rows,role,event,run,rev,now):
    c,r=ledger(rows)
    require(role in v1.ROLES and role not in c and set(c)==set(r),"UNRESOLVED_OR_REPEAT")
    require(all(v["state"]=="OK" for v in r.values()),"HALTED")
    require(event not in {str(e) for e in v1.OLD_EVENTS.values()}|{INCIDENT[0]}|{x[0] for x in c.values()}
            and run not in set(v1.OLD_RUNS)|{INCIDENT[1]}|{x[1] for x in c.values()},"REPLAY")
    require(all(x[2]==rev for x in c.values()),"REVISION_CHANGED")
    if role=="WORK":
        require(not c,"ORDER")
        return "-"
    require(set(c)=={"WORK"},"WORK_REQUIRED")
    try:
        stamp=datetime.fromisoformat(r["WORK"]["stamp"].replace("Z","+00:00"))
        require(stamp.tzinfo is not None and now-stamp.timestamp()>=15,"PACE")
    except (ValueError,TypeError,AttributeError,KeyError):raise lab.Denied("TIMESTAMP") from None
    return r["WORK"]["value"]

def main(mode):
    env=os.environ
    e=lab.strict_json(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    role,event,run,rev=role_for(e,env)
    if mode=="check":
        require(role=="CHECK" and not env.get("GH_TOKEN"),"ISOLATION")
        key_check(provider(env.get("OPENROUTER_API_KEY"))("key"),needed=2)
        print("RECOVER_KEY_ZERO_POLICY_OK")
        return
    require(role in v1.ROLES,"ROLE")
    if mode=="claim":
        token=env["GH_TOKEN"]
        proposal=claim_plan(lab.read_ledger(token),role,event,run,rev,time.time())
        lab.post(f"PAIR_CLAIM V2 {role} {event} {run} {rev}",token)
        c,r=ledger(lab.read_ledger(token))
        require(c.get(role)==(event,run,rev) and set(c)-set(r)=={role},"CLAIM_READBACK")
        v1.output("role",role);v1.output("proposal",proposal)
    elif mode=="work":
        require(not env.get("GH_TOKEN") and env.get("LAB_ROLE")==role,"ISOLATION")
        proposal=env.get("LAB_PROPOSAL","")
        require((role=="WORK" and proposal=="-") or
                (role=="REVIEW" and encoded(validate(proposal,IDS))==proposal),"PROPOSAL")
        state,value=do_work(role,proposal,env.get("OPENROUTER_API_KEY"))
        v1.output("state",state);v1.output("value",value)
    elif mode=="publish":
        require(not env.get("OPENROUTER_API_KEY") and env.get("LAB_ROLE")==role,"ISOLATION")
        token=env["GH_TOKEN"];c,r=ledger(lab.read_ledger(token))
        require(c.get(role)==(event,run,rev) and set(c)-set(r)=={role},"CLAIM_BINDING")
        state,value=env.get("LAB_RESULT_STATE"),env.get("LAB_RESULT_VALUE")
        require((state=="OK" and encoded(validate(value,IDS))==value) or
                (state=="HALT" and value in REASONS),"RESULT_SCHEMA")
        lab.post(f"PAIR_RESULT V2 {role} {event} {run} {rev} {state} {value}",token)
        c,r=ledger(lab.read_ledger(token))
        require(r.get(role,{}).get("value")==value and r[role]["state"]==state,"RESULT_READBACK")
        if role=="REVIEW" and state=="OK":
            summary=compare(validate(r["WORK"]["value"],IDS),validate(value,IDS),oracle())
            print("RECOVER_VERIFIED",sum(v=="VERIFIED" for _,v in summary),"OF",len(IDS))
    else:raise lab.Denied("MODE")

def fixture():
    return v1.fixture()+[{**v1.bot(body),"id":ident} for body,ident in V1_IDS.items()]

class Tests(unittest.TestCase):
    rev="b"*40
    now=datetime.fromisoformat("2026-12-14T00:02:00+00:00").timestamp()
    def claim(self,rows,role="WORK",event="9001",run="9002",rev=None):
        return claim_plan(rows,role,event,run,rev or self.rev,self.now)
    def worker(self,state="OK",value=None):
        return fixture()+[v1.bot(f"PAIR_CLAIM V2 WORK 9001 9002 {self.rev}"),
          v1.bot(f"PAIR_RESULT V2 WORK 9001 9002 {self.rev} {state} "+(value or encoded(oracle())))]
    def test_exact_old_incident(self):
        self.assertEqual(self.claim(fixture()),"-")
        for rows in (fixture()[:-1],fixture()[:-1]+[{**fixture()[-1],"id":1}],
                     fixture()[:-1]+[{**fixture()[-1],"body":V1_RESULT.replace("HTTP_OTHER","HTTP_429")}]):
            with self.assertRaises(lab.Denied):self.claim(rows)
    def test_handoff(self):
        self.assertEqual(self.claim(self.worker(),"REVIEW","9003","9004"),encoded(oracle()))
        with self.assertRaises(lab.Denied):self.claim(self.worker(),"REVIEW","9003","9004",rev="c"*40)
    def test_no_replay(self):
        for rows,role,event,run in ((self.worker(),"WORK","9003","9004"),
            (self.worker()[:-1],"REVIEW","9003","9004"),
            (self.worker("HALT","INFERENCE_HTTP_404"),"REVIEW","9003","9004"),
            (fixture(),"WORK",INCIDENT[0],"9004"),
            (fixture(),"WORK","9003",INCIDENT[1]),
            (self.worker(),"REVIEW","9001","9004")):
            with self.assertRaises(lab.Denied):self.claim(rows,role,event,run)
    def test_payload(self):
        for role,model in zip(v1.ROLES,MODELS):
            p=payload(role,None if role=="WORK" else encoded(oracle()))
            self.assertEqual(p["model"],model)
            self.assertEqual(p["provider"]["data_collection"],"deny")
            self.assertEqual(p["provider"]["max_price"],{"prompt":0,"completion":0})
            self.assertIs(p["provider"]["allow_fallbacks"],False)
            self.assertEqual(p["provider"]["only"],list(PROVIDERS[role=="REVIEW"]))
            self.assertNotIn("tools",p)
    def test_http_codes_and_safe_route(self):
        for code in (400,404,408,422,429,503):
            e=urllib.error.HTTPError("https://example.invalid",code,"SECRET",{},io.BytesIO(b"SECRET"))
            self.assertEqual(http_reason(e),"HTTP_5XX" if code==503 else "HTTP_"+str(code))
        for step,reason in list(ROUTE_CODES.items())+[("SECRET","HTTP_404")]:
            raw=json.dumps({"error":{"metadata":{"failed_routing_step":step},"message":"SECRET"}}).encode()
            self.assertEqual(http_reason(urllib.error.HTTPError("",404,"SECRET",{},io.BytesIO(raw))),reason)
    def transport(self,fail=None):
        calls=[]
        def factory(key):
            def t(kind,role=None,proposal=None):
                calls.append(kind)
                if len(calls)==fail:raise lab.Denied("HTTP_404")
                if kind=="key":return {"data":{"is_free_tier":True,"is_management_key":False,
                    "is_provisioning_key":False,**dict.fromkeys(FIELDS,0),
                    "free_model_daily_requests":{"limit":50,"used":3,"remaining":47}}}
                return {"model":MODELS[role=="REVIEW"],"usage":{"cost":0},
                        "choices":[{"finish_reason":"stop","message":{"role":"assistant","content":encoded(oracle())}}]}
            return t
        return factory,calls
    def test_exact_error_phase(self):
        for i,stage in enumerate(("PRECHECK","INFERENCE","POSTCHECK"),1):
            t,calls=self.transport(i)
            self.assertEqual(do_work("WORK","-","FAKE",t),("HALT",stage+"_HTTP_404"))
            self.assertEqual(len(calls),i)
    def test_mock_success_pair(self):
        for role in v1.ROLES:
            t,calls=self.transport()
            self.assertEqual(do_work(role,"-" if role=="WORK" else encoded(oracle()),"FAKE",t),("OK",encoded(oracle())))
            self.assertEqual(calls,["key","chat","key"])
    def test_gate(self):
        u={"id":lab.OWNER_ID,"type":"User"}
        e={"action":"created","repository":{"id":lab.REPO_ID,"private":False,"owner":u},
           "issue":{"number":1,"title":lab.TITLE,"state":"open","user":u},
           "comment":{"id":9001,"body":"/lab RECOVER-WORK","user":u,"author_association":"OWNER"},"sender":u}
        env={"GITHUB_REPOSITORY":"miixtom/agent-lab","GITHUB_EVENT_NAME":"issue_comment","GITHUB_RUN_ATTEMPT":"1",
             "LAB_LIVE":"1","LAB_STOP":"0","GITHUB_SHA":self.rev,"LAB_PAIR_APPROVED_SHA":self.rev,"GITHUB_RUN_ID":"9002"}
        self.assertEqual(role_for(e,env),("WORK","9001","9002",self.rev))
        with self.assertRaises(lab.Denied):role_for(e,env|{"LAB_PAIR_APPROVED_SHA":INCIDENT_SHA})
        with self.assertRaises(lab.Denied):role_for({**e,"comment":{**e["comment"],"body":"/lab PAIR-WORK"}},env)

if __name__=="__main__":
    if sys.argv[1:]==["test"]:unittest.main(argv=[sys.argv[0]])
    else:
        try:main(sys.argv[1])
        except Exception:
            print("RECOVER_DENIED_OR_FAILED")
            sys.exit(1)
