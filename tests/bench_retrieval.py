"""Measure batching on fictional, overlapping queries, without a database."""
import json
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from codexp_cli import history as h
from codexp_cli import retrieval
from memory_archive import MemoryArchive
from database_guard import fail_database


def run():
    terms=[f"trace-{index:03d}" for index in range(60)]
    evidence={50,250,650,950,1250,1550,1850,2100}
    db=MemoryArchive()
    for seq in range(1,2401):
        content="Fictitious unrelated conversation record. "*20
        if seq in evidence:
            content=f"Fictitious evidence section {seq}. " + " ".join(terms)
        body=json.dumps({"blocks":[{"kind":"text","text":content}],"summary":False})
        db.attach_row((seq,str(seq),None,None,None,"assistant",None,"active",None,"[]",body,f"fixture-{seq}",seq))
    start=time.perf_counter()
    repeated=[]
    old_decodes=0
    for term in terms:
        for record in db.rows.values():
            old_decodes+=1
            if term in h.row_text(record).casefold():
                repeated.append(record["seq"])
    old_time=time.perf_counter()-start
    seen=0
    def text(record):
        nonlocal seen
        seen+=1
        return h.row_text(record)
    start=time.perf_counter()
    matches=retrieval.find(db.rows.values(),terms=terms,any_term=True,rank=True,limit=60,text=text)
    new_time=time.perf_counter()-start
    selected=[match.seq for match in matches]
    assert set(repeated)==set(selected)==evidence
    def estimate(values):
        return sum(len(h.format_row(db.rows[seq]).encode()) for seq in values)//3
    return {"scenario":"synthetic overlapping queries","history_records":len(db.rows),"recall":"8/8 in both",
            "before":{"calls":len(terms),"body_decodes":old_decodes,"wall_seconds":round(old_time,5),
                      "rendered_rows":len(repeated),"estimated_rendered_tokens":estimate(repeated)},
            "after":{"calls":1,"body_decodes":seen,"wall_seconds":round(new_time,5),
                     "rendered_rows":len(selected),"estimated_rendered_tokens":estimate(selected)}}


if __name__=="__main__":
    with patch.object(sqlite3,"connect",fail_database):
        print(json.dumps(run()))
