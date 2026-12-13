"""Local persistent host candidate. No network, credentials or live command.
Trusted single host owns database, clock, authorization and evidence verification.
Never share the DB over a network filesystem or restore an older snapshot for inference.
"""
import contextlib
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

DAY = 86400
PACE = 15
MODELS = ("nvidia/nemotron-3-ultra-550b-a55b:free", "meta/muse-ember-1.1:free")


class Denied(Exception):
    pass


def require(ok, code):
    if not ok:
        raise Denied(code)


def hexid(v, n):
    return isinstance(v, str) and re.fullmatch("[0-9a-f]{"+str(n)+"}", v) is not None


def identifier(v):
    return isinstance(v, str) and re.fullmatch("[A-Z0-9_-]{1,64}", v) is not None


class Store:
    def __init__(self, path, *, initialize=False):
        self.db = sqlite3.connect(path if initialize else Path(path).absolute().as_uri()+"?mode=rw",
                                  uri=not initialize, timeout=5, isolation_level=None)
        self.db.execute("PRAGMA synchronous=FULL")
        if initialize:
            # Provisioning is deliberate. Existing ledgers cannot be initialized again.
            self.db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE control (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL,
              stopped INTEGER NOT NULL CHECK(stopped IN (0,1)));
            INSERT INTO control VALUES(1,0,0);
            CREATE TABLE attempts (
              event TEXT PRIMARY KEY, task TEXT NOT NULL, revision TEXT NOT NULL,
              input_hash TEXT NOT NULL, model TEXT NOT NULL, role TEXT NOT NULL,
              stamp INTEGER NOT NULL, state TEXT NOT NULL, receipt TEXT UNIQUE,
              evidence TEXT UNIQUE, answer TEXT, recovery INTEGER NOT NULL);
            COMMIT;
            """)
        require(self.db.execute("PRAGMA integrity_check").fetchone()==("ok",), "DB_CORRUPT")
        require(self.db.execute("SELECT COUNT(*) FROM control").fetchone()==(1,), "DB_UNINITIALIZED")

    def close(self):
        self.db.close()

    @contextlib.contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def clock(self, now):
        require(type(now) is int and now >= 0, "CLOCK")
        last, stopped = self.db.execute("SELECT stamp,stopped FROM control WHERE id=1").fetchone()
        require(now >= last, "CLOCK_ROLLBACK")
        self.db.execute("UPDATE control SET stamp=? WHERE id=1", (now,))
        return stopped

    def stop(self, now):
        with self.transaction():
            self.clock(now)
            self.db.execute("UPDATE control SET stopped=1 WHERE id=1")

    def reserve(self, *, event, task, revision, input_hash, model, role, now,
                recovery=False, admission=False):
        # admission must originate in the authenticated host, not user/model data.
        require(admission is True, "AUTH")
        require(identifier(event) and identifier(task) and hexid(revision,40)
                and hexid(input_hash,64) and model in MODELS and role in ("WORK","REVIEW")
                and type(recovery) is bool, "INPUT")
        with self.transaction():
            require(not self.clock(now), "STOP")
            require(not self.db.execute("SELECT 1 FROM attempts WHERE state IN ('RESERVED','UNCERTAIN')").fetchone(),
                    "UNRESOLVED")
            require(not self.db.execute("SELECT 1 FROM attempts WHERE event=?", (event,)).fetchone(),"REPLAY")
            require(not self.db.execute("SELECT 1 FROM attempts WHERE task=? AND role=?", (task,role)).fetchone(),
                    "ROLE_ALREADY_USED")
            if role=="REVIEW":
                prev=self.db.execute("SELECT revision,input_hash,model,state FROM attempts WHERE task=? AND role='WORK'",
                                     (task,)).fetchone()
                require(prev and prev[0]==revision and prev[1]==input_hash and prev[2]!=model and prev[3]=="VERIFIED",
                        "INDEPENDENT_HANDOFF")
            total,routine,last=self.db.execute(
                "SELECT COUNT(*),COALESCE(SUM(CASE WHEN recovery=0 THEN 1 ELSE 0 END),0),MAX(stamp) "
                "FROM attempts WHERE stamp>?",(now-DAY,)).fetchone()
            require(total<40 and (recovery or routine<30),"QUOTA")
            require(last is None or now-last>=PACE,"PACE")
            self.db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,'RESERVED',NULL,NULL,NULL,?)",
                            (event,task,revision,input_hash,model,role,now,int(recovery)))

    def finish(self, event, *, receipt, answer, now, zero_cost=False, verified=False):
        require(hexid(receipt,64) and answer in ("LOWER","SAME","HIGHER") and
                zero_cost is True and verified is True,"RESULT")
        with self.transaction():
            self.clock(now)
            require(self.db.execute("SELECT state FROM attempts WHERE event=?",(event,)).fetchone()==("RESERVED",),
                    "NOT_RESERVED")
            self.db.execute("UPDATE attempts SET state='VERIFIED',receipt=?,answer=? WHERE event=?",
                            (receipt,answer,event))

    def uncertain(self,event,now):
        with self.transaction():
            self.clock(now)
            require(self.db.execute("SELECT state FROM attempts WHERE event=?",(event,)).fetchone()==("RESERVED",),
                    "NOT_RESERVED")
            self.db.execute("UPDATE attempts SET state='UNCERTAIN' WHERE event=?",(event,))

    def abandon(self,event,*,evidence,now,reconciled=False):
        # A reviewed incident resolution retires an attempt; it never refunds quota.
        require(reconciled is True and hexid(evidence,64),"RECONCILIATION")
        with self.transaction():
            self.clock(now)
            require(self.db.execute("SELECT state FROM attempts WHERE event=?",(event,)).fetchone()==("UNCERTAIN",),
                    "NOT_UNCERTAIN")
            self.db.execute("UPDATE attempts SET state='ABANDONED',evidence=? WHERE event=?",(evidence,event))


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"state.db"
        self.s=Store(self.path,initialize=True)
        self.addCleanup(self.s.close)

    def reserve(self,i=1,**kw):
        args=dict(event=f"E{i}",task=f"T{i}",revision="a"*40,input_hash="b"*64,
                  model=MODELS[0],role="WORK",now=100+i*15,admission=True)
        self.s.reserve(**(args|kw))

    def done(self,i,now=None):
        self.s.finish(f"E{i}",receipt=f"{i:064x}",answer="HIGHER",now=now or 100+i*15,
                      zero_cost=True,verified=True)

    def test_restart_and_replay(self):
        self.reserve()
        other=Store(self.path)
        try:
            with self.assertRaises(Denied): other.reserve(event="E2",task="T2",revision="a"*40,
                input_hash="b"*64,model=MODELS[1],role="WORK",now=130,admission=True)
        finally: other.close()
        self.done(1)
        with self.assertRaises(Denied): self.reserve(now=130)

    def test_handoff(self):
        self.reserve();self.done(1)
        for kwargs in ({"model":MODELS[0]},{"input_hash":"c"*64,"model":MODELS[1]},
                       {"revision":"c"*40,"model":MODELS[1]}):
            with self.assertRaises(Denied): self.reserve(2,task="T1",role="REVIEW",**kwargs)
        self.reserve(2,task="T1",role="REVIEW",model=MODELS[1]);self.done(2)

    def test_uncertain_is_counted_and_never_replayed(self):
        self.reserve();self.s.uncertain("E1",120)
        with self.assertRaises(Denied): self.reserve(2)
        with self.assertRaises(Denied): self.s.abandon("E1",evidence="c"*64,now=130)
        self.s.abandon("E1",evidence="c"*64,now=130,reconciled=True)
        with self.assertRaises(Denied): self.reserve(now=145)
        self.reserve(3);self.done(3)
        self.assertEqual(self.s.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0],2)

    def test_result_rejected_and_reservation_preserved(self):
        self.reserve()
        with self.assertRaises(Denied): self.s.finish("E1",receipt="c"*64,answer="HIGHER",now=120,verified=True)
        with self.assertRaises(Denied): self.reserve(2)

    def test_daily_and_recovery(self):
        for i in range(1,31): self.reserve(i);self.done(i)
        with self.assertRaises(Denied): self.reserve(31)
        for i in range(31,41): self.reserve(i,recovery=True);self.done(i)
        with self.assertRaises(Denied): self.reserve(41,recovery=True)
        self.reserve(42,now=100+42*15+DAY)

    def test_pace_clock_and_stop(self):
        self.reserve();self.done(1)
        with self.assertRaises(Denied): self.reserve(2,now=116)
        with self.assertRaises(Denied): self.reserve(2,now=114)
        self.s.stop(130)
        with self.assertRaises(Denied): self.reserve(3)

    def test_auth(self):
        with self.assertRaises(Denied): self.reserve(admission=False)

    def test_no_silent_reinitialize(self):
        with self.assertRaises(sqlite3.OperationalError): Store(self.path,initialize=True)
        with self.assertRaises(sqlite3.OperationalError): Store(Path(self.tmp.name)/"missing.db")

    def test_concurrent_claim(self):
        def attempt(i):
            s=Store(self.path)
            try:
                s.reserve(event=f"E{i}",task=f"T{i}",revision="a"*40,input_hash="b"*64,
                          model=MODELS[0],role="WORK",now=115,admission=True)
                return True
            except Denied: return False
            finally: s.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt,[1,2])),1)


if __name__=="__main__":
    unittest.main()
