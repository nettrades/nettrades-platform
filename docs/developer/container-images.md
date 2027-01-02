# Container images and their versions

The Coordinator runs two kinds of container images:

- **Its own**, built from the Dockerfiles in this repository (the LangGraph server, the web interface, speech recognition). The images they are built on have a version and a digest too.
- **Other projects' images, unchanged**: PostgreSQL, Valkey, Traefik, Keycloak, OpenBao, Prometheus, Grafana, llama.cpp and a few more. This page is about these.

## One version, one digest

`deploy/docker/docker-compose.yaml` and `docker-compose.gpu.yaml` name each of them like this:

```yaml
image: prom/prometheus:v3.17.0@sha256:a6f2ddb4…
```

- The **version** is for people: it says what runs.
- The **digest** is what Docker downloads and checks. The registry can't deliver anything else under it, and it covers every processor type of the image.

So two installations on two days are the same platform, an update brings exactly what was tested, and going back brings exactly what ran before. `test_container_images.py` refuses an image without either.

These two files are the only place with an image's name. The setup scripts and the Launcher only choose whether the file for a graphics card is used.

## How a new version arrives

Dependabot looks once a week and opens a pull request with the new version and its digest: small updates together, each major version on its own. The checks and a complete installation on a fresh computer run on that pull request, and a maintainer merges it.

These images are chosen by hand, because their projects publish a build almost every day, or because a trial belongs to it:

| Image | How to choose a new one |
|---|---|
| `ghcr.io/ggml-org/llama.cpp` | The same build for `server-b…` (CPU) and `server-cuda-b…` (graphics card), in both files. Test it with a model on both. |
| `nettrades/training` | Built on the computer that trains, from `deploy/training`. Each library has a version and a checksum in `requirements.txt`, which is made from `requirements.in` (the command stands in there). The build stops at a licence that nobody has looked at (`licences.py`). Train the smallest model with it before the change ([how](../user/train-a-model.md)). |

**The Coordinator and the NODE have different builds of llama.cpp.** The Coordinator takes the image of the project. The NODE and the RPC cluster take the programs of an earlier build (`launcher/node-runtime.lock.json`), because one of them, for Linux on ARM, is built by us, and because every computer of a cluster must run the same build as the others. A new build for them needs a trial on Windows, macOS and Linux and with a cluster, and one for the image doesn't. They talk to each other over the API only, never with the cluster's own protocol, so they need not match.

To read a version's digest:

```bash
docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server-b13709 --format '{{.Manifest.Digest}}'
```

## What is in an image

The packages that this repository names itself (`requirements.txt`, `go.mod`, `package-lock.json`) are looked at in every pull request. The workflow `image-parts.yml` looks at the rest of the six images that a Coordinator builds: the operating system and what comes with the base image.

| When | What turns it red |
|---|---|
| A pull request that changes a Dockerfile or a `requirements.txt` | A part with a known serious problem that this change brings in, when there is a repaired version. The log names the version to take. |
| On `main` after such a change, and every Monday | Any such part. The list is on the repository's security page. |

A new base image, or a newer version of the package, repairs it. Each run also keeps a list of all parts of each image for 90 days, in the format CycloneDX: open the run on GitHub and download `parts-of-…`.

To look at an image yourself, with [Trivy](https://trivy.dev/):

```bash
trivy image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --format json --output now.json docker-langgraph-server
python3 scripts/testing/image_problems.py now.json
```

## Your own engine image

`LLAMA_CPP_IMAGE` and `LLAMA_ASR_IMAGE` in `deploy/docker/.env` replace the image for chat and for speech recognition, for example with your own build or with a copy in your own registry. They count on computers with and without a graphics card. Leave them out to run the tested build.
