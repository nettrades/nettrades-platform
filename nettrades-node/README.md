# nettrades-node

The NODE's program: one Go binary for Windows, macOS and Linux. The Launcher starts it, or it runs as a service. It starts the inference engine, watches the GPUs, joins the computer to a Coordinator, and lends its GPUs when it is a GPU worker (ADR-030, ADR-047).

Only NODEs use this folder. The Coordinator is Python (`src/core/`), and its updater is in [`nettrades-updater`](../nettrades-updater/README.md).

```bash
go test ./...                       # the tests
scripts/build-node-bundle.sh        # from the root: the program and the engine, as the Launcher ships them
```

How it works: [NODE architecture](../docs/developer/node-architecture.md).
