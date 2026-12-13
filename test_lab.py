import unittest
import lab
def event(body='/lab LAB-DRY1'):
    u={'id':lab.OWNER_ID,'type':'User'}
    return {'action':'created','repository':{'id':lab.REPO_ID,'private':False,'owner':u},'issue':{'number':1,'title':lab.TITLE,'state':'open','user':u},'comment':{'id':42,'user':u,'author_association':'OWNER','body':body},'sender':u}
def bot(body): return {'user':{'id':lab.BOT_ID,'type':'Bot'},'body':body}
OLD=[bot('LAB_CLAIM LAB-0001 11'),bot('LAB_RESULT LAB-0001 MOCK_OK\nRun: 12\nRevision: '+'a'*40)]
DRY=OLD+[bot('LAB_CLAIM LAB-DRY1 42'),bot('LAB_RESULT LAB-DRY1 DRY_OK\nEvent: 42\nRun: 12\nRevision: '+'a'*40)]
class Tests(unittest.TestCase):
    def admit(self,e=None,**kw): return lab.admit(e or event(),**({'event_name':'issue_comment','attempt':'1','stopped':False,'live':False}|kw))
    def test_allowed(self): self.assertEqual(self.admit(),('LAB-DRY1',42))
    def test_live_disabled(self):
        with self.assertRaises(lab.Denied): self.admit(event('/lab LAB-0002'))
    def test_live_enabled(self): self.assertEqual(self.admit(event('/lab LAB-0002'),live=True),('LAB-0002',42))
    def test_stop(self):
        with self.assertRaises(lab.Denied): self.admit(stopped=True)
    def test_retry(self):
        with self.assertRaises(lab.Denied): self.admit(attempt='2')
    def test_injection(self):
        with self.assertRaises(lab.Denied): self.admit(event('/lab LAB-DRY1; echo hi'))
    def test_outsider(self):
        e=event();e['sender']={'id':99,'type':'User'}
        with self.assertRaises(lab.Denied): self.admit(e)
    def test_private(self):
        e=event();e['repository']['private']=True
        with self.assertRaises(lab.Denied): self.admit(e)
    def test_pr(self):
        e=event();e['issue']['pull_request']={'url':'x'}
        with self.assertRaises(lab.Denied): self.admit(e)
    def test_dry(self): self.assertEqual(lab.dry(),'DRY_OK')
    def test_no_key(self):
        self.assertEqual(lab.work('LAB-0002',None,lambda *a:self.fail('unexpected API')),'NO_KEY')
    def test_good(self):
        for task in lab.TASKS: self.assertEqual(lab.evaluate(task,lab.synthetic(task)),'MODEL_MATCH')
    def test_wrong(self):
        self.assertEqual(lab.evaluate('LAB-0002',lab.synthetic('LAB-0003')),'MODEL_MISMATCH')
    def test_cost_missing(self):
        r=lab.synthetic('LAB-0002');r.pop('usage')
        self.assertEqual(lab.evaluate('LAB-0002',r),'MODEL_COST_UNKNOWN')
    def test_cost_bool(self):
        r=lab.synthetic('LAB-0002');r['usage']['cost']=False
        self.assertEqual(lab.evaluate('LAB-0002',r),'MODEL_COST_UNKNOWN')
    def test_cost_positive(self):
        r=lab.synthetic('LAB-0002');r['usage']['cost']=.01
        self.assertEqual(lab.evaluate('LAB-0002',r),'MODEL_COST_ALERT')
    def test_cost_negative(self):
        r=lab.synthetic('LAB-0002');r['usage']['cost']=-1
        self.assertEqual(lab.evaluate('LAB-0002',r),'MODEL_COST_UNKNOWN')
    def test_tool_call(self):
        r=lab.synthetic('LAB-0002');r['choices'][0]['message']['tool_calls']=[{}]
        self.assertEqual(lab.evaluate('LAB-0002',r),'MODEL_INVALID')
    def test_wrong_model(self):
        self.assertEqual(lab.evaluate('LAB-0002',lab.synthetic('LAB-0004')),'MODEL_INVALID')
    def test_duplicate_json(self):
        with self.assertRaises(lab.Denied): lab.strict_json('{"a":1,"a":2}')
    def test_nonfinite(self):
        with self.assertRaises(lab.Denied): lab.strict_json('{"a":NaN}')
    def test_claim(self): lab.authorize_claim(lab.DRY,OLD)
    def test_dry_required(self):
        with self.assertRaises(lab.Denied): lab.authorize_claim('LAB-0002',OLD)
    def test_live_claim(self): lab.authorize_claim('LAB-0002',DRY)
    def test_duplicate_claim(self):
        with self.assertRaises(lab.Denied): lab.authorize_claim(lab.DRY,OLD+[OLD[0]])
    def test_unresolved(self):
        with self.assertRaises(lab.Denied): lab.authorize_claim('LAB-0002',OLD+[DRY[2]])
    def test_repeat(self):
        with self.assertRaises(lab.Denied): lab.authorize_claim(lab.DRY,DRY)
    def test_mismatched_event(self):
        with self.assertRaises(lab.Denied): lab.ledger(OLD+[DRY[2],bot(DRY[3]['body'].replace('Event: 42','Event: 43'))])
    def test_halt(self):
        rows=DRY+[bot('LAB_CLAIM LAB-0002 50'),bot('LAB_RESULT LAB-0002 MODEL_COST_UNKNOWN\nEvent: 50\nRun: 12\nRevision: '+'a'*40)]
        with self.assertRaises(lab.Denied): lab.authorize_claim('LAB-0003',rows)
    def test_spoof(self):
        rows=OLD+[{'user':{'id':99,'type':'User'},'body':DRY[2]['body']}]
        lab.authorize_claim(lab.DRY,rows)
    def test_redirect(self):
        with self.assertRaises(lab.Denied): lab.NoRedirect().redirect_request(None,None,None,None,None,None)
    def test_transport_failure(self):
        def fail(*a): raise OSError()
        self.assertEqual(lab.work('LAB-0002','fake',fail),'MODEL_UNAVAILABLE')
    def test_no_paid_fallback(self):
        for task in lab.TASKS:
            p=lab.payload(task)
            self.assertTrue(p['model'].endswith(':free'))
            self.assertEqual(p['provider']['max_price'],{'prompt':0,'completion':0})
            self.assertFalse(p['provider']['allow_fallbacks'])
if __name__=='__main__': unittest.main()
