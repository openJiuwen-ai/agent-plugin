"""Read WorkSwarm's per-session usage ledgers. No model or external service."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time

LEDGER = 'session_token_usage.sqlite3'
UNKNOWN = '未标注模型'


def clean(s, limit=128):
    return ' '.join(s.split())[:limit] if isinstance(s, str) else ''


def read_json(path):
    try:
        obj = json.loads(path.read_bytes())
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def file_state(file):
    try:
        st = file.stat()
        return st.st_size, st.st_mtime_ns
    except FileNotFoundError:
        return None


def db_signature(file):
    return tuple(file_state(Path(str(file) + suffix)) for suffix in ('', '-wal', '-journal'))


def read_ledger(file):
    """Read stable snapshots, including committed WAL pages. Never create sidecars in sessions."""
    for _ in range(3):
        before = db_signature(file)
        if before[0] is None:
            raise FileNotFoundError(file)
        if before[2] and before[2][0]:
            time.sleep(.06)
            continue
        with tempfile.TemporaryDirectory(prefix='token-board-') as temp:
            if before[1] and before[1][0]:
                # SQLite may need a writable SHM file to replay a WAL. Isolate it.
                dest = Path(temp) / 'snapshot.db'
                for ext in ('', '-wal'):
                    shutil.copyfile(str(file)+ext, str(dest)+ext)
                url = dest.as_uri()+'?mode=rw'
            else:
                url = file.as_uri()+'?mode=ro&immutable=1'
            conn = sqlite3.connect(url, uri=True, timeout=.6)
            try:
                conn.execute('PRAGMA query_only=ON')
                conn.execute('PRAGMA trusted_schema=OFF')
                rows = conn.execute('SELECT request_id, category, input_tokens, output_tokens FROM usage_events').fetchall()
            finally:
                conn.close()
        if db_signature(file) == before:
            return rows
    raise sqlite3.OperationalError('ledger busy')


def timestamp(value):
    try:
        if isinstance(value, (float, int)) and not isinstance(value, bool):
            dt = datetime.fromtimestamp(value / 1000 if value > 10**11 else value)
        elif isinstance(value, str):
            dt = datetime.fromisoformat(value.replace('Z','+00:00')).astimezone()
        else:
            return ''
        if not 2000 <= dt.year < 2200:
            return ''
        return dt.strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, OverflowError, OSError):
        return ''


def token(n):
    return type(n) is int and 0 <= n <= 2**53-1


def context_index(path, wanted, wrapped=False):
    """Only context.usage events contribute attributes, never token totals or chats."""
    matches = {}
    if not path.is_file() or not wanted:
        return matches
    with path.open('rb') as handle:
        for line in handle:
            if not wrapped and b'context.usage' not in line:
                continue
            try:
                obj = json.loads(line)
                event = obj.get('payload') if wrapped else obj
                if (not isinstance(event, dict) or event.get('phase') != 'post_call'
                        or event.get('event_type') != 'context.usage'):
                    continue
                rid = event.get('request_id')
                if rid not in wanted:
                    continue
                req = (event.get('kv_cache') or {}).get('request') or {}
                cache = req.get('cache_read_tokens') if req.get('authoritative') is True else None
                matches[rid] = (timestamp(event.get('timestamp')), clean(event.get('model'), 100),
                                cache, req.get('input_tokens'))
            except (ValueError, TypeError, AttributeError, RecursionError):
                continue
    return matches


def classify(meta, sid):
    mode = str(meta.get('mode') or '')
    if meta.get('cron_id') or meta.get('channel_id') == '__cron__' or sid.startswith('__cron__'):
        return '定时任务'
    if mode.startswith('team.') or meta.get('team_name'):
        return '团队协作'
    if meta.get('work_mode') == 'code' or '.code.' in mode:
        return '代码开发'
    if meta.get('channel_id') == 'web' or mode.startswith('agent.'):
        return '日常对话'
    return '其他业务'


def projects(home):
    raw = read_json(home/'agent/projects.json').get('projects', [])
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, list):
        return {}
    return {p.get('project_id'): clean(p.get('name'), 72)
            for p in raw if isinstance(p, dict) and isinstance(p.get('project_id'), str)}


def key_for(sid):
    return hashlib.sha256(sid.encode('utf8')).hexdigest()[:20]


class Report:
    def __init__(self, home, state):
        self.home = Path(home).resolve()
        self.state = Path(state)
        self.cache = {}
        self.lock = threading.Lock()
        self.log_stamp = None
        self.log_data = {}
        self.names = read_json(self.state)

    def rename(self, key, label):
        if not isinstance(label, str) or len(label) > 28 or any(not ch.isprintable() for ch in label):
            raise ValueError('请输入不超过 28 个字符的业务名。')
        label = clean(label, 28)
        if label in ('全部业务','全部','未归类'):
            raise ValueError('请更换业务名。')
        with self.lock:
            if not isinstance(key,str) or key not in self.cache:
                raise ValueError('会话已变化，请刷新。')
            names = dict(self.names)
            if label:
                names[key] = label
            else:
                names.pop(key, None)
            self.state.parent.mkdir(parents=True, exist_ok=True)
            pending = self.state.with_suffix('.pending')
            pending.write_text(json.dumps(names, ensure_ascii=False, indent=2), encoding='utf8')
            os.replace(pending, self.state)
            self.names = names
        return label

    def _session(self, folder, key):
        db, meta, history = folder/LEDGER, folder/'metadata.json', folder/'history.jsonl'
        signature = (db_signature(db), file_state(meta), file_state(history))
        cached = self.cache.get(key)
        if cached and cached[0] == signature:
            return cached
        rows = read_ledger(db)
        wanted = {r[0] for r in rows}
        context = context_index(history, wanted)
        m = read_json(meta)
        details = dict(id=key, title=clean(m.get('title'),128) or '未命名会话 · '+key[:6],
                       project=clean(m.get('project_id')), auto=classify(m, folder.name),
                       created=timestamp(m.get('created_at')), last=timestamp(m.get('last_message_at')))
        cached = signature, rows, context, details
        self.cache[key] = cached
        return cached

    def snapshot(self):
        with self.lock:
            folders = self.home/'agent/sessions'
            if not folders.is_dir():
                raise FileNotFoundError('WorkSwarm sessions not found')
            lookup = projects(self.home)
            active = set()
            errors = stale = invalid = 0
            for folder in folders.iterdir():
                if not folder.is_dir() or not (folder/LEDGER).is_file():
                    continue
                key = key_for(folder.name)
                active.add(key)
                try:
                    self._session(folder, key)
                except (sqlite3.Error, OSError, ValueError):
                    if key in self.cache:
                        stale += 1
                    else:
                        errors += 1
            for key in set(self.cache)-active:
                del self.cache[key]
            missing = {r[0] for _, rows, ctx, _ in self.cache.values() for r in rows if r[0] not in ctx}
            logs = sorted((self.home/'logs/agent').glob('context_usage.jsonl*'))
            log_stamp = (tuple((str(f),file_state(f)) for f in logs), frozenset(missing))
            if self.log_stamp != log_stamp:
                self.log_data = {}
                for f in reversed(logs):
                    try:
                        self.log_data.update(context_index(f, missing, wrapped=True))
                    except OSError:
                        continue
                self.log_stamp = log_stamp
            sessions, records = [], []
            for key, (_, rows, ctx, detail) in self.cache.items():
                project = detail['project']
                pname = lookup.get(project) or {'default':'默认工作区','default_code':'默认代码项目'}.get(project, project or '未指定项目')
                sessions.append(dict(detail, project=pname, business=self.names.get(key) or detail['auto']))
                groups = {}
                # The only quantity source is the local ledger. 'main' and 'others'
                # are disjoint. Cached reads are a subset of input, not additive.
                for rid, owner, inp, out in rows:
                    if not token(inp) and not token(out):
                        invalid += 1
                        continue
                    stamp, model, hits, base = ctx.get(rid) or self.log_data.get(rid) or ('','',None,None)
                    ok = token(inp) and token(base) and base == inp and token(hits) and hits <= inp
                    group = (stamp[:10], model or UNKNOWN, owner)
                    if group not in groups:
                        groups[group] = dict(id=key, date=stamp[:10], model=model or UNKNOWN, role=owner,
                                             input=0, output=0, read=0, observed=0, calls=0, partial=0, last='')
                    row = groups[group]
                    row['input'] += inp if token(inp) else 0
                    row['output'] += out if token(out) else 0
                    row['calls'] += 1
                    row['partial'] += int(not token(inp) or not token(out))
                    row['last'] = max(row['last'], stamp)
                    if ok:
                        row['read'] += hits
                        row['observed'] += inp
                records.extend(groups.values())
            now = datetime.now()
            return dict(sessions=sessions, rows=records, updated=now.strftime('%Y-%m-%d %H:%M:%S'),
                        today=now.date().isoformat(), skipped=errors, stale=stale, invalid=invalid)

