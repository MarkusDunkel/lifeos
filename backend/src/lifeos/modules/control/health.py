"""Traffic lights, computed from the catalog and the recorded runs at request time.

Fixed rules, no AI: a process is red when its last run failed, a precondition is missing
or its last success is older than its deadline; yellow when it is getting late or was
skipped for an unusual reason. Datasets inherit the worst light of the processes that
write them (or of the nodes they are derived from).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from lifeos.core.times import parse_iso as _parse
from lifeos.modules.control.catalog import (
    EXTERNAL,
    HOST,
    MANUAL,
    MOVED,
    PC,
    SERVER,
    Catalog,
    Process,
)
from lifeos.modules.control.checks import Check
from lifeos.modules.control.trust import actionable_trust

OFF, OK, WARN, FAIL = "off", "ok", "warn", "fail"
RANK = {OFF: 0, OK: 1, WARN: 2, FAIL: 3}
WORKER_STALE = 10 * 60  # no sign of life for this long: the worker is down
LONG_RUN = 3 * 3600  # a job running longer than this is worth a look
FAILED = ("error", "conflict")


def worst(levels: list[str], default: str = OFF) -> str:
    return max(levels, key=RANK.__getitem__, default=default)


def ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} min"
    if seconds < 36 * 3600:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} days"


@dataclass
class ProcessHealth:
    id: str
    label: str
    where: str
    trigger: str
    enabled: bool
    level: str
    reason: str
    description: str = ""
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    status: str | None = None
    message: str = ""
    last_run: str | None = None
    last_success: str | None = None
    history: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    run_path: str | None = None
    can_request: bool = False  # a worker job: "run now" queues it for the worker
    hint: str = ""
    mirror: bool = False
    foundation: bool = False
    second_order: bool = False
    reacts_to: list[str] = field(default_factory=list)
    reaction: str = ""
    ai: list[dict] = field(default_factory=list)  # agents (model, billing, runs today)
    app: dict | None = None  # PC tasks: the app commit they ran on vs. the server's
    running_since: str | None = None  # worker jobs: the run going on right now
    ref: str = ""  # the global id, e.g. ``P-30``
    moved_to: str = ""  # shown in control room v2 now (its process there); no light here


@dataclass
class Sources:
    """Everything the evaluation reads; the router and the worker fill it."""

    jobs: dict[str, dict] = field(default_factory=dict)  # state/jobs.json
    pc: dict[str, dict] = field(default_factory=dict)  # state/pc-jobs.json
    manual: dict[str, str | None] = field(default_factory=dict)  # process → last run
    worker: dict | None = None  # state/worker.json: the worker's heartbeat, what it runs
    deployer: str | None = None  # last heartbeat of the host deployer
    server_version: str | None = None  # app commit the server runs (from that heartbeat)
    branch_head: str | None = None  # newest commit of the deploy branch (from that heartbeat)
    checks: dict[str, Check] = field(default_factory=dict)
    system_checks: list[Check] = field(default_factory=list)
    ai: dict[str, list[dict]] = field(default_factory=dict)  # process → agents it calls
    inputs: dict[str, dict] = field(default_factory=dict)  # "<process>:<node>" → new since …
    generators: dict[str, dict] = field(default_factory=dict)  # process → its last run


def evaluate(catalog: Catalog, src: Sources, now: datetime, tz: ZoneInfo) -> dict[str, Any]:
    worker_last = max(
        (d for d in (_parse(e.get("lastRun")) for e in src.jobs.values()) if d), default=None
    )
    beat = src.worker if isinstance(src.worker, dict) else {}
    alive = max((d for d in (worker_last, _parse(beat.get("at"))) if d), default=None)
    worker_age = (now - alive).total_seconds() if alive else None
    running = _running(beat, catalog, now)
    server_jobs = [p for p in catalog.processes if p.where == SERVER and p.enabled]
    worker = _worker_check(worker_age, bool(server_jobs), running)

    processes = [_one(p, src, now, tz, worker, running) for p in catalog.processes]

    by_id = {p.id: p for p in processes}
    nodes = []
    for node in catalog.nodes:
        entry = asdict(node)
        writers = [p for p in processes if node.id in p.outputs and p.enabled]
        if node.kind == "actionable":
            trust = actionable_trust(node, catalog, by_id, src.inputs, src.generators)
            entry |= {"level": trust["level"], "reason": trust["reason"], "trust": trust}
        elif node.kind == "dataset" and node.derived_from:
            entry |= {"level": OK, "reason": ""}  # filled in below, from its parts
        elif node.kind == "dataset" and writers:
            bad = [p.label for p in writers if p.level in (WARN, FAIL)]
            entry |= {"level": worst([p.level for p in writers]),
                      "reason": f"affected by: {', '.join(bad)}" if bad else ""}  # fmt: skip
        elif node.kind == "dataset" and node.local:
            entry |= {"level": OK, "reason": "kept by you"}
        elif node.kind == "dataset":
            entry |= {"level": OFF, "reason": "no process writes it"}
        else:
            entry |= {"level": OK, "reason": ""}
        nodes.append(entry)
    by_node = {n["id"]: n for n in nodes}
    for entry in nodes:
        parts = [by_node[d] for d in entry.get("derived_from") or () if d in by_node]
        if parts:
            bad = [p["label"] for p in parts if p["level"] in (WARN, FAIL)]
            entry |= {"level": worst([p["level"] for p in parts]),
                      "reason": f"affected by: {', '.join(bad)}" if bad else ""}  # fmt: skip

    system = [asdict(worker), *(asdict(c) for c in src.system_checks)]
    active = [p for p in processes if p.enabled]
    levels = [p.level for p in active] + [_check_level(c) for c in [worker, *src.system_checks]]
    counts = {lvl: sum(1 for p in active if p.level == lvl) for lvl in (OK, WARN, FAIL)}
    return {
        "level": worst(levels, OK),
        "counts": counts,
        "checkedAt": now.isoformat(timespec="seconds"),
        "processes": [_camel(asdict(p)) for p in processes],
        "nodes": nodes,
        "system": system,
        "worker": {
            "running": running and {"job": running["job"], "label": running["label"],
                                    "since": running["since"].isoformat(timespec="seconds")},
        },
    }  # fmt: skip


def _camel(d: dict) -> dict:
    def conv(key: str) -> str:
        head, *rest = key.split("_")
        return head + "".join(part.title() for part in rest)

    return {conv(k): v for k, v in d.items()}


def _check_level(check: Check) -> str:
    return OK if check.ok else (WARN if check.ok is None else FAIL)


def _running(beat: dict, catalog: Catalog, now: datetime) -> dict[str, Any] | None:
    """The job the worker runs right now, from its heartbeat: ``{job, label, since, for}``."""
    run = beat.get("running")
    since = _parse(run.get("since")) if isinstance(run, dict) else None
    if since is None or not run.get("job"):
        return None
    job = str(run["job"])
    named = catalog.process(job) or next((p for p in catalog.processes if p.job == job), None)
    return {"job": job, "label": named.label if named else job, "since": since,
            "for": (now - since).total_seconds()}  # fmt: skip


def _worker_check(age: float | None, needed: bool, running: dict | None = None) -> Check:
    if not needed:
        return Check("worker", "Worker", True, "no worker jobs set up")
    if age is None:
        return Check("worker", "Worker", False, "the worker has not run any job yet",
                     fix="COMPOSE_PROFILES=worker docker compose up -d")  # fmt: skip
    if age > WORKER_STALE:
        what = f' (it was busy with "{running["label"]}")' if running else ""
        return Check("worker", "Worker", False, f"no sign of life for {ago(age)}{what}",
                     fix="docker compose logs worker; docker compose up -d worker")  # fmt: skip
    busy = f'busy with "{running["label"]}" for {ago(running["for"])}' if running else ""
    if running and running["for"] > LONG_RUN:
        return Check("worker", "Worker", None, f"{busy}, longer than usual",
                     fix="docker compose logs worker")  # fmt: skip
    if running:
        return Check("worker", "Worker", True, busy)
    return Check("worker", "Worker", True, f"alive {ago(age)} ago")


def _one(
    p: Process, src: Sources, now: datetime, tz: ZoneInfo, worker: Check,
    running: dict | None = None,
) -> ProcessHealth:  # fmt: skip
    entry: dict[str, Any] = {}
    if p.where == SERVER:
        entry = src.jobs.get(p.job or p.id) or {}
    elif p.where in (PC, EXTERNAL):
        entry = src.pc.get(p.id) or {}
    elif p.where == MANUAL:
        last = src.manual.get(p.id)
        entry = {"lastRun": last, "lastSuccess": last, "status": "ok" if last else None}
    elif p.where == HOST:
        entry = {"lastRun": src.deployer, "lastSuccess": src.deployer,
                 "status": "ok" if src.deployer else None}  # fmt: skip

    checks = [src.checks[c] for c in p.checks if c in src.checks]
    health = ProcessHealth(
        p.id, p.label, p.where, p.trigger, p.enabled, OFF, "not set up",
        description=p.description, inputs=list(p.inputs), outputs=list(p.outputs),
        status=entry.get("status"), message=entry.get("message", ""),
        last_run=entry.get("lastRun"), last_success=entry.get("lastSuccess"),
        history=entry.get("history", []), checks=[asdict(c) for c in checks],
        run_path=p.run_path, can_request=p.where == SERVER and p.enabled, hint=p.hint,
        mirror=p.mirror, foundation=p.foundation, second_order=p.second_order,
        reacts_to=list(p.reacts_to), reaction=p.reaction, ai=src.ai.get(p.id, []), ref=p.ref,
    )  # fmt: skip
    if p.where == PC:
        health.app = _pc_app(entry.get("app"), src.server_version, src.branch_head)
    if p.moved_to:  # its contracts in control room v2 say how it is doing
        health.moved_to, health.reason = p.moved_to, MOVED
        return health
    if not p.enabled:
        return health
    if p.where == SERVER and running and running["job"] == (p.job or p.id):
        health.running_since = running["since"].isoformat(timespec="seconds")
    health.level, health.reason = _light(p, entry, checks, now, tz, worker, running)
    app = health.app
    if app and app["ok"] is False and health.level == OK and not _same_code_elsewhere(app):
        health.level = WARN
        health.reason = f"PC app not updated: {app['update']}" + (
            f" (PC at {app['version']}, server at {app['serverVersion']})" if app["behind"] else ""
        )
    return health


def _same_code_elsewhere(app: dict) -> bool:
    """The PC copy sits on another branch (e.g. the next release series) but at exactly the
    commit the server runs: the task runs the deployed code, so there is nothing to warn."""
    return (
        str(app.get("update") or "").startswith("not updated: the app is on ")
        and bool(app.get("version") and app.get("serverVersion"))
        and not app["behind"]
    )


def _same_commit(a: object, b: object) -> bool:
    """Two commit hashes, short or long, name the same commit."""
    return bool(a and b) and (str(a).startswith(str(b)) or str(b).startswith(str(a)))


def _pc_app(app: dict | None, server: str | None, head: str | None = None) -> dict | None:
    """What the PC task reported about its copy of the app; ``behind`` when its commit is
    neither the one the server runs nor the newest of the deploy branch (a push that is not
    deployed yet, e.g. documentation only: the PC has all the server runs and more)."""
    if not isinstance(app, dict):
        return None
    version = app.get("version") or None
    behind = bool(version and server) and not (
        _same_commit(version, server) or _same_commit(version, head)
    )
    return {"version": version, "serverVersion": server, "update": app.get("update") or "",
            "ok": app.get("ok"), "behind": behind}  # fmt: skip


def _light(
    p: Process, entry: dict, checks: list[Check], now: datetime, tz: ZoneInfo, worker: Check,
    running: dict | None = None,
) -> tuple[str, str]:  # fmt: skip
    missing = [c for c in checks if c.ok is False]
    if missing:
        c = missing[0]
        return FAIL, f"{c.label}: {c.message}" + (f" – {c.fix}" if c.fix else "")
    if p.where == SERVER and worker.ok is False:
        return FAIL, f"worker not running ({worker.message})"

    status = entry.get("status")
    message = entry.get("message", "")
    if status in FAILED:
        return FAIL, f"last run failed: {message}" if message else "last run failed"

    level, reason = _timed(p, entry, now, tz)
    # The worker runs one job at a time. A process that was fine when the current run began
    # is only waiting for it (or is that run): no alarm for that.
    waits = p.where == SERVER and running and level in (WARN, FAIL)
    if waits and _timed(p, entry, running["since"], tz)[0] == OK:
        lasting = ago(running["for"])
        if running["job"] == (p.job or p.id):
            return OK, f"running for {lasting}"
        return WARN, f'waiting: the worker is busy with "{running["label"]}" (for {lasting})'
    return level, reason


def _timed(p: Process, entry: dict, now: datetime, tz: ZoneInfo) -> tuple[str, str]:
    """The light by time alone: is the last success recent enough at ``now``?"""
    status = entry.get("status")
    message = entry.get("message", "")
    success = _parse(entry.get("lastSuccess"))
    last_run = _parse(entry.get("lastRun"))

    if p.daily_at:
        hours, minutes = (int(x) for x in p.daily_at.split(":"))
        local = now.astimezone(tz)
        slot = datetime.combine(local.date(), time(hours, minutes), tzinfo=tz)
        if slot > local:
            slot -= timedelta(days=1)
        if success and success >= slot:
            return _skipped(p, status, message) or (
                OK,
                f"up to date (last success {_when(success, tz)})",
            )
        overdue = (now - slot).total_seconds()
        if p.fail_after and overdue > p.fail_after:
            return FAIL, f"no successful run since {_when(slot, tz)}"
        if p.warn_after and overdue > p.warn_after:
            return WARN, f"due since {_when(slot, tz)}, not done yet"
        return OK, f"due at {_when(slot, tz)}"

    if success is None:
        if last_run is None:
            if p.where == MANUAL and not p.warn_after:
                return OK, "not used yet"  # on demand, no deadline
            if p.where == MANUAL:
                return WARN, "never run"
            return WARN, "has not run yet"
        if p.where == PC and status == "skipped":
            return WARN, f"skipped: {message}" if message else "skipped"
        return FAIL, "never succeeded"
    finished = _parse(entry.get("lastFinished"))
    if finished and last_run and success == last_run and finished > success:
        success = finished  # the last success ended then: a long run is not an old one
    age = (now - success).total_seconds()
    if p.fail_after and age > p.fail_after:
        return FAIL, f"last success {ago(age)} ago (deadline {ago(p.fail_after)})"
    if p.warn_after and age > p.warn_after:
        return WARN, f"last success {ago(age)} ago"
    return _skipped(p, status, message) or (OK, f"last success {ago(age)} ago")


def _skipped(p: Process, status: str | None, message: str) -> tuple[str, str] | None:
    if status != "skipped" or p.where == PC:
        return None
    if any(message.startswith(q) for q in p.quiet_skips):
        return None
    return WARN, f"skipped: {message}" if message else "skipped"


def _when(dt: datetime, tz: ZoneInfo) -> str:
    local = dt.astimezone(tz)
    return local.strftime("%a %H:%M")
