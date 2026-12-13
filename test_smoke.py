import unittest
import smoke

def event():
    u = {'id':smoke.OWNER_ID,'type':'User'}
    return {'action':'created','repository':{'id':smoke.REPO_ID,'private':False,'owner':u},'issue':{'number':1,'title':'Lab control - synthetic-only pilot','state':'open','user':u},'comment':{'id':42,'user':u,'author_association':'OWNER','body':'/lab LAB-0001'},'sender':u}

class TestSmoke(unittest.TestCase):
    def test_allowed(self): self.assertEqual(smoke.admit(event(),'1',False),42)
    def test_stop(self):
        with self.assertRaises(smoke.Denied): smoke.admit(event(),'1',True)
    def test_retry(self):
        with self.assertRaises(smoke.Denied): smoke.admit(event(),'2',False)
    def test_unauthorized(self):
        e=event(); e['sender']={'id':5,'type':'User'}
        with self.assertRaises(smoke.Denied): smoke.admit(e,'1',False)
    def test_injection(self):
        e=event(); e['comment']['body'] += '; echo secret'
        with self.assertRaises(smoke.Denied): smoke.admit(e,'1',False)
    def test_wrong_repo(self):
        e=event(); e['repository']['id']=1
        with self.assertRaises(smoke.Denied): smoke.admit(e,'1',False)
    def test_pr(self):
        e=event(); e['issue']['pull_request']={'url':'x'}
        with self.assertRaises(smoke.Denied): smoke.admit(e,'1',False)
    def test_spoof(self):
        self.assertEqual(smoke.ledger([{'user':{'id':5,'type':'User'},'body':'LAB_CLAIM LAB-0001 42'}]),([],[]))
    def test_replay(self):
        c={'user':{'id':smoke.BOT_ID,'type':'Bot'},'body':'LAB_CLAIM LAB-0001 42'}
        self.assertEqual(smoke.ledger([c]),([c['body']],[]))
        with self.assertRaises(smoke.Denied): smoke.ledger([c,c])
    def test_redirect(self):
        with self.assertRaises(smoke.Denied): smoke.NoRedirect().redirect_request(None,None,None,None,None,None)

if __name__ == '__main__': unittest.main()
