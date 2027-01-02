# =============================================================================
# FILE: src/core/model_rules.py
# PURPOSE:
#   The administrator decides which model answers (#437, ADR-045 decision 9).
#   An organisation can answer everything with one model, for example the one
#   trained on its own data, so that answers stay consistent.
#
#   A rule has:
#
#     choice         any     people and applications choose any model that is
#                            served. This is the start.
#                    listed  they choose among the models of the rule.
#                    fixed   the one model of the rule answers every request.
#                    auto    the AI Router chooses for every request, from the
#                            list in its settings (router_policy.py).
#     models         the models of a listed or a fixed rule, by name.
#     default_model  the model when a request names none: a model name, or
#                    "auto" for the router's choice. null, only with "any":
#                    the installation's default (NETTRADES_DEFAULT_MODEL,
#                    else the model of the RPC cluster that is started, else
#                    the one the NODEs have loaded).
#     other_models   what happens to a request that names another model:
#                    refuse       it is refused, with a message that says
#                                 which models to ask for;
#                    use_default  the default model answers. The answer names
#                                 the model that wrote it, and the request's
#                                 record names both, so this is never silent
#                                 (ADR-007).
#     temperature,   when set, every answer is written with them, whatever the
#     seed           request says. null: as the request says.
#
#   There is one rule for the whole organisation, and a workspace can have a
#   rule of its own, which then counts in place of the organisation's: the
#   legal department works with its own model, everybody else with another.
#   Application keys belong to a workspace, so they follow its rule.
#
#   A rule is a limit, not a preference (those are in router_policy.py):
#     - "auto" never stands for a model that a listed rule leaves out;
#     - when an engine fails, another engine with the same model is asked,
#       never another model, unless the rule leaves the choice to "auto";
#     - a new version of a model has its own name and answers only once an
#       administrator has put it into a rule (ADR-039).
#
#   A model that learned from the answers of a workspace's experts answers only the
#   people of that workspace, whatever the rules say (learning.py, ADR-039). It can
#   repeat what it learned, and that it was asked not to is no protection. It is
#   known by its name, so an administrator who gives its file another one takes
#   this away.
#
#   placement.plan() applies the rule, so every request it plans follows it:
#   the inference API, every question of the supervisor graph and its agents
#   to a model (placement.ask), and the administrator's preview.
#
#   Stored in nettrades_infra (migration 0019), with a change record written in
#   the same transaction as each change. Kept in memory and read again every
#   few seconds (placement.refresh), so a request never waits for the database.
#   While the rules can't be read, the last ones stay in force. Before they
#   were read for the first time nothing is answered (expect(), Unknown):
#   there could be a rule. A service without a database has no rules.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from psycopg.rows import dict_row

import router_policy

_logger = logging.getLogger(__name__)

AUTO = router_policy.AUTO
ANY, LISTED, FIXED = "any", "listed", "fixed"
CHOICES = (ANY, LISTED, FIXED, AUTO)
REFUSE, USE_DEFAULT = "refuse", "use_default"
MODELS_MAX = 100
TEMPERATURE_MAX = 2.0
SEED_MAX = 2**31 - 1

# The organisation's rule; the others are named by their workspace.
ORGANISATION = "organisation"

DEFAULTS = {
    "choice": ANY,
    "models": [],
    "default_model": None,
    "other_models": REFUSE,
    "temperature": None,
    "seed": None,
}

# How many models a refusal lists.
_NAMED = 10


class Unknown(Exception):
    """The rules were never read since the service started; ``message`` says
    so, for the caller."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotAllowed(Exception):
    """The rule doesn't allow the model that was asked for; ``message`` is
    for the caller and says what to ask for."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(Exception):
    """There is no such workspace."""


class ChangedMeanwhile(Exception):
    """Somebody changed a rule since the caller read them."""


# -----------------------------------------------------------------------------
# One rule
# -----------------------------------------------------------------------------
def _model(value: Any, what: str) -> str:
    if not isinstance(value, str) or not router_policy.MODEL_NAME.fullmatch(value):
        raise ValueError(f"{what}: a model name is not valid")
    return value


def validate(rule: Any) -> dict:
    """The rule, checked: exactly the known settings, and settings that fit
    together. Raises ValueError with a message for the administrator."""
    if not isinstance(rule, dict) or set(rule) != set(DEFAULTS):
        raise ValueError(f"a rule needs exactly {', '.join(DEFAULTS)}")
    choice = rule["choice"]
    if choice not in CHOICES:
        raise ValueError(f"choice is one of {', '.join(CHOICES)}")
    if rule["other_models"] not in (REFUSE, USE_DEFAULT):
        raise ValueError(f"other_models is {REFUSE} or {USE_DEFAULT}")

    models = rule["models"]
    if not isinstance(models, list) or len(models) > MODELS_MAX:
        raise ValueError(f"models is a list of at most {MODELS_MAX} model names")
    models = [_model(m, "models") for m in models]
    if AUTO in models:
        raise ValueError(f"models can't contain {AUTO!r}: it is not a model")
    if len(set(models)) != len(models):
        raise ValueError("models lists a model twice")
    if choice == FIXED and len(models) != 1:
        raise ValueError("a fixed rule has exactly one model")
    if choice == LISTED and not models:
        raise ValueError("a listed rule needs at least one model")
    if choice in (ANY, AUTO) and models:
        raise ValueError(f"with the choice {choice!r}, models must be empty")

    default = rule["default_model"]
    if default is not None:
        _model(default, "default_model")
    if choice == FIXED:
        if default not in (None, models[0]):
            raise ValueError("the default of a fixed rule is its model")
        default = models[0]
    elif choice == AUTO:
        if default not in (None, AUTO):
            raise ValueError(f"with the choice {AUTO!r}, the default is {AUTO!r}")
        default = AUTO
    elif choice == LISTED and default not in (*models, AUTO):
        raise ValueError(f"default_model must be one of the rule's models, or {AUTO!r}")

    temperature = rule["temperature"]
    if temperature is not None:
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
            raise ValueError("temperature must be a number, or null")
        if not 0 <= temperature <= TEMPERATURE_MAX:  # also refuses NaN
            raise ValueError(f"temperature must be from 0 to {TEMPERATURE_MAX:g}")
        temperature = float(temperature)
    seed = rule["seed"]
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be a whole number, or null")
        if not 0 <= seed <= SEED_MAX:
            raise ValueError(f"seed must be from 0 to {SEED_MAX}")
    return {
        "choice": choice,
        "models": models,
        "default_model": default,
        "other_models": rule["other_models"],
        "temperature": temperature,
        "seed": seed,
    }


def _concrete(*models: Optional[str]) -> Optional[str]:
    """The first of these that is the name of a model, or None."""
    return next((m for m in models if m and m != AUTO), None)


def entries_for(rule: dict, auto_models: Iterable[dict]) -> list[dict]:
    """What "auto" stands for under this rule: the entries of the router's
    list that the rule allows."""
    if rule["choice"] == LISTED:
        allowed = set(rule["models"])
        auto_models = [e for e in auto_models if e["model"] in allowed]
    elif rule["choice"] == FIXED:
        return []
    return [e for e in auto_models if not closed(rule, e["model"])]


def plain(model: Optional[str]) -> str:
    """The name of a model without its folder and the end of its file."""
    return (model or "").rsplit("/", 1)[-1].removesuffix(".gguf")


def closed(rule: dict, model: Optional[str]) -> bool:
    """Whether this model learned from another workspace's experts."""
    return plain(model) in rule.get("closed", ())


def nothing_closed(rule: dict, *models: Optional[str]) -> None:
    """Raises NotAllowed when one of these may not answer this workspace."""
    for model in models:
        if closed(rule, model):
            raise NotAllowed(f"Your workspace can't use the model {model!r}.")


def settings(rule: dict) -> dict:
    """What every answer is written with, whatever the request says."""
    return {k: rule[k] for k in ("temperature", "seed") if rule[k] is not None}


@dataclass(frozen=True)
class Decision:
    """Which model a request gets."""

    model: Optional[str]  # a name, "auto" (then entries has some), or None
    entries: tuple[dict, ...] = ()
    replaced: str = ""  # why not the model that was asked for; "" when it is


def _whose(rule: dict) -> str:
    return "organisation" if rule["scope"] == ORGANISATION else "workspace"


def _refusal(rule: dict, asked: str) -> str:
    whose = _whose(rule)
    if rule["choice"] == AUTO:
        return (
            f"In your {whose} the AI Router chooses the model. Ask for {AUTO!r},"
            " or leave the model out."
        )
    if rule["choice"] == FIXED:
        return (
            f"Your {whose} answers every request with the model"
            f" {rule['models'][0]!r}. Ask for that one, or leave the model out."
        )
    names = ", ".join(rule["models"][:_NAMED])
    more = len(rule["models"]) - _NAMED
    return (
        f"Your {whose} doesn't use the model {asked!r}. Ask for one of these, or"
        f" leave the model out: {names}{f' and {more} more' if more > 0 else ''}."
    )


def decide(
    rule: dict,
    asked: Optional[str],
    auto_models: Iterable[dict],
    installation_default: Optional[str] = None,
) -> Decision:
    """The model for a request that asks for ``asked`` (None: for none).
    Raises NotAllowed."""
    decision = _decide(rule, asked, auto_models, installation_default)
    nothing_closed(rule, decision.model)
    return decision


def _decide(
    rule: dict,
    asked: Optional[str],
    auto_models: Iterable[dict],
    installation_default: Optional[str] = None,
) -> Decision:
    """What the administrator's rule says. "auto" and no name leave the choice open, so they are
    never refused and never count as replaced."""
    entries = entries_for(rule, auto_models)
    choice, default = rule["choice"], rule["default_model"]
    model, replaced = asked or default, ""
    if choice == ANY:
        model = model or installation_default
    elif choice != LISTED or asked not in rule["models"]:
        if asked not in (None, "", AUTO, default):
            if rule["other_models"] == REFUSE:
                raise NotAllowed(_refusal(rule, asked))
            replaced = f"the {_whose(rule)}'s rule doesn't allow {asked!r}"
            model = default
        elif choice == FIXED:
            model = default
    if model != AUTO:
        return Decision(model or None, (), replaced)
    if entries:
        return Decision(AUTO, tuple(entries), replaced)
    # Nothing to choose from: the default, or else the first model allowed.
    model = _concrete(default, *rule["models"])
    if model is None and choice != LISTED:
        model = _concrete(installation_default)
    return Decision(model, (), replaced)


def allowed(rule: dict, served: Iterable[str], auto_models: Iterable[dict]) -> set[str]:
    """The names a caller may ask for now: the served models that the rule
    allows, and "auto" when it stands for one of them."""
    served = {name for name in served if not closed(rule, name)}
    if rule["choice"] in (LISTED, FIXED):
        names = served & set(rule["models"])
    else:
        names = set(served) if rule["choice"] == ANY else set()
    if any(e["model"] in served for e in entries_for(rule, auto_models)):
        names.add(AUTO)
    return names


# -----------------------------------------------------------------------------
# In memory
# -----------------------------------------------------------------------------
class Rules:
    """All rules as read at one moment. Each rule holds its scope."""

    __slots__ = ("organisation", "workspaces")

    def __init__(self, organisation: dict, workspaces: Optional[dict] = None):
        self.organisation = organisation
        self.workspaces: dict[str, dict] = workspaces or {}

    def of(self, workspace_id: Optional[str]) -> dict:
        """The rule for a request from this workspace."""
        return self.workspaces.get(workspace_id or "", self.organisation)


# No rule was made: everyone chooses.
OPEN = {**DEFAULTS, "scope": ORGANISATION}
# The models that learned from a workspace's experts, and whose. Names are only
# added (migration 0085), so a slow read can't take one away.
_learned: dict[str, str] = {}
_rules: Optional[Rules] = Rules(OPEN)
_as_of = 0.0  # time.monotonic(): when the read or the change of it began
_readable = True


def expect() -> None:
    """The service has a database: nothing is known until it was read."""
    global _rules, _as_of, _readable
    _rules, _as_of, _readable = None, 0.0, True


def reset() -> None:
    """Back to no rules: the service stops, or a test starts."""
    global _rules, _as_of, _readable
    _rules, _as_of, _readable = Rules(OPEN), 0.0, True
    _learned.clear()


def rule_for(workspace_id: Optional[str] = None) -> dict:
    """The rule in force for a workspace's requests. Raises Unknown."""
    if _rules is None:
        raise Unknown("the rules for the models can't be read yet")
    rule = _rules.of(workspace_id)
    others = frozenset(name for name, ws in _learned.items() if ws != workspace_id)
    return {**rule, "closed": others} if others else rule


def _remember(rules: Rules, as_of: float) -> None:
    """Use these rules, unless later ones are known already: reads and
    changes can overlap, and a slow read must not undo a change."""
    global _rules, _as_of
    if _rules is None or as_of >= _as_of:
        _rules, _as_of = rules, as_of


async def refresh(pool) -> None:
    """Read the rules again. While they can't be read, the last ones stay in
    force; the first failure and the recovery are logged, not every try."""
    global _readable
    started = time.monotonic()
    try:
        rows = await read(pool)
        _learned.update(await _read_learned(pool))  # before the first rule is known
        _remember(_in_force(rows), started)
    except Exception as e:
        if _readable:
            _logger.error(
                "the rules for the models can't be read, the last ones stay in"
                " force: %s",
                type(e).__name__,
            )
        _readable = False
        return
    if not _readable:
        _logger.info("the rules for the models can be read again")
    _readable = True


def _in_force(rows: Iterable[dict]) -> Rules:
    organisation, workspaces = OPEN, {}
    for row in rows:
        rule = {**{k: row[k] for k in DEFAULTS}, "scope": row["scope"]}
        if row["scope"] == ORGANISATION:
            organisation = rule
        else:
            workspaces[row["scope"]] = rule
    return Rules(organisation, workspaces)


# -----------------------------------------------------------------------------
# Store
# -----------------------------------------------------------------------------
_COLUMNS = (
    "coalesce(r.workspace_id, 'organisation') AS scope, r.choice, r.models,"
    " r.default_model, r.other_models, r.temperature, r.seed, r.changed_by,"
    " r.changed_at"
)


def _workspace(scope: str) -> Optional[str]:
    """The workspace a scope names; None for the organisation."""
    return None if scope == ORGANISATION else scope


async def _select(cur) -> list[dict]:
    await cur.execute(
        f"SELECT {_COLUMNS}, w.name AS workspace_name"
        " FROM nettrades_model_rule r"
        " LEFT JOIN nettrades_workspace w USING (workspace_id)"
        " WHERE w.archived_at IS NULL"
        " ORDER BY r.workspace_id IS NOT NULL, lower(w.name)"
    )
    return await cur.fetchall()


async def _version(cur) -> int:
    """The number of the last change of any rule; 0 before the first."""
    await cur.execute(
        "SELECT coalesce(max(id), 0) AS version FROM nettrades_model_rule_change"
    )
    return (await cur.fetchone())["version"]


async def _overview(cur) -> dict:
    # The version first: a change in between then looks like a later one, and
    # an administrator who works with it is asked to look again.
    version = await _version(cur)
    rules = await _select(cur)
    await cur.execute(
        "SELECT w.workspace_id, w.name FROM nettrades_workspace w"
        " LEFT JOIN nettrades_model_rule r USING (workspace_id)"
        " WHERE w.archived_at IS NULL AND r.id IS NULL"
        " ORDER BY NOT w.is_default, lower(w.name)"
    )
    return {"version": version, "rules": rules, "others": await cur.fetchall()}


async def read(pool) -> list[dict]:
    """The stored rules, the organisation's first, with the names of their
    workspaces and who changed them last. Raises if they can't be read."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            return await _select(cur)


async def _read_learned(pool) -> dict[str, str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT name, workspace_id FROM nettrades_learned_model"
        )
        return dict(await cur.fetchall())


def learned(model: str) -> bool:
    """Whether a model learned from experts, so that not everybody may have it."""
    return closed({"closed": _learned}, model)


async def overview(pool) -> dict:
    """What an administrator's screen needs: the rules (as read() returns
    them), the workspaces without one of their own (others), and the version,
    the number of the last change. Raises if they can't be read."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            return await _overview(cur)


async def _change(
    pool, scope: str, new: Optional[dict], changed_by: str, version: Optional[int]
) -> tuple[bool, dict]:
    """Store ``new`` as the rule of a scope (None: take the rule away) with
    its change record. Returns whether there was a rule before, and the
    overview() after the change, whose rules this process uses from now on.

    Changes are made one after the other, so each one reads back the ones
    before it. Readers don't wait."""
    workspace_id = _workspace(scope)
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "LOCK TABLE nettrades_model_rule IN SHARE ROW EXCLUSIVE MODE"
                )
                started = time.monotonic()
                if version is not None and version != await _version(cur):
                    raise ChangedMeanwhile("somebody changed a rule in the meantime")
                await cur.execute(
                    "DELETE FROM nettrades_model_rule r"
                    " WHERE r.workspace_id IS NOT DISTINCT FROM %s"
                    f" RETURNING {_COLUMNS}",
                    (workspace_id,),
                )
                row = await cur.fetchone()
                previous = {k: row[k] for k in DEFAULTS} if row else None
                if new is not None:
                    await _insert(cur, workspace_id, new, changed_by)
                if previous is not None or new is not None:
                    await cur.execute(
                        "INSERT INTO nettrades_model_rule_change (workspace_id,"
                        " previous, rule, changed_by) VALUES (%s, %s, %s, %s)",
                        (
                            workspace_id,
                            json.dumps(previous) if previous else None,
                            json.dumps(new) if new else None,
                            changed_by,
                        ),
                    )
                now = await _overview(cur)
    _remember(_in_force(now["rules"]), started)
    return previous is not None, now


async def _insert(cur, workspace_id, new: dict, changed_by: str) -> None:
    if workspace_id is not None:
        await cur.execute(
            "SELECT 1 FROM nettrades_workspace"
            " WHERE workspace_id = %s AND archived_at IS NULL",
            (workspace_id,),
        )
        if await cur.fetchone() is None:
            raise NotFound(f"there is no workspace {workspace_id!r}")
    await cur.execute(
        "INSERT INTO nettrades_model_rule (workspace_id, choice, models,"
        " default_model, other_models, temperature, seed, changed_by)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            workspace_id,
            new["choice"],
            json.dumps(new["models"]),
            new["default_model"],
            new["other_models"],
            new["temperature"],
            new["seed"],
            changed_by,
        ),
    )


async def set_rule(
    pool, scope: str, rule: Any, *, changed_by: str, version: Optional[int] = None
) -> dict:
    """Store the rule of the organisation or of a workspace; it applies at
    once here and within seconds at the other replicas. Returns the
    overview() after the change.

    With a version, only if no rule was changed since the overview that has
    it. Raises ValueError for a wrong rule, ChangedMeanwhile, NotFound for an
    unknown workspace and psycopg.Error if it could not be saved; nothing has
    changed then.
    """
    new = validate(rule)
    _was, now = await _change(pool, scope, new, changed_by, version)
    _logger.warning("model rule of %s changed by %s: %s", scope, changed_by, new)
    return now


async def remove_rule(
    pool, scope: str, *, changed_by: str, version: Optional[int] = None
) -> tuple[bool, dict]:
    """Take a rule away: a workspace follows the organisation's again, and in
    the organisation everyone may choose again. Returns whether there was
    one, and the overview() after it. Raises ChangedMeanwhile as set_rule()."""
    was, now = await _change(pool, scope, None, changed_by, version)
    if was:
        _logger.warning("model rule of %s removed by %s", scope, changed_by)
    return was, now


async def changes(pool, limit: int = 50) -> list[dict]:
    """The last changes, the newest first: the rule before and after (None:
    there was none), who made the change and when."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT coalesce(c.workspace_id, 'organisation') AS scope,"
                " w.name AS workspace_name, c.previous, c.rule, c.changed_by,"
                " c.changed_at"
                " FROM nettrades_model_rule_change c"
                " LEFT JOIN nettrades_workspace w USING (workspace_id)"
                " ORDER BY c.id DESC LIMIT %s",
                (limit,),
            )
            return await cur.fetchall()
