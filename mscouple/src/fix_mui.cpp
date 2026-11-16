/* ----------------------------------------------------------------------
   LAMMPS - Large-scale Atomic/Molecular Simulator
   https://www.lammps.org/
------------------------------------------------------------------------- */

#include "fix_mui.h"

#include "atom.h"
#include "atom_masks.h"
#include "comm.h"
#include "domain.h"
#include "error.h"
#include "region.h"
#include "timer.h"
#include "update.h"
#include "utils.h"

#include <mpi.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <limits>
#include <memory>
#include <string>
#include <type_traits>
#include <vector>

using namespace LAMMPS_NS;
using namespace FixConst;

namespace {

constexpr int COMPONENT_X = 1;
constexpr int COMPONENT_Y = 2;
constexpr int COMPONENT_Z = 4;

const char *COMPONENT_NAMES[3] = {"x", "y", "z"};

// LAMMPS Timer categories exported per monitor window, in record order
constexpr Timer::ttype TIMER_KINDS[4] = {Timer::PAIR, Timer::NEIGH, Timer::COMM, Timer::MODIFY};
const char *TIMER_NAMES[4] = {"pair", "neigh", "comm", "modify"};

// per-rank monitor values reduced together at each window boundary
enum MonitorStat {
  STAT_SOLVER,
  STAT_MUI_WORK,
  STAT_BARRIER,
  STAT_CYCLE,
  STAT_ATOMS,
  STAT_RECV,
  STAT_RECV_MPI,
  STAT_PEERS,
  STAT_BYTES,
  STAT_TIMER,
  NSTAT = STAT_TIMER + 4
};

// indices of the Pair and Comm categories in TIMER_KINDS
constexpr int TIMER_PAIR = 0;
constexpr int TIMER_COMM = 2;

// values each rank sends rank zero for solver_by_host, in gather order
enum HostValue { HOST_SOLVER, HOST_ATOMS, HOST_PAIR, HOST_COMM, HOST_VALUES };

constexpr double NO_SAMPLE = std::numeric_limits<double>::infinity();

}    // namespace

/* ----------------------------------------------------------------------
   MUI communicator decorator. comm_factory maps mpi:// URIs to
   comm_mpi_smart; this class builds that same endpoint and forwards every
   call to it unchanged. Before each receive it blocks in its own MPI_Probe
   on the endpoint's intercommunicator, so waiting for the next message
   envelope is spent there; the endpoint's own probe then returns at once,
   and its MPI_Recv, the message construction, and the uniface's
   deserialization that follows are receive work. MUI only receives inside
   uniface::barrier(), so barrier time minus probe time is the receive work
   of that barrier. The endpoint's receive (essentially its MPI_Recv) is also
   timed on its own: on transports where the sender drives a large transfer,
   MPI_Recv can wait for the sender to re-enter MPI after the envelope
   arrived, which is waiting, not work.

   Reliance on comm_mpi_smart internals (the bundled MUI headers), and the
   guard for each:
   * the protected intercommunicator comm_mpi::domain_remote_: named in
     Endpoint and checked by a static_assert, so a MUI that renames or
     retypes it fails to compile rather than misbehave;
   * the message tag: comm_mpi_smart sends and probes with tag 0 on that
     intercommunicator and nothing else uses it. The decorator probes with
     MPI_ANY_TAG, so a MUI that changes the tag cannot leave it blocked in a
     probe no message matches; a message with another tag is counted
     (foreign_tags) and the fix warns once, because the wait/receive split
     then assumes one message stream per intercommunicator;
   * the mapping of mpi:// to comm_mpi_smart: both peers build this endpoint
     directly, so they always speak the same protocol; a peer that used
     MUI's factory with a different mapping would not.
------------------------------------------------------------------------- */

class FixMUI::TimedComm : public mui::communicator {
 public:
  TimedComm(const char *uri, bool quiet) :
      wait_s(0.0), transfer_s(0.0), bytes_sent(0.0), foreign_tags(0),
      endpoint(new Endpoint(uri, quiet))
  {
  }

  int local_rank() const override { return endpoint->local_rank(); }
  int local_size() const override { return endpoint->local_size(); }
  int remote_size() const override { return endpoint->remote_size(); }
  std::string uri_host() const override { return endpoint->uri_host(); }
  std::string uri_path() const override { return endpoint->uri_path(); }
  std::string uri_protocol() const override { return endpoint->uri_protocol(); }

  double wait_s;        // cumulative wall time blocked until a message is pending
  double transfer_s;    // cumulative wall time in the endpoint's receive (MPI_Recv)
  double bytes_sent;    // cumulative serialized bytes, counted once per destination
  long foreign_tags;    // received envelopes whose tag was not comm_mpi_smart's 0

 protected:
  void send_impl_(mui::message msg, const std::vector<bool> &is_sending) override
  {
    const double bytes = static_cast<double>(msg.size() + mui::streamed_size(msg.id()));
    bytes_sent += bytes * std::count(is_sending.begin(), is_sending.end(), true);
    endpoint->send(std::move(msg), is_sending);
  }

  mui::message recv_impl_() override
  {
    const double start = MPI_Wtime();
    MPI_Status status;
    MPI_Probe(MPI_ANY_SOURCE, MPI_ANY_TAG, endpoint->remote(), &status);
    if (status.MPI_TAG != 0) foreign_tags++;
    const double pending = MPI_Wtime();
    wait_s += pending - start;
    mui::message msg = endpoint->recv();
    transfer_s += MPI_Wtime() - pending;
    return msg;
  }

 private:
  // the stock MPI endpoint with its protected intercommunicator exposed
  class Endpoint : public mui::comm_mpi_smart {
   public:
    Endpoint(const char *uri, bool quiet) : mui::comm_mpi_smart(uri, quiet) {}
    MPI_Comm remote() const { return domain_remote_; }
    static_assert(std::is_same<decltype(domain_remote_), MPI_Comm>::value,
                  "TimedComm probes comm_mpi_smart's intercommunicator domain_remote_; "
                  "update it for this MUI version");
  };

  std::unique_ptr<Endpoint> endpoint;
};

/* ---------------------------------------------------------------------- */

FixMUI::FixMUI(LAMMPS *lmp, int narg, char **arg) :
    Fix(lmp, narg, arg),
    interface(nullptr),
    timed_comm(nullptr),
    push_region(nullptr),
    receive_region(nullptr),
    send_fields(FIELD_VELOCITY),
    receive_fields(FIELD_VELOCITY),
    component_mask(COMPONENT_X | COMPONENT_Y | COMPONENT_Z),
    exchange_mode(MODE_MEAN),
    sample_radius(3.0),
    coupling_period(0.0),
    length_scale(1.0),
    time_scale(1.0),
    mass_scale(1.0),
    velocity_scale(1.0),
    force_scale(1.0),
    time_offset(0.0),
    time_tolerance(1.0e-8),
    velocity_relaxation(1.0),
    force_relaxation(1.0),
    local_coupling_interval(0.0),
    coordinate_offset({0.0, 0.0, 0.0}),
    mean_point({0.0, 0.0, 0.0}),
    timings({0.0, 0.0, 0.0, 0.0, 0.0, 0.0}),
    last_cycle(std::numeric_limits<long long>::min()),
    talks_to_peer(true),
    opt_out_pending(false),
    receive_sums({0.0, 0.0, 0.0, 0.0}),
    monitor_enabled(false),
    monitor_file(nullptr),
    monitor_window(100),
    window_index(0),
    window_first_cycle(0),
    window_last_cycle(0),
    window_cycles(0),
    window_solver_samples(0),
    window_solver_s(0.0),
    window_mui_work_s(0.0),
    window_barrier_s(0.0),
    window_callback_s(0.0),
    departure_wtime(0.0),
    have_departure(false),
    window_recv_s(0.0),
    window_recv_mpi_s(0.0),
    window_peers_max(0),
    window_bytes(0.0),
    window_timer_samples(0),
    window_timer_s({0.0, 0.0, 0.0, 0.0}),
    timer_last({0.0, 0.0, 0.0, 0.0}),
    timer_last_firststep(0),
    have_timer_snapshot(false),
    host_map_ready(false),
    manifest_enabled(false),
    resume_cycle(-1),
    resume_check_pending(false),
    stop_request(0),
    stop_peer(0),
    stop_agreed(0),
    foreign_tag_warned(false)
{
  if (narg < 7) error->all(FLERR, "Illegal fix mui command");

  push_region = domain->get_region_by_id(arg[4]);
  receive_region = domain->get_region_by_id(arg[5]);
  if (!push_region)
    error->all(FLERR, "Push region {} for fix mui does not exist", arg[4]);
  if (!receive_region)
    error->all(FLERR, "Receive region {} for fix mui does not exist", arg[5]);

  nevery = utils::inumeric(FLERR, arg[6], false, lmp);
  if (nevery <= 0) error->all(FLERR, "Fix mui cadence must be positive");

  int iarg = 7;
  while (iarg < narg) {
    if (strcmp(arg[iarg], "scale") == 0) {
      if (iarg + 4 > narg) error->all(FLERR, "Missing fix mui scale values");
      length_scale = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      time_scale = utils::numeric(FLERR, arg[iarg + 2], false, lmp);
      mass_scale = utils::numeric(FLERR, arg[iarg + 3], false, lmp);
      iarg += 4;
    } else if (strcmp(arg[iarg], "offset") == 0) {
      if (iarg + 5 > narg) error->all(FLERR, "Missing fix mui offset values");
      for (int dim = 0; dim < 3; dim++)
        coordinate_offset[dim] = utils::numeric(FLERR, arg[iarg + 1 + dim], false, lmp);
      time_offset = utils::numeric(FLERR, arg[iarg + 4], false, lmp);
      iarg += 5;
    } else if (strcmp(arg[iarg], "exchange") == 0) {
      if (iarg + 4 > narg) error->all(FLERR, "Missing fix mui exchange values");
      send_fields = parse_fields(arg[iarg + 1]);
      receive_fields = parse_fields(arg[iarg + 2]);
      component_mask = parse_components(arg[iarg + 3]);
      iarg += 4;
    } else if (strcmp(arg[iarg], "mode") == 0) {
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui mode value");
      if (strcmp(arg[iarg + 1], "atom") == 0)
        exchange_mode = MODE_ATOM;
      else if (strcmp(arg[iarg + 1], "mean") == 0)
        exchange_mode = MODE_MEAN;
      else
        error->all(FLERR, "Unknown fix mui mode {}", arg[iarg + 1]);
      iarg += 2;
    } else if (strcmp(arg[iarg], "radius") == 0) {
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui radius value");
      sample_radius = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      iarg += 2;
    } else if (strcmp(arg[iarg], "relax") == 0) {
      if (iarg + 3 > narg) error->all(FLERR, "Missing fix mui relax values");
      velocity_relaxation = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      force_relaxation = utils::numeric(FLERR, arg[iarg + 2], false, lmp);
      iarg += 3;
    } else if (strcmp(arg[iarg], "monitor") == 0) {
      // "monitor none" keeps monitoring off so input scripts can pass the
      // file name through a variable without duplicating the fix command.
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui monitor file");
      monitor_filename = arg[iarg + 1];
      monitor_enabled = monitor_filename != "none";
      iarg += 2;
    } else if (strcmp(arg[iarg], "window") == 0) {
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui window value");
      monitor_window = utils::inumeric(FLERR, arg[iarg + 1], false, lmp);
      if (monitor_window <= 0)
        error->all(FLERR, "Fix mui window must be positive");
      iarg += 2;
    } else if (strcmp(arg[iarg], "manifest") == 0) {
      // "manifest none" keeps it off, like monitor, so inputs can pass a variable.
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui manifest file");
      manifest_filename = arg[iarg + 1];
      manifest_enabled = manifest_filename != "none";
      iarg += 2;
    } else if (strcmp(arg[iarg], "resume") == 0) {
      // "resume -1" (the default) disables the check.
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui resume cycle");
      resume_cycle = static_cast<long long>(utils::bnumeric(FLERR, arg[iarg + 1], false, lmp));
      resume_check_pending = resume_cycle >= 0;
      iarg += 2;
    } else {
      error->all(FLERR, "Unknown fix mui keyword {}", arg[iarg]);
    }
  }

  if (length_scale <= 0.0 || time_scale <= 0.0 || mass_scale <= 0.0)
    error->all(FLERR, "Fix mui scale values must be positive");
  if (sample_radius <= 0.0)
    error->all(FLERR, "Fix mui radius must be positive");
  if (velocity_relaxation < 0.0 || velocity_relaxation > 1.0 || force_relaxation < 0.0 ||
      force_relaxation > 1.0)
    error->all(FLERR, "Fix mui relaxation values must be between 0 and 1");
  if (send_fields == FIELD_NONE && receive_fields == FIELD_NONE)
    error->all(FLERR, "Fix mui must send or receive at least one field");

  velocity_scale = length_scale / time_scale;
  force_scale = mass_scale * length_scale / (time_scale * time_scale);

  // In mean mode rank 0 alone exchanges with the peer (see finish_opt_out).
  talks_to_peer = exchange_mode == MODE_ATOM || comm->me == 0;
  opt_out_pending = !talks_to_peer;

  const std::string field_prefix = "mui_ms";
  for (int dim = 0; dim < 3; dim++) {
    velocity_tags[dim] = field_prefix + "_velocity_" + COMPONENT_NAMES[dim];
    force_tags[dim] = field_prefix + "_force_" + COMPONENT_NAMES[dim];
  }
  velocity_validity_tag = field_prefix + "_velocity_valid";
  force_validity_tag = field_prefix + "_force_valid";
  stop_tag = field_prefix + "_stop";

  interface_name = arg[3];
  // An mpi:// URI gets the same comm_mpi_smart endpoint MUI's factory would
  // create, behind the timing decorator; the uniface takes ownership. Any
  // other protocol goes through the factory untimed, and MUI reports it.
  if (mui::uri(arg[3]).protocol() == "mpi") {
    timed_comm = new TimedComm(arg[3], MUIConfig::QUIET);
    interface = new mui::uniface<MUIConfig>(timed_comm);
  } else {
    interface = new mui::uniface<MUIConfig>(arg[3]);
  }

  if (monitor_enabled && comm->me == 0) {
    monitor_file = std::fopen(monitor_filename.c_str(), "w");
    if (!monitor_file)
      error->one(FLERR, "Cannot open fix mui monitor file {}", monitor_filename);
  }

  vector_flag = 1;
  size_vector = timings.size();
  global_freq = 1;
  extvector = 0;

  datamask_read = X_MASK | MASK_MASK;
  if (((send_fields | receive_fields) & FIELD_VELOCITY) ||
      (receive_fields & FIELD_FORCE)) datamask_read |= V_MASK;
  if (send_fields & FIELD_FORCE) datamask_read |= F_MASK;
  if (receive_fields & FIELD_FORCE) datamask_read |= TYPE_MASK | RMASS_MASK;
  datamask_modify = receive_fields == FIELD_NONE ? EMPTY_MASK : V_MASK;
}

/* ---------------------------------------------------------------------- */

FixMUI::~FixMUI()
{
  if (monitor_file) std::fclose(monitor_file);
  delete interface;
}

/* ---------------------------------------------------------------------- */

int FixMUI::setmask()
{
  return END_OF_STEP;
}

/* ---------------------------------------------------------------------- */

void FixMUI::init()
{
  local_coupling_interval = nevery * update->dt;
  coupling_period = local_coupling_interval * time_scale;
  const long long cycle = coupling_cycle();
  if (resume_check_pending) {
    // A relaunched segment must start exactly where the previous one stopped:
    // on an exchange step whose shared time maps to the manifest's cycle.
    // The next exchange is then cycle+1 on both peers, with nothing replayed
    // or skipped. Marking the cycle as done guards against a double exchange.
    if (cycle != resume_cycle)
      error->all(FLERR,
                 "Fix mui resumed at shared cycle {} but the manifest expects {}",
                 cycle, resume_cycle);
    if (update->ntimestep % nevery != 0)
      error->all(FLERR, "Fix mui resume timestep {} is not a multiple of cadence {}",
                 update->ntimestep, nevery);
    last_cycle = resume_cycle;
    resume_check_pending = false;
  }
  // The pause between run commands is setup, not solver time.
  have_departure = false;
}

/* ----------------------------------------------------------------------
   after every run, record the shared coupling state for the launcher
------------------------------------------------------------------------- */

void FixMUI::post_run()
{
  if (manifest_enabled) write_manifest();
}

/* ----------------------------------------------------------------------
   fix_modify ID stop C: the coupling cycle this peer asks to stop at (0
   withdraws the request). For a launcher such as the mscouple driver,
   issued between runs; the fix only negotiates the stop, it never ends a
   run itself. An agreed stop still ahead cannot be changed, because the
   peer has agreed to it as well.
------------------------------------------------------------------------- */

int FixMUI::modify_param(int narg, char **arg)
{
  if (strcmp(arg[0], "stop") != 0) return 0;
  if (narg < 2) utils::missing_cmd_args(FLERR, "fix_modify stop", error);
  const long long request = static_cast<long long>(utils::bnumeric(FLERR, arg[1], false, lmp));
  if (request < 0) error->all(FLERR, "Fix mui stop cycle must not be negative");
  if (stop_agreed > 0 && last_cycle < stop_agreed && request != stop_agreed)
    error->all(FLERR,
               "Fix mui stop at cycle {} is agreed with the peer and cannot become {}",
               stop_agreed, request);
  stop_request = request;
  return 2;
}

/* ----------------------------------------------------------------------
   one JSON object describing where this peer stopped; overwritten per run
------------------------------------------------------------------------- */

void FixMUI::write_manifest()
{
  const long long cycle = coupling_cycle();
  const double shared_time = update->ntimestep * update->dt * time_scale + time_offset;

  int local_atoms = 0;
  const int *mask = atom->mask;
  for (int i = 0; i < atom->nlocal; i++)
    if (mask[i] & groupbit) local_atoms++;
  int group_atoms = 0;
  MPI_Reduce(&local_atoms, &group_atoms, 1, MPI_INT, MPI_SUM, 0, world);

  // Every rank exchanges on every cycle, so the counts agree; the maximum
  // simply avoids trusting rank zero alone.
  double exchanges = 0.0;
  MPI_Reduce(&timings[0], &exchanges, 1, MPI_DOUBLE, MPI_MAX, 0, world);

  if (comm->me != 0) return;
  std::FILE *fp = std::fopen(manifest_filename.c_str(), "w");
  if (!fp) error->one(FLERR, "Cannot open fix mui manifest file {}", manifest_filename);

  const long long last_exchange =
      last_cycle == std::numeric_limits<long long>::min() ? -1 : last_cycle;
  std::fprintf(fp,
               "{\"interface\":\"%s\",\"timestep\":%lld,\"dt\":%.17g,\"nevery\":%d,"
               "\"time_scale\":%.17g,\"time_offset\":%.17g,\"coupling_period\":%.17g,"
               "\"shared_time\":%.17g,\"cycle\":%lld,\"last_exchange_cycle\":%lld,"
               "\"exchanges\":%.0f,\"ranks\":%d,\"group_atoms\":%d,"
               "\"length_scale\":%.17g,\"mass_scale\":%.17g,"
               "\"offset\":[%.17g,%.17g,%.17g],\"mode\":\"%s\",\"radius\":%.17g,"
               "\"relax\":[%.17g,%.17g],\"send\":\"%s\",\"receive\":\"%s\","
               "\"components\":\"%s\",\"stop_request\":%lld,\"stop_peer\":%lld,"
               "\"stop_agreed\":%lld}\n",
               interface_name.c_str(), static_cast<long long>(update->ntimestep), update->dt,
               nevery, time_scale, time_offset, coupling_period, shared_time, cycle,
               last_exchange, exchanges, comm->nprocs, group_atoms, length_scale, mass_scale,
               coordinate_offset[0], coordinate_offset[1], coordinate_offset[2],
               exchange_mode == MODE_ATOM ? "atom" : "mean", sample_radius,
               velocity_relaxation, force_relaxation, field_name(send_fields),
               field_name(receive_fields), component_names().c_str(), stop_request, stop_peer,
               stop_agreed);
  std::fclose(fp);
}

/* ---------------------------------------------------------------------- */

void FixMUI::end_of_step()
{
  const long long cycle = coupling_cycle();
  if (cycle == last_cycle) return;

  const double arrival = MPI_Wtime();
  double phase_start = arrival;
  push_region->prematch();
  receive_region->prematch();

  if (exchange_mode == MODE_ATOM)
    push_atom_fields();
  else
    push_mean_fields();
  push_stop_request();
  double now = MPI_Wtime();
  const double push_s = now - phase_start;
  timings[1] += push_s;

  const MUIReal interface_time = static_cast<MUIReal>(cycle);
  const double bytes_before = timed_comm ? timed_comm->bytes_sent : 0.0;
  phase_start = now;
  const int peers = talks_to_peer ? interface->commit(interface_time) : 0;
  now = MPI_Wtime();
  const double commit_s = now - phase_start;
  timings[2] += commit_s;
  const double bytes = timed_comm ? timed_comm->bytes_sent - bytes_before : 0.0;

  // The barrier phase lasts until this rank holds the peer's values for this
  // cycle. In mean mode that includes rank 0's broadcast of the peer's
  // sample, which the other ranks wait for instead of a MUI barrier; rank
  // 0's fetch before the broadcast is work and is moved to the fetch phase.
  const double wait_before = timed_comm ? timed_comm->wait_s : 0.0;
  const double transfer_before = timed_comm ? timed_comm->transfer_s : 0.0;
  phase_start = now;
  if (talks_to_peer)
    interface->barrier(interface_time);
  else if (opt_out_pending)
    finish_opt_out(interface_time);
  now = MPI_Wtime();
  const double mui_barrier_s = now - phase_start;
  PeerSample sample;
  double sample_fetch_s = 0.0;
  if (exchange_mode == MODE_MEAN) {
    if (comm->me == 0) {
      sample = fetch_peer_sample(interface_time);
      sample_fetch_s = MPI_Wtime() - now;
    }
    broadcast_peer_sample(sample);
    now = MPI_Wtime();
  }
  const double barrier_s = now - phase_start - sample_fetch_s;
  timings[3] += barrier_s;
  const double recv_s =
      timed_comm ? std::max(0.0, mui_barrier_s - (timed_comm->wait_s - wait_before)) : 0.0;
  const double recv_mpi_s = timed_comm ? timed_comm->transfer_s - transfer_before : 0.0;
  if (timed_comm && timed_comm->foreign_tags > 0 && !foreign_tag_warned) {
    foreign_tag_warned = true;
    if (comm->me == 0)
      error->warning(FLERR, "Fix mui received a MUI message with a tag other than 0; "
                            "recv_ms assumes comm_mpi_smart's single tag-0 stream");
  }

  phase_start = now;
  if (exchange_mode == MODE_ATOM) {
    SpatialSampler spatial(static_cast<MUIReal>(sample_radius));
    TemporalSampler temporal(0.0);
    fetch_atom_fields(interface_time, spatial, temporal);
    fetch_stop_request(cycle, interface_time, spatial, temporal);
  } else {
    apply_mean_sample(sample);
    note_stop_request(cycle, sample.stop);
  }
  now = MPI_Wtime();
  const double fetch_s = now - phase_start + sample_fetch_s;
  timings[4] += fetch_s;

  phase_start = now;
  if (talks_to_peer && cycle > 2) interface->forget(static_cast<MUIReal>(cycle - 2));
  now = MPI_Wtime();
  timings[5] += now - phase_start;
  timings[0] += 1.0;
  last_cycle = cycle;

  if (monitor_enabled)
    monitor_cycle(cycle, arrival, push_s + commit_s + fetch_s + (now - phase_start),
                  barrier_s, recv_s, recv_mpi_s, peers, bytes, now);
}

/* ----------------------------------------------------------------------
   accumulate one exchange into the reporting window
------------------------------------------------------------------------- */

void FixMUI::monitor_cycle(long long cycle, double arrival, double mui_work_s,
                           double barrier_s, double recv_s, double recv_mpi_s,
                           int peers, double bytes, double departure)
{
  if (window_cycles == 0) window_first_cycle = cycle;
  window_last_cycle = cycle;
  window_cycles++;
  if (have_departure) {
    window_solver_s += arrival - departure_wtime;
    window_solver_samples++;
  }
  window_mui_work_s += mui_work_s;
  window_barrier_s += barrier_s;
  window_callback_s += departure - arrival;
  window_recv_s += recv_s;
  window_recv_mpi_s += recv_mpi_s;
  window_peers_max = std::max(window_peers_max, peers);
  window_bytes += bytes;
  sample_timers();
  departure_wtime = departure;
  have_departure = true;
  if (window_cycles >= monitor_window) flush_monitor_window();
}

/* ----------------------------------------------------------------------
   accumulate LAMMPS Timer category deltas since the previous exchange.
   The Timer restarts at every run command, including chunks run with
   "pre no", and the previous run's last exchange was stamped into the
   Modify category of that run. A snapshot from an earlier run, or any
   negative delta, is therefore replaced without counting a sample, so
   every counted sample spans one full cycle and one callback of this fix.
------------------------------------------------------------------------- */

void FixMUI::sample_timers()
{
  const bigint firststep = update->firststep;
  std::array<double, 4> now;
  bool counted = have_timer_snapshot && firststep == timer_last_firststep;
  for (int k = 0; k < 4; k++) {
    now[k] = timer->get_wall(TIMER_KINDS[k]);
    if (now[k] < timer_last[k]) counted = false;
  }
  if (counted) {
    for (int k = 0; k < 4; k++) window_timer_s[k] += now[k] - timer_last[k];
    window_timer_samples++;
  }
  timer_last = now;
  timer_last_firststep = firststep;
  have_timer_snapshot = true;
}

/* ----------------------------------------------------------------------
   reduce the window across the peer communicator and write one record
------------------------------------------------------------------------- */

void FixMUI::flush_monitor_window()
{
  const double reduce_start = MPI_Wtime();

  int local_atoms = 0;
  const int *mask = atom->mask;
  for (int i = 0; i < atom->nlocal; i++)
    if (mask[i] & groupbit) local_atoms++;

  // Per-exchange milliseconds, local to this rank. The first exchange after
  // a run start has no preceding departure, so solver time has its own
  // sample count.
  const double solver_ms =
      window_solver_samples ? 1000.0 * window_solver_s / window_solver_samples : 0.0;
  double local[NSTAT];
  local[STAT_SOLVER] = solver_ms;
  local[STAT_MUI_WORK] = 1000.0 * window_mui_work_s / window_cycles;
  local[STAT_BARRIER] = 1000.0 * window_barrier_s / window_cycles;
  local[STAT_CYCLE] = solver_ms + 1000.0 * window_callback_s / window_cycles;
  local[STAT_ATOMS] = static_cast<double>(local_atoms);
  // Calibration values: receive work, its MPI_Recv part and committed bytes
  // per exchange, and the largest commit fan-out.
  local[STAT_RECV] = 1000.0 * window_recv_s / window_cycles;
  local[STAT_RECV_MPI] = 1000.0 * window_recv_mpi_s / window_cycles;
  local[STAT_PEERS] = static_cast<double>(window_peers_max);
  local[STAT_BYTES] = window_bytes / window_cycles;
  for (int k = 0; k < 4; k++)
    local[STAT_TIMER + k] =
        window_timer_samples ? 1000.0 * window_timer_s[k] / window_timer_samples : 0.0;
  double vmax[NSTAT], vmin[NSTAT], vsum[NSTAT];
  MPI_Reduce(local, vmax, NSTAT, MPI_DOUBLE, MPI_MAX, 0, world);
  MPI_Reduce(local, vmin, NSTAT, MPI_DOUBLE, MPI_MIN, 0, world);
  MPI_Reduce(local, vsum, NSTAT, MPI_DOUBLE, MPI_SUM, 0, world);

  // Per-host solver time: every rank's solver mean, group atom count and
  // Pair and Comm timer means go to rank zero, which groups them by
  // processor name (solver_by_host). The ranks synchronize every step, so
  // their solver times agree; a slower node shows in its ranks' Pair time
  // per atom or in their Comm time.
  if (!host_map_ready) build_host_map();
  const bool rank_timers = timer->has_normal() && window_timer_samples > 0;
  double mine[HOST_VALUES];
  mine[HOST_SOLVER] = solver_ms;
  mine[HOST_ATOMS] = static_cast<double>(local_atoms);
  mine[HOST_PAIR] = rank_timers ? local[STAT_TIMER + TIMER_PAIR] : NO_SAMPLE;
  mine[HOST_COMM] = rank_timers ? local[STAT_TIMER + TIMER_COMM] : NO_SAMPLE;
  std::vector<double> per_rank(comm->me == 0 ? HOST_VALUES * static_cast<size_t>(comm->nprocs)
                                             : 0);
  MPI_Gather(mine, HOST_VALUES, MPI_DOUBLE, per_rank.data(), HOST_VALUES, MPI_DOUBLE, 0, world);

  if (monitor_file) {
    const int nprocs = comm->nprocs;
    const double solver_mean = vsum[STAT_SOLVER] / nprocs;
    const double imbalance = solver_mean > 0.0 ? vmax[STAT_SOLVER] / solver_mean : 1.0;
    const double overhead_ms = 1000.0 * (MPI_Wtime() - reduce_start);
    std::fprintf(
        monitor_file,
        "{\"interface\":\"%s\",\"window\":%lld,"
        "\"cycle_start\":%lld,\"cycle_end\":%lld,\"cycles\":%d,\"ranks\":%d,"
        "\"solver_ms_max\":%.6g,\"solver_ms_mean\":%.6g,\"solver_ms_min\":%.6g,"
        "\"mui_work_ms_max\":%.6g,\"mui_work_ms_mean\":%.6g,"
        "\"barrier_ms_max\":%.6g,\"barrier_ms_mean\":%.6g,"
        "\"cycle_ms_max\":%.6g,\"cycle_ms_mean\":%.6g,"
        "\"rank_imbalance\":%.6g,"
        "\"atoms_total\":%.0f,\"atoms_rank_max\":%.0f,\"atoms_rank_min\":%.0f,"
        "\"monitor_overhead_ms\":%.6g",
        interface_name.c_str(), window_index, window_first_cycle, window_last_cycle,
        window_cycles, nprocs, vmax[STAT_SOLVER], solver_mean, vmin[STAT_SOLVER],
        vmax[STAT_MUI_WORK], vsum[STAT_MUI_WORK] / nprocs, vmax[STAT_BARRIER],
        vsum[STAT_BARRIER] / nprocs, vmax[STAT_CYCLE], vsum[STAT_CYCLE] / nprocs, imbalance,
        vsum[STAT_ATOMS], vmax[STAT_ATOMS], vmin[STAT_ATOMS], overhead_ms);

    // Calibration keys follow the original ones, so older readers are unaffected.
    // The minima are over ranks of each rank's window mean, as for solver.
    auto write_value = [this](const char *key, double value) {
      if (std::isfinite(value))
        std::fprintf(monitor_file, ",\"%s\":%.6g", key, value);
      else
        std::fprintf(monitor_file, ",\"%s\":null", key);
    };
    write_value("barrier_ms_min", vmin[STAT_BARRIER]);
    write_value("cycle_ms_min", vmin[STAT_CYCLE]);
    write_value("mui_work_ms_min", vmin[STAT_MUI_WORK]);
    if (timed_comm) {
      write_value("recv_ms_max", vmax[STAT_RECV]);
      write_value("recv_ms_mean", vsum[STAT_RECV] / nprocs);
    }
    std::fprintf(monitor_file, ",\"peers_committed\":%.0f", vmax[STAT_PEERS]);
    if (timed_comm) write_value("bytes_sent", vsum[STAT_BYTES]);
    // Every rank exchanges on every cycle, so rank zero's sample count is global.
    if (timer->has_normal()) {
      const bool have_timers = window_timer_samples > 0;
      for (int k = 0; k < 4; k++) {
        const std::string key = std::string("timer_") + TIMER_NAMES[k];
        write_value((key + "_ms_max").c_str(), have_timers ? vmax[STAT_TIMER + k] : NO_SAMPLE);
        write_value((key + "_ms_mean").c_str(),
                    have_timers ? vsum[STAT_TIMER + k] / nprocs : NO_SAMPLE);
      }
    }
    if (timed_comm) {
      write_value("recv_mpi_ms_max", vmax[STAT_RECV_MPI]);
      write_value("recv_mpi_ms_mean", vsum[STAT_RECV_MPI] / nprocs);
    }
    write_hosts(per_rank);
    std::fputs("}\n", monitor_file);
    std::fflush(monitor_file);
  }

  window_index++;
  reset_monitor_window();
}

/* ----------------------------------------------------------------------
   rank 0 learns every rank's processor name, in first-seen host order;
   collective over the peer communicator, called at the first window
------------------------------------------------------------------------- */

void FixMUI::build_host_map()
{
  char name[MPI_MAX_PROCESSOR_NAME];
  std::memset(name, 0, sizeof(name));
  int len = 0;
  MPI_Get_processor_name(name, &len);
  name[std::min(std::max(len, 0), MPI_MAX_PROCESSOR_NAME - 1)] = '\0';

  const int me = comm->me;
  const int nprocs = comm->nprocs;
  std::vector<char> names(me == 0 ? static_cast<size_t>(nprocs) * MPI_MAX_PROCESSOR_NAME : 0);
  MPI_Gather(name, MPI_MAX_PROCESSOR_NAME, MPI_CHAR, names.data(), MPI_MAX_PROCESSOR_NAME,
             MPI_CHAR, 0, world);
  if (me == 0) {
    host_of_rank.assign(nprocs, 0);
    for (int r = 0; r < nprocs; r++) {
      const char *entry = names.data() + static_cast<size_t>(r) * MPI_MAX_PROCESSOR_NAME;
      size_t n = 0;
      while (n < MPI_MAX_PROCESSOR_NAME && entry[n]) n++;
      const std::string host(entry, n);
      auto it = std::find(host_names.begin(), host_names.end(), host);
      if (it == host_names.end()) it = host_names.insert(host_names.end(), host);
      host_of_rank[r] = static_cast<int>(it - host_names.begin());
    }
  }
  host_map_ready = true;
}

/* ----------------------------------------------------------------------
   rank 0 writes solver_by_host from the gathered per-rank values: per host
   its ranks, the mean and maximum over those ranks of each rank's window
   solver mean, its group atoms, and the mean and maximum of its ranks'
   Pair and Comm timer means when every rank has them
------------------------------------------------------------------------- */

void FixMUI::write_hosts(const std::vector<double> &per_rank)
{
  const size_t nhosts = host_names.size();
  const double lowest = -std::numeric_limits<double>::infinity();
  std::vector<int> ranks(nhosts, 0);
  std::vector<double> sum(nhosts, 0.0), atoms(nhosts, 0.0), most(nhosts, lowest);
  std::vector<double> pair_sum(nhosts, 0.0), pair_most(nhosts, lowest);
  std::vector<double> comm_sum(nhosts, 0.0), comm_most(nhosts, lowest);
  for (int r = 0; r < comm->nprocs; r++) {
    const int h = host_of_rank[r];
    const double *value = per_rank.data() + static_cast<size_t>(HOST_VALUES) * r;
    ranks[h]++;
    sum[h] += value[HOST_SOLVER];
    most[h] = std::max(most[h], value[HOST_SOLVER]);
    atoms[h] += value[HOST_ATOMS];
    // a rank without timer samples sends NO_SAMPLE, which keeps the host's sums non-finite
    pair_sum[h] += value[HOST_PAIR];
    pair_most[h] = std::max(pair_most[h], value[HOST_PAIR]);
    comm_sum[h] += value[HOST_COMM];
    comm_most[h] = std::max(comm_most[h], value[HOST_COMM]);
  }
  std::fputs(",\"solver_by_host\":{", monitor_file);
  for (size_t h = 0; h < nhosts; h++) {
    if (h) std::fputc(',', monitor_file);
    std::fputc('"', monitor_file);
    for (const char c : host_names[h]) {
      if (c == '"' || c == '\\') std::fputc('\\', monitor_file);
      if (static_cast<unsigned char>(c) >= 0x20) std::fputc(c, monitor_file);
    }
    std::fprintf(monitor_file,
                 "\":{\"ranks\":%d,\"solver_ms_mean\":%.6g,\"solver_ms_max\":%.6g,"
                 "\"atoms\":%.0f",
                 ranks[h], sum[h] / ranks[h], most[h], atoms[h]);
    if (std::isfinite(pair_sum[h]) && std::isfinite(comm_sum[h]))
      std::fprintf(monitor_file,
                   ",\"pair_ms_mean\":%.6g,\"pair_ms_max\":%.6g,"
                   "\"comm_ms_mean\":%.6g,\"comm_ms_max\":%.6g",
                   pair_sum[h] / ranks[h], pair_most[h], comm_sum[h] / ranks[h], comm_most[h]);
    std::fputc('}', monitor_file);
  }
  std::fputc('}', monitor_file);
}

/* ----------------------------------------------------------------------
   clear the per-window accumulators; the Timer snapshot spans windows
------------------------------------------------------------------------- */

void FixMUI::reset_monitor_window()
{
  window_cycles = 0;
  window_solver_samples = 0;
  window_solver_s = 0.0;
  window_mui_work_s = 0.0;
  window_barrier_s = 0.0;
  window_callback_s = 0.0;
  window_recv_s = 0.0;
  window_recv_mpi_s = 0.0;
  window_peers_max = 0;
  window_bytes = 0.0;
  window_timer_samples = 0;
  window_timer_s.fill(0.0);
}

/* ----------------------------------------------------------------------
   return cumulative exchange count and local phase times
------------------------------------------------------------------------- */

double FixMUI::compute_vector(int n)
{
  return timings[n];
}

/* ---------------------------------------------------------------------- */

int FixMUI::parse_fields(const char *value) const
{
  if (strcmp(value, "none") == 0) return FIELD_NONE;
  if (strcmp(value, "velocity") == 0) return FIELD_VELOCITY;
  if (strcmp(value, "force") == 0) return FIELD_FORCE;
  if (strcmp(value, "both") == 0) return FIELD_VELOCITY | FIELD_FORCE;
  error->all(FLERR, "Unknown fix mui field selection {}", value);
  return FIELD_NONE;
}

/* ---------------------------------------------------------------------- */

const char *FixMUI::field_name(int fields) const
{
  if (fields == FIELD_NONE) return "none";
  if (fields == FIELD_VELOCITY) return "velocity";
  if (fields == FIELD_FORCE) return "force";
  return "both";
}

/* ---------------------------------------------------------------------- */

std::string FixMUI::component_names() const
{
  std::string result;
  for (int dim = 0; dim < 3; dim++)
    if (component_mask & (1 << dim)) result += COMPONENT_NAMES[dim];
  return result;
}

/* ---------------------------------------------------------------------- */

int FixMUI::parse_components(const char *value) const
{
  int result = 0;
  for (const char *letter = value; *letter; letter++) {
    if (*letter == 'x')
      result |= COMPONENT_X;
    else if (*letter == 'y')
      result |= COMPONENT_Y;
    else if (*letter == 'z')
      result |= COMPONENT_Z;
    else
      error->all(FLERR, "Unknown fix mui component {}", *letter);
  }
  if (result == 0) error->all(FLERR, "Fix mui components cannot be empty");
  return result;
}

/* ---------------------------------------------------------------------- */

long long FixMUI::coupling_cycle() const
{
  const double shared_time = update->ntimestep * update->dt * time_scale + time_offset;
  const double raw_cycle = shared_time / coupling_period;
  const long long cycle = std::llround(raw_cycle);
  if (std::abs(raw_cycle - cycle) > time_tolerance)
    error->all(FLERR,
               "Fix mui shared time {} is not aligned with interval {}",
               shared_time, coupling_period);
  return cycle;
}

/* ---------------------------------------------------------------------- */

void FixMUI::map_point(const double *local, double *shared) const
{
  for (int dim = 0; dim < 3; dim++)
    shared[dim] = local[dim] * length_scale + coordinate_offset[dim];
}

/* ---------------------------------------------------------------------- */

void FixMUI::push_atom_fields()
{
  double **x = atom->x;
  double **v = atom->v;
  double **f = atom->f;
  int *mask = atom->mask;

  for (int i = 0; i < atom->nlocal; i++) {
    if (!(mask[i] & groupbit) || !push_region->match(x[i][0], x[i][1], x[i][2])) continue;

    double shared[3];
    map_point(x[i], shared);
    const MUIPoint location(shared);
    if (send_fields & FIELD_VELOCITY)
      interface->push(velocity_validity_tag, location, static_cast<MUIReal>(1.0));
    if (send_fields & FIELD_FORCE)
      interface->push(force_validity_tag, location, static_cast<MUIReal>(1.0));
    for (int dim = 0; dim < 3; dim++) {
      if (!(component_mask & (1 << dim))) continue;
      if (send_fields & FIELD_VELOCITY)
        interface->push(velocity_tags[dim], location,
                        static_cast<MUIReal>(v[i][dim] * velocity_scale));
      if (send_fields & FIELD_FORCE)
        interface->push(force_tags[dim], location,
                        static_cast<MUIReal>(f[i][dim] * force_scale));
    }
  }
}

/* ---------------------------------------------------------------------- */

/* ----------------------------------------------------------------------
   a region's bounding box, valid where LAMMPS computes one (an interior
   region of fixed shape and position) and the region has no open face,
   since match() accepts every point for an open region
------------------------------------------------------------------------- */

FixMUI::RegionBox FixMUI::region_box(const Region *region)
{
  RegionBox box;
  box.valid = region->bboxflag && region->interior && !region->dynamic && !region->varshape &&
      !region->openflag;
  if (box.valid) {
    box.lo = {region->extent_xlo, region->extent_ylo, region->extent_zlo};
    box.hi = {region->extent_xhi, region->extent_yhi, region->extent_zhi};
  }
  return box;
}

/* ----------------------------------------------------------------------
   region->match for one atom, which an atom outside a valid bounding box
   skips: the box contains the region, so the result is match()'s
------------------------------------------------------------------------- */

bool FixMUI::in_region(Region *region, const RegionBox &box, const double *xi)
{
  if (box.valid &&
      (xi[0] < box.lo[0] || xi[0] > box.hi[0] || xi[1] < box.lo[1] || xi[1] > box.hi[1] ||
       xi[2] < box.lo[2] || xi[2] > box.hi[2]))
    return false;
  return region->match(xi[0], xi[1], xi[2]) != 0;
}

/* ----------------------------------------------------------------------
   mean mode, one pass over the local atoms: the push region's sums, which
   rank 0 pushes as the mean, and, when this peer receives, the receive
   region's atoms and velocity sums for apply_mean_sample. Nothing moves the
   atoms or changes their velocities between the two, so recording them
   here gives the sums and the atoms a second and third pass would; the
   additions run in the same order, so the results are the same to the bit.
   The bounding boxes keep the region match to the atoms inside them: a
   peer with one rank and many atoms (an accelerator peer) would otherwise
   test every atom three times per exchange on one host core.
------------------------------------------------------------------------- */

void FixMUI::push_mean_fields()
{
  double **x = atom->x;
  double **v = atom->v;
  double **f = atom->f;
  int *mask = atom->mask;
  const int nlocal = atom->nlocal;
  double local[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
  double global[7];
  const RegionBox push_box = region_box(push_region);
  const RegionBox receive_box = region_box(receive_region);
  const bool receives = receive_fields != FIELD_NONE;
  receive_atoms.clear();
  receive_sums.fill(0.0);

  for (int i = 0; i < nlocal; i++) {
    if (!(mask[i] & groupbit)) continue;
    if (in_region(push_region, push_box, x[i])) {
      for (int dim = 0; dim < 3; dim++) {
        if (send_fields & FIELD_VELOCITY) local[dim] += v[i][dim];
        if (send_fields & FIELD_FORCE) local[3 + dim] += f[i][dim];
      }
      local[6] += 1.0;
    }
    if (receives && in_region(receive_region, receive_box, x[i])) {
      receive_atoms.push_back(i);
      for (int dim = 0; dim < 3; dim++)
        if (component_mask & (1 << dim)) receive_sums[dim] += v[i][dim];
      receive_sums[3] += 1.0;
    }
  }

  MPI_Allreduce(local, global, 7, MPI_DOUBLE, MPI_SUM, world);
  if (global[6] == 0.0 || comm->me != 0) return;

  const MUIPoint location(mean_point.data());
  if (send_fields & FIELD_VELOCITY)
    interface->push(velocity_validity_tag, location, static_cast<MUIReal>(1.0));
  if (send_fields & FIELD_FORCE)
    interface->push(force_validity_tag, location, static_cast<MUIReal>(1.0));
  for (int dim = 0; dim < 3; dim++) {
    if (!(component_mask & (1 << dim))) continue;
    if (send_fields & FIELD_VELOCITY)
      interface->push(velocity_tags[dim], location,
                      static_cast<MUIReal>(global[dim] / global[6] * velocity_scale));
    if (send_fields & FIELD_FORCE)
      interface->push(force_tags[dim], location,
                      static_cast<MUIReal>(global[3 + dim] / global[6] * force_scale));
  }
}

/* ----------------------------------------------------------------------
   rank 0 pushes this peer's stop request (0 for none) on every exchange,
   at the internal mean point under its own tag, so the field tags and
   their samples are untouched
------------------------------------------------------------------------- */

void FixMUI::push_stop_request()
{
  if (comm->me != 0) return;
  interface->push(stop_tag, MUIPoint(mean_point.data()), static_cast<MUIReal>(stop_request));
}

/* ----------------------------------------------------------------------
   mean mode, ranks other than 0, at their first exchange: leave the MUI
   exchange to rank 0. Without this, every rank commits a timestamp to
   every peer rank and receives every peer rank's messages on each
   exchange, although only rank 0 pushes or fetches data; one peer rank
   facing many ranks then receives one message per rank, and MUI's barrier
   rescans all its peers after each message, so its receive cost grows with
   the square of this application's rank count.

   The bundled uniface wires the two announcements crosswise: the
   "sendingDisable" message (announce_send_disable) makes the receiver stop
   sending to this rank, and "receivingDisable" (announce_recv_disable)
   makes its barrier stop waiting for this rank. Both are announced, so the
   opt-out holds whichever way a MUI version wires them.

   No message is left unreceived. The peer's ranks receive only inside
   their barrier and commit before it, so each peer rank that exchanges
   commits its first cycle to this rank too; the barrier here receives
   that commit. A peer rank's barrier of that cycle cannot finish before
   it has handled this rank's "receivingDisable", which follows its
   "sendingDisable" on the same ordered channel, so from the next cycle on
   the peer sends nothing to this rank and does not wait for it. A peer
   rank that opted out as well sends only its two announcements, which the
   barrier here receives before it can finish. After that this rank never
   touches the interface again.
------------------------------------------------------------------------- */

void FixMUI::finish_opt_out(MUIReal time)
{
  interface->announce_send_disable();
  interface->announce_recv_disable();
  interface->barrier(time);
  interface->forget(time);
  opt_out_pending = false;
}

/* ----------------------------------------------------------------------
   rank 0: the peer's stop request for this cycle, 0 for none. Both peers
   push before they fetch at the same integer timestamp, so each sees the
   other's request of this cycle; an absent sample (a peer that pushes
   none) reads as 0, no request.
------------------------------------------------------------------------- */

long long FixMUI::peer_stop_value(MUIReal time, SpatialSampler &spatial,
                                  TemporalSampler &temporal)
{
  const MUIReal value =
      interface->fetch(stop_tag, MUIPoint(mean_point.data()), time, spatial, temporal, false);
  // one sample at the fetch point: the Shepard average returns it up to rounding,
  // and a cycle count is exactly representable
  return std::isfinite(value) && value > 0.5 ? std::llround(value) : 0;
}

/* ----------------------------------------------------------------------
   atom mode: after the barrier, rank 0 fetches the peer's request and
   broadcasts it inside this application (mean mode sends it with the
   peer's sample instead)
------------------------------------------------------------------------- */

void FixMUI::fetch_stop_request(long long cycle, MUIReal time,
                                SpatialSampler &spatial, TemporalSampler &temporal)
{
  long long peer = comm->me == 0 ? peer_stop_value(time, spatial, temporal) : 0;
  MPI_Bcast(&peer, 1, MPI_LONG_LONG, 0, world);
  note_stop_request(cycle, peer);
}

/* ----------------------------------------------------------------------
   record the peer's request of this exchange. A stop at S is agreed when
   both requests are S at an exchange c <= S: each side's request was
   handed over at a run boundary at or before S-1, so both peers' runs end
   exactly at S, and both judge the same pair of values at the same cycle.
------------------------------------------------------------------------- */

void FixMUI::note_stop_request(long long cycle, long long peer)
{
  stop_peer = peer;
  if (stop_request > 0 && peer == stop_request && cycle <= stop_request)
    stop_agreed = stop_request;
}

/* ---------------------------------------------------------------------- */

void FixMUI::fetch_atom_fields(MUIReal time, SpatialSampler &spatial,
                               TemporalSampler &temporal)
{
  double **x = atom->x;
  int *mask = atom->mask;

  for (int i = 0; i < atom->nlocal; i++) {
    if (!(mask[i] & groupbit) ||
        !receive_region->match(x[i][0], x[i][1], x[i][2]))
      continue;

    double shared[3];
    map_point(x[i], shared);
    std::array<double, 3> velocity = {0.0, 0.0, 0.0};
    std::array<double, 3> force = {0.0, 0.0, 0.0};
    const int available_fields = fetch_values(shared, time, spatial, temporal, velocity, force);
    if (available_fields != FIELD_NONE)
      apply_values(i, velocity, force, available_fields);
  }
}

/* ----------------------------------------------------------------------
   mean mode, rank 0: the peer's sample and stop request at the internal
   mean point
------------------------------------------------------------------------- */

FixMUI::PeerSample FixMUI::fetch_peer_sample(MUIReal time)
{
  SpatialSampler spatial(static_cast<MUIReal>(sample_radius));
  TemporalSampler temporal(0.0);
  PeerSample sample;
  sample.fields = fetch_values(mean_point.data(), time, spatial, temporal, sample.velocity,
                               sample.force);
  sample.stop = peer_stop_value(time, spatial, temporal);
  return sample;
}

/* ----------------------------------------------------------------------
   mean mode: rank 0's sample to every rank, in one broadcast. The stop
   request travels as a double, exact for any cycle count below 2^53, as
   it already did through MUI.
------------------------------------------------------------------------- */

void FixMUI::broadcast_peer_sample(PeerSample &sample)
{
  double packed[8];
  packed[0] = static_cast<double>(sample.fields);
  for (int dim = 0; dim < 3; dim++) {
    packed[1 + dim] = sample.velocity[dim];
    packed[4 + dim] = sample.force[dim];
  }
  packed[7] = static_cast<double>(sample.stop);
  MPI_Bcast(packed, 8, MPI_DOUBLE, 0, world);
  sample.fields = static_cast<int>(packed[0]);
  for (int dim = 0; dim < 3; dim++) {
    sample.velocity[dim] = packed[1 + dim];
    sample.force[dim] = packed[4 + dim];
  }
  sample.stop = static_cast<long long>(packed[7]);
}

/* ----------------------------------------------------------------------
   mean mode: the uniform shift and the force impulse, on the receive
   region's atoms and from the sums push_mean_fields recorded this callback
------------------------------------------------------------------------- */

void FixMUI::apply_mean_sample(const PeerSample &sample)
{
  const int available_fields = sample.fields;
  const std::array<double, 3> &velocity = sample.velocity;
  const std::array<double, 3> &force = sample.force;
  if (available_fields == FIELD_NONE) return;

  double **v = atom->v;
  double global[4];

  if (available_fields & FIELD_VELOCITY) {
    MPI_Allreduce(receive_sums.data(), global, 4, MPI_DOUBLE, MPI_SUM, world);
    if (global[3] == 0.0) return;
  }

  std::array<double, 3> velocity_increment = {0.0, 0.0, 0.0};
  if (available_fields & FIELD_VELOCITY)
    for (int dim = 0; dim < 3; dim++) {
      if (!(component_mask & (1 << dim))) continue;
      const double target = velocity[dim] / velocity_scale;
      velocity_increment[dim] =
          velocity_relaxation * (target - global[dim] / global[3]);
    }

  for (const int i : receive_atoms) {
    for (int dim = 0; dim < 3; dim++)
      if (component_mask & (1 << dim)) v[i][dim] += velocity_increment[dim];
    if (available_fields & FIELD_FORCE)
      apply_values(i, velocity, force, FIELD_FORCE);
  }
}

/* ---------------------------------------------------------------------- */

int FixMUI::fetch_values(const double *location, MUIReal time,
                         SpatialSampler &spatial, TemporalSampler &temporal,
                         std::array<double, 3> &velocity,
                         std::array<double, 3> &force)
{
  const MUIPoint point(location);
  int available_fields = FIELD_NONE;
  if ((receive_fields & FIELD_VELOCITY) &&
      interface->fetch(velocity_validity_tag, point, time, spatial, temporal, false) > 0.0)
    available_fields |= FIELD_VELOCITY;
  if ((receive_fields & FIELD_FORCE) &&
      interface->fetch(force_validity_tag, point, time, spatial, temporal, false) > 0.0)
    available_fields |= FIELD_FORCE;

  for (int dim = 0; dim < 3; dim++) {
    if (!(component_mask & (1 << dim))) continue;
    if (available_fields & FIELD_VELOCITY)
      velocity[dim] = interface->fetch(velocity_tags[dim], point, time, spatial, temporal, false);
    if (available_fields & FIELD_FORCE)
      force[dim] = interface->fetch(force_tags[dim], point, time, spatial, temporal, false);
  }
  return available_fields;
}

/* ---------------------------------------------------------------------- */

void FixMUI::apply_values(int i, const std::array<double, 3> &velocity,
                          const std::array<double, 3> &force,
                          int available_fields)
{
  double **v = atom->v;
  const double mass = (available_fields & FIELD_FORCE) ? atom_mass(i) : 1.0;

  for (int dim = 0; dim < 3; dim++) {
    if (!(component_mask & (1 << dim))) continue;
    if (available_fields & FIELD_VELOCITY) {
      const double target = velocity[dim] / velocity_scale;
      v[i][dim] += velocity_relaxation * (target - v[i][dim]);
    }
    if (available_fields & FIELD_FORCE) {
      const double local_force = force[dim] / force_scale;
      v[i][dim] += force_relaxation * local_force * local_coupling_interval / mass;
    }
  }
}

/* ---------------------------------------------------------------------- */

double FixMUI::atom_mass(int i) const
{
  const double mass = atom->rmass ? atom->rmass[i] : atom->mass[atom->type[i]];
  if (mass <= 0.0) error->one(FLERR, "Fix mui requires positive atom masses");
  return mass;
}
