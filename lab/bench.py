import os, sys, time, statistics as st, tempfile, pathlib
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import conftest
import anthropic, httpx2 as httpx
import test_brain as T
from sigi import brain as B
B.overlay = T.Any(); B.ui = T.Any(); B.apps = T.Any()
B.CFG.update(anthropic_api_key="x", daily_cap=100)
B.Spend.FILE = pathlib.Path(tempfile.mkdtemp()) / "s"; B.SPEND = B.Spend()
left, blk, act, dn = [], [], [], []
def plan(n):
    left.append(time.perf_counter())
    if n % 2:
        for c in T.sse([T.tool("left_click", {"coordinate": [600, 300]})], n):
            if b"content_block_stop" in c: blk.append(time.perf_counter())
            yield c
    else:
        yield from T.sse([T.say("OK")], n)
b = B.Brain()
b.client = anthropic.Anthropic(api_key="x", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(T.Server([plan] * 200))))
real, send = B.screen.act, B.screen.pc.send
B.screen.act = lambda n, x: (act.append(time.perf_counter()), real(n, x))[1]
B.screen.pc.send = lambda *a: (dn.append(time.perf_counter()), send(*a))[1]
out, gap, mouse, again = [], [], [], []
for i in range(20):
    b.forget()
    for l in (left, blk, act, dn): l.clear()
    if hasattr(b, "look"): b.look()
    time.sleep(.5)
    t = time.perf_counter(); b.ask("תלחץ שם")
    out.append((left[0] - t) * 1000); gap.append((act[0] - blk[0]) * 1000); mouse.append((dn[0] - blk[0]) * 1000); again.append((left[1] - blk[0]) * 1000)
f = lambda v: "%.0f (max %.0f)" % (st.median(v), max(v))
print("BENCH", sys.argv[2], "picture", B.screen.view, "| text->request", f(out), "| block->action", f(gap), "| block->mouse", f(mouse), "| block->next request", f(again), flush=True)
os._exit(0)
