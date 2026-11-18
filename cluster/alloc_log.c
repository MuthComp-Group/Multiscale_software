/* LD_PRELOAD library of the E3 diagnostics of 2026-11-18 (cluster/e3.sh, runs plain_alloc and
   plain_mmap): records where the lmp executable's per-atom arrays lie, which it has no other way
   to report. Every realloc of at least 64 KiB appends "size address" to alloc.<pid>.txt in the
   working directory. LAMMPS creates its per-atom arrays for one atom (Atom::create_avec) and grows
   them with realloc when read_data sizes them (Memory::srealloc), so at 16,384 atoms per process
   x, v and f are the first three reallocs of 393,216 bytes, in that order. The library allocates
   nothing itself (a stack buffer, open and write) and passes every call to glibc's own realloc,
   hooks included, so the process's heap is laid out as without it.

   Build: gcc -O2 -shared -fPIC -o alloc_log.so alloc_log.c */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

extern void *__libc_realloc(void *ptr, size_t size);

static int log_fd = -1;

void *realloc(void *ptr, size_t size)
{
  void *out = __libc_realloc(ptr, size);
  if (out != NULL && size >= 65536) {
    char buf[96];
    int n;
    if (log_fd < 0) {
      n = snprintf(buf, sizeof buf, "alloc.%ld.txt", (long) getpid());
      if (n > 0 && n < (int) sizeof buf) log_fd = open(buf, O_WRONLY | O_CREAT | O_APPEND, 0644);
    }
    if (log_fd >= 0) {
      n = snprintf(buf, sizeof buf, "%zu %lu\n", size, (unsigned long) out);
      if (n > 0 && n < (int) sizeof buf) {
        ssize_t written = write(log_fd, buf, (size_t) n);
        (void) written;
      }
    }
  }
  return out;
}
