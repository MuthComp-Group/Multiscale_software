/* ----------------------------------------------------------------------
   LAMMPS - Large-scale Atomic/Molecular Simulator
   https://www.lammps.org/
------------------------------------------------------------------------- */

#include "fix_mui_multiscale.h"

#include "atom.h"
#include "atom_masks.h"
#include "comm.h"
#include "domain.h"
#include "error.h"
#include "region.h"
#include "update.h"
#include "utils.h"

#include <mpi.h>

#include <array>
#include <cmath>
#include <cstring>
#include <limits>
#include <string>

using namespace LAMMPS_NS;
using namespace FixConst;

namespace {

constexpr int COMPONENT_X = 1;
constexpr int COMPONENT_Y = 2;
constexpr int COMPONENT_Z = 4;

const char *COMPONENT_NAMES[3] = {"x", "y", "z"};

}    // namespace

/* ---------------------------------------------------------------------- */

FixMUIMultiscale::FixMUIMultiscale(LAMMPS *lmp, int narg, char **arg) :
    Fix(lmp, narg, arg),
    interface(nullptr),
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
    last_cycle(std::numeric_limits<long long>::min())
{
  if (narg < 7) error->all(FLERR, "Illegal fix mui/multiscale command");

  push_region = domain->get_region_by_id(arg[4]);
  receive_region = domain->get_region_by_id(arg[5]);
  if (!push_region)
    error->all(FLERR, "Push region {} for fix mui/multiscale does not exist", arg[4]);
  if (!receive_region)
    error->all(FLERR, "Receive region {} for fix mui/multiscale does not exist", arg[5]);

  nevery = utils::inumeric(FLERR, arg[6], false, lmp);
  if (nevery <= 0) error->all(FLERR, "Fix mui/multiscale cadence must be positive");

  int iarg = 7;
  while (iarg < narg) {
    if (strcmp(arg[iarg], "scale") == 0) {
      if (iarg + 4 > narg) error->all(FLERR, "Missing fix mui/multiscale scale values");
      length_scale = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      time_scale = utils::numeric(FLERR, arg[iarg + 2], false, lmp);
      mass_scale = utils::numeric(FLERR, arg[iarg + 3], false, lmp);
      iarg += 4;
    } else if (strcmp(arg[iarg], "offset") == 0) {
      if (iarg + 5 > narg) error->all(FLERR, "Missing fix mui/multiscale offset values");
      for (int dim = 0; dim < 3; dim++)
        coordinate_offset[dim] = utils::numeric(FLERR, arg[iarg + 1 + dim], false, lmp);
      time_offset = utils::numeric(FLERR, arg[iarg + 4], false, lmp);
      iarg += 5;
    } else if (strcmp(arg[iarg], "exchange") == 0) {
      if (iarg + 4 > narg) error->all(FLERR, "Missing fix mui/multiscale exchange values");
      send_fields = parse_fields(arg[iarg + 1]);
      receive_fields = parse_fields(arg[iarg + 2]);
      component_mask = parse_components(arg[iarg + 3]);
      iarg += 4;
    } else if (strcmp(arg[iarg], "mode") == 0) {
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui/multiscale mode value");
      if (strcmp(arg[iarg + 1], "atom") == 0)
        exchange_mode = MODE_ATOM;
      else if (strcmp(arg[iarg + 1], "mean") == 0)
        exchange_mode = MODE_MEAN;
      else
        error->all(FLERR, "Unknown fix mui/multiscale mode {}", arg[iarg + 1]);
      iarg += 2;
    } else if (strcmp(arg[iarg], "radius") == 0) {
      if (iarg + 2 > narg) error->all(FLERR, "Missing fix mui/multiscale radius value");
      sample_radius = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      iarg += 2;
    } else if (strcmp(arg[iarg], "relax") == 0) {
      if (iarg + 3 > narg) error->all(FLERR, "Missing fix mui/multiscale relax values");
      velocity_relaxation = utils::numeric(FLERR, arg[iarg + 1], false, lmp);
      force_relaxation = utils::numeric(FLERR, arg[iarg + 2], false, lmp);
      iarg += 3;
    } else {
      error->all(FLERR, "Unknown fix mui/multiscale keyword {}", arg[iarg]);
    }
  }

  if (length_scale <= 0.0 || time_scale <= 0.0 || mass_scale <= 0.0)
    error->all(FLERR, "Fix mui/multiscale scale values must be positive");
  if (sample_radius <= 0.0)
    error->all(FLERR, "Fix mui/multiscale radius must be positive");
  if (velocity_relaxation < 0.0 || velocity_relaxation > 1.0 || force_relaxation < 0.0 ||
      force_relaxation > 1.0)
    error->all(FLERR, "Fix mui/multiscale relaxation values must be between 0 and 1");
  if (send_fields == FIELD_NONE && receive_fields == FIELD_NONE)
    error->all(FLERR, "Fix mui/multiscale must send or receive at least one field");

  velocity_scale = length_scale / time_scale;
  force_scale = mass_scale * length_scale / (time_scale * time_scale);

  const std::string field_prefix = "mui_ms";
  for (int dim = 0; dim < 3; dim++) {
    velocity_tags[dim] = field_prefix + "_velocity_" + COMPONENT_NAMES[dim];
    force_tags[dim] = field_prefix + "_force_" + COMPONENT_NAMES[dim];
  }
  velocity_validity_tag = field_prefix + "_velocity_valid";
  force_validity_tag = field_prefix + "_force_valid";

  interface = new mui::uniface<MUIConfig>(arg[3]);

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

FixMUIMultiscale::~FixMUIMultiscale()
{
  delete interface;
}

/* ---------------------------------------------------------------------- */

int FixMUIMultiscale::setmask()
{
  return END_OF_STEP;
}

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::init()
{
  local_coupling_interval = nevery * update->dt;
  coupling_period = local_coupling_interval * time_scale;
  coupling_cycle();
}

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::end_of_step()
{
  const long long cycle = coupling_cycle();
  if (cycle == last_cycle) return;

  double phase_start = MPI_Wtime();
  push_region->prematch();
  receive_region->prematch();

  if (exchange_mode == MODE_ATOM)
    push_atom_fields();
  else
    push_mean_fields();
  timings[1] += MPI_Wtime() - phase_start;

  const MUIReal interface_time = static_cast<MUIReal>(cycle);
  phase_start = MPI_Wtime();
  interface->commit(interface_time);
  timings[2] += MPI_Wtime() - phase_start;

  phase_start = MPI_Wtime();
  interface->barrier(interface_time);
  timings[3] += MPI_Wtime() - phase_start;

  phase_start = MPI_Wtime();
  SpatialSampler spatial(static_cast<MUIReal>(sample_radius));
  TemporalSampler temporal(0.0);
  if (exchange_mode == MODE_ATOM)
    fetch_atom_fields(interface_time, spatial, temporal);
  else
    fetch_mean_fields(interface_time, spatial, temporal);
  timings[4] += MPI_Wtime() - phase_start;

  phase_start = MPI_Wtime();
  if (cycle > 2) interface->forget(static_cast<MUIReal>(cycle - 2));
  timings[5] += MPI_Wtime() - phase_start;
  timings[0] += 1.0;
  last_cycle = cycle;
}

/* ----------------------------------------------------------------------
   return cumulative exchange count and local phase times
------------------------------------------------------------------------- */

double FixMUIMultiscale::compute_vector(int n)
{
  return timings[n];
}

/* ---------------------------------------------------------------------- */

int FixMUIMultiscale::parse_fields(const char *value) const
{
  if (strcmp(value, "none") == 0) return FIELD_NONE;
  if (strcmp(value, "velocity") == 0) return FIELD_VELOCITY;
  if (strcmp(value, "force") == 0) return FIELD_FORCE;
  if (strcmp(value, "both") == 0) return FIELD_VELOCITY | FIELD_FORCE;
  error->all(FLERR, "Unknown fix mui/multiscale field selection {}", value);
  return FIELD_NONE;
}

/* ---------------------------------------------------------------------- */

int FixMUIMultiscale::parse_components(const char *value) const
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
      error->all(FLERR, "Unknown fix mui/multiscale component {}", *letter);
  }
  if (result == 0) error->all(FLERR, "Fix mui/multiscale components cannot be empty");
  return result;
}

/* ---------------------------------------------------------------------- */

long long FixMUIMultiscale::coupling_cycle() const
{
  const double shared_time = update->ntimestep * update->dt * time_scale + time_offset;
  const double raw_cycle = shared_time / coupling_period;
  const long long cycle = std::llround(raw_cycle);
  if (std::abs(raw_cycle - cycle) > time_tolerance)
    error->all(FLERR,
               "Fix mui/multiscale shared time {} is not aligned with interval {}",
               shared_time, coupling_period);
  return cycle;
}

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::map_point(const double *local, double *shared) const
{
  for (int dim = 0; dim < 3; dim++)
    shared[dim] = local[dim] * length_scale + coordinate_offset[dim];
}

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::push_atom_fields()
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

void FixMUIMultiscale::push_mean_fields()
{
  double **x = atom->x;
  double **v = atom->v;
  double **f = atom->f;
  int *mask = atom->mask;
  double local[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
  double global[7];

  for (int i = 0; i < atom->nlocal; i++) {
    if (!(mask[i] & groupbit) || !push_region->match(x[i][0], x[i][1], x[i][2])) continue;
    for (int dim = 0; dim < 3; dim++) {
      if (send_fields & FIELD_VELOCITY) local[dim] += v[i][dim];
      if (send_fields & FIELD_FORCE) local[3 + dim] += f[i][dim];
    }
    local[6] += 1.0;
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

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::fetch_atom_fields(MUIReal time, SpatialSampler &spatial,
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

/* ---------------------------------------------------------------------- */

void FixMUIMultiscale::fetch_mean_fields(MUIReal time, SpatialSampler &spatial,
                                         TemporalSampler &temporal)
{
  std::array<double, 3> velocity = {0.0, 0.0, 0.0};
  std::array<double, 3> force = {0.0, 0.0, 0.0};
  const int available_fields =
      fetch_values(mean_point.data(), time, spatial, temporal, velocity, force);
  if (available_fields == FIELD_NONE) return;

  double **x = atom->x;
  double **v = atom->v;
  int *mask = atom->mask;
  double local[4] = {0.0, 0.0, 0.0, 0.0};
  double global[4];

  if (available_fields & FIELD_VELOCITY) {
    for (int i = 0; i < atom->nlocal; i++) {
      if (!(mask[i] & groupbit) ||
          !receive_region->match(x[i][0], x[i][1], x[i][2]))
        continue;
      for (int dim = 0; dim < 3; dim++)
        if (component_mask & (1 << dim)) local[dim] += v[i][dim];
      local[3] += 1.0;
    }
    MPI_Allreduce(local, global, 4, MPI_DOUBLE, MPI_SUM, world);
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

  for (int i = 0; i < atom->nlocal; i++)
    if ((mask[i] & groupbit) && receive_region->match(x[i][0], x[i][1], x[i][2])) {
      for (int dim = 0; dim < 3; dim++)
        if (component_mask & (1 << dim)) v[i][dim] += velocity_increment[dim];
      if (available_fields & FIELD_FORCE)
        apply_values(i, velocity, force, FIELD_FORCE);
    }
}

/* ---------------------------------------------------------------------- */

int FixMUIMultiscale::fetch_values(const double *location, MUIReal time,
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

void FixMUIMultiscale::apply_values(int i, const std::array<double, 3> &velocity,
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

double FixMUIMultiscale::atom_mass(int i) const
{
  const double mass = atom->rmass ? atom->rmass[i] : atom->mass[atom->type[i]];
  if (mass <= 0.0) error->one(FLERR, "Fix mui/multiscale requires positive atom masses");
  return mass;
}
