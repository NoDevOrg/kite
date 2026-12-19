#ifndef KITE_CMEMORY_H
#define KITE_CMEMORY_H

#include <stddef.h>

/// Bytes the allocator has handed out and not yet had back, or 0 on platforms without a way to ask.
size_t kite_heap_bytes_in_use(void);

#endif
