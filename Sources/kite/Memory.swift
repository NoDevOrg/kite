import CMemory

/// Bytes the program is holding. ARC frees values as soon as the last reference goes, so this
/// tracks live data, not garbage waiting for a collector.
func heapBytesInUse() -> Int {
  Int(kite_heap_bytes_in_use())
}
