"""Input validation for the admin API (pure functions, unit-tested).

Every value below used to be interpolated into a shell command line
(``create_subprocess_shell``) or into ``.env`` between single quotes.  A value
such as ``x'; touch /tmp/pwned; echo '`` broke out of the quotes, and because
operational scripts ``source`` the ``.env`` file, an injected quote in
BACKUP_REPOSITORY became command execution on the host.
"""

import os
import re
import tempfile

ALLOWED_ACTIONS = frozenset({"start", "stop", "restart"})

_SERVICE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
# restic-style repository strings: /abs/path, s3:host/bucket, sftp:user@host:/p, rest:https://h/
_REPO = re.compile(r"^[A-Za-z0-9/][A-Za-z0-9_@:./+=%~-]{0,511}$")
_CRON_FIELD = re.compile(r"^[0-9*/,\-]{1,40}$")
_BACKUP_NAME = re.compile(r"^nettrades-backup-[A-Za-z0-9_.-]+\.tar\.gz(\.gpg)?$")


def validate_action(action):
    if action not in ALLOWED_ACTIONS:
        raise ValueError("Invalid action")
    return action


def validate_service(service):
    if not isinstance(service, str) or not _SERVICE.match(service):
        raise ValueError("Invalid service name")
    return service


def validate_repository(repo):
    if not isinstance(repo, str) or not _REPO.match(repo) or ".." in repo.split("/"):
        raise ValueError("Invalid backup repository")
    return repo


def validate_cron(expr):
    fields = expr.split() if isinstance(expr, str) else []
    if len(fields) != 5 or not all(_CRON_FIELD.match(f) for f in fields):
        raise ValueError("Invalid cron schedule (expected 5 fields)")
    return " ".join(fields)


def resolve_backup_path(base_dir, user_path):
    """Return the real path of a backup archive inside ``base_dir`` or raise.

    Accepts a bare file name or a path; rejects traversal, symlink escapes,
    anything not named nettrades-backup-*.tar.gz or .tar.gz.gpg, and non-regular files.
    """
    if not isinstance(user_path, str) or "\x00" in user_path:
        raise ValueError("Invalid backup path")
    base = os.path.realpath(base_dir)
    candidate = os.path.realpath(os.path.join(base, user_path))
    # startswith on the resolved path is the containment check; the dirname
    # test then also refuses anything in a subdirectory.
    if not candidate.startswith(base + os.sep) or os.path.dirname(candidate) != base:
        raise ValueError("Backup must be inside the backups directory")
    if not _BACKUP_NAME.match(os.path.basename(candidate)):
        raise ValueError("Not a NETTRADES backup archive")
    if not os.path.isfile(candidate):
        raise ValueError("Backup not found")
    return candidate


def write_env_atomic(path, lines):
    """Write the env file atomically with owner-only permissions."""
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".env.", dir=directory)
    try:
        with os.fdopen(fd, "w") as f:
            f.writelines(lines)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        finally:
            raise
