# =============================================================================
# FILE: src/core/settings.py
# PURPOSE:
#   The settings that an administrator changes on a screen (#277), in one
#   place, each with what it does, its default and its limits.
#
#     Setting("retention.signins_days", "How long sign-ins are kept", ...)
#
#   Where a setting belongs:
#     deploy/docker/.env   what is needed before the database is there, such
#                          as addresses and ports
#     OpenBao              secrets
#     here                 how the platform behaves
#   Settings with rules of their own have their own tables and screens: the
#   operational mode, the NODE policy, the rules for the models, the routing
#   policy and the background jobs.
#
#   The table nettrades_setting (migration 0025) holds only what was changed.
#   The rest has the default of this version. Every change is recorded in the
#   same transaction, and shown under "Changes" (audit.py). A setting that
#   isn't on the list below is refused, and so is a value outside its limits.
#
#   A new setting: add it to the list, and read it with value(). It is then on
#   the screens and in the API. Add one when code that uses it is there.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

_logger = logging.getLogger(__name__)


class NotFound(LookupError):
    """There is no such setting."""


class Invalid(ValueError):
    """The value is of the wrong kind or outside the limits."""


@dataclass(frozen=True)
class Setting:
    """A whole number from low to high. From 0 to 1 it means no or yes."""

    key: str
    group: str  # the heading above it on a screen
    about: str
    unit: str
    default: int
    low: int
    high: int
    hint: str = ""

    def check(self, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise Invalid(f"{self.key} must be a whole number")
        if not self.low <= value <= self.high:
            raise Invalid(
                f"{self.key} must be from {self.low} to {self.high} {self.unit}"
            )
        return value


_FILES = "The largest file people can upload"
_KEEPING = "How long records are kept"
_REVIEWS = "Asking an expert"
_KEYS = "API keys"
_BACKUPS = "Backups"
_SIGNING_IN = "Signing in"
_API = "The description of the API"
_AGENTS = "Agents"
_MCP = "Other AI programs (MCP)"
_TELLING = "Notifications"
_FAIRNESS = "Whether models treat people alike"
_NETWORK = "Private network"
_CONNECTIONS = "Connected systems"
_FEEDBACK = "What people think of the answers"
_COMPUTERS = "NETTRADES on people's computers"
_HELP = "Help from outside"
_WEB = "The web"
_BY_MONTH = "Deleted by whole months, so up to a month later."

SETTINGS = {
    s.key: s
    for s in (
        Setting(
            "agents.stopped",
            _AGENTS,
            "Stop all agents now: none starts, and none asks a business system or"
            " uses files and programs on a NODE",
            "",
            default=0,
            low=0,
            high=1,
            hint="It counts at once here and within 10 seconds on the NODEs. Models"
            " go on answering questions. The agents work again when you set it back"
            " to No.",
        ),
        Setting(
            "assistants.files",
            _AGENTS,
            "People may save an assistant as a file, and add one from a file",
            "",
            default=1,
            low=0,
            high=1,
            hint="Such a file holds the instructions, and never documents or chats.",
        ),
        # keycloak_mail.py
        Setting(
            "people.forgot_password",
            _SIGNING_IN,
            "People who forgot their password can get a link by e-mail",
            "",
            default=1,
            low=0,
            high=1,
            hint="Needs a mail server under Connections. Whoever has a second factor"
            " enters its code too, and whoever signs in with the account of your"
            " organisation gets no password here.",
        ),
        Setting(
            "retention.requests_days",
            _KEEPING,
            "Requests to the models: who asked which model, when, and how long it"
            " took. Never the question or the answer.",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "retention.usage_days",
            _KEEPING,
            "How much each model and workspace was used, added up for each day",
            "days",
            default=1095,
            low=30,
            high=3650,
        ),
        Setting(
            "retention.signins_days",
            _KEEPING,
            "Sign-ins and refused sign-ins, with the address they came from",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "retention.egress_days",
            _KEEPING,
            "What has left the organisation, and questions to its business systems",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "retention.notifications_days",
            _KEEPING,
            "Notifications",
            "days",
            default=90,
            low=1,
            high=3650,
        ),
        Setting(
            "retention.workflow_runs_days",
            _KEEPING,
            "Runs of workflows, with what each step gave",
            "days",
            default=30,
            low=1,
            high=3650,
            hint="Encrypted. Only the person who began a run can read it.",
        ),
        Setting(
            "retention.job_runs_days",
            _KEEPING,
            "Runs of the background jobs",
            "days",
            default=30,
            low=7,
            high=365,
        ),
        Setting(
            "retention.file_changes_days",
            _KEEPING,
            "Uploads, refused uploads and deletions of files. Never the content"
            " or the name of a file.",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "retention.deleted_files_days",
            _KEEPING,
            "The content of deleted files. Nobody can open them, but they are"
            " still there for restoring a backup that lists them.",
            "days",
            default=7,
            low=0,
            high=365,
        ),
        Setting(
            "retention.review_changes_days",
            _KEEPING,
            "Who asked an expert, who was asked and who answered. Never the"
            " question or the answer.",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "retention.conversation_changes_days",
            _KEEPING,
            "Who deleted, downloaded or uploaded conversations, and how many."
            " Never what was in them.",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "reviews.answer_minutes",
            _REVIEWS,
            "How long an expert has for a question before the next one is asked",
            "minutes",
            default=240,
            low=5,
            high=20160,
            hint="Nights and weekends count too. An expert who is away can say so.",
        ),
        Setting(
            "reviews.use_ratings",
            _REVIEWS,
            "Ask experts whose answers helped people a little more often",
            "",
            default=1,
            low=0,
            high=1,
            hint="Who has the most room is still asked first.",
        ),
        Setting(
            "reviews.show_ratings",
            _REVIEWS,
            "Show administrators how each expert's answers are rated",
            "",
            default=0,
            low=0,
            high=1,
            hint="This is information about how people work. Check your own rules"
            " and employment law first. Experts always see their own.",
        ),
        Setting(
            "feedback.ask_days",
            _FEEDBACK,
            "How often a person is asked in the chat how the session went: bad,"
            " fine or good. 0 means never.",
            "days",
            default=14,
            low=0,
            high=365,
            hint="At most once in this time. Nobody has to answer, and everybody"
            " can turn it off for themselves. You see numbers from 5 people on,"
            " never who said what.",
        ),
        Setting(
            "feedback.examples",
            _FEEDBACK,
            "People who rate an answer can allow administrators to read it with"
            " its question",
            "",
            default=1,
            low=0,
            high=1,
            hint="The tick is off for every answer until the person sets it. You"
            " don't see who it was, except from what they wrote. If this is off,"
            " nobody is offered it, and what was allowed before can't be read.",
        ),
        Setting(
            "learning.experts",
            _FEEDBACK,
            "A model of your own can learn from the answers of your experts",
            "",
            default=0,
            low=0,
            high=1,
            hint="Only from questions whose person said yes to it, only from what is"
            " asked after you turn this on, and never what is marked as sensitive."
            " Names of people aren't found by themselves. Look at the legal basis"
            " first, and tell people. What was learned can't be taken out of a model"
            " again: a new one is made without it.",
        ),
        Setting(
            "learning.wait_days",
            _FEEDBACK,
            "How long after an expert's answer a model may learn from it",
            "days",
            default=7,
            low=0,
            high=365,
            hint="Time for who asked and for the expert to change their mind. What a"
            " model has learned can't be taken out of it again.",
        ),
        Setting(
            "learning.enough",
            _FEEDBACK,
            "Tell administrators when the experts of a workspace have written so many"
            " new answers that a model can learn from. 0 means never.",
            "answers",
            default=100,
            low=0,
            high=5000,
            hint="Counted from the last model that learned from them. The first one"
            " needs about 100 in any case. Only if your own models can learn from"
            " your experts.",
        ),
        Setting(
            "learning.by_itself",
            _FEEDBACK,
            "With that many new answers, the server trains the next model and has"
            " it compared by itself",
            "",
            default=0,
            low=0,
            high=1,
            hint="For workspaces whose first model an administrator has trained: the"
            " same again, with the newer answers. Only outside your working hours,"
            " so set them first. The model that answers people stops meanwhile, and"
            " is back before they begin. Your experts still judge the new model, and"
            " an administrator still decides whether people get it.",
        ),
        Setting(
            "computers.update_by_themselves",
            _COMPUTERS,
            "NETTRADES on the computers of this organisation gets its updates by"
            " itself",
            "",
            default=1,
            low=0,
            high=1,
            hint="If not, none is looked for until you set it back to Yes. Repairs"
            " for security wait then too, so do that for a short time only. It"
            " reaches each computer with its next heartbeat.",
        ),
        Setting(
            "computers.update_wait_days",
            _COMPUTERS,
            "How long a new version is out before these computers get it",
            "days",
            default=0,
            low=0,
            high=30,
            hint="Time to try it on a computer that doesn't belong to the"
            " organisation. Repairs for security wait too.",
        ),
        Setting(
            "signin.recent_minutes",
            _SIGNING_IN,
            "How long after signing in a person can take the most sensitive steps:"
            " accounts, passwords, keys and adding computers. After that they"
            " confirm first that it's them.",
            "minutes",
            default=15,
            low=5,
            high=480,
            hint="Changing this setting needs a recent sign-in too.",
        ),
        Setting(
            "signin.provider_hours",
            _SIGNING_IN,
            "After how long somebody has to sign in again who uses your"
            " organisation's own sign-in. So whoever leaves the organisation loses"
            " the access here too.",
            "hours",
            default=24,
            low=12,
            high=720,
            hint="It counts for the Launcher and other programs. A browser asks"
            " after 10 hours at most.",
        ),
        Setting(
            "keys.pause_days",
            _KEYS,
            "When the API keys of a person pause who uses your organisation's own"
            " sign-in and hasn't signed in for so long. They work again after the"
            " next sign-in.",
            "days",
            default=7,
            low=1,
            high=90,
            hint="A program that has to run without a person uses a service account.",
        ),
        Setting(
            "keys.people_may_make",
            _KEYS,
            "People can make API keys for themselves",
            "",
            default=1,
            low=0,
            high=1,
            hint="If not, only administrators can. Keys that are there already"
            " go on working.",
        ),
        Setting(
            "keys.max_days",
            _KEYS,
            "How long a new API key can last. 0 means that it doesn't have to end.",
            "days",
            default=365,
            low=0,
            high=3650,
            hint="Keys that are there already keep their end.",
        ),
        Setting(
            "mcp.enabled",
            _MCP,
            "People can connect other AI programs to this Coordinator: the"
            " programs ask your models and search the documents, with the rights"
            " of the person who signs in to them",
            "",
            default=0,
            low=0,
            high=1,
            hint="What a program reads here, it can pass on to the AI service"
            " that it uses. Tell people which programs they may connect.",
        ),
        Setting(
            "mcp.connected_systems",
            _MCP,
            "These programs may also ask the connected business systems, for the"
            " person who signed in to them",
            "",
            default=0,
            low=0,
            high=1,
            hint="Only for people who sign in, never with an API key. It only"
            " reads, and every question is recorded. The answers can go on to the"
            " AI service that the program uses.",
        ),
        Setting(
            "retention.mcp_calls_days",
            _KEEPING,
            "What other AI programs did here (MCP): who, with which tool, and"
            " when. Never the question or the answer.",
            "days",
            default=365,
            low=30,
            high=3650,
            hint=_BY_MONTH,
        ),
        Setting(
            "api.description_for_everybody",
            _API,
            "Everybody who is signed in can read what the API can do",
            "",
            default=0,
            low=0,
            high=1,
            hint="If not, only administrators, operators and auditors can. It"
            " gives nobody any more rights.",
        ),
        Setting(
            "notifications.check_seconds",
            _TELLING,
            "How often an open web page looks for new notifications",
            "seconds",
            default=60,
            low=15,
            high=3600,
            hint="With very many people, a longer time means less work for the"
            " Coordinator.",
        ),
        Setting(
            "fairness.check_days",
            _FAIRNESS,
            "How often each model on your own computers is checked. 0 means only"
            " when somebody asks for it.",
            "days",
            default=90,
            low=0,
            high=730,
            hint="A new model, and a changed set of questions, are checked within"
            " the hour.",
        ),
        Setting(
            "fairness.least_percent",
            _FAIRNESS,
            "The group that does worst must reach this share of the group that"
            " does best",
            "%",
            default=80,
            low=50,
            high=100,
            hint="80 % is the four-fifths rule that is common for selecting"
            " people. The law where you are can ask for something else.",
        ),
        Setting(
            "fairness.repeats",
            _FAIRNESS,
            "How often each question is asked",
            "times",
            default=2,
            low=1,
            high=10,
            hint="From 2 on, the result also says how much the answers of a model"
            " change by themselves.",
        ),
        Setting(
            "backup.kit_reminder_days",
            _BACKUPS,
            "How often administrators are reminded while there is no recovery kit,"
            " or only one that is out of date",
            "days",
            default=7,
            low=1,
            high=90,
            hint="Without the kit, the backups can't be opened on another computer."
            " So this can't be switched off.",
        ),
        Setting(
            "wireguard.computers",
            _NETWORK,
            "A network of their own for NODEs and GPU workers, encrypted with"
            " WireGuard",
            "",
            default=0,
            low=0,
            high=1,
            hint="For computers that the Coordinator reaches over the internet or"
            " a network that others use too. In a network of your own it isn't"
            " needed, and answers are a little faster without it.",
        ),
        Setting(
            "connections.on_computers",
            _CONNECTIONS,
            "The model on a person's own computer may ask the connected systems",
            "",
            default=0,
            low=0,
            high=1,
            hint="For people who are signed in to the Launcher, with their own"
            " rights. Every question is recorded. It changes something only when"
            " you allow that for a system, and the person says yes to each change."
            " The answers are then on that computer, and in the chats that are kept"
            " there.",
        ),
        Setting(
            "connections.keep_changes_days",
            _CONNECTIONS,
            "Changes that people approved, with the values before and after",
            "days",
            default=365,
            low=1,
            high=3650,
            hint="Only the person who approved a change sees its values. Who approved"
            " which change stays in the record of changes.",
        ),
        # support_files.py
        Setting(
            "support.keep_days",
            _HELP,
            "The support file that an administrator made under Diagnosis",
            "days",
            default=14,
            low=1,
            high=365,
            hint="It is deleted after that. NETTRADES sends it nowhere. A copy that"
            " somebody saved elsewhere stays there.",
        ),
        # web_search.py
        Setting(
            "web.search",
            _WEB,
            "People may begin chats that search the web",
            "",
            default=0,
            low=0,
            high=1,
            hint="Needs a search service under Connections. Such a chat has no"
            " documents, files, projects, memory or connected systems, and only the"
            " question that the person typed is sent to the service. Agents don't"
            " search. It works in every operational mode, also in 100% Sovereign AI:"
            " leave it off if nothing at all may leave.",
        ),
        Setting(
            "files.document_mb", _FILES, "Documents", "MB", default=50, low=1, high=2048
        ),
        Setting(
            "files.image_mb", _FILES, "Pictures", "MB", default=20, low=1, high=2048
        ),
        Setting(
            "files.audio_mb", _FILES, "Recordings", "MB", default=200, low=1, high=4096
        ),
        Setting(
            "files.dataset_mb",
            _FILES,
            "Data for training and evaluation",
            "MB",
            default=2048,
            low=1,
            high=102400,
        ),
    )
}


def _known(key: str) -> Setting:
    try:
        return SETTINGS[key]
    except KeyError:
        raise NotFound(f"no setting {key!r}") from None


def _in_force(setting: Setting, stored: Any) -> int:
    """The stored value, or the default when there is none. A value that this
    version no longer accepts counts as none, and the log says so."""
    if stored is None:
        return setting.default
    try:
        return setting.check(stored)
    except Invalid as e:
        _logger.error("stored setting not used: %s", e)
        return setting.default


async def value(pool, key: str) -> int:
    """The value in force. Raises psycopg.Error when it can't be read: a job
    that deletes must not go by a default then."""
    async with pool.connection() as conn:
        return await value_on(conn, key)


async def value_on(conn, key: str) -> int:
    """The same, within the transaction of this connection."""
    setting = _known(key)
    cur = await conn.execute(
        "SELECT value FROM nettrades_setting WHERE key = %s", (key,)
    )
    row = await cur.fetchone()
    return _in_force(setting, row[0] if row else None)


async def overview(pool) -> list[dict]:
    """Every setting, for the screens and the API."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT key, value, changed_by, changed_at FROM nettrades_setting"
            )
            stored = {row["key"]: row for row in await cur.fetchall()}
    return [
        {
            "key": s.key,
            "group": s.group,
            "about": s.about,
            "hint": s.hint,
            "unit": s.unit,
            "type": "yes_no" if (s.low, s.high) == (0, 1) else "integer",
            "minimum": s.low,
            "maximum": s.high,
            "default": s.default,
            "value": _in_force(s, stored.get(s.key, {}).get("value")),
            "changed_by": stored.get(s.key, {}).get("changed_by"),
            "changed_at": stored.get(s.key, {}).get("changed_at"),
        }
        for s in SETTINGS.values()
    ]


async def change(pool, key: str, new: Any, *, changed_by: str) -> None:
    """Set it; None: the default again. Raises NotFound, Invalid, or
    psycopg.Error if it could not be saved; nothing has changed then."""
    setting = _known(key)
    if new is not None:
        setting.check(new)
    before, after = await store(
        pool, key, new, changed_by=changed_by, shown=lambda v: _in_force(setting, v)
    )
    _logger.warning("setting %s: %s -> %s by %s", key, before, after, changed_by)


async def store(
    pool, key: str, new: Any, *, changed_by: str, shown: Callable = lambda v: v
) -> tuple[Any, Any]:
    """Write a value that was checked, with its record; None removes it.
    shown: what the record says for what is stored (None: nothing is). Returns
    that for before and after."""
    async with pool.connection() as conn:
        async with conn.transaction():
            # Changes of one setting one after the other, so that each record
            # has the value before it, also when there is no row to lock.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,)
            )
            cur = await conn.execute(
                "SELECT value FROM nettrades_setting WHERE key = %s", (key,)
            )
            row = await cur.fetchone()
            before, after = shown(row[0] if row else None), shown(new)
            if new is None:
                await conn.execute(
                    "DELETE FROM nettrades_setting WHERE key = %s", (key,)
                )
            else:
                await conn.execute(
                    "INSERT INTO nettrades_setting (key, value, changed_by)"
                    " VALUES (%s, %s, %s) ON CONFLICT (key) DO UPDATE SET"
                    " value = EXCLUDED.value, changed_by = EXCLUDED.changed_by,"
                    " changed_at = now()",
                    (key, Jsonb(new), changed_by),
                )
            if after != before:
                await conn.execute(
                    "INSERT INTO nettrades_setting_change (key, previous, value,"
                    " changed_by) VALUES (%s, %s, %s, %s)",
                    (key, Jsonb(before), Jsonb(after), changed_by),
                )
    return before, after
