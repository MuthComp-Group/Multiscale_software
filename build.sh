


cmake   -S lammps/cmake -B lammps/build_kk \
        -D PKG_KOKKOS=on \
        -D PKG_MOLECULE=on \
        -D PKG_DPD-BASIC=on \
        -D LAMMPS_EXCEPTIONS=on \
        -D CMAKE_BUILD_TYPE=Release \
        -D Kokkos_ENABLE_CUDA=ON \
        -D Kokkos_ARCH_ADA89=ON \
        -D Kokkos_ENABLE_OPENMP=ON \
        -D CMAKE_CXX_COMPILER="$(pwd)/lammps/lib/kokkos/bin/nvcc_wrapper"

cmake --build lammps/build_kk -j "$(nproc)"

cmake   -S lammps/cmake -B lammps/build\
        -D PKG_MOLECULE=on \
        -D PKG_DPD-BASIC=on \
        -D LAMMPS_EXCEPTIONS=on \
        -D CMAKE_BUILD_TYPE=Release \
        -D CMAKE_CXX_COMPILER=mpicxx

cmake --build lammps/build -j "$(nproc)"
