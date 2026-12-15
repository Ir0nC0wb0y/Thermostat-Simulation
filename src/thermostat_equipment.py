"""Common HVAC runtime and circulation constraints for all thermostat modes."""

from __future__ import annotations

from collections import deque
import math

from .thermostat_control import EquipmentAction, EquipmentStatus


class ThermostatEquipment:
    """Translate requested relay states into equipment-permitted states.

    Relay states: -1=cool, 0=idle, 1=heat, 2=fan-only.
    Time values and simulation timestamps are in minutes. One call represents
    one simulated minute.
    """

    def __init__(
        self,
        min_active_time: float = 0,
        min_inactive_time: float = 0,
        min_fan_time_per_hour: float = 0,
        min_fan_time: float = 0,
        min_heat_cool_changeover_time: float = 0,
        max_cycles_per_hour: int = 0,
        fan_on_delay: float = 0,
        fan_off_delay: float = 0,
    ):
        values = {
            "min_active_time": min_active_time,
            "min_inactive_time": min_inactive_time,
            "min_fan_time_per_hour": min_fan_time_per_hour,
            "min_fan_time": min_fan_time,
            "min_heat_cool_changeover_time": min_heat_cool_changeover_time,
            "fan_on_delay": fan_on_delay,
            "fan_off_delay": fan_off_delay,
        }
        for name, value in values.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite nonnegative number.")
        if min_fan_time_per_hour > 60:
            raise ValueError("min_fan_time_per_hour cannot exceed 60.")
        if min_fan_time > 60:
            raise ValueError("min_fan_time cannot exceed 60.")
        if min_fan_time_per_hour > 0 and min_fan_time <= 0:
            raise ValueError("min_fan_time must be greater than zero when fan circulation is enabled.")
        if isinstance(max_cycles_per_hour, bool) or not isinstance(max_cycles_per_hour, int) or max_cycles_per_hour < 0:
            raise ValueError("max_cycles_per_hour must be a nonnegative integer.")

        self.min_active_time = float(min_active_time)
        self.min_inactive_time = float(min_inactive_time)
        self.min_fan_time_per_hour = float(min_fan_time_per_hour)
        self.min_fan_time = float(min_fan_time)
        self.min_heat_cool_changeover_time = float(min_heat_cool_changeover_time)
        self.max_cycles_per_hour = max_cycles_per_hour
        self.fan_on_delay = float(fan_on_delay)
        self.fan_off_delay = float(fan_off_delay)
        self.pending_active_state: int | None = None
        self.pending_active_started_at: float | None = None

        self.actual_state = 0
        self.active_started_at: float | None = None
        self.inactive_since = 0.0
        self.last_active_ended_at: float | None = None
        self.last_active_mode: int | None = None
        self.fan_history: deque[bool] = deque(maxlen=60)
        self.cycle_starts: deque[float] = deque()
        self.last_minute: float | None = None
        self.last_reason = "initializing"
        self.estop_latched = False
        self.estop_reason: str | None = None
        self.estop_minute: float | None = None

        self._fan_block_remaining = 0.0
        self._next_fan_block_at = 0.0
        self._fan_block_interval = (
            60.0 / math.ceil(self.min_fan_time_per_hour / self.min_fan_time)
            if self.min_fan_time_per_hour > 0 else math.inf
        )

    def _fan_minutes_in_window(self) -> int:
        return sum(self.fan_history)

    def _start_due_fan_block(self, now: float) -> None:
        """Schedule evenly spaced minimum-duration blocks across each hour.

        Conditioning and fan-off-delay runtime count toward the rolling-hour
        requirement. A scheduled block is skipped when the recent fan runtime
        already satisfies the requirement.
        """
        if self.min_fan_time_per_hour <= 0 or now < self._next_fan_block_at:
            return

        # Advance the cadence even when a block is skipped; this prevents a
        # missed slot from turning into a burst of back-to-back circulation.
        while self._next_fan_block_at <= now:
            self._next_fan_block_at += self._fan_block_interval

        fan_minutes = self._fan_minutes_in_window()
        # Account for the sample that will leave the rolling window when the
        # current minute is appended. Otherwise a full window can appear to
        # meet its target one minute before it actually falls below it.
        if len(self.fan_history) == 60 and self.fan_history[0]:
            fan_minutes -= 1
        if fan_minutes < self.min_fan_time_per_hour:
            self._fan_block_remaining = max(
                self._fan_block_remaining, self.min_fan_time
            )

    def _can_start(self, requested_state: int, now: float) -> bool:
        if requested_state not in (-1, 1):
            return False

        if self.last_active_ended_at is not None:
            inactive_elapsed = now - self.last_active_ended_at
            if inactive_elapsed < self.min_inactive_time:
                return False
            if (
                self.last_active_mode is not None
                and requested_state != self.last_active_mode
                and inactive_elapsed < self.min_heat_cool_changeover_time
            ):
                return False

        while self.cycle_starts and now - self.cycle_starts[0] >= 60:
            self.cycle_starts.popleft()
        if self.max_cycles_per_hour > 0 and len(self.cycle_starts) >= self.max_cycles_per_hour:
            return False
        return True

    def get_status(self, current_minute: float) -> EquipmentStatus:
        """Return a read-only snapshot of current state and remaining restrictions."""
        now = float(current_minute)
        if self.actual_state in (-1, 1):
            state_started = self.active_started_at if self.active_started_at is not None else now
            elapsed = max(0.0, now - state_started)
            minimum_runtime_remaining = max(0.0, self.min_active_time - elapsed)
            minimum_off_remaining = 0.0
        else:
            state_started = self.inactive_since
            elapsed = max(0.0, now - state_started)
            minimum_runtime_remaining = 0.0
            minimum_off_remaining = (
                max(0.0, self.min_inactive_time - elapsed)
                if self.last_active_ended_at is not None else 0.0
            )

        changeover_remaining = 0.0
        if self.last_active_ended_at is not None:
            changeover_elapsed = max(0.0, now - self.last_active_ended_at)
            changeover_remaining = max(
                0.0, self.min_heat_cool_changeover_time - changeover_elapsed
            )

        while self.cycle_starts and now - self.cycle_starts[0] >= 60:
            self.cycle_starts.popleft()
        cycles_remaining = (
            max(0, self.max_cycles_per_hour - len(self.cycle_starts))
            if self.max_cycles_per_hour > 0 else 2**31 - 1
        )
        return EquipmentStatus(
            current_state=EquipmentAction(self.actual_state),
            elapsed_time_minutes=elapsed,
            minimum_runtime_remaining_minutes=minimum_runtime_remaining,
            minimum_off_time_remaining_minutes=minimum_off_remaining,
            changeover_remaining_minutes=changeover_remaining,
            cycles_remaining=cycles_remaining,
        )

    def estop(self, reason: str, current_minute: float) -> None:
        """Latch an emergency stop and immediately de-energize all simulated outputs.

        ESTOP intentionally bypasses every ordinary runtime, changeover, fan,
        and cycling restriction. It cannot be reset during this equipment
        manager's lifetime.
        """
        if not reason or not str(reason).strip():
            raise ValueError("ESTOP requires a non-empty reason.")
        if self.estop_latched:
            return
        self.estop_latched = True
        self.estop_reason = str(reason)
        self.estop_minute = float(current_minute)
        self.actual_state = int(EquipmentAction.OFF)
        self.active_started_at = None
        self.pending_active_state = None
        self.pending_active_started_at = None
        self._fan_block_remaining = 0.0
        self.last_reason = f"ESTOP: {self.estop_reason}"
        self.last_minute = float(current_minute)
        self._record_fan(False)

    def apply(self, requested_state: int, current_minute: float) -> int:
        """Apply one requested action and return the resulting equipment state."""
        if self.estop_latched:
            self.actual_state = int(EquipmentAction.OFF)
            self.last_reason = f"ESTOP latched: {self.estop_reason}"
            return self.actual_state
        if requested_state not in (-1, 0, 1, 2):
            raise ValueError("requested_state must be -1, 0, 1, or 2.")
        if self.last_minute is not None and current_minute <= self.last_minute:
            raise ValueError("current_minute must increase on every equipment update.")
        now = float(current_minute)
        self.last_minute = now

        self._start_due_fan_block(now)
        self.last_reason = "request_idle" if requested_state == 0 else "request_accepted"
        current_active = self.actual_state in (-1, 1)
        actual = 0

        if current_active:
            elapsed_active = now - (
                self.active_started_at if self.active_started_at is not None else now
            )
            if requested_state == self.actual_state or elapsed_active < self.min_active_time:
                actual = self.actual_state
                self.last_reason = ("continuing_conditioning" if requested_state == self.actual_state else "minimum_active_time")
            else:
                # End conditioning before any restart, including an opposite
                # mode. Both ordinary off and changeover timers begin at the
                # actual shutdown, not when the thermostat requested it.
                self.last_active_ended_at = now
                self.last_active_mode = self.actual_state
                self.inactive_since = now
                self.active_started_at = None
                actual = 2 if requested_state == 2 else 0
                self.last_reason = (
                    "conditioning_stopped_for_fan" if requested_state == 2
                    else "conditioning_stopped" if requested_state == 0
                    else "changeover_or_restart_pending"
                )

        else:
            if requested_state not in (-1, 1):
                self.pending_active_state = None
                self.pending_active_started_at = None
            if requested_state == 2:
                actual = 2
                self.last_reason = "fan_only_request"
            if requested_state in (-1, 1) and self._can_start(requested_state, now):
                if self.fan_on_delay > 0:
                    if self.pending_active_state != requested_state:
                        self.pending_active_state = requested_state
                        self.pending_active_started_at = now
                    elapsed_pre_fan = now - (self.pending_active_started_at if self.pending_active_started_at is not None else now)
                    if elapsed_pre_fan < self.fan_on_delay:
                        actual = 2
                        self.last_reason = "fan_on_delay"
                    else:
                        actual = requested_state
                        self.active_started_at = now
                        self.cycle_starts.append(now)
                        self.pending_active_state = None
                        self.pending_active_started_at = None
                        self._fan_block_remaining = 0.0
                        self.last_reason = "request_accepted"
                else:
                    actual = requested_state
                    self.active_started_at = now
                    self.cycle_starts.append(now)
                    self._fan_block_remaining = 0.0
                    self.last_reason = "request_accepted"
            elif requested_state in (-1, 1):
                if self.last_active_ended_at is not None:
                    inactive_elapsed = now - self.last_active_ended_at
                    if inactive_elapsed < self.min_heat_cool_changeover_time and self.last_active_mode != requested_state:
                        self.last_reason = "heat_cool_changeover_lockout"
                    elif inactive_elapsed < self.min_inactive_time:
                        self.last_reason = "minimum_inactive_time"
                    elif self.max_cycles_per_hour > 0 and len(self.cycle_starts) >= self.max_cycles_per_hour:
                        self.last_reason = "max_cycles_per_hour"
                else:
                    self.last_reason = "request_blocked"

        if actual == 0:
            overrun_due = (
                self.last_active_ended_at is not None
                and now - self.last_active_ended_at < self.fan_off_delay
            )
            if overrun_due:
                actual = 2
                if requested_state == 0:
                    self.last_reason = "fan_off_delay"
            elif self._fan_block_remaining > 0:
                actual = 2
                if requested_state == 0:
                    self.last_reason = "fan_circulation_block"
                self._fan_block_remaining = max(0.0, self._fan_block_remaining - 1.0)

        self.actual_state = actual
        self._record_fan(actual in (-1, 1, 2))
        return actual

    def _record_fan(self, running: bool) -> None:
        self.fan_history.append(bool(running))
