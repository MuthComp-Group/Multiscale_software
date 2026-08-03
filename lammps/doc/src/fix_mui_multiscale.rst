.. index:: fix mui/multiscale

fix mui/multiscale command
==========================

Syntax
""""""

.. code-block:: LAMMPS

   fix ID group-ID mui/multiscale URI push-region receive-region N &
       keyword values ...

* ID and group-ID follow the standard fix command
* URI is a MUI MPI endpoint such as mpi://md/interface
* push-region and receive-region are region IDs in local box coordinates
* N is the positive number of local timesteps between exchanges

Only six grouped keywords are available:

.. parsed-literal::

   scale L T M
   offset ox oy oz ot
   exchange send-fields receive-fields components
   mode mean|atom
   radius R
   relax velocity force

``scale`` maps local length, time, and mass to the shared frame. ``offset``
sets the three coordinate offsets and the time offset. ``exchange`` selects
the sent fields, received fields, and vector components in one place. Each
field selection is ``none``, ``velocity``, ``force``, or ``both``; components
are ``x``, ``y``, ``z``, or a combination such as ``xyz``. ``radius`` is the
atom-mode Shepard radius in shared length units. The two ``relax`` values are
the velocity and force relaxation factors.

Examples
""""""""

The MD side below uses the default unit scale:

.. code-block:: LAMMPS

   fix c all mui/multiscale mpi://md/interface md_send md_recv 10 &
       exchange both both x relax 0.1 0.02

The DPD peer uses half as many local steps and one grouped scale:

.. code-block:: LAMMPS

   fix c all mui/multiscale mpi://dpd/interface dpd_send dpd_recv 5 &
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
an empty sampling neighborhood from being treated as a physical zero.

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

No state is written to restart files. The fix is not active during
minimization.

The fix produces a six-element global vector for profiling. Its entries are
cumulative over the run:

* 1 = number of completed coupling exchanges
* 2 = region preparation and push time
* 3 = MUI commit time
* 4 = MUI barrier time
* 5 = sampler construction, fetch, and field-application time
* 6 = MUI history-cleanup time

Entries 2 through 6 are local wall times in seconds on the rank that reports
the vector. Barrier time exposes load imbalance between peers. These timers
do not include atom-array synchronization that LAMMPS performs before the fix
callback; compare their sum with the LAMMPS ``Modify`` timing to bound host
synchronization and other fix overhead.

Both applications must run in one MPI MPMD launch and use LAMMPS binaries
built with the bundled MUI headers. The base fix works with Kokkos styles:
LAMMPS synchronizes the requested atom arrays to the host only on coupling
steps, so a separate mui/multiscale/kk style is not required.

Mean mode reduces MUI calls and data volume, but its push and receive paths
still perform host-side :math:`O(N_{local})` region scans. Atom mode adds
per-particle MUI pushes and spatial fetches and can be substantially more
expensive. Increase the coupling period only after an accuracy study.
