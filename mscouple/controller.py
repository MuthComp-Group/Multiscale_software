#!/usr/bin/env python3
"""Closed-loop CPU-rank decision for the next segment (REALLOCATION.md, Step 3; Gate B).

The mscouple manager holds one ``Controller`` for the run and consults it
in process after each telemetry window; the Couette experiment launcher
calls this file between segments (``SEGMENT_DECIDER``), a thin command
line around the same class. The objective is wall time in every mode, up
to the balance point: slots already held are free, so below it the
controller never gives up predicted speed to save ranks (pick tolerance
0), and a change inside them to a count not measured yet does not wait to
accrue regret (owner decision of 2026-10-08); past it, where the
accelerator sets the pace, growth stops, inside the slots held as beyond
them (owner, 2026-10-29; Decision, below); a count beyond the slots held
costs a transition onto new nodes, and
every change, growth or release, must be predicted faster by more than
the noise and repay its transition over the exchanges left. Ranks are
released only when fewer are predicted (and then verified) to be faster,
never to save resources; the one exception is the probe of a run that
holds a count no measurement lies below (design limit O1, below), which a
safety boundary makes at no boundary of its own.

Telemetry. A consult reads only the lines the two peers' monitor files
gained since its previous call, aligns the windows and drops the first
one after a launch (the post-restart transient). The steady windows since
the last regime change form the segment's regime (at most STATS_SPAN of
them); its operating point is the median cycle time and each peer's
median active service (cycle minus barrier), with a standard error from
the robust window scatter corrected for the measured lag-1
autocorrelation rho (n_eff = n (1 - rho) / (1 + rho)).

Stationarity (``stationary``). The regime is stationary when it spans at
least MIN_EFFECTIVE effective windows, a length set by the autocorrelation
measured over its recent half, and the medians of its two halves agree
within the two-sided bound at the declared rate; a failed half test drops
the oldest quarter, so a warm-up drift is shed. Once the regime spans
ARM_EFFECTIVE effective windows a two-sided CUSUM on the standardized
cycle times watches for a regime change (a lone extreme window cannot
signal one). An alarm restarts the regime at the estimated change point;
the regime it closes (when it spans MIN_EFFECTIVE windows) is kept as a
measurement of the same count at another time. Slow load drift (2-5% over
minutes) raises such alarms every few minutes, so an alarm alone expires
nothing: once the new regime is stationary, the bans earned by failed
moves expire only when its level shift exceeds the two-sided bound on the
drift measured among the run's other same-count measurements, at the
Student-t quantile of that variance's degrees of freedom (a changed
workload, not drift, which moves every count alike and cannot reverse the
comparison that earned a ban). The counts already measured keep their
operating points, so the model does not retry a count it saw slower.

Noise. A comparison of operating points measured at different times uses
each one's within-segment standard error plus the between-segment
variance, pooled over every same-count pair: segments that ran the same
count (the mandatory null relaunch gives the first) and the regimes a
detected change closed (at most MAX_CLOSED_REGIMES per count), so it
carries the drift the run shows. A verification compares matched windows
on the two sides of one boundary instead, seconds apart: its extra
variance is the relaunch variance, measured the same way across each
same-count boundary (the null relaunch first) as the matched-window change
beyond the windows' own error.

Model. Each observed rank count keeps its measured operating point. At an
unobserved count m the CPU peer's active service is predicted from the
observed count k nearest m (log scale, the current count on a tie). When
the CPU peer's monitor windows carry the LAMMPS Timer categories (fix mui
writes them unless the input turns the timers off), the
service is split by them (``_fit_timers``; owner, 2026-10-25, after a
survey of other allocators' models: the richer ones take their terms from
the code's own phase timers, as CESMTuner and Ding et al. 2019 do, not
from more free parameters fitted to the few counts a run measures):

    C(m) = C(k) + W(k) (k/m - 1) + M(j) (j/m)^((d-1)/d) - M(k)

W is the work, the Pair and Neigh timers, which equal cores share, so it
scales as 1/m; M is the Comm timer (the halo exchange, and the wait at it
for ranks that hold more atoms), scaled as a d-dimensional sub-domain's
surface; the rest of the service (Modify, output, the MUI exchange, the
loop) stays at k's. j is the observed count nearest m on m's side of one
node (single-node or multi-node, by the node counts the manager gives), k
itself while m's side has none measured: a first step off the first node
takes the on-node Comm, an optimistic prior (Pollux's) until a multi-node
segment measures it (in the ten E3 runs that measured 126 ranks on clean
hosts, Comm rose 4-33% there, on two or three hosts, against 62 on one,
and fell as the surface law says beyond). Nothing is fitted. Replayed
exactly on the fourteen E3 runs, the split predicted the CPU service at
the next count each run measured on clean hosts (15 steps) within 5.7% on
average (bias -1%, at most -13% and +21%), against 13.3% for a/n + b below
(the prior b = 0 at one count: -13% to -22%; fits through two counts read
the step off the first node as a floor: up to +26%), and every later count
measured from every decision point (29 predictions) within 6.6% against
16.9%; the steps onto slow hosts are missed by both (the split by 24% on
average, at most 35%), which the slow-host test (_comm_excess) takes up.
Its error beyond the measurements' is the misfit of leave-one-out
predictions among the observed counts (each from its nearest other count,
unless that needs a Comm only the left-out count measured), zero until
such a pair exists, growing with log2(m / n_max) beyond the counts as
below. A prediction from the count running to a larger one keeps the
hosts it runs on, so its misfit leaves out the pairs that straddle hosts
the manager blamed for a comm excess (a count on them and one off them:
they measure those hosts, not the model); every other prediction takes
the misfit of every pair. The run is "CPU-bound at any allocation" when
the rest alone, the service the split approaches, is not significantly
below the accelerator's. Telemetry
without the timers takes T(n) = a/n + b from the nearest observed count
k, C(m) = C(k) + a (1/m - 1/k):

* one count: a from the prior floor b (``Policy.b_ms``, default 0, the
  direction in which growth is predicted to pay most, which the trust
  region and the verification bound);
* two or more counts: counts closer than MIN_RELATIVE_SPREAD are first
  pooled into one observation (``pool_counts``: 62 and 60 after a start
  snap identify neither a slope nor a floor, whatever their SE(b) test
  says), then a and b are fitted by weighted least squares in 1/n on the
  pooled observations, so a close pair's disagreement (drift between the
  segments that measured it) enters neither the slope nor the misfit. The
  fit is identified, and used, only with two or more pooled observations,
  that is over counts that span (n_max - n_min)/(n_max + n_min) >=
  MIN_RELATIVE_SPREAD. An identified fit whose CPU active service
  does not fall with the count (a <= 0, or a floor b at or above an
  observed service, whether or not significantly) predicts no gain at an
  unobserved count ("flat", anchored on the current count, so a nearer
  count measured at another time lends it no drift), and so does an
  unidentified one once a growth was measured significantly slower over
  matched windows (``refuted_above``: the prior that predicted it is
  refuted, and stays refuted when the growth's region ban expires).
  Otherwise an unidentified fit, whatever the sign of its slope over close
  counts (noise and drift between the segments that measured them), is the
  prior's one-count path, a cluster of close counts extrapolated from its
  pooled observation;
* three or more counts (P1.3): a/n + b + c h(n), h the ghost/owned ratio
  of a cube-shaped sub-domain of the CPU peer's box and ghost cutoff
  (``grid.cube_ghost_ratio`` when the manager passes the geometry, smooth
  in n; n^(1/3), its large-n form, otherwise), fitted on the pooled counts
  and used when they span MIN_RELATIVE_SPREAD and c is positive and
  significant against the drift-aware variances, so a strong-scaling
  rollover is predicted (also where a/n + b alone reads as flat).

The accelerator's active service at any count m, measured or not, is
G(m) = G(n) + g1 (m - n) from the current segment's measurement, never
below the smallest accelerator service measured unless g1 was accepted,
conditioned, from boundary pairs that span MIN_RELATIVE_SPREAD (then down
to one identification step below the smallest count measured, the line's
value held below it): an earlier measurement
carries the drift since then, which in an accelerator-bound run would
read as a saving. The exception is an observed count whose own
measurement lies off that line by more than the drift quantile of the
accelerator's between-segment variance (none while no same-count pair has
measured drift) times the difference's error: a service that depends on
the count in a way g1 misses (the host's service slowing tens of seconds
into a larger CPU load, after the boundary's matched windows). There the
measurement stands, so a count measured faster than the one running can be
revisited (a release is still verified), and a count measured slower is
not retried; unobserved counts between the current count and one measured
slower are raised linearly toward it (and those beyond it held at its
excess), while one measured faster lends unobserved counts nothing
(``_Model._gpu_refutations``). g1 is fitted from the count-changing boundaries: the
accelerator's service over matched windows seconds before and after each
(with the relaunch variance the same-count boundaries measure), since
operating points minutes apart turn slow drift into a slope; operating
points only when no such pair was measured (the Couette harness). It is
accepted when significantly positive and conditioned (SE(g1) <=
CONDITIONING g1) or the counts well separated (MIN_RELATIVE_SPREAD), else
the prior (``Policy.g1_ms``, 0). The cycle is predicted as E[max] of the two peers
(Clark), each with its measured relative window scatter combined with a
per-cycle imbalance scatter s calibrated on the measured excess of the
cycle over max(active) (``_Model.calibrate``): the cycle at every observed
count is (1 + g0) E[max](C, G; s), g0 the smallest excess; s is inverted
at the count nearest balance (smallest |ln(C/G)|) whose excess lies
significantly above g0, and pooled with the counts inside that scatter's
overlap of the peers (not read from the distributions' tail alone, never
at its bound). The other counts cap it in the directions that would make
a decision wrong: a count farther from balance whose excess stays above
the model's (a regime constant, an output dump) raises the constant and
so lowers s, to zero when the excess stays at the near-balance level,
rather than raising s; a count nearer balance with less excess bounds s
by its own inversion. So head room past the balance point is predicted
where the excess shows it (the desktop's 3.19% at 3 ranks against 0.06%
at 2), which prices the first count at or above the balance and the
releases toward it but moves no growth farther (Decision), and one count
alone, or counts that contradict it, predict as the window scatter alone.
Savings compare model with model (the measured cycle's remaining excess
cancels); the predicted cycle time reported carries it.
When b >= G - Z SE(b) and no observed
count's CPU service lies significantly below G (which would refute b >= G)
the run is labelled "CPU-bound at any allocation" and the count is still
chosen by wall time.

Decision. Among the allowed counts (grid candidates when the manager
passes them, not banned, at most the reachable ceiling) within the trust
region, from n_min / TRUST_FACTOR to TRUST_FACTOR x the largest count
observed or the zero-floor balance estimate (below), the pick is the
count with the smallest predicted cycle among those a growth may reach
(the balance stops it), ties going to a measured count, then to the
count nearest the current one.
Growth stops at the balance (owner, 2026-10-29): a growth goes no farther
than the first of those counts at or above the balance count, where the
model anchored on the current count has the CPU peer's service reach the
accelerator's measured service (``_balance``), and a balance at or below
the current count allows none (``_balance_cap``). When the manager passes
every count the grid allows (consult's grid_counts), the first of them at
or above the balance joins those counts, so a growth beyond the slots held
stops at the balance count instead of the next whole node's candidate
(owner, 2026-11-02; ``_balance_count``). Past it the accelerator
sets the pace, and a larger count only trims the expected maximum of the
two services (the CPU peer's scatter makes the accelerator wait less
often): with the imbalance scatter calibrated the smallest predicted cycle
lies at the trust region's edge (TRUST_FACTOR x the largest count
observed, twice the count running after a growth, or the zero-floor
reach), which a long run's expected gain would buy with about twice the
CPUs for a few percent of the cycle (E3's fifteenth and sixteenth jobs
held 242 ranks only because the step to 442 did not repay its
transition). Releases, reverts and a probe's return are not capped; with
no balance nothing is: the CPU peer the slower at any allocation, or a
rollover or flat fit (telemetry without the LAMMPS timers), for which
``_balance`` computes none.
Above the slots held the candidates step in whole nodes and one boundary
may take several of them, up to the first at or above the balance
(owner, 2026-10-20; before, one node per boundary): a larger step is
priced as a launch onto more nodes and must
pass the same gates. When no
candidate lies between the current count and a trust bound, the region
is snapped to the nearest candidate beyond it (a whole-node step can be
larger than the region), and so it is to the next whole node's candidate
when the region reaches past the slots held but holds no candidate above
them (60 -> 126 directly, not 60 -> 62 -> 126 with 62 a candidate); such
a count is credited with no more saving
than the model predicts at the region's edge, the farthest the model is
extrapolated. A release to m < n is made when

    LCB = saving(m) - q SE(saving(m)) > 0,
    H * LCB > transition cost,           and
    R(m) >= transition cost              (lazy capacity provisioning)

(the lazy gate R: for a count already measured; see below), with q the
one-sided
quantile at the declared rate: Z, or, once the
between-segment variance enters (it is pooled from few same-count pairs
early in a run), the Student-t quantile at its Welch degrees of freedom
(``drift_quantile``; 12.7 at one pair, 2.78 at four, Z as they grow or
when no drift is measured). A growth to m > n is decided on its expected
gain (owner, 2026-10-25): its saving is resolved at Z (saving(m) - Z SE >
0) and

    H E+ > transition cost + A E+ / T + P(slower) x transition back,

with E+ = E[max(saving, 0)] of the saving's normal distribution (a slower
outcome is measured at the next stationary consult and undone, so it counts
as no saving, ``expected_positive``) and P(slower) its chance, and R(m)
gates it as above. A growth is verified and reverted when it ran slower,
so the 97.5% bound at the drift quantile, which one same-count pair (the
null relaunch) widened to 5-12 standard errors, held E3's seventh and
twelfth jobs at 242 ranks for the rest of the run with 434 or 442 predicted
29% and 16% faster at three standard errors. The start-up segment (seg00, launched from the
scripts' top) is not pooled once its null relaunch measured a step beyond
the matched windows' noise: its launch then differs systematically, and
the pair it forms with the null relaunch measures that step, not drift
(``_between``). The rollover's c and g1 are tested at the
same kind of quantile.

where SE combines the operating points' noise, the fit's covariance, its
residual misfit (at least three counts), the extrapolation of the fit's
covariance and of g1 away from the anchor, the calibrated scatter's
error (one parameter of the run, so it moves the model at m and at n
together: a head-room saving past balance rests on it), and a misfit
penalty growing
with log2(m / n_max observed); H is the exchanges left. Each error
contributes the fall of the saving when it moves Z standard deviations
the adverse way, over Z, so the bound holds through the bend of max(C, G)
(a CPU prediction just below the accelerator's pace with a large
increment error: in a CPU-bound run a slope a that is not significant
gives no significant saving). A prediction anchored on the current count
carries that measurement's own error, not the drift between segments,
since it is compared with the accelerator's service measured with it;
one anchored on, or compared with, a count measured at another time
carries the drift too. R is the time
a move the lazy gate gates (to a count already measured; see below)
would have saved while one was eligible (the first
two gates), kept for the move rather than per count (a pick that wanders
over a flat optimum region accrues one regret instead of splitting it),
pooled over the picks on one side of the count running (a pick on the
other side, a release after growth picks or the reverse, starts it
afresh): at each stationary consult with such an eligible count it gains
the best one's predicted saving times the exchanges since the previous
consult (a consult whose only eligible counts are not gated keeps R and
moves to the best of them), a pick no
stationary consult of this count evaluated before being credited with
every exchange since the count was launched; a consult with no eligible
count while some count is still predicted faster keeps R without adding
to it (one young regime after a regime change, whose lower bound drift
makes dip, does not discard the regret measured); it survives regime
changes and same-count relaunches (null, safety, continuation) and
restarts from zero when no count is predicted faster or the count
changes, except at a hold at the reachable ceiling while the balance point
lies beyond it (the move waits for slots: a satellite cancelled at its
grace period does not restart it). So a
gated change waits until the time it would have saved repays the transition
(the deterministic ski-rental rule of Lin et al.'s lazy capacity
provisioning, adopted, which replaces the constant cost factor), and a
marginal saving that drift makes flicker accumulates only while it is
significant. When the pick fails one of the first two gates, the fastest
count passing both is taken instead, and the lazy gate applies to it when
it gates that count.
Inside the slots held the lazy gate is waived for a count not measured
yet (owner decision of 2026-10-08): held slots are free, so a change
predicted significantly faster that repays its transition, and whose
measurement informs the model, is not delayed for regret to accrue.
Since 2026-11-19 (owner) it is waived for a count not measured yet beyond
the slots held too: a request costs nothing until it is granted, the run
goes on at the count held meanwhile, and the manager rechecks the saving
when the slots arrive (saving_after_acquisition), so the wait for regret
only delayed the request (by 38 s of E3 job 19401733's 611 s; its replay
without the gate, cluster/e3_replay.py --closed --lazy-off, ran 7.8%
shorter, and the 19 jobs replayed so on 2026-11-04 2.3 to 16.3%). Of two
counts taken at once, one inside the slots held goes before one beyond
them: it takes effect now, and the request follows from the count it
leaves the run at (job 19401733's second growth: 242 inside the 254 slots
held, where 286 needed another node; the regret decided that before). It
still gates a move back to a count already measured, inside the slots
held as beyond them: there it is the hysteresis between known
alternatives whose predicted order drift and the imbalance calibration
flip near balance (without it c2 light moved between 136 and 140 up to
seven times in a run, simulator of 2026-10-08). The lower bound stays inside the
slots held: a point-estimate gate there (the owner's first choice) was
measured in that simulator to chase the model's own error near a
strong-scaling optimum, 15 to 22 boundaries and repeated reverts in the
rollover scenarios with heavy transitions, for no gain where the lower
bound held (a2). A move the lazy gate waits for does not hold up one it
does not: the fastest eligible count it gates is taken once its gate
passes and it is predicted faster than the best eligible count it does
not gate, or, on an exact tie, when it is a measured count inside the
slots held (ties go to a measured count; one beyond the slots held, which
needs new nodes, does not win a tie); otherwise the best count it does not
gate is taken.
The trust region reaches TRUST_FACTOR x the largest count observed, or, when
farther and the CPU peer is the slower, the zero-floor balance estimate n C/G
(``_reach``; owner, 2026-10-25): under C(m) = a/m + b with b >= 0 the balance
count lies at or beyond it, so a step there stops short of the balance point
by what the floor holds back and never overshoots it (from 62 ranks at 54 ms
against an accelerator at 13.7 ms, 245 rather than 124). It applies inside
the slots held (held slots are free) and above them (since 2026-10-20; one
whole node per boundary applied above them before). In GPU-node growth
(``accelerated``) the region stays at TRUST_FACTOR x the largest count
observed (owner, 2026-12-02): the GPU peer is modelled by a/n + b alone,
and E4 job 22056047's step to n C/G (4 -> 20 GPUs) slowed the cycle by
102%.
The transition cost is, in
order, "measured" (the largest ``cost_s`` of the manager's ``transition``
events in ``segments.jsonl`` for the path the boundary takes: the current
segment's (node count, launch path) for a count the nodes it runs on
place; the key is recorded as ``cost_key``), a passed
``--transition-cost-s`` with its label, "segment-estimate" (the finished
segment's wall time minus its exchanges times the cycle time, written by
the Couette harness), or the 1 s "prior". A count beyond the slots held
reaches new nodes (the node count the manager gives for it, else one per
``node_slots`` beyond them), and so does a count onto more of the nodes
held than the segment runs on (the first 1 -> 2 node launch inside a
multi-node job; known from the manager's node counts, which size the held
nodes as they are, or from ``node_slots``, which takes them as whole
nodes): the events onto that node count when one was measured, else the
bound the measurement on the same launch path at the nearest node count
implies for a cost affine in the ranks ("extrapolated", ``_extrapolated``), else the
declared "bound" (the largest cost measured on any path plus
UNMEASURED_PATH_S + UNMEASURED_PATH_PER_RANK_S per rank). A count beyond
the slots held also waits for a satellite acquisition (the manager's estimate,
labelled "measured" when it is the largest ``acquisition_s`` of the
manager's ``grow`` events that granted slots and "bound" otherwise, the
pool's declared bound; without one, that largest measurement, else
ACQUISITION_BOUND_S, the same declared bound). The run goes on at the count
held meanwhile, so the wait costs no wall time itself: it defers the saving
by the exchanges it lasts. The gain gate therefore charges the acquisition
the saving it defers at its lower bound, acquisition x lcb / cycle
(``deferred_s``; owner, 2026-10-17: the gain over the exchanges left after
the wait must repay the transition), not the wait itself; an acquisition
that grants nothing costs nothing. The lazy gate waits for the transition
alone.

Probe (design limit O1). A run that holds a count no measurement lies below
predicts no release faster: the CPU service below the lowest count
observed follows the prior's ideal scaling (the slowest a release can be
on strong scaling alone), or the timer split, which also rises toward
fewer ranks, and the accelerator's service is flat while g1 is
the prior, so an accelerator that slows with the CPU load (the desktop's
host-side step), or a rollover, is never seen from a start at the ceiling.
A converged hold there (no count predicted faster) names in its record the
largest allowed count inside the trust region whose pair with the count
running spans MIN_RELATIVE_SPREAD, the spread that identifies a fit, when
the model predicts it no slower (``probe_pick``), unless the CPU model is
flat, a count below was measured, or the observed counts or a boundary
pair span MIN_RELATIVE_SPREAD (so a close start snap, 7 -> 6, does not
stop it, and the probe's own pair ends the chain); the Couette harness's
command line names none (no safety boundary acts on it). The manager
relaunches there at its next safety boundary, which
it pays for anyway (owner decision of 2026-10-08); the record it writes
(``probe``) is, like the start snap, neither verified nor reverted: the
count measured there, with the accelerator's matched windows across that
boundary, enters the model, and the ordinary rule decides the next move
(back, when the probe measured slower; further, when the g1 it measured
predicts it: a conditioned g1 accepted from boundary pairs is extrapolated
one identification step below the smallest count measured, so each
further release is measured before the line is trusted past it). The count
a probe left stays a return target (``probe_home``), grid candidate or not,
so a probe measured slower is undone under the ordinary rule (behind the
lazy gate: the count was measured); the record of that move is marked
``probe_return``, which the manager launches without its grid snap, as it
does a revert. A probe segment cut before it is stationary by a job's end
leaves the run at the probe count, which was predicted no slower, and
forms no boundary pair. One that fails is retried by the manager at the
count it left, and nothing is paired across the retry boundary
(``forget_segment``, below): a failure before the segment's first
stationary consult leaves no measurement, and the probe may be named
again; a later one keeps the probe count's operating point and the probe's
own boundary pair, both from that consult, which end probing, and the
ordinary rule decides from them. A run or job shorter than the safety
boundaries' exposure bound (about an hour) has no safety boundary and so
never probes. A continuation's restart is not itself a probe; a probe
folded on a boundary that turns final (the job's end arrives during its
stop) carries into the next job's restart, without its boundary pair.

Verification. After a change the first stationary consult at the count
actually launched (``applied_ranks``; a partial satellite grant can make
it differ from the choice) compares its cycle time with the segment's
before the change over matched window counts. A segment at the new count
that ends before it is stationary passes the pending verification on to
the next segment at that count. A growth fails when it made the run
significantly slower; one measured slower within the bound stays pending
while the segment before it offers more windows to match, so a slowdown
of a few percent that the first 8-10 windows cannot resolve is caught
over more (the pick waits meanwhile), and once none are left it fails on
its point estimate, as a release does: wall time, with the slots held
free both ways, keeps the count measured faster. A release fails unless
it made the run no slower (its measured change <= 0). A
failed change bans the region beyond it (counts at or above a growth
measured significantly slower, which also refutes the prior, at or below a
failed release; a growth measured slower within the bound bans that count
alone, ``ban_counts``, so one noisy verification bans no region; all expire
together) and is reverted to the count left,
unless the model, now with the slower count measured, predicts another
count significantly faster than that one (a rollover the third count
reveals), not merely faster than the failed count, against which that
move is verified; the lazy gate is waived, the regret being measured.
Only an identified model replaces a revert: the unidentified prior
predicted the change that failed (the timer split, which fits nothing,
predicts from the counts measured, the failed one included, and may).
When such a replacement fails too and
the failed count it left is banned, it returns to the count the first
change left (``revert_home``), measured faster; a replacement lying
between those two counts bans its own count alone, since its region
would cover the count it returns to. A revert record carries
``reverted_from``, is never verified itself and never returns a banned
count. A growth that stands is relaunched at its count on other hosts
(action ``replace``) when the hosts it added slow it, and that repays the
transition: a comm excess (the cycle missed its prediction, with the rest
of the cycle or the pair work risen), or, after any growth, slower cores
the manager's per-host Pair test names (consult's slow_hosts,
_slow_core_excess). A relaunch on replacement hosts that measures
slower than the count the growth left and than the blamed hosts at the
same count, with an excess of its own (_replacement_excess), is reverted
without a ban and its measurement set aside (``replacement_excess``,
``tainted_dir``): its hosts slowed it, not the count, and the manager
blames them. A count the acceptance test rejected is banned exactly. The
manager's start snap (a derived start moved onto the candidate set once
the box is known, record key ``start_snap``) and its probe (``probe``)
are not changes predicted faster and are neither verified nor reverted.

Only stationary operating points are observations: a segment that ends
before it is stationary (a crash, a job end, a lost satellite) adds
nothing to the model or to the between-segment noise, and its windows are
matched across neither of its boundaries (no relaunch or accelerator
pair, and it is not the regime a later verification compares with). The
boundary to a retry the manager makes after a failure
(``forget_segment``) forms no pair, stationary or not, and a change the
failed segment decided is not verified: the retry resumes from the
checkpoint the failed segment started from and re-runs its cycles. What
the failed segment measured before it failed stays (an operating point
it reached, a pair across its own first boundary).

When the reachable ceiling falls below the count running (an elastic
node released or expired), the choice is the fastest predicted allowed
count at or below it (the largest allowed one while no model is
available), recorded as a ``forced`` release; the gates are waived and it
is not verified, since the count left cannot be launched.

Cost (P0.3). A consult reads only new monitor lines (byte offsets), keeps
the regime's statistics over at most STATS_SPAN windows and appends one
compact record (no per-window arrays, floats to RECORD_DIGITS significant
digits), so it costs the same late in a ten-hour segment as early. A hold
that repeats the state of the record before it is written at a geometric
rate (RECORD_STATE_KEYS; its record then carries ``consults``), and so is
a verification that waits for more windows, so a run that never converges
does not add a record per window. The run's history (bans, operating
points and closed regimes, relaunch pairs, the exchanges run at the count
and the move's lazy regret, the latest decision and a pending
verification) is reloaded from ``decisions.jsonl`` once, when a
Controller is created; when its count carries into a new segment (a
continuation job), the exchanges of the latest segment are read from that
segment's monitor files, so the consults its unwritten holds stood for
still credit the regret. Records the manager appends itself are taken in
process (``absorb``).

The command line prints the chosen rank count on stdout and appends the
decision record to ``<run-dir>/decisions.jsonl``. Standard library only.

The Couette harness consults once per finished segment, so each segment
must itself reach stationarity: its steady windows (all but the first)
must number at least MIN_EFFECTIVE x tau, tau the integrated
autocorrelation time of the regime's recent half (8 steady windows, 9 in
all, even for independent windows). Ten windows per segment (the Gate A
setting of 200-cycle segments with MONITOR_WINDOW=20) leave no room for
the noise of a tau estimated from five windows, and such segments often
hold (a pending verification then waits for the next segment at the same
count); 40 windows per segment (MONITOR_WINDOW=5) absorb a tau up to 4.8.

Example (as the launcher invokes it, from the workflow directory):

    SEGMENT_DECIDER="python3 ../mscouple/controller.py --b-ms 6.9" \\
    SEGMENT_CYCLES=200,200,200,200 MD_RANKS=2 MONITOR=yes MONITOR_WINDOW=5 \\
        bash run.sh
"""

import argparse
import bisect
import collections
import json
import math
import pathlib
import statistics
import sys

try:
    from . import monitor
except ImportError:   # run as a script, e.g. by the Couette experiment launcher
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import monitor  # noqa: E402


# -- declared rates and bounds (P1.4) -------------------------------------------------------
#
# Every threshold below follows from one declared false-decision rate or is
# a documented bound; none is a tuning value.

# Probability that one test (a change's saving, a revert, the fit's
# conditioning, the CPU-bound label) decides wrongly when the effect it
# tests for is absent. One-sided.
FALSE_DECISION_RATE = 0.025
_NORMAL = statistics.NormalDist()
Z = _NORMAL.inv_cdf(1.0 - FALSE_DECISION_RATE)                     # 1.96
Z_TWO_SIDED = _NORMAL.inv_cdf(1.0 - FALSE_DECISION_RATE / 2.0)     # 2.24

# A boundary moves at most to this multiple of the largest count observed
# (the review's trust region; a model fitted on counts up to N is not
# extrapolated beyond 2N in one step).
TRUST_FACTOR = 2.0

# Relative error at which an extrapolated parameter is acted upon. The
# balance point n* = A / (G - b) has relative error SE(b) / (G - b). A step
# to the trust region's edge, m = 2n, is wrong when the true n* lies at or
# below n, half the predicted value; at the declared rate that needs
# SE(n*)/n* <= (1 - 1/TRUST_FACTOR) / Z, 0.255. It accepts g1
# (_fit_accelerator) and bounds the model-form error of an imbalance
# scatter no second count tests (_Model.calibrate). The floor fit is not
# accepted by it: over counts closer than MIN_RELATIVE_SPREAD the test
# passes trivially when b-hat falls far below zero (a slow member of a close
# pair), so close counts are pooled instead (pool_counts, _fit_cpu).
CONDITIONING = (1.0 - 1.0 / TRUST_FACTOR) / Z
# Identification of the floor fit: counts whose ratio is at least 1.3
# amplify the operating points' noise into b by at most
# sqrt(1 + r^2) / (r - 1) = 5.5; counts closer than that are one
# observation. This keeps the retained desktop fits (2/3, 3/4, 4/7) and
# accepts 63/126.
MIN_RELATIVE_SPREAD = 0.13

# The median's standard error relative to the mean's for normal scatter.
MEDIAN_SE = math.sqrt(math.pi / 2.0)
# A regime is stationary once it spans this many effective (independent)
# windows: the scatter estimated from 8 has a relative standard error of
# 1/sqrt(2 * 8) = 25%, the same bound the conditioning uses.
MIN_EFFECTIVE = 8
# Two-sided CUSUM on standardized cycle times: reference k = 0.5 (detects
# shifts of one standard deviation and more) and a decision interval set
# (Siegmund's approximation) for one false regime change per CUSUM_ARL0
# stationary windows, an hour at the manager's one-second window.
CUSUM_K = 0.5
CUSUM_ARL0 = 3600.0
# The CUSUM is armed once its reference median is known to within K/2
# standard deviations: MEDIAN_SE / sqrt(n_eff) <= K / 2 needs 26 effective
# windows. Its scale is the upper confidence bound of the estimated scatter,
# so an estimate from few windows does not shorten the in-control run length.
ARM_EFFECTIVE = math.ceil((2.0 * MEDIAN_SE / CUSUM_K) ** 2)

# Relative difference below which two predicted cycle times are equal
# (floating-point noise, not a tolerance).
TIE = 1e-9
# Significant digits of the floats a decision record stores: a relative
# rounding of 5e-7, three orders below the smallest standard error of an
# operating point (about 4e-4 over 1024 windows), a third of each record's size.
RECORD_DIGITS = 7
# Standard error below which a measured cycle excess (a ratio of two recorded medians)
# is not resolved: the relative rounding of two values stored to RECORD_DIGITS digits.
# Floating-point noise, not a tolerance.
EXCESS_RESOLUTION = 10.0 ** (1 - RECORD_DIGITS)
# Upper bound of the per-cycle imbalance scatter the measured cycle excess is
# inverted for (_Model.calibrate): a relative scatter as large as the service
# itself, beyond which a normal model of the per-cycle services means nothing.
# An inversion that reaches it is no estimate. A bound on the solve, not a tuning value.
IMBALANCE_MAX = 1.0
# Share of the cycle measured at a new count by which the rest of the cycle
# (beyond the Pair timer) must rise for a growth's prediction miss to blame
# the hosts it added (_comm_excess). An empirical bound from the cluster
# record: over the 23 checks the telemetry of E3's first ten jobs allows (20
# growth steps and three replacements) the rest rose by at least 13.9% of
# the cycle at the 7 onto a slow host, whether its communication was slow
# (two EPYC 7543 nodes) or its cores (an EPYC 7713P node, whose share of the
# miss outside Pair sits near one half when it holds half the ranks: the
# ranks of the other hosts wait for it), and by at most 3.3% at 14 of the 15
# onto clean hosts; the 15th, a clean replacement in job 10, rose by 9.2%.
# The bound lies a factor two below the slow hosts: a missed slow host costs
# the rest of the run, while a false alarm costs one relaunch, because the
# replacement's comparison with the blamed segment refutes it and the
# manager returns the hosts (_replacement_check, Manager.settle_replacement).
# E3's twelfth job showed the limit of this one signal for slower cores: the
# EPYC 7713P node raised the rest by 6.99% of the cycle and passed (how the
# other hosts' wait for its ranks splits between the Pair and Comm timers
# varies from run to run); PAIR_WORK_RISE tests slower cores directly.
COMM_EXCESS_SHARE = 0.07
# Rise of the pair work, ranks x the mean Pair time per exchange, by which a
# growth's prediction miss blames the hosts it added for slower cores
# (_comm_excess): equal cores share the same work, so the pair work does not
# grow with the count, while ranks on slower cores take longer for their
# share. Over the matched windows of E3's twelve jobs it rose by +10.5% to
# +12.4% at all five steps onto the EPYC 7713P node (62 -> 126, half the
# ranks on it) and by at most -0.3% at the 25 other growth steps and
# replacements (clean hosts, and the EPYC 7543 nodes, whose cores are not
# slower). The bound lies between the two with a margin of about 4% to each;
# a false alarm costs one relaunch, as for COMM_EXCESS_SHARE.
PAIR_WORK_RISE = 0.07
# Counts evaluated per consult, a bound on its cost: a larger pool is thinned
# to a geometric sample (spacing below 0.3% over a factor-4 range), which the
# smooth model resolves as well as every count, keeping the measured counts
# and the current count's neighbours.
MAX_EVALUATED = 512


def _cusum_interval(k, arl0):
    """Decision interval h of a two-sided CUSUM with reference k and in-control run length arl0."""

    def two_sided_arl(h):
        b = h + 1.166
        return (math.exp(2.0 * k * b) - 2.0 * k * b - 1.0) / (2.0 * k * k) / 2.0

    lo, hi = 0.0, 60.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if two_sided_arl(mid) < arl0:
            lo = mid
        else:
            hi = mid
    return hi


CUSUM_H = _cusum_interval(CUSUM_K, CUSUM_ARL0)                     # about 7.0
# One window moves a statistic by at most H/2 - K, so a regime change needs
# at least three consecutive extreme windows: a lone excursion (an output
# dump, a stalled rank) is not a new regime.
CUSUM_CLIP = CUSUM_H / 2.0


# decisions.jsonl (D9): a hold record that repeats the state of the record written
# before it is written at a geometric rate (after 1, 2, 4, ... unchanged consults, at
# least once per STATS_SPAN consults), so a run that never converges does not grow the
# history by a record per window. Every other record is written: a change of state, an
# event (RECORD_EVENT_KEYS: a regime change and the regime it closed, a relaunch or
# accelerator pair, a verification that concluded, which a reload takes; one that waits
# for more windows is still pending, which the state carries), and the first stationary
# record of each segment (its operating point is the observation a reload takes), and a
# hold that names a probe (probe_pick: the decision a safety boundary's probe rests on)
# when the record written before it named none; an event leaves the rate as it is. The state is what a
# reload needs (the keys below); the
# pick of a hold, which wanders over a flat optimum, and the reason's numbers are not
# state. A written record carries "consults", the consults it stands for, when that
# exceeds one.
RECORD_STATE_KEYS = ("segment_dir", "current_ranks", "applied_ranks", "choice", "action", "banned",
                     "ban_above", "ban_below", "ban_counts", "refuted_above", "pending_verification",
                     "needs_slots")
RECORD_EVENT_KEYS = ("relaunch_pair", "accelerator_pair", "closed_regimes", "regime_change", "verification",
                     "ban_expiry", "rejected", "forced", "reverted_from", "start_snap", "comm_excess",
                     "comm_excess_again", "replacement_clean", "replacement_check", "replacement_excess",
                     "tainted_dir")


def _compact(value):
    """value with every float rounded to RECORD_DIGITS significant digits (decisions.jsonl size)."""
    if isinstance(value, float):
        return float(f"{value:.{RECORD_DIGITS}g}") if math.isfinite(value) else value
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_compact(v) for v in value]
    return value


def load_decisions(path):
    records = []
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                records.append(json.loads(line))
    return records


# -- statistics helpers -----------------------------------------------------------------------

def summarize(xs):
    """(median, robust scatter, lag-1 autocorrelation, integrated time) of a window series.

    The scatter is the MAD scaled to a standard deviation (the standard
    deviation when more than half the values coincide); the autocorrelation
    is clipped to [0, 1) and the integrated time tau = (1 + rho) / (1 - rho)
    is at most the series length, so n / tau is at least one window.
    """
    n = len(xs)
    med = statistics.median(xs)
    if n < 2:
        return med, 0.0, 0.0, 1.0
    mad = statistics.median(abs(x - med) for x in xs) * 1.4826
    sd = mad if mad > 0.0 else statistics.pstdev(xs)
    rho = 0.0
    if n >= 3:
        mean = statistics.fmean(xs)
        var = sum((x - mean) ** 2 for x in xs)
        if var > 0.0:
            rho = sum((xs[i] - mean) * (xs[i + 1] - mean) for i in range(n - 1)) / var
            rho = min(max(rho, 0.0), 1.0 - 1.0 / n)
    tau = min((1.0 + rho) / (1.0 - rho), float(n))
    return med, sd, rho, tau


def _without_bursts(xs, med, sd):
    """The window series with each window farther than CUSUM_H robust scatters from the median
    put at the median.

    Such a window alone would carry an unclipped CUSUM past its decision
    interval; the clip at CUSUM_H / 2 already takes it as an excursion (a
    burst on a node, an output dump), so it sets neither the scale nor the
    autocorrelation the CUSUM standardizes with. Steady telemetry has no
    window that far out (a normal tail beyond 7 standard deviations is 1e-12)
    and comes back unchanged, as does a series whose robust scatter is zero.
    """
    if sd <= 0.0:
        return list(xs)
    bound = CUSUM_H * sd
    return [x if abs(x - med) <= bound else med for x in xs]


def _timer(record, key):
    """A monitor window's Timer category in ms (fix mui, P0.10), None when the build writes none."""
    value = record.get(key)
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def blamed_numbers(excess):
    """The blamed segment's numbers a replacement is compared with, from its comm excess (_comm_excess).

    Its cycle, the rest of the cycle outside the Pair timer and the Pair
    time, each with its standard error. A record from before 2026-10-26
    carries no error of the last two; the errors of the rise and of the pair
    work, both larger, stand in.
    """
    out = {"blamed_ms": excess.get("t_measured_ms"), "se_blamed_ms": excess.get("se_measured_ms")}
    if excess.get("rest_after_ms") is not None:
        out["blamed_rest_ms"] = excess["rest_after_ms"]
        out["se_blamed_rest_ms"] = excess.get("se_rest_after_ms", excess.get("se_rise_ms"))
    if excess.get("pair_after_ms"):
        se = excess.get("se_pair_after_ms")
        if se is None and excess.get("se_pair_work") is not None:
            se = excess["se_pair_work"] / (1.0 + (excess.get("pair_work_rise") or 0.0)) * excess["pair_after_ms"]
        out["blamed_pair_ms"], out["se_blamed_pair_ms"] = excess["pair_after_ms"], se
    return out


def relative_se(xs):
    """(median, relative standard error of the median, relative scatter, tau) of a series."""
    med, sd, _, tau = summarize(xs)
    if not med:
        return med, 0.0, 0.0, tau
    n_eff = max(1.0, len(xs) / tau)
    return med, MEDIAN_SE * sd / math.sqrt(n_eff) / abs(med), sd / abs(med), tau


def _beta_fraction(a, b, x):
    """Continued fraction of the regularized incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((a - 1.0 + m2) * (a + m2)),
                   -(a + m) * (a + b + m) * x / ((a + m2) * (a + 1.0 + m2))):
            d = 1.0 + aa * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + aa / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-14:
            break
    return h


def _beta_regularized(a, b, x):
    """I_x(a, b), the regularized incomplete beta function."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def t_quantile(p, dof):
    """Student-t quantile: t with P(T <= t) = p (p > 1/2) at dof degrees of freedom.

    A variance estimated from few same-count pairs is itself uncertain, so a
    bound built on it takes the t quantile at its degrees of freedom rather
    than the normal one (6.2 instead of 2.24 at two degrees of freedom and the
    two-sided declared rate); the normal quantile beyond 10^6.
    """
    if dof >= 1e6:
        return _NORMAL.inv_cdf(p)
    tail = 1.0 - p

    def upper(t):
        return 0.5 * _beta_regularized(0.5 * dof, 0.5, dof / (dof + t * t))

    lo, hi = 0.0, 4.0
    while upper(hi) > tail and hi < 1e12:
        lo, hi = hi, 2.0 * hi
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if upper(mid) > tail:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-12 * hi:
            break
    return hi


def drift_quantile(dof, drift_var, within_var):
    """One-sided quantile at the declared rate for an error whose drift part is estimated.

    drift_var, a variance pooled from dof same-count pairs, is itself
    uncertain, while within_var (a median's error over many windows) is not;
    Welch-Satterthwaite gives the sum's effective degrees of freedom,
    dof ((drift + within) / drift)^2, and the Student-t quantile at it
    replaces Z: 12.7 at one pair of equal-drift measurements, 2.78 at four,
    Z itself when no drift is measured or it is negligible.
    """
    if not dof or drift_var <= 0.0:
        return Z
    effective = dof * ((drift_var + max(within_var, 0.0)) / drift_var) ** 2
    return t_quantile(1.0 - FALSE_DECISION_RATE, min(effective, 1e6))


def _startup_segment(key):
    """True for an observation key of the start-up segment (seg00) or of a regime closed in it."""
    return pathlib.PurePath(str(key).split("#", 1)[0]).name == "seg00"


def _phi(x):
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def expected_max(m1, s1, m2, s2):
    """E[max(X, Y)] of independent normals N(m1, s1^2) and N(m2, s2^2) (Clark 1961)."""
    theta = math.hypot(s1, s2)
    if theta <= 1e-12 * max(abs(m1), abs(m2), 1e-300):
        return max(m1, m2)
    alpha = (m1 - m2) / theta
    return m1 * _cdf(alpha) + m2 * _cdf(-alpha) + theta * _phi(alpha)


def expected_positive(mu, sigma):
    """E[max(X, 0)] of X ~ N(mu, sigma^2): the saving a step delivers when the slower outcome is undone."""
    if sigma <= 0.0:
        return max(mu, 0.0)
    z = mu / sigma
    return mu * _cdf(z) + sigma * _phi(z)


def _solve(matrix, vector):
    """Solution and inverse of a small symmetric positive system (Gauss-Jordan); None if singular."""
    size = len(vector)
    aug = [list(map(float, row)) + [float(vector[i])] + [1.0 if j == i else 0.0 for j in range(size)]
           for i, row in enumerate(matrix)]
    scale = max(abs(aug[i][i]) for i in range(size)) or 1.0
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) <= 1e-13 * scale:
            return None
        aug[col], aug[pivot] = aug[pivot], aug[col]
        p = aug[col][col]
        aug[col] = [v / p for v in aug[col]]
        for r in range(size):
            if r != col and aug[r][col]:
                f = aug[r][col]
                aug[r] = [v - f * w for v, w in zip(aug[r], aug[col])]
    solution = [aug[i][size] for i in range(size)]
    inverse = [aug[i][size + 1:] for i in range(size)]
    return solution, inverse


def fit_linear(rows):
    """Weighted least squares y = sum(beta_j * f_j) over [(features, y, variance)].

    Returns (beta, covariance, chi2, dof) or None when the features are
    degenerate. Weights are 1/variance, normalized before the solve; the
    covariance is in the units of y.
    """
    weights = [1.0 / v for _, _, v in rows]
    top = max(weights)
    size = len(rows[0][0])
    normal = [[0.0] * size for _ in range(size)]
    rhs = [0.0] * size
    for (f, y, _), w in zip(rows, weights):
        w /= top
        for i in range(size):
            rhs[i] += w * f[i] * y
            for j in range(size):
                normal[i][j] += w * f[i] * f[j]
    solved = _solve(normal, rhs)
    if solved is None:
        return None
    beta, inverse = solved
    covariance = [[v / top for v in row] for row in inverse]
    chi2 = sum(w * (y - sum(b * x for b, x in zip(beta, f))) ** 2
               for (f, y, _), w in zip(rows, weights))
    return beta, covariance, chi2, len(rows) - size


# -- transition cost ---------------------------------------------------------------------------

PRIOR_TRANSITION_COST_S = 1.0   # used until a boundary has been measured
# A boundary onto a node count no boundary has reached yet (a count beyond the slots
# held): on a launch
# path never measured, a declared conservative bound, the largest cost measured on any
# path plus the review's heavy transition, 10 s + 0.1 s per rank (a first launch over
# ssh, the Python and LAMMPS imports from a shared filesystem on new nodes, MUI setup
# across them), labelled "bound". Measured on the same launch path at fewer nodes, the
# bound that measurement implies ("extrapolated"): a launch cost affine in the ranks,
# its fixed part not negative and its per-rank part at most the declared 0.1 s, grows
# from c at r ranks to at most min(c m / r, c + 0.1 s (m - r)) at m, r taken as the
# ranks the measured node count holds at the target's fill (m nodes_measured /
# nodes). Bounds, not tuning values: the first measurement onto that node count
# replaces them.
UNMEASURED_PATH_S = 10.0
UNMEASURED_PATH_PER_RANK_S = 0.1
# A satellite acquisition blocks at most the pool's declared bound before the pool
# cancels it: elastic.acquisition_bound_s(), the grace period (GRACE_S, 20 s, plus the
# time a backfill cycle of the site takes to come round, bf_max_time + bf_interval,
# 60 s with Slurm's defaults when unknown), the wait for a late start file of a
# satellite Slurm reports started and the first satellite's ssh check, SSH_TIMEOUT_S +
# 5 s (20 s) each; the manager passes the pool's own value (its site's
# backfill settings) until it records a measured acquisition
# (``acquisition_s`` of its "grow" events in segments.jsonl), mirrored here for a
# consult that is passed none (a unit test ties the two). The run keeps running
# meanwhile, so the latency defers the gain rather than stopping the run: a growth
# beyond the slots held must repay its transition plus the saving the acquisition
# defers (acquisition x the lower bound of the relative saving), while the lazy gate
# waits for the transition alone.
ACQUISITION_BOUND_S = 120.0


def segment_records(run_dir):
    """Records of ``segments.jsonl``; a line still being appended is skipped."""
    path = pathlib.Path(run_dir) / "segments.jsonl"
    records = []
    if path.exists():
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def transition_key(item):
    """(node count, launch path) of a transition event, None if it carries neither."""
    nodes, path = item.get("nodes"), item.get("launch_path")
    return (nodes, path) if nodes is not None and path else None


def current_transition_key(records, segment_index):
    """Key of the transition event into segment `segment_index`, None if none was recorded."""
    key = None
    for item in records:
        if item.get("event") == "transition" and item.get("segment") == segment_index:
            key = transition_key(item) or key
    return key


def _cost_value(item):
    cost = item.get("cost_s")
    return isinstance(cost, (int, float)) and not isinstance(cost, bool)


def measured_transition_cost(records, key=None):
    """(largest cost_s, number of samples, key used) over the manager's transition events.

    With a key, only the events of that (node count, launch path) count when
    there are any, and the key is returned; otherwise every event counts and
    the key returned is None.
    """
    events = [(float(item["cost_s"]), transition_key(item)) for item in records
              if item.get("event") == "transition" and _cost_value(item)]
    if not events:
        return None, 0, None
    if key is not None:
        same = [cost for cost, k in events if k == key]
        if same:
            return max(max(same), 0.0), len(same), key
    costs = [cost for cost, _ in events]
    return max(max(costs), 0.0), len(costs), None


def segment_transition_estimate(records, segment_index, exchanges, cycle_ms):
    """Wall time of the finished segment beyond its exchanges, if it followed a boundary."""
    if segment_index < 1 or cycle_ms is None:
        return None
    record = None
    for item in records:
        if "event" in item or item.get("segment") != segment_index:
            continue
        record = item
    if record is None or record.get("wall_s") is None:
        return None
    overhead = record["wall_s"] - exchanges * cycle_ms / 1000.0
    return max(overhead, 0.0)


def _extrapolated(cost, nodes, target_nodes, ranks):
    """Bound on a launch onto target_nodes from one measured onto nodes on the same path.

    Affine in the ranks with a fixed part not negative and a per-rank part at
    most UNMEASURED_PATH_PER_RANK_S: from cost at r ranks, at most
    min(cost m / r, cost + UNMEASURED_PATH_PER_RANK_S (m - r)) at m ranks, r
    the ranks the measured nodes hold at the target's fill (m nodes /
    target_nodes); fewer nodes cost no more than the measurement.
    """
    cost = max(float(cost), 0.0)
    if target_nodes <= nodes:
        return cost
    m = max(int(ranks or 0), 0)
    added = m * (target_nodes - nodes) / target_nodes
    return min(cost * target_nodes / nodes, cost + UNMEASURED_PATH_PER_RANK_S * added)


def transition_cost_from(records, segment_index, exchanges, cycle_ms, passed_s=None,
                         passed_source="prior", new_nodes=False, target_nodes=None, ranks=None,
                         target_path=None):
    """(cost_s, source, samples, key) in the order the module docstring gives.

    new_nodes: the pick's boundary reaches nodes the current segment does not
    run on (beyond the slots held, or more of the nodes held). The events
    onto target_nodes nodes (by target_path when it is known) are its
    measurement when there are any (source "measured", key that node count
    and path); else the events on that path at the node count nearest the
    target, the bound their largest cost implies at ranks (_extrapolated;
    source "extrapolated", key the event it scales); otherwise the
    unmeasured-path bound (source "bound"): the
    largest cost measured on any path (or, without one, the cost this
    function gives for the current path) plus UNMEASURED_PATH_S +
    UNMEASURED_PATH_PER_RANK_S x ranks.
    """
    if new_nodes:
        events = [(float(item["cost_s"]), transition_key(item)) for item in records
                  if item.get("event") == "transition" and _cost_value(item)]
        same = [(cost, key) for cost, key in events if key and target_nodes is not None and key[0] == target_nodes
                and (target_path is None or key[1] == target_path)]
        if same:
            cost, key = max(same)
            return max(cost, 0.0), "measured", len(same), key
        path = [(cost, key) for cost, key in events
                if key and target_path is not None and key[1] == target_path and isinstance(key[0], int)
                and key[0] > 0 and isinstance(target_nodes, int)]
        if path:
            # every measurement on the path bounds the cost under the declared affine model;
            # the one at the nearest node count rests least on that model (a one-node null
            # relaunch scaled to seven nodes bounds it far above a four-node launch scaled
            # to seven), so its largest cost is extrapolated
            near = min({key[0] for _, key in path},
                       key=lambda nodes: (abs(math.log(target_nodes / nodes)), nodes > target_nodes))
            cost, key = max(item for item in path if item[1][0] == near)
            return _extrapolated(cost, key[0], target_nodes, ranks), "extrapolated", len(path), key
        base = transition_cost_from(records, segment_index, exchanges, cycle_ms, passed_s, passed_source)
        if events:
            base = (max(max(cost for cost, _ in events), 0.0), "measured", len(events), None)
        bound = base[0] + UNMEASURED_PATH_S + UNMEASURED_PATH_PER_RANK_S * max(int(ranks or 0), 0)
        return bound, "bound", base[2], None
    key = current_transition_key(records, segment_index)
    cost, samples, used = measured_transition_cost(records, key)
    if cost is not None:
        return cost, "measured", samples, used
    if passed_s is not None:
        return passed_s, passed_source, int(passed_source == "measured"), None
    cost = segment_transition_estimate(records, segment_index, exchanges, cycle_ms)
    if cost is not None:
        return cost, "segment-estimate", 1, None
    return PRIOR_TRANSITION_COST_S, "prior", 0, None


def transition_cost(run_dir, segment_index, exchanges, cycle_ms, passed_s=None, passed_source="prior",
                    new_nodes=False, target_nodes=None, ranks=None, target_path=None):
    """transition_cost_from over the records of ``<run_dir>/segments.jsonl``."""
    return transition_cost_from(segment_records(run_dir), segment_index, exchanges, cycle_ms,
                                passed_s, passed_source, new_nodes, target_nodes, ranks, target_path)


def acquisition_cost(records, passed_s=None):
    """(seconds, source) of a satellite acquisition.

    Measured acquisitions are the ``acquisition_s`` of the manager's "grow"
    events that granted slots (``gained_slots`` > 0): a request the pool
    cancelled after its grace period measures no latency. passed_s, the
    manager's estimate (its slowest measured acquisition, else the pool's
    declared bound), when given, labelled "measured" when it is the slowest
    measured acquisition (to the records' rounding of 1 ms) and "bound"
    otherwise (the manager then passes the pool's declared bound); without
    it, the slowest measured acquisition ("measured"), else
    ACQUISITION_BOUND_S ("bound").
    """
    measured = [float(item["acquisition_s"]) for item in records
                if item.get("event") == "grow" and isinstance(item.get("acquisition_s"), (int, float))
                and not isinstance(item.get("acquisition_s"), bool) and (item.get("gained_slots") or 0) > 0]
    slowest = max(max(measured), 0.0) if measured else None
    if passed_s is not None:
        passed = max(float(passed_s), 0.0)
        return passed, ("measured" if slowest is not None and abs(passed - slowest) <= 1e-3 else "bound")
    return (slowest, "measured") if slowest is not None else (ACQUISITION_BOUND_S, "bound")


# -- policy -------------------------------------------------------------------------------------

class Policy:
    """Priors, and the developer switches the simulator ablates; the manager uses the defaults.

    b_ms and g1_ms are priors, replaced by the run's own fits as soon as
    those are accepted. lazy, rollover and timers switch the lazy-capacity
    provisioning gate, the P1.3 rollover term and the timer-split CPU model
    off for an ablation; lazy_requests switches the gate back on for a
    count not measured yet beyond the slots held, the rule until 2026-11-19
    (mscouple/tests/test_controller.py was written against it and sets it).
    """

    b_ms = 0.0        # prior for the CPU active-service floor
    g1_ms = 0.0       # prior for the accelerator's growth per CPU rank
    lazy = True       # a gated change waits until its accumulated regret repays the transition
    lazy_requests = False   # True: a request for slots beyond those held waits for that gate too
    rollover = True   # fit a/n + b + c h(n) once three counts are observed
    timers = True     # split the CPU service by the LAMMPS Timer categories when the telemetry has them

    def __init__(self, **overrides):
        for key, value in overrides.items():
            if key.startswith("_") or not hasattr(Policy, key) or callable(getattr(Policy, key)):
                raise TypeError(f"unknown policy constant {key!r}")
            setattr(self, key, value)


# The regime's statistics use at most this many of its most recent steady
# windows. A bound on memory and consult cost, not a tuning value: with the
# measured 1.8% window scatter and the lag-1 autocorrelation 0.854 of the
# retained example_couette windows (about 80 independent windows in 1024)
# the median's standard error is near 0.25%, well below any decision
# threshold, so a longer span adds little precision; at the derived 1 s
# window it covers 17 min, beyond which drift, not sampling error,
# dominates the operating point.
STATS_SPAN = 1024


# A detected regime change closes the regime before it; its operating point is
# a measurement of the same count at another time and enters the
# between-segment variance, which so measures the load drift the run actually
# shows (slow common-mode drift of 2-5% between segments that a same-count pair
# a few seconds apart does not see). At most this many closed regimes per count
# are kept, the most recent ones: a bound on memory and cost, not a tuning
# value; a variance pooled from 32 of them has a relative standard error of
# 1/sqrt(2 x 32) = 12.5%, half the 25% bound MIN_EFFECTIVE sets.
MAX_CLOSED_REGIMES = 32


def pool_counts(observed):
    """{effective count: {cpu, var_cpu, members}}: counts closer than MIN_RELATIVE_SPREAD pooled.

    Sorted counts join the cluster of the smallest count within
    MIN_RELATIVE_SPREAD of them; a cluster is one observation, at the
    inverse-variance mean of its 1/n and of its CPU services (the model is
    linear in 1/n), with the combined variance. Counts that close identify
    neither a slope nor a floor (MIN_RELATIVE_SPREAD), so the fit takes them
    as one measurement rather than as two.
    """
    clusters = []
    for k in sorted(observed):
        if clusters and (k - clusters[-1][0]) / (k + clusters[-1][0]) < MIN_RELATIVE_SPREAD:
            clusters[-1].append(k)
        else:
            clusters.append([k])
    pooled = {}
    for members in clusters:
        weights = [1.0 / max(observed[k]["var_cpu"], 1e-300) for k in members]
        total = sum(weights)
        x = sum(w / k for w, k in zip(weights, members)) / total
        pooled[1.0 / x] = {"cpu": sum(w * observed[k]["cpu"] for w, k in zip(weights, members)) / total,
                           "var_cpu": 1.0 / total, "members": members}
    return pooled


def summarize_windows(windows):
    """Medians, relative standard errors and relative scatters of (cycle, cpu, gpu, ...) windows."""
    out = {"windows": len(windows)}
    for key, index in (("cycle", 0), ("cpu", 1), ("gpu", 2)):
        med, se, kappa, _ = relative_se([w[index] for w in windows])
        out[key], out[f"se_{key}"], out[f"kappa_{key}"] = med, se, kappa
    # the cycle's excess over the slower peer's active service, window by window: its
    # standard error calibrates the per-cycle imbalance scatter (_Model.calibrate);
    # measured in the same windows, it carries no drift between segments
    excess = [w[0] / max(w[1], w[2]) - 1.0 for w in windows if max(w[1], w[2]) > 0.0]
    if excess:
        _, sd, _, tau = summarize(excess)
        out["se_excess"] = MEDIAN_SE * sd / math.sqrt(max(1.0, len(excess) / tau))
    # the CPU peer's work (Pair + Neigh timers) and Comm timer, which split its service (_fit_timers),
    # when every window carries them
    if windows and all(len(w) > 7 and None not in (w[5], w[6], w[7]) for w in windows):
        for key, values in (("work", [w[5] + w[7] for w in windows]), ("comm", [w[6] for w in windows])):
            out[key], out[f"se_{key}"], _, _ = relative_se(values)
    return out


# -- telemetry of one segment ---------------------------------------------------------------------

class SegmentTelemetry:
    """Aligned monitor windows of one segment, read incrementally, and its regime.

    Each peer's file is tailed by byte offset; a window is used once both
    peers have reported it (aligned by ``cycle_start``). The first aligned
    window is the post-restart transient and is kept apart. Later windows
    enter the regime, a deque of at most STATS_SPAN entries of (cycle_ms,
    cpu_active_ms, gpu_active_ms, cpu ranks, cycles, and the CPU peer's
    Pair, Comm and Neigh timers, None without them); once the regime is
    stationary and spans ARM_EFFECTIVE effective windows, a CUSUM watches
    every new window and an alarm restarts the regime at the estimated
    change point. timers=False leaves the malleable peer's Timer
    categories out (None), as for a GPU-backed malleable peer, whose
    asynchronous kernels make them no split of its work.
    """

    def __init__(self, directory, cpu_peer, acc_peer, timers=True):
        self.directory = pathlib.Path(directory)
        self.timers = timers
        self.paths = (self.directory / f"{cpu_peer}_monitor.jsonl",
                      self.directory / f"{acc_peer}_monitor.jsonl")
        self.tails = tuple(monitor.MonitorTail(path) for path in self.paths)
        self.pending = ({}, {})
        self.latest = [None, None]
        self.windows = 0
        self.exchanges = 0
        self.first = None
        self.hosts = set()            # the CPU peer's hosts (short names), from the windows' solver_by_host
        self.steady_seen = 0
        self.regime = collections.deque(maxlen=STATS_SPAN)
        self.regime_exchanges = 0     # exchanges since the regime started (not bounded by the span)
        self.reference = None         # (median, scale) the CUSUM standardizes with
        self.cusum = [0.0, 0.0]       # upward and downward statistics
        self.run_length = [0, 0]      # windows since each statistic was last zero
        self.changes = 0
        self.last_change = None
        self.closed = []              # operating points of the regimes a detected change closed

    def exists(self):
        return all(path.exists() for path in self.paths)

    def update(self):
        for side, tail in enumerate(self.tails):
            for record in tail.read():
                start = int(record["cycle_start"])
                self.pending[side][start] = record
                if self.latest[side] is None or start > self.latest[side]:
                    self.latest[side] = start
        cpu, acc = self.pending
        for start in sorted(cpu.keys() & acc.keys()):
            self._add(cpu.pop(start), acc.pop(start))
        # a window the other peer has already passed can never align
        for side in (0, 1):
            other = self.latest[1 - side]
            if other is not None:
                for start in [s for s in self.pending[side] if s < other]:
                    del self.pending[side][start]

    def _add(self, cpu, acc):
        self.windows += 1
        self.exchanges += cpu["cycles"]
        # (cycle, cpu active, accelerator active, ranks, cycles, pair timer, comm timer, neigh timer):
        # the Timer categories attribute a prediction miss to the compute or the rest of the cycle
        # (_comm_excess) and split the CPU service for the model (_fit_timers)
        if self.timers:
            window = (cpu["cycle_ms_mean"], monitor.active_service_ms(cpu),
                      monitor.active_service_ms(acc), cpu["ranks"], cpu["cycles"],
                      _timer(cpu, "timer_pair_ms_mean"), _timer(cpu, "timer_comm_ms_mean"),
                      _timer(cpu, "timer_neigh_ms_mean"))
        else:
            window = (cpu["cycle_ms_mean"], monitor.active_service_ms(cpu),
                      monitor.active_service_ms(acc), cpu["ranks"], cpu["cycles"], None, None, None)
        by_host = cpu.get("solver_by_host")
        if isinstance(by_host, dict) and by_host:
            self.hosts = {str(h).split(".", 1)[0] for h in by_host}
        if self.first is None:
            self.first = window
            return
        self.steady_seen += 1
        self.regime.append(window)
        self.regime_exchanges += window[4]
        if self.reference is not None:
            self._watch(window)

    def _watch(self, window):
        center, scale = self.reference
        z = min(max((window[0] - center) / scale, -CUSUM_CLIP), CUSUM_CLIP)
        for side, sign in ((0, 1.0), (1, -1.0)):
            value = max(0.0, self.cusum[side] + sign * z - CUSUM_K)
            self.cusum[side] = value
            self.run_length[side] = self.run_length[side] + 1 if value > 0.0 else 0
        for side in (0, 1):
            if self.cusum[side] > CUSUM_H:
                keep = max(1, self.run_length[side])
                windows = list(self.regime)
                kept = windows[-keep:]
                if len(windows) - len(kept) >= MIN_EFFECTIVE:
                    # the level before the change point: a measurement of the same count at
                    # another time, which the between-segment variance pools (drift)
                    self.closed.append(summarize_windows(windows[:len(windows) - len(kept)]))
                self.regime.clear()
                self.regime.extend(kept)
                self.regime_exchanges = sum(w[4] for w in kept)
                self.changes += 1
                self.last_change = {"direction": "up" if side == 0 else "down",
                                    "reference_ms": center, "window": self.windows,
                                    "windows_kept": keep}
                self.reference = None
                self.cusum, self.run_length = [0.0, 0.0], [0, 0]
                return

    def drain(self):
        """Read the windows written after the last consult of a segment that ended, unwatched.

        They count toward the exchanges run at the count and extend the regime a
        verification or a relaunch pair matches against; the CUSUM no longer
        watches, so the final windows cannot cut that regime short.
        """
        self.reference = None
        self.update()

    def _drop_oldest(self, count):
        for _ in range(min(count, len(self.regime))):
            self.regime_exchanges -= self.regime.popleft()[4]

    def assess(self):
        """(stationary, reason, windows needed) of the regime; arms the CUSUM once it may."""
        xs = [w[0] for w in self.regime]
        n = len(xs)
        if n < 3:
            return False, f"{n} steady windows", 3
        med, sd, _, _ = summarize(xs)
        # The autocorrelation comes from the regime's recent half: a warm-up or a
        # level shift in its older part would read as strong autocorrelation and
        # demand a span the half test never gets to shed it with.
        _, _, _, tau = summarize(xs[n // 2:] if n >= 6 else xs)
        need = min(math.ceil(MIN_EFFECTIVE * tau), max(MIN_EFFECTIVE, STATS_SPAN // 2))
        if n < need:
            return False, f"{n} of the {need} steady windows the measured autocorrelation needs", need
        half = n // 2
        first, second = statistics.median(xs[:half]), statistics.median(xs[n - half:])
        bound = Z_TWO_SIDED * math.sqrt(2.0) * MEDIAN_SE * sd * math.sqrt(tau / half)
        if abs(second - first) > bound:
            self._drop_oldest(max(1, n // 4))
            return False, (f"the regime's halves differ ({first:.3f} vs {second:.3f} ms, "
                           f"bound {bound:.3f} ms); dropping its oldest quarter"), need
        # The CUSUM's scale and its span come from the regime without its bursts (_without_bursts):
        # a burst on a node (job 3: 8 windows at up to 5x the median) inflated the scale 45-50x
        # and blinded the CUSUM for the rest of the segment
        calm = _without_bursts(xs, med, sd)
        _, _, _, tau_calm = summarize(calm[n // 2:] if n >= 6 else calm)
        if self.reference is None and n >= ARM_EFFECTIVE * tau_calm:
            n_eff = n / tau_calm
            scatter = (max(sd, statistics.pstdev(calm)) * math.sqrt(tau_calm)
                       * (1.0 + Z / math.sqrt(2.0 * n_eff)))
            self.reference = (med, max(scatter, TIE * abs(med), 1e-12))
            self.cusum, self.run_length = [0.0, 0.0], [0, 0]
        return True, "stationary", need

    def operating_point(self):
        """Medians, relative standard errors and relative scatters of the regime."""
        return summarize_windows(list(self.regime) or ([self.first] if self.first is not None else []))

    def steady_count(self):
        """Steady windows in the segment; the lone first window while it is the only one."""
        return self.steady_seen or (1 if self.first is not None else 0)

    @property
    def skipped_lines(self):
        return sum(tail.skipped for tail in self.tails)


# -- the prediction model of one consult ----------------------------------------------------------

def ghost_shape(n):
    """Per-rank ghost shape without the geometry: n^(1/3), the large-n form of ghost/owned."""
    return n ** (1.0 / 3.0)


class _Model:
    """Predicted E[max] cycle at any count and the standard error of a saving (one consult)."""

    def __init__(self, n, observed, cpu_fit, acc_fit, kappa_cpu, kappa_gpu, shape, z=Z, gpu_quantile=None):
        self.n = n
        self.z = z                          # the quantile the lower bound takes (Z, or drift_quantile)
        self.observed = observed            # count -> dict(cpu, var_cpu, gpu, var_gpu)
        self.cpu_fit = cpu_fit
        self.acc_fit = acc_fit
        self.kappa = (kappa_cpu, kappa_gpu)
        self.shape = shape
        self.counts = sorted(observed)
        self.lo_obs, self.hi_obs = self.counts[0], self.counts[-1]
        # G(m) is never predicted below the smallest accelerator service measured: the
        # linear g1 term extrapolated to fewer ranks than any run would credit a release
        # with accelerator speed no segment has shown. A g1 accepted from the matched
        # windows of count-changing boundaries (drift-free) that span MIN_RELATIVE_SPREAD
        # and is conditioned (``separated``, _fit_accelerator) is extrapolated one step
        # further, to acc_low, the count whose pair with the smallest count measured spans
        # MIN_RELATIVE_SPREAD (the probe's own step), and held there below it (never below
        # zero): one boundary pair cannot tell a slope from a knee in the accelerator's
        # service, so each further release is measured before the line is trusted past it.
        # After a probe of the release direction (O1) the ordinary rule so follows the g1
        # it measured, one measured step at a time.
        self.acc_low = None
        self.g_floor = min(observed[k]["gpu"] for k in self.counts)
        if acc_fit.get("source") == "online" and acc_fit.get("separated"):
            self.acc_low = self.lo_obs * (1.0 - MIN_RELATIVE_SPREAD) / (1.0 + MIN_RELATIVE_SPREAD)
            self.g_floor = 0.0
        here = observed[n]
        self.here = here
        self.sd_gpu_now = math.sqrt(here.get("var_gpu_now", here["var_gpu"]))
        # A prediction anchored on the current count compares it with the running
        # segment's own measurement, taken with the accelerator's: only that
        # measurement's error applies, not the drift between segments (which moves
        # every count alike). Against a count measured at another time the drift does.
        self.sd_cpu_now = math.sqrt(here.get("var_cpu_now", here["var_cpu"]))
        self.sd_cpu_then = math.sqrt(here["var_cpu"])
        # observed counts whose own accelerator measurement refutes the anchored line
        self.gpu_refuted = self._gpu_refutations(gpu_quantile)
        # the per-cycle imbalance scatter (s, its standard deviation) and the record of its fit
        self.calibration = self.calibrate()
        self.floor_excess = self.calibration["floor_excess"] if self.calibration else 0.0
        used = self.calibration is not None and self.calibration["status"] == "used"
        self.s = self.calibration["scatter"] if used else 0.0
        self.sd_s = self.calibration["se_scatter"] if used else 0.0
        self.imbalance = (self.s, self.sd_s)
        self.s_n = self.s
        self.model_n = self.cycle(here["cpu"], here["gpu"], self.s_n)

    def cycle(self, cpu, gpu, s=0.0):
        """E[max] of the peers with the window scatter kappa and a per-cycle imbalance scatter s."""
        return expected_max(cpu, math.hypot(self.kappa[0], s) * abs(cpu),
                            gpu, math.hypot(self.kappa[1], s) * abs(gpu))

    def _theta(self, cpu, gpu, s):
        """Combined per-cycle scatter of the two peers at scatter s (ms)."""
        return math.hypot(math.hypot(self.kappa[0], s) * cpu, math.hypot(self.kappa[1], s) * gpu)

    def _invert(self, cpu, gpu, target):
        """The s at which cycle(cpu, gpu, s) reaches target, within [0, IMBALANCE_MAX] (bisection)."""
        if self.cycle(cpu, gpu) >= target:
            return 0.0
        lo, hi = 0.0, IMBALANCE_MAX
        if self.cycle(cpu, gpu, hi) <= target:
            return hi
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if self.cycle(cpu, gpu, mid) < target:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def _predicted_excess(self, obs, g0, s):
        return (1.0 + g0) * self.cycle(obs["cpu"], obs["gpu"], s) / self.cycle(obs["cpu"], obs["gpu"]) - 1.0

    def calibrate(self):
        """The per-cycle imbalance scatter s the measured cycle excess shows (a record), or None.

        The measured cycle exceeds max(active) by the per-cycle imbalance
        between the peers (E[max] of the per-cycle services, which the window
        scatter kappa understates; largest at balance, falling away from it)
        and by a constant part g0 (message latency, the monitor's own work):
        at count k it is (1 + g0) E[max](C_k, G_k; s). g0 is the smallest
        excess over the kappa model among the observed counts. s is
        identified at the count nearest balance (the smallest |ln(C/G)|, a
        measured order, whatever s is) among those whose excess lies
        significantly above g0 (Z, the errors of both): Clark's E[max] is
        inverted there, and at every other count whose peers lie within Z
        theta of each other at that scatter (theta their combined per-cycle
        scatter: where an inversion identifies s; the count nearest balance
        must itself lie there, else only the distributions' tail shows the
        excess); the run's s pools these inversions (inverse variance, the
        error scaled by their dispersion). An inversion that reaches
        IMBALANCE_MAX is no estimate. An s from one inversion, whose form no
        residual tests, has an error of at least CONDITIONING s
        (``model_form`` in the record). The other counts test the model in the
        directions that would make a decision wrong, with s moved Z of its
        error their way, and cap s rather than raise it:

        * a count farther from balance whose excess lies significantly above
          the model's carries a constant the scatter does not explain (the
          excess stays past balance: a constant of the regime, an output
          dump), so the head room the model predicts toward it is not all
          there: the constant is raised by that unexplained excess and s
          re-inverted over it (to zero when the excess stays at the
          near-balance level);
        * a count nearer balance whose excess lies significantly below the
          model's bounds s by its own inversion (a scatter read from a count
          too far out overstates the excess near balance).

        An excess below the model's far from balance is not a test: the
        normal distribution's tail is the model's weakest part, and there it
        errs toward less predicted head room. Without an identified scatter,
        or one capped to zero, the model is the kappa model (s = 0, the
        excess a constant per count that cancels between model predictions),
        and the record says why (``rejected``). So head room past the balance
        point is predicted where the excess shows it (the desktop's 3.19% at
        3 ranks against 0.06% at 2), and one count alone, or counts that
        contradict it, predict as the kappa model. None with fewer than two
        counts.
        """
        raw = {}
        for k in self.counts:
            obs = self.observed[k]
            base = self.cycle(obs["cpu"], obs["gpu"])
            if not obs.get("cycle") or base <= 0.0:
                continue
            var = obs.get("var_excess")
            if var is None:
                var = obs.get("var_cycle", 0.0) / obs["cycle"] ** 2
            raw[k] = (obs, obs["cycle"] / base - 1.0, max(var, EXCESS_RESOLUTION ** 2))
        if len(raw) < 2:
            return None
        k0 = min(raw, key=lambda k: (raw[k][1], k != self.n))
        g0, var0 = raw[k0][1], raw[k0][2]
        out = {"floor_excess": g0, "scatter": 0.0, "se_scatter": 0.0,
               "excess": {str(k): raw[k][1] for k in sorted(raw)}}

        def distance(k):
            obs = raw[k][0]
            return abs(math.log(obs["cpu"] / obs["gpu"])) if obs["cpu"] > 0.0 and obs["gpu"] > 0.0 else math.inf

        def significant(k, constant):
            return k != k0 and raw[k][1] - constant > Z * math.sqrt(raw[k][2] + var0)

        def inside(k, s):
            obs = raw[k][0]
            return abs(obs["cpu"] - obs["gpu"]) <= Z * self._theta(obs["cpu"], obs["gpu"], s)

        def inversion(k, constant):
            # (s, sd) at count k over the constant from its excess and the constant's errors; None
            # at the bound, where it is no estimate
            obs, e, var = raw[k]
            sd = math.sqrt(var + var0)
            base = self.cycle(obs["cpu"], obs["gpu"])

            def at(value):
                return self._invert(obs["cpu"], obs["gpu"], (1.0 + value) * base / (1.0 + constant))
            s = at(e)
            if s >= IMBALANCE_MAX:
                return None
            return s, 0.5 * (at(e + sd) - at(e - sd))

        def pooled(constant, members):
            # (s, sd, {count: s}) pooled by inverse variance, the error scaled by the dispersion
            estimates = {}
            for k in members:
                estimate = inversion(k, constant)
                if estimate is not None:
                    estimates[k] = estimate
            if not estimates:
                return None
            values = [(v, max(sd, TIE)) for v, sd in estimates.values()]
            weights = [1.0 / (sd * sd) for _, sd in values]
            total = sum(weights)
            mean = sum(w * v for w, (v, _) in zip(weights, values)) / total
            chi2 = sum(w * (v - mean) ** 2 for w, (v, _) in zip(weights, values))
            dof = len(values) - 1
            return mean, math.sqrt(max(1.0, chi2 / dof if dof else 1.0) / total), {
                k: v[0] for k, v in sorted(estimates.items())}

        evidence = sorted((k for k in raw if significant(k, g0)), key=distance)
        if not evidence:
            out.update(status="insignificant", rejected="no count's excess lies significantly above the constant")
            return out
        near = evidence[0]
        out["calibrated_at"] = near
        first = inversion(near, g0)
        if first is None:
            out.update(status="refuted", rejected=f"the excess at {near} ranks needs a scatter at the bound "
                                                  f"{IMBALANCE_MAX}")
            return out
        if not inside(near, first[0]):
            out.update(status="refuted",
                       rejected=f"only the tail of the per-cycle distributions shows the excess at {near} ranks")
            return out
        members = [near] + [k for k in raw if k not in (near, k0) and inside(k, first[0])]
        s, sd_s, counts = pooled(g0, members)
        others = sorted((k for k in raw if k not in members), key=distance)
        # A count farther from balance whose excess lies significantly above the model's (the
        # scatter moved Z of its error up) carries a constant the scatter does not explain (a
        # constant of the regime past balance, an output dump): the head room the model would
        # predict toward it is not there. The constant is raised by that unexplained excess and
        # the scatter re-inverted over it, which caps s (to zero when the excess stays at the
        # near-balance level).
        constant, capped_by = g0, None
        for k in others:
            obs, e, var = raw[k]
            if distance(k) <= distance(near) or not significant(k, g0):
                continue
            unexplained = e - self._predicted_excess(obs, g0, s + Z * sd_s)
            noise = Z * math.sqrt(var + var0)
            if unexplained > noise and g0 + unexplained > constant:
                constant, capped_by = g0 + unexplained, k
        if capped_by is not None:
            again = pooled(constant, members)
            s, sd_s, counts = again if again is not None else (0.0, 0.0, {})
            out["capped"] = {"by": capped_by, "constant": constant}
        # A count nearer balance whose excess lies significantly below the model's (the scatter
        # moved Z of its error down) bounds s by its own inversion: a scatter read from a count
        # too far out overstates the excess near balance.
        for k in others:
            obs, e, var = raw[k]
            if distance(k) >= distance(near):
                continue
            trial = max(0.0, s - Z * sd_s)
            if self._predicted_excess(obs, constant, trial) - e > Z * math.sqrt(var + var0):
                bound = inversion(k, constant)
                bound = bound[0] if bound is not None else 0.0
                if bound < s:
                    s = bound
                    out["capped"] = {"by": k, "constant": constant, "bounded_at": bound}
        if len(counts) < 2 and s > 0.0:
            # One inversion has no residual: nothing tests the model's form (normal per-cycle
            # services, an excess that is imbalance rather than a constant that grows with the
            # count), which the measured excess's standard error does not carry (the desktop's
            # 3 -> 6 predicted 3.4% faster at a 3.1% lower bound, measured 0.9%). Its error is
            # at least CONDITIONING of the scatter, the relative error at which an extrapolated
            # parameter is acted upon; a second inversion's dispersion measures it instead.
            floor = CONDITIONING * s
            if floor > sd_s:
                sd_s = floor
                out["model_form"] = True
        out.update(scatter=s, se_scatter=sd_s, counts={str(k): v for k, v in counts.items()})
        if s <= 0.0:
            out.update(status="refuted", scatter=0.0, se_scatter=0.0, rejected=(
                f"the excess at {out['capped']['by']} ranks leaves no head room the scatter calibrated at "
                f"{near} ranks would predict" if "capped" in out else "no scatter"))
            return out
        out["status"] = "used"
        return out

    def anchor(self, m):
        """Observed count nearest m in log scale, the current count on a tie.

        A flat model (no gain at a count not run) is anchored on the current
        count: "no gain" is relative to the count running, and a nearer
        count measured at another time would lend m its drift as a saving.
        """
        if self.cpu_fit["kind"] == "flat":
            return self.n
        return min(self.counts, key=lambda k: (abs(math.log(m / k)), k != self.n))

    def _cpu_increment(self, m, k):
        kind = self.cpu_fit["kind"]
        if kind == "flat":
            return 0.0, 0.0
        if kind == "prior":
            return None, 0.0
        if kind == "timers":
            return self.cpu_fit["increment"](m, k)
        a = self.cpu_fit["a"]
        g = [1.0 / m - 1.0 / k]
        if kind == "rollover":
            g.append(self.shape(m) - self.shape(k))
            value = a * g[0] + self.cpu_fit["c"] * g[1]
        else:
            value = a * g[0]
        cov = self.cpu_fit["cov"]
        var = sum(g[i] * cov[i][j] * g[j] for i in range(len(g)) for j in range(len(g)))
        return value, max(var, 0.0)

    def _cpu_at(self, m, k, anchor_cpu):
        increment, _ = self._cpu_increment(m, k)
        if increment is None:
            # the prior floor: a from the anchor alone, C(m) = (C(k) - b0) k / m + b0; a count
            # pooled with close ones (pool_counts) anchors at their pooled observation
            pooled = (self.cpu_fit.get("anchors") or {}).get(k)
            if pooled is not None:
                anchor_cpu, k = pooled[1] + (anchor_cpu - self.observed[k]["cpu"]), pooled[0]
            floor = min(self.cpu_fit["b"], anchor_cpu)
            return (anchor_cpu - floor) * k / m + floor
        return anchor_cpu + increment

    def misfit_sd(self, m, k=None):
        """Model misfit at m: the residual scale, growing with the log distance outside the counts.

        The timer split's prediction from the current count to a larger one
        takes the misfit without the pairs that straddle blamed hosts
        (``misfit_kept``, _fit_timers): the hosts it runs on stay in the
        allocation above it, and its own measurement carries them.
        """
        s = self.cpu_fit.get("misfit", 0.0)
        if k == self.n and m > self.n and "misfit_kept" in self.cpu_fit:
            s = self.cpu_fit["misfit_kept"]
        if not s:
            return 0.0
        if m > self.hi_obs:
            reach = math.log2(m / self.hi_obs)
        elif m < self.lo_obs:
            reach = math.log2(self.lo_obs / m)
        else:
            reach = 0.0
        return s * (1.0 + reach)

    def _gpu_refutations(self, quantile):
        """{observed count: (its accelerator service, sd)} where that measurement refutes the line.

        The line G(n) + g1 (k - n) is the accelerator's service at an observed
        count k unless k's own measurement (its segments, each with the
        between-segment variance) lies off the line by more than quantile
        standard deviations of the difference (k's error, the current
        measurement's with the drift, g1's over k - n): the drift enters in
        full once, through the current count's drift-inclusive variance, as
        for the CPU service, since averaging many past segments of k
        estimates k's mean level, not its level now. A service that depends on the CPU
        count in a way the linear g1 misses (the host's service slowing some
        tens of seconds into a larger CPU load, which the matched windows of
        a boundary do not reach; a per-node step), shown beyond the drift the
        run measured. quantile is the drift quantile of the accelerator's
        between-segment variance, None while no same-count pair has measured
        any drift: a difference between counts measured at different times
        is then unattributable, and the line stands everywhere.
        """
        if quantile is None:
            return {}
        here = self.observed[self.n]
        g1, var_g1 = self.acc_fit["g1"], self.acc_fit.get("var_g1", 0.0)
        # the drift part of the current measurement's variance; the prediction at k from k's
        # own measurement carries it (the saving's term for the current measurement has its
        # within-segment error only)
        drift = max(here.get("var_gpu", 0.0) - self.sd_gpu_now ** 2, 0.0)
        out = {}
        for k in self.counts:
            obs = self.observed[k]
            if k == self.n or not obs.get("gpu"):
                continue
            var_k = max(obs.get("var_gpu", 0.0), 0.0) + drift
            var = var_k + self.sd_gpu_now ** 2 + var_g1 * (k - self.n) ** 2
            if abs(obs["gpu"] - here["gpu"] - g1 * (k - self.n)) > quantile * math.sqrt(var):
                out[k] = (obs["gpu"], math.sqrt(var_k))
        return out

    def _gpu_correction(self, m, shift=0.0, measured_shift=0.0):
        """(correction of the line at m, its dependence on g1): the refuted counts' measurements.

        At a refuted observed count its measurement replaces the line (either
        sign). Between the observed counts bracketing an unobserved m, a
        refuted count measured above the line (slower) raises the line
        linearly toward it, and beyond the outermost observed count its
        excess is held; a refuted count measured below the line lends an
        unobserved count nothing, so the correction only ever makes a count
        not run slower, never faster (the host's service does not fall as
        CPU ranks are added). shift moves the current measurement,
        measured_shift every refuted measurement by that many of its
        standard deviations (error terms).
        """
        refuted = self.gpu_refuted
        if not refuted:
            return 0.0, 0.0
        here, g1 = self.observed[self.n]["gpu"] + shift, self.acc_fit["g1"]

        def excess(k):
            value, sd = refuted[k]
            return value + measured_shift * sd - here - g1 * (k - self.n)
        if m in refuted:
            return excess(m), -(m - self.n)
        if m in self.observed:
            return 0.0, 0.0
        counts = self.counts
        index = bisect.bisect_left(counts, m)
        if index == 0:
            weights = [(counts[0], 1.0)]
        elif index == len(counts):
            weights = [(counts[-1], 1.0)]
        else:
            lo, hi = counts[index - 1], counts[index]
            weights = [(lo, (hi - m) / (hi - lo)), (hi, (m - lo) / (hi - lo))]
        value, slope = 0.0, 0.0
        for k, w in weights:
            if k in refuted and excess(k) > 0.0:
                value += w * excess(k)
                slope -= w * (k - self.n)
        return value, slope

    def _gpu_at(self, m, shift=0.0, measured_shift=0.0):
        """G(m) = G(n) + g1 (m - n) from the current count's measurement, never below the floor
        (nor, below acc_low, below the line's value there).

        The accelerator peer's service does not depend on the CPU count
        except through g1, so the current segment's measurement is the
        estimate at every count, measured or not: a count measured earlier
        carries the load drift since then (2-5% under slow drift), which in
        an accelerator-bound run would read as a saving of one count over
        another. The exception is an observed count whose measurement
        refutes that line beyond the drift the run measured
        (_gpu_refutations, _gpu_correction): there the measurement stands,
        so a count measured faster than the one running now can be
        revisited, and one measured slower is not retried on the line's
        optimism. shift moves the current measurement, measured_shift the
        refuted measurements (error terms).
        """
        here = self.observed[self.n]
        correction, _ = self._gpu_correction(m, shift, measured_shift)
        return max(here["gpu"] + shift + self.acc_fit["g1"] * (self._acc_count(m) - self.n) + correction,
                   self.g_floor)

    def _acc_count(self, m):
        """The count the accelerator's line is evaluated at for m: m, or acc_low below it (see __init__)."""
        return m if self.acc_low is None else max(m, self.acc_low)

    def evaluate(self, m):
        """(model cycle at m, saving against the current count, its standard error, C(m), G(m)).

        The standard error adds, in quadrature, one contribution per
        independent error: the current and anchor CPU operating points, the
        current accelerator measurement (which moves G at m and at n
        together), the fit's increment, its misfit, g1 and the run's
        imbalance scatter (calibrate), one parameter, which so moves the
        model at m and at n together. Each contribution
        is the fall of the saving when that error moves by z standard
        deviations (the quantile of the lower bound) in the direction that
        lowers it, divided by z: for a
        saving linear in the error this is the usual one-standard-deviation
        change, and where max(C, G) bends it (a predicted C(m) just below G
        with a large increment error) it is the change at the lower bound
        itself, which a one-standard-deviation step under the max hides.
        """
        here = self.here
        cpu_n, gpu_n, s_n = here["cpu"], here["gpu"], self.s_n
        s_m, sd_s = self.s, self.sd_s
        # per independent error: z -> (C(m), G(m), model at n[, s at m]) moved by z deviations
        terms = []
        gpu = self._gpu_at(m)
        if m in self.observed:
            obs = self.observed[m]
            cpu = obs["cpu"]
            sd_m, sd_n = math.sqrt(obs["var_cpu"]), self.sd_cpu_then
            terms.append(lambda s: (cpu + s * sd_m, gpu, self.model_n))
            terms.append(lambda s: (cpu, gpu, self.cycle(cpu_n + s * sd_n, gpu_n, s_n)))
        else:
            k = self.anchor(m)
            obs = self.observed[k]
            cpu = self._cpu_at(m, k, obs["cpu"])
            if k == self.n:
                sd_k = self.sd_cpu_now
                terms.append(lambda s: (self._cpu_at(m, k, cpu_n + s * sd_k), gpu,
                                        self.cycle(cpu_n + s * sd_k, gpu_n, s_n)))
            else:
                sd_k, sd_n = math.sqrt(obs["var_cpu"]), self.sd_cpu_then
                terms.append(lambda s: (self._cpu_at(m, k, obs["cpu"] + s * sd_k), gpu, self.model_n))
                terms.append(lambda s: (cpu, gpu, self.cycle(cpu_n + s * sd_n, gpu_n, s_n)))
            _, var_increment = self._cpu_increment(m, k)
            extra = math.sqrt(var_increment + (self.misfit_sd(m, k) * cpu) ** 2)
            if extra > 0.0:
                terms.append(lambda s: (cpu + s * extra, gpu, self.model_n))
        sd_g = self.sd_gpu_now
        terms.append(lambda s: (cpu, self._gpu_at(m, s * sd_g), self.cycle(cpu_n, gpu_n + s * sd_g, s_n)))
        correction, slope = self._gpu_correction(m)
        if correction:
            # the refuted counts' own measurements (with the drift), independent of the current one
            terms.append(lambda s: (cpu, self._gpu_at(m, 0.0, s), self.model_n))
        sd_g1 = math.sqrt(self.acc_fit.get("var_g1", 0.0)) * abs(self._acc_count(m) - self.n + slope)
        if sd_g1 > 0.0:
            terms.append(lambda s: (cpu, max(gpu + s * sd_g1, self.g_floor), self.model_n))
        if sd_s > 0.0:
            # the run's calibrated imbalance scatter, one parameter: its error moves the
            # model at m and at n together (a head-room saving past balance rests on it)
            def scatter_term(s):
                shifted = max(0.0, s_m + s * sd_s)
                return cpu, gpu, self.cycle(cpu_n, gpu_n, shifted), shifted
            terms.append(scatter_term)
        model_m = self.cycle(cpu, gpu, s_m)
        saving = self.model_n - model_m
        var = 0.0
        for term in terms:
            fall = 0.0
            for s in (self.z, -self.z):
                shifted = term(s)
                s_shift = shifted[3] if len(shifted) > 3 else s_m
                fall = max(fall, saving - (shifted[2] - self.cycle(shifted[0], shifted[1], s_shift)))
            var += (fall / self.z) ** 2
        return model_m, saving, math.sqrt(var), cpu, gpu


# -- the controller -------------------------------------------------------------------------------

class Controller:
    """The decision rule, held by the manager for the run (contract G1).

    consult() is called after each new telemetry window of a running
    segment (the manager) or once per finished segment (the Couette
    harness, through main()); reject() records an acceptance-test
    rejection. Both append their record to ``decisions.jsonl`` (a hold
    that repeats the state of the record before it at a geometric rate,
    RECORD_STATE_KEYS) and return

        {"choice", "action", "reason", "stationary", "converged",
         "cpu_bound", "predicted_ms", "needs_slots", "record"}

    Holding the current count, a revert to the count a verification
    returns to, and a return to the count a probe left (its record marked
    ``probe_return``) are allowed whether or not they are candidates (the
    count running, the known-good count a failed change left, and the count
    a probe left, which a user's -np N or the manager's derived start may
    have put off the grid); any other choice is a member of ``candidates``
    when they are given, or the balance count, a member of ``grid_counts``
    (``_balance_count``). Every choice but the hold is at most
    ``reachable_ceiling`` and not banned: a revert never returns a banned
    count, and the count a probe left is offered only while it is unbanned
    and reachable. The exception is a forced release when every count the
    slots place is banned (or none is a candidate): it lands on the
    largest of them, and its reason says so. When the count left is banned or unreachable and no
    other count is allowed and eligible, the choice is to hold the count
    running, banned or not, since nothing else may be launched.
    """

    def __init__(self, run_dir, cpu_peer, acc_peer, min_ranks=1, policy=None, accelerated=False):
        """accelerated: the malleable peer runs on GPUs (GPU-node growth; its count is GPU ranks, its
        partner the CPU peer on the cores of the nodes in use). Its LAMMPS Timer categories are then not
        read (SegmentTelemetry), since asynchronous kernels make them no split of its work, so its
        service is modelled as a/n + b (the prior at one count) and the comm excess, which compares
        them, is not tested; the manager passes no slow_hosts either."""
        self.run_dir = pathlib.Path(run_dir)
        self.decisions_path = self.run_dir / "decisions.jsonl"
        self.cpu_peer = cpu_peer
        self.acc_peer = acc_peer
        self.min_ranks = max(1, int(min_ranks))
        self.policy = policy if policy is not None else Policy()
        self.accelerated = bool(accelerated)
        self.banned = set()        # exact counts: acceptance-test rejections and older records' bans
        self.ban_above = None      # after a failed growth: counts at or above it
        self.ban_below = None      # after a failed release: counts at or below it
        # the smallest count a growth to which was measured significantly slower over
        # matched windows: the prior's ideal scaling is refuted for an unidentified fit
        # (_fit_cpu), tied to that measurement rather than to the ban, so a ban's expiry
        # does not bring the refuted prior back
        self.refuted_above = None
        # counts a growth to which was measured slower within the bound (reverted on the
        # point estimate): banned alone, and expiring with the region bans
        self.ban_counts = set()
        self.observations = {}     # (segment dir, ranks) -> that segment's stationary operating point
        self.regime_changes = 0    # regime changes detected in the run
        self.last = None           # compact copy of the latest decision record
        self.pending = None        # a change awaiting verification at the count launched
        self.records = 0
        self.telemetry = None      # SegmentTelemetry of the segment being consulted
        # (segment dir, cycle times of its last regime, accelerator services, rank count)
        self.previous_regime = None
        self._older_regime = None    # the one before, kept while a verification waits
        self._changes_seen = 0
        self._expiry = None        # a regime change awaiting its stationary level (ban expiry)
        # exchanges run at the count running since a change launched it, summed over
        # its segments (null relaunch, safety boundaries, continuation): (segment dir,
        # count, exchanges before that segment, exchanges up to its latest consult) of
        # the latest record, and the part of the running segment's count earlier
        # segments ran
        self._count_run = None
        self._segment_ranks = None
        self._count_base = 0
        # lazy capacity provisioning (ski rental): the time a move would have saved since a
        # count became eligible, accumulated from consult to consult at the count running;
        # the exchanges already credited (lazy_mark); the range of counts already
        # evaluated at a stationary consult of this count (lazy_seen)
        self._regret = 0.0
        self._regret_side = None   # the move the regret was accrued for: +1 growth, -1 release
        self._lazy_mark = 0
        self._lazy_seen = None
        self._shape_cache = None   # (geometry key, h(n)) of the rollover term
        self._closed_seen = 0      # closed regimes of the segment consulted already taken
        # relaunch pairs: (relative change, its within variance) of matched windows across
        # a same-count boundary (the null relaunch first); the segment whose windows the
        # running segment's first stationary regime is still to be matched against
        self._relaunch = collections.deque(maxlen=MAX_CLOSED_REGIMES)
        self._startup_step = None   # (change, within variance) of the start-up segment's null relaunch
        self._relaunch_due = None
        # the accelerator's service in matched windows on the two sides of the relaunch
        # pairs, (relative change, within variance), and of each count-changing boundary,
        # (count before, count after, service before in ms, relative change, within
        # variance): the drift-free evidence the slope g1 is fitted from (_fit_accelerator)
        self._relaunch_gpu = collections.deque(maxlen=MAX_CLOSED_REGIMES)
        self._accelerator_pairs = collections.deque(maxlen=MAX_CLOSED_REGIMES)
        self._change_due = None
        # whether the segment consulted reached a stationary consult: only such a segment's
        # windows are matched across its boundary (a crashed or cut segment adds nothing)
        self._seg_stationary = False
        # segments the manager retried after a failure (forget_segment, or its retry events
        # in segments.jsonl on a reload): no window of theirs is matched with anything, and no
        # change they decided is verified
        self._failed_dirs = set()
        # a retry is pending (forget_segment): the next boundary forms no pair at all, also
        # when the failed segment died before the controller read it
        self._unpaired = False
        # a comm excess (verification of a growth: the cycle missed its prediction and the rest
        # of the cycle outside the pair compute rose, _comm_excess), or slower cores the manager's
        # per-host test found among the hosts it added (_slow_core_excess), awaiting the manager's replacement
        # of the hosts the boundary added: the change verified, the segment, the prediction; the
        # segments whose measurement that replacement set aside (replace_hosts); and whether a
        # replacement ran no faster than the blamed hosts, which refutes the blame for the run
        self._replace = None
        self._tainted_dirs = set()
        self._blame_refuted = False
        # a replacement not yet confirmed faster than the blamed segment at its verification:
        # judged again over the replacement segment's later windows, and on all of them once that
        # segment ends (_replacement_due_check); the verdict of a segment left, written into the
        # next consult's record
        self._replacement_due = None
        self._due_verdict = None
        # the hosts the manager blamed for a comm excess (its comm_excess events in segments.jsonl,
        # short names): a pair of counts one of which ran on them and one not measures those hosts
        # rather than the model's form (_fit_timers); none once a replacement refuted the blame
        self._blamed_hosts = set()
        # the count a manager's probe left (Probe): a return target the pool keeps, candidate or
        # not, so a probe that measured slower can be undone under the ordinary rule
        self.probe_home = None
        self._state = None         # state of the latest record written (RECORD_STATE_KEYS)
        self._interval = 1         # unchanged holds between written records, doubling
        self._skipped = 0          # consults since the latest record written
        self._observed_dirs = set()   # segments whose first stationary record was written
        self._probe_written = False   # whether the latest record written named a probe
        self._segment_log = monitor.JsonlTail(self.run_dir / "segments.jsonl")
        self._transitions = []     # compact transition events of segments.jsonl
        self._segment_walls = {}   # segment index -> compact record of that finished segment
        self._reload()

    # -- history ---------------------------------------------------------------

    def _reload(self):
        if not self.decisions_path.exists():
            return
        with open(self.decisions_path, "rb") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue      # a damaged or half-written line
                if isinstance(record, dict):
                    self._absorb(record)
        # a replaced segment's measurement is set aside, as the controller that ran it did once its
        # telemetry left that segment (_segment, replace_hosts)
        for d in self._tainted_dirs:
            self._drop_observations(d)

    def _absorb(self, record, own=False):
        self.banned.update(int(n) for n in record.get("banned", []) or [])
        # a controller record ("banned" present) states every region ban it holds, so a key it
        # lacks has expired (a reload after a ban expiry must not restore the ban); the
        # manager's records state none and leave them as they are
        for key in ("ban_above", "ban_below", "refuted_above"):
            if key in record or "banned" in record:
                setattr(self, key, record.get(key))
        if "ban_counts" in record or "banned" in record:
            self.ban_counts = {int(m) for m in record.get("ban_counts") or []}
        self.regime_changes = int(record.get("regime_changes") or self.regime_changes)
        ranks = record.get("current_ranks")
        op = record.get("operating_point")
        # Gate B records say whether their telemetry was stationary; only a
        # stationary one carries an operating point, and only that is an
        # observation (a segment cut short before it is stationary adds nothing)
        gate_b = "stationary" in record or "operating_point" in record
        if ranks and isinstance(op, dict) and op.get("cpu") is not None and record.get("stationary", True):
            self.observations[(str(record.get("segment_dir")), int(ranks))] = dict(op)
        elif ranks and not gate_b and record.get("cpu_active_ms") is not None:
            # a record written before Gate B: the segment's medians without their errors
            self.observations[(str(record.get("segment_dir")), int(ranks))] = {
                "cycle": record.get("t_current_ms") or record["cpu_active_ms"],
                "cpu": float(record["cpu_active_ms"]),
                "gpu": record.get("gpu_active_ms") or 0.0}
        pair = record.get("relaunch_pair")
        if isinstance(pair, dict) and pair.get("change") is not None and _startup_segment(pair.get("previous_dir")):
            self._startup_step = (float(pair["change"]), float(pair.get("within_var") or 0.0))
        if isinstance(pair, dict) and pair.get("change") is not None and not own:
            self._relaunch.append((float(pair["change"]), float(pair.get("within_var") or 0.0)))
            if pair.get("gpu_change") is not None:
                self._relaunch_gpu.append((float(pair["gpu_change"]), float(pair.get("gpu_within_var") or 0.0)))
        acc = record.get("accelerator_pair")
        if isinstance(acc, dict) and acc.get("change") is not None and not own:
            try:
                self._accelerator_pairs.append(self._accelerator_entry(acc))
            except (KeyError, TypeError, ValueError):
                pass      # a damaged record: the slope is fitted from the other pairs
        for op in record.get("closed_regimes") or []:
            if ranks and isinstance(op, dict) and op.get("cpu") is not None:
                self._add_closed(str(record.get("segment_dir")), int(ranks), op)
        if ranks and record.get("exchanges_at_count") is not None and not own:
            # a reloaded history; this controller's own records leave its running state as it is
            self._count_run = (str(record.get("segment_dir")), int(ranks),
                               int(record.get("exchanges_before") or 0), int(record["exchanges_at_count"]))
            lazy = record.get("lazy_regret") or 0.0
            # older records kept one regret per count: the move's is the largest of them
            self._regret = (max((float(v) for v in lazy.values()), default=0.0) if isinstance(lazy, dict)
                            else float(lazy))
            side = record.get("lazy_side")
            self._regret_side = side if side in (1, -1) and self._regret else None
            self._lazy_mark = int(record.get("lazy_mark") or 0)
            seen = record.get("lazy_seen")
            self._lazy_seen = (int(seen[0]), int(seen[1])) if isinstance(seen, list) and len(seen) == 2 else None
        if record.get("probe") is True and record.get("current_ranks"):
            self.probe_home = int(record["current_ranks"])
        if record.get("tainted_dir"):
            self._tainted_dirs.add(str(record["tainted_dir"]))
            self._failed_dirs.add(str(record["tainted_dir"]))
        if record.get("comm_excess_again"):
            self._blame_refuted = True
        if "banned" in record:
            # a controller record carries the replacement comparison still pending, if any
            self._replacement_due = record.get("replacement_due")
        self.pending = record.get("pending_verification")
        self.last = {key: record.get(key) for key in
                     ("segment", "segment_dir", "current_ranks", "applied_ranks", "choice",
                      "action", "t_current_ms", "relative_saving", "reverted_from", "forced",
                      "start_snap", "probe", "revert_home", "t_pick_ms", "se_saving_ms")}
        self.records += 1

    def _add_closed(self, segment_dir, ranks, op):
        """A closed regime's operating point as an observation, at most MAX_CLOSED_REGIMES per count."""
        key = (f"{segment_dir}#regime{op.get('regime', 0)}", ranks)
        self.observations[key] = {k: v for k, v in op.items() if k != "regime"}
        closed = [k for k in self.observations if k[1] == ranks and "#regime" in k[0]]
        for old in closed[:max(0, len(closed) - MAX_CLOSED_REGIMES)]:
            del self.observations[old]

    def absorb(self, record):
        """Take a record another writer (the manager) appended to decisions.jsonl into the history.

        The same update a reload applies, without re-reading the file, so the
        telemetry offsets and the regime of the segment before a change (the
        verification's matched windows) survive the manager's own records.
        """
        if isinstance(record, dict):
            self._absorb(record)

    def forget_segment(self, segment_dir):
        """A segment the manager retries after a failure: nothing is paired across the retry boundary.

        The retry resumes from the checkpoint the failed segment started from,
        so its first windows re-run the failed segment's cycles: the boundary
        to the retry forms no relaunch or accelerator pair (with the failed
        segment, or with the one before it when the failed segment died
        before the controller read it), and a change the failed segment
        decided, never launched, is not verified. What the failed segment
        measured before it failed stays: an operating point it reached (a
        stationary consult) and a pair across its own first boundary.
        """
        self._failed_dirs.add(str(pathlib.Path(segment_dir)))
        self._unpaired = True

    def replace_hosts(self, segment_dir):
        """The manager replaced the hosts a comm excess blamed at the boundary after `segment_dir`.

        The segment's measurement is set aside: its operating point and
        closed regimes leave the model once the next segment is consulted,
        no window of it is matched across a boundary (a same-count pair with
        it would read as drift), and the count is measured again on the
        replacement hosts, verified against the segment before the change as
        the change itself was (_note_transition). Written to the history as
        a record, so a reload sets the segment aside too.
        """
        d = str(pathlib.Path(segment_dir))
        self._tainted_dirs.add(d)
        self._failed_dirs.add(d)
        if self._replace is not None and self._replace.get("segment_dir") == d:
            self._replace["confirmed"] = True
        last = self.last or {}
        self._write({"segment_dir": d, "current_ranks": last.get("current_ranks"),
                     "choice": last.get("current_ranks"), "action": "replaced", "tainted_dir": d,
                     "reason": "the hosts a comm excess blamed were replaced at the boundary; the segment's "
                               "measurement is set aside and the count is measured again"})

    def replacement_refused(self, segment_dir):
        """The manager cannot replace the hosts a comm excess blamed (the boundary added none, or no slots
        could be acquired): the measurement stands and the ordinary rule decides from it."""
        if self._replace is not None and self._replace.get("segment_dir") == str(pathlib.Path(segment_dir)):
            self._replace = None

    def _drop_observations(self, segment_dir):
        for key in [k for k in self.observations if k[0] == segment_dir or k[0].startswith(segment_dir + "#")]:
            del self.observations[key]

    def _write(self, record):
        # the record returned and the one written agree; a hold that repeats the state of
        # the record before it is written at a geometric rate (RECORD_STATE_KEYS)
        compact = _compact(record)
        record.clear()
        record.update(compact)
        state = json.dumps([record.get(key) for key in RECORD_STATE_KEYS], sort_keys=True, default=str)
        # a verification that waits for more windows is no event: it is still pending, and
        # the pending verification (state) is what a reload takes
        waiting = (record.get("action") == "hold" and record.get("pending_verification") is not None
                   and (record.get("verification") or {}).get("inconclusive"))
        event = record.get("action") != "hold" or any(key in record for key in RECORD_EVENT_KEYS
                                                      if not (waiting and key == "verification"))
        if record.get("stationary") and record.get("segment_dir") not in self._observed_dirs:
            self._observed_dirs.add(record.get("segment_dir"))
            event = True
        if record.get("probe_pick") is not None and not self._probe_written:
            # a hold that names a probe after a record that named none (the decision a safety
            # boundary's probe rests on, also after a regime change); a key of the state would
            # rewrite every hold that alternates with a non-stationary one
            event = True
        if state != self._state:
            self._state, self._interval = state, 1
        elif event:
            pass          # written; an event (a regime change, a relaunch pair) leaves the state and its rate
        elif self._skipped + 1 < self._interval:
            self._skipped += 1
            self._absorb(record, own=True)
            return
        else:
            self._interval = min(2 * self._interval, STATS_SPAN)
        if self._skipped:
            record["consults"] = self._skipped + 1
        self._skipped = 0
        self._probe_written = record.get("probe_pick") is not None
        with open(self.decisions_path, "a") as handle:
            handle.write(json.dumps(record) + "\n")
        self._absorb(record, own=True)

    def _segment_records(self):
        """Compact transition events and finished-segment records of segments.jsonl so far."""
        for item in self._segment_log.read():
            if not isinstance(item, dict):
                continue
            if item.get("event") == "transition":
                if _cost_value(item):
                    self._transitions.append({key: item.get(key) for key in
                                              ("event", "segment", "cost_s", "nodes", "launch_path")})
            elif item.get("event") == "grow":
                if isinstance(item.get("acquisition_s"), (int, float)):
                    self._transitions.append({"event": "grow", "acquisition_s": item["acquisition_s"],
                                              "gained_slots": item.get("gained_slots")})
            elif item.get("event") == "comm_excess":
                # the hosts the manager blamed (Manager.replacement_ready), replaced or not
                self._blamed_hosts.update(str(h).split(".", 1)[0] for h in item.get("blamed_hosts") or [])
            elif item.get("event") == "retry":
                # the manager's retry of a failed segment: a reload learns of it here
                # (forget_segment tells a controller held through the failure)
                if isinstance(item.get("failed_segment"), int):
                    self._failed_dirs.add(str(self.run_dir / f"seg{item['failed_segment']:02d}"))
            elif "event" not in item and item.get("segment") is not None:
                self._segment_walls[item["segment"]] = {"segment": item["segment"],
                                                        "wall_s": item.get("wall_s")}
        return self._transitions + list(self._segment_walls.values())

    def _segment(self, segment_dir, n):
        key = pathlib.Path(segment_dir)
        if self.telemetry is None or self.telemetry.directory != key:
            self._older_regime = self.previous_regime
            ran = self._count_run
            measured = (self.telemetry is not None and self._seg_stationary and not self._unpaired
                        and str(self.telemetry.directory) not in self._failed_dirs)
            self._unpaired = False
            if self.telemetry is not None:
                self.telemetry.drain()        # the windows written after its last consult
                left = str(self.telemetry.directory)
                if self._replacement_due is not None and self._replacement_due["segment_dir"] == left:
                    # the replacement segment ended before its comparison resolved: all its windows decide
                    self._due_verdict = self._replacement_due_check(self.telemetry, final=True)
                if left in self._tainted_dirs:
                    # measured on hosts a comm excess blamed, which the manager replaced at the
                    # boundary (replace_hosts): not a measurement of the count
                    self._drop_observations(left)
                if self._replace is not None and self._replace.get("segment_dir") == left \
                        and not self._replace.get("confirmed"):
                    self._replace = None      # the manager did not replace the hosts: the measurement stands
                if self.telemetry.regime and measured:
                    # only a segment that reached a stationary consult is matched across its
                    # boundary: one that crashed or was cut before adds nothing to the model,
                    # its windows included, and one the manager retried (forget_segment) is
                    # matched across no boundary
                    self.previous_regime = (str(self.telemetry.directory),
                                            [w[0] for w in self.telemetry.regime],
                                            [w[2] for w in self.telemetry.regime], self._segment_ranks,
                                            [(w[5], w[6]) for w in self.telemetry.regime])
                ran = (str(self.telemetry.directory), self._segment_ranks, self._count_base,
                       self._count_base + self.telemetry.exchanges)
            # the exchanges already run at this count carry over when the count did
            # not change at the boundary (a null, safety or continuation relaunch); a
            # controller re-created inside a segment reads that segment again from its start
            self._relaunch_due = None
            self._change_due = None
            if ran and ran[1] != n and measured and ran[0] != str(key):
                self._change_due = ran[0]     # a count-changing boundary seen in process
            if ran and ran[1] == n and self.telemetry is None and ran[0] != str(key):
                # a reloaded history whose count carries into a new segment (a continuation
                # job): its latest record may be a hold written at the geometric rate
                # (RECORD_STATE_KEYS), so the exchanges its segment ran are read from that
                # segment's monitor files; the consults since its lazy mark then credit the
                # regret those unwritten holds accrued
                ran = self._recount(ran)
            if ran and ran[1] == n:
                self._count_base = ran[2] if ran[0] == str(key) else ran[3]
                if measured and ran[0] != str(key):
                    self._relaunch_due = ran[0]
                if self.telemetry is None and ran[0] == str(key):
                    # a reloaded history consulting its latest segment again: the segment
                    # is read from its start, so its exchanges are credited afresh
                    self._regret, self._lazy_mark, self._lazy_seen = 0.0, ran[2], None
                    self._regret_side = None
            else:
                self._count_base = 0
                self._regret, self._lazy_mark, self._lazy_seen = 0.0, 0, None   # a new count
                self._regret_side = None
            self.telemetry = SegmentTelemetry(key, self.cpu_peer, self.acc_peer, timers=not self.accelerated)
            self._segment_ranks = n
            self._seg_stationary = False
            self._changes_seen = 0
            self._closed_seen = 0
        return self.telemetry

    def _recount(self, ran):
        """ran (segment dir, count, exchanges before, exchanges up to its record) with that segment's
        exchanges read from its monitor files (the aligned windows, as a consult counts them)."""
        try:
            seg = SegmentTelemetry(ran[0], self.cpu_peer, self.acc_peer, timers=not self.accelerated)
            if not seg.exists():
                return ran
            seg.update()
        except (OSError, ValueError, KeyError, TypeError):
            return ran
        return ran[0], ran[1], ran[2], max(ran[3], ran[2] + seg.exchanges)

    def _note_transition(self, segment_dir, applied):
        """At a segment's first consult: a change the previous segment decided awaits verification.

        A verification the previous segment could not complete (it ended
        before its telemetry was stationary) carries over when this segment
        runs at the count that change launched; it is dropped when the count
        moved again.
        """
        last = self.last
        if last is None or last.get("segment_dir") == str(segment_dir):
            return
        waiting, self.pending = self.pending, None
        rep = self._replace
        if rep is not None and rep.get("confirmed"):
            self._replace = None
            if applied == rep["to"]:
                # the hosts a comm excess blamed were replaced at the boundary (replace_hosts): the
                # count is measured again, verified against the segment before the change as the
                # change itself was, and compared with the blamed segment at the same count: a
                # replacement no faster than the blamed hosts refutes the blame (_replacement_check; an
                # inconclusive comparison is made again over later windows, _replacement_due_check)
                self.pending = {"from": int(rep["from"]), "to": int(applied),
                                "wanted": int(rep.get("wanted") or applied),
                                "previous_dir": rep.get("previous_dir"),
                                "predicted_saving": rep.get("predicted_saving"), "before": rep.get("before"),
                                "t_predicted_ms": rep.get("t_predicted_ms"),
                                "se_predicted_ms": rep.get("se_predicted_ms"), "replacement": True,
                                **blamed_numbers(rep.get("excess") or {})}
                older = self._older_regime
                if older and older[0] == str(rep.get("previous_dir")):
                    self.previous_regime = older
            return
        if (waiting and last.get("action") == "hold" and not last.get("forced")
                and applied == waiting.get("to")):
            self.pending = dict(waiting, carried=int(waiting.get("carried") or 0) + 1)
            older = self._older_regime
            if older and older[0] == str(waiting.get("previous_dir")):
                self.previous_regime = older     # compare with the segment before the change
            return
        if str(last.get("segment_dir")) in self._failed_dirs:
            # a change the failed segment decided was never launched: the retry runs at the
            # count the manager returned to, from the checkpoint before that segment, and is
            # verified against nothing (forget_segment)
            return
        if (last.get("action") not in ("grow", "release") or last.get("choice") is None or last.get("forced")
                or last.get("start_snap") or last.get("probe")):
            # the manager's start snap moves a derived start onto the candidate set
            # (the processors command's pinned factors, LAMMPS's grid), and its probe
            # measures the release direction at a safety boundary: neither is a change
            # predicted faster, so neither is verified or reverted; the count measured
            # there enters the model like any other
            return
        back, wanted = last.get("current_ranks"), last["choice"]
        if back and (wanted - back) * (applied - back) > 0:
            older = self._older_regime
            if ((self.previous_regime is None or self.previous_regime[0] != str(last.get("segment_dir")))
                    and older and older[0] == str(last.get("segment_dir"))):
                # a change the manager re-recorded (carry_verification) compares with
                # the segment before it, not with the segment that ended unverified
                self.previous_regime = older
            before = self.observations.get((str(last.get("segment_dir")), int(back)))
            self.pending = {"from": int(back), "to": int(applied), "wanted": int(wanted),
                            "previous_dir": last.get("segment_dir"),
                            "predicted_saving": last.get("relative_saving"),
                            "t_predicted_ms": last.get("t_pick_ms"), "se_predicted_ms": last.get("se_saving_ms"),
                            "before": ({k: before.get(k) for k in ("cycle", "se_cycle", "windows")}
                                       if before else {"cycle": last.get("t_current_ms")})}
            if last.get("revert_home") is not None:
                self.pending["home"] = int(last["revert_home"])

    # -- bans ------------------------------------------------------------------

    def is_banned(self, m):
        return (m in self.banned or m in self.ban_counts or (self.ban_above is not None and m >= self.ban_above)
                or (self.ban_below is not None and m <= self.ban_below))

    def _bans(self):
        out = {"banned": sorted(self.banned)}
        if self.ban_above is not None:
            out["ban_above"] = self.ban_above
        if self.ban_below is not None:
            out["ban_below"] = self.ban_below
        if self.ban_counts:
            out["ban_counts"] = sorted(self.ban_counts)
        if self.refuted_above is not None:
            out["refuted_above"] = self.refuted_above
        return out

    def _regime_shift(self, change, segment_dir, n, op, current):
        """Whether a regime change expires the bans: its level shift against the drift measured.

        Slow load drift moves every count's cycle together, so it cannot
        reverse the comparison that earned a ban; the CUSUM, whose false-alarm
        rate holds only for stationary telemetry, flags such drift every few
        minutes. A ban expires only when the shift from the old regime's
        median to the new regime's (now stationary) exceeds the two-sided
        bound on the between-segment variance pooled over every same-count
        measurement but the new level (earlier segments, closed regimes), at
        the Student-t quantile of its degrees of freedom: a shift beyond the
        drift the run shows, as a changed workload would make. Without two such measurements of a count the drift is
        unmeasured and the bans stand. None when the change is not from this
        segment and count.
        """
        if change.get("segment_dir") != segment_dir or change.get("ranks") != n:
            return None
        reference = change.get("reference_ms")
        if not reference:
            return None
        shift = (op["cycle"] - reference) / reference
        closed = [key for key in self.observations if key[1] == n and key[0].startswith(segment_dir + "#regime")]
        rest = self._between([item for item in current if item[0] != (segment_dir, n)])
        out = {"shift": shift, "drift_dof": rest["dof"]}
        if not rest["dof"]:
            out["expire"] = False
            return out
        se_ref = (self.observations.get(closed[-1]) or {}).get("se_cycle", 0.0) if closed else 0.0
        # the drift variance comes from few same-count pairs (two or three early in a run),
        # so the bound takes the two-sided t quantile at its degrees of freedom: at two, 6.2
        # instead of the normal 2.24, which a drift sd estimated at 1% where it is 2% would
        # otherwise turn into an expiry by ordinary drift
        quantile = t_quantile(1.0 - FALSE_DECISION_RATE / 2.0, rest["dof"])
        bound = quantile * math.sqrt(2.0 * rest.get("cycle", 0.0) + op["se_cycle"] ** 2 + se_ref ** 2)
        out.update(bound=bound, quantile=quantile, expire=abs(shift) > bound)
        return out

    def _expire_bans(self):
        expired = {"ban_above": self.ban_above, "ban_below": self.ban_below}
        if self.ban_counts:
            expired["ban_counts"] = sorted(self.ban_counts)
        self.ban_above = self.ban_below = None
        self.ban_counts = set()
        return expired

    # -- noise and fits ---------------------------------------------------------

    def _between(self, current):
        """Between-segment relative variance per quantity, pooled over same-count segments.

        The start-up segment (seg00, and the regimes a change closed in it) is
        left out once its null relaunch measured a step beyond the matched
        windows' noise (|change| > Z x their error; _startup_step). It builds
        the system in-process from the scripts' top, and its launch can run
        systematically slower than any relaunch at the same count (E0:
        0.2-18%, with the GPU peer's MUI receive; the E3 jobs of 2026-10-17/18:
        3.0-5.4% at 62 md-bound ranks, flat inside the segment). Its pair with
        the null relaunch then measures that start-up step, not the drift
        between operating points, and at one degree of freedom the t quantile
        (12.7) would widen every lower bound for the rest of the run (E3's
        third job held at 286 against a 16% saving at 374). Without such a
        step the pair is a drift sample like any other.
        """
        step = self._startup_step
        startup_out = step is not None and abs(step[0]) > Z * math.sqrt(max(step[1], 0.0))
        groups = collections.defaultdict(list)
        for (key, ranks), op in current:
            if startup_out and _startup_segment(key):
                continue
            groups[ranks].append(op)
        out = {"dof": 0}
        for key in ("cycle", "cpu", "gpu"):
            ss, dof, within = 0.0, 0, []
            for ops in groups.values():
                values = [op[key] for op in ops if op.get(key)]
                if len(values) < 2:
                    continue
                mean = statistics.fmean(values)
                ss += sum(((v - mean) / mean) ** 2 for v in values)
                dof += len(values) - 1
                within.extend((op.get(f"se_{key}") or 0.0) ** 2 for op in ops if op.get(key))
            out[key] = max(0.0, ss / dof - statistics.fmean(within)) if dof else 0.0
            out["dof"] = max(out["dof"], dof)
        return out

    def _observed(self, n, op, current, between):
        """count -> operating point (values and absolute variances) for the model.

        The current count uses the running segment's operating point; any
        other count combines its segments by inverse variance.
        """
        grouped = collections.defaultdict(list)
        for (_, ranks), other in current:
            if ranks != n:
                grouped[ranks].append(other)
        grouped[n] = [op]
        out = {}
        for ranks, ops in grouped.items():
            entry = {}
            for key in ("cycle", "cpu", "gpu"):
                weights, values = [], []
                for other in ops:
                    value = other.get(key)
                    if not value:
                        continue
                    rel = (other.get(f"se_{key}") or 0.0) ** 2 + between.get(key, 0.0)
                    var = max(rel, TIE * TIE) * value * value
                    weights.append(1.0 / var)
                    values.append(value)
                if not values:
                    break
                total = sum(weights)
                entry[key] = sum(w * v for w, v in zip(weights, values)) / total
                entry[f"var_{key}"] = 1.0 / total
            else:
                # the excess of the cycle over max(active), a ratio measured within each
                # segment's windows (no between-segment term); a record without its own
                # error takes the cycle's
                errors = [other.get("se_excess") if other.get("se_excess") is not None
                          else (other.get("se_cycle") or 0.0) for other in ops if other.get("cycle")]
                if errors:
                    entry["var_excess"] = 1.0 / sum(1.0 / max(e * e, TIE * TIE) for e in errors)
                # the work and Comm timers of the timer split (_fit_timers), when every segment of the
                # count measured them, each with the CPU service's between-segment variance; and the
                # node count the count ran on
                if all(other.get("work") is not None and other.get("comm") is not None for other in ops):
                    for key in ("work", "comm"):
                        weights, values = [], []
                        for other in ops:
                            rel = (other.get(f"se_{key}") or 0.0) ** 2 + between.get("cpu", 0.0)
                            weights.append(1.0 / max(max(rel, TIE * TIE) * other[key] ** 2, 1e-300))
                            values.append(other[key])
                        total = sum(weights)
                        entry[key] = sum(w * v for w, v in zip(weights, values)) / total
                        entry[f"var_{key}"] = 1.0 / total
                nodes = [int(other["nodes"]) for other in ops if isinstance(other.get("nodes"), int) and other["nodes"] > 0]
                if nodes:
                    entry["nodes"] = max(nodes)
                hosts = sorted({str(h) for other in ops for h in (other.get("hosts") or ())})
                if hosts:
                    entry["hosts"] = hosts
                out[ranks] = entry
        if n in out and op.get("gpu"):
            # the accelerator's service at every count comes from the current
            # measurement (_Model._gpu_at), so no measurement of another time enters
            # the comparison and its error is the segment's own; the same holds for
            # the CPU service a prediction anchored on the current count starts from
            out[n]["var_gpu_now"] = max((op.get("se_gpu") or 0.0) ** 2, TIE * TIE) * op["gpu"] ** 2
            out[n]["var_cpu_now"] = max((op.get("se_cpu") or 0.0) ** 2, TIE * TIE) * op["cpu"] ** 2
        return out

    @staticmethod
    def _line(observed):
        """a/n + b by weighted least squares over {count: {cpu, var_cpu}}, or None when degenerate.

        Returns (a, b, cov, se_a, se_b, misfit, spread), the covariance scaled by
        chi-square over dof when that exceeds one, the misfit the relative
        residual scale beyond the points' noise.
        """
        counts = sorted(observed)
        rows = [((1.0 / k, 1.0), observed[k]["cpu"], observed[k]["var_cpu"]) for k in counts]
        line = fit_linear(rows)
        if line is None:
            return None
        (a, b), cov, chi2, dof = line
        scale = max(1.0, chi2 / dof) if dof > 0 else 1.0
        cov = [[v * scale for v in row] for row in cov]
        misfit = 0.0
        if dof > 0:
            rel = [((observed[k]["cpu"] - a / k - b) / observed[k]["cpu"]) ** 2 for k in counts]
            noise = [observed[k]["var_cpu"] / observed[k]["cpu"] ** 2 for k in counts]
            misfit = math.sqrt(max(0.0, sum(rel) / dof - statistics.fmean(noise)))
        spread = (counts[-1] - counts[0]) / (counts[-1] + counts[0])
        return (a, b, cov, math.sqrt(max(cov[0][0], 0.0)), math.sqrt(max(cov[1][1], 0.0)), misfit, spread)

    def _fit_cpu(self, observed, gpu, shape, quantile=Z):
        """The CPU peer's model: kind (prior, fit, flat, rollover), parameters and record detail.

        Counts closer than MIN_RELATIVE_SPREAD are pooled into one
        observation first (pool_counts), and every fit (a/n + b, the
        rollover's third parameter) is taken on the pooled observations. The
        fit is used, as a/n + b or as "flat", only when it is identified: two
        or more pooled observations, that is counts spanning
        MIN_RELATIVE_SPREAD, (n_max - n_min)/(n_max + n_min) of the counts
        observed. Two neighbouring counts (62 and 60 after a start snap, 1.6%
        apart), whose difference is mostly noise and drift, so neither end
        growth as "flat" nor pass as a floor near G, however their SE(b)
        test comes out (a slow smaller count puts b-hat far below zero, so
        SE(b) <= CONDITIONING (G - b-hat) passes at any SE(b)); without an
        identified fit the prior's one-count path applies, from the pooled
        observation of the counts. Once the counts span the spread (60, 62
        and 126), the close pair enters the line as its pooled observation,
        so its disagreement is neither slope nor misfit.
        """
        policy = self.policy
        counts = sorted(observed)
        points = [[k, observed[k]["cpu"]] for k in counts]
        fit = {"kind": "prior", "b": policy.b_ms, "source": "prior", "cpu_bound": False}
        detail = {"points": points}
        if len(counts) < 2:
            return fit, detail
        pooled = pool_counts(observed)
        clusters = [p for p in pooled.items() if len(p[1]["members"]) > 1]
        if clusters:
            detail["pooled"] = [p["members"] for _, p in clusters]
        span = (counts[-1] - counts[0]) / (counts[-1] + counts[0])
        # pool first, identify afterwards: the line needs two pooled observations, which
        # by pool_counts' construction span MIN_RELATIVE_SPREAD
        raw = self._line(pooled) if len(pooled) >= 2 else None
        identified = raw is not None
        if not identified and clusters:
            # the one-count path extrapolates a cluster of close counts from their pooled
            # observation, not from its nearest member (_Model._cpu_at)
            fit["anchors"] = {k: (count, p["cpu"]) for count, p in clusters for k in p["members"]}
        if not identified:
            # Not identified: neither "flat" nor a floor near G. b >= G - Z SE(b) holds
            # trivially when SE(b) is large, and a slope over close counts, of either
            # sign, is mostly noise and the drift between the segments that measured
            # them (a null pair that happens to agree, then 60 measured 5% fast or slow
            # after a start snap, would otherwise end all growth). What refutes the
            # prior's ideal scaling is a growth measured significantly slower over
            # matched windows seconds apart (refuted_above, _verify): no gain at a
            # count not run then, whatever the operating points minutes apart say.
            detail["spread"] = span
            if self.refuted_above is not None:
                detail["rejected"] = (f"the fit is not identified and a growth to {self.refuted_above} ranks "
                                      f"was measured significantly slower, refuting the prior's scaling")
                return dict(fit, kind="flat", source="flat"), detail
            if len(pooled) >= 2:
                detail["rejected"] = "degenerate rank counts"
            else:
                detail["rejected"] = (f"the counts {counts} span {span:.3f} < {MIN_RELATIVE_SPREAD}: they pool "
                                      f"into one observation, which identifies neither a slope nor a floor")
            return fit, detail
        a, b, cov, se_a, se_b, misfit, _ = raw
        # the span recorded is the counts' own (the pooled observations' effective counts lie
        # closer: a cluster sits at the inverse-variance mean of its members' 1/n)
        detail.update(a_ms=a, b_ms=b, se_a_ms=se_a, se_b_ms=se_b, spread=span)
        if misfit:
            detail["misfit"] = misfit
        if a <= 0.0 or b >= min(p["cpu"] for p in pooled.values()):
            # The measured counts show no strong scaling left. Whether or not that
            # is significant, the prior's ideal scaling (b = 0, no variance) is not
            # the model to fall back on: it would decide on the sign of a noisy
            # slope, and most optimistically where the data show no gain. No gain
            # at a count not run, unless three counts show a rollover.
            rollover = self._rollover(pooled, sorted(pooled), shape, detail, quantile)
            if rollover is not None:
                return rollover, detail
            if a <= 0.0:
                significance = "" if a + Z * se_a <= 0.0 else " within the noise"
                detail["rejected"] = (f"CPU active service does not fall with the rank count "
                                      f"(a <= 0{significance})")
            else:
                detail["rejected"] = "floor at or above an observed CPU active service"
            return dict(fit, kind="flat", source="flat"), detail
        floor_near_g = b >= gpu - Z * se_b
        # The label claims b >= G: the CPU peer stays slower than the accelerator at
        # any count. b <= C(k) at every observed count k, so a count whose measured
        # CPU service lies significantly below the accelerator's refutes it however
        # wide SE(b) is. Label only.
        cpu_bound = floor_near_g and all(
            observed[k]["cpu"] + Z * math.sqrt(max(observed[k]["var_cpu"], 0.0)) >= gpu for k in counts)
        fit = {"kind": "fit", "a": a, "b": max(b, 0.0), "cov": [[cov[0][0]]], "source": "online",
               "cpu_bound": cpu_bound, "misfit": misfit}
        # the curvature, a third parameter, from pooled counts only (three distinct clusters)
        return self._rollover(pooled, sorted(pooled), shape, detail, quantile) or fit, detail

    def _rollover(self, observed, counts, shape, detail, quantile=Z):
        """The a/n + b + c h(n) model (P1.3) when three counts show a significant c > 0, else None.

        Three counts determine a, b and c exactly, so no residual tells
        curvature from the common-mode drift between the segments that
        measured them; c's standard error therefore rests on each count's
        variance including the between-segment term, which pools the closed
        regimes (MAX_CLOSED_REGIMES) and so carries the drift the run shows
        (2-5% under slow load drift, which one or two same-count relaunch
        pairs a few seconds apart do not see). From four counts on, the
        residual degree of freedom also scales it (chi-square over dof).
        Counts spanning less than MIN_RELATIVE_SPREAD fit no rollover. The
        test takes the consult's quantile (drift_quantile): the between term
        comes from few same-count pairs early in a run.
        """
        if not self.policy.rollover or len(counts) < 3:
            return None
        spread = (counts[-1] - counts[0]) / (counts[-1] + counts[0])
        if spread < MIN_RELATIVE_SPREAD:
            # a curvature over a narrow range of counts (60, 62, 72) amplifies the points'
            # noise and drift more than the floor fit, which already needs this spread
            # when it is not conditioned: not identifiable, so no rollover is fitted
            detail["rollover_rejected"] = f"the counts span {spread:.3f} < {MIN_RELATIVE_SPREAD}"
            return None
        rows = [((1.0 / k, 1.0, shape(k)), observed[k]["cpu"], observed[k]["var_cpu"]) for k in counts]
        curve = fit_linear(rows)
        if curve is None:
            return None
        (a3, b3, c3), cov3, chi3, dof3 = curve
        scale3 = max(1.0, chi3 / dof3) if dof3 > 0 else 1.0
        se_c = math.sqrt(max(cov3[2][2] * scale3, 0.0))
        detail.update(rollover_c=c3, se_c=se_c)
        if not (a3 > 0.0 and c3 > 0.0 and c3 > quantile * se_c):
            return None
        misfit3 = 0.0
        if dof3 > 0:
            rel = [((observed[k]["cpu"] - a3 / k - b3 - c3 * shape(k)) / observed[k]["cpu"]) ** 2
                   for k in counts]
            noise = [observed[k]["var_cpu"] / observed[k]["cpu"] ** 2 for k in counts]
            misfit3 = math.sqrt(max(0.0, sum(rel) / dof3 - statistics.fmean(noise)))
        sub = [[cov3[i][j] * scale3 for j in (0, 2)] for i in (0, 2)]
        detail["model"] = "a/n + b + c h(n)"
        return {"kind": "rollover", "a": a3, "b": b3, "c": c3, "cov": sub,
                "source": "online-rollover", "cpu_bound": False, "misfit": misfit3}

    @staticmethod
    def _fit_timers(observed, n, gpu, multi, blamed, dimension=3):
        """The timer-split CPU model (kind "timers", module docstring) and its record detail, else (None, None).

        Used when every observed count measured the work (the Pair and Neigh
        timers) and the Comm timer. A prediction at m from the observed count
        k nearest it (_Model.anchor) adds to k's service the change of the
        work, W(k) (k/m - 1), and of the Comm, M(j) (j/m)^h - M(k), h = (d -
        1)/d; j is the observed count nearest m on m's side of one node
        (multi(m): True beyond one node, None when unknown), k itself when k
        lies on that side or none does; the rest of k's service stands. Its
        variance is the components' (each with the CPU service's
        between-segment variance), the model's misfit apart.

        The misfit is the relative scale, beyond the measurements' noise, of
        leave-one-out predictions: each observed count from its nearest other
        one at a spread of at least MIN_RELATIVE_SPREAD (closer counts measure
        drift), unless the left-out count alone measured its side's Comm (a
        first step off one node rests on the prior, which no other measurement
        tests); zero until such a pair exists. blamed holds the counts measured
        on hosts the manager blamed for a comm excess (their replacement
        refused). A prediction from the count running to a larger one
        (_Model.misfit_sd) keeps the hosts it runs on, so it takes the misfit
        without the pairs that straddle the blamed hosts (one count on them,
        the other not: they measure those hosts, not the model's form;
        ``misfit_kept``), a pair of counts both on them included; a prediction
        from any other count, whose hosts need not be its anchor's (a release
        from a blamed count to one between it and an earlier count, predicted
        from the earlier one), takes the misfit of every pair, which a blamed
        count's miss raises.
        The floor, the service the model approaches as the work and the
        surface vanish, is the rest of the current count's service; the run is
        labelled CPU-bound when the floor is not significantly below the
        accelerator's service gpu and no observed count's service lies
        significantly below it (label only).
        """
        counts = sorted(observed)
        if n not in observed or any(observed[k].get("work") is None or observed[k].get("comm") is None
                                    for k in counts):
            return None, None
        halo = (dimension - 1.0) / dimension
        side = {k: (observed[k]["nodes"] > 1 if observed[k].get("nodes") else None) for k in counts}

        def change(m, k, target, sources):
            """(C(m) - C(k), its variance) from k, the Comm from the nearest source on side target."""
            obs, j = observed[k], k
            if target is not None and side[k] != target:
                same = [c for c in sources if side[c] == target]
                if same:
                    j = min(same, key=lambda c: (abs(math.log(m / c)), c))
            ratio = (j / m) ** halo
            value = obs["work"] * (k / m - 1.0) + observed[j]["comm"] * ratio - obs["comm"]
            var = (k / m - 1.0) ** 2 * obs["var_work"]
            if j == k:
                var += (ratio - 1.0) ** 2 * obs["var_comm"]
            else:
                var += ratio * ratio * observed[j]["var_comm"] + obs["var_comm"]
            return value, max(var, 0.0)

        def leave_one_out(kept_hosts):
            """(misfit, [[from, to, relative error], ...]) of the predictions among the observed counts,
            without the pairs that straddle the blamed hosts when kept_hosts."""
            errors, noise, loo = [], [], []
            for j in counts:
                # without straddling pairs, each count is predicted from the nearest one on its own kind
                # of hosts (on the blamed hosts or off them)
                sources = [c for c in counts if c != j and (not kept_hosts or (c in blamed) == (j in blamed))]
                others = [i for i in sources if abs(j - i) / (j + i) >= MIN_RELATIVE_SPREAD]
                if not others:
                    continue
                i = min(others, key=lambda c: (abs(math.log(j / c)), c))
                if side[j] is not None and side[i] != side[j] and not any(side[c] == side[j] for c in sources):
                    continue          # the left-out count alone measured its side's Comm
                value, var = change(j, i, side[j], sources)
                cpu_j = observed[j]["cpu"]
                e = (observed[i]["cpu"] + value) / cpu_j - 1.0
                errors.append(e * e)
                noise.append((observed[i]["var_cpu"] + observed[j]["var_cpu"] + var) / (cpu_j * cpu_j))
                loo.append([i, j, e])
            if not errors:
                return 0.0, loo
            return math.sqrt(max(0.0, statistics.fmean(errors) - statistics.fmean(noise))), loo

        # every pair, and (for a prediction from the count running to a larger one, which keeps its hosts)
        # the pairs that do not straddle the blamed hosts
        misfit, loo = leave_one_out(False)
        kept, _ = leave_one_out(True)

        def increment(m, k):
            return change(m, k, multi(m), counts)

        here = observed[n]
        floor = here["cpu"] - here["work"] - here["comm"]
        sd_floor = math.sqrt(max(here.get("var_cpu_now", here["var_cpu"]) + here["var_work"] + here["var_comm"], 0.0))
        cpu_bound = floor + Z * sd_floor >= gpu and all(
            observed[k]["cpu"] + Z * math.sqrt(max(observed[k]["var_cpu"], 0.0)) >= gpu for k in counts)

        def balance(level):
            """The smallest count at which the model anchored on n reaches the service level, None if never
            (bisection over counts, each on its side of one node, multi)."""
            def at(m):
                return here["cpu"] + increment(m, n)[0]
            if here["cpu"] > level:
                if floor >= level:
                    return None
                lo, hi = n, 2 * n
                while at(hi) > level:
                    lo, hi = hi, 2 * hi
                    if hi > 10 ** 12:
                        return None
            else:
                lo, hi = 1, n
                if at(1) <= level:
                    return 1
            while hi - lo > 1:
                mid = (lo + hi) // 2
                lo, hi = (mid, hi) if at(mid) > level else (lo, mid)
            return hi

        fit = {"kind": "timers", "b": max(floor, 0.0), "source": "timers", "cpu_bound": cpu_bound,
               "misfit": misfit, "misfit_kept": kept, "increment": increment, "balance": balance}
        detail = {"rest_ms": floor, "halo_exponent": halo,
                  "work_ms": {str(k): observed[k]["work"] for k in counts},
                  "comm_ms": {str(k): observed[k]["comm"] for k in counts}}
        nodes = {str(k): observed[k]["nodes"] for k in counts if observed[k].get("nodes")}
        if nodes:
            detail["nodes"] = nodes
        if loo:
            detail.update(loo=loo, misfit=misfit)
        if blamed & set(counts):
            detail.update(blamed=sorted(blamed & set(counts)), misfit_kept=kept)
        return fit, detail

    def _fit_accelerator(self, observed, quantile=Z):
        """g1 of G(n) = g0 + g1 n: fitted when significantly positive and conditioned, else the prior.

        Fitted from the count-changing boundaries' matched windows (the
        accelerator's service seconds before and after, _accelerator_pair)
        once the run has one: the change over the count change, each with its
        windows' error plus the relaunch variance of the accelerator's
        service measured across same-count boundaries. Operating points
        measured minutes apart are not used then: slow load drift (2-5%)
        between them reads as a slope, significant in a large share of
        consults even when G does not depend on the count. Without a pair
        (a controller that never saw a boundary in process: the Couette
        harness, which consults once per finished segment) the observed
        counts' operating points are fitted, as before.

        Accepted, like the CPU floor fit, when g1 > q SE(g1) (q the quantile
        drift_quantile gives for the relaunch variance, or for the
        between-segment one with operating points) and either its
        relative error is within CONDITIONING (SE(g1) <= CONDITIONING g1, so
        the predicted change of G is known to the same 25% as the balance
        point) or the counts are well separated (MIN_RELATIVE_SPREAD). Two
        neighbouring counts (6 and 7, 60 and 62) turn a few percent of
        drift in G into a slope that, extrapolated to half the count,
        predicts an accelerator far faster than any measured.
        """
        out = {"g1": self.policy.g1_ms, "var_g1": 0.0, "source": "prior"}
        pairs = list(self._accelerator_pairs)
        if pairs:
            extra = self._relaunch_variance(self._relaunch_gpu)
            # the relaunch variance comes from the same-count pairs measured so far
            quantile = drift_quantile(len(self._relaunch_gpu), extra,
                                      statistics.fmean(w for *_, w in pairs))
            rows = [((float(to - frm),), change * before, max(within + extra, TIE * TIE) * before * before)
                    for frm, to, before, change, within in pairs]
            spread = max(abs(to - frm) / (to + frm) for frm, to, _, _, _ in pairs)
            out["basis"] = f"{len(pairs)} boundary pairs"
        else:
            counts = sorted(observed)
            if len(counts) < 2:
                return out
            rows = [((float(k), 1.0), observed[k]["gpu"], observed[k]["var_gpu"]) for k in counts]
            spread = (counts[-1] - counts[0]) / (counts[-1] + counts[0])
            out["basis"] = "operating points"
        line = fit_linear(rows)
        if line is None:
            return out
        beta, cov, chi2, dof = line
        g1 = beta[0]
        scale = max(1.0, chi2 / dof) if dof > 0 else 1.0
        se = math.sqrt(max(cov[0][0] * scale, 0.0))
        out.update(fitted_g1=g1, se_g1=se)
        out["quantile"] = quantile
        if not (g1 > 0.0 and g1 > quantile * se):
            return out
        if se > CONDITIONING * g1 and spread < MIN_RELATIVE_SPREAD:
            out["rejected"] = (f"SE(g1) {se:.3g} exceeds {CONDITIONING:.3f} x g1 and the counts span "
                               f"{spread:.3f} < {MIN_RELATIVE_SPREAD}")
            return out
        out.update(g1=g1, var_g1=se * se, source="online")
        if pairs and spread >= MIN_RELATIVE_SPREAD and se <= CONDITIONING * g1:
            # drift-free, over counts that identify it and known to CONDITIONING: extrapolated
            # one step below the smallest accelerator service measured (_Model.acc_low)
            out["separated"] = True
        return out

    # -- decisions -------------------------------------------------------------

    def reject(self, segment_dir, current_ranks, rejected, segment_index=0, planned_ranks=None,
               remaining_cycles=None, held_ceiling=None):
        """The acceptance test rejected `rejected`: ban it and return the last accepted count."""
        n = int(current_ranks)
        self.banned.add(int(rejected))
        self.pending = None
        record = {"segment": segment_index, "next_index": segment_index + 1,
                  "segment_dir": str(segment_dir), "current_ranks": n,
                  "planned_ranks": n if planned_ranks is None else planned_ranks,
                  "remaining_cycles": remaining_cycles, "rejected": int(rejected),
                  "reverted_from": int(rejected), **self._bans(),
                  "choice": n, "action": "revert",
                  "reason": f"rank count {rejected} rejected by the acceptance test; "
                            f"returning to the last accepted count"}
        self._write(record)
        held = n if held_ceiling is None else held_ceiling
        return {"choice": n, "action": "revert", "reason": record["reason"], "stationary": False,
                "converged": False, "cpu_bound": False, "predicted_ms": None,
                "needs_slots": max(0, n - held), "record": record}

    def consult(self, segment_dir, current_ranks, applied_ranks, remaining_cycles, held_ceiling,
                reachable_ceiling, candidates=None, transition_cost_s=None,
                transition_cost_source="prior", segment_index=0, planned_ranks=None, geometry=None,
                node_slots=None, new_nodes=None, launch_path=None, acquisition_s=None, slow_hosts=None,
                probe=True, grid_counts=None):
        """Decide the rank count for the next segment from the telemetry so far.

        current_ranks: the malleable peer's count in the segment consulted;
        applied_ranks: the count the last boundary actually launched (a
        partial satellite grant can make it differ from that boundary's
        choice), against which a change is verified; held_ceiling: the count
        the slots held place; reachable_ceiling: held plus idle nodes;
        candidates: the counts a change may land on (grid.candidates);
        geometry: optional {"box", "ghost_cutoff", "processors_pinned"} of the
        CPU peer (driver status), whose ghost ratio shapes the rollover term;
        node_slots: optional slots per node, by which a count beyond the slots
        held is priced as a launch onto one more node per node_slots (the
        candidates carry one count per node above the slots held; a boundary
        may take several, owner 2026-10-20);
        new_nodes, launch_path, acquisition_s: optional, the manager's
        description of a boundary beyond the slots held (the node count and
        launch path it reaches, the wall time acquiring the nodes takes),
        which the transition cost (D7) takes over its own inference from
        the transition events and node_slots. new_nodes is the node count
        of a boundary that adds one node's slots (a further node per
        node_slots beyond), or a {count: node count} mapping of the counts a
        boundary may reach, which also places a count inside the slots held
        on the held nodes at their own sizes; slow_hosts: optional, the
        manager's per-host Pair test of the hosts the segment's launch added
        (Manager.slow_core_finding: hosts, saving_ms, se_saving_ms,
        host_times), which the verification of the growth that added them
        weighs for a replacement when the cycle shows no comm excess
        (_slow_core_excess); probe: name a probe of the
        release direction in a converged hold (O1) for a manager's safety
        boundary to act on; the Couette harness's command line, which has no
        safety boundaries, passes False; grid_counts: optional, every count
        the CPU peer's grid allows (grid.candidates without the node bands),
        from which a growth's last count is the first at or above the balance
        (_balance_count), not the first whole node's candidate there.
        """
        n = int(current_ranks)
        applied = n if applied_ranks is None else int(applied_ranks)
        held = n if held_ceiling is None else int(held_ceiling)
        reachable = held if reachable_ceiling is None else int(reachable_ceiling)
        remaining = max(int(remaining_cycles or 0), 0)
        node_slots = int(node_slots) if node_slots else None
        record = {"segment": segment_index, "next_index": segment_index + 1,
                  "segment_dir": str(segment_dir), "current_ranks": n,
                  "planned_ranks": n if planned_ranks is None else planned_ranks,
                  "remaining_cycles": remaining}
        if applied != n:
            record["applied_ranks"] = applied
        state = {"stationary": False, "converged": False, "cpu_bound": False, "predicted_ms": None}

        def finish(choice, reason, action=None, converged=False, **extra):
            if choice > reachable:
                # the slots no longer place the count running (contract G1: never
                # above the reachable ceiling): a forced release, recorded as one
                forced = self._largest_allowed(reachable, candidates)
                allowed = (forced >= self.min_ranks and not self.is_banned(forced)
                           and (candidates is None or forced in candidates))
                what = ("the largest allowed count" if allowed
                        else "the largest count the slots place, since no allowed count is left")
                reason = (f"the reachable ceiling {reachable} is below the {n} ranks running; "
                          f"releasing to {forced}, {what} ({reason})")
                choice, action, converged = forced, "release", False
                extra["forced"] = True
            if action is None:
                action = "hold" if choice == n else ("grow" if choice > n else "release")
            if choice != n and choice == self.probe_home:
                extra["probe_return"] = True      # launched as chosen, grid candidate or not (G1)
            record.update(extra)
            if self.regime_changes:
                record["regime_changes"] = self.regime_changes
            record.update(self._bans())
            if self.pending is not None:
                record["pending_verification"] = self.pending
            if self._replacement_due is not None:
                record["replacement_due"] = self._replacement_due
            record["stationary"] = state["stationary"]
            record["choice"] = choice
            record["action"] = action
            record["reason"] = reason
            needs = max(0, choice - held)
            if needs:
                record["needs_slots"] = needs
            self._write(record)
            done = bool(converged and action == "hold" and state["stationary"])
            return {"choice": choice, "action": action, "reason": reason,
                    "stationary": state["stationary"], "converged": done,
                    "cpu_bound": state["cpu_bound"], "predicted_ms": state["predicted_ms"],
                    "needs_slots": needs, "record": record}

        self._segment_records()      # the manager's retries, before the boundary is read
        seg = self._segment(segment_dir, n)
        if self._due_verdict is not None:
            self._replacement_verdict(self._due_verdict, record)
            self._due_verdict = None
        elif self._replacement_due is not None and self._replacement_due["segment_dir"] != str(segment_dir):
            # a reloaded history whose replacement segment ended unjudged: its monitor files decide
            left = SegmentTelemetry(self._replacement_due["segment_dir"], self.cpu_peer, self.acc_peer,
                                    timers=not self.accelerated)
            if left.exists():
                left.update()
                self._replacement_verdict(self._replacement_due_check(left, final=True), record)
            else:
                first = dict(self._replacement_due["first"], final=True)
                first["faster"] = first["gain_ms"] > 0.0
                self._replacement_verdict(first, record)
        self._note_transition(segment_dir, applied)
        if not seg.exists():
            return finish(n, "no monitor telemetry in the segment; holding")
        seg.update()
        exchanges_at_count = self._count_base + seg.exchanges
        record["exchanges_at_count"] = exchanges_at_count
        if self._count_base:
            record["exchanges_before"] = self._count_base
        if seg.skipped_lines:
            record["skipped_lines"] = seg.skipped_lines
        if len(seg.closed) > self._closed_seen:
            fresh = [dict(op, regime=i) for i, op in enumerate(seg.closed) if i >= self._closed_seen]
            for op in fresh:
                self._add_closed(str(segment_dir), n, op)
            record["closed_regimes"] = fresh
            self._closed_seen = len(seg.closed)
        if seg.changes > self._changes_seen:
            # a regime change inside the segment; whether it also expires the bans
            # earned by failed moves is decided once the new regime is stationary
            self.regime_changes += seg.changes - self._changes_seen
            self._changes_seen = seg.changes
            record["regime_change"] = dict(seg.last_change)
            if self.ban_above is not None or self.ban_below is not None or self.ban_counts:
                self._expiry = dict(seg.last_change, segment_dir=str(segment_dir), ranks=n)
        if seg.first is None:
            return finish(n, "no aligned monitor windows in the segment yet; holding", windows=seg.windows)
        stationary, why, need = seg.assess()
        op = seg.operating_point()
        record.update(windows=seg.windows, steady_windows=seg.steady_count(), regime_windows=op["windows"],
                      t_current_ms=op["cycle"], cpu_active_ms=op["cpu"], gpu_active_ms=op["gpu"])
        if op["windows"] < seg.steady_count():
            record["stats_span"] = op["windows"]
        state["predicted_ms"] = op["cycle"]
        if not stationary:
            waiting = ""
            if self.pending:
                waiting = f"verifying {self.pending['from']} -> {self.pending['to']}: "
            return finish(n, f"{waiting}telemetry not stationary ({why}); holding", windows_needed=need)
        state["stationary"] = True
        # the CPU peer's hosts (its monitor's solver_by_host) and their number, which place the count on
        # one side of one node for the timer split's Comm and tell the hosts the slow-host test blamed
        # (_fit_timers); without hosts in the telemetry, the node count of the segment's transition event,
        # else the manager's for n, else an earlier segment's at n
        current_nodes = len(seg.hosts) or None
        if current_nodes is None:
            now_key = current_transition_key(self._segment_records(), segment_index)
            if now_key and isinstance(now_key[0], int) and now_key[0] > 0:
                current_nodes = now_key[0]
            elif isinstance(new_nodes, dict) and isinstance(new_nodes.get(n), int) and new_nodes[n] > 0:
                current_nodes = new_nodes[n]
            else:
                earlier = [o["nodes"] for (_, ranks), o in self.observations.items()
                           if ranks == n and isinstance(o.get("nodes"), int) and o["nodes"] > 0]
                current_nodes = earlier[-1] if earlier else None
        if seg.hosts:
            op["hosts"] = sorted(seg.hosts)
        if current_nodes is not None:
            op["nodes"] = current_nodes
        record["operating_point"] = op
        self.observations[(str(segment_dir), n)] = op
        self._seg_stationary = True

        current = list(self.observations.items())
        between = self._between(current)
        record["between"] = {k: math.sqrt(v) if k != "dof" else v for k, v in between.items()}
        # every comparison across segments rests on the between-segment variance, which
        # few same-count pairs estimate early in a run: the lower bounds take the
        # Student-t quantile at its (Welch) degrees of freedom
        quantile = drift_quantile(between["dof"], between.get("cycle", 0.0), op["se_cycle"] ** 2)
        if quantile != Z:
            record["quantile"] = quantile
        if self._expiry is not None:
            expiry = self._regime_shift(self._expiry, str(segment_dir), n, op, current)
            self._expiry = None
            if expiry is not None:
                if expiry.pop("expire"):
                    expiry["expired"] = self._expire_bans()
                record["ban_expiry"] = expiry
        observed = self._observed(n, op, current, between)
        shape = self._shape(geometry)
        cpu_fit, fit_detail = self._fit_cpu(observed, op["gpu"], shape, quantile)

        mapping = ({int(c): int(v) for c, v in new_nodes.items() if isinstance(v, int) and v > 0}
                   if isinstance(new_nodes, dict) else {})

        def multi(m):
            """Whether a segment at m runs on more than one node, None when unknown.

            The node count the manager gives for m, else for the candidates around it (more ranks
            never run on fewer nodes); else, with node_slots, beyond the first node's share of the slots
            held (as held_nodes_for places them); else the side of the count running, for a count beyond
            it on that side (more ranks than a multi-node count, fewer than a single-node one).
            """
            if mapping:
                if m in mapping:
                    return mapping[m] > 1
                if any(c <= m and v > 1 for c, v in mapping.items()):
                    return True
                if any(c >= m and v == 1 for c, v in mapping.items()):
                    return False
            if node_slots and held > 0:
                return m > held - (-(-held // node_slots) - 1) * node_slots
            if current_nodes is not None and (m >= n if current_nodes > 1 else m <= n):
                return current_nodes > 1
            return None

        if self.policy.timers:
            # the timer split replaces the a/n + b family when every observed count measured the
            # timers; floor_fit keeps the line's numbers beside it (the reports read them)
            blamed_hosts = set() if self._blame_refuted else self._blamed_hosts
            blamed = {k for k, entry in observed.items() if blamed_hosts & set(entry.get("hosts") or ())}
            timers, timers_detail = self._fit_timers(observed, n, op["gpu"], multi, blamed,
                                                     2 if (geometry or {}).get("dimension") == 2 else 3)
            if timers is not None:
                cpu_fit, fit_detail = timers, dict(fit_detail, model="timers", timers=timers_detail)
        if self._relaunch_due is not None:
            pair = self._relaunch_pair(seg, self._relaunch_due)
            self._relaunch_due = None
            if pair is not None:
                self._relaunch.append((pair["change"], pair["within_var"]))
                if pair.get("gpu_change") is not None:
                    self._relaunch_gpu.append((pair["gpu_change"], pair["gpu_within_var"]))
                if _startup_segment(pair["previous_dir"]):
                    self._startup_step = (pair["change"], pair["within_var"])
                record["relaunch_pair"] = pair
        if self._change_due is not None:
            pair = self._accelerator_pair(seg, self._change_due, n)
            self._change_due = None
            if pair is not None:
                self._accelerator_pairs.append(self._accelerator_entry(pair))
                record["accelerator_pair"] = pair
        acc_fit = self._fit_accelerator(observed, quantile)
        state["cpu_bound"] = cpu_fit["cpu_bound"]
        record.update(floor_ms=cpu_fit["b"], floor_source=cpu_fit["source"], floor_fit=fit_detail)
        if acc_fit["source"] != "prior" or acc_fit.get("fitted_g1") is not None:
            record["accelerator_fit"] = {k: v for k, v in acc_fit.items() if k != "var_g1"}

        records = self._segment_records()
        cost_args = (records, segment_index, seg.exchanges, op["cycle"], transition_cost_s,
                     transition_cost_source)
        cost, cost_source, cost_samples, cost_key = transition_cost_from(*cost_args)
        record.update(transition_cost_s=cost, cost_source=cost_source, cost_samples=cost_samples,
                      cost_key=list(cost_key) if cost_key else None)

        # -- post-transition verification ------------------------------------------------
        failed = None     # (count to return to or None, reason) after a change that slowed the run
        host_fault = None    # the segment a replacement's own hosts slowed (_replacement_excess)
        due_now = False      # a replacement comparison found inconclusive at this consult
        refuted_before = self.refuted_above

        def to_refit(fit):
            return (fit["kind"] == "prior" and self.refuted_above is not None
                    and self.refuted_above != refuted_before)

        if self.pending:
            verified = dict(self.pending)
            outcome, verification = self._verify(seg, self._relaunch_variance(), reachable)
            if verification is not None:
                record["verification"] = verification
            if outcome is None and verification is not None and verified.get("replacement"):
                check = self._replacement_check(verified, verification, self._relaunch_variance())
                if check is not None and not check["faster"]:
                    # judged again over the segment's later windows; the consult decides meanwhile
                    self._replacement_due = {"segment_dir": str(segment_dir), "blamed_ms": check["blamed_ms"],
                                             "se_blamed_ms": verified.get("se_blamed_ms"), "first": check}
                    due_now = True
                elif check is not None:
                    self._replacement_verdict(check, record)
                else:
                    record["replacement_clean"] = True
            elif outcome is None and verification is not None and not self._blame_refuted and (
                    (verification.get("comm_excess") or {}).get("excess")
                    or ((slow_hosts or {}).get("hosts") and verified["to"] > verified["from"])):
                # a comm excess, else slower cores among the hosts the growth added that the cycle
                # cannot show (a step of many times the ranks): their replacement is weighed below
                excess = (verification["comm_excess"] if (verification.get("comm_excess") or {}).get("excess")
                          else self._slow_core_excess(verification, slow_hosts))
                self._replace = {"segment_dir": str(segment_dir), "from": verified["from"], "to": verified["to"],
                                 "wanted": verified.get("wanted"), "previous_dir": verified.get("previous_dir"),
                                 "predicted_saving": verified.get("predicted_saving"),
                                 "before": verified.get("before"),
                                 "t_predicted_ms": verified.get("t_predicted_ms"),
                                 "se_predicted_ms": verified.get("se_predicted_ms"),
                                 "excess": excess}
            if outcome == "wait":
                return finish(n, f"verifying {verification['from']} -> {verification['to']}: "
                                 f"{verification['change']:+.1%} (bound {verification['bound']:.1%}) over "
                                 f"{verification['windows'][1]} windows is inconclusive; holding for more windows")
            if outcome is not None:
                failed = outcome
                state["predicted_ms"] = verification["t_before_ms"]
                if (verification.get("replacement_excess") or {}).get("excess"):
                    # the replacement's own hosts slowed it: its measurement is theirs, not the
                    # count's, and leaves the model as a replaced segment's does (replace_hosts)
                    host_fault = str(pathlib.Path(segment_dir))
                    self._tainted_dirs.add(host_fault)
                    self._failed_dirs.add(host_fault)
                    record.update(tainted_dir=host_fault, replacement_excess=verification["replacement_excess"])
                if to_refit(cpu_fit):
                    # the failed growth refutes the prior that predicted it (_fit_cpu)
                    cpu_fit, fit_detail = self._fit_cpu(observed, op["gpu"], shape, quantile)
                    record.update(floor_ms=cpu_fit["b"], floor_source=cpu_fit["source"], floor_fit=fit_detail)

        if self._replacement_due is not None and self._replacement_due["segment_dir"] == str(segment_dir) \
                and not due_now:
            check = self._replacement_due_check(seg, final=False)
            if check is not None:
                self._replacement_verdict(check, record)

        def revert():
            back, reason = failed
            if back is None:
                return finish(n, reason + "holding")
            return finish(back, reason + "reverting", action="revert", reverted_from=n)

        if host_fault is not None:
            # the fits above hold the replacement's measurement: the count left is known faster, and
            # the next segment's consults decide from the model without it
            return revert()

        # -- the pick ------------------------------------------------------------------------
        if n not in observed:
            return revert() if failed else finish(n, "the operating point lacks a peer's active service; holding")
        # the accelerator's measurement at another count refutes the line anchored on the
        # current one only against the drift the run measured (_Model._gpu_refutations)
        gpu_quantile = (drift_quantile(between["dof"], between.get("gpu", 0.0), (op.get("se_gpu") or 0.0) ** 2)
                        if between["dof"] else None)
        model = _Model(n, observed, cpu_fit, acc_fit, op["kappa_cpu"], op["kappa_gpu"], shape, quantile,
                       gpu_quantile)
        if model.gpu_refuted:
            record["accelerator_measured"] = {str(k): v[0] for k, v in sorted(model.gpu_refuted.items())}
        if model.calibration is not None and model.calibration["status"] != "insignificant":
            # a scatter used, or one the counts' excesses refute (an insignificant excess is not recorded)
            record["imbalance"] = model.calibration
        ratio = op["cycle"] / model.model_n if model.model_n > 0 else 1.0
        state["predicted_ms"] = op["cycle"]
        balance = self._balance(op, n, cpu_fit)
        if balance is not None:
            record["balance_pick"] = balance
        # GPU-node growth keeps the trust region's TRUST_FACTOR x the largest count measured: the GPU
        # peer's model is a/n + b alone (its Timer categories are unread), and its service need not
        # fall beyond the counts measured (E4 job 22056047: 4 -> 20 GPUs at n C/G, md's comm 4.8 ->
        # 10 ms over 10 nodes, the cycle +102%, reverted)
        reach = None if self.accelerated else self._reach(op, n)
        if reach is not None and reach > TRUST_FACTOR * max(observed):
            record["reach"] = reach
        pool = self._pool(n, held, reachable, candidates, observed, reach)
        # the balance count stays within the counts the manager offers: its null relaunch offers
        # only n, and its consult after a partial grant only the counts the slots now place (a
        # pick beyond them would hand the granted slots back)
        offered = max((int(c) for c in candidates), default=None) if candidates is not None else None
        exact = self._balance_count(n, balance, grid_counts, pool, self._trust(observed, reach)[1],
                                    lambda m: (self.min_ranks <= m <= reachable and not self.is_banned(m)
                                               and (offered is None or m <= offered)))
        stand_in = None
        if exact is not None:
            # the growth stops at the balance count itself (owner, 2026-11-02). For the lazy
            # gate's range of counts seen it stands for the count the pool would stop at without
            # it (the first at or above the balance, else the largest growth admitted), so the
            # balance estimate's creep from consult to consult does not make it a newly admitted
            # count each time, which credits every exchange since the launch (E3 job 18772556's
            # replay grew six windows early that way)
            record["balance_count"] = exact
            above = [m for m in pool if m >= balance]
            beyond = [m for m in pool if m > n]
            stand_in = min(above) if above else (max(beyond) if beyond else None)
            pool = sorted(pool + [exact])
        cap = self._balance_cap(pool, n, balance)
        stop = ""
        if cap is not None:
            # growth stops at the balance (owner, 2026-10-29)
            record["balance_cap"] = cap
            pool = [m for m in pool if m <= cap]
            if cap <= n:
                stop = f"the balance point {balance} ranks lies at or below the {n} running, so growth stops there; "
        if failed and failed[0] is not None and failed[0] not in pool:
            pool = sorted(pool + [failed[0]])      # a revert may return to a count off the grid set
        home = self.probe_home
        if (home is not None and home != n and home not in pool and self.min_ranks <= home <= reachable
                and not self.is_banned(home)):
            pool = sorted(pool + [home])           # the count a probe left, grid-good or not
        # the malleable peer stays the slower at any count: the CPU peer, or in GPU-node growth the GPU one
        bound = "GPU-bound" if self.accelerated else "CPU-bound"
        prefix = f"{bound} at any allocation; " if state["cpu_bound"] else ""
        if not pool:
            if failed:
                return revert()
            return finish(n, (stop or prefix) + "no allowed rank count other than the current one; holding",
                          converged=True)

        def mapped_nodes(m):
            """The node count the manager gives a segment at m (new_nodes as a {count: nodes}
            mapping: the held nodes at their own sizes, the pool's plan beyond them), else None."""
            if isinstance(new_nodes, dict) and new_nodes.get(m) is not None:
                return int(new_nodes[m])
            return None

        def cost_for(m):
            """(transition s, acquisition s, record detail) of a boundary to m."""
            if m > held:
                # onto nodes beyond those held, by the path the manager says such a boundary takes:
                # the node count it gives for m, or the one it gives for one node's slots (an int
                # new_nodes) plus a node per further node_slots, else the current segment's node
                # count plus a node per node_slots beyond the slots held
                bands = -(-(m - held) // node_slots) if node_slots else 1
                target, path = mapped_nodes(m), (launch_path if new_nodes is not None else None)
                if target is None and new_nodes is not None and not isinstance(new_nodes, dict):
                    target = int(new_nodes) + bands - 1
                if target is None and mapping:
                    # a count the manager's mapping leaves out (the balance count between two whole
                    # nodes' candidates, 2026-11-02): the nodes of the smallest mapped count at or
                    # above it, the pool's plan for at least its slots (more ranks never run on
                    # fewer nodes), as the step it shortens is priced
                    cover = [c for c in mapping if c >= m]
                    if cover:
                        target = mapping[min(cover)]
                if target is None:
                    now = current_transition_key(records, segment_index)
                    target = now[0] + bands if now and isinstance(now[0], int) else None
                c, source, samples, key = transition_cost_from(*cost_args, new_nodes=True, target_nodes=target,
                                                               ranks=m, target_path=path)
                acq, acq_source = acquisition_cost(records, acquisition_s)
                return c, acq, dict(transition_cost_s=c, cost_source=source, cost_samples=samples,
                                    cost_key=list(key) if key else None, held_ranks=held,
                                    acquisition_s=acq, acquisition_source=acq_source)
            # Inside the slots held the current (node count, launch path) cost stands while m
            # fits on the nodes the segment runs on. A boundary onto more of the nodes held
            # (the first 1 -> 2 node launch inside a multi-node job) is a node count that
            # path has not reached: priced as one beyond the slots held is, by its own
            # measurement when there is one, else the bound the current path's
            # measurement implies (_extrapolated), else the declared bound; no acquisition.
            target = held_nodes_for(m)
            if target is None:
                return cost, 0.0, {}
            c, source, samples, key = transition_cost_from(*cost_args, new_nodes=True, target_nodes=target[0],
                                                           ranks=m, target_path=target[1])
            return c, 0.0, dict(transition_cost_s=c, cost_source=source, cost_samples=samples,
                                cost_key=list(key) if key else None, target_nodes=target[0])

        def held_nodes_for(m):
            """(node count, launch path) of a boundary to m <= held that reaches more of the nodes held
            than the segment runs on, else None.

            The node count the manager gives for m (the held nodes at their own sizes, filled in
            launch order: a 192-core satellite places 286 on the three nodes 190 runs on). Without
            it the nodes held beyond the segment's are taken as whole nodes of node_slots slots
            (the accelerator's ranks and the manager's slot sit on the first): the segment's
            nodes place held - (held nodes - its nodes) x node_slots ranks, held nodes =
            ceil(held / node_slots)."""
            now = current_transition_key(records, segment_index)
            if m <= n or not now or not isinstance(now[0], int) or now[0] < 1:
                return None
            mapped = mapped_nodes(m)
            if mapped is not None:
                return (mapped, now[1]) if mapped > now[0] else None
            if not node_slots:
                return None
            held_nodes = -(-held // node_slots)
            capacity = max(n, held - max(held_nodes - now[0], 0) * node_slots)
            if m <= capacity:
                return None
            return now[0] + -(-(m - capacity) // node_slots), now[1]

        lo, hi = self._trust(observed, reach)
        credit = max(0, exchanges_at_count - self._lazy_mark)
        seen = self._lazy_seen
        self._lazy_mark = exchanges_at_count

        def ranged(m):
            """m as the lazy gate's range of counts seen takes it (the balance count as its stand-in)."""
            return stand_in if stand_in is not None and m == exact else m

        span = [ranged(m) for m in pool]
        self._lazy_seen = (min(span + ([seen[0]] if seen else [])), max(span + ([seen[1]] if seen else [])))
        # A growth is decided on its expected gain (owner, 2026-10-25). A growth that runs no
        # faster is measured at the next stationary consult and undone (_verify), so it is taken
        # when its saving is resolved at the declared rate under the normal quantile Z, not at
        # the Student-t quantile of a drift that one or two same-count pairs estimate (12.7 at
        # one pair: E3's seventh and twelfth jobs held 242 ranks for the rest of the run while
        # 434 or 442 was predicted 29% and 16% faster at three standard errors), and when the
        # saving expected over the exchanges left (a slower outcome undone counts as none,
        # expected_positive) repays the transition, the saving the acquisition defers, and the
        # transition back weighted by the chance the step is not faster. A release, which a
        # failed verification cannot undo cheaply once the slots are given back, keeps the
        # lower bound at the drift quantile.
        growth_model = model if quantile == Z else _Model(
            n, observed, cpu_fit, acc_fit, op["kappa_cpu"], op["kappa_gpu"], shape, Z, gpu_quantile)
        scored = []
        for m in pool:
            grow = m > n
            use, q = (growth_model, Z) if grow else (model, quantile)
            model_m, saving, se, _, _ = use.evaluate(m)
            # a count beyond the trust region (the snap to a whole-node candidate) is
            # credited with no more than the model predicts at the region's edge
            edge = int(math.floor(hi)) if m > hi else (max(1, int(math.ceil(lo))) if m < lo else None)
            if edge is not None and edge != m:
                at_edge = use.evaluate(edge)
                if at_edge[1] < saving:
                    model_m, saving, se = at_edge[:3]
                else:
                    edge = None
            else:
                edge = None
            lcb = saving - q * se
            c, acq, _ = cost_for(m)
            undo = 0.0
            if grow:
                mu, sd = saving * ratio, se * ratio
                expected = expected_positive(mu, sd)
                gain_s = remaining * expected / 1000.0
                deferred = acq * expected / op["cycle"] if acq and op["cycle"] > 0.0 else 0.0
                undo = (_cdf(-mu / sd) if sd > 0.0 else float(mu <= 0.0)) * cost
            else:
                gain_s = remaining * lcb * ratio / 1000.0
                # The run goes on at n while a satellite starts: the acquisition costs no wall time
                # itself, it defers the saving by the exchanges it lasts (acq / cycle), so it charges
                # the gate that much of the saving at its lower bound (owner, 2026-10-17)
                deferred = acq * lcb / model.model_n if acq and lcb > 0.0 and model.model_n > 0 else 0.0
            scored.append([m, model_m, saving, se, lcb, gain_s, 0.0, c,
                           (lcb > 0.0, gain_s > c + deferred + undo, True), edge, acq, deferred, undo, grow])

        def distance(item):
            # among equal predictions a measured count first, then the one nearest n
            return (item[0] not in observed, abs(math.log(item[0] / n)))

        def fastest(items):
            # tolerance 0: the fastest predicted, ties going to a measured count, then to the nearest
            if not items:
                return None
            best = min(s[1] for s in items)
            return min((s for s in items if s[1] <= best + tie), key=distance)

        tie = TIE * model.model_n
        best_model = min([model.model_n] + [s[1] for s in scored])
        if model.model_n <= best_model + tie:
            point = None          # the current count is (one of) the fastest predicted
        else:
            point = fastest([s for s in scored if s[1] <= best_model + tie])
        # the fastest count whose saving is significant and repays its transition (and, beyond the
        # slots held, the saving the acquisition defers); among them the counts the lazy gate waits
        # for: a count already measured (a move back to a known alternative), inside the slots held
        # as beyond them. A count not measured yet is taken at once: inside the slots held since the
        # owner decision of 2026-10-08, and beyond them since 2026-11-19 (owner: a request costs
        # nothing until it is granted, and the manager rechecks the saving then,
        # saving_after_acquisition, so the wait for regret only delayed it: by 38 s of E3 job
        # 19401733's 611 s). Of the counts taken at once one inside the slots held goes first: it
        # takes effect now, and the request follows from the count it leaves the run at (the regret
        # arbitrated this before: job 19401733's second growth took 242 inside the 254 slots held
        # while 286, which needed another node, had accrued 2 s of its 20 s)
        eligible = [s for s in scored if s[8][0] and s[8][1]]

        def waits(item):
            # lazy_requests: the rule until 2026-11-19, every count beyond the slots held gated too
            # (no count not gated then lies beyond them, and free below is as it was)
            return item[0] in observed or (self.policy.lazy_requests and item[0] > held)

        free = (fastest([s for s in eligible if not waits(s) and s[0] <= held])
                or fastest([s for s in eligible if not waits(s)]))
        lazy = fastest([s for s in eligible if waits(s)])
        # lazy capacity provisioning (ski rental) for the moves it gates: the time the move
        # would have saved, accrued at each stationary consult with the saving of the count it
        # would take then (the best eligible such count), so a pick that wanders over a flat
        # optimum region accrues one regret rather than splitting it; kept through a consult
        # with no eligible count while some count is still predicted faster (a young regime
        # after a regime change, whose lower bound drift makes dip); zero once no count is
        # predicted faster. A pick no stationary consult of this count evaluated before (the
        # first consult, or a count the trust region or the ceiling newly admits) is credited
        # with every exchange since the count was launched. The regret pools over the picks on
        # one side of the count running: a pick on the other side starts it afresh.
        regret, side = self._regret, self._regret_side
        if lazy is not None:
            new = seen is None or not seen[0] <= ranged(lazy[0]) <= seen[1]
            direction = 1 if lazy[0] > n else -1
            if side is not None and direction != side:
                regret = 0.0
            side = direction
            regret += credit * lazy[2] * ratio / 1000.0
            if new:
                regret = max(regret, exchanges_at_count * lazy[2] * ratio / 1000.0)
            lazy[8] = (True, True, regret >= lazy[7] or not self.policy.lazy)
        # A move the lazy gate waits for is taken once it passes and the count is predicted
        # faster than the best count it does not wait for, which is taken otherwise: a change
        # to a count inside the slots held not measured yet does not wait for one it gates.
        # On a tie a measured count inside the slots held that passed its gate is taken
        # (ties go to a measured count); one beyond them, which needs new nodes, is not.
        chosen = None
        if lazy is not None and lazy[8][2] and (free is None or lazy[1] < free[1] - tie
                                                or (lazy[0] <= held and lazy[1] <= free[1] + tie)):
            chosen = lazy
        elif free is not None:
            chosen = free
        elif lazy is not None:
            chosen = lazy         # waits for its lazy gate
        if (chosen is None and point is None
                and not (balance is not None and balance > reachable and n >= max(pool + [n]))):
            # no count is predicted faster; a hold at the reachable ceiling while the balance
            # point lies beyond it (a satellite cancelled at its grace period, idle nodes
            # gone) keeps the regret: the move waits for slots, not for the model, and a
            # retry need not re-accrue it from zero
            regret, side = 0.0, None
        self._regret, self._regret_side = regret, (side if regret else None)
        for s in scored:
            s[6] = regret
        record["lazy_mark"] = exchanges_at_count
        record["lazy_seen"] = list(self._lazy_seen)
        if regret:
            record["lazy_regret"] = regret
            if self._regret_side is not None:
                record["lazy_side"] = self._regret_side

        def describe(s, key="pick"):
            m, model_m, saving, se, lcb, gain_s, regret_s, c, _, edge, acq, deferred, undo, grow = s
            out = {key: m, f"t_{key}_ms": model_m * ratio, "saving_ms": saving * ratio,
                   "se_saving_ms": se * ratio, "lcb_saving_ms": lcb * ratio,
                   "relative_saving": saving / model.model_n if model.model_n else 0.0,
                   "predicted_gain_s": gain_s, "required_gain_s": c + deferred + undo, "regret_s": regret_s}
            if grow:
                # the gain is the expected one (the growth gate); its lower bound takes Z
                out["expected_gain"] = True
                out["undo_s"] = undo
            if acq:
                out["deferred_s"] = deferred
            if edge is not None:
                out["credited_at"] = edge
            return out

        def charged(s):
            """The cost text of a scored count's gate: the transition, plus the saving an acquisition
            defers, plus (a growth) the transition back weighted by the chance it is not faster."""
            c, acq, deferred, undo = s[7], s[10], s[11], s[12]
            text = f"{c:.2f} s" + (f" plus the {deferred:.2f} s of saving its {acq:.0f} s acquisition defers"
                                   if acq else "")
            return text + (f" plus {undo:.2f} s for undoing it if it is not faster" if s[13] and undo >= 0.005 else "")

        def gain_text(s):
            return "expected gain" if s[13] else "gain"

        if n > reachable:
            # the slots no longer place the count running: the fastest predicted
            # count they place, gates waived (staying is not possible)
            best = fastest(scored)
            detail = describe(best)
            detail.update(cost_for(best[0])[2])
            state["predicted_ms"] = best[1] * ratio
            return finish(best[0], f"{prefix}the reachable ceiling {reachable} is below the {n} ranks running; "
                                   f"releasing to {best[0]}, the fastest predicted count at or below it",
                          action="release", forced=True, **detail)

        if failed:
            # After a change that slowed the run the count left is known to be
            # faster; the model, now with the slower count measured, may know a
            # better one. The lazy gate is waived: the regret is already measured.
            back = failed[0]
            chosen = fastest(eligible)
            if chosen is not None and back is not None and chosen[0] != back:
                if cpu_fit["kind"] == "prior":
                    # The unidentified prior predicted the change that just failed; its
                    # prediction of another count is the same scaling the measurement
                    # contradicts (62 -> 72 measured slower within the bound, then the
                    # prior's 98 measured 10% slower): the revert stands.
                    chosen = None
                else:
                    # Another count replaces the revert only when it is predicted
                    # significantly faster than the count left, not merely than the
                    # failed one: its verification compares it with the failed count,
                    # which any count near the one left beats. The two savings share
                    # the current count's terms, so adding their errors in quadrature
                    # overstates the difference's error (the revert is favoured).
                    _, s_back, se_back, _, _ = model.evaluate(back)
                    if chosen[2] - s_back - quantile * math.hypot(chosen[3], se_back) <= 0.0:
                        chosen = None
            if chosen is None or chosen[0] == back:
                return revert()
            detail = describe(chosen)
            detail.update(cost_for(chosen[0])[2])
            state["predicted_ms"] = chosen[1] * ratio
            if back is not None:
                # the count a failure of the replacement returns to when the failed count,
                # which that verification compares with, is banned (_verify)
                detail["revert_home"] = back
            return finish(chosen[0], failed[1] + f"the model predicts {chosen[0]} ranks faster than "
                                                 f"{failed[0] if failed[0] is not None else n} "
                                                 f"(saving {detail['relative_saving']:.1%} against {n}); moving there",
                          reverted_from=n, **detail)

        if self._replace is not None and self._replace.get("segment_dir") == str(segment_dir):
            # A comm excess (the verification above, or an earlier consult of this segment): the
            # growth stood, but the cycle missed its prediction and most of the miss lies outside
            # the pair compute, which the hosts the boundary added are blamed for. The count is
            # relaunched on other hosts when the miss, at its lower bound over the exchanges left,
            # repays the transition and the saving the acquisition defers (the gain gate; no lazy
            # wait: the windows the verification matched were run at the slow cycle already). The
            # manager blames and replaces the hosts (replacement_ready) or refuses
            # (replacement_refused), after which the measurement stands. Slower cores among the hosts
            # the growth added (_slow_core_excess) take the same gate with the cycle their ranks hold
            # every step back by in place of the miss.
            # The relaunch is judged like a growth (owner, 2026-10-25): its outcome is measured
            # against the blamed segment and a refuted blame is undone (_replacement_check), so the
            # miss is resolved at Z and its expected value over the exchanges left must repay the
            # transition and the saving the acquisition defers.
            rep = self._replace
            ex = rep["excess"]
            # a comm excess saves its miss (the cycle returns to its prediction); slower cores save what
            # their ranks hold every step back by (_slow_core_excess)
            slow = ex.get("signal") == "slow cores"
            saving = float(ex["saving_ms"] if slow else ex["miss_ms"])
            se_saving = float(ex["se_saving_ms"] if slow else ex["se_miss_ms"])
            t_after = float(ex["t_replaced_ms"] if slow else ex["t_predicted_ms"])
            lcb = saving - Z * se_saving
            expected = expected_positive(saving, se_saving)
            c = cost_for(n)[0]
            acq, acq_source = acquisition_cost(records, acquisition_s)
            deferred = acq * expected / op["cycle"] if acq and op["cycle"] > 0.0 else 0.0
            gain_s = remaining * expected / 1000.0
            detail = dict(comm_excess=ex, pick=n, t_pick_ms=t_after, saving_ms=saving,
                          se_saving_ms=se_saving, lcb_saving_ms=lcb,
                          relative_saving=saving / op["cycle"] if op["cycle"] else 0.0,
                          predicted_gain_s=gain_s, required_gain_s=c + deferred, transition_cost_s=c,
                          acquisition_s=acq, acquisition_source=acq_source)
            if acq:
                detail["deferred_s"] = deferred
            if lcb > 0.0 and gain_s > c + deferred:
                state["predicted_ms"] = t_after
                if slow:
                    head = (f"slow cores: {rep['from']} -> {n} measured {ex['t_measured_ms']:.2f} ms, and the "
                            f"ranks on {', '.join(ex['hosts'])} take {ex['pair_rise']:.0%} longer per atom for the "
                            f"pair interactions than those of every host held before ({ex['per_katom']:.1f} "
                            f"against {ex['reference_per_katom']:.1f} ms per 1,000 atoms), which every cycle "
                            f"waits {saving:.2f} ms for")
                else:
                    if ex.get("signal") == "pair work":
                        where = (f"the pair work (ranks x Pair time) rose {ex['pair_work_rise']:.1%} "
                                 f"({ex['pair_before_ms']:.2f} ms at {rep['from']} -> {ex['pair_after_ms']:.2f} ms "
                                 f"at {n})")
                    else:
                        where = (f"the rest of the cycle outside the pair compute rose {ex['rise_ms']:.2f} ms "
                                 f"({ex['rest_before_ms']:.2f} -> {ex['rest_after_ms']:.2f} ms, "
                                 f"{ex['rise_ms'] / ex['t_measured_ms']:.1%} of the cycle)")
                    head = (f"comm excess: {rep['from']} -> {n} measured {ex['t_measured_ms']:.2f} ms against "
                            f"{ex['t_predicted_ms']:.2f} ms predicted, and {where}")
                cost_text = f"{c:.2f} s" + (f" plus the {deferred:.2f} s of saving its {acq:.0f} s acquisition "
                                            f"defers" if acq else "")
                return finish(n, f"{prefix}{head}; a relaunch at {n} on other hosts, predicted saving "
                                 f"{detail['relative_saving']:.1%} (lower bound {lcb / op['cycle']:.1%}), expected "
                                 f"gain {gain_s:.2f} s over {remaining} exchanges exceeds the transition cost "
                                 f"{cost_text}",
                              action="replace", **detail)
            self._replace = None
            record["comm_excess"] = dict(ex, replacement="does not pay", predicted_gain_s=gain_s,
                                         required_gain_s=c + deferred)

        if chosen is not None:
            m = chosen[0]
            detail = describe(chosen)
            detail.update(cost_for(m)[2])
            if point is not None and point[0] != m:
                detail["point_pick"] = point[0]
            if not waits(chosen):
                # a count not measured yet (inside the slots held, or beyond them since
                # 2026-11-19): the lazy gate is waived, and the regret recorded is the gated
                # move's, when there is one
                detail["lazy_waived"] = True
                if lazy is not None:
                    detail["lazy_pick"] = lazy[0]
            if not chosen[8][2]:
                # lazy capacity provisioning: move once the time the change would have
                # saved since it became eligible repays the transition
                return finish(n, f"{prefix}lazy capacity provisioning: {m} ranks would have saved "
                                 f"{chosen[6]:.2f} s of the {chosen[7]:.2f} s transition so far; holding",
                              **detail)
            state["predicted_ms"] = chosen[1] * ratio
            reason = (f"{prefix}change {n} -> {m}: predicted saving {detail['relative_saving']:.1%} "
                      f"(lower bound {detail['lcb_saving_ms'] / op['cycle']:.1%}), {gain_text(chosen)} "
                      f"{chosen[5]:.2f} s over {remaining} exchanges exceeds the transition cost "
                      f"{charged(chosen)}")
            return finish(m, reason, **detail)

        if point is None:
            if balance is not None and balance > reachable and n >= max(pool + [n]):
                return finish(n, f"{prefix}balance point {balance} ranks exceeds the ceiling {reachable}; "
                                 f"holding at the ceiling (the fixed peer waits for this one)",
                              converged=True, pick=n)
            probe = self._probe_pick(scored, observed, n, lo, model.model_n + tie, cpu_fit, acc_fit) if probe else None
            if probe is not None:
                return finish(n, f"{stop or prefix}pick equals the current allocation; holding (a safety boundary "
                                 f"may probe {probe[0]} ranks, predicted no slower, to measure the release "
                                 f"direction)", converged=True, pick=n, probe_pick=probe[0],
                              t_probe_ms=probe[1] * ratio)
            return finish(n, (stop or prefix) + "pick equals the current allocation; holding", converged=True, pick=n)
        detail = describe(point)
        detail.update(cost_for(point[0])[2])
        m, _, saving, se, lcb, gain_s, regret_s, c, gates = point[:9]
        if not gates[0]:
            return finish(n, f"{prefix}predicted saving {detail['relative_saving']:.1%} at {m} ranks is within "
                             f"the noise (lower bound {lcb * ratio:.3f} ms); holding", converged=True, **detail)
        return finish(n, f"{prefix}predicted {gain_text(point)} {gain_s:.2f} s over {remaining} exchanges at {m} "
                         f"ranks does not exceed the transition cost {charged(point)}; holding",
                      converged=True, **detail)

    def _shape(self, geometry):
        """h(n) of the rollover term: the ghost ratio of the CPU peer's box when the geometry is known.

        The function (and its per-count cache) is kept while the geometry stays the same.
        """
        if not geometry or not geometry.get("box") or not geometry.get("ghost_cutoff"):
            return ghost_shape
        key = json.dumps(geometry, sort_keys=True, default=str)
        if self._shape_cache is not None and self._shape_cache[0] == key:
            return self._shape_cache[1]
        shape = self._grid_shape(geometry)
        self._shape_cache = (key, shape)
        return shape

    @staticmethod
    def _grid_shape(geometry):
        """h(n) = grid.cube_ghost_ratio of the CPU peer's box and ghost cutoff.

        Smooth in n: the grid LAMMPS builds for a candidate count has a
        ghost ratio within GRID_TOLERANCE of the best nearby count, but the
        exact ratio jumps between neighbouring candidates (9.4 at 88 = 11 x
        4 x 2 against 12.9 at 100 = 5 x 5 x 4 on the review box with a
        non-periodic z), and a c fitted on three or four counts would turn
        those jumps into predicted savings that are not there.
        """
        try:
            from . import grid
        except ImportError:    # run as a script
            import grid  # noqa: E402
        lengths = grid.box_lengths(geometry["box"])
        cutoff = float(geometry["ghost_cutoff"])
        dimension = 2 if geometry.get("dimension") == 2 else 3
        cache = {}

        def shape(n):
            n = int(round(n))
            if n not in cache:
                cache[n] = grid.cube_ghost_ratio(n, lengths, cutoff, dimension)
            return cache[n]
        return shape

    @staticmethod
    def _balance(op, n, cpu_fit):
        """Balance count A / (G - b) from the current operating point (record, ceiling reason and the
        growth cap, _balance_cap), against the accelerator's measured service G; with the timer split,
        the count at which its prediction from the current count reaches G. None for the rollover and
        flat fits and when the CPU peer is the slower at any allocation."""
        if cpu_fit["kind"] == "timers":
            return cpu_fit["balance"](op["gpu"]) if op.get("gpu") else None
        floor = cpu_fit["b"] if cpu_fit["kind"] in ("prior", "fit") else None
        if floor is None or op["cpu"] <= floor or op["gpu"] <= floor:
            return None
        return int(math.ceil((op["cpu"] - floor) * n / (op["gpu"] - floor) - 1e-9))

    @staticmethod
    def _balance_count(n, balance, grid_counts, pool, hi, allowed):
        """The first of grid_counts at or above the balance count, for the pool, else None.

        Growth stops at the balance count itself (owner, 2026-11-02). Above
        the slots held the candidates step in whole nodes, and the first of
        them at or above the balance can lie most of a node's slots past it:
        E3's job 19021762 grew to 957 for a balance of 902, where the node
        below gave 893. None without grid_counts, with the balance at or
        below n, when the count is the pool's already or not allowed (banned,
        unreachable, beyond the largest count the manager offers), and beyond
        the trust region's upper bound hi unless a
        count of the pool lies beyond it too (an exception _pool makes): the
        count then shortens that step to the balance.
        """
        if not grid_counts or balance is None or balance <= n:
            return None
        exact = min((int(m) for m in grid_counts if int(m) >= balance), default=None)
        if exact is None or exact in pool or not allowed(exact):
            return None
        if exact > hi and not any(m > exact for m in pool):
            return None
        return exact

    @staticmethod
    def _balance_cap(pool, n, balance):
        """The largest count a growth may take, when that leaves a count of the pool out, else None.

        Growth stops at the balance (owner, 2026-10-29): the first count of
        the pool at or above the balance count (_balance), or n itself when
        the balance lies at or below it. None without a balance or with no
        count of the pool at or above it (the trust region bounds the step).
        """
        if balance is None:
            return None
        if balance <= n:
            cap = n
        else:
            above = [m for m in pool if m >= balance]
            if not above:
                return None
            cap = min(above)
        return cap if any(m > cap for m in pool) else None

    @staticmethod
    def _trust(observed, reach=None):
        """(lo, hi) of the trust region: n_min / TRUST_FACTOR to TRUST_FACTOR x n_max observed, or to
        reach (_reach, the zero-floor balance estimate) when that lies farther."""
        counts = sorted(observed)
        hi = TRUST_FACTOR * counts[-1]
        return counts[0] / TRUST_FACTOR, max(hi, reach) if reach is not None else hi

    @staticmethod
    def _reach(op, n):
        """n C / G, the count that balances the peers if C(n) scales ideally, while the CPU peer is the slower.

        Under C(m) = a/m + b with b >= 0 the balance count n (C - b) / (G - b)
        lies at or beyond it whenever C > G, so a step there cannot overshoot
        the balance point: it only stops short of it by what the floor holds
        back (owner, 2026-10-25; a model fitted on one count otherwise grew
        62 -> 126 -> 242 where its own balance estimate was 245). None when
        the CPU peer is not the slower.
        """
        cpu, gpu = op.get("cpu"), op.get("gpu")
        if not cpu or not gpu or cpu <= gpu:
            return None
        return n * cpu / gpu

    def _probe_pick(self, scored, observed, n, lo, no_slower, cpu_fit, acc_fit):
        """The scored count a safety boundary may relaunch at to measure the release direction, else None.

        Design limit O1: a run holding a count no measurement lies below, the
        accelerator's dependence on the CPU count (g1) not accepted, predicts
        no release faster, so it never learns of one. Below the lowest count
        observed the CPU service follows the prior's ideal scaling (b = 0: on
        strong scaling alone, the slowest a release can be), or the timer
        split, which also rises toward fewer ranks, and the
        accelerator's service is flat (g1 = 0), so an accelerator that slows
        with the CPU load, or a rollover, stays unseen; a start at the
        ceiling, where the derived start lands on one node, is the common
        case. The probe is the largest allowed count inside the trust region
        whose pair with n spans MIN_RELATIVE_SPREAD (the spread that
        identifies a fit), when the model predicts it no slower than the count
        running (its model cycle at most the current count's, floating-point
        tie aside): a safety boundary, which relaunches anyway, may move
        there at no boundary of its own (owner decision of 2026-10-08), and
        the measurement there, with the accelerator's matched windows across
        that boundary (a drift-free g1 over a pair that identifies it, which the
        model then extrapolates one identification step further when it is
        conditioned), decides the next move under the ordinary
        rule. None with a flat CPU model (it predicts no count slower from no
        measurement), a count observed below n, observed counts that span
        MIN_RELATIVE_SPREAD (they identify a fit), or a boundary pair that
        spans it (the accelerator's dependence on the count is measured: a
        probe's own pair ends the chain, and a g1 it accepted moves the run on
        its own); a closer pair, such as a start snap 7 -> 6, does not. A
        pending verification also excludes it, although consult concludes or
        waits on one before the pick.
        """
        spans = any(abs(to - frm) / (to + frm) >= MIN_RELATIVE_SPREAD for frm, to, *_ in self._accelerator_pairs)
        if (self.pending is not None or cpu_fit["kind"] == "flat" or spans or min(observed) < n
                or len(pool_counts(observed)) >= 2):
            return None
        # the largest count whose pair with n spans MIN_RELATIVE_SPREAD, the spread at which a
        # pair of counts identifies a fit (_fit_cpu, _fit_accelerator), predicted no slower: the
        # probe identifies g1 and the CPU slope, nothing more is asked of it, and a count farther
        # down lies nearer the balance point, where the per-cycle imbalance the window scatter
        # understates (_Model.calibrate) makes a count predicted equal slower
        top = n * (1.0 - MIN_RELATIVE_SPREAD) / (1.0 + MIN_RELATIVE_SPREAD)
        below = [s for s in scored if lo <= s[0] <= top and s[9] is None]
        if not below:
            return None
        probe = max(below, key=lambda s: s[0])
        return probe if probe[1] <= no_slower else None

    def _largest_allowed(self, reachable, candidates):
        """The largest count at or below reachable a forced release may land on.

        Allowed (a candidate when candidates are given, not banned, at least
        min_ranks) when one exists; otherwise the largest candidate, or
        count, the slots place, since bans cannot keep a count they no
        longer place.
        """
        if candidates is not None:
            ordered = sorted({int(c) for c in candidates if 1 <= int(c) <= reachable}, reverse=True)
            for m in ordered:
                if m >= self.min_ranks and not self.is_banned(m):
                    return m
            return ordered[0] if ordered else max(1, reachable)
        m = reachable if self.ban_above is None else min(reachable, self.ban_above - 1)
        while m >= self.min_ranks and (m in self.banned or m in self.ban_counts):
            m -= 1
        if m >= self.min_ranks and (self.ban_below is None or m > self.ban_below):
            return m
        return max(1, reachable)

    def _pool(self, n, held, reachable, candidates, observed, reach=None):
        """Counts other than n this consult may choose: allowed, inside the trust region."""
        counts = sorted(observed)
        lo, hi = self._trust(observed, reach)

        def allowed(m):
            return self.min_ranks <= m <= reachable and m != n and not self.is_banned(m)

        if candidates is not None:
            base = sorted({int(c) for c in candidates if allowed(int(c))})
            pool = [m for m in base if lo <= m <= hi]
            # the trust region snapped to the candidate set: the nearest candidate
            # beyond a bound that leaves one side empty
            if not any(m > n for m in pool):
                pool += [m for m in base if m > n][:1]
            if not any(m < n for m in pool):
                pool += [m for m in base if m < n][-1:]
            # and past the slots held, where the region reaches beyond them but the next
            # whole node's candidate lies beyond the region: that candidate, credited at the
            # region's edge, so growth past the node need not first take a small step to a
            # candidate between n and the slots held (60 -> 62 before 126)
            if held < hi and not any(m > held for m in pool):
                pool += [m for m in base if m > max(hi, held)][:1]
            # beyond the slots held, every whole node's candidate the region admits: one boundary
            # may take several nodes (owner, 2026-10-20; one node per boundary before)
            return self._thin(sorted(set(pool)), n, counts)
        top, bottom = min(int(math.floor(hi)), reachable), max(int(math.ceil(lo)), self.min_ranks)
        if top < bottom:
            return []
        return self._thin([m for m in range(bottom, top + 1) if allowed(m)], n, counts)

    @staticmethod
    def _thin(pool, n, counts):
        """At most about MAX_EVALUATED counts of the sorted pool: a geometric sample plus key counts."""
        if len(pool) <= MAX_EVALUATED:
            return pool
        keep = set(pool[:1] + pool[-1:]) | (set(counts) & set(pool))
        below, above = [m for m in pool if m < n], [m for m in pool if m > n]
        keep |= set(below[-1:] + above[:1])
        ratio = (pool[-1] / pool[0]) ** (1.0 / (MAX_EVALUATED - 1))
        marks = [pool[0] * ratio ** i for i in range(MAX_EVALUATED)]
        index = 0
        for mark in marks:
            while index < len(pool) - 1 and pool[index] < mark:
                index += 1
            keep.add(pool[index])
        return sorted(keep)

    def _relaunch_pair(self, seg, previous_dir):
        """Matched windows across a same-count boundary: the relative change and its within variance.

        The first stationary regime of a segment that runs the count the
        segment before it ran, against that segment's last as many windows:
        what a relaunch alone moves the cycle by, the reference for a
        verification's matched windows (which the drift between operating
        points measured far apart in time does not describe).
        """
        if not self.previous_regime or self.previous_regime[0] != previous_dir:
            return None
        after = [w[0] for w in seg.regime]
        before = self.previous_regime[1][-len(after):]
        if len(before) < 2 or len(after) < 2:
            return None
        med_b, se_b, _, _ = relative_se(before)
        med_a, se_a, _, _ = relative_se(after)
        if not med_b:
            return None
        pair = {"previous_dir": previous_dir, "windows": [len(before), len(after)],
                "change": (med_a - med_b) / med_b, "within_var": se_a * se_a + se_b * se_b}
        gpu = self._matched_gpu(seg)
        if gpu is not None:
            pair["gpu_change"], pair["gpu_within_var"] = gpu[1], gpu[2]
        return pair

    def _matched_gpu(self, seg):
        """(service before in ms, relative change, within variance) of the accelerator over matched windows."""
        if not self.previous_regime or len(self.previous_regime) < 3:
            return None
        after = [w[2] for w in seg.regime]
        before = self.previous_regime[2][-len(after):]
        if len(before) < 2 or len(after) < 2:
            return None
        med_b, se_b, _, _ = relative_se(before)
        med_a, se_a, _, _ = relative_se(after)
        if not med_b:
            return None
        return med_b, (med_a - med_b) / med_b, se_a * se_a + se_b * se_b

    def _accelerator_pair(self, seg, previous_dir, n):
        """The accelerator's service over matched windows across a count-changing boundary.

        The first stationary regime at the new count against the segment
        before's last as many windows, seconds apart, so the load drift that
        operating points measured minutes apart carry (2-5% under slow drift,
        read as a slope when one count was measured earlier) stays out; what
        a relaunch alone moves the service by (the post-launch warm-up
        included) is measured the same way across same-count boundaries.
        """
        if not self.previous_regime or self.previous_regime[0] != previous_dir or len(self.previous_regime) < 4:
            return None
        before_n = self.previous_regime[3]
        if not before_n or before_n == n:
            return None
        gpu = self._matched_gpu(seg)
        if gpu is None:
            return None
        return {"previous_dir": previous_dir, "from": int(before_n), "to": int(n), "gpu_before_ms": gpu[0],
                "change": gpu[1], "within_var": gpu[2]}

    @staticmethod
    def _accelerator_entry(pair):
        return (int(pair["from"]), int(pair["to"]), float(pair["gpu_before_ms"]), float(pair["change"]),
                float(pair.get("within_var") or 0.0))

    def _relaunch_variance(self, pairs=None):
        """Variance a relaunch adds to a matched-window change beyond the windows' own, pooled."""
        pairs = self._relaunch if pairs is None else pairs
        if not pairs:
            return 0.0
        return max(0.0, statistics.fmean(d * d - w for d, w in pairs))

    def _comm_excess(self, p, seg, relaunch_var):
        """Attribute a growth's prediction miss to the hosts it added, over the matched windows.

        The growth stood (no slower than the count left), but the cycle at
        the new count may still miss the cycle the decision predicted
        (t_predicted_ms, the pick's modelled cycle, with the saving's error):
        the rest of the cycle beyond the Pair timer (communication, neighbor
        lists, fixes) and the pair work (ranks x the Pair timer) are compared
        between the matched windows of the segment before the change and the
        regime at the new count. Returns the numbers, with "excess" True when
        the miss is significant and either the pair work rose significantly
        by at least PAIR_WORK_RISE (slower cores: ``signal`` "pair work"), or
        the rise of the rest is significant and at least COMM_EXCESS_SHARE of
        the cycle measured (``signal`` "rest"): the model's own errors
        (the prior's floor, the grid's imbalance) lie in the compute and
        leave the rest of the cycle within a few percent of it (one clean
        replacement of ten jobs: 9.2%, which _replacement_check undoes), while a
        slow host raises it, by its communication (E3 jobs 5, 6 and 8: two
        EPYC 7543 nodes, the Pair time unchanged, the rest up 14-22% of the
        cycle) or by its slower cores, which the other hosts' ranks wait
        for (jobs 8 and 9: an EPYC 7713P node, 15-19%, but 6.99% in job 12,
        which the pair work caught at +11.5%: how that wait splits between
        the Pair and Comm timers varies from run to run, while the slower
        cores' own Pair time always raises the pair work); the hosts the
        boundary added are then the suspect. The rise's share of the miss
        cannot tell a slow-compute host holding half the ranks from the
        model's error (it sits near one half: job 8 fired at 0.54, job 9
        did not at 0.47). The pair work compares the ranks of the segment
        before (a growth's count left, a replacement's own count) with the
        new ones. None without a prediction, Timer categories, matched
        windows, or after a refuted blame.
        """
        try:
            back, to = int(p.get("from") or 0), int(p.get("to") or 0)
        except (TypeError, ValueError):
            return None
        t_pred = p.get("t_predicted_ms")
        if to <= back or not t_pred or self._blame_refuted:
            return None
        prev = self.previous_regime
        if not prev or prev[0] != str(p.get("previous_dir")) or len(prev) < 5:
            return None
        after = list(seg.regime)
        k = len(after)
        before_cycle, before_timers = prev[1][-k:], prev[4][-k:]
        rest_before = [c - t[0] for c, t in zip(before_cycle, before_timers) if t[0] is not None]
        rest_after = [w[0] - w[5] for w in after if w[5] is not None]
        if len(rest_before) < 2 or len(rest_after) < 2:
            return None
        t_pred = float(t_pred)
        med_a, se_a, _, _ = relative_se([w[0] for w in after])
        med_rb, se_rb, _, _ = relative_se(rest_before)
        med_ra, se_ra, _, _ = relative_se(rest_after)
        miss = med_a - t_pred
        se_pred = float(p.get("se_predicted_ms") or 0.0)
        se_miss = math.sqrt((se_a * med_a) ** 2 + se_pred ** 2 + relaunch_var * med_a * med_a)
        rise = med_ra - med_rb
        se_rise = math.sqrt((se_ra * med_ra) ** 2 + (se_rb * med_rb) ** 2 + relaunch_var * med_ra * med_ra)
        missed = miss > Z * se_miss
        rest = rise > Z * se_rise and rise >= COMM_EXCESS_SHARE * med_a
        out = {"t_predicted_ms": t_pred, "t_measured_ms": med_a, "se_measured_ms": se_a * med_a,
               "miss_ms": miss, "se_miss_ms": se_miss,
               "rest_before_ms": med_rb, "rest_after_ms": med_ra, "se_rest_after_ms": se_ra * med_ra,
               "rise_ms": rise, "se_rise_ms": se_rise, "windows": [len(rest_before), len(rest_after)]}
        # slower cores: the same pair work spread over more ranks takes ranks x Pair time longer
        pair_before = [t[0] for t in before_timers if t[0] is not None]
        pair_after = [w[5] for w in after if w[5] is not None]
        cores = False
        if len(pair_before) >= 2 and len(pair_after) >= 2:
            med_pb, se_pb, _, _ = relative_se(pair_before)
            med_pa, se_pa, _, _ = relative_se(pair_after)
            # the ranks of the segment the windows before come from: the count left by a growth, the
            # same count for a replacement's comparison with the blamed segment
            ranks_before = int(prev[3]) if len(prev) > 3 and prev[3] else back
            if med_pb:
                work = to * med_pa / (ranks_before * med_pb) - 1.0
                se_work = (1.0 + work) * math.sqrt(se_pa * se_pa + se_pb * se_pb + relaunch_var)
                cores = work > Z * se_work and work >= PAIR_WORK_RISE
                out.update(pair_before_ms=med_pb, pair_after_ms=med_pa, se_pair_after_ms=se_pa * med_pa,
                           pair_work_rise=work, se_pair_work=se_work)
        out["excess"] = bool(missed and (rest or cores))
        if out["excess"]:
            out["signal"] = "rest" if rest else "pair work"
        comm_before = [t[1] for t in before_timers if t[1] is not None]
        comm_after = [w[6] for w in after if w[6] is not None]
        if comm_before and comm_after:
            out["comm_before_ms"] = statistics.median(comm_before)
            out["comm_after_ms"] = statistics.median(comm_after)
        return out

    @staticmethod
    def _slow_core_excess(verification, slow):
        """Slower cores among the hosts a growth added, as the excess their replacement is weighed on.

        slow: the manager's per-host Pair test of the hosts the growth added
        (Manager.slow_core_finding, consult's slow_hosts): the hosts whose
        ranks take at least PAIR_WORK_RISE longer per atom for the pair
        interactions than those of every host held before, and the cycle
        that replacing them saves (the ranks synchronize every step, so the
        step waits for the slowest ranks' Pair time). It names them after
        any growth, also where _comm_excess cannot: a step of many times the
        ranks lowers the rest of the cycle, and one slow node among many
        raises the pair work by a few percent only (the wide case's first
        step, about 11x; owner, 2026-10-30). The cycle, rest and Pair time
        measured come from _comm_excess when it ran (blamed_numbers: the
        replacement is compared with this segment), with the saving
        (saving_ms, its error) and the cycle predicted without the named
        hosts (t_replaced_ms).
        """
        ex = dict(verification.get("comm_excess") or {})
        t_measured = ex.get("t_measured_ms", verification.get("t_after_ms"))
        saving = float(slow["saving_ms"])
        ex.update(excess=True, signal="slow cores", t_measured_ms=t_measured, saving_ms=saving,
                  se_saving_ms=float(slow.get("se_saving_ms") or 0.0), t_replaced_ms=float(t_measured) - saving,
                  hosts=list(slow["hosts"]), host_times=slow.get("host_times") or {},
                  per_katom=slow.get("per_katom"), reference_per_katom=slow.get("reference_per_katom"),
                  pair_rise=slow.get("pair_rise"))
        return ex

    def _replacement_excess(self, p, seg, relaunch_var):
        """A replacement's own excess over the hosts it replaced, at the same count; None without numbers.

        A replacement runs the blamed segment's count and processor grid on
        other hosts. When it measures slower than the count the growth left
        (_verify) and also significantly slower than the blamed segment, by Z
        standard errors of the difference, with the rest of the cycle
        outside the Pair timer risen against the blamed segment's by
        COMM_EXCESS_SHARE of the cycle or more, or the pair work by
        PAIR_WORK_RISE or more (both significant, as in _comm_excess), its
        own hosts slowed it: "excess" True. E3's fourteenth job replaced an
        EPYC 7713P node by two EPYC 7543 nodes, and 506 ranks ran 15.4 ms
        against the blamed 12.7 ms, the rest of the cycle 8.1 -> 11.1 ms. That
        refutes neither the count nor the blamed hosts: _verify undoes the
        growth without the ban a slower count earns, the consult sets the
        segment's measurement aside, and the manager blames the
        replacement's hosts (Manager.settle_replacement). None without the
        blamed segment's cycle and rest (a record from before 2026-10-26
        lacks the rest's error, for which the rise's stands in) or without
        Timer categories.
        """
        blamed, rest_blamed = p.get("blamed_ms"), p.get("blamed_rest_ms")
        after = list(seg.regime)
        rests = [w[0] - w[5] for w in after if w[5] is not None]
        if not blamed or rest_blamed is None or len(after) < 2 or len(rests) < 2:
            return None
        blamed, rest_blamed = float(blamed), float(rest_blamed)
        med_a, se_a, _, _ = relative_se([w[0] for w in after])
        med_r, se_r, _, _ = relative_se(rests)
        slower = med_a - blamed
        se_slower = math.sqrt((se_a * med_a) ** 2 + float(p.get("se_blamed_ms") or 0.0) ** 2
                              + relaunch_var * med_a * med_a)
        rise = med_r - rest_blamed
        se_rise = math.sqrt((se_r * med_r) ** 2 + float(p.get("se_blamed_rest_ms") or 0.0) ** 2
                            + relaunch_var * med_r * med_r)
        rest = rise > Z * se_rise and rise >= COMM_EXCESS_SHARE * med_a
        out = {"t_measured_ms": med_a, "blamed_ms": blamed, "slower_ms": slower, "se_slower_ms": se_slower,
               "rest_ms": med_r, "rest_blamed_ms": rest_blamed, "rise_ms": rise, "se_rise_ms": se_rise,
               "windows": len(after)}
        cores = False
        pairs = [w[5] for w in after if w[5] is not None]
        pair_blamed = p.get("blamed_pair_ms")
        if pair_blamed and len(pairs) >= 2:
            med_p, se_p, _, _ = relative_se(pairs)
            # the same count on both sides: the pair work is the ratio of the Pair times
            work = med_p / float(pair_blamed) - 1.0
            se_work = (1.0 + work) * math.sqrt(se_p * se_p + (float(p.get("se_blamed_pair_ms") or 0.0)
                                                              / float(pair_blamed)) ** 2 + relaunch_var)
            cores = work > Z * se_work and work >= PAIR_WORK_RISE
            out.update(pair_ms=med_p, pair_blamed_ms=float(pair_blamed), pair_work_rise=work, se_pair_work=se_work)
        out["excess"] = bool(slower > Z * se_slower and (rest or cores))
        if out["excess"]:
            out["signal"] = "rest" if rest else "pair work"
        return out

    def _replacement_check(self, p, verification, relaunch_var):
        """The count on replacement hosts against the blamed segment at the same count, else None.

        Both segments run the same count and processor grid, so only the
        hosts (and the time between them) differ: the blame stands when the
        replacement is significantly faster than the blamed segment, by Z
        standard errors of the difference (each median's own error and the
        drift between relaunches); otherwise the comparison is made again over
        the replacement segment's later windows, and a blame not confirmed
        by the end of that segment is refuted on its point estimate
        (_replacement_due_check). A refutation returns a slower node to the
        pool and ends blaming for the run, so it rests on the whole
        replacement segment: E3's fifteenth job checked its replacement at
        the segment's first stationary consult, inside a burst of about 20 s
        that raised Comm and Modify on every host (21.4 +- 5.1 ms against the
        blamed 18.0 ms, and 21.8 +- 2.0 ms five windows later), and the rule
        then in force refuted the blame of a node whose ranks ran the pair
        interactions 34% slower per atom; the replacement ran 15.0 ms over the
        segment. Re-running the
        excess test against the segment before the change could not tell:
        a clean replacement onto a second node may raise the rest of the
        cycle by a few percent of it (E3's tenth job: 9.2% against a 7%
        bound, while the replacement ran 6.6 ms faster than the blamed
        hosts). Without the blamed segment's cycle (a record from before
        2026-10-23) or the replacement's, None.
        """
        blamed, se_blamed = p.get("blamed_ms"), p.get("se_blamed_ms")
        ex = verification.get("comm_excess") or {}
        after, se_after = ex.get("t_measured_ms"), ex.get("se_measured_ms")
        if after is None:
            after, se_after = verification.get("t_after_ms"), None
        if not blamed or not after:
            return None
        blamed, after = float(blamed), float(after)
        se = math.sqrt(float(se_blamed or 0.0) ** 2 + float(se_after or 0.0) ** 2 + relaunch_var * after * after)
        gain = blamed - after
        return {"blamed_ms": blamed, "replacement_ms": after, "gain_ms": gain, "se_gain_ms": se,
                "faster": bool(gain > Z * se)}

    def _replacement_due_check(self, seg, final):
        """The verdict on a replacement not yet confirmed faster, over the windows of `seg`.

        The replacement segment's regime (its cycle median and error) against
        the blamed segment's cycle, as _replacement_check compares them: the
        blame stands as soon as the replacement is significantly faster;
        otherwise the comparison waits for more windows, and once the segment
        ends (final) or its windows fill the statistics span, the point
        estimate decides, the blame standing when the replacement measured
        faster and refuted when not. None while it waits.
        """
        due = self._replacement_due
        cycles = [w[0] for w in seg.regime]
        if len(cycles) < 2:
            if not final:
                return None
            check = dict(due["first"], final=True)     # nothing more measured: the first comparison's estimate
            check["faster"] = check["gain_ms"] > 0.0
            return check
        med, se_med, _, _ = relative_se(cycles)
        relaunch_var = self._relaunch_variance()
        blamed = float(due["blamed_ms"])
        se = math.sqrt(float(due.get("se_blamed_ms") or 0.0) ** 2 + (se_med * med) ** 2
                       + relaunch_var * med * med)
        gain = blamed - med
        check = {"blamed_ms": blamed, "replacement_ms": med, "gain_ms": gain, "se_gain_ms": se,
                 "windows": len(cycles)}
        if gain > Z * se:
            check["faster"] = True
        elif final or seg.steady_count() >= STATS_SPAN:
            check["faster"] = bool(gain > 0.0)
            check["point_estimate"] = True
        else:
            return None
        if final:
            check["final"] = True
        return check

    def _replacement_verdict(self, check, record):
        """Write a replacement's verdict into a consult's record: the blame stands (replacement_clean) or is
        refuted for the run (comm_excess_again), which the manager settles (Manager.settle_replacement)."""
        self._replacement_due = None
        record["replacement_check"] = check
        if check["faster"]:
            record["replacement_clean"] = True
        else:
            # the replacement is no faster than the blamed hosts at the same count: the hosts were
            # not the cause (the count, the path or the fabric is), the manager returns them to the
            # pool, and no further blame is laid this run
            self._blame_refuted = True
            record["comm_excess_again"] = check

    def _verify(self, seg, relaunch_var, reachable):
        """Compare the count launched with the one left, over matched window counts.

        Returns (outcome, verification): outcome is None when the change
        stands, "wait" when a growth measured slower but not significantly so
        while the segment before it offers more windows to match (the
        verification stays pending and the next consult repeats it with more
        windows: a first stationary regime of 8-10 windows cannot resolve a
        slowdown of a few percent), else (count to return to, reason prefix),
        the count None when the count left is banned or no longer reachable.
        """
        p = self.pending
        after = [w[0] for w in seg.regime]
        k = len(after)
        before = None
        if self.previous_regime and self.previous_regime[0] == str(p.get("previous_dir")):
            before = self.previous_regime[1][-k:]
        if before and len(before) >= 2:
            med_b, se_b, _, _ = relative_se(before)
            matched = len(before)
        else:
            med_b = (p.get("before") or {}).get("cycle")
            se_b = (p.get("before") or {}).get("se_cycle") or 0.0
            matched = None
        med_a, se_a, _, _ = relative_se(after)
        self.pending = None
        if not med_b:
            return None, None
        change = (med_a - med_b) / med_b
        se = math.sqrt(se_b * se_b + se_a * se_a + relaunch_var)
        back, to = p["from"], p["to"]
        verification = {"from": back, "to": to, "t_before_ms": med_b, "t_after_ms": med_a,
                        "change": change, "se_change": se, "windows": [matched, k]}
        if p.get("wanted") != to:
            verification["partial_of"] = p.get("wanted")
        if p.get("predicted_saving") is not None:
            verification["predicted_saving"] = p["predicted_saving"]
        # A change stands when it made the run no slower (wall time; the slots held
        # are free both ways). A growth measured slower but within the bound waits
        # while the segment before it offers more windows to match; once none are
        # left its point estimate decides, as for a release: the count left was
        # measured faster over matched windows, so the growth is reverted.
        bound = Z * se if to > back else 0.0
        verification["bound"] = bound
        if to > back and 0.0 < change <= bound:
            available = (len(self.previous_regime[1]) if matched is not None
                         else int((p.get("before") or {}).get("windows") or 0))
            verification["inconclusive"] = True
            # bounded by the segment's steady windows, not the regime's, which a
            # detected change can keep short
            if seg.steady_count() < min(available, STATS_SPAN):
                self.pending = p
                return "wait", verification
        if change <= 0.0:
            excess = self._comm_excess(p, seg, relaunch_var)
            if excess is not None:
                verification["comm_excess"] = excess
            return None, verification
        # the region beyond the failed count is banned: a growth that slowed the run
        # significantly bans every count at or above it (and refutes the prior's ideal
        # scaling, _fit_cpu), a release that did not make it faster every count at or
        # below it. A growth measured slower within the bound is reverted on its point
        # estimate and bans that count alone (until the region bans expire): one noisy
        # verification bans no region and refutes no prior. A replacement of a revert
        # that lies between the count the first change left (home, measured faster) and
        # the failed count also bans its count alone: its region would cover home, and a
        # revert never returns a banned count.
        home = p.get("home")
        covers_home = home is not None and (home > to if to > back else home < to)
        # a replacement slower than the count the growth left may owe it to its own hosts: then
        # neither the count nor the blamed hosts are refuted, and the growth is undone without a ban
        excess = self._replacement_excess(p, seg, relaunch_var) if p.get("replacement") and to > back else None
        if excess is not None:
            verification["replacement_excess"] = excess
        if excess is not None and excess["excess"]:
            reason = (f"the replacement at {to} ran {excess['slower_ms']:.2f} ms slower than the hosts it replaced "
                      f"({excess['t_measured_ms']:.2f} against {excess['blamed_ms']:.2f} ms) with "
                      + (f"the rest of the cycle {excess['rest_blamed_ms']:.2f} -> {excess['rest_ms']:.2f} ms"
                         if excess["signal"] == "rest" else f"the pair work {excess['pair_work_rise']:+.1%}")
                      + f", and {change:+.1%} against {back}: its hosts slowed it, the count is not banned; ")
        elif to > back:
            if change <= bound:
                self.ban_counts.add(int(to))
                reason = (f"growth {back} -> {to} measured {change:+.1%} slower, within the bound "
                          f"{bound:.1%} over every window available; ")
            else:
                if covers_home:
                    self.ban_counts.add(int(to))
                else:
                    self.ban_above = to if self.ban_above is None else min(self.ban_above, to)
                self.refuted_above = to if self.refuted_above is None else min(self.refuted_above, to)
                reason = f"growth {back} -> {to} slowed the cycle by {change:+.1%} (bound {bound:.1%}); "
        else:
            if covers_home:
                self.ban_counts.add(int(to))
            else:
                self.ban_below = to if self.ban_below is None else max(self.ban_below, to)
            reason = (f"release {back} -> {to} did not make the cycle faster ({change:+.1%}, "
                      f"standard error {se:.1%}); ")
        if self.is_banned(back) or back > reachable or back < self.min_ranks:
            # a replacement of a revert (the failed count it left is banned) returns to the
            # count the failed change before it left, known faster, rather than holding
            if (home is not None and home != to and not self.is_banned(home)
                    and self.min_ranks <= home <= reachable):
                return (int(home), reason + f"cannot return to {back}; returning to {home}, which the change "
                                            f"before it left; "), verification
            return (None, reason + f"cannot return to {back}; "), verification
        return (back, reason), verification


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--segment-dir", required=True,
                        help="finished segment whose telemetry drives the decision")
    parser.add_argument("--current-ranks", type=int, required=True,
                        help="MD rank count of the finished (accepted) segment")
    parser.add_argument("--planned-ranks", type=int, required=True,
                        help="static plan's count for the next segment (informational)")
    parser.add_argument("--remaining-cycles", type=int, required=True,
                        help="exchanges left in the run after the finished segment")
    parser.add_argument("--next-index", type=int, required=True)
    parser.add_argument("--max-ranks", type=int, required=True,
                        help="site topology bound on MD ranks")
    parser.add_argument("--min-ranks", type=int, default=1)
    parser.add_argument("--cpu-peer", default="md", help="name of the malleable peer's monitor file prefix")
    parser.add_argument("--acc-peer", default="dpd", help="name of the fixed peer's monitor file prefix")
    parser.add_argument("--rejected", type=int,
                        help="rank count the acceptance test just rejected")
    parser.add_argument("--b-ms", type=float, default=Policy.b_ms,
                        help="prior for the CPU active-service floor, used only until the run "
                             "has observed two rank counts; then the floor is fitted online")
    parser.add_argument("--g1-ms-per-rank", type=float, default=Policy.g1_ms,
                        help="prior for the accelerator's active-service growth per CPU rank, "
                             "used until the run measures a significant one")
    parser.add_argument("--transition-cost-s", type=float, default=None,
                        help=f"transition cost used until segments.jsonl holds a measured "
                             f"boundary (otherwise the segment estimate, then "
                             f"{PRIOR_TRANSITION_COST_S:g} s)")
    # Set by the mscouple manager once it has timed a boundary, so its value
    # is labelled and ranked as a measurement rather than as the prior.
    parser.add_argument("--transition-cost-source", choices=("prior", "measured"), default="prior",
                        help=argparse.SUPPRESS)
    # Set by the mscouple manager: the rank count the slots held place now. A
    # pick above it needs new nodes, whose boundary costs are those of any path.
    parser.add_argument("--held-ranks", type=int, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    policy = Policy(b_ms=args.b_ms, g1_ms=args.g1_ms_per_rank)
    controller = Controller(args.run_dir, args.cpu_peer, args.acc_peer, min_ranks=args.min_ranks,
                            policy=policy)
    held = args.held_ranks if args.held_ranks is not None else args.max_ranks
    if args.rejected is not None:
        result = controller.reject(args.segment_dir, args.current_ranks, args.rejected,
                                   segment_index=args.next_index - 1, planned_ranks=args.planned_ranks,
                                   remaining_cycles=args.remaining_cycles, held_ceiling=held)
    else:
        result = controller.consult(args.segment_dir, args.current_ranks, args.current_ranks,
                                    args.remaining_cycles, held, args.max_ranks,
                                    transition_cost_s=args.transition_cost_s,
                                    transition_cost_source=args.transition_cost_source,
                                    segment_index=args.next_index - 1, planned_ranks=args.planned_ranks,
                                    probe=False)
    print(result["choice"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
