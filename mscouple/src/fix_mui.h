/* -*- c++ -*- ----------------------------------------------------------
   LAMMPS - Large-scale Atomic/Molecular Massively Parallel Simulator
   https://www.lammps.org/
------------------------------------------------------------------------- */

#ifdef FIX_CLASS
// clang-format off
FixStyle(mui,FixMUI);
// clang-format on
#else

#ifndef LMP_FIX_MUI_H
#define LMP_FIX_MUI_H

#include "fix.h"
#include "mui/mui.h"

#include <array>
#include <cstdio>
#include <string>
#include <vector>

namespace LAMMPS_NS {

class Region;

class FixMUI : public Fix {
 public:
  FixMUI(class LAMMPS *, int, char **);
  ~FixMUI() override;

  int setmask() override;
  void init() override;
  void end_of_step() override;
  void post_run() override;
  int modify_param(int, char **) override;
  double compute_vector(int) override;

 private:
  using MUIConfig = mui::default_config;
  using MUIReal = typename MUIConfig::REAL;
  using MUIPoint = typename MUIConfig::point_type;
  using SpatialSampler = mui::sampler_shepard_quintic<MUIConfig, MUIReal, MUIReal>;
  using TemporalSampler = mui::temporal_sampler_exact<MUIConfig>;

  enum FieldBits { FIELD_NONE = 0, FIELD_VELOCITY = 1, FIELD_FORCE = 2 };
  enum ExchangeMode { MODE_ATOM, MODE_MEAN };

  // The peer's values for one mode-mean exchange, as rank 0 fetched them.
  struct PeerSample {
    int fields = FIELD_NONE;
    std::array<double, 3> velocity = {0.0, 0.0, 0.0};
    std::array<double, 3> force = {0.0, 0.0, 0.0};
    long long stop = 0;
  };

  // A region's bounding box, used to pass over atoms outside it without a
  // region match; valid only where it bounds the region at every step.
  struct RegionBox {
    bool valid = false;
    std::array<double, 3> lo = {0.0, 0.0, 0.0};
    std::array<double, 3> hi = {0.0, 0.0, 0.0};
  };

  // MUI communicator decorator that separates blocking probe time from
  // receive work inside the barrier, times the endpoint's MPI_Recv, and
  // counts committed bytes; owned by the uniface, null when the URI
  // protocol is not MPI.
  class TimedComm;

  mui::uniface<MUIConfig> *interface;
  TimedComm *timed_comm;
  Region *push_region;
  Region *receive_region;

  int send_fields;
  int receive_fields;
  int component_mask;
  ExchangeMode exchange_mode;

  double sample_radius;
  double coupling_period;
  double length_scale;
  double time_scale;
  double mass_scale;
  double velocity_scale;
  double force_scale;
  double time_offset;
  double time_tolerance;
  double velocity_relaxation;
  double force_relaxation;
  double local_coupling_interval;

  std::array<double, 3> coordinate_offset;
  std::array<double, 3> mean_point;
  std::array<double, 6> timings;
  std::array<std::string, 3> velocity_tags;
  std::array<std::string, 3> force_tags;
  std::string velocity_validity_tag;
  std::string force_validity_tag;
  long long last_cycle;

  // Which ranks exchange MUI messages with the peer: every rank in atom
  // mode, rank 0 alone in mean mode. In mean mode the other ranks opt out
  // at their first exchange (opt_out_pending until then) and receive the
  // peer's sample from rank 0 by broadcast.
  bool talks_to_peer;
  bool opt_out_pending;

  // Mean mode: the push pass also records this rank's receive-region atoms
  // and their velocity sums (components x, y, z, then the count), which the
  // atoms keep until the sample is applied in the same callback.
  std::vector<int> receive_atoms;
  std::array<double, 4> receive_sums;

  // Windowed monitoring. The cumulative timings vector above is rank-local
  // and never resets; these accumulators cover one reporting window and are
  // reduced across the peer communicator at each window boundary.
  bool monitor_enabled;
  std::string interface_name;
  std::string monitor_filename;
  std::FILE *monitor_file;
  int monitor_window;
  long long window_index;
  long long window_first_cycle;
  long long window_last_cycle;
  int window_cycles;
  int window_solver_samples;
  double window_solver_s;
  double window_mui_work_s;
  double window_barrier_s;
  double window_callback_s;
  double departure_wtime;
  bool have_departure;

  // Calibration telemetry for the same window: receive work inside the
  // barrier and its MPI_Recv part, commit fan-out and volume, and LAMMPS
  // Timer category deltas. The Timer restarts at every run command, so each
  // snapshot remembers the run it was taken in.
  double window_recv_s;
  double window_recv_mpi_s;
  int window_peers_max;
  double window_bytes;
  int window_timer_samples;
  std::array<double, 4> window_timer_s;
  std::array<double, 4> timer_last;
  bigint timer_last_firststep;
  bool have_timer_snapshot;

  // Per-host solver time for attributing a slow node: rank 0 learns each
  // rank's processor name once, at the first window, and each window gathers
  // every rank's solver mean and atom count to rank 0.
  bool host_map_ready;
  std::vector<int> host_of_rank;
  std::vector<std::string> host_names;

  // Segmented checkpoint/relaunch support. The manifest records the shared
  // coupling state at the end of every run so a launcher can verify that
  // both peers stopped at the same completed cycle before relaunching them;
  // resume asserts, once, that the restored timestep maps to that cycle.
  bool manifest_enabled;
  std::string manifest_filename;
  long long resume_cycle;
  bool resume_check_pending;

  // Collective stop. A launcher hands this peer the cycle it wants to stop at
  // (fix_modify ID stop C, between runs); rank 0 pushes the request under
  // stop_tag at one fixed point on every exchange, fetches the peer's after
  // the barrier and broadcasts it. A stop is agreed when both requests name
  // it at the same exchange, at or before that cycle, so both peers reach the
  // same verdict from the same pair of values.
  std::string stop_tag;
  long long stop_request;    // cycle this peer asks to stop at, 0 for none
  long long stop_peer;       // the peer's request at the last exchange
  long long stop_agreed;     // stop both peers requested in time, 0 for none
  bool foreign_tag_warned;

  int parse_fields(const char *) const;
  const char *field_name(int) const;
  std::string component_names() const;
  void write_manifest();
  int parse_components(const char *) const;
  long long coupling_cycle() const;
  void monitor_cycle(long long, double, double, double, double, double, int, double, double);
  void sample_timers();
  void reset_monitor_window();
  void flush_monitor_window();
  void build_host_map();
  void write_hosts(const std::vector<double> &);
  void map_point(const double *, double *) const;
  static RegionBox region_box(const Region *);
  static bool in_region(Region *, const RegionBox &, const double *);
  void push_atom_fields();
  void push_mean_fields();
  void push_stop_request();
  void finish_opt_out(MUIReal);
  long long peer_stop_value(MUIReal, SpatialSampler &, TemporalSampler &);
  void fetch_stop_request(long long, MUIReal, SpatialSampler &, TemporalSampler &);
  void note_stop_request(long long, long long);
  void fetch_atom_fields(MUIReal, SpatialSampler &, TemporalSampler &);
  PeerSample fetch_peer_sample(MUIReal);
  void broadcast_peer_sample(PeerSample &);
  void apply_mean_sample(const PeerSample &);
  int fetch_values(const double *, MUIReal, SpatialSampler &, TemporalSampler &,
                   std::array<double, 3> &, std::array<double, 3> &);
  void apply_values(int, const std::array<double, 3> &, const std::array<double, 3> &, int);
  double atom_mass(int) const;
};

}    // namespace LAMMPS_NS

#endif
#endif
