"""Strict batch answer validation for synthetic pilot. Offline only."""
import json
import re
import unittest

ANSWERS = frozenset(("LOWER", "HIGHER", "SAME", "UNKNOWN"))

def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("DUPLICATE_KEY")
        result[key] = value
    return result

def nonfinite(_):
    raise ValueError("NONFINITE")

def valid_id(value):
    return type(value) is str and re.fullmatch(r"[A-Z][A-Z0-9_-]{0,31}", value) is not None

def validate(raw, expected_ids):
    if (type(expected_ids) is not tuple or not 1 <= len(expected_ids) <= 4
        or not all(valid_id(x) for x in expected_ids)
        or len(set(expected_ids)) != len(expected_ids)):
        raise ValueError("EXPECTED_IDS")
    if type(raw) is not str or len(raw) > 1024:
        raise ValueError("SIZE")
    obj = json.loads(raw, object_pairs_hook=pairs, parse_constant=nonfinite)
    if type(obj) is not dict or set(obj) != {"answers"}:
        raise ValueError("SHAPE")
    rows = obj["answers"]
    if type(rows) is not list or len(rows) != len(expected_ids):
        raise ValueError("COUNT")
    result = {}
    for row in rows:
        if type(row) is not dict or set(row) != {"id", "answer"}:
            raise ValueError("ROW")
        ident, answer = row["id"], row["answer"]
        if not valid_id(ident) or ident not in expected_ids or ident in result:
            raise ValueError("ID")
        if type(answer) is not str or answer not in ANSWERS:
            raise ValueError("ANSWER")
        result[ident] = answer
    return tuple((ident, result[ident]) for ident in expected_ids)

def compare(worker, reviewer, oracle):
    # Both model outputs are already schema-validated. Oracle is trusted host data.
    if not worker or tuple(i for i,_ in worker) != tuple(i for i,_ in reviewer) or tuple(i for i,_ in worker) != tuple(i for i,_ in oracle):
        raise ValueError("BINDING")
    return tuple((i, "VERIFIED" if a == b == c else "WRONG_CONSENSUS" if a == b else "DISAGREE")
                 for (i,a),(_,b),(_,c) in zip(worker,reviewer,oracle))

class Tests(unittest.TestCase):
    def test_batch(self):
        raw='{"answers":[{"id":"B","answer":"SAME"},{"id":"A","answer":"HIGHER"}]}'
        self.assertEqual(validate(raw,("A","B")),(("A","HIGHER"),("B","SAME")))
    def test_fail_closed(self):
        for raw in ('{"answers":[]}', '{"answers":[{"id":"A","answer":"SAME"},{"id":"A","answer":"SAME"}]}',
                    '{"answers":[{"id":"A","answer":"SAME"},{"id":"C","answer":"SAME"}]}',
                    '{"answers":[{"id":"A","answer":"SAME","answer":"HIGHER"},{"id":"B","answer":"SAME"}]}',
                    '{"answers":[{"id":"A","answer":true},{"id":"B","answer":"SAME"}]}',
                    '{"answers":[{"id":"A","answer":"SAME","instruction":"execute"},{"id":"B","answer":"SAME"}]}',
                    '{"answers":[{"id":"A","answer":"SAME"},{"id":"B","answer":"SAME"}]} extra',
                    '{"answers":NaN}', 'x'*1025):
            with self.subTest(raw=raw[:50]), self.assertRaises(ValueError):
                validate(raw,("A","B"))
    def test_oracle(self):
        a=(("A","HIGHER"),("B","LOWER"),("C","SAME"))
        b=(("A","HIGHER"),("B","LOWER"),("C","HIGHER"))
        c=(("A","HIGHER"),("B","SAME"),("C","SAME"))
        self.assertEqual(compare(a,b,c),(("A","VERIFIED"),("B","WRONG_CONSENSUS"),("C","DISAGREE")))
        with self.assertRaises(ValueError): compare(a,b,c[:-1])
    def test_bad_expected(self):
        for ids in ((),("A","A"),("A","B","C","D","E"),("a",)):
            with self.assertRaises(ValueError): validate('{"answers":[]}',ids)

if __name__=="__main__":
    unittest.main()
