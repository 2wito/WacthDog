# Edge Watchdog Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A server that tracks sensor heartbeats at one junction and decides between `SMART` and `FIXED_TIME`.

**Architecture:** Modular monolith (`telemetry`, `health`, `junction`) with ports & adapters. Live state is in memory and evaluated every second; SQLite holds registry and history.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, pydantic-settings, sqlite3 (stdlib), pytest.

**Spec:** [design](../specs/2026-12-27-edge-watchdog-design.md)

## Global Constraints

- When in doubt: `FIXED_TIME`.
- Durations use monotonic time only. UTC is for storage and display only.
- `domain.py` never imports FastAPI, Pydantic or sqlite3.
- Modules talk through services or ports, never through each other's tables.
- One uvicorn process. Live state changes only on the event loop.
- Tests never call `sleep` to pass time; they use `FakeClock`.
- Thresholds come from `Settings` (spec section 10).
- At the end of every task: add any missing tests, run the full suite, then propose a commit with its message. Commit only after the user approves. The user also approves each task before the next one starts.

Run tests with `.venv\Scripts\python -m pytest`. Each task: write the listed tests, see them fail, implement, see the full suite pass.

## Review Focus

- `sent_at` near year 1 or 9999 with an offset: 422, not a 500 on UTC conversion (Task 7).
- Blank or very long sensor id: 422 (Task 7).
- `NaN` or `Infinity` in `metrics`: 422 (Task 7).
- Two simultaneous registrations of one id: one 201, one 409 (Task 5).
- Sensor deleted and registered again: starts as `UNKNOWN`, no old flapping history (Task 5).

---

### Task 1: Skeleton, settings, `/health`

**Files:** Create `pyproject.toml`, `.gitignore`, `app/__init__.py`, `app/config.py`, `app/main.py`, `tests/unit/test_config.py`, `tests/integration/test_health_endpoint.py`

**Produces:** `Settings` (env prefix `WATCHDOG_`), `create_app(settings: Settings | None = None) -> FastAPI`, module-level `app`.

- [ ] Tests: defaults equal spec section 10; env var overrides a value; zero or negative durations and ratios outside (0, 1] are rejected; `GET /health` returns 200 `{"status": "ok"}`
- [ ] Implement
- [ ] Suite passes, and a real uvicorn process answers `/health`

### Task 2: Clock

**Files:** Create `app/shared/clock.py`, `app/shared/system_clock.py`, `tests/fakes.py`, `tests/unit/test_clock.py`

**Produces:**
- `Clock(Protocol)`: `monotonic() -> float`, `utc_now() -> datetime`
- `SystemClock`, `FakeClock(start: datetime)` with `advance(seconds)` and `jump_wall(seconds)`
- `ClockAnomaly(detected_at: datetime, jump_seconds: float)`
- `TrustedClock(source: Clock, jump_threshold_s: float)`: also a `Clock`, plus `check() -> ClockAnomaly | None` and `check_against(last_recorded: datetime | None) -> ClockAnomaly | None`

- [ ] Tests: wall jump of +3600 and -3600 seconds leaves `monotonic()` differences and `utc_now()` unaffected; `check()` reports each jump once; a 2.0 second change is adopted, more than 2.0 is rejected; `utc_now()` never goes back after a small negative correction; result is UTC-aware; `check_against` reports a start time earlier than the last record
- [ ] Implement: keep `offset = wall - monotonic` from the previous check; add small changes to the trusted offset, discard large ones; clamp output to the last returned value

### Task 3: Health domain

**Files:** Create `app/shared/status.py`, `app/modules/health/domain.py`, `tests/unit/test_health_domain.py`

**Produces:**
- `ReportedStatus`: `OK`, `FAULT` (shared, used by telemetry too)
- `SensorState`: `UNKNOWN`, `FAULTY`, `FLAPPING`, `STALE`, `ONLINE`
- `HealthPolicy(stale_after_s, flap_window_s, flap_transitions)`
- `SensorHealth(policy)`: `record_heartbeat(now: float, status: ReportedStatus) -> None`, `evaluate(now: float) -> SensorState`

- [ ] Tests: never heard is `UNKNOWN`; exactly 5.0 s is `ONLINE`, 5.1 s is `STALE`; first heartbeat is not a transition; two gaps give 4 transitions and `FLAPPING`; same result with and without `evaluate` calls during the gaps; leaves `FLAPPING` when the window clears; fresh `FAULT` is `FAULTY`, old `FAULT` is `STALE`; next `OK` clears `FAULTY`
- [ ] Implement: a disconnect is stamped `last_seen + stale_after_s`, once per gap

### Task 3b: Edge cases, alerts and rate limit

**Files:** `app/shared/validation.py`, `app/shared/sliding_window.py`, `app/shared/status.py`, `app/modules/alerts/domain.py`, `app/modules/telemetry/rate_limit.py`, and their unit tests

**Produces:**
- `Fault(code: FaultCode, message: str)`, `resolve_fault(status, code: str | None, message: str | None) -> Fault | None`
- `SensorHealth.record_heartbeat(...) -> bool`: `False` means a newer heartbeat was already recorded
- `Alert` with `needs_attention`; `AlertBook(clear_after_s, open_alerts=())`: `observe(sensor_id, fault, now, at) -> list[Alert]`, `acknowledge(alert_id, at) -> Alert`, `forget(sensor_id, at) -> list[Alert]`, `open_alerts()`; `AlertNotFound`
- `HeartbeatRateLimiter(limit, window_s)`: `try_acquire(sensor_id, now) -> float` (seconds to wait, 0 if allowed), `forget(sensor_id)`

- [x] Tests and implementation

### Task 4: Junction domain

**Files:** Create `app/modules/junction/domain.py`, `tests/unit/test_junction_domain.py`

**Produces:**
- `Mode`: `SMART`, `FIXED_TIME`; `Reason`: the seven values in spec section 6
- `SensorView(sensor_id: str, is_critical: bool, healthy: bool)`
- `JunctionPolicy(emergency_unhealthy_ratio, recovery_healthy_ratio, recovery_hold_s, max_evaluation_gap_s)`; pass `decision_valid_for_s` as the last one
- `Decision(mode: Mode, reason: Reason, unhealthy_sensor_ids: tuple[str, ...])`
- `JunctionController(policy)`: `evaluate(sensors: Sequence[SensorView], now: float) -> Decision`

Reason in `FIXED_TIME`: an active emergency cause wins, in spec order; otherwise `STARTUP` before the first `SMART`, `RECOVERING` after it. Reason in `SMART` is `HEALTHY`.

- [ ] Tests: no sensors; starts `FIXED_TIME`; becomes `SMART` at 60 s, not 59.9 s; 3 of 10 regular failures stay `SMART`; one critical failure is immediate; 5 of 10 is an emergency; a dip below 70% resets the 60 s; an unhealthy critical sensor blocks recovery; 60% healthy keeps the current mode
- [ ] Implement

### Task 5: Telemetry and application services

**Files:** Create `domain.py`, `ports.py`, `service.py` in `app/modules/telemetry/`; `ports.py`, `service.py` in `app/modules/health/` and `app/modules/junction/`; `tests/unit/test_services.py`; extend `tests/fakes.py`

**Produces:**
- `Sensor(id: str, type: str, is_critical: bool)`, `Heartbeat(sensor_id, received_at, status, sent_at, metrics)`
- `SensorAlreadyExists`, `SensorNotFound`, `StorageUnavailable`
- Ports (sync): `SensorRepository.add/remove/list_all`, `HeartbeatRepository.add/delete_before`, `TransitionRepository.add`, `DecisionRepository.add/list_recent(limit)`, `ClockAnomalyRepository.add`
- `HealthService`: `track(sensor_id)`, `untrack(sensor_id)`, `record_heartbeat(sensor_id, status)`, `evaluate_all() -> dict[str, SensorState]`
- `TelemetryService` (async): `load()`, `register(sensor)`, `remove(sensor_id)`, `ingest(sensor_id, status, sent_at, metrics) -> Heartbeat`, `sensors() -> list[Sensor]`
- `JunctionService`: `async evaluate() -> Decision`, `current() -> Decision`, `async history(limit) -> list`

- [ ] Tests: register, duplicate, remove, unknown sensor; `load()` restores sensors as `UNKNOWN`; heartbeat storage failure still updates health; registration storage failure leaves memory unchanged; decision is stored only when mode changes and a storage failure does not block it; `current()` returns `WATCHDOG_STALLED` after more than 3 s without `evaluate()`; both Task 5 Review Focus lines
- [ ] Tests for alerts: `ingest` passes `resolve_fault` output to health (as status) and to `AlertBook`; a heartbeat rejected by health is not passed to alerts; acknowledging leaves the sensor `FAULTY`; acknowledging an alert that was just resolved returns it unchanged from storage; a storage failure does not lose an in-memory acknowledgement; removing a sensor clears its alerts and rate limit
- [ ] Tests for rate limit: unknown sensor is checked first; excess raises `RateLimited(retry_after_s)`
- [ ] Also add `AlertService` and `AlertRepository.save/list_open/get`
- [ ] No `await` between reading the clock and updating live state, so a heartbeat and an evaluation cannot interleave
- [ ] Implement: repository writes run through `asyncio.to_thread`; an `asyncio.Lock` covers register and remove

**As built (use these in later tasks):**
- `HistoryWriter` (`app/shared/history_writer.py`): `submit(operation, *args)`, `start()`, `async flush()`, `async stop(timeout_s)`, `is_healthy`, `lost_writes`. All history writes go through it.
- `TelemetryService.ingest`, `HealthService.evaluate`, `JunctionService.evaluate/current` and `AlertService.acknowledge` are sync, so they cannot interleave on the event loop.
- `Heartbeat` holds `fault: Fault | None` instead of a status. `Sensor` validates its id against `SENSOR_ID_PATTERN`.
- An alert that resolved recently can still be acknowledged from memory (last 100), so `AlertRepository` needs only `save` and `list_open`.
- `HeartbeatRepository.delete_before` and `ClockAnomalyRepository` are added in Task 6 and used in Task 8.

### Task 6: SQLite adapters

**Files:** Create `app/shared/database.py`, `adapters/sqlite_repo.py` in each module, `tests/integration/test_sqlite.py`

**Produces:** `Database(path: str)` with WAL, a versioned schema (no foreign keys: history outlives sensors) and a lock around one shared connection; `Sqlite*Repository` for each port. `sqlite3.Error` becomes `StorageUnavailable`.

- [ ] Tests: sensors and history survive closing and reopening the file; timestamps return UTC-aware; duplicate id raises `SensorAlreadyExists`; `delete_before` removes only older heartbeats; closed DB raises `StorageUnavailable`; deleting a sensor keeps its history
- [ ] Implement

**As built:** `AlertService.load(sensor_ids)` runs after `TelemetryService.load()`. The clock check at startup uses the later of `last_recorded_at()` from the heartbeat and decision repositories, so no repository reads another module's tables. `JunctionService.history(limit)` accepts 1 to 1000. Limits on metrics and sensor type are in `telemetry/domain.py`.

### Task 7: REST API

**Files:** Create `adapters/api.py` in telemetry, health and junction; `app/container.py`; modify `app/main.py`; `tests/integration/test_api.py`

**Produces:** the endpoints in spec section 8; `Container(settings: Settings, clock: Clock)` with the services and `async start()/stop()`; `create_app(settings=None, clock=None)`.

- [ ] Tests: status codes 201, 202, 204, 404, 409, 422 and 503; naive `sent_at` rejected, `+02:00` stored as UTC; decision response has `mode`, `reason`, `unhealthy_sensor_ids`, `decided_at`, `valid_for_seconds`; the three Task 7 Review Focus lines; 429 has `Retry-After`; alerts can be listed and acknowledged, also twice; every endpoint is `async def` (a sync one would run in a thread and race with live state); every endpoint has a response model
- [ ] Implement

**As built:** run with `uvicorn app.main:create_app --factory`; there is no module-level `app`. API keys are in `app/shared/api_security.py`, and tests get valid settings from `tests.fakes.make_settings`. Each module has `create_router(service, keys)`. `/health` stays public, so Task 8 must not put sensor details in it.

### Task 8: Watchdog loop

**Files:** Create `app/watchdog/runner.py`, `tests/integration/test_watchdog.py`; modify `app/container.py`, `app/main.py`

**Produces:** `WatchdogRunner` with `async tick()`, `start()`, `async stop()`. A tick checks the clock, evaluates sensors and junction, stores changes, and purges heartbeats older than 7 days once an hour. `/health` reports loop age, DB status and clock anomaly count, with `status` `ok` or `degraded`.

- [ ] Tests: silence moves the junction to `FIXED_TIME` through ticks alone; an exception in one tick does not stop the next; a one-hour clock jump does not change mode and is recorded; a stalled loop shows `degraded` and `FIXED_TIME`; shutdown leaves no running task
- [ ] Implement

**As built:** `WatchdogRunner.tick()` is sync and evaluates the junction before anything else. In E2E tests, move `FakeClock` and call `tick()` on the server's event loop, as `Server.run` does in `tests/integration/test_watchdog.py`.

### Task 9: Simulator, E2E, README

**Files:** Create `scripts/simulator.py`, `tests/e2e/test_failure_scenarios.py`, `README.md`

- [ ] E2E over HTTP with `FakeClock`: 10 sensors, one critical. Healthy for 60 s is `SMART`; 3 regular failures stay `SMART`; critical failure is `FIXED_TIME`; recovery after 60 s
- [ ] Simulator with scenarios `healthy`, `disconnect`, `critical`, `flapping`, `fault` against a running server
- [ ] README: setup, run, tests, architecture, demo
- [ ] Run the demo against a real server
