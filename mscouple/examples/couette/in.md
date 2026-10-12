# Lower, atomistic quarter of the shared Couette channel: user-style script.
# A plain LAMMPS script: no resume branch, include or checkpoint; under
# `python -m mscouple` the manager handles segmentation and relaunch.

variable equil_steps      index 2000
variable warmup_steps     index 0
variable production_steps index 6000
variable md_every         index 10
variable thermo_every     index 500
variable profile_samples  index 100
variable profile_frequency index 1000
variable profile_bins     index 20
variable profile_bin_width index 2.0
variable profile_file     index velocity_md.out
variable seed             index 0
variable sample_radius    index 3.0
variable coupling_mode    index atom
variable velocity_relax   index 0.10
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
variable wall_fluid_zhi   index 4.0
variable wall_fluid_damp  index 0.1
variable buffer_zlo       index 25.0
variable buffer_damp      index 0.05
variable push_zlo         index 20.0
variable push_zhi         index 24.0
variable receive_zlo      index 26.0
variable receive_zhi      index 30.0
variable initial_vlo      index -0.0208333333333333
variable initial_vhi      index 0.395833333333333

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

velocity       md_fluid create ${temperature} $(4928459+v_seed) mom yes rot no dist gaussian
velocity       md_wall_mobile create ${temperature} $(718291+v_seed) mom yes rot no dist gaussian
velocity       md_wall_core set 0.0 0.0 0.0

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
region         md_push block INF INF INF INF ${push_zlo} ${push_zhi} units box
region         md_receive block INF INF INF INF ${receive_zlo} ${receive_zhi} units box
region         md_outer block INF INF INF INF ${buffer_zlo} ${md_zhi} units box
group          md_outer dynamic md_fluid region md_outer every ${md_every}
timestep       ${md_dt}
thermo         ${thermo_every}
thermo_style   custom step atoms c_thermal ke pe etotal

# uncoupled equilibration, then the initial linear profile
run            ${equil_steps}
reset_timestep 0
velocity       md_fluid ramp vx ${initial_vlo} ${initial_vhi} z ${md_zlo} ${md_zhi} sum yes units box

variable       buffer_fx atom "(v_initial_vlo+(z-v_md_zlo)*(v_initial_vhi-v_initial_vlo)/(v_md_zhi-v_md_zlo)-vx)/v_buffer_damp"
fix            buffer_reservoir md_outer addforce v_buffer_fx 0.0 0.0

# the coupling: one line; the manager adds its telemetry and manifest keywords
fix            couple md_fluid mui/multiscale mpi://md/interface &
               md_push md_receive ${md_every} &
               scale 1.0 1.0 1.0 exchange velocity velocity x &
               mode ${coupling_mode} radius ${sample_radius} &
               relax ${velocity_relax} 0.0

run            ${warmup_steps}
compute        zbin md_fluid chunk/atom bin/1d z lower ${profile_bin_width} units box
fix            profile md_fluid ave/chunk ${md_every} ${profile_samples} ${profile_frequency} zbin vx density/number temp norm sample bias thermal adof 3.0 cdof -1.0 file ${profile_file}
run            ${production_steps}

print "MUI_TIMING exchanges=$(f_couple[1]:%.0f) push=$(f_couple[2]:%.9g) commit=$(f_couple[3]:%.9g)"
print "MUI_TIMING barrier=$(f_couple[4]:%.9g) fetch=$(f_couple[5]:%.9g) forget=$(f_couple[6]:%.9g)"
