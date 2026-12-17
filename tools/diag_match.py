"""诊断某条配置为什么没被打勾：把「我们的匹配逻辑看到了什么」全打出来。

用法： .venv\\Scripts\\python.exe -X utf8 tools\\diag_match.py          （查配置里所有条目）
      .venv\\Scripts\\python.exe -X utf8 tools\\diag_match.py 微信       （只查名字里带这个的）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from naiwa.config import Store  # noqa: E402
from naiwa.proclaunch import ProcessIndex, _snapshot_processes  # noqa: E402

only = sys.argv[1] if len(sys.argv) > 1 else ""
store = Store()
index = ProcessIndex()
index.refresh()

items = [i for i in store.items if not only or only.lower() in i.name.lower()]
if not items:
    print("配置里没有匹配的条目，现有：", [i.name for i in store.items])

for item in items:
    print(f"\n=== {item.name} ===")
    print(f"  kind={item.kind}  match_by={item.match_by}")
    print(f"  target   = {item.target}")
    print(f"  exe_path = {item.exe_path}")
    print(f"  path_key = {item.path_key!r}")
    print(f"  exe_name = {item.exe_name!r}")
    hits = index.matching(item)
    print(f"  匹配到 {len(hits)} 个进程：")
    for p in hits:
        print(f"     pid={p.pid} name={p.name!r} path={p.path!r}")

print("\n=== 机器上所有疑似微信/QQ/Steam/浏览器的进程（含读不到路径的）===")
KEYS = ("weixin", "wechat", "qq", "steam", "crash", "wechatapp", "xwechat")
for p in _snapshot_processes():
    if any(k in p.name for k in KEYS):
        flag = "" if p.path else "   <-- 路径读不到（提权进程常见）"
        print(f"  pid={p.pid:6d} {p.name:28s} {p.path}{flag}")
