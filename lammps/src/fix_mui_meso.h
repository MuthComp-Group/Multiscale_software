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

FixStyle(mui/meso,FixMUIMeso)

#else

#ifndef LMP_FIX_MUI_MESO_H
#define LMP_FIX_MUI_MESO_H

#include "fix.h"
#include "mui/mui.h"

namespace LAMMPS_NS {
class Region;

using namespace mui;
using config = default_config;
using real   = typename config::REAL;
using point  = typename config::point_type;

class FixMUIMeso : public Fix {
 public:
  FixMUIMeso(class LAMMPS *, int, char **);
  virtual ~FixMUIMeso();
  int setmask();
  void init();
  void end_of_step();

 protected:
  mui::uniface<config> *interface;
  real sample_rc;
  int step_ratio;
  real l_ratio, v_ratio, t_ratio,tol;
  Region *push_region, *recv_region;
  bool multiscale = false;
};

}

#endif
#endif
