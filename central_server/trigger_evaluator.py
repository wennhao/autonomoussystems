FALLBACK_INTERVAL = 1.0  # seconds; re-check at least this often (1 Hz fallback)


class TriggerEvaluator:
    """Decides whether a planning cycle should run this tick.

    Triggers: the operator changed the pattern, or the fallback interval
    elapsed. There is no lost/recovered trigger — robots never expire, so the
    active set only ever grows, and the 1 Hz fallback re-plans for any newly
    seen robot within one interval. "Robot reached waypoint" is also not a
    trigger here — it is handled downstream by per-robot slot-tolerance gating
    at publish time, which both stops commands to arrived robots and re-issues
    corrective moves to drifting ones on the next cycle.
    """

    def __init__(self, fallback_interval=FALLBACK_INTERVAL):
        self.fallback_interval = fallback_interval
        self._last_pattern_version = None
        self._last_cycle_time = 0.0

    def evaluate(self, active_robots, pattern_version, now):
        """Return a list of human-readable trigger reasons, empty if none fired."""
        reasons = []
        if pattern_version != self._last_pattern_version:
            reasons.append("pattern-change")
        if now - self._last_cycle_time >= self.fallback_interval:
            reasons.append("fallback-1hz")
        return reasons

    def mark_cycle(self, active_robots, pattern_version, now):
        """Record that a cycle ran, so the next evaluate() compares against it."""
        self._last_pattern_version = pattern_version
        self._last_cycle_time = now
