#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${script_dir}"

cycles="${CYCLES:-4000}"
equil_cycles="${EQUIL_CYCLES:-2000}"
md_ranks="${MD_RANKS:-1}"
dpd_ranks="${DPD_RANKS:-1}"
dpd_device="${DPD_DEVICE:-gpu}"
coupling_mode="${MODE:-atom}"
profiles="${PROFILES:-yes}"
coupling="${COUPLING:-yes}"
peers="${PEERS:-both}"
monitor="${MONITOR:-no}"
monitor_window="${MONITOR_WINDOW:-100}"

md_dt="${MD_TIMESTEP:-0.005}"
md_every="${MD_EVERY:-10}"
dpd_every="${DPD_EVERY:-10}"
profile_samples="${PROFILE_SAMPLES:-200}"
thermo_cycles="${THERMO_CYCLES:-100}"
sample_radius="${SAMPLE_RADIUS:-3.0}"
velocity_relax="${VRELAX:-1.0}"

shared_height="${SHARED_HEIGHT:-100.0}"
interface_z="${INTERFACE_Z:-25.0}"
body_force="${BODY_FORCE:-0.002}"
fluid_viscosity="${FLUID_VISCOSITY:-0.7155}"
shared_temperature="${SHARED_TEMPERATURE:-1.0}"
md_number_density="${MD_NUMBER_DENSITY:-${SHARED_DENSITY:-1.0}}"
shared_density="${SHARED_DENSITY:-${md_number_density}}"

dpd_length_scale="${DPD_LENGTH_SCALE:-2.0}"
dpd_time_scale="${DPD_TIME_SCALE:-2.0}"
dpd_mass_scale="${DPD_MASS_SCALE:-2.6666666666666667}"
dpd_conservative="${DPD_CONSERVATIVE:-26.0}"
dpd_dissipative="${DPD_DISSIPATIVE:-4.5}"
dpd_dt="$(awk -v dt="${md_dt}" -v t="${dpd_time_scale}" \
          -v dpd_every="${dpd_every}" -v md_every="${md_every}" \
    'BEGIN { printf "%.15g", dt/t * md_every/dpd_every }')"
dpd_dt="${DPD_TIMESTEP:-${dpd_dt}}"

# Both walls are stationary; the driving control is a shared body force plus a
# nominal reservoir viscosity, unlike Couette's wall-speed boundary condition.
# The lower wall keeps the same layered no-slip treatment Couette already used
# for its (already stationary) MD-side wall.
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
md_wall_fluid_zhi="${MD_WALL_FLUID_ZHI:-3.5}"
md_wall_fluid_damp="${MD_WALL_FLUID_DAMP:-0.1}"
md_push_zlo="${MD_PUSH_ZLO:-20.0}"
md_push_zhi="${MD_PUSH_ZHI:-24.0}"
md_receive_zlo="${MD_RECEIVE_ZLO:-26.0}"
md_receive_zhi="${MD_RECEIVE_ZHI:-30.0}"
md_buffer_zlo="${MD_BUFFER_ZLO:-25.0}"
md_buffer_damp="${MD_BUFFER_DAMP:-0.05}"

# With lscale=2, DPD push [13,15] maps to MD receive [26,30], while
# DPD receive [10,12] maps to MD push [20,24]. The upper wall (DPD-local
# [49,50]) is a stationary one-local-unit layer, not a moving driver.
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
for value in "${equil_cycles}"; do
    if [[ ! "${value}" =~ ^[0-9]+$ ]]; then
        echo "EQUIL_CYCLES must be non-negative integers" >&2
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
if ! awk -v v="${fluid_viscosity}" -v f="${body_force}" 'BEGIN {
  number="^[-+]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][-+]?[0-9]+)?$"
  exit !(v > 0 && f ~ number)
}'; then
    echo "FLUID_VISCOSITY must be positive and BODY_FORCE must be numeric" >&2
    exit 2
fi

total_cycles=$((equil_cycles + cycles))
if [[ "${profiles}" == yes ]] && (( profile_samples > cycles )); then
    echo "PROFILE_SAMPLES cannot exceed production CYCLES" >&2
    exit 2
fi

velocity_scale="$(awk -v l="${dpd_length_scale}" -v t="${dpd_time_scale}" \
    'BEGIN { if (l <= 0 || t <= 0) exit 2; printf "%.15g", l / t }')"
force_scale="$(awk -v m="${dpd_mass_scale}" -v l="${dpd_length_scale}" \
    -v t="${dpd_time_scale}" \
    'BEGIN { if (m <= 0) exit 2; printf "%.15g", m * l / (t * t) }')"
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
dpd_particles="$(awk -v rho="${dpd_number_density}" \
    -v xlo="${dpd_xlo}" -v xhi="${dpd_xhi}" \
    -v ylo="${dpd_ylo}" -v yhi="${dpd_yhi}" \
    -v zlo="${dpd_zlo}" -v zhi="${dpd_zhi}" \
    'BEGIN { printf "%.0f", rho*(xhi-xlo)*(yhi-ylo)*(zhi-zlo) }')"

# BODY_FORCE is the shared acceleration (and MD force because m_MD=1). A DPD
# particle represents mass M=dpd_mass_scale, so F_local=(M*F_shared)/force_scale.
dpd_body_force="$(awk -v force="${body_force}" -v m="${dpd_mass_scale}" \
    -v fs="${force_scale}" 'BEGIN { printf "%.15g", force*m/fs }')"

md_profile_bin_width="${MD_PROFILE_BIN_WIDTH:-2.0}"
dpd_profile_bin_width_default="$(awk -v l="${dpd_length_scale}" \
    'BEGIN { printf "%.15g", 2.0 / l }')"
dpd_profile_bin_width="${DPD_PROFILE_BIN_WIDTH:-${dpd_profile_bin_width_default}}"
md_profile_bins="$(awk -v lo="${md_zlo}" -v hi="${md_zhi}" \
    -v w="${md_profile_bin_width}" 'BEGIN { printf "%.0f", (hi-lo)/w }')"
dpd_profile_bins="$(awk -v lo="${dpd_zlo}" -v hi="${dpd_zhi}" \
    -v w="${dpd_profile_bin_width}" 'BEGIN { printf "%.0f", (hi-lo)/w }')"

# The analytic reservoir/initial-condition target is the steady planar
# Poiseuille solution u(z)=(f/2*nu)*(z-lo)*(hi-z) between the fluid-facing wall
# surfaces. Unlike Couette's linear profile, this shape genuinely depends on
# viscosity, so FLUID_VISCOSITY is a documented nominal estimate (a plausible
# LJ value near the liquid state point), not a calibrated constitutive input:
# it only sizes the reservoir/initial condition, not the coupled dynamics.
ideal_lower_surface="${md_wall_zhi}"
ideal_upper_surface="$(awk -v l="${dpd_length_scale}" -v z="${dpd_wall_zlo}" \
    'BEGIN { printf "%.15g", l*z }')"
ideal_fluid_height="$(awk -v lo="${ideal_lower_surface}" -v hi="${ideal_upper_surface}" \
    'BEGIN { if (hi <= lo) exit 2; printf "%.15g", hi-lo }')"
parabola_coeff="$(awk -v f="${body_force}" -v nu="${fluid_viscosity}" \
    'BEGIN { printf "%.15g", f/(2.0*nu) }')"
dpd_parabola_coeff="$(awk -v c="${parabola_coeff}" -v v="${velocity_scale}" \
    'BEGIN { printf "%.15g", c/v }')"
ideal_peak_velocity="$(awk -v c="${parabola_coeff}" -v h="${ideal_fluid_height}" \
    'BEGIN { printf "%.15g", c*(h/2.0)*(h/2.0) }')"
ideal_peak_z="$(awk -v lo="${ideal_lower_surface}" -v h="${ideal_fluid_height}" \
    'BEGIN { printf "%.15g", lo+h/2.0 }')"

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
md_production_steps=$((cycles * md_every))
dpd_production_steps=$((cycles * dpd_every))
md_profile_frequency=$((md_every * profile_samples))
dpd_profile_frequency=$((dpd_every * profile_samples))
md_thermo_every=$((md_every * thermo_cycles))
dpd_thermo_every=$((dpd_every * thermo_cycles))
drive_enabled="$(awk -v f="${body_force}" \
    'BEGIN { print (f == 0.0) ? 0 : 1 }')"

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

cpu_bin="${repo_root}/lammps/build/lmp"
kokkos_bin="${repo_root}/lammps/build_kk/lmp"
[[ -x "${cpu_bin}" ]] || {
    echo "Missing CPU executable: ${cpu_bin}" >&2
    exit 127
}

export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export OMP_PROC_BIND="${OMP_PROC_BIND:-spread}"
export OMP_PLACES="${OMP_PLACES:-threads}"

md_args=(
    -np "${md_ranks}" "${cpu_bin}"
    -var equil_steps "${md_equil_steps}"
    -var production_steps "${md_production_steps}"
    -var md_every "${md_every}"
    -var thermo_every "${md_thermo_every}"
    -var profile_enabled "$([[ "${profiles}" == yes ]] && echo 1 || echo 0)"
    -var profile_samples "${profile_samples}"
    -var profile_frequency "${md_profile_frequency}"
    -var profile_bins "${md_profile_bins}"
    -var profile_bin_width "${md_profile_bin_width}"
    -var profile_file "${output_dir}/velocity_md.out"
    -var coupling_enabled "$([[ "${coupling}" == yes ]] && echo 1 || echo 0)"
    -var drive_enabled "${drive_enabled}"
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
    -var body_force "${body_force}"
    -var parabola_coeff "${parabola_coeff}"
    -var surface_lo "${ideal_lower_surface}" -var surface_hi "${ideal_upper_surface}"
    -var monitor_file "$([[ "${monitor}" == yes ]] && echo "${output_dir}/md_monitor.jsonl" || echo none)"
    -var monitor_window "${monitor_window}"
    -log "${output_dir}/md.log" -in in.md
)

dpd_common_args=(
    -var equil_steps "${dpd_equil_steps}"
    -var production_steps "${dpd_production_steps}"
    -var dpd_every "${dpd_every}"
    -var thermo_every "${dpd_thermo_every}"
    -var profile_enabled "$([[ "${profiles}" == yes ]] && echo 1 || echo 0)"
    -var profile_samples "${profile_samples}"
    -var profile_frequency "${dpd_profile_frequency}"
    -var profile_bins "${dpd_profile_bins}"
    -var profile_bin_width "${dpd_profile_bin_width}"
    -var profile_file "${output_dir}/velocity_dpd.out"
    -var coupling_enabled "$([[ "${coupling}" == yes ]] && echo 1 || echo 0)"
    -var drive_enabled "${drive_enabled}"
    -var sample_radius "${sample_radius}"
    -var coupling_mode "${coupling_mode}"
    -var velocity_relax "${velocity_relax}"
    -var dpd_dt "${dpd_dt}"
    -var dpd_temperature "${dpd_temperature}"
    -var particle_density "${dpd_number_density}"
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
    -var dpd_body_force "${dpd_body_force}"
    -var dpd_parabola_coeff "${dpd_parabola_coeff}"
    -var surface_lo "${ideal_lower_surface}" -var surface_hi "${ideal_upper_surface}"
    -var monitor_file "$([[ "${monitor}" == yes ]] && echo "${output_dir}/dpd_monitor.jsonl" || echo none)"
    -var monitor_window "${monitor_window}"
)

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
    dpd_args=(
        -np "${dpd_ranks}" "${kokkos_bin}"
        -k on g "${dpd_ranks}" t "${OMP_NUM_THREADS}" -sf kk
        -pk kokkos newton on neigh half
        -var run_style_name verlet/kk
        "${dpd_common_args[@]}"
        -log "${output_dir}/dpd.log" -in in.dpd
    )
else
    dpd_args=(
        -np "${dpd_ranks}" "${cpu_bin}"
        -var run_style_name verlet
        "${dpd_common_args[@]}"
        -log "${output_dir}/dpd.log" -in in.dpd
    )
fi

printf 'Poiseuille MD-DPD: ownership MD 0..%s, DPD %s..%s; receive=[%s,%s] push=[%s,%s]\n' \
    "${interface_z}" "${interface_z}" "${shared_height}" \
    "${md_receive_zlo}" "${md_receive_zhi}" "${md_push_zlo}" "${md_push_zhi}"
printf '  cycles: equil=%s production=%s; shared period=%s; mode=%s; coupling=%s; peers=%s\n' \
    "${equil_cycles}" "${cycles}" "${md_period}" "${coupling_mode}" \
    "${coupling}" "${peers}"
printf '  DPD map: L=%s T=%s M=%s V=%s F=%s; local body force=%s temperature=%s\n' \
    "${dpd_length_scale}" "${dpd_time_scale}" "${dpd_mass_scale}" \
    "${velocity_scale}" "${force_scale}" "${dpd_body_force}" "${dpd_temperature}"
printf '  number density: MD=%s (%s particles; spacing=%s); DPD=%s (%s particles)\n' \
    "${md_number_density}" "${md_particles}" "${md_lattice_spacing}" \
    "${dpd_number_density}" "${dpd_particles}"
printf '  ideal parabolic profile: surfaces=[%s,%s], height=%s, nu=%s, peak~%s at z~%s\n' \
    "${ideal_lower_surface}" "${ideal_upper_surface}" "${ideal_fluid_height}" \
    "${fluid_viscosity}" "${ideal_peak_velocity}" "${ideal_peak_z}"
printf '  output: %s\n' "${output_dir}"

printf '%s\n' \
    "case=poiseuille" \
    "device=${dpd_device}" \
    "mode=${coupling_mode}" \
    "coupling=${coupling}" \
    "peers=${peers}" \
    "md_ranks=${md_ranks}" \
    "dpd_ranks=${dpd_ranks}" \
    "profiles=${profiles}" \
    "cycles=${cycles}" \
    "equil_cycles=${equil_cycles}" \
    "total_cycles=${total_cycles}" \
    "md_steps=${md_steps}" \
    "dpd_steps=${dpd_steps}" \
    "md_equil_steps=${md_equil_steps}" \
    "dpd_equil_steps=${dpd_equil_steps}" \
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
    "body_force=${body_force}" \
    "fluid_viscosity=${fluid_viscosity}" \
    "parabola_coeff=${parabola_coeff}" \
    "ideal_lower_surface=${ideal_lower_surface}" \
    "ideal_upper_surface=${ideal_upper_surface}" \
    "ideal_fluid_height=${ideal_fluid_height}" \
    "ideal_peak_velocity=${ideal_peak_velocity}" \
    "ideal_peak_z=${ideal_peak_z}" \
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
    "dpd_body_force=${dpd_body_force}" \
    "dpd_temperature=${dpd_temperature}" \
    "dpd_number_density=${dpd_number_density}" \
    "dpd_particles=${dpd_particles}" \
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
    > "${output_dir}/run-config.txt"

if [[ "${peers}" == both ]]; then
    mpirun --bind-to core --map-by slot \
        "${md_args[@]}" : \
        "${dpd_args[@]}" > "${output_dir}/coupling.log"
elif [[ "${peers}" == md ]]; then
    mpirun --bind-to core --map-by slot \
        "${md_args[@]}" > "${output_dir}/coupling.log"
else
    mpirun --bind-to core --map-by slot \
        "${dpd_args[@]}" > "${output_dir}/coupling.log"
fi

printf 'Completed. Run artifacts are in %s\n' "${output_dir}"
