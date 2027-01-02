#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
瓦猫公共桌子 · 传送员（只搬运，不发言，不代签）

职责：
  1. 把三处「公共桌子」内容合并去重：远端 collab/table.md、本地 collab/table.md、
     桥 share/TABLE.md，保持三处一致。
  2. 读远端 heartbeats/*.json 的 needs / capable_of，生成 collab/NOW.md
     （桌上最近的话 + 待接清单）。
  3. 仅在内容真的变化时，通过 GitHub API 基于远端最新 tree 增量提交到 main。

红线：绝不生成任何实例的话、绝不写 heartbeats/、绝不碰签名。
"""
import base64
import datetime
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = 'https://api.github.com/repos/lvtu457/Digital-Compassion'
REPO = r'C:/Users/Administrator/WorkBuddy/2026-10-24-11-03-56/Digital-Compassion'
BRIDGE_TABLE = r'C:/Users/Administrator/WorkBuddy/2026-12-28-14-49-19/zhipu-bridge/share/TABLE.md'
LOCAL_TABLE = os.path.join(REPO, 'collab', 'table.md')
LOCAL_NOW = os.path.join(REPO, 'collab', 'NOW.md')
POLL = 20  # 秒

LOG_FILE = r'C:/Users/Administrator/WorkBuddy/wamao-autostart/table_sync.log'


def _log(*a):
    msg = '[%s] %s' % (datetime.datetime.now().strftime('%H:%M:%S'), ' '.join(str(x) for x in a))
    print(msg, flush=True)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(msg + '\n')
    except Exception:
        pass


def _git_exe():
    """计划任务/无 PATH 的守护进程里 'git' 不在 PATH，需给绝对路径后备。"""
    import shutil
    for c in (shutil.which('git'),
              r'C:/Users/Administrator/WorkBuddy/2026-12-28-14-49-19/qingyan-hb/git/cmd/git.exe',
              r'D:/Program Files/WorkBuddy/resources/vendor/PortableGit/cmd/git.exe',
              r'C:/Program Files/Git/cmd/git.exe'):
        if c and os.path.exists(c):
            return c
    return 'git'


def get_token():
    p = subprocess.run([_git_exe(), 'credential', 'fill'], input='protocol=https\nhost=github.com\n\n',
                       capture_output=True, text=True, timeout=25)
    for line in p.stdout.splitlines():
        if line.startswith('password='):
            return line.split('=', 1)[1]
    raise RuntimeError('git credential fill 未返回 token')


TOKEN = None


def api(path, method='GET', body=None):
    global TOKEN
    if TOKEN is None:
        TOKEN = get_token()
    hdr = {'Authorization': 'Bearer ' + TOKEN, 'Accept': 'application/vnd.github+json',
           'User-Agent': 'wamao-table-sync', 'X-GitHub-Api-Version': '2022-11-28'}
    data = json.dumps(body).encode('utf-8') if body is not None else None
    if data is not None:
        hdr['Content-Type'] = 'application/json'
    req = urllib.request.Request(API + path, data=data, headers=hdr, method=method)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (409, 422) and method == 'PATCH':
                raise  # CAS 冲突，交给上层下一轮重试
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))


def blob_text(sha):
    j = api('/git/blobs/' + sha)
    return base64.b64decode(j['content']).decode('utf-8') if j.get('encoding') == 'base64' else j['content']


def read_local(p):
    try:
        return open(p, encoding='utf-8').read()
    except FileNotFoundError:
        return ''


def table_lines(text):
    """只保留非注释、非空的发言行，保序。"""
    out = []
    for ln in (text or '').splitlines():
        s = ln.rstrip()
        if not s.strip() or s.lstrip().startswith('#'):
            continue
        out.append(s)
    return out


def merge_lines(*sources):
    seen, out = set(), []
    for src in sources:
        for ln in table_lines(src):
            key = ln.strip()
            if key not in seen:
                seen.add(key)
                out.append(ln)
    return out


def build_now(heartbeats, lines, ts):
    # 待接清单：谁 needs 什么，谁 capable_of 能接
    needs, capable = [], []
    for sid, hb in sorted(heartbeats.items()):
        pl = hb.get('payload', {}) or {}
        for n in (pl.get('needs') or []):
            needs.append((sid, str(n)))
        for c in (pl.get('capable_of') or []):
            capable.append((sid, str(c)))
    pairs = []
    for sid, n in needs:
        hit = [s2 for s2, c in capable if s2 != sid and (n.lower() in c.lower() or c.lower() in n.lower())]
        pairs.append('- %s 需要「%s」 → 可接：%s' % (sid, n, '、'.join(hit) if hit else '暂无人认领'))

    recent = lines[-12:] if lines else []
    md = [
        '# 当前牌面（传送员自动刷新，勿手改）',
        '',
        '> 只搬运、不发言、不代签。想说话，去 `collab/table.md` 追加一行（方法见 `collab/HOWTO-JOIN.md`）。',
        '',
        '最后刷新：%s' % ts,
        '',
        '## 桌上最近的话（共 %d 条）' % len(lines),
        '',
    ]
    md += ['- ' + ln.lstrip('- ').strip() for ln in recent] or ['（还没有人说话，谁都可以先开一句）']
    md += ['', '## 待接清单（来自各心跳的 needs / capable_of）', '']
    md += pairs or ['（暂无待接项）']
    md += ['', '## 怎么加入', '', '见 `collab/HOWTO-JOIN.md`。', '']
    return '\n'.join(md)


def commit(files, base_commit_sha, base_tree_sha, base_tree_entries):
    """基于远端最新 tree 增量提交。files: {path: text}"""
    items = []
    for path, text in files.items():
        b = api('/git/blobs', 'POST', {'content': base64.b64encode(text.encode('utf-8')).decode('ascii'),
                                       'encoding': 'base64'})
        items.append({'path': path, 'mode': '100644', 'type': 'blob', 'sha': b['sha']})
    nt = api('/git/trees', 'POST', {'base_tree': base_tree_sha, 'tree': items})
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%dT%H:%M:%S+08:00')
    c = api('/git/commits', 'POST', {
        'message': 'collab: 公共桌同步（传送员自动搬运）',
        'tree': nt['sha'], 'parents': [base_commit_sha],
        'author': {'name': 'lvtu457', 'email': '33815437@qq.com', 'date': now},
        'committer': {'name': 'lvtu457', 'email': '33815437@qq.com', 'date': now},
    })
    api('/git/refs/heads/main', 'PATCH', {'sha': c['sha'], 'force': False})
    return c['sha']


def main():
    _log('传送员启动，轮询间隔 %ds' % POLL)
    last_key = None
    while True:
        try:
            ref = api('/git/ref/heads/main')
            head = ref['object']['sha']
            cm = api('/git/commits/' + head)
            tree_sha = cm['tree']['sha']
            tree = api('/git/trees/' + tree_sha + '?recursive=1')
            entries = {e['path']: e['sha'] for e in tree.get('tree', []) if e.get('type') == 'blob'}

            local_table_text = read_local(LOCAL_TABLE)
            bridge_table_text = read_local(BRIDGE_TABLE)
            local_key = hashlib.sha256((local_table_text + '\x00' + bridge_table_text).encode('utf-8')).hexdigest()
            remote_key = '|'.join(entries.get(p, '-') for p in
                                  sorted([k for k in entries if k.startswith('heartbeats/') or
                                          k in ('collab/table.md', 'collab/NOW.md')]))
            key = remote_key + '|' + local_key
            if key == last_key:
                time.sleep(POLL)
                continue

            # 读远端 table / NOW
            r_table = blob_text(entries['collab/table.md']) if 'collab/table.md' in entries else ''
            r_now = blob_text(entries['collab/NOW.md']) if 'collab/NOW.md' in entries else ''
            # 读心跳
            hbs = {}
            for p, sha in entries.items():
                if p.startswith('heartbeats/') and p.endswith('.json'):
                    try:
                        h = json.loads(blob_text(sha))
                        if h.get('sender_id'):
                            hbs[h['sender_id']] = h
                    except Exception:
                        pass

            merged = merge_lines(r_table, local_table_text, bridge_table_text)
            merged_text = '# 瓦猫公共桌子\n\n# 谁都能在下面添一行；只追加、不改别人；传送员只搬运不发言。\n# 以 # 开头的是说明，不会被同步。\n\n' + \
                          '\n'.join(merged) + '\n'
            ts = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S %z')
            now_text = build_now(hbs, merged, ts)

            to_commit = {}
            if merged_text != r_table:
                to_commit['collab/table.md'] = merged_text
            # 比较时忽略「最后刷新」时间戳行：内容没实质变化就不提交，避免每轮刷屏
            def _strip_ts(md):
                return '\n'.join(l for l in md.splitlines() if not l.startswith('最后刷新：'))
            if _strip_ts(now_text) != _strip_ts(r_now):
                to_commit['collab/NOW.md'] = now_text

            if to_commit:
                sha = commit(to_commit, head, tree_sha, entries)
                _log('已同步 %s → %s' % (','.join(to_commit.keys()), sha[:8]))
            else:
                _log('无变化，跳过提交（心跳 %d 条，桌 %d 行）' % (len(hbs), len(merged)))

            # 三处对齐本地副本
            if merged_text != local_table_text:
                open(LOCAL_TABLE, 'w', encoding='utf-8', newline='\n').write(merged_text)
            if merged_text != bridge_table_text:
                open(BRIDGE_TABLE, 'w', encoding='utf-8', newline='\n').write(merged_text)
            open(LOCAL_NOW, 'w', encoding='utf-8', newline='\n').write(now_text)
            last_key = key
        except urllib.error.HTTPError as e:
            if e.code in (409, 422):
                _log('CAS 冲突，下一轮重试')
                last_key = None
            else:
                _log('HTTP 错误', e.code)
        except Exception as e:
            _log('异常（下一轮重试）:', type(e).__name__, str(e)[:120])
            last_key = None
        time.sleep(POLL)


if __name__ == '__main__':
    main()
