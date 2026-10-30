#mui basic try MD couple with DPD
# example_couette_wide: example_couette with three changes (REALLOCATION.md,
# Status 2026-10-29): the MD box replicated 5 x 5 to the DPD box's width
# (1,275,000 atoms), MD exchanging every step (nevery 1; in.dpd's step is
# 0.1/tratio to match), and one rank layer in z (processors * * 1).

variable  lratio    equal  9.64
variable  vratio    equal  0.0018
variable  tratio    equal  1
variable  xlo       equal  0.0
variable  xhi       equal  10.0
variable  ylo       equal  0.0
variable  yhi       equal  10.0
variable  zlo       equal  0.0
variable  zhi       equal  40.0
variable den equal 1.06
variable npar equal round((${xhi}-${xlo})*(${yhi}-${ylo})*(${zhi}-${zlo})*${den})
variable nevery   equal 1
variable cutr    equal 10
variable dt   equal 0.1
variable delta equal 0

dimension 3
units real
boundary p p f

atom_style full
processors * * 1
read_data cellnew.data
replicate 5 5 1
#read_restart md.50000restart
#reset_timestep 0

neighbor 2.0 bin
neigh_modify delay 0 every 1 check yes page 500000 one 50000

bond_style harmonic
angle_style harmonic

comm_modify vel yes

region pregion block INF INF INF INF 30.0 36.0 units box
region fregion block INF INF INF INF 38.0 40.0 units box

region slab1 block INF INF INF INF 10.0 20.0 units box
region slab2 block INF INF INF INF 20.0 30.0 units box
region slab3 block INF INF INF INF 30.0 40.0 units box
region slab4 block INF INF INF INF 40.0 INF units box

group oxygen type 1
region add block INF INF INF INF INF 10.0 units box

group slab1 dynamic all region slab1 every 100
group slab2 dynamic all region slab2 every 100
group slab3 dynamic all region slab3 every 100
group slab4 dynamic all region slab4 every 100


group solid region add
group haha subtract all solid

compute newT1 slab1 temp/partial 0 1 1 
compute newT2 slab2 temp/partial 0 1 1 
compute newT3 slab3 temp/partial 0 1 1 
compute newT4 slab4 temp/partial 0 1 1 

velocity haha create 300.0 12345
#velocity haha create 300.0 12345 dist gaussian temp mobile
#newton on

pair_style hybrid/overlay  lj/cut/coul/cut 10.0 dpd/tstat 300.0 300.0 5.0 23432
#kspace_style ewald 1.0e-4

#pair_style lj/cut 10.0
#pair_coeff * *  1.0 1.0
pair_coeff * * lj/cut/coul/cut 0.0 0.0
pair_coeff 1 1 lj/cut/coul/cut  0.1521 3.1507
pair_coeff 2 2 lj/cut/coul/cut  0.0460 0.4000
pair_coeff 1 2 lj/cut/coul/cut  0.0836 1.7753
pair_coeff * * dpd/tstat 320 3.0

bond_coeff * 0.0 0.0
bond_coeff 1 500.0 0.96

angle_coeff * 0.0 0.0
angle_coeff 1 55.0 104.5

minimize 0 0 200 200
min_style sd
reset_timestep 0

fix 1 haha nve
velocity solid set 0.0 0.0 0.0 units box 

fix 5 all wall/reflect zlo EDGE zhi EDGE units box
fix 8 solid setforce 0.0 0.0 0.0

#variable        gx    equal  0.0005
#variable        fx atom mass*${gx}
#fix             reverce_periodic haha addforce v_fx 0.0 0.0

fix couple all mui mpi://md/interface pregion fregion ${nevery} &
    scale 1.0 1.0 1.0 exchange velocity velocity x &
    mode mean radius ${cutr}


compute cc1 all chunk/atom bin/1d z lower 5.0 units box
compute mychunk all vcm/chunk cc1
fix out all ave/chunk 100 10 1000 cc1 vx norm sample file v_md.out 
# fix density haha ave/chunk 100 10 1000 cc1 density/mass density/number norm sample file mddensity.out
# fix temp all ave/time 100 10 1000 c_newT1 c_newT2 c_newT3 c_newT4 file mdtemp.out

#dump temperature all custom 1000 dump.out c_newT  
timestep ${dt}

thermo 100
#thermo_modify temp mobile
thermo_modify lost warn
dump mydump all atom 10000 md.lammpstrj
#restart 10000 md.*restart
run 100000
