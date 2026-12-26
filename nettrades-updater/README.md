# nettrades-updater

Keeps a Coordinator up to date: it checks the signature of a release, installs it in the hours the administrator chose, and goes back to the previous version when the new one doesn't work (ADR-041). It runs on the Coordinator's computer, outside the containers, because it replaces them.

NODEs don't use it: the Launcher updates them.

```bash
go test ./...                                  # the tests
scripts/test-coordinator-update.sh             # from the root: real updates, with Docker
```

How it works: [Coordinator updates](../docs/developer/coordinator-updates.md).
