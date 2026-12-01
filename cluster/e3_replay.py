#!/usr/bin/env python3
"""The controller of an E3 auto run, replayed offline: exactly, or in a closed loop.

    python cluster/e3_replay.py DIR [--closed] [--lazy-off] [--lazy-requests] [--timers-off] [--no-bursts] [--code PATH]

DIR is an E3 directory (cluster/results/e3_<job id>). Every input comes from
it: the auto run's manager.log (the consults, and the grid lines with the
ceiling and the slots held), segments.jsonl (segments, transitions, satellite
grants), decisions.jsonl (the controller's records), each segment's monitor
windows and the CPU peer's status (the box), settings.json (the exchanges)
and the static run (its wall).

exact (the default): every consult manager.log records goes through
mscouple.controller with the telemetry and segment records the run's
controller had then and the arguments the run's manager passed; each
decision is compared with the run's (its decision record, else the reason
the log gives). With the code the run ran, every decision matches; with
later code, the first difference shows where that code would have left the
run's path. The node counts a candidate beyond the slots held would run on
are the manager's as far as the log shows them: the hosts held at their own
sizes plus the nodes of the run's next grant (Run.nodes_held). With code
from 2026-10-30 on, each consult also gets the manager's per-host finding
(slow_cores: the hosts the CPU peer ran on that the segment before did not,
against those both ran on, from the per-host timers of the windows the
consult sees); the closed loop passes none (its modelled windows carry no
host of a count the run never ran). With code from 2026-11-05 on
(manager.saving_after_acquisition), the check after a growth's acquisition
lowers the saving's lower bound by what the windows of the acquisition ran
faster than the step the decision took; each growth of the run that
acquired slots is listed with what that check decides on the run's own
record and the windows up to the cycle it read before placing the stop (a
what-if for a run of earlier code).

closed (--closed): a closed loop on the code: the controller decides at the
manager's consult schedule (from the second window of a segment, backing off
x2 up to 64 windows after a converged stationary hold) on the windows written
so far, the start-up segment replayed as the run had it. A count the run
measured replays its recorded windows, relabelled in cycles (cycled from its
eleventh window when the segment runs longer); a count it never ran replays
the run's last segment, its bursts as a measured count replays them (at the
median under --no-bursts, as a measured count's; before 2026-11-02 always at
the median, which favoured a modelled count over a measured one), with the
CPU peer's active service scaled by the controller's last fit md(n) = a/n + b
and the cycle never below the accelerator's busy time and its own receive
work (the CPU peer waits the rest at the barrier; below the template's count
its added service first takes its own wait beyond the handoff the
accelerator waits too; both since 2026-11-02), its Pair and Neigh timers scaled by the template's count over n
and its Comm timer taking what md(n) leaves beside the template's rest: a
model estimate, the run's own a/n + b, not the timer split. A replacement
of hosts a comm excess blamed is refused (the replay has no telemetry of
other hosts), as job 13's manager refused it, after the manager's blame of
the hosts the boundary added (a comm_excess event, every added host: no
class information). A pick above the
slots held waits for a satellite while the run goes on at the count running
(the run's acquisitions in order, then their median); the grant is the slots
asked, on whole nodes of node_slots, and the manager's node counts price each
candidate (nodes_for); after it the saving's lower bound must still repay
the transition over the exchanges left, lowered as the manager of the code
lowers it by the windows of the acquisition. A boundary costs the run's own transition onto that
node count (its whole launch overhead for a count it measured there), else
the controller's extrapolation plus 0.6 s; the stop lies two windows and two
cycles past the cycle read after the decision, as the manager places it.
Prints the path, each decision and the wall time against the static run's,
and the counts whose telemetry is modelled.

--lazy-off: the controller with Policy(lazy=False). --lazy-requests: with
Policy(lazy_requests=True), a request for slots beyond those held waiting
for the lazy gate as it did until 2026-11-19 (code from that day on; a no-op
with earlier code, which always waited). --timers-off: with
Policy(timers=False), the a/n + b family in place of the timer split
(code from 2026-10-25 on). --no-bursts: in the
closed loop, a measured count's windows farther than the CUSUM's decision
interval from its median (a burst on a node) replaced by its median window,
and the template a modelled count is built from alike; a segment's launch
overhead stays what its recorded windows leave of its wall time.
--code PATH: mscouple imported from PATH, a checkout of another commit (git
worktree add PATH <commit>), to replay the code a run ran with.

Values to read, nothing judged. Standard library and the repository's
mscouple package only; nothing is written beside DIR.
"""

import argparse
import inspect
import json
import math
import pathlib
import re
import statistics
import sys
import tempfile

STAMP = r"^\[manager [\d:.]+\] "
SEGMENT = re.compile(STAMP + r"segment (\d+): (\S+) ranks (\d+), window (\d+)")
GRID = re.compile(STAMP + r"grid candidates for \S+ up to (\d+) ranks: .* (\d+) held, node (\d+) slots\)$")
CONSULT = re.compile(STAMP + r"window (\d+), cycle (\d+): (.*)$")
GRANT = re.compile(STAMP + r"grow: satellite (\d+) running on \S+ \(\+\d+ slots, [^:]+: ([^)]*)\)")
RELEASED = re.compile(STAMP + r"segment \d+: satellite ([\d, ]+) \(.*\) released at this boundary")
LEFT = re.compile(STAMP + r"segment \d+: (\S+(?:, \S+)*) left satellite (\d+) at this boundary")
FIELDS = ("pick", "predicted_gain_s", "required_gain_s", "regret_s", "quantile", "deferred_s")
FIRST_CONSULT, BACKOFF_MAX, LAUNCH_EXTRA_S, GAP_S = 2, 64, 0.6, 0.05


def jsonl(path):
    try:
        return [json.loads(line) for line in pathlib.Path(path).read_text().splitlines() if line.strip()]
    except OSError:
        return []


def log_reason(text):
    """The controller's reason inside a manager log line, None when the line carries none."""
    for prefix in ("hold (", "telemetry not yet stationary; the null relaunch waits ("):
        if text.startswith(prefix):
            body = re.sub(r"; next consult in \d+ windows$", "", text[len(prefix):])
            body = body[:-1] if body.endswith(")") else body
            return body.split("; after the ")[0].split("; the job's end or a satellite's")[0]
    if text.startswith("null relaunch"):
        return None
    return re.split(r"; stop at cycle \d+ |; only \d+ cycles remain, hold$", text)[0]


def logged_choice(text, n):
    """The count a manager log line says the run went on with: the next ranks of a boundary, else n."""
    m = re.search(r"next ranks (\d+)$", text)
    return int(m.group(1)) if m and not text.startswith("null relaunch") else n


def same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)
    return a == b


class Run:
    """An E3 auto run as its files record it."""

    def __init__(self, d, grid):
        self.dir, auto = d, d / "auto"
        self.exchanges = int(json.loads((d / "settings.json").read_text())["exchanges"])
        # GPU-node growth (mscouple 2026-12-01): the malleable peer ran on GPUs, its controller built
        # accelerated (its LAMMPS timers unread); recorded in run.json, absent for every earlier run
        try:
            state = json.loads((auto / "run.json").read_text())
        except (OSError, ValueError):
            state = {}
        self.accelerated = bool(state.get("gpu_growth"))
        self.events = jsonl(auto / "segments.jsonl")
        self.segments = {r["segment"]: r for r in self.events if not r.get("event") and "segment" in r}
        self.transitions = {r["segment"]: r for r in self.events if r.get("event") == "transition"}
        self.decisions = jsonl(auto / "decisions.jsonl")
        self.plan, self.cpu, ceiling, held, null = [], None, None, None, True
        # the satellites granted in log order ({job, hosts: [(host, slots)]}), the jobs a replacement
        # released and the (job, host) pairs one shrank away (from 2026-10-30): the hosts each consult's
        # manager held, and the next grant
        self.grants, released, left = [], set(), set()
        for line in (auto / "manager.log").read_text().splitlines():
            m = SEGMENT.match(line)
            if m:
                seg, self.cpu = int(m.group(1)), m.group(2)
                continue
            m = GRANT.match(line)
            if m:
                hosts = [part.rsplit(" ", 1) for part in m.group(2).split(", ")]
                self.grants.append(dict(job=m.group(1), hosts=[(h, int(s)) for h, s in hosts]))
                continue
            m = RELEASED.match(line)
            if m:
                released |= {job.strip() for job in m.group(1).split(",")}
                continue
            m = LEFT.match(line)
            if m:
                left |= {(m.group(2), host) for host in m.group(1).split(", ")}
                continue
            m = GRID.match(line)
            if m:
                ceiling, held, self.node_slots = int(m.group(1)), int(m.group(2)), int(m.group(3))
                continue
            m = CONSULT.match(line)
            if m and "; blamed: " not in m.group(3):
                # a comm excess's blame is logged at its consult's window before the replacement's
                # acquisition, and the consult's line (its stop) after it
                text = m.group(3)
                self.plan.append(dict(seg=seg, window=int(m.group(1)), cycle=int(m.group(2)), text=text,
                                      ceiling=ceiling, held=held, null=null, grants=len(self.grants),
                                      released=frozenset(released), left=frozenset(left)))
                if text.startswith("null relaunch at the same rank count"):
                    null = False
        self.acc = next(k for k in self.segments[0]["ranks"] if k != self.cpu)
        status = json.loads((auto / "seg00" / f"{self.cpu}.status.json").read_text())
        pinned = tuple((list(status.get("processors_pinned") or []) + [None] * 3)[:3])
        self.lengths = grid.box_lengths(status["box"])
        self.cutoff, self.pinned = float(status["ghost_cutoff"]), pinned
        self.periodic = tuple(status["box"].get("periodic") or (True, True, True))
        self.dimension = 2 if status.get("dimension") == 2 else 3
        self.geometry = {"box": list(self.lengths), "ghost_cutoff": self.cutoff, "processors_pinned": list(pinned),
                         "periodic": list(self.periodic), "dimension": self.dimension}
        self._grid, self._candidates = grid, {}
        static = [r for r in jsonl(d / "static" / "segments.jsonl") if not r.get("event")]
        self.static_wall = (max(r["t_mpirun_exit"] for r in static) - min(r["t_launch"] for r in static)
                            if static else None)

    def candidates(self, ceiling, held):
        key = (ceiling, held)
        if key not in self._candidates:
            self._candidates[key] = sorted({int(c) for c in self._grid.candidates(
                ceiling, self.lengths, self.cutoff, pinned=self.pinned, node_slots=self.node_slots, min_ranks=1,
                held_ranks=held, periodic=self.periodic, dimension=self.dimension)})
        return self._candidates[key]

    def grid_counts(self, ceiling):
        """Every grid-good count up to ceiling, without the node bands (Manager.grid_counts, 2026-11-02)."""
        key = ("all", ceiling)
        if key not in self._candidates:
            self._candidates[key] = sorted({int(c) for c in self._grid.candidates(
                ceiling, self.lengths, self.cutoff, pinned=self.pinned, node_slots=None, min_ranks=1,
                periodic=self.periodic, dimension=self.dimension)})
        return self._candidates[key]

    def ranks(self, seg):
        return int(self.segments[seg]["ranks"][self.cpu])

    def nodes_held(self, c, counts, nodes):
        """{count: node count} as the manager passed it at consult c (Manager.nodes_for): a count the
        slots held place fills the held hosts in launch order (the first at the slots the first grid
        line names, the satellites at their own sizes); a count the run's next grant covers adds that
        grant's nodes (the pool's plan as it was realized); a count beyond, whose plan the log does not
        record, the segment's nodes plus one per node_slots (the rule before the mapping). None when
        the grants logged do not add up to the slots held. A growth consult's line follows the
        acquisition it decided, so its own grant may already be counted."""
        base = next((p["held"] for p in self.plan if p["held"] is not None), None)
        held = c["held"]
        if base is None or held is None:
            return None
        for k in (c["grants"], c["grants"] - 1):
            caps = [base] + [s for g in self.grants[:max(k, 0)] if g["job"] not in c["released"]
                             for h, s in g["hosts"] if (g["job"], h) not in c["left"]]
            if sum(caps) == held:
                break
        else:
            return None
        later = self.grants[k]["hosts"] if 0 <= k < len(self.grants) else []
        out = {}
        for m in counts:
            if m <= held:
                filled, placed = 0, 0
                for cap in caps:
                    filled, placed = filled + 1, placed + cap
                    if placed >= m:
                        break
                out[m] = max(filled, 1)
            elif later and m - held <= sum(s for _, s in later):
                out[m] = len(caps) + len(later)
            else:
                out[m] = nodes + -(-(m - held) // self.node_slots)
        return out

    def windows(self, seg):
        d = self.dir / "auto" / f"seg{seg:02d}"
        acc = {w["cycle_start"]: w for w in jsonl(d / f"{self.acc}_monitor.jsonl")}
        return [(w, acc[w["cycle_start"]]) for w in jsonl(d / f"{self.cpu}_monitor.jsonl") if w["cycle_start"] in acc]

    def bound_acquisition(self, C):
        """The acquisition the manager passed before any grant: the pool's bound its records name."""
        for r in self.decisions:
            if r.get("acquisition_source") == "bound" and r.get("acquisition_s"):
                return float(r["acquisition_s"])
        return C.ACQUISITION_BOUND_S

    def record_of_consult(self):
        """{consult index: decision record}: a record covers its `consults` consults, the last its own."""
        index, out = -1, {}
        for r in self.decisions:
            if r.get("action") == "replaced":
                continue        # written at the boundary that replaced blamed hosts (replace_hosts), no consult
            index += int(r.get("consults") or 1)
            out[index] = r
        return out


# -- exact ----------------------------------------------------------------------------------------

def exact(run, C, M, policy):
    records = run.record_of_consult()
    bound = run.bound_acquisition(C)
    # the node counts as the manager of the code passed them: per candidate (since 2026-10-20), or the
    # segment's nodes plus one, a boundary that adds one node's slots
    mapping = "{count: node count}" in (C.Controller.consult.__doc__ or "")
    # slower cores among the hosts a segment added, as the manager of the code passed them (since
    # 2026-10-30, Manager.slow_core_finding): the hosts the CPU peer ran on that the segment before did
    # not, against those both ran on, from the per-host timers of the windows revealed
    slow_cores = "slow_hosts" in inspect.signature(C.Controller.consult).parameters and hasattr(M, "slow_cores")
    # every grid-good count, from which a growth stops at the balance count (since 2026-11-02,
    # Manager.grid_counts)
    grids = "grid_counts" in inspect.signature(C.Controller.consult).parameters
    # the saving's lower bound once the windows of a growth's acquisition are read (since 2026-11-05)
    after_acquisition = getattr(M, "saving_after_acquisition", None)

    def hosts_of(seg):
        return {str(h).split(".", 1)[0] for h in ((run.segments.get(seg) or {}).get("hosts") or {}).get(run.cpu, {})}
    compared, decided, numbers, acquired = 0, [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp)
        ctl = C.Controller(run_dir=out, cpu_peer=run.cpu, acc_peer=run.acc, min_ranks=1, policy=policy,
                           **({"accelerated": True} if run.accelerated else {}))
        written, revealed, cache = {}, 0, {}

        def reveal(seg, count):
            if seg not in cache:
                cache[seg] = run.windows(seg)
                (out / f"seg{seg:02d}").mkdir(exist_ok=True)
                written[seg] = 0
            wins = cache[seg]
            count = min(count, len(wins))
            if count > written[seg]:
                d = out / f"seg{seg:02d}"
                with open(d / f"{run.cpu}_monitor.jsonl", "a") as md, open(d / f"{run.acc}_monitor.jsonl", "a") as acc:
                    for a, b in wins[written[seg]:count]:
                        md.write(json.dumps(a) + "\n")
                        acc.write(json.dumps(b) + "\n")
                written[seg] = count

        replaced = {r["segment"] for r in run.events if r.get("event") == "replaced"}
        for i, c in enumerate(run.plan):
            seg = c["seg"]
            if seg - 1 in replaced:
                # the boundary after seg - 1 relaunched the count on replacement hosts (finish_replacement)
                replaced.discard(seg - 1)
                ctl.replace_hosts(out / f"seg{seg - 1:02d}")
            if seg > 0:
                reveal(seg - 1, 1 << 30)
                upto = max((k for k, r in enumerate(run.events)
                            if r.get("event") == "transition" and r.get("segment") == seg), default=revealed - 1)
                if upto + 1 > revealed:
                    with open(out / "segments.jsonl", "a") as h:
                        for r in run.events[revealed:upto + 1]:
                            h.write(json.dumps(r) + "\n")
                    revealed = upto + 1
            # the manager's events inside the segment before this consult: a blame's comm_excess event,
            # written after the consult at its window, and the grow events of its replacement
            while revealed < len(run.events):
                r = run.events[revealed]
                blame = (r.get("event") == "comm_excess" and r.get("segment") == seg
                         and int(r.get("window") or 0) < c["window"])
                if not (blame or (r.get("event") == "grow" and r.get("replacement") and revealed > 0
                                  and run.events[revealed - 1].get("event") in ("comm_excess", "grow"))):
                    break
                with open(out / "segments.jsonl", "a") as h:
                    h.write(json.dumps(r) + "\n")
                revealed += 1
            rec = records.get(i)
            reveal(seg, int(rec["windows"]) if rec and rec.get("windows") else c["window"])
            n = run.ranks(seg)
            grants = [g for g in run.events[:revealed] if g.get("event") == "grow" and g.get("gained_slots")]
            acquisition = max((float(g["acquisition_s"]) for g in grants), default=bound)
            move = run.transitions.get(seg)
            cands = [n] if c["null"] else run.candidates(c["ceiling"], c["held"])
            nodes = int(run.segments.get(seg, {}).get("nodes") or 1)
            mapped = run.nodes_held(c, cands, nodes) if mapping else None
            extra = {"grid_counts": run.grid_counts(c["ceiling"])} if grids else {}
            if slow_cores and seg > 0:
                added, both = sorted(hosts_of(seg) - hosts_of(seg - 1)), sorted(hosts_of(seg) & hosts_of(seg - 1))
                if added:
                    rows = [a for a, _ in cache[seg][:written[seg]]]
                    extra["slow_hosts"] = M.slow_cores(M.host_solver(rows), added, both)
            result = ctl.consult(
                segment_dir=out / f"seg{seg:02d}", current_ranks=n, applied_ranks=n,
                remaining_cycles=int(rec["remaining_cycles"]) if rec else max(run.exchanges - c["cycle"], 0),
                held_ceiling=c["held"], reachable_ceiling=c["ceiling"], candidates=cands,
                transition_cost_s=move["cost_s"] if move else None,
                transition_cost_source="measured" if move else "prior", segment_index=seg,
                geometry=dict(run.geometry), node_slots=run.node_slots,
                new_nodes=mapped if mapped is not None else nodes + 1,
                launch_path="hostfile-ssh", acquisition_s=acquisition, **extra)
            if result["action"] == "replace" and "the measurement stands" in c["text"]:
                # the run's manager could not replace the blamed hosts (replacement_ready)
                ctl.replacement_refused(out / f"seg{seg:02d}")
            compared += 1
            if rec:
                got = dict(result["record"], action=result["action"], choice=result["choice"])
                bad = {k: (rec[k], got.get(k)) for k in ("action", "choice") + FIELDS
                       if k in rec and not same(rec[k], got.get(k))}
                moved = "action" in bad or "choice" in bad
            else:
                want = log_reason(c["text"])
                bad = {"reason": (want, result["reason"])} if want is not None and result["reason"] != want else {}
                moved = logged_choice(c["text"], n) != result["choice"]
                if moved:
                    bad["choice"] = (logged_choice(c["text"], n), result["choice"])
            if bad:
                (decided if moved else numbers).append((c, bad))
            fresh = re.search(r"\(cycle (\d+) read", c["text"])
            if (after_acquisition is not None and rec and fresh and "; blamed: " not in c["text"]
                    and logged_choice(c["text"], n) > (c["held"] or 0)):
                # a growth that acquired slots: the check after its acquisition, on the run's record
                fresh = int(fresh.group(1))
                meanwhile = [a["cycle_ms_mean"] for a, _ in cache[seg] if c["cycle"] < a["cycle_start"]
                             and a["cycle_end"] <= fresh]
                bound = after_acquisition(rec.get("lcb_saving_ms"), rec.get("t_current_ms"), meanwhile)
                acquired.append((c, n, logged_choice(c["text"], n), rec, meanwhile, bound, run.exchanges - fresh))
    print(f"exact replay: {compared} consults ({len(records)} with a decision record): "
          f"{compared - len(decided) - len(numbers)} decide as the run did, {len(numbers)} decide the same with "
          f"other numbers (the consult saw a window more or less), {len(decided)} decide otherwise")
    if decided:
        print("  the first consult that decides otherwise is where this code leaves the run's path; the later "
              "ones follow the run's path still (a shadow)")
    if acquired:
        print(f"the check after each growth's acquisition, as this code makes it, on the run's records "
              f"({len(acquired)}):")
        for c, n, went, rec, meanwhile, bound, left in acquired:
            cost = rec.get("transition_cost_s")
            ran = (f"{len(meanwhile)} windows at {statistics.median(meanwhile):.2f} ms against the "
                   f"{rec['t_current_ms']:.2f} ms taken" if meanwhile and rec.get("t_current_ms") is not None
                   else "no window meanwhile")
            verdict = ("holds" if bound is not None and cost is not None and left * bound / 1000.0 <= cost
                       else "grows")
            print(f"  seg{c['seg']:02d} window {c['window']}, cycle {c['cycle']}: the run went {n} -> {went}; "
                  f"{ran}; lower bound {rec.get('lcb_saving_ms')} -> {bound if bound is None else round(bound, 3)} ms, "
                  f"over {left} exchanges {'' if bound is None else f'{left * bound / 1000.0:.1f} s '}against the "
                  f"{cost} s transition: {verdict}")
    for title, items in (("decides otherwise", decided), ("other numbers", numbers)):
        for c, what in items[:8]:
            print(f"  seg{c['seg']:02d} window {c['window']}, cycle {c['cycle']} {title}:")
            for k, (was, now) in what.items():
                print(f"    {k}: run {str(was)[:160]!r}")
                print(f"    {' ' * len(k)}  now {str(now)[:160]!r}")
        if len(items) > 8:
            print(f"  ... {len(items) - 8} more that {title.replace('decides', 'decide')}")
    return 0


# -- closed loop ----------------------------------------------------------------------------------

class Loop:
    def __init__(self, run, C, M, policy, no_bursts):
        self.run, self.C, self.M = run, C, M
        self.policy = policy
        self.sources = {}
        for seg in sorted(run.segments)[1:]:
            raw, rec, move = run.windows(seg), run.segments[seg], run.transitions.get(seg)
            if len(raw) < 3 or not move:
                continue
            # the launch overhead is the wall time the windows as recorded leave out, so
            # --no-bursts calms the replayed windows only, not the overhead (2026-11-02; before, a
            # calmed segment's bursts moved into its overhead)
            compute = sum(a["cycle_ms_mean"] * a["cycles"] for a, _ in raw) / 1000.0
            tail = (rec.get("stop_at_cycle") or run.exchanges) - raw[-1][0]["cycle_end"]
            compute += max(tail, 0) * raw[-1][0]["cycle_ms_mean"] / 1000.0
            wins = self.calm(raw) if no_bursts else raw
            n = run.ranks(seg)
            if n not in self.sources or len(wins) > len(self.sources[n]["windows"]):
                self.sources[n] = dict(windows=wins, cycles=wins[1][0]["cycles"], nodes=int(move.get("nodes") or 1),
                                       overhead=float(rec["wall_s"]) - compute, cost=float(move["cost_s"]))
        self.costs = {}
        for move in run.transitions.values():
            if move.get("launch_path") == "hostfile-ssh" or int(move.get("nodes") or 1) > 1:
                nodes = int(move.get("nodes") or 1)
                self.costs[nodes] = max(self.costs.get(nodes, 0.0), float(move["cost_s"]))
        last = max(run.segments)
        self.template_count = run.ranks(last)
        # a modelled count's windows keep their bursts as a measured count's do (calmed under
        # --no-bursts), so a code that ends on a count the run never ran is not credited with
        # the measured count's bursts (2026-11-02; job 16's 16.6 s gap of 238 against 242)
        self.template = (self.calm(run.windows(last)) if no_bursts else run.windows(last))[1:]
        fits = [r for r in run.decisions if (r.get("floor_fit") or {}).get("a_ms") is not None]
        self.fit = (fits[-1]["floor_fit"]["a_ms"], fits[-1]["floor_fit"]["b_ms"])
        grants = [float(g["acquisition_s"]) for g in run.events if g.get("event") == "grow" and g.get("gained_slots")]
        self.acquisitions = grants
        self.later = statistics.median(grants) if grants else run.bound_acquisition(C)
        self.bound = run.bound_acquisition(C)
        self.modelled = set()
        self.refused = 0           # replacements of blamed hosts the replay refused
        # the node counts as the manager of the code passes them: per candidate (since 2026-10-20), or the
        # nodes held plus one, a boundary that adds one node's slots
        self.mapping = "{count: node count}" in (C.Controller.consult.__doc__ or "")
        self.grids = "grid_counts" in inspect.signature(C.Controller.consult).parameters
        self.after_acquisition = getattr(M, "saving_after_acquisition", None)     # since 2026-11-05

    @staticmethod
    def calm(wins):
        """Windows with each one farther than CUSUM_H robust scatters from the median at the median window."""
        xs = [a["cycle_ms_mean"] for a, _ in wins]
        if len(xs) < 3:
            return list(wins)
        med = statistics.median(xs)
        mad = statistics.median(abs(x - med) for x in xs) * 1.4826
        if mad <= 0:
            return list(wins)
        middle = min(range(len(xs)), key=lambda k: abs(xs[k] - med))
        return [w if abs(w[0]["cycle_ms_mean"] - med) <= 7.03 * mad else wins[middle] for w in wins]

    def md(self, n):
        return self.fit[0] / n + self.fit[1]

    def synthetic(self, m):
        """The template with the CPU peer's active service scaled to md(m), the cycle never below the
        accelerator's busy time and its receive work (the CPU peer waits the rest at the barrier) and, below the template's
        count, longer only by what the CPU peer's wait beyond the handoff cannot take, and its timers split as
        the template's: Pair and Neigh scaled as equal cores share the same work (template count / m;
        the pair-work test reads Pair), the rest of the service held, and Comm taking what remains of
        md(m) (the timer split reads the three); where md(m) leaves less than the scaled work beside the
        rest (far below the template's count), the work takes what is left and Comm none."""
        f = self.md(m) / self.md(self.template_count)
        share = self.template_count / m
        out = []
        for a, b in self.template:
            a, b = dict(a), dict(b)
            active = a["cycle_ms_mean"] - a["barrier_ms_mean"]
            saving = active * (1.0 - f)
            if saving > 0:
                # the accelerator's wait goes, its receive work inside the barrier stays (service,
                # not waiting: 1.8 ms at 638 md ranks before 510500b0; 2026-11-02)
                delta = min(saving, max(b["barrier_ms_mean"] - (b.get("recv_ms_mean") or 0.0), 0.0))
            else:
                # fewer ranks than the template: the CPU peer's added service first takes its wait for
                # the accelerator beyond the handoff both peers wait (the accelerator's barrier), and
                # only the rest lengthens the cycle (2026-11-02; before, all of it did, which an
                # accelerator-bound template such as E3 job 19021762's 957 does not support: md waited
                # 0.81 ms there, the GPU 0.18 ms). A CPU-bound template has no such wait: as before.
                slack = max(a["barrier_ms_mean"] - b["barrier_ms_mean"], 0.0)
                delta = min(saving + slack, 0.0)
            a["cycle_ms_mean"] -= delta
            a["barrier_ms_mean"] += saving - delta
            b["cycle_ms_mean"] -= delta
            b["barrier_ms_mean"] -= delta
            a["solver_ms_max"] = a.get("solver_ms_max", 0.0) * f
            split = [a.get(f"timer_{k}_ms_mean") for k in ("pair", "neigh", "comm")]
            if all(isinstance(v, (int, float)) for v in split):
                rest = active - sum(split)
                room = max(active - saving - rest, 0.0)
                work = (split[0] + split[1]) * share
                scale = share * (min(1.0, room / work) if work > 0.0 else 1.0)
                for key in ("timer_pair_ms_mean", "timer_pair_ms_max", "timer_neigh_ms_mean", "timer_neigh_ms_max"):
                    if isinstance(a.get(key), (int, float)):
                        a[key] *= scale
                comm = max(room - a["timer_pair_ms_mean"] - a["timer_neigh_ms_mean"], 0.0)
                if isinstance(a.get("timer_comm_ms_max"), (int, float)) and split[2] > 0:
                    a["timer_comm_ms_max"] *= comm / split[2]
                a["timer_comm_ms_mean"] = comm
            else:
                for key in ("timer_pair_ms_mean", "timer_pair_ms_max"):
                    if isinstance(a.get(key), (int, float)):
                        a[key] = min(a[key] * share, a["cycle_ms_mean"])
            out.append((a, b))
        return out

    def nodes_for(self, caps, held, counts):
        out = {}
        for m in counts:
            if m <= held:
                filled, placed = 0, 0
                for cap in caps:
                    filled, placed = filled + 1, placed + cap
                    if placed >= m:
                        break
                out[m] = max(filled, 1)
            else:
                out[m] = len(caps) + -(-(m - held) // self.run.node_slots)
        return out

    def run_loop(self):
        run, C = self.run, self.C
        total = run.exchanges
        self.tmp = tempfile.TemporaryDirectory()
        out = pathlib.Path(self.tmp.name)
        ctl = C.Controller(run_dir=out, cpu_peer=run.cpu, acc_peer=run.acc, min_ranks=1, policy=self.policy,
                           **({"accelerated": True} if run.accelerated else {}))
        events = open(out / "segments.jsonl", "a")

        def record(r):
            events.write(json.dumps(r) + "\n")
            events.flush()

        hosts = {}                 # segment -> the CPU peer's hosts in the windows written (short names)

        def write(seg, a, b):
            d = out / f"seg{seg:02d}"
            d.mkdir(exist_ok=True)
            with open(d / f"{run.cpu}_monitor.jsonl", "a") as h:
                h.write(json.dumps(a) + "\n")
            with open(d / f"{run.acc}_monitor.jsonl", "a") as h:
                h.write(json.dumps(b) + "\n")
            hosts.setdefault(seg, set()).update(str(k).split(".", 1)[0] for k in a.get("solver_by_host") or {})

        # the start-up segment as recorded, its consults null-pending up to the null relaunch
        seg0 = [c for c in run.plan if c["seg"] == 0]
        last_window = max(c["window"] for c in seg0)
        wins0 = run.windows(0)
        for j, (a, b) in enumerate(wins0, start=1):
            write(0, a, b)
            if any(c["window"] == j for c in seg0):
                ceiling = next(c["ceiling"] for c in seg0)
                ctl.consult(segment_dir=out / "seg00", current_ranks=run.ranks(0), applied_ranks=run.ranks(0),
                            remaining_cycles=total - a["cycle_end"], held_ceiling=run.ranks(0),
                            reachable_ceiling=ceiling, candidates=[run.ranks(0)], segment_index=0,
                            geometry=dict(run.geometry), node_slots=run.node_slots)
            if j >= last_window:
                break
        for a, b in wins0[last_window:]:
            write(0, a, b)
        stop0 = int(run.segments[0]["stop_at_cycle"])
        segments = [dict(seg=0, n=run.ranks(0), nodes=1, start=1, stop=stop0, wall=float(run.segments[0]["wall_s"]))]
        record({"segment": 0, "ranks": {run.cpu: run.ranks(0), run.acc: 1}, "wall_s": segments[0]["wall"],
                "exchanges": stop0, "stop_at_cycle": stop0, "nodes": 1})
        n = held = run.ranks(1) if 1 in run.segments else run.ranks(0)
        caps, seg, prev, decisions = [held], 1, stop0, []
        acq_known, used = None, 0
        ceiling = max(c["ceiling"] for c in run.plan)
        last_cost, last_nodes, predicted = None, 1, None
        while True:
            nodes = self.nodes_for(caps, held, [n])[n]
            src = self.sources.get(n)
            if src is not None and src["nodes"] == nodes:
                wins, cycles, overhead, cost = src["windows"], src["cycles"], src["overhead"], src["cost"]
            else:
                if src is not None:
                    wins, cycles = src["windows"], src["cycles"]
                else:
                    self.modelled.add(n)
                    wins = self.synthetic(n)
                    cycles = self.M.derive_window(predicted or self.md(n))
                if nodes in self.costs:
                    cost = self.costs[nodes]
                elif last_cost is not None:
                    cost = C._extrapolated(last_cost, last_nodes, nodes, n)
                else:
                    cost = max(self.costs.values(), default=1.0)
                overhead = cost + LAUNCH_EXTRA_S
            record({"event": "transition", "segment": seg, "cost_s": cost, "nodes": nodes,
                    "launch_path": "batch" if nodes == 1 else "hostfile-ssh"})
            last_cost, last_nodes = cost, nodes
            ext = wins[10:] or wins

            def window(j):
                a, b = wins[j] if j < len(wins) else ext[(j - len(wins)) % len(ext)]
                a, b = dict(a), dict(b)
                for r in (a, b):
                    r.update(cycle_start=prev + 1 + j * cycles, cycle_end=prev + (j + 1) * cycles, cycles=cycles,
                             window=j)
                a["ranks"] = n
                return a, b

            j, consult_at, interval, stop, compute, decision = 0, FIRST_CONSULT, 1, None, 0.0, None
            while True:
                limit = total if stop is None else stop
                if prev + (j + 1) * cycles > limit:
                    a, _ = window(j)
                    compute += max(limit - (prev + j * cycles), 0) * a["cycle_ms_mean"] / 1000.0
                    break
                a, b = window(j)
                write(seg, a, b)
                compute += cycles * a["cycle_ms_mean"] / 1000.0
                j += 1
                if stop is not None or j < consult_at:
                    continue
                cycle = prev + j * cycles
                cands = run.candidates(ceiling, held)
                beyond = ceiling > held
                res = ctl.consult(
                    segment_dir=out / f"seg{seg:02d}", current_ranks=n, applied_ranks=n,
                    remaining_cycles=max(total - cycle, 0), held_ceiling=held, reachable_ceiling=ceiling,
                    candidates=cands, transition_cost_s=cost, transition_cost_source="measured", segment_index=seg,
                    geometry=dict(run.geometry), node_slots=run.node_slots,
                    new_nodes=self.nodes_for(caps, held, cands) if self.mapping else len(caps) + 1,
                    launch_path="hostfile-ssh" if beyond else None,
                    acquisition_s=(acq_known if acq_known is not None else self.bound) if beyond else None,
                    **({"grid_counts": run.grid_counts(ceiling)} if self.grids else {}))
                if res["action"] == "replace":
                    # the manager blames the hosts this boundary added (no class information here: all of
                    # them) and records a comm_excess event; the replay has no telemetry of other hosts at
                    # the count, so the replacement is refused, as job 13's manager refused it (the
                    # scheduler's spacing), and the measurement stands
                    added = hosts.get(seg, set()) - hosts.get(seg - 1, set())
                    if added:
                        record({"event": "comm_excess", "segment": seg, "blamed_hosts": sorted(added)})
                    ctl.replacement_refused(out / f"seg{seg:02d}")
                    self.refused += 1
                interval = min(2 * interval, BACKOFF_MAX) if res["converged"] and res["stationary"] else 1
                consult_at = j + interval
                choice = res["choice"]
                if choice == n or total - cycle < 2 * cycles + 1:
                    continue
                fresh, waited = cycle, 0.0
                if choice > held:
                    waited = self.acquisitions[used] if used < len(self.acquisitions) else self.later
                    used += 1
                    elapsed, k = 0.0, j
                    while prev + (k + 1) * cycles <= total:
                        a_k, _ = window(k)
                        step = cycles * a_k["cycle_ms_mean"] / 1000.0
                        if elapsed + step > waited:
                            break
                        elapsed, k = elapsed + step, k + 1
                    fresh = prev + k * cycles
                    record({"event": "grow", "wanted": choice, "gained_slots": choice - held, "held_ranks": choice,
                            "acquisition_s": waited})
                    acq_known = max(acq_known or 0.0, waited)
                    rec = res["record"]
                    lcb, price = rec.get("lcb_saving_ms"), rec.get("transition_cost_s")
                    if self.after_acquisition is not None:
                        lcb = self.after_acquisition(lcb, rec.get("t_current_ms"),
                                                     [window(i)[0]["cycle_ms_mean"] for i in range(j, k)])
                    if lcb is not None and price is not None and (total - fresh) * lcb / 1000.0 <= price:
                        while j < k:              # the slots go back; the run went on meanwhile
                            a, b = window(j)
                            write(seg, a, b)
                            compute += cycles * a["cycle_ms_mean"] / 1000.0
                            j += 1
                        consult_at = j + 1
                        continue
                stop = fresh + 2 * cycles + 2
                if stop > total:
                    stop = None
                    continue
                decision = dict(seg=seg, n=n, choice=choice, window=j, cycle=cycle, remaining=total - cycle,
                                acquisition=waited, stop=stop, reason=res["reason"])
                predicted = res.get("predicted_ms")
            end = stop if stop is not None else total
            segments.append(dict(seg=seg, n=n, nodes=nodes, start=prev + 1, stop=end, wall=overhead + compute))
            record({"segment": seg, "ranks": {run.cpu: n, run.acc: 1}, "wall_s": round(overhead + compute, 3),
                    "exchanges": end - prev, "stop_at_cycle": stop, "nodes": nodes})
            if decision is None:
                break
            decisions.append(decision)
            if decision["choice"] > held:
                rest = decision["choice"] - held
                caps += [run.node_slots] * (rest // run.node_slots) + ([rest % run.node_slots] if rest % run.node_slots else [])
                held = decision["choice"]
            n, prev, seg = decision["choice"], decision["stop"], seg + 1
        events.close()
        self.tmp.cleanup()
        return segments, decisions


def closed(run, C, M, policy, no_bursts):
    loop = Loop(run, C, M, policy, no_bursts)
    segments, decisions = loop.run_loop()
    wall = sum(s["wall"] for s in segments) + GAP_S * (len(segments) - 1)
    print(f"closed loop: {run.exchanges} exchanges; measured counts {sorted(loop.sources)}; acquisitions "
          f"{[round(a, 1) for a in loop.acquisitions]} s, then {loop.later:.1f} s; model md(n) = "
          f"{loop.fit[0]:.0f}/n + {loop.fit[1]:.2f} ms")
    print(f"  path {' -> '.join(str(s['n']) for s in segments)}")
    for d in decisions:
        print(f"  seg{d['seg']:02d} {d['n']} -> {d['choice']} at window {d['window']}, cycle {d['cycle']} "
              f"({d['remaining']} left)" + (f", satellite {d['acquisition']:.0f} s" if d["acquisition"] else "")
              + f", stop {d['stop']}: {d['reason'][:150]}")
    for s in segments:
        print(f"  seg{s['seg']:02d}: {s['n']:>4} md ranks on {s['nodes']} node(s), cycles {s['start']}-{s['stop']}, "
              f"wall {s['wall']:.1f} s" + (" (modelled telemetry)" if s["n"] in loop.modelled else ""))
    line = f"  wall {wall:.3f} s"     # to the millisecond: manuscript/replay_ablations.py reads it (a tenth rounded 624.52 to 624)
    if run.static_wall:
        line += f" against the static run's {run.static_wall:.1f} s: {run.static_wall / wall:.2f}x"
    print(line + (f"; modelled counts {sorted(loop.modelled)}" if loop.modelled else "; every count measured")
          + (f"; {loop.refused} replacement(s) of blamed hosts refused" if loop.refused else ""))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dir", type=pathlib.Path)
    parser.add_argument("--closed", action="store_true")
    parser.add_argument("--lazy-off", action="store_true")
    parser.add_argument("--lazy-requests", action="store_true")
    parser.add_argument("--timers-off", action="store_true")
    parser.add_argument("--no-bursts", action="store_true")
    parser.add_argument("--code", type=pathlib.Path)
    args = parser.parse_args(argv[1:])
    root = args.code or pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root.resolve()))
    from mscouple import controller as C, grid, manager as M    # noqa: E402  the code replayed
    run = Run(args.dir, grid)
    switches = dict(lazy=False) if args.lazy_off else {}
    if args.lazy_requests and hasattr(C.Policy, "lazy_requests"):
        switches["lazy_requests"] = True    # code before 2026-11-19 gated every request already
    if args.timers_off and hasattr(C.Policy, "timers"):
        switches["timers"] = False      # code before 2026-10-25 has no timer split to switch off
    policy = C.Policy(**switches) if switches else None
    print(f"{args.dir.name}: mscouple from {pathlib.Path(C.__file__).resolve().parent}"
          + (", lazy gate off" if args.lazy_off else "")
          + (", requests behind the lazy gate" if args.lazy_requests else "")
          + (", timer split off" if args.timers_off else ""))
    return closed(run, C, M, policy, args.no_bursts) if args.closed else exact(run, C, M, policy)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
