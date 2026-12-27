"""Synthetic transcript helpers shared by regression and PTY fixtures."""

import json


def row(sid,mid,role,text=None,parent=None,**extra):
    value={"sessionId":sid,"uuid":mid,"type":role,"parentUuid":parent,
           "timestamp":"2026-01-03T08:03:00.010Z"}
    if text is not None:
        value["message"]={"content":text}
    value.update(extra)
    return value


def line(record):
    return json.dumps(record,ensure_ascii=False).encode()+b"\n"
