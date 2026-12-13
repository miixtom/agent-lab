"""Synthetic-only pilot. No agent tools, shell delegation or private inputs."""
import json, os, re, sys, urllib.request
from pathlib import Path

REPO_ID=1495468326
OWNER_ID=81391189
BOT_ID=41898282
TITLE='Lab control - synthetic-only pilot'
LEDGER='https://api.github.com/repos/miixtom/agent-lab/issues/1/comments'
API='https://openrouter.ai/api/v1/chat/completions'
MODELS=('meta/muse-ember-1.1:free','nvidia/nemotron-3-ultra-550b-a55b:free')
DRY='LAB-DRY1'
TASKS={
 'LAB-0002':(MODELS[0],False), 'LAB-0003':(MODELS[0],True),
 'LAB-0004':(MODELS[1],False), 'LAB-0005':(MODELS[1],True),
}
COMMAND=re.compile(r'/lab (LAB-DRY1|LAB-000[2-5])')
IDPAT=r'(LAB-DRY1|LAB-000[1-5])'
CLAIM=re.compile(r'LAB_CLAIM '+IDPAT+r' ([1-9][0-9]*)')
RESULT=re.compile(r'LAB_RESULT '+IDPAT+r' ([A-Z_]+)\nEvent: ([1-9][0-9]*)\nRun: ([1-9][0-9]*)\nRevision: ([0-9a-f]{40})')
OLD_RESULT=re.compile(r'LAB_RESULT LAB-0001 MOCK_OK\nRun: [1-9][0-9]*\nRevision: [0-9a-f]{40}')
STATES=frozenset(('DRY_OK','MODEL_MATCH','MODEL_MISMATCH','MODEL_INVALID','MODEL_UNAVAILABLE','MODEL_COST_ALERT','MODEL_COST_UNKNOWN','NO_KEY'))
HALT=frozenset(('MODEL_UNAVAILABLE','MODEL_COST_ALERT','MODEL_COST_UNKNOWN','NO_KEY','MODEL_INVALID'))
class Denied(Exception): pass
def check(ok,code='DENIED'):
    if not ok: raise Denied(code)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): raise Denied('REDIRECT')

def strict_json(raw):
    def pairs(items):
        result={}
        for k,v in items:
            check(k not in result,'DUPLICATE_JSON_KEY')
            result[k]=v
        return result
    def constant(_): raise Denied('NONFINITE_JSON')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)

def admit(e, *, event_name, attempt, stopped, live):
    check(not stopped and attempt=='1' and event_name=='issue_comment' and e.get('action')=='created')
    r,i,c,s=(e[k] for k in ('repository','issue','comment','sender'))
    check(r['id']==REPO_ID and r['private'] is False and r['owner']['id']==OWNER_ID)
    check(i['number']==1 and i['title']==TITLE and i['state']=='open' and i['user']['id']==OWNER_ID and not i.get('pull_request'))
    check(s['id']==c['user']['id']==OWNER_ID and s['type']==c['user']['type']=='User' and c['author_association']=='OWNER')
    check(type(c['id']) is int and c['id']>0 and isinstance(c['body'],str) and len(c['body'])<=40)
    m=COMMAND.fullmatch(c['body'])
    check(m is not None,'COMMAND_DENIED')
    task=m.group(1)
    check(task==DRY or live,'LIVE_DISABLED')
    return task,c['id']

def ledger(rows):
    check(isinstance(rows,list),'LEDGER_INVALID')
    claims,results={},{}
    for c in rows:
        u=c.get('user') or {}
        if u.get('id')!=BOT_ID or u.get('type')!='Bot': continue
        body=c.get('body') or ''
        m=CLAIM.fullmatch(body)
        if m:
            task,ev=m.groups()
            check(task not in claims,'DUPLICATE_CLAIM')
            claims[task]=int(ev)
        elif OLD_RESULT.fullmatch(body):
            check('LAB-0001' not in results,'DUPLICATE_RESULT')
            results['LAB-0001']=('MOCK_OK',None)
        else:
            m=RESULT.fullmatch(body)
            if m:
                task,state,ev,_,_=m.groups()
                check(task!= 'LAB-0001' and task not in results and state in STATES,'LEDGER_INVALID')
                check((task==DRY)==(state=='DRY_OK'),'LEDGER_INVALID')
                results[task]=(state,int(ev))
            elif body.startswith(('LAB_CLAIM','LAB_RESULT')):
                raise Denied('LEDGER_INVALID')
    for task,(_,ev) in results.items():
        check(task in claims and (ev==claims[task] or (task=='LAB-0001' and ev is None)),'LEDGER_INVALID')
    return claims,results

def authorize_claim(task,rows):
    c,r=ledger(rows)
    check(task not in c and set(c)==set(r),'UNRESOLVED_OR_REPEAT')
    check(r.get('LAB-0001')==('MOCK_OK',None),'SMOKE_REQUIRED')
    check(not any(state in HALT for state,_ in r.values()),'HALTED')
    if task!=DRY: check(r.get(DRY,('',None))[0]=='DRY_OK','DRY_REQUIRED')

def http(url,token,body=None):
    check(url==API or url==LEDGER or url in [f'{LEDGER}?per_page=100&page={n}' for n in range(1,4)],'URL_DENIED')
    check(isinstance(token,str) and bool(token),'NO_KEY')
    headers={'Authorization':'Bearer '+token,'Accept':'application/json','User-Agent':'synthetic-agent-lab'}
    if url!=API: headers['X-GitHub-Api-Version']='2022-11-28'
    data=None
    if body is not None:
        headers['Content-Type']='application/json'
        data=json.dumps(body,separators=(',',':')).encode()
    req=urllib.request.Request(url,data=data,headers=headers)
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}))
    with opener.open(req,timeout=60) as resp:
        raw=resp.read(1_000_001)
    check(len(raw)<=1_000_000,'RESPONSE_LIMIT')
    return strict_json(raw)

def read_ledger(token):
    rows=[]
    for page in range(1,4):
        items=http(f'{LEDGER}?per_page=100&page={page}',token)
        check(isinstance(items,list),'LEDGER_INVALID')
        rows.extend(items)
        if len(items)<100: return rows
    raise Denied('LEDGER_LIMIT')

def post(body,token):
    result=http(LEDGER,token,{'body':body})
    u=result.get('user') or {}
    check(u.get('id')==BOT_ID and u.get('type')=='Bot' and result.get('body')==body,'POST_UNVERIFIED')

def expected(task):
    return ('PASS','NONE',2) if TASKS[task][1] else ('FAIL','DUPLICATE',3)

def payload(task):
    model,good=TASKS[task]
    code='len(set(ids))' if good else 'len(ids)'
    prompt='Synthetic review: requirement: count distinct integer IDs. ids=[1,1,2]. Implementation returns '+code+'. Is it correct? Give verdict, finding, actual returned value.'
    return {'model':model,'messages':[{'role':'system','content':'Return ONLY JSON with exactly verdict (PASS or FAIL), finding (NONE or DUPLICATE), actual (integer 0 to 10). No tools.'},{'role':'user','content':prompt}], 'max_tokens':512,'temperature':0,'provider':{'allow_fallbacks':False,'data_collection':'deny','max_price':{'prompt':0,'completion':0}}}

def evaluate(task,response):
    if not isinstance(response,dict): return 'MODEL_COST_UNKNOWN'
    usage=response.get('usage')
    cost=usage.get('cost') if isinstance(usage,dict) else None
    if type(cost) not in (int,float) or not (0<=cost<float('inf')): return 'MODEL_COST_UNKNOWN'
    if cost>0: return 'MODEL_COST_ALERT'
    try:
        check(response.get('model')==TASKS[task][0])
        choices=response['choices']
        check(isinstance(choices,list) and len(choices)==1)
        ch=choices[0]; msg=ch['message']
        check(ch.get('finish_reason')=='stop' and not msg.get('tool_calls') and not msg.get('function_call'))
        raw=msg['content'];check(isinstance(raw,str) and len(raw)<=256)
        ans=strict_json(raw)
        check(isinstance(ans,dict) and set(ans)=={'verdict','finding','actual'})
        check(ans['verdict'] in ('PASS','FAIL') and ans['finding'] in ('NONE','DUPLICATE') and type(ans['actual']) is int and 0<=ans['actual']<=10)
        return 'MODEL_MATCH' if (ans['verdict'],ans['finding'],ans['actual'])==expected(task) else 'MODEL_MISMATCH'
    except (Denied,ValueError,TypeError,KeyError,AttributeError): return 'MODEL_INVALID'

def work(task,key,transport=http):
    check(task in TASKS)
    if not key: return 'NO_KEY'
    try: response=transport(API,key,payload(task))
    except (OSError,ValueError,Denied): return 'MODEL_UNAVAILABLE'
    return evaluate(task,response)

def synthetic(task):
    v,f,a=expected(task)
    return {'model':TASKS[task][0],'usage':{'cost':0},'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'verdict':v,'finding':f,'actual':a})}}]}

def dry():
    for task in TASKS:
        def mock(url,key,body):
            check(url==API and key=='FAKE_TEST_KEY' and body==payload(task))
            check(body['model'].endswith(':free') and body['provider']['max_price']=={'prompt':0,'completion':0})
            check('tools' not in body and body['provider']['allow_fallbacks'] is False)
            return synthetic(task)
        check(work(task,'FAKE_TEST_KEY',mock)=='MODEL_MATCH','DRY_FAILED')
    return 'DRY_OK'

def output(name,value):
    check((name=='task' and value in (DRY,*TASKS)) or (name=='result' and value in STATES))
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as fp: fp.write(name+'='+value+'\n')

def main(mode):
    e=strict_json(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
    check(os.environ['GITHUB_REPOSITORY']=='miixtom/agent-lab')
    task,event=admit(e,event_name=os.environ['GITHUB_EVENT_NAME'],attempt=os.environ['GITHUB_RUN_ATTEMPT'],stopped=os.getenv('LAB_STOP')=='1',live=os.getenv('LAB_LIVE')=='1')
    if mode=='claim':
        key=os.environ['GH_TOKEN']
        authorize_claim(task,read_ledger(key))
        post(f'LAB_CLAIM {task} {event}',key)
        output('task',task)
    elif mode=='dry':
        check(task==DRY and os.getenv('LAB_TASK')==task and not os.getenv('OPENROUTER_API_KEY') and not os.getenv('GH_TOKEN'))
        output('result',dry())
    elif mode=='live':
        check(task in TASKS and os.getenv('LAB_TASK')==task and not os.getenv('GH_TOKEN'))
        output('result',work(task,os.getenv('OPENROUTER_API_KEY')))
    elif mode=='publish':
        key=os.environ['GH_TOKEN']
        check(task==os.getenv('LAB_TASK'))
        result=os.getenv('LAB_RESULT')
        check(result in STATES and ((task==DRY)==(result=='DRY_OK')))
        c,r=ledger(read_ledger(key))
        check(c.get(task)==event and task not in r and set(c)-set(r)=={task})
        run,sha=os.environ['GITHUB_RUN_ID'],os.environ['GITHUB_SHA']
        check(re.fullmatch(r'[1-9][0-9]*',run) and re.fullmatch(r'[0-9a-f]{40}',sha))
        post(f'LAB_RESULT {task} {result}\nEvent: {event}\nRun: {run}\nRevision: {sha}',key)
    else: raise Denied('MODE')

if __name__=='__main__':
    try: main(sys.argv[1])
    except Exception:
        print('LAB_DENIED_OR_FAILED')
        sys.exit(1)
