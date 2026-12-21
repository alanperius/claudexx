"""Deterministic synthetic corpus functions from the pinned Mac benchmark."""

import json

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

def append_diverse(path, goal):
    parent = None
    index = 0
    terms = ("decision", "requirement", "validation", "plain note", "trade-off", "próximo passo", "failure")
    with path.open("wb") as handle:
        while handle.tell() < goal:
            index += 1
            role = "assistant" if index % 2 else "user"
            identifier = f"mixed-{index}"
            detail = f"Synthetic item {index}: {terms[index % len(terms)]}. "
            width = (200, 1_000, 6_000, 20_000, 60_000)[index % 5]
            content = (detail + "Fictitious output. Unicode café İ 한글. ") * (width // len(detail) + 1)
            row = {"type": role, "sessionId": SID, "uuid": identifier, "parentUuid": parent,
                   "cwd": "/private/tmp/fictional", "timestamp": "2026-01-02T03:04:05.001Z",
                   "message": {"content": content[:width]}}
            if index % 29 == 0:
                row["isCompactSummary"] = True
            handle.write(json.dumps(row, ensure_ascii=False).encode() + b"\n")
            parent = identifier
    return index,parent
