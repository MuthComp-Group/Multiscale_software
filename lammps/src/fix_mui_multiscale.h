/* -*- c++ -*- ----------------------------------------------------------
   LAMMPS - Large-scale Atomic/Molecular Massively Parallel Simulator
   https://www.lammps.org/
------------------------------------------------------------------------- */

#ifdef FIX_CLASS
// clang-format off
FixStyle(mui/multiscale,FixMUIMultiscale);
// clang-format on
#else

#ifndef LMP_FIX_MUI_MULTISCALE_H
#define LMP_FIX_MUI_MULTISCALE_H

#include "fix.h"
#include "mui/mui.h"

#include <array>
#include <string>

namespace LAMMPS_NS {

class Region;

class FixMUIMultiscale : public Fix {
 public:
  FixMUIMultiscale(class LAMMPS *, int, char **);
  ~FixMUIMultiscale() override;

  int setmask() override;
  void init() override;
  void end_of_step() override;
  double compute_vector(int) override;

 private:
  using MUIConfig = mui::default_config;
  using MUIReal = typename MUIConfig::REAL;
  using MUIPoint = typename MUIConfig::point_type;
  using SpatialSampler = mui::sampler_shepard_quintic<MUIConfig, MUIReal, MUIReal>;
  using TemporalSampler = mui::temporal_sampler_exact<MUIConfig>;

  enum FieldBits { FIELD_NONE = 0, FIELD_VELOCITY = 1, FIELD_FORCE = 2 };
  enum ExchangeMode { MODE_ATOM, MODE_MEAN };

  mui::uniface<MUIConfig> *interface;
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

  int parse_fields(const char *) const;
  int parse_components(const char *) const;
  long long coupling_cycle() const;
  void map_point(const double *, double *) const;
  void push_atom_fields();
  void push_mean_fields();
  void fetch_atom_fields(MUIReal, SpatialSampler &, TemporalSampler &);
  void fetch_mean_fields(MUIReal, SpatialSampler &, TemporalSampler &);
  int fetch_values(const double *, MUIReal, SpatialSampler &, TemporalSampler &,
                   std::array<double, 3> &, std::array<double, 3> &);
  void apply_values(int, const std::array<double, 3> &, const std::array<double, 3> &, int);
  double atom_mass(int) const;
};

}    // namespace LAMMPS_NS

#endif
#endif
