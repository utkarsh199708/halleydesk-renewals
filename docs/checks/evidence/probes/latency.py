"""R2-1 re-check: per-turn time over 30 questions in one chat, taps after, and /healthz blocking while a turn runs."""
import sys, time, threading, statistics
sys.path.insert(0, '/tmp/claude-0/rr11/h')
from client import C, outs
c = C(sys.argv[1]); n = int(sys.argv[2]) if len(sys.argv) > 2 else 30
c.reset(); ids = c.ids(); R = ids['Rohan Mehta']; N = ids['Nikhil Fixture']
c.remind(R)
t0 = time.monotonic(); c.say(R, 'button', 'see_options'); print(f"tap see_options at start: {time.monotonic() - t0:.2f} s")
qs = ["why is SBI General cheaper, what do I lose?", "which one should I take?", "what is my NCB now?", "can you give me a discount?"]
health = []; stop = threading.Event()
def poll():
    h = C(sys.argv[1])
    while not stop.is_set():
        t = time.monotonic(); h.j("GET", "/healthz"); health.append(time.monotonic() - t); time.sleep(0.2)
th = threading.Thread(target=poll); th.start()
for i in range(1, n + 1):
    t = time.monotonic(); st, s = c.say(R, 'text', qs[(i - 1) % 4]); dt = time.monotonic() - t
    if i in (1, 5, 10, 15, 20, 25, 30) or i == n: print(f"question {i:>2}: {dt:5.2f} s (status {st})")
for tap in ('compare', 'help_me_choose'):
    t = time.monotonic(); st, s = c.say(R, 'list' if tap == 'compare' else 'list', tap); print(f"tap {tap} after {n} questions: {time.monotonic() - t:.2f} s (status {st})")
t = time.monotonic(); c.say(N, 'button', 'see_options'); print(f"another owner's first tap (Nikhil see_options): {time.monotonic() - t:.2f} s")
stop.set(); th.join()
print(f"/healthz while the chat ran: {len(health)} polls, median {statistics.median(health):.2f} s, max {max(health):.2f} s")
