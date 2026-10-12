#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${script_dir}"

cycles="${CYCLES:-4000}"
warmup_cycles="${WARMUP_CYCLES:-10000}"
equil_cycles="${EQUIL_CYCLES:-2000}"
md_ranks="${MD_RANKS:-4}"
dpd_ranks="${DPD_RANKS:-1}"
dpd_device="${DPD_DEVICE:-gpu}"
coupling_mode="${MODE:-atom}"
profiles="${PROFILES:-yes}"
coupling="${COUPLING:-yes}"
peers="${PEERS:-both}"
monitor="${MONITOR:-no}"
monitor_window="${MONITOR_WINDOW:-100}"
# SEED offsets every random seed in both inputs (velocity creation, DPD
# particle placement, Langevin and DPD generators) so independent
# realizations can be generated for statistical acceptance bands.
seed="${SEED:-0}"

md_dt="${MD_TIMESTEP:-0.005}"
dpd_dt="${DPD_TIMESTEP:-$(awk -v t="${DPD_TIME_SCALE:-2.0}" \
    'BEGIN { printf "%.15g", 0.005 / t }')}"
md_every="${MD_EVERY:-10}"
dpd_every="${DPD_EVERY:-10}"
profile_samples="${PROFILE_SAMPLES:-200}"
thermo_cycles="${THERMO_CYCLES:-100}"
sample_radius="${SAMPLE_RADIUS:-3.0}"
velocity_relax="${VRELAX:-0.10}"

shared_height="${SHARED_HEIGHT:-100.0}"
interface_z="${INTERFACE_Z:-25.0}"
wall_velocity="${WALL_VELOCITY:-1.0}"
shared_temperature="${SHARED_TEMPERATURE:-1.0}"
md_number_density="${MD_NUMBER_DENSITY:-${SHARED_DENSITY:-1.0}}"
shared_density="${SHARED_DENSITY:-${md_number_density}}"

dpd_length_scale="${DPD_LENGTH_SCALE:-2.0}"
dpd_time_scale="${DPD_TIME_SCALE:-2.0}"
dpd_mass_scale="${DPD_MASS_SCALE:-2.6666666666666667}"
dpd_conservative="${DPD_CONSERVATIVE:-26.0}"
dpd_dissipative="${DPD_DISSIPATIVE:-4.5}"

# MD owns the reported solution below z=25, but extends to z=40 so that the
# directional coupling slabs are separated from its artificial upper boundary.
md_xlo="${MD_XLO:-0.0}"
md_xhi="${MD_XHI:-20.0}"
md_ylo="${MD_YLO:-0.0}"
md_yhi="${MD_YHI:-20.0}"
md_zlo="${MD_ZLO:-0.0}"
md_zhi="${MD_ZHI:-40.0}"
md_wall_zhi="${MD_WALL_ZHI:-2.0}"
md_wall_core_zhi="${MD_WALL_CORE_ZHI:-0.0}"
md_wall_spring="${MD_WALL_SPRING:-100.0}"
md_wall_thermostat_damp="${MD_WALL_THERMOSTAT_DAMP:-0.5}"
md_wall_fluid_zhi="${MD_WALL_FLUID_ZHI:-4.0}"
md_wall_fluid_damp="${MD_WALL_FLUID_DAMP:-0.1}"
md_push_zlo="${MD_PUSH_ZLO:-20.0}"
md_push_zhi="${MD_PUSH_ZHI:-24.0}"
md_receive_zlo="${MD_RECEIVE_ZLO:-26.0}"
md_receive_zhi="${MD_RECEIVE_ZHI:-30.0}"
md_buffer_zlo="${MD_BUFFER_ZLO:-25.0}"
md_buffer_damp="${MD_BUFFER_DAMP:-0.05}"

# With lscale=2, DPD push [13,15] maps to MD receive [26,30], while
# DPD receive [10,12] maps to MD push [20,24].
dpd_xlo="${DPD_XLO:-0.0}"
dpd_xhi="${DPD_XHI:-10.0}"
dpd_ylo="${DPD_YLO:-0.0}"
dpd_yhi="${DPD_YHI:-10.0}"
dpd_zlo="${DPD_ZLO:-5.0}"
dpd_zhi="${DPD_ZHI:-50.0}"
dpd_wall_zlo="${DPD_WALL_ZLO:-49.0}"
dpd_push_zlo="${DPD_PUSH_ZLO:-13.0}"
dpd_push_zhi="${DPD_PUSH_ZHI:-15.0}"
dpd_receive_zlo="${DPD_RECEIVE_ZLO:-10.0}"
dpd_receive_zhi="${DPD_RECEIVE_ZHI:-12.0}"
dpd_buffer_zhi="${DPD_BUFFER_ZHI:-10.0}"
dpd_buffer_damp="${DPD_BUFFER_DAMP:-0.05}"

# A simple-cubic MD lattice must tile every box length exactly. Otherwise the
# periodic x/y faces can contain almost-overlapping atoms and fail immediately.
md_lattice_info="$(
    awk -v rho="${md_number_density}" \
        -v xlo="${md_xlo}" -v xhi="${md_xhi}" \
        -v ylo="${md_ylo}" -v yhi="${md_yhi}" \
        -v zlo="${md_zlo}" -v zhi="${md_zhi}" '
function abs(x) { return x < 0 ? -x : x }
BEGIN {
  xlen=xhi-xlo; ylen=yhi-ylo; zlen=zhi-zlo
  if (!(rho > 0)) {
    print "MD_NUMBER_DENSITY must be a positive number" > "/dev/stderr"
    exit 2
  }
  if (!(xlen > 0 && ylen > 0 && zlen > 0)) {
    print "MD box lengths must be positive" > "/dev/stderr"
    exit 2
  }
  spacing=rho^(-1.0/3.0)
  nx=xlen/spacing; ny=ylen/spacing; nz=zlen/spacing
  ix=int(nx+0.5); iy=int(ny+0.5); iz=int(nz+0.5)
  tol=1.0e-8
  if (abs(nx-ix) > tol || abs(ny-iy) > tol || abs(nz-iz) > tol) {
    print "MD_NUMBER_DENSITY must make the simple-cubic lattice commensurate with all MD box lengths" > "/dev/stderr"
    print "For the default boxes, try 1.157625 (21 lattice cells per 20 units)" > "/dev/stderr"
    exit 2
  }
  printf "%.15g %.0f %.0f %.0f %.0f", spacing,ix,iy,iz,ix*iy*iz
}')
)"
read -r md_lattice_spacing md_lattice_nx md_lattice_ny md_lattice_nz md_particles \
    <<< "${md_lattice_info}"

for value in "${cycles}" "${md_ranks}" "${dpd_ranks}" "${md_every}" \
             "${dpd_every}" "${profile_samples}" "${thermo_cycles}"; do
    if [[ ! "${value}" =~ ^[1-9][0-9]*$ ]]; then
        echo "Cycle, rank, cadence, profile, and thermo values must be positive integers" >&2
        exit 2
    fi
done
for value in "${warmup_cycles}" "${equil_cycles}" "${seed}"; do
    if [[ ! "${value}" =~ ^[0-9]+$ ]]; then
        echo "WARMUP_CYCLES, EQUIL_CYCLES, and SEED must be non-negative integers" >&2
        exit 2
    fi
done
if [[ ! "${dpd_device}" =~ ^(gpu|cpu)$ ]]; then
    echo "DPD_DEVICE must be gpu or cpu" >&2
    exit 2
fi
if [[ ! "${coupling_mode}" =~ ^(atom|mean)$ ]]; then
    echo "MODE must be atom or mean" >&2
    exit 2
fi
if [[ ! "${profiles}" =~ ^(yes|no)$ ]]; then
    echo "PROFILES must be yes or no" >&2
    exit 2
fi
if [[ ! "${coupling}" =~ ^(yes|no)$ ]]; then
    echo "COUPLING must be yes or no" >&2
    exit 2
fi
if [[ ! "${peers}" =~ ^(md|dpd|both)$ ]]; then
    echo "PEERS must be md, dpd, or both" >&2
    exit 2
fi
if [[ "${coupling}" == yes && "${peers}" != both ]]; then
    echo "COUPLING=yes requires PEERS=both" >&2
    exit 2
fi

total_cycles=$((warmup_cycles + cycles))
if [[ "${profiles}" == yes ]] && (( profile_samples > cycles )); then
    echo "PROFILE_SAMPLES cannot exceed production CYCLES" >&2
    exit 2
fi

# Segment plan. One segment (the default) reproduces the flat single-launch
# layout exactly. Several segments split production into checkpoint/relaunch
# segments under segNN/ so one physical run continues across MPI launches
# (REALLOCATION.md, Step 1). SEGMENT_MD_RANKS lets a later segment use a
# different CPU rank count; the accelerator peer count stays fixed.
IFS=',' read -r -a segment_cycles <<< "${SEGMENT_CYCLES:-${cycles}}"
nseg="${#segment_cycles[@]}"
if [[ -n "${SEGMENT_MD_RANKS:-}" ]]; then
    IFS=',' read -r -a segment_md_ranks <<< "${SEGMENT_MD_RANKS}"
else
    segment_md_ranks=()
    for (( k = 0; k < nseg; k++ )); do segment_md_ranks+=("${md_ranks}"); done
fi
if (( ${#segment_md_ranks[@]} != nseg )); then
    echo "SEGMENT_MD_RANKS must list one rank count per SEGMENT_CYCLES entry" >&2
    exit 2
fi
segment_sum=0
segment_boundary="${warmup_cycles}"
for (( k = 0; k < nseg; k++ )); do
    for value in "${segment_cycles[k]}" "${segment_md_ranks[k]}"; do
        if [[ ! "${value}" =~ ^[1-9][0-9]*$ ]]; then
            echo "SEGMENT_CYCLES and SEGMENT_MD_RANKS entries must be positive integers" >&2
            exit 2
        fi
    done
    segment_sum=$((segment_sum + segment_cycles[k]))
    segment_boundary=$((segment_boundary + segment_cycles[k]))
    # fix ave/chunk blocks sit on absolute multiples of the block length, so a
    # boundary inside a block would drop that block in the resumed segment.
    if [[ "${profiles}" == yes ]] && (( k < nseg - 1 )) && \
       (( segment_boundary % profile_samples != 0 )); then
        echo "Segment boundaries must fall on profile blocks: WARMUP_CYCLES plus cumulative SEGMENT_CYCLES must be a multiple of PROFILE_SAMPLES" >&2
        exit 2
    fi
done
if (( segment_sum != cycles )); then
    echo "SEGMENT_CYCLES must sum to CYCLES (${segment_sum} != ${cycles})" >&2
    exit 2
fi
if (( nseg > 1 )) && [[ "${coupling}" != yes ]]; then
    echo "Segmented runs require COUPLING=yes; the peer manifests verify each boundary" >&2
    exit 2
fi
segment_cycles_csv="$(IFS=','; echo "${segment_cycles[*]}")"
segment_md_ranks_csv="$(IFS=','; echo "${segment_md_ranks[*]}")"

# Closed-loop hooks (REALLOCATION.md, Steps 2 and 3). SEGMENT_DECIDER is a
# command that receives the finished segment and prints the MD rank count for
# the next one; SEGMENT_ACCEPT is a command that receives a finished segment
# directory and exits non-zero to reject it, after which the segment is rerun
# from the previous checkpoint at most SEGMENT_RETRIES times with a revised
# rank count. Both run with this directory as the working directory, so
# relative paths refer to md_dpd_couette/; the strings follow shell quoting
# and the segment directory is appended as the last argument (and exported
# as SEGMENT_DIR). DECIDER_MAX_MD_RANKS is
# the site topology bound: CPU ranks that can share the node with the
# accelerator host rank without evicting it (8 performance cores here).
segment_decider="${SEGMENT_DECIDER:-}"
segment_accept="${SEGMENT_ACCEPT:-}"
segment_retries="${SEGMENT_RETRIES:-1}"
decider_max_md_ranks="${DECIDER_MAX_MD_RANKS:-8}"
for value in "${segment_retries}" "${decider_max_md_ranks}"; do
    if [[ ! "${value}" =~ ^[0-9]+$ ]]; then
        echo "SEGMENT_RETRIES and DECIDER_MAX_MD_RANKS must be non-negative integers" >&2
        exit 2
    fi
done
# Hook strings follow shell quoting (so a quoted glob stays literal for the
# hook to expand) and are split into argument arrays once; the launcher then
# appends its own arguments, quoted, at each call.
accept_cmd=()
decider_cmd=()
if [[ -n "${segment_accept}" ]]; then eval "accept_cmd=(${segment_accept})"; fi
if [[ -n "${segment_decider}" ]]; then eval "decider_cmd=(${segment_decider})"; fi

velocity_scale="$(awk -v l="${dpd_length_scale}" -v t="${dpd_time_scale}" \
    'BEGIN { if (l <= 0 || t <= 0) exit 2; printf "%.15g", l / t }')"
force_scale="$(awk -v m="${dpd_mass_scale}" -v l="${dpd_length_scale}" \
    -v t="${dpd_time_scale}" \
    'BEGIN { if (m <= 0) exit 2; printf "%.15g", m * l / (t * t) }')"
dpd_wall_velocity="$(awk -v u="${wall_velocity}" -v v="${velocity_scale}" \
    'BEGIN { printf "%.15g", u / v }')"
dpd_temperature_default="$(awk -v temp="${shared_temperature}" \
    -v m="${dpd_mass_scale}" -v v="${velocity_scale}" \
    'BEGIN { printf "%.15g", temp / (m * v * v) }')"
dpd_temperature="${DPD_TEMPERATURE:-${dpd_temperature_default}}"
dpd_number_density_default="$(awk -v rho="${shared_density}" \
    -v l="${dpd_length_scale}" -v m="${dpd_mass_scale}" \
    'BEGIN { printf "%.15g", rho * l * l * l / m }')"
dpd_number_density="${DPD_NUMBER_DENSITY:-${dpd_number_density_default}}"
if ! awk -v md="${md_number_density}" -v dpd="${dpd_number_density}" \
    'BEGIN { exit !(md > 0 && dpd > 0) }'; then
    echo "MD_NUMBER_DENSITY and DPD_NUMBER_DENSITY must be positive numbers" >&2
    exit 2
fi


md_profile_bin_width="${MD_PROFILE_BIN_WIDTH:-2.0}"
dpd_profile_bin_width_default="$(awk -v l="${dpd_length_scale}" \
    'BEGIN { printf "%.15g", 2.0 / l }')"
dpd_profile_bin_width="${DPD_PROFILE_BIN_WIDTH:-${dpd_profile_bin_width_default}}"
md_profile_bins="$(awk -v lo="${md_zlo}" -v hi="${md_zhi}" \
    -v w="${md_profile_bin_width}" 'BEGIN { printf "%.0f", (hi-lo)/w }')"
dpd_profile_bins="$(awk -v lo="${dpd_zlo}" -v hi="${dpd_zhi}" \
    -v w="${dpd_profile_bin_width}" 'BEGIN { printf "%.0f", (hi-lo)/w }')"

# Initialize and restrain the overlap reservoirs to the same fluid-surface
# reference shown in the raw velocity plot. The solid layers occupy shared z=[0,2] and
# z=[98,100], so u=z/SHARED_HEIGHT is not the ideal fluid profile.
ideal_lower_surface="${md_wall_zhi}"
ideal_upper_surface="$(awk -v l="${dpd_length_scale}" -v z="${dpd_wall_zlo}" \
    'BEGIN { printf "%.15g", l*z }')"
ideal_fluid_height="$(awk -v lo="${ideal_lower_surface}" -v hi="${ideal_upper_surface}" \
    'BEGIN { if (hi <= lo) exit 2; printf "%.15g", hi-lo }')"
md_initial_vlo="$(awk -v u="${wall_velocity}" -v z="${md_zlo}" \
    -v lo="${ideal_lower_surface}" -v h="${ideal_fluid_height}" \
    'BEGIN { printf "%.15g", u*(z-lo)/h }')"
md_initial_vhi="$(awk -v u="${wall_velocity}" -v z="${md_zhi}" \
    -v lo="${ideal_lower_surface}" -v h="${ideal_fluid_height}" \
    'BEGIN { printf "%.15g", u*(z-lo)/h }')"
dpd_initial_vlo="$(awk -v u="${wall_velocity}" -v l="${dpd_length_scale}" \
    -v z="${dpd_zlo}" -v lo="${ideal_lower_surface}" \
    -v h="${ideal_fluid_height}" -v v="${velocity_scale}" \
    'BEGIN { printf "%.15g", u*(l*z-lo)/(h*v) }')"
dpd_initial_vhi="$(awk -v u="${wall_velocity}" -v l="${dpd_length_scale}" \
    -v z="${dpd_zhi}" -v lo="${ideal_lower_surface}" \
    -v h="${ideal_fluid_height}" -v v="${velocity_scale}" \
    'BEGIN { printf "%.15g", u*(l*z-lo)/(h*v) }')"

md_period="$(awk -v every="${md_every}" -v dt="${md_dt}" \
    'BEGIN { printf "%.15g", every*dt }')"
dpd_period="$(awk -v every="${dpd_every}" -v dt="${dpd_dt}" \
    -v t="${dpd_time_scale}" 'BEGIN { printf "%.15g", every*dt*t }')"

awk -v md_period="${md_period}" -v dpd_period="${dpd_period}" \
    -v l="${dpd_length_scale}" -v h="${shared_height}" \
    -v md_xlo="${md_xlo}" -v md_xhi="${md_xhi}" \
    -v md_ylo="${md_ylo}" -v md_yhi="${md_yhi}" \
    -v md_zlo="${md_zlo}" -v md_zhi="${md_zhi}" \
    -v wall_core="${md_wall_core_zhi}" -v wall_hi="${md_wall_zhi}" \
    -v wall_fluid_hi="${md_wall_fluid_zhi}" \
    -v wall_spring="${md_wall_spring}" \
    -v wall_damp="${md_wall_thermostat_damp}" -v wall_fluid_damp="${md_wall_fluid_damp}" \
    -v md_plo="${md_push_zlo}" -v md_phi="${md_push_zhi}" \
    -v md_rlo="${md_receive_zlo}" -v md_rhi="${md_receive_zhi}" \
    -v md_buffer_zlo="${md_buffer_zlo}" -v md_buffer_damp="${md_buffer_damp}" \
    -v dpd_xlo="${dpd_xlo}" -v dpd_xhi="${dpd_xhi}" \
    -v dpd_ylo="${dpd_ylo}" -v dpd_yhi="${dpd_yhi}" \
    -v dpd_zlo="${dpd_zlo}" -v dpd_zhi="${dpd_zhi}" \
    -v dpd_plo="${dpd_push_zlo}" -v dpd_phi="${dpd_push_zhi}" \
    -v dpd_rlo="${dpd_receive_zlo}" -v dpd_rhi="${dpd_receive_zhi}" \
    -v dpd_buffer_zhi="${dpd_buffer_zhi}" -v dpd_buffer_damp="${dpd_buffer_damp}" \
    -v interface_z="${interface_z}" '
function abs(x) { return x < 0 ? -x : x }
BEGIN {
  tol=1.0e-10
  bad=0
  if (abs(md_period-dpd_period) > tol) {
    print "MD and DPD shared coupling periods differ" > "/dev/stderr"; bad=1
  }
  if (abs((md_xhi-md_xlo)-l*(dpd_xhi-dpd_xlo)) > tol ||
      abs((md_yhi-md_ylo)-l*(dpd_yhi-dpd_ylo)) > tol) {
    print "Mapped MD/DPD cross sections differ" > "/dev/stderr"; bad=1
  }
  if (abs(h-l*dpd_zhi) > tol) {
    print "Mapped DPD upper wall does not equal SHARED_HEIGHT" > "/dev/stderr"; bad=1
  }
  if (abs(md_rlo-l*dpd_plo) > tol || abs(md_rhi-l*dpd_phi) > tol) {
    print "DPD push does not map onto MD receive" > "/dev/stderr"; bad=1
  }
  if (abs(md_plo-l*dpd_rlo) > tol || abs(md_phi-l*dpd_rhi) > tol) {
    print "MD push does not map onto DPD receive" > "/dev/stderr"; bad=1
  }
  if (!(md_zlo <= wall_core && wall_core < wall_hi &&
        wall_hi < wall_fluid_hi && wall_fluid_hi < md_plo)) {
    print "MD wall/core/fluid-layer ordering is invalid" > "/dev/stderr"; bad=1
  }
  if (!(wall_spring > 0 && wall_damp > 0 && wall_fluid_damp > 0)) {
    print "MD wall spring and damping values must be positive" > "/dev/stderr"; bad=1
  }
  if (!(md_zlo <= md_plo && md_plo < md_phi && md_phi < interface_z &&
        interface_z < md_rlo && md_rlo < md_rhi && md_rhi <= md_zhi)) {
    print "MD push/interface/receive ordering is invalid" > "/dev/stderr"; bad=1
  }
  if (!(interface_z <= md_buffer_zlo && md_buffer_zlo <= md_rlo && md_buffer_damp > 0)) {
    print "MD analytic-buffer placement or damping is invalid" > "/dev/stderr"; bad=1
  }
  if (!(dpd_zlo <= dpd_rlo && dpd_rlo < dpd_rhi &&
        dpd_rhi < dpd_plo && dpd_plo < dpd_phi && dpd_phi <= dpd_zhi)) {
    print "DPD receive/push ordering is invalid" > "/dev/stderr"; bad=1
  }
  if (!(dpd_zlo < dpd_buffer_zhi && dpd_buffer_zhi <= dpd_rlo && dpd_buffer_damp > 0)) {
    print "DPD analytic-buffer placement or damping is invalid" > "/dev/stderr"; bad=1
  }
  exit bad
}'
md_steps=$((total_cycles * md_every))
dpd_steps=$((total_cycles * dpd_every))
md_equil_steps=$((equil_cycles * md_every))
dpd_equil_steps=$((equil_cycles * dpd_every))
md_warmup_steps=$((warmup_cycles * md_every))
dpd_warmup_steps=$((warmup_cycles * dpd_every))
md_production_steps=$((cycles * md_every))
dpd_production_steps=$((cycles * dpd_every))
md_profile_frequency=$((md_every * profile_samples))
dpd_profile_frequency=$((dpd_every * profile_samples))
md_thermo_every=$((md_every * thermo_cycles))
dpd_thermo_every=$((dpd_every * thermo_cycles))

if [[ -n "${OUTPUT_DIR:-}" ]]; then
    if [[ "${OUTPUT_DIR}" = /* ]]; then
        output_dir="${OUTPUT_DIR}"
    else
        output_dir="${script_dir}/${OUTPUT_DIR}"
    fi
    mkdir -p "${output_dir}"
    output_dir="$(cd "${output_dir}" && pwd)"
else
    output_dir="${script_dir}"
fi

command -v mpirun >/dev/null || {
    echo "mpirun is required" >&2
    exit 127
}

# Cluster builds put the Kokkos binary in a per-GPU-arch directory and let the
# batch system do the pinning, so the binaries and the launcher flags are
# overridable. The defaults reproduce the local single-box behaviour exactly.
cpu_bin="${CPU_BIN:-${repo_root}/lammps/build/lmp}"
kokkos_bin="${KOKKOS_BIN:-${repo_root}/lammps/build_kk/lmp}"
# LAUNCHER=driver runs each peer through mscouple/driver.py (REALLOCATION.md,
# Step 6) instead of the executables, with the same LAMMPS arguments. It needs
# a Python with the lammps and mpi4py modules; point DRIVER_PYTHON at it.
launcher="${LAUNCHER:-exec}"
driver_python="${DRIVER_PYTHON:-python3}"
driver_script="${repo_root}/mscouple/driver.py"
if [[ ! "${launcher}" =~ ^(exec|driver)$ ]]; then
    echo "LAUNCHER must be exec or driver" >&2
    exit 2
fi
read -r -a mpirun_args <<< "${MPIRUN_ARGS:---bind-to core --map-by slot}"
[[ -x "${cpu_bin}" ]] || {
    echo "Missing CPU executable: ${cpu_bin}" >&2
    exit 127
}

export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export OMP_PROC_BIND="${OMP_PROC_BIND:-spread}"
export OMP_PLACES="${OMP_PLACES:-threads}"

if [[ "${dpd_device}" == gpu ]]; then
    [[ -x "${kokkos_bin}" ]] || {
        echo "Missing Kokkos executable: ${kokkos_bin}" >&2
        exit 127
    }
    command -v nvidia-smi >/dev/null || {
        echo "No NVIDIA runtime found; use DPD_DEVICE=cpu for a CPU test" >&2
        exit 127
    }
    visible_gpus="$(nvidia-smi --list-gpus | wc -l)"
    if (( dpd_ranks > visible_gpus )); then
        echo "DPD_RANKS=${dpd_ranks} exceeds ${visible_gpus} visible GPUs" >&2
        exit 2
    fi
fi

printf 'Couette MD-DPD: ownership MD 0..%s, DPD %s..%s; receive=[%s,%s] push=[%s,%s]\n' \
    "${interface_z}" "${interface_z}" "${shared_height}" \
    "${md_receive_zlo}" "${md_receive_zhi}" "${md_push_zlo}" "${md_push_zhi}"
printf '  cycles: warmup=%s production=%s; shared period=%s; mode=%s; coupling=%s; peers=%s\n' \
    "${warmup_cycles}" "${cycles}" "${md_period}" "${coupling_mode}" \
    "${coupling}" "${peers}"
printf '  DPD map: L=%s T=%s M=%s V=%s F=%s; local wall speed=%s temperature=%s\n' \
    "${dpd_length_scale}" "${dpd_time_scale}" "${dpd_mass_scale}" \
    "${velocity_scale}" "${force_scale}" "${dpd_wall_velocity}" "${dpd_temperature}"
printf '  number density: MD=%s (%s particles; spacing=%s); DPD=%s (%s particles)\n' \
    "${md_number_density}" "${md_particles}" "${md_lattice_spacing}" "${dpd_number_density}"
printf '  ideal fluid profile: surfaces=[%s,%s], height=%s\n' \
    "${ideal_lower_surface}" "${ideal_upper_surface}" "${ideal_fluid_height}"
if (( nseg > 1 )); then
    printf '  segments: production cycles=%s; MD ranks=%s; checkpoint/relaunch between them\n' \
        "${segment_cycles_csv}" "${segment_md_ranks_csv}"
fi
printf '  output: %s\n' "${output_dir}"

printf '%s\n' \
    "case=couette" \
    "device=${dpd_device}" \
    "mode=${coupling_mode}" \
    "coupling=${coupling}" \
    "peers=${peers}" \
    "md_ranks=${md_ranks}" \
    "dpd_ranks=${dpd_ranks}" \
    "profiles=${profiles}" \
    "cycles=${cycles}" \
    "equil_cycles=${equil_cycles}" \
    "warmup_cycles=${warmup_cycles}" \
    "total_cycles=${total_cycles}" \
    "segments=${nseg}" \
    "segment_cycles=${segment_cycles_csv}" \
    "segment_md_ranks=${segment_md_ranks_csv}" \
    "md_steps=${md_steps}" \
    "dpd_steps=${dpd_steps}" \
    "md_equil_steps=${md_equil_steps}" \
    "dpd_equil_steps=${dpd_equil_steps}" \
    "md_warmup_steps=${md_warmup_steps}" \
    "dpd_warmup_steps=${dpd_warmup_steps}" \
    "md_production_steps=${md_production_steps}" \
    "dpd_production_steps=${dpd_production_steps}" \
    "md_dt=${md_dt}" \
    "dpd_dt=${dpd_dt}" \
    "md_every=${md_every}" \
    "dpd_every=${dpd_every}" \
    "coupling_period=${md_period}" \
    "profile_samples=${profile_samples}" \
    "sample_radius=${sample_radius}" \
    "vrelax=${velocity_relax}" \
    "shared_height=${shared_height}" \
    "interface_z=${interface_z}" \
    "wall_velocity=${wall_velocity}" \
    "ideal_lower_surface=${ideal_lower_surface}" \
    "ideal_upper_surface=${ideal_upper_surface}" \
    "ideal_fluid_height=${ideal_fluid_height}" \
    "shared_temperature=${shared_temperature}" \
    "shared_density=${shared_density}" \
    "md_number_density=${md_number_density}" \
    "md_particles=${md_particles}" \
    "md_lattice_spacing=${md_lattice_spacing}" \
    "md_lattice_cells=${md_lattice_nx}x${md_lattice_ny}x${md_lattice_nz}" \
    "dpd_length_scale=${dpd_length_scale}" \
    "dpd_time_scale=${dpd_time_scale}" \
    "dpd_mass_scale=${dpd_mass_scale}" \
    "velocity_scale=${velocity_scale}" \
    "force_scale=${force_scale}" \
    "dpd_temperature=${dpd_temperature}" \
    "dpd_number_density=${dpd_number_density}" \
    "dpd_conservative=${dpd_conservative}" \
    "dpd_dissipative=${dpd_dissipative}" \
    "md_xlo=${md_xlo}" "md_xhi=${md_xhi}" \
    "md_ylo=${md_ylo}" "md_yhi=${md_yhi}" \
    "md_zlo=${md_zlo}" "md_zhi=${md_zhi}" \
    "md_wall_zhi=${md_wall_zhi}" \
    "md_wall_core_zhi=${md_wall_core_zhi}" \
    "md_wall_spring=${md_wall_spring}" \
    "md_wall_thermostat_damp=${md_wall_thermostat_damp}" \
    "md_wall_fluid_zhi=${md_wall_fluid_zhi}" \
    "md_wall_fluid_damp=${md_wall_fluid_damp}" \
    "md_buffer_zlo=${md_buffer_zlo}" \
    "md_buffer_damp=${md_buffer_damp}" \
    "md_push_zlo=${md_push_zlo}" "md_push_zhi=${md_push_zhi}" \
    "md_receive_zlo=${md_receive_zlo}" "md_receive_zhi=${md_receive_zhi}" \
    "dpd_xlo=${dpd_xlo}" "dpd_xhi=${dpd_xhi}" \
    "dpd_ylo=${dpd_ylo}" "dpd_yhi=${dpd_yhi}" \
    "dpd_zlo=${dpd_zlo}" "dpd_zhi=${dpd_zhi}" \
    "dpd_wall_zlo=${dpd_wall_zlo}" \
    "dpd_push_zlo=${dpd_push_zlo}" "dpd_push_zhi=${dpd_push_zhi}" \
    "dpd_receive_zlo=${dpd_receive_zlo}" "dpd_receive_zhi=${dpd_receive_zhi}" \
    "dpd_buffer_zhi=${dpd_buffer_zhi}" \
    "dpd_buffer_damp=${dpd_buffer_damp}" \
    "md_profile_bins=${md_profile_bins}" \
    "md_profile_bin_width=${md_profile_bin_width}" \
    "dpd_profile_bins=${dpd_profile_bins}" \
    "dpd_profile_bin_width=${dpd_profile_bin_width}" \
    "monitor=${monitor}" \
    "monitor_window=${monitor_window}" \
    "seed=${seed}" \
    "launcher=${launcher}" \
    "segment_decider=${segment_decider}" \
    "segment_accept=${segment_accept}" \
    "segment_retries=${segment_retries}" \
    "decider_max_md_ranks=${decider_max_md_ranks}" \
    > "${output_dir}/run-config.txt"

# One JSON line per segment: wall time, rank counts, the shared cycle both
# peers stopped at, exchange counts, and restart sizes. Transition cost is the
# segment wall time minus the LAMMPS loop times in its logs.
segments_log="${output_dir}/segments.jsonl"
: > "${segments_log}"
previous_cycle=-1
previous_dir=""
k=0
attempt=0

while (( k < nseg )); do
    seg_cycles="${segment_cycles[k]}"
    seg_md_ranks="${segment_md_ranks[k]}"
    if (( nseg > 1 )); then
        seg_dir="${output_dir}/seg$(printf '%02d' "${k}")"
        # A rejected attempt is kept beside the segment as evidence; the
        # retry starts from the previous segment's checkpoint.
        if (( attempt > 0 )) && [[ -d "${seg_dir}" ]]; then
            mv "${seg_dir}" "${seg_dir}.rejected${attempt}"
        fi
        mkdir -p "${seg_dir}"
    else
        seg_dir="${output_dir}"
    fi
    if (( k == 0 )); then
        resume=0
        resume_cycle=-1
        md_restart_in=none
        dpd_restart_in=none
        seg_md_equil_steps="${md_equil_steps}"
        seg_dpd_equil_steps="${dpd_equil_steps}"
        seg_md_warmup_steps="${md_warmup_steps}"
        seg_dpd_warmup_steps="${dpd_warmup_steps}"
    else
        resume=1
        resume_cycle="${previous_cycle}"
        md_restart_in="${previous_dir}/md.restart"
        dpd_restart_in="${previous_dir}/dpd.restart"
        seg_md_equil_steps=0
        seg_dpd_equil_steps=0
        seg_md_warmup_steps=0
        seg_dpd_warmup_steps=0
    fi
    if (( k < nseg - 1 )); then
        checkpoint=1
    else
        checkpoint=0
    fi
    seg_md_production_steps=$((seg_cycles * md_every))
    seg_dpd_production_steps=$((seg_cycles * dpd_every))

    if [[ "${launcher}" == driver ]]; then
        md_launch=("${driver_python}" "${driver_script}" --peer md --run-dir "${seg_dir}"
                   --window "${monitor_window}" --)
        dpd_launch_cpu=("${driver_python}" "${driver_script}" --peer dpd --run-dir "${seg_dir}"
                        --window "${monitor_window}" --)
        dpd_launch_gpu=("${driver_python}" "${driver_script}" --peer dpd --run-dir "${seg_dir}"
                        --window "${monitor_window}" --lib kk --)
    else
        md_launch=("${cpu_bin}")
        dpd_launch_cpu=("${cpu_bin}")
        dpd_launch_gpu=("${kokkos_bin}")
    fi
    md_args=(
        -np "${seg_md_ranks}" "${md_launch[@]}"
        -var equil_steps "${seg_md_equil_steps}"
        -var warmup_steps "${seg_md_warmup_steps}"
        -var production_steps "${seg_md_production_steps}"
        -var md_every "${md_every}"
        -var thermo_every "${md_thermo_every}"
        -var profile_enabled "$([[ "${profiles}" == yes ]] && echo 1 || echo 0)"
        -var profile_samples "${profile_samples}"
        -var profile_frequency "${md_profile_frequency}"
        -var profile_bins "${md_profile_bins}"
        -var profile_bin_width "${md_profile_bin_width}"
        -var profile_file "${seg_dir}/velocity_md.out"
        -var coupling_enabled "$([[ "${coupling}" == yes ]] && echo 1 || echo 0)"
        -var sample_radius "${sample_radius}"
        -var coupling_mode "${coupling_mode}"
        -var velocity_relax "${velocity_relax}"
        -var md_dt "${md_dt}"
        -var particle_density "${md_number_density}"
        -var temperature "${shared_temperature}"
        -var thermostat_damp "${MD_THERMOSTAT_DAMP:-1.0}"
        -var md_xlo "${md_xlo}" -var md_xhi "${md_xhi}"
        -var md_ylo "${md_ylo}" -var md_yhi "${md_yhi}"
        -var md_zlo "${md_zlo}" -var md_zhi "${md_zhi}"
        -var wall_zhi "${md_wall_zhi}"
        -var wall_core_zhi "${md_wall_core_zhi}"
        -var wall_spring "${md_wall_spring}"
        -var wall_thermostat_damp "${md_wall_thermostat_damp}"
        -var wall_fluid_zhi "${md_wall_fluid_zhi}"
        -var wall_fluid_damp "${md_wall_fluid_damp}"
        -var buffer_zlo "${md_buffer_zlo}"
        -var buffer_damp "${md_buffer_damp}"
        -var push_zlo "${md_push_zlo}" -var push_zhi "${md_push_zhi}"
        -var receive_zlo "${md_receive_zlo}" -var receive_zhi "${md_receive_zhi}"
        -var initial_vlo "${md_initial_vlo}" -var initial_vhi "${md_initial_vhi}"
        -var monitor_file "$([[ "${monitor}" == yes ]] && echo "${seg_dir}/md_monitor.jsonl" || echo none)"
        -var monitor_window "${monitor_window}"
        -var manifest_file "${seg_dir}/md.manifest.json"
        -var seed "${seed}"
        -var resume "${resume}"
        -var restart_file "${md_restart_in}"
        -var resume_cycle "${resume_cycle}"
        -var checkpoint "${checkpoint}"
        -var restart_out "${seg_dir}/md.restart"
        -log "${seg_dir}/md.log" -in in.md
    )

    dpd_common_args=(
        -var equil_steps "${seg_dpd_equil_steps}"
        -var warmup_steps "${seg_dpd_warmup_steps}"
        -var production_steps "${seg_dpd_production_steps}"
        -var dpd_every "${dpd_every}"
        -var thermo_every "${dpd_thermo_every}"
        -var profile_enabled "$([[ "${profiles}" == yes ]] && echo 1 || echo 0)"
        -var profile_samples "${profile_samples}"
        -var profile_frequency "${dpd_profile_frequency}"
        -var profile_bins "${dpd_profile_bins}"
        -var profile_bin_width "${dpd_profile_bin_width}"
        -var profile_file "${seg_dir}/velocity_dpd.out"
        -var coupling_enabled "$([[ "${coupling}" == yes ]] && echo 1 || echo 0)"
        -var sample_radius "${sample_radius}"
        -var coupling_mode "${coupling_mode}"
        -var velocity_relax "${velocity_relax}"
        -var dpd_dt "${dpd_dt}"
        -var dpd_temperature "${dpd_temperature}"
        -var dpd_number_density "${dpd_number_density}"
        -var dpd_length_scale "${dpd_length_scale}"
        -var dpd_time_scale "${dpd_time_scale}"
        -var dpd_mass_scale "${dpd_mass_scale}"
        -var dpd_conservative "${dpd_conservative}"
        -var dpd_dissipative "${dpd_dissipative}"
        -var dpd_xlo "${dpd_xlo}" -var dpd_xhi "${dpd_xhi}"
        -var dpd_ylo "${dpd_ylo}" -var dpd_yhi "${dpd_yhi}"
        -var dpd_zlo "${dpd_zlo}" -var dpd_zhi "${dpd_zhi}"
        -var wall_zlo "${dpd_wall_zlo}"
        -var push_zlo "${dpd_push_zlo}" -var push_zhi "${dpd_push_zhi}"
        -var receive_zlo "${dpd_receive_zlo}" -var receive_zhi "${dpd_receive_zhi}"
        -var buffer_zhi "${dpd_buffer_zhi}"
        -var buffer_damp "${dpd_buffer_damp}"
        -var wall_velocity "${dpd_wall_velocity}"
        -var monitor_file "$([[ "${monitor}" == yes ]] && echo "${seg_dir}/dpd_monitor.jsonl" || echo none)"
        -var monitor_window "${monitor_window}"
        -var initial_vlo "${dpd_initial_vlo}" -var initial_vhi "${dpd_initial_vhi}"
        -var manifest_file "${seg_dir}/dpd.manifest.json"
        -var seed "${seed}"
        -var resume "${resume}"
        -var restart_file "${dpd_restart_in}"
        -var resume_cycle "${resume_cycle}"
        -var checkpoint "${checkpoint}"
        -var restart_out "${seg_dir}/dpd.restart"
    )

    if [[ "${dpd_device}" == gpu ]]; then
        dpd_args=(
            -np "${dpd_ranks}" "${dpd_launch_gpu[@]}"
            -k on g "${dpd_ranks}" t "${OMP_NUM_THREADS}" -sf kk
            -pk kokkos newton on neigh half
            -var run_style_name verlet/kk
            "${dpd_common_args[@]}"
            -log "${seg_dir}/dpd.log" -in in.dpd
        )
    else
        dpd_args=(
            -np "${dpd_ranks}" "${dpd_launch_cpu[@]}"
            -var run_style_name verlet
            "${dpd_common_args[@]}"
            -log "${seg_dir}/dpd.log" -in in.dpd
        )
    fi

    if (( nseg > 1 )); then
        printf 'Segment %d/%d: MD_RANKS=%s production cycles=%s resume_cycle=%s -> %s\n' \
            "$((k + 1))" "${nseg}" "${seg_md_ranks}" "${seg_cycles}" "${resume_cycle}" "${seg_dir}"
    fi
    seg_start="$(date +%s.%N)"
    if [[ "${peers}" == both ]]; then
        mpirun "${mpirun_args[@]}" \
            "${md_args[@]}" : \
            "${dpd_args[@]}" > "${seg_dir}/coupling.log"
    elif [[ "${peers}" == md ]]; then
        mpirun "${mpirun_args[@]}" \
            "${md_args[@]}" > "${seg_dir}/coupling.log"
    else
        mpirun "${mpirun_args[@]}" \
            "${dpd_args[@]}" > "${seg_dir}/coupling.log"
    fi
    seg_end="$(date +%s.%N)"

    # Verify the boundary from both peer manifests before the next launch and
    # record the segment. A mismatch aborts here; a partial pair of
    # checkpoints is not resumable.
    seg_cycle="$(python3 - "${seg_dir}" "${k}" "${nseg}" "${seg_md_ranks}" \
        "${dpd_ranks}" "${seg_cycles}" "${seg_start}" "${seg_end}" \
        "${segments_log}" "${coupling}" "${attempt}" <<'PY'
import json, os, sys

seg_dir, k, nseg, md_ranks, dpd_ranks, cycles, t0, t1, log, coupling, attempt = sys.argv[1:]
k, nseg = int(k), int(nseg)
record = {
    "segment": k,
    "attempt": int(attempt),
    "dir": seg_dir,
    "md_ranks": int(md_ranks),
    "dpd_ranks": int(dpd_ranks),
    "production_cycles": int(cycles),
    "wall_s": round(float(t1) - float(t0), 3),
}
cycle = -1
if coupling == "yes":
    peers = {}
    for peer in ("md", "dpd"):
        path = os.path.join(seg_dir, f"{peer}.manifest.json")
        if not os.path.exists(path):
            sys.exit(f"segment {k}: missing {path}")
        with open(path) as handle:
            manifest = json.load(handle)
        if manifest["cycle"] != manifest["last_exchange_cycle"]:
            sys.exit(f"segment {k}: {peer} stopped at cycle {manifest['cycle']} "
                     f"but last exchanged at {manifest['last_exchange_cycle']}")
        peers[peer] = manifest
        record[f"{peer}_timestep"] = manifest["timestep"]
        record[f"{peer}_exchanges"] = manifest["exchanges"]
        record[f"{peer}_group_atoms"] = manifest["group_atoms"]
    md, dpd = peers["md"], peers["dpd"]
    if md["cycle"] != dpd["cycle"]:
        sys.exit(f"segment {k}: peers stopped at different cycles "
                 f"(md {md['cycle']}, dpd {dpd['cycle']})")
    if abs(md["coupling_period"] - dpd["coupling_period"]) > 1e-9:
        sys.exit(f"segment {k}: coupling periods differ")
    if md["exchanges"] != dpd["exchanges"]:
        sys.exit(f"segment {k}: exchange counts differ "
                 f"(md {md['exchanges']}, dpd {dpd['exchanges']})")
    cycle = md["cycle"]
    record["cycle_end"] = cycle
    record["shared_time_end"] = md["shared_time"]
if k < nseg - 1:
    for peer in ("md", "dpd"):
        path = os.path.join(seg_dir, f"{peer}.restart")
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            sys.exit(f"segment {k}: missing or empty {path}")
        record[f"{peer}_restart_bytes"] = os.path.getsize(path)
with open(log, "a") as handle:
    handle.write(json.dumps(record) + "\n")
print(cycle)
PY
)"

    # Step 2 hook: physics acceptance of the finished segment. A rejected
    # segment after a boundary is rerun from the previous checkpoint with a
    # revised rank count; a rejected first segment or exhausted retries abort.
    accepted=1
    if [[ -n "${segment_accept}" ]]; then
        if ! SEGMENT_DIR="${seg_dir}" "${accept_cmd[@]}" "${seg_dir}"; then
            accepted=0
        fi
        printf '{"segment": %d, "attempt": %d, "event": "acceptance", "md_ranks": %d, "accepted": %s}\n' \
            "${k}" "${attempt}" "${seg_md_ranks}" "$([[ ${accepted} == 1 ]] && echo true || echo false)" \
            >> "${segments_log}"
    fi
    if (( accepted == 0 )); then
        if (( k == 0 )) || (( attempt >= segment_retries )); then
            echo "Segment ${k} failed the acceptance test with no retry available" >&2
            exit 4
        fi
        attempt=$((attempt + 1))
        remaining=0
        for (( j = k; j < nseg; j++ )); do remaining=$((remaining + segment_cycles[j])); done
        if [[ -n "${segment_decider}" ]]; then
            revised="$("${decider_cmd[@]}" --run-dir "${output_dir}" --segment-dir "${previous_dir}" \
                --current-ranks "${segment_md_ranks[k-1]}" --planned-ranks "${seg_md_ranks}" \
                --rejected "${seg_md_ranks}" --remaining-cycles "${remaining}" \
                --next-index "${k}" --max-ranks "${decider_max_md_ranks}")"
        else
            revised="${segment_md_ranks[k-1]}"
        fi
        if [[ ! "${revised}" =~ ^[1-9][0-9]*$ ]] || (( revised > decider_max_md_ranks )); then
            echo "Invalid revised rank count '${revised}' for segment ${k}" >&2
            exit 4
        fi
        printf 'Segment %d rejected; retrying from the segment %d checkpoint with MD_RANKS=%s\n' \
            "${k}" "$((k - 1))" "${revised}"
        segment_md_ranks[k]="${revised}"
        continue
    fi

    attempt=0
    previous_cycle="${seg_cycle}"
    previous_dir="${seg_dir}"

    # Step 3 hook: the controller picks the next segment's MD rank count from
    # this segment's telemetry. The static plan is the default it overrides.
    if (( k < nseg - 1 )) && [[ -n "${segment_decider}" ]]; then
        remaining=0
        for (( j = k + 1; j < nseg; j++ )); do remaining=$((remaining + segment_cycles[j])); done
        next_ranks="$("${decider_cmd[@]}" --run-dir "${output_dir}" --segment-dir "${seg_dir}" \
            --current-ranks "${seg_md_ranks}" --planned-ranks "${segment_md_ranks[k+1]}" \
            --remaining-cycles "${remaining}" --next-index "$((k + 1))" \
            --max-ranks "${decider_max_md_ranks}")"
        if [[ ! "${next_ranks}" =~ ^[1-9][0-9]*$ ]] || (( next_ranks > decider_max_md_ranks )); then
            echo "Invalid rank count '${next_ranks}' from SEGMENT_DECIDER for segment $((k + 1))" >&2
            exit 4
        fi
        segment_md_ranks[k+1]="${next_ranks}"
    fi
    k=$((k + 1))
done

segment_md_ranks_csv="$(IFS=','; echo "${segment_md_ranks[*]}")"
printf 'segment_md_ranks_final=%s\n' "${segment_md_ranks_csv}" >> "${output_dir}/run-config.txt"
printf 'Completed. Run artifacts are in %s\n' "${output_dir}"
