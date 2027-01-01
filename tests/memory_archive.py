"""Non-SQL test double for the archive adapter.

Only the exact production adapter operations used by these tests are mapped
to Python lists and dictionaries. No database or query engine is started.
"""

from collections import Counter, defaultdict
from contextlib import contextmanager
import re

COLUMNS = ("seq", "message_id", "parent_id", "logical_parent", "timestamp",
           "role", "branch", "lane", "cwd", "paths", "body", "digest", "source_end")


class Result:
    def __init__(self, rows=()):
        self.rows = iter(rows)

    def __iter__(self):
        return self.rows

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return list(self.rows)


class MemoryArchive:
    def __init__(self):
        self.rows = {}
        self.by_id = defaultdict(list)
        self.links = {}
        self.tools = {}
        self.tool_counts = Counter()
        self.operations = Counter()
        self.candidate_counts = []
        self.pending = None

    @contextmanager
    def transaction(self):
        if self.pending is not None:
            raise AssertionError("nested test transaction")
        self.pending = []
        try:
            yield self
        except BaseException:
            for undo in reversed(self.pending):
                undo()
            raise
        finally:
            self.pending = None

    def remember(self, undo):
        if self.pending is not None:
            self.pending.append(undo)

    def attach_row(self, values):
        row = dict(zip(COLUMNS, values))
        seq, mid = row["seq"], row["message_id"]
        if seq in self.rows:
            raise AssertionError("duplicate sequence")
        self.rows[seq] = row
        if mid:
            self.by_id[mid].append(row)
        if self.pending is not None:
            def undo():
                self.rows.pop(seq)
                if mid:
                    self.by_id[mid].pop()
            self.remember(undo)

    def put(self, mapping, key, value):
        if self.pending is not None:
            if key in mapping:
                former = mapping[key]
                self.remember(lambda: mapping.__setitem__(key, former))
            else:
                self.remember(lambda: mapping.pop(key))
        mapping[key] = value

    def set_lane(self, row, lane):
        if row["lane"] != lane:
            if self.pending is not None:
                previous = row["lane"]
                self.remember(lambda: row.update(lane=previous))
            row["lane"] = lane

    def executemany(self, operation, values):
        if operation.startswith("INSERT INTO records "):
            self.operations["normalized rows"] += len(values)
            for value in values:
                self.attach_row(value)
        elif operation.startswith("INSERT INTO links "):
            self.operations["graph edges"] += len(values)
            for mid, parent, logical, kind, first, last in values:
                if mid in self.links:
                    first = self.links[mid][3]
                self.put(self.links, mid, (parent, logical, kind, first, last))
        elif operation.startswith("INSERT INTO tool_counts "):
            for key, n in values:
                self.put(self.tool_counts, key, self.tool_counts[key] + n)
        elif operation.startswith("INSERT OR REPLACE INTO tool_safety "):
            for key, value in values:
                self.put(self.tools, key, value)
        elif operation.startswith("UPDATE records INDEXED BY record_id "):
            self.operations["lane updates by id"] += len(values)
            for lane, mid in values:
                for row in self.by_id.get(mid, ()):
                    if row["lane"] == "other":
                        self.set_lane(row, lane)
        else:
            raise AssertionError("unknown archive batch in test adapter")

    @contextmanager
    def blobopen(self, table, column, rowid, *, readonly):
        if (table, column, readonly) != ("records", "body", True):
            raise AssertionError("unexpected archive access")
        yield self.rows[rowid]["body"].encode()

    def execute(self, operation, args=()):
        if operation.startswith("CREATE TABLE IF NOT EXISTS tool_counts "):
            return Result()
        if operation == "SELECT n FROM tool_counts WHERE id=?":
            return Result([(self.tool_counts[args[0]],)] if args[0] in self.tool_counts else [])
        if operation == ("SELECT seq,cwd,branch FROM records WHERE seq > ? AND seq < ? AND lane != 'other' "
                          "AND role = 'user' ORDER BY seq DESC"):
            return Result((seq,self.rows[seq]["cwd"],self.rows[seq]["branch"])
                          for seq in range(args[1] - 1, args[0], -1) if seq in self.rows
                          and self.rows[seq]["lane"] != "other" and self.rows[seq]["role"] == "user")
        if operation.startswith("SELECT cwd,body FROM records WHERE seq>?"):
            matches = [(r["cwd"], r["body"]) for r in reversed(tuple(self.rows.values()))
                       if r["seq"] > args[0] and r["lane"] != "other"
                       and r["role"] == "assistant" and r["paths"] != "[]"]
            return Result(matches[:128])
        if operation.startswith("SELECT seq,role,lane,digest,substr(body,1,3072) AS preview"):
            return Result(dict(seq=row["seq"],role=row["role"],lane=row["lane"],digest=row["digest"],
                               preview=row["body"][:3072]) for seq,row in self.rows.items()
                          if seq>args[0] and row["lane"]!="other")
        if operation == "SELECT seq FROM records WHERE lane != 'other' ORDER BY seq LIMIT 1":
            seq = next((seq for seq,row in self.rows.items() if row["lane"]!="other"),None)
            return Result([(seq,)] if seq is not None else [])
        if operation.startswith("SELECT parent, logical_parent, kind FROM links "):
            node = self.links.get(args[0])
            return Result([node[:3]] if node else [])
        if operation == "SELECT id FROM links WHERE first_offset != last_offset":
            return Result((mid,) for mid, node in self.links.items() if node[3] != node[4])
        if operation.startswith("SELECT 1 FROM links "):
            first, last = args
            found = any(node[4] > first and node[3] <= last for node in self.links.values())
            return Result([(1,)] if found else [])
        if operation.startswith("SELECT sensitive FROM tool_safety "):
            return Result([(self.tools[args[0]],)] if args[0] in self.tools else [])
        if operation == "UPDATE records SET lane='unlinked' WHERE lane!='unlinked'":
            for row in self.rows.values():
                self.set_lane(row, "unlinked")
            return Result()
        if operation == "UPDATE records SET lane='before_compaction' WHERE lane='active'":
            for row in self.rows.values():
                if row["lane"] == "active":
                    self.set_lane(row, "before_compaction")
            return Result()
        if operation == "UPDATE records SET lane='other' WHERE lane IN ('active', 'before_compaction')":
            for row in self.rows.values():
                if row["lane"] in ("active", "before_compaction"):
                    self.set_lane(row, "other")
            return Result()
        if operation == "UPDATE records SET lane='other' WHERE lane='unlinked' AND message_id IS NOT NULL":
            for row in self.rows.values():
                if row["lane"] == "unlinked" and row["message_id"]:
                    self.set_lane(row, "other")
            return Result()
        if operation.startswith("SELECT * FROM records WHERE seq=?"):
            row = self.rows.get(args[0])
            if row and "AND EXISTS (SELECT 1 FROM links" in operation:
                link = self.links.get(row["message_id"])
                if not link or link[3] != link[4] or len(row["body"].encode()) > 3072:
                    return Result([])
            return Result([row] if row else [])
        if operation == "SELECT seq,message_id FROM records WHERE lane='other'":
            return Result((seq, row["message_id"]) for seq, row in self.rows.items() if row["lane"] == "other")
        if operation.startswith("SELECT seq,digest FROM records "):
            keys = args or self.rows
            off_path = "WHERE lane = 'other'" in operation
            return Result((seq, self.rows[seq]["digest"]) for seq in keys
                          if seq in self.rows and (self.rows[seq]["lane"] == "other") == off_path)
        if operation.startswith(("SELECT seq FROM records WHERE lane", "SELECT min(seq),max(seq) FROM records WHERE lane")):
            return self.legacy_candidate_query(operation, args)
        if operation.startswith(("SELECT * FROM records", "SELECT seq FROM records WHERE seq >= ?",
                                 "SELECT seq,message_id,parent_id,logical_parent,role,lane")):
            return self.reader_query(operation, args)
        if operation.startswith("SELECT cwd,paths,count(*)"):
            counts = Counter((row["cwd"], row["paths"]) for row in self.rows.values()
                             if row["lane"] != "other" and (row["cwd"] is not None or row["paths"] != "[]"))
            return Result(dict(cwd=cwd, paths=paths, appearances=count) for (cwd, paths), count in counts.items())
        raise AssertionError("unknown archive operation in test adapter")

    def legacy_candidate_query(self, query, args):
        after = int(re.search(r"seq > (\d+)", query)[1])
        rows = [row for row in self.rows.values() if row["lane"] != "other" and row["seq"] > after]
        if query.startswith("SELECT min(seq)"):
            return Result([(rows[0]["seq"], rows[-1]["seq"])] if rows else [(None, None)])
        match = re.search(r"role = '([^']+)'", query)
        if match:
            rows = [row for row in rows if row["role"] == match[1]]
        if "seq >= ?" in query:
            rows = [row for row in rows if row["seq"] >= args[0]
                    and row["role"] in ("user", "assistant", "summary")]
        if "lower(body)" in query:
            words = ("decid", "restri", "descart", "corre", "requisit")
            rows = [row for row in rows if row["role"] in ("user", "assistant")
                    and any(word in row["body"].lower() for word in words)]
        if "ORDER BY seq DESC" in query:
            rows.reverse()
        limit = int(re.search(r"LIMIT (\d+)", query)[1])
        selected = rows[:limit]
        self.candidate_counts.append(len(selected))
        return Result((row["seq"],) for row in selected)

    def reader_query(self, operation, args):
        rows = self.rows.values()
        if "ORDER BY seq DESC" in operation:
            rows = reversed(tuple(rows))
        if "WHERE " not in operation:
            return Result(rows)
        conditions = operation.split("WHERE ",1)[1].split(" ORDER BY",1)[0].split(" AND ")
        arguments = iter(args)
        minimum, maximum, mid = 1, None, None
        scope, limit = "all", None
        for condition in conditions:
            if condition == "seq >= ?":
                minimum = next(arguments)
            elif condition == "seq <= ?":
                maximum = next(arguments)
            elif condition == "seq > ?":
                minimum = next(arguments)+1
            elif condition == "message_id = ?":
                mid=next(arguments)
            elif condition == "lane != 'other'":
                scope="verified"
            elif condition == "lane = 'other'":
                scope="prior"
            else:
                raise AssertionError("unknown history filter")
        if "LIMIT ?" in operation:
            limit=next(arguments)
        selected=(row for row in rows if row["seq"]>=minimum and (maximum is None or row["seq"]<=maximum)
                  and (mid is None or row["message_id"]==mid)
                  and (scope=="all" or (row["lane"]=="other")==(scope=="prior")))
        if limit is not None:
            from itertools import islice
            offset = next(arguments) if "OFFSET ?" in operation else 0
            selected = islice(selected, offset, offset + limit)
        if operation.startswith("SELECT seq FROM records WHERE seq >= ?"):
            selected = ({"seq": row["seq"]} for row in selected)
        return Result(selected)
