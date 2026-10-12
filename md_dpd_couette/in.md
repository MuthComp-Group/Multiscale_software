# Lower, atomistic quarter of the shared Couette channel

variable run_steps        index 15000
variable equil_steps      index 0
variable warmup_steps     index 5000
variable production_steps index 10000
variable md_every         index 10
variable thermo_every     index 1000
variable profile_enabled  index 1
variable profile_samples  index 400
variable profile_frequency index 4000
variable profile_bins     index 20
variable profile_bin_width index 4.0
variable profile_file     index velocity_md.out
variable coupling_enabled index 1
variable monitor_file     index none
variable monitor_window   index 100
variable manifest_file    index none
variable resume           index 0
variable restart_file     index none
variable resume_cycle     index -1
variable checkpoint       index 0
variable restart_out      index none
variable seed             index 0
variable sample_radius    index 3.0
variable coupling_mode    index atom
variable velocity_relax   index 1.0
variable md_dt            index 0.005
variable particle_density index 1.0
variable temperature      index 1.0
variable thermostat_damp  index 1.0
variable md_xlo           index 0.0
variable md_xhi           index 40.0
variable md_ylo           index 0.0
variable md_yhi           index 40.0
variable md_zlo           index 0.0
variable md_zhi           index 80.0
variable wall_zhi         index 2.0
variable wall_core_zhi    index 0.0
variable wall_spring      index 100.0
variable wall_thermostat_damp index 0.5
variable wall_fluid_zhi   index 4.0
variable wall_fluid_damp  index 0.1
variable buffer_zlo       index 65.0
variable buffer_damp      index 0.05
variable push_zlo         index 40.0
variable push_zhi         index 48.0
variable receive_zlo      index 52.0
variable receive_zhi      index 60.0
variable initial_vlo      index 0.0
variable initial_vhi      index 0.4

# Segment 0 creates the system. A resumed segment restores box, atoms,
# velocities, static groups, and wall tether anchors from the previous
# segment's restart file and does not repeat equilibration or the initial
# ramp. Everything below this line is redefined identically on both paths.
if             "${resume} == 1" then "read_restart ${restart_file}" &
               else "include init_md.in"

neighbor       0.3 bin
neigh_modify   delay 0 every 1 check yes
comm_modify    vel yes

pair_style     lj/cut 2.5
pair_coeff     1 1 1.0 1.0 2.5
pair_modify    shift yes

compute        thermal md_fluid temp/profile 1 0 0 z ${profile_bins}

fix            integrate md_fluid nve
fix            thermostat md_fluid langevin ${temperature} ${temperature} &
               ${thermostat_damp} $(92847+v_seed) zero yes
fix_modify     thermostat temp thermal
fix            integrate_wall md_wall_mobile nve
fix            thermostat_wall md_wall_mobile langevin ${temperature} ${temperature} &
               ${wall_thermostat_damp} $(81937+v_seed) zero yes
fix            tether_wall md_wall_mobile spring/self ${wall_spring}
fix            thermostat_wall_fluid md_wall_fluid langevin ${temperature} ${temperature} &
               ${wall_fluid_damp} $(38129+v_seed) zero yes
fix_modify     thermostat_wall_fluid temp thermal
fix            hold_wall md_wall_core setforce 0.0 0.0 0.0
fix            bounds all wall/reflect zlo EDGE zhi EDGE units box

# MD pushes from the lower slab into DPD; DPD pushes from the upper slab into
# the MD receive region. Both pairs map exactly in the shared frame. The
# dynamic group is re-declared on resume because restart files keep group
# names and membership but not the dynamic property.
region         md_push block INF INF INF INF ${push_zlo} ${push_zhi} units box
region         md_receive block INF INF INF INF ${receive_zlo} ${receive_zhi} units box
region         md_outer block INF INF INF INF ${buffer_zlo} ${md_zhi} units box
group          md_outer dynamic md_fluid region md_outer every ${md_every}

timestep       ${md_dt}
thermo         ${thermo_every}
thermo_style   custom step atoms c_thermal ke pe etotal

# Uncoupled equilibration and the initial Couette ramp belong to segment 0.
if             "${resume} == 0" then &
                 "run ${equil_steps}" &
                 "reset_timestep 0" &
                 "velocity md_fluid ramp vx ${initial_vlo} ${initial_vhi} z ${md_zlo} ${md_zhi} sum yes units box"

# The MD domain extends beyond its ownership boundary. Relax that
# non-authoritative overlap toward the fluid-surface Couette stream supplied
# through initial_vlo/initial_vhi so the reflecting zhi boundary cannot
# recirculate spurious shear into the interface.
variable       buffer_fx atom "(v_initial_vlo+(z-v_md_zlo)*(v_initial_vhi-v_initial_vlo)/(v_md_zhi-v_md_zlo)-vx)/v_buffer_damp"
fix            buffer_reservoir md_outer addforce v_buffer_fx 0.0 0.0

if             "${coupling_enabled} == 1" then "include couple_md.in"

run            ${warmup_steps}
if             "${profile_enabled} == 1" then &
                 "compute zbin md_fluid chunk/atom bin/1d z lower ${profile_bin_width} units box" &
                 "fix profile md_fluid ave/chunk ${md_every} ${profile_samples} ${profile_frequency} zbin vx density/number temp norm sample bias thermal adof 3.0 cdof -1.0 file ${profile_file}"

run            ${production_steps}

# A segment that hands over to a relaunch stops on an exchange step and
# writes its restart after that exchange has been applied on both peers.
if             "${checkpoint} == 1" then "write_restart ${restart_out}"
if             "${coupling_enabled} == 1" then "include mui_timing.in"
