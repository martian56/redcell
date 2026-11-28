import asyncio
import time
from dataclasses import dataclass, field

PROFILES = {
    "quiet": {"delay": 3.0, "burst": 1, "backoff_factor": 2.0, "max_delay": 30.0},
    "balanced": {"delay": 0.5, "burst": 3, "backoff_factor": 1.5, "max_delay": 10.0},
    "aggressive": {"delay": 0.1, "burst": 10, "backoff_factor": 1.2, "max_delay": 5.0},
}


@dataclass
class HostBucket:
    tokens: float
    last_refill: float = field(default_factory=time.monotonic)
    delay: float = 0.5


class NoiseGovernor:
    def __init__(self, profile: str = "balanced"):
        cfg = PROFILES.get(profile, PROFILES["balanced"])
        self.profile: str = profile if profile in PROFILES else "balanced"
        self.base_delay: float = cfg["delay"]
        self.burst: int = cfg["burst"]
        self.backoff_factor: float = cfg["backoff_factor"]
        self.max_delay: float = cfg["max_delay"]
        self._buckets: dict[str, HostBucket] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, host: str) -> float:
        async with self._lock:
            bucket = self._buckets.get(host)
            if bucket is None:
                bucket = HostBucket(tokens=float(self.burst), delay=self.base_delay)
                self._buckets[host] = bucket

            now = time.monotonic()
            elapsed = now - bucket.last_refill
            bucket.tokens = min(float(self.burst), bucket.tokens + elapsed / bucket.delay)
            bucket.last_refill = now

            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return 0.0

        wait = bucket.delay
        await asyncio.sleep(wait)
        async with self._lock:
            bucket.tokens = max(0, bucket.tokens - 1.0)
        return wait

    def backoff(self, host: str) -> None:
        bucket = self._buckets.get(host)
        if bucket:
            bucket.delay = min(self.max_delay, bucket.delay * self.backoff_factor)

    def stats(self) -> dict:
        return {
            host: {"delay": b.delay, "tokens": b.tokens}
            for host, b in self._buckets.items()
        }
