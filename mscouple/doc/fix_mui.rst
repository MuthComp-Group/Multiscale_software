.. index:: fix mui

fix mui command
===============

Syntax
""""""

.. code-block:: LAMMPS

   fix ID group-ID mui URI push-region receive-region N &
       keyword values ...

* ID and group-ID follow the standard fix command
* URI is a MUI MPI endpoint such as mpi://md/interface
* push-region and receive-region are region IDs in local box coordinates
* N is the positive number of local timesteps between exchanges

Only ten grouped keywords are available:

.. parsed-literal::

   scale L T M
   offset ox oy oz ot
   exchange send-fields receive-fields components
   mode mean|atom
   radius R
   relax velocity force
   monitor file
   window W
   manifest file
   resume C

``scale`` maps local length, time, and mass to the shared frame. ``offset``
sets the three coordinate offsets and the time offset. ``exchange`` selects
the sent fields, received fields, and vector components in one place. Each
field selection is ``none``, ``velocity``, ``force``, or ``both``; components
are ``x``, ``y``, ``z``, or a combination such as ``xyz``. ``radius`` is the
atom-mode Shepard radius in shared length units. The two ``relax`` values are
the velocity and force relaxation factors. ``monitor`` enables windowed
timing telemetry written as JSON lines to *file*; the value ``none`` (the
default) disables it, so input scripts can route the file name through a
variable. ``window`` is the positive number of exchanges per telemetry
record, default 100. ``manifest`` writes one JSON object describing the
shared coupling state after every run command (``none``, the default,
disables it). ``resume C`` asserts once, at the first run after a restart,
that the restored timestep maps to shared coupling cycle *C*; the default
``-1`` disables the check. Every exchange commits, barriers, and fetches at
the current shared coupling cycle; there is no lagged exchange.

Examples
""""""""

The MD side below uses the default unit scale:

.. code-block:: LAMMPS

   fix c all mui mpi://md/interface md_send md_recv 10 &
       exchange both both x relax 0.1 0.02

The DPD peer uses half as many local steps and one grouped scale:

.. code-block:: LAMMPS

   fix c all mui mpi://dpd/interface dpd_send dpd_recv 5 &
       scale 2.0 2.0 8.0 exchange both both x relax 0.1 0.02

Description
"""""""""""

This fix exchanges velocity and per-particle force fields between two LAMMPS
applications through MUI. It is independent of the older mui/meso,
mui/micro, and mui/micro/multi implementations.

Each application maps local quantities into one shared coupling frame:

.. math::

   \mathbf{x}_c = s_L\mathbf{x}_{local} + \mathbf{x}_0, \qquad
   t_c = s_T t_{local} + t_0

.. math::

   \mathbf{v}_c = s_V\mathbf{v}_{local}, \qquad
   \mathbf{F}_c = s_F\mathbf{F}_{local}

The length, time, and mass scales must be positive. Velocity and force scales
are always derived dimensionally:

.. math::

   s_V = s_L/s_T, \qquad s_F = s_M s_L/s_T^2

Keeping one dimensional scale contract avoids contradictory user inputs.
Physical coarse-graining calibration belongs in the mass scale and the
particle model, not an independent conversion override.

Synchronization
"""""""""""""""

The exchange occurs at the end of every N local timesteps. The shared
coupling interval is derived rather than entered separately:

.. math::

   P = N\,\Delta t_{local}\,s_T

Every peer must choose N so this value is identical. The fix verifies that
its current shared time is aligned with the derived interval and sends MUI an
integer coupling-cycle timestamp. This avoids timestamp drift when peers use
different timesteps. Final shared simulation times must also agree.

The URI domains must differ, but their interface paths must match. For
example, mpi://md/interface and mpi://dpd/interface form one endpoint pair.
Field tags use the fixed prefix ``mui_ms``. Both sides must select compatible
components and directional fields. Validity tags prevent an absent field or
an empty sampling neighborhood from being treated as a physical zero. One
more tag, ``mui_ms_stop``, carries the stop request described under
*Collective stop*; it is a separate MUI field, so the velocity and force
samples and their interpolation are unchanged by it.

Spatial modes
"""""""""""""

In atom mode, the fix pushes one sample at every group atom in push-region.
Received values use Shepard-quintic interpolation at each group atom in
receive-region. Coordinates are transformed before MUI sampling.

In mean mode, each application computes an MPI-wide atom average over
push-region and rank zero pushes it at one internal shared point. The peer
fetches at that same point, so users do not configure a mean coordinate. On
receipt, the fix computes the current MPI-wide receive-region mean and adds
one uniform velocity increment to every selected atom. This changes the
receive-region mean without damping deviations from that mean. Mean mode
transfers much less data and is the recommended first implementation for
CPU-GPU coupling. The radius setting only affects atom mode.

In mean mode only rank 0 of each application exchanges MUI messages. At
its first exchange every other rank announces to the peer that it neither
sends nor receives (``announce_send_disable`` and
``announce_recv_disable``; the bundled MUI wires the two crosswise, so both
are needed), receives the peer's first commit, and then leaves the
interface. On every exchange rank 0 fetches the peer's sample and stop
request after the barrier and broadcasts them inside its application (one
``MPI_Bcast`` of eight doubles). Otherwise every rank would commit a
timestamp to every peer rank and receive every peer rank's messages,
although only rank 0 sends or uses data; a one-rank peer would then
receive one message per rank, and MUI's barrier, which rescans all peers
after each message, would cost it time growing with the square of the
other application's rank count. Atom mode keeps every rank in the
exchange, because every rank pushes and fetches samples.

Field application
"""""""""""""""""

In atom mode, selected local velocity components are relaxed independently
toward the converted spatial sample:

.. math::

   v_i^{new} = v_i + \alpha_v(v_c(\mathbf{x}_i)/s_V-v_i)

In mean mode, let :math:`\bar v_R` be the MPI-wide mean of the selected
receive-region atoms and :math:`V_R=v_c/s_V` the converted remote mean. The
fix applies

.. math::

   \Delta v = \alpha_v(V_R-\bar v_R), \qquad
   v_i^{new} = v_i + \Delta v

to every selected receive-region atom. A uniform increment preserves each
:math:`v_i-\bar v_R` and therefore does not quench thermal fluctuations.

For force, the converted sample is applied as a coupling-period velocity
impulse:

.. math::

   \Delta v = \alpha_F (F_c/s_F) (N\Delta t_{local})/m

This impulse avoids a host-side force operation on every GPU timestep. It is
a zero-order coupling approximation and should use a period small enough for
the force dynamics. The force field is per particle; it is not an interface
traction or total force. Equal mapped per-particle forces do not imply equal
accelerations when mapped particle masses differ. Acceleration maps as

.. math::

   a_c = (s_L/s_T^2) a_{local}

Unit conversion alone does not guarantee momentum or energy conservation
across different particle counts. Coarse-graining weights, overlap volume,
relaxation parameters, and the intended force or acceleration matching
criterion must be calibrated for the physical model.

Defaults
""""""""

The default scale is 1 1 1, offsets are zero, exchange is velocity velocity
xyz, mode is mean, radius is 3 shared length units, and both relaxation
factors are 1. N is required.

Compatibility
"""""""""""""

This compact syntax replaces the earlier individual ``every``, ``period``,
``lscale``, ``tscale``, ``mscale``, ``send``, ``receive``, ``components``,
``point``, ``vrelax``, and ``frelax`` arguments. Use the grouped forms shown
above. ``vscale``, ``fscale``, ``prefix``, and ``tolerance`` are intentionally
internal now; the period, dimensional conversions, field tags, and tolerance
are derived or fixed by the style.

Restart, output, and restrictions
"""""""""""""""""""""""""""""""""

No state is written to binary restart files, and none is needed: the
coupling cycle is derived from the restored timestep, the shared time map,
and the cadence, so a relaunched application continues the MUI timeline
where it stopped. The fix is not active during minimization.

Segmented checkpoint/relaunch of two coupled applications works as follows.
Both peers stop on the same exchange step, after that exchange has been
applied, and each writes its own :doc:`write_restart <write_restart>` file.
With ``manifest``, each peer also writes one JSON object after every run
containing the interface URI, local timestep, timestep size, cadence, time
scale and offset, derived coupling period, shared time, the cycle that time
maps to, the last exchanged cycle, the number of exchanges in this process,
rank count, group atom count, and the scale, offset, mode, radius,
relaxation, field, and component settings, followed by the stop state
(``stop_request``, ``stop_peer``, ``stop_agreed``; see *Collective stop*).
A launcher compares the two manifests (same cycle, same period, last
exchanged cycle equal to the stop cycle) before relaunching. Each relaunched peer reads its restart, redefines
the fix with ``resume C`` where *C* is the manifest cycle, and the fix
verifies at its first run that the restored timestep maps to *C* and lies on
the cadence; it then treats cycle *C* as already exchanged, so the first
exchange of the new launch is cycle *C+1* on both sides and no cycle is
replayed, skipped, or fetched from stale data. MUI interfaces are created
fresh in the new processes; because every cycle pushes before it fetches at
the same integer timestamp, no history from before the restart is required.
The same holds for the stop tag: a new fix starts with no request and no
agreed stop, and its first exchange pushes the tag afresh.

Collective stop
"""""""""""""""

The two applications must stop on the same exchange: a peer that stops
alone leaves the other blocked in its next MUI barrier. The fix therefore
negotiates a stop through the coupling itself, so both peers decide from
the same values. This is launcher machinery (the mscouple driver uses it),
not an input-script setting:

.. code-block:: LAMMPS

   fix_modify ID stop C

sets the shared coupling cycle *C* this peer asks to stop at (0 withdraws
the request); it is issued between run commands. On every exchange rank 0
pushes the current request (0 for none) under ``mui_ms_stop`` at one fixed
internal point, and after the barrier rank 0 fetches the other peer's
request for the same cycle and broadcasts it inside its application
(``MPI_Bcast``). A peer whose request is absent reads as 0. The stop at
*S* is *agreed* when both requests equal *S* at one exchange *c* with
*c* <= *S*, that is, when both launchers handed *S* over at a run boundary
at or before cycle *S*-1. Both fixes judge the same pair of values at the
same exchange, so they reach the same verdict. The fix only records the
agreement; the launcher ends its runs exactly at *S* and stops there if
and only if the manifest reports ``stop_agreed`` equal to *S*. Otherwise
both continue, since neither peer's request was matched in time, and the
launcher can ask for a later stop. Once agreed, a stop still ahead cannot
be changed by ``fix_modify``, because the other peer is committed to it.

The manifest records ``stop_request`` (this peer's request), ``stop_peer``
(the other peer's request at the last exchange) and ``stop_agreed`` (the
agreed stop, 0 for none). The cost per exchange is one scalar MUI sample in
rank 0's message, one fetch on rank 0 and, in atom mode, one broadcast of
an 8-byte integer inside each application, counted in the push and fetch
phase timers; in mean mode the request travels in the broadcast of the
peer's sample.

Restart files keep group names and membership but not the dynamic property,
so dynamic groups used by the coupled inputs must be re-declared after
:doc:`read_restart <read_restart>`. Stochastic styles such as Langevin
thermostats and DPD reseed their generators on restart, so a relaunched run
is statistically, not bitwise, continuous.

The fix produces a six-element global vector for profiling. Its entries are
cumulative over the run:

* 1 = number of completed coupling exchanges
* 2 = region preparation and push time
* 3 = MUI commit time
* 4 = MUI barrier time
* 5 = sampler construction, fetch, and field-application time
* 6 = MUI history-cleanup time

Entries 2 through 6 are local wall times in seconds on the rank that reports
the vector. Barrier time exposes load imbalance between peers. In mean
mode it lasts until the rank holds the peer's sample: on ranks other than 0
it is the wait for rank 0's broadcast (after their first exchange they make
no MUI calls, so their commit and cleanup times are zero), and on rank 0 it
includes that broadcast, while rank 0's fetch of the sample counts as fetch
time. In mean mode the push entry also holds the scan of receive-region,
which the push pass makes in the same loop, and the fetch entry the shift
applied to the atoms it found. These timers
do not include atom-array synchronization that LAMMPS performs before the fix
callback; compare their sum with the LAMMPS ``Modify`` timing to bound host
synchronization and other fix overhead.

Windowed monitoring
"""""""""""""""""""

With ``monitor``, the fix additionally accumulates per-exchange timing over
each window of W exchanges, reduces it across the application's own MPI
communicator, and appends one JSON line per window to the monitor file from
rank zero. The cumulative six-element vector is unchanged. Each record
contains the interface URI, window and coupling-cycle range, rank count, and
per-exchange milliseconds for solver time (time between the end of one
coupling callback and the start of the next), MUI work (push, commit, fetch,
and cleanup), barrier wait, and total cycle time, each as the
across-rank maximum and mean (solver also minimum). ``rank_imbalance`` is
the maximum-to-mean solver ratio — the application's internal load balance.
Per-rank group atom counts (total, maximum, minimum) sampled at the window
boundary provide the load signal, and ``monitor_overhead_ms`` reports the
cost of the window reduction itself.

Solver time is measured between coupling callbacks, so it includes ordinary
LAMMPS work (integration, neighboring, communication, other fixes) rather
than pair-force time alone. The first exchange after each run start has no
preceding callback and is excluded from the solver average. A run started
with ``pre no`` does not re-initialize the fix, so its first exchange keeps
the previous run's last callback and the pause between the runs counts as
solver time. Window accumulators are not reset between run commands: a
partial window at the end of a run carries into the next run command of the
same process, whose first record then spans both runs, and a partial window
still open when the process ends is never written. Choose W so each run
contains a whole number of windows, or several complete ones.

After ``monitor_overhead_ms``, each record carries calibration keys for
fitting the cost model. Readers must treat them as optional; the keys
before them are unchanged.

* ``barrier_ms_min``, ``cycle_ms_min``, ``mui_work_ms_min``: the
  across-rank minimum of each rank's per-exchange window mean, the same
  statistic as ``solver_ms_min``, so maximum minus minimum is rank skew,
  not cycle-to-cycle jitter.
* ``recv_ms_max``, ``recv_ms_mean``: receive time inside the MUI barrier,
  per exchange, as the across-rank maximum and mean. For ``mpi://`` URIs
  the fix builds the uniface on the same ``comm_mpi_smart`` endpoint MUI's
  factory creates, behind a forwarding decorator. Before each receive, the
  decorator blocks in its own ``MPI_Probe`` on the endpoint's
  intercommunicator until a message envelope is pending. MUI receives only
  inside ``uniface::barrier``, so barrier
  time minus probe time is receive time: the message transfer
  (``MPI_Recv``), message construction, deserialization and storage of
  timestamps and data from every remote rank, and the barrier's own peer
  checks. MUI's calls, messages, and the exchange schedule are unchanged;
  each received message costs one extra ``MPI_Probe`` on an already
  pending message and three clock reads. Other protocols use MUI's factory
  untimed and omit these keys, ``recv_mpi_ms_max/mean``, and
  ``bytes_sent``.

  The decorator relies on two internals of the bundled ``comm_mpi_smart``:
  its protected intercommunicator ``domain_remote_``, which a
  ``static_assert`` checks at compile time, and its single message stream
  on tag 0. The probe accepts any tag, so a MUI version that changed the
  tag cannot leave it blocked on a message that never matches. The fix
  prints one warning if it ever sees another tag, because the wait/receive
  split then assumes a single message stream.

  The probe returns when the envelope arrives, not when the data has
  been transferred. On a transport where the sender drives a large
  (rendezvous) transfer, such as TCP or a pipelined protocol without an
  asynchronous progress thread, ``MPI_Recv`` can block until the sending
  rank re-enters MPI, and that stall is waiting for the other
  application, not receive work. ``recv_ms`` is then an upper bound on
  receive work and the remainder of ``barrier_ms`` a lower bound on
  waiting. ``recv_mpi_ms_max/mean`` isolate the ``MPI_Recv`` part so this
  can be checked: in atom mode every local rank receives every remote
  rank's messages, so the mean bytes one local rank receives per exchange
  is the other application's ``bytes_sent`` divided by this application's
  rank count; in mean mode rank 0 receives all of it, and the other ranks
  receive only at their first exchange. An ``MPI_Recv`` time well above that volume
  over the link bandwidth indicates a sender-progress stall. Check this on
  the target fabric before treating ``recv_ms`` as active service.
* ``peers_committed``: the largest number of remote ranks one commit
  contacted, over the window's exchanges and the application's ranks. This
  is the value ``uniface::commit`` returns: the number of remote ranks
  taking part in the exchange. That is the other application's rank count
  when it runs in atom mode, so every local rank sends a timestamp to every
  remote rank on every exchange, and 1 (its rank 0) when it runs in mean
  mode, except in the window holding a process's first exchange, whose
  commit precedes the opt-out of the other application's ranks.
* ``bytes_sent``: serialized MUI message bytes (data and timestamp
  messages), counted once per destination rank, per exchange, and summed
  over the application's ranks. Rank 0's data message includes the
  one-point stop sample (``mui_ms_stop``), a constant few dozen bytes.
* ``timer_pair_ms_max/mean``, ``timer_neigh_ms_max/mean``,
  ``timer_comm_ms_max/mean``, ``timer_modify_ms_max/mean``: the change in
  the LAMMPS Timer wall accumulators (Pair, Neigh, Comm, Modify) from one
  exchange to the next, per exchange and averaged over the window, as the
  across-rank maximum and mean. Each sample spans one full cycle; Modify
  includes every fix and exactly one exchange of this fix, the one that
  ended the preceding cycle. The Timer restarts at every run command,
  including chunks run with ``pre no``, and the previous run's last
  exchange is stamped into that run's Modify, so the first exchange of
  each run command (and any exchange whose delta would be negative) only
  takes a new snapshot and counts no sample. A window therefore averages
  one sample fewer than its exchanges for every run command that starts
  inside it. On Kokkos device builds a category records host wall time
  between Timer stamps, so asynchronous kernel time can appear in a later
  category. The keys are omitted when the :doc:`timer <timer>` level is
  below normal, and are ``null`` when the window has no sample, for
  example a one-exchange window at the start of a run.
* ``recv_mpi_ms_max``, ``recv_mpi_ms_mean``: the part of ``recv_ms``
  spent in the endpoint's own receive, essentially ``MPI_Recv`` of the
  pending message and its buffer allocation, per exchange, as the
  across-rank maximum and mean. The rest of ``recv_ms`` is MUI's
  deserialization, storage, and peer checks. For ``mpi://`` URIs only.
* ``solver_by_host``: an object keyed by processor name
  (``MPI_Get_processor_name``) with, for each host, ``ranks``,
  ``solver_ms_mean`` and ``solver_ms_max`` (the mean and maximum over that
  host's ranks of each rank's window solver mean, the statistic behind
  ``solver_ms_mean/max``) and ``atoms`` (its group atoms), and, when the
  LAMMPS timers are on (``timer normal`` or ``full``, the default),
  ``pair_ms_mean``, ``pair_ms_max``, ``comm_ms_mean`` and ``comm_ms_max``
  (the mean and maximum over that host's ranks of each rank's window Pair
  and Comm timer means). It attributes rank imbalance to a node, for
  example a slower or differently loaded node in a multi-node run: the
  ranks synchronize every step, so their solver times agree, while a node
  with slower cores spends more Pair time per atom and one with a slower
  network more Comm time. Written last.

The calibration values are reduced in the same three reductions as the
original fields. ``solver_by_host`` adds one gather of four values per rank
to rank 0 per window, and one gather of the processor names at the first
window.

Both applications must run in one MPI MPMD launch and use LAMMPS binaries
built with the bundled MUI headers. The base fix works with Kokkos styles:
LAMMPS synchronizes the requested atom arrays to the host only on coupling
steps, so a separate mui/kk style is not required.

Mean mode reduces MUI calls and data volume, but it still scans the local
atoms on the host once per exchange. That one pass finds both regions'
atoms, and an atom outside a region's bounding box is passed over without
a region match. The box is used where LAMMPS computes one (an interior
region of fixed shape and position, such as a block) and the region has no
open face. The receive region's atoms are then shifted from that list.
Because only
rank 0 exchanges MUI messages in mean mode, MUI's cost per exchange does
not grow with either application's rank count; inside each application it
adds one broadcast to the two reductions per exchange. Atom mode adds
per-particle MUI pushes and spatial fetches and can be substantially more
expensive. Increase the coupling period only after an accuracy study.
