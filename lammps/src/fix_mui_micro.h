/* -*- c++ -*- ----------------------------------------------------------
   LAMMPS - Large-scale Atomic/Molecular Massively Parallel Simulator
   http://lammps.sandia.gov, Sandia National Laboratories
   Steve Plimpton, sjplimp@sandia.gov

   Copyright (2003) Sandia Corporation.  Under the terms of Contract
   DE-AC04-94AL85000 with Sandia Corporation, the U.S. Government retains
   certain rights in this software.  This software is distributed under
   the GNU General Public License.

   See the README file in the top-level LAMMPS directory.
------------------------------------------------------------------------- */

#ifdef FIX_CLASS

FixStyle(mui/micro,FixMUIMicro)

#else

#ifndef LMP_FIX_MUI_MICRO_H
#define LMP_FIX_MUI_MICRO_H

#include "fix.h"
#include "mui/mui.h"

namespace LAMMPS_NS {
class Region;

using namespace mui;
using config = default_config;
using real   = typename config::REAL;
using point  = typename config::point_type;

class FixMUIMicro : public Fix {
 public:
  FixMUIMicro(class LAMMPS *, int, char **);
  virtual ~FixMUIMicro();
  int setmask();
  void init();
  void post_integrate();
  void end_of_step();

 protected:
  mui::uniface<config> *interface;
  real sample_rc;
  Region *push_region, *recv_region;
  int step_ratio;
  real l_ratio, v_ratio, t_ratio,tol;
  bool multiscale = false;
};

}

#endif
#endif
