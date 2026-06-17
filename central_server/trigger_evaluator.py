FALLBACK_INTERVAL = 1.0  # seconds; re-check at least this often (1 Hz fallback)


class TriggerEvaluator:
    """Decides whether a planning cycle should run this tick.

    Triggers (design overview §3.7/§3.8): the active-robot set changed (a robot
    was lost or recovered), the operator changed the pattern, or the fallback
    interval elapsed. "Robot reached waypoint" is *not* a separate trigger here
    — it is handled downstream by per-robot slot-tolerance gating at publish
    time, which both stops commands to arrived robots and re-issues corrective
    moves to drifting ones on the next cycle.
    """

    def __init__(self, fallback_interval=FALLBACK_INTERVAL):
        self.fallback_interval = fallback_interval
        self._last_active_ids = frozenset()
        self._last_pattern_version = None
        self._last_cycle_time = 0.0

    def evaluate(self, active_robots, pattern_version, now):
        """Return a list of human-readable trigger reasons, empty if none fired."""
        active_ids = frozenset(robot.robot_id for robot in active_robots)
        reasons = []

        gained = active_ids - self._last_active_ids
        lost = self._last_active_ids - active_ids
        if gained:
            reasons.append(f"recovered={sorted(gained)}")
        if lost:
            reasons.append(f"lost={sorted(lost)}")
        if pattern_version != self._last_pattern_version:
            reasons.append("pattern-change")
        if now - self._last_cycle_time >= self.fallback_interval:
            reasons.append("fallback-1hz")

        return reasons

    def mark_cycle(self, active_robots, pattern_version, now):
        """Record that a cycle ran, so the next evaluate() compares against it."""
        self._last_active_ids = frozenset(robot.robot_id for robot in active_robots)
        self._last_pattern_version = pattern_version
        self._last_cycle_time = now
