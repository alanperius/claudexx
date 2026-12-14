"""Large synthetic JSONL validation without any database or model."""
import argparse
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from codexp_cli import history as h
from memory_archive import MemoryArchive
from codexp_cli.progress import Progress, peak_rss
from database_guard import fail_database
from unittest.mock import patch

SID="abcd1234-0000-4000-8000-012345678900"
CODE="function fixture() { return { state: 200, message: 'synthetic data', count: 51 }; }\n"
TEXT="Fictitious records, stable ordering and deterministic verification. item = generated.\n"


def append_fixture(path, target, first=0, previous=None):
    records=first
    with path.open("ab") as file:
        while file.tell()<target:
            records+=1
            mid=f"fixture-{records}"
            role="assistant" if records%2 else "user"
            record={"type":role,"sessionId":SID,"uuid":mid,"parentUuid":previous,
                    "timestamp":"2026-01-02T03:04:05.001Z","cwd":"/private/tmp/fictional"}
            if records%127==0:
                record.update(type="system",subtype="compact_boundary",parentUuid=None,logicalParentUuid=previous)
            elif records%13==0:
                record.update(type="attachment",message={"content":"Transient fictional metadata."})
            elif records%7==0:
                record["message"]={"content":[{"type":"tool_use","name":"Read","id":f"tool_{records}",
                                               "input":{"file_path":"/tmp/fictional/sample.txt"}}]}
            elif records%7==1 and records>1:
                size=64_000 if records%111 else 2_500_000
                value=((CODE+TEXT)*((size//len(CODE+TEXT))+1))[:size]
                record.update(type="user",message={"content":[{"type":"tool_result","tool_use_id":f"tool_{records-1}",
                                                               "content":value}]})
            else:
                record["message"]={"content":(CODE+TEXT)*(23 if records%5 else 130)}
            output=json.dumps(record,ensure_ascii=False).encode()+b"\n"
            file.write(output)
            previous=mid
    return records,previous


def timed(file,store,*,prior=None,raw=None):
    proc=Progress("max",quiet=True,stream=io.StringIO())
    clock=time.perf_counter()
    cpu=time.process_time()
    size=Path(file.name).stat().st_size
    with store.transaction():
        result=h.convert(file,size,store,SID,progress=proc,prior=prior,raw=raw)
    return result,{"wall_seconds":round(time.perf_counter()-clock,4),"cpu_seconds":round(time.process_time()-cpu,4),
                   "parsed_bytes":proc.counts["scanned_bytes"],"peak_rss_bytes":peak_rss(),
                   "stage_ms":{k:round(v/1e6,2) for k,v in proc.timers.items()}}


def run(size):
    with tempfile.TemporaryDirectory(prefix="codexp-memory-bench-") as tmp:
        path=Path(tmp)/"synthetic.jsonl"
        count,leaf=append_fixture(path,size*1_000_000)
        db=MemoryArchive()
        with path.open("rb") as file:
            report,full=timed(file,db)
            start=time.perf_counter();cpu=time.process_time()
            sha=h.hash_prefix(file,report["checkpoint"],None,"verify")
            assert sha.hexdigest()==report["sha256"]
            repeat={"wall_seconds":round(time.perf_counter()-start,4),
                    "cpu_seconds":round(time.process_time()-cpu,4),"parsed_bytes":0}
            append_fixture(path,path.stat().st_size+4_000_000,count,leaf)
            start=time.perf_counter();cpu=time.process_time()
            sha=h.hash_prefix(file,report["checkpoint"],None,"verify")
            verify_wall=time.perf_counter()-start
            verify_cpu=time.process_time()-cpu
            updated,delta=timed(file,db,prior=report,raw=sha)
            delta["prefix_verify_seconds"]=round(verify_wall,4)
            delta["prefix_verify_cpu_seconds"]=round(verify_cpu,4)
            assert updated["preserved"]>report["preserved"]
        return {"requested_mb":size,"synthetic_disk_bytes":path.stat().st_size, "initial_records":report["records"],
                "initial_preserved":report["preserved"],"full":full,"repeat":repeat,"append":delta,
                "normalized_body_bytes":sum(len(r["body"]) for r in db.rows.values())}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("sizes",type=int,nargs="+")
    with patch.object(sqlite3,"connect",fail_database):
        for size in parser.parse_args().sizes:
            print(json.dumps(run(size)),flush=True)
