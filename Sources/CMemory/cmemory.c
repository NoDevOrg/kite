#include "cmemory.h"

#if defined(__APPLE__)
#include <malloc/malloc.h>

size_t kite_heap_bytes_in_use(void) {
  malloc_statistics_t stats;
  malloc_zone_statistics(NULL, &stats);
  return stats.size_in_use;
}

#else
// Include a libc header before testing __GLIBC__: glibc's own headers are what define it.
#include <stdlib.h>

#if defined(__GLIBC__)
#include <malloc.h>

// mallinfo2 needs glibc 2.33. Swift's Glibc module doesn't expose it, hence this C file.
size_t kite_heap_bytes_in_use(void) {
  struct mallinfo2 info = mallinfo2();
  return info.uordblks + info.hblkhd;
}

#else

size_t kite_heap_bytes_in_use(void) { return 0; }

#endif
#endif
