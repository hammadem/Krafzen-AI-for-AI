"""Conservative protection against starting full-signature ClamAV in tiny containers."""
from pathlib import Path

MIN_LOCAL_SCANNER_MEMORY = 3 * 1024**3
LIMIT_FILES = (
    "/sys/fs/cgroup/memory.max",
    "/sys/fs/cgroup/memory/memory.limit_in_bytes",
)

def container_memory_limit():
    limits=[]
    for name in LIMIT_FILES:
        try:
            value=Path(name).read_text().strip()
            if value.isdecimal():
                number=int(value)
                # cgroup v1 uses a huge sentinel for unlimited memory.
                if 0<number<2**60:
                    limits.append(number)
        except OSError:
            continue
    return min(limits) if limits else None

def local_scanner_capacity_insufficient():
    limit=container_memory_limit()
    return limit is not None and limit < MIN_LOCAL_SCANNER_MEMORY
