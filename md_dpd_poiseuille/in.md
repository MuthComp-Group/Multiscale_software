# Lower, atomistic quarter of the shared Poiseuille channel

variable equil_steps      index 0
variable production_steps index 10000
variable md_every         index 10
variable thermo_every     index 1000
variable profile_enabled  index 1
variable profile_samples  index 100
variable profile_frequency index 1000
variable profile_bins     index 20
variable profile_bin_width index 2.0
variable profile_file     index velocity_md.out
variable coupling_enabled index 1
variable monitor_file     index none
variable monitor_window   index 100
variable drive_enabled    index 1
variable sample_radius    index 3.0
variable coupling_mode    index atom
variable velocity_relax   index 1.0
variable md_dt            index 0.005
variable particle_density index 1.0
variable temperature      index 1.0
variable thermostat_damp  index 1.0
variable md_xlo           index 0.0
variable md_xhi           index 20.0
variable md_ylo           index 0.0
variable md_yhi           index 20.0
variable md_zlo           index 0.0
variable md_zhi           index 40.0
variable wall_zhi         index 2.0
variable wall_core_zhi    index 0.0
variable wall_spring      index 100.0
variable wall_thermostat_damp index 0.5
variable wall_fluid_zhi   index 3.5
variable wall_fluid_damp  index 0.1
variable buffer_zlo       index 25.0
variable buffer_damp      index 0.05
variable push_zlo         index 20.0
variable push_zhi         index 24.0
variable receive_zlo      index 26.0
variable receive_zhi      index 30.0
variable body_force       index 0.002
variable parabola_coeff   index 0.00043478
variable surface_lo       index 2.0
variable surface_hi       index 98.0

units          lj
dimension      3
boundary       p p f
atom_style     atomic

region         md_box block ${md_xlo} ${md_xhi} ${md_ylo} ${md_yhi} &
               ${md_zlo} ${md_zhi} units box
create_box     1 md_box
lattice        sc ${particle_density}
create_atoms   1 box
mass           1 1.0

region         lower_wall block INF INF INF INF ${md_zlo} ${wall_zhi} units box
group          md_wall region lower_wall
region         lower_wall_core block INF INF INF INF ${md_zlo} ${wall_core_zhi} units box
group          md_wall_core region lower_wall_core
group          md_wall_mobile subtract md_wall md_wall_core
group          md_fluid subtract all md_wall
region         lower_wall_fluid block INF INF INF INF ${wall_zhi} ${wall_fluid_zhi} units box
group          md_wall_layer region lower_wall_fluid
group          md_wall_fluid intersect md_fluid md_wall_layer

neighbor       0.3 bin
neigh_modify   delay 0 every 1 check yes
comm_modify    vel yes

pair_style     lj/cut 2.5
pair_coeff     1 1 1.0 1.0 2.5
pair_modify    shift yes

velocity       md_fluid create ${temperature} 4928459 mom yes rot no dist gaussian
velocity       md_wall_mobile create ${temperature} 718291 mom yes rot no dist gaussian
velocity       md_wall_core set 0.0 0.0 0.0

compute        thermal md_fluid temp/profile 1 0 0 z ${profile_bins}

fix            integrate md_fluid nve
fix            thermostat md_fluid langevin ${temperature} ${temperature} &
               ${thermostat_damp} 92847 zero yes
fix_modify     thermostat temp thermal
fix            integrate_wall md_wall_mobile nve
fix            thermostat_wall md_wall_mobile langevin ${temperature} ${temperature} &
               ${wall_thermostat_damp} 81937 zero yes
fix            tether_wall md_wall_mobile spring/self ${wall_spring}
fix            thermostat_wall_fluid md_wall_fluid langevin ${temperature} ${temperature} &
               ${wall_fluid_damp} 38129 zero yes
fix_modify     thermostat_wall_fluid temp thermal
fix            hold_wall md_wall_core setforce 0.0 0.0 0.0
fix            bounds all wall/reflect zlo EDGE zhi EDGE units box

# MD pushes from the lower slab into DPD; DPD pushes from the upper slab into
# the MD receive region. Both pairs map exactly in the shared frame.
region         md_push block INF INF INF INF ${push_zlo} ${push_zhi} units box
region         md_receive block INF INF INF INF ${receive_zlo} ${receive_zhi} units box
region         md_outer block INF INF INF INF ${buffer_zlo} ${md_zhi} units box
group          md_outer dynamic md_fluid region md_outer every ${md_every}

timestep       ${md_dt}
thermo         ${thermo_every}
thermo_style   custom step atoms c_thermal ke pe etotal

run            ${equil_steps}
reset_timestep 0

# Analytic single-fluid Poiseuille solution between the fluid-facing wall
# surfaces (surface_lo, surface_hi), driven by the shared body force and a
# nominal reservoir viscosity (see FLUID_VISCOSITY in run.sh). Unlike Couette's
# linear profile, this shape is not independent of viscosity, so it is only an
# approximate target: it initializes the fluid and anchors the non-authoritative
# overlap, not a calibrated constitutive prediction.
variable       init_vx atom "v_parabola_coeff*(z-v_surface_lo)*(v_surface_hi-z)"
velocity       md_fluid set v_init_vx 0.0 0.0 sum no units box

# The biased Langevin fixes regulate thermal fluctuations but deliberately
# remove the streaming velocity from their drag term. Supply the missing
# no-slip condition by relaxing only the wall-adjacent layer COM toward the
# layer's analytic mean. The uniform force preserves per-particle thermal
# deviations, unlike an atom-wise (target-vx) force.
compute        wall_profile_target md_wall_fluid reduce ave v_init_vx
variable       wall_profile_fx equal &
               "(c_wall_profile_target-vcm(md_wall_fluid,x))/v_wall_fluid_damp"
fix            wall_profile md_wall_fluid addforce v_wall_profile_fx 0.0 0.0

# The MD domain extends beyond its ownership boundary. Relax that
# non-authoritative overlap toward the analytic Poiseuille parabola so the
# reflecting zhi boundary cannot recirculate spurious shear into the interface.
variable       buffer_fx atom "(v_init_vx-vx)/v_buffer_damp"
fix            buffer_reservoir md_outer addforce v_buffer_fx 0.0 0.0

# Uniform acceleration produces the Poiseuille pressure-gradient analogue.
if             "${drive_enabled} == 1" then &
                 "fix drive md_fluid addforce ${body_force} 0.0 0.0"

if             "${coupling_enabled} == 1" then &
                 "include couple_md.in"

if             "${profile_enabled} == 1" then &
                 "compute zbin md_fluid chunk/atom bin/1d z lower ${profile_bin_width} units box" &
                 "fix profile md_fluid ave/chunk ${md_every} ${profile_samples} ${profile_frequency} zbin vx density/number temp norm sample bias thermal adof 3.0 cdof -1.0 file ${profile_file}"

run            ${production_steps}
if             "${coupling_enabled} == 1" then "include mui_timing.in"
