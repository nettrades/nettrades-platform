#!/bin/bash
# =============================================================================
# FILE: scripts/download-model.sh
# PURPOSE: Download an LLM (DeepSeek, Fanar) or ASR model (Audar, Qwen3-ASR)
#          in GGUF (llama.cpp) or HF (vLLM) format.
# USAGE:   ./download-model.sh [--model <name>] [--format <gguf|hf>]
#                              [--dir <path>] [--output <file>]
#                              [--site huggingface|modelscope]
#                              [--print-sources]
#
# SITES AND CHECKSUMS (GGUF models of the Launcher catalogue):
#   deepseek-* and qwen3-* come from Hugging Face or ModelScope, the same
#   files as launcher/model-catalog.js, under the same pinned SHA-256
#   (launcher/test/download-script.test.js checks that the two agree).
#   --site (or MODEL_SITE) chooses the site tried first, default Hugging
#   Face; the other site is tried when the first fails. Each download is
#   checked against the pinned SHA-256 before it is renamed into place.
#   --print-sources prints "<url> <sha256>" per site in that order, and
#   exits without downloading.
#
# NOTE ON MULTI-FILE MODELS (audar-asr, qwen3-asr):
#   These ASR models need TWO files for llama.cpp: the decoder GGUF and the
#   audio projector (mmproj). When --model is a multi-file model, this script
#   ALWAYS downloads into a model-specific subdirectory
#   (e.g. <dir>/audar-asr/), and --output is ignored. This is because
#   llama-server loads both files by path, and they must live together.
# =============================================================================
# CHANGELOG:
#   2026-08-02: Switched to ModelScope mirrors (no authentication required)
#               for both GGUF and HF formats.
#   2026-08-03: Added retry logic with exponential backoff for GGUF downloads
#               to improve resilience against transient network failures.
#   2026-08-27: Fixed HF_MODELSCOPE_URL for deepseek-7b to point to the actual
#               Hugging Face model repository (not the GGUF repo).
#   2026-08-27: Added fallback to modelscope SDK and custom mirror.
#   2026-11-03: Added Fanar-9B model support. Since Fanar is not on ModelScope,
#               we use the public Hugging Face GGUF repository (mradermacher).
#               Public models on HF can be downloaded without an API token.
#   2026-11-03: RESTORED the ModelScope SDK fallback for HF format downloads.
#               It is a critical layer of robustness for DeepSeek models.
#   2026-11-06: Added audar-asr and qwen3-asr (multi-file GGUF with projector).
#               Restructured the GGUF block so the multi-file path runs BEFORE
#               the single-file existence check.
#   2026-11-06: FIXED projector filename for audar-asr. The correct file is
#               mmproj-Audar-ASR-V1-Flash.gguf (no -BF16 suffix). The old
#               name caused a 404 on every download attempt.
#   2026-12-15: FIXED three download defects in download_with_retries:
#               - TLS certificates are verified again (wget ran with
#                 --no-check-certificate, so any certificate was accepted);
#               - curl no longer aborts after 120 s in total (--max-time
#                 killed every download longer than two minutes, i.e. any
#                 model over ~1 GB on an ordinary line); a transfer is now
#                 abandoned only when it stalls (< 1 KiB/s for 120 s);
#               - the download goes to <file>.part and is renamed only when
#                 the tool reports success, so an interrupted download is
#                 never mistaken for a complete model on the next run.
#               curl also fails on HTTP errors (--fail) instead of saving
#               the error page as the model.
#   2026-12-16: FIXED the HF (directory) format:
#               - --dir may be the models folder itself (the Launcher passes
#                 it): the model now goes into <dir>/<model>. Before, the
#                 models folder WAS the target, and a method that finished
#                 without config.json ran rm -rf on it, deleting every model;
#               - every method downloads into <target>.part, the only thing
#                 removed on failure; an incomplete earlier directory is
#                 moved aside, never deleted;
#               - modelscope / huggingface_hub go into a private venv
#                 ($TOOLS_VENV): no system pip (refused by PEP 668 on
#                 Ubuntu 24.04), no sudo (no password prompt behind the
#                 Launcher), no --break-system-packages;
#               - git clone needs git-lfs and the result is checked for LFS
#                 pointer files instead of weights.
#   2026-12-23: Two sites and a SHA-256 check for the catalogue GGUF models
#               (#314):
#               - deepseek-* and qwen3-* list Hugging Face and ModelScope
#                 (--site / MODEL_SITE choose the first); when a site fails,
#                 the next one is tried;
#               - the download is checked against the pinned SHA-256 before
#                 it is renamed into place; a mismatch is deleted and the
#                 next site tried. With no sha256sum or shasum the script
#                 stops before downloading;
#               - an HTTP error from a site (wget 8, curl 22) moves to the
#                 next site at once, without the five retries;
#               - a file already there is checked by its SHA-256, not its
#                 size; one that does not match is moved aside to
#                 <file>.mismatch-<time>, never deleted. (The size check
#                 refused qwen3-0.6b, 397 MB, as "too small".)
# =============================================================================

set -euo pipefail

# Defaults
MODEL_NAME="${MODEL_NAME:-deepseek-1.5b}"
FORMAT="${FORMAT:-gguf}"   # gguf or hf
OUTPUT_DIR="${OUTPUT_DIR:-}"
OUTPUT_FILE=""
MODEL_SITE="${MODEL_SITE:-huggingface}"   # the site tried first
PRINT_SOURCES=0

# Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --output)
            OUTPUT_FILE="$2"
            shift 2
            ;;
        --model)
            MODEL_NAME="$2"
            shift 2
            ;;
        --format)
            FORMAT="$2"
            shift 2
            ;;
        --dir)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --site)
            MODEL_SITE="$2"
            shift 2
            ;;
        --print-sources)
            PRINT_SOURCES=1
            shift
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--model deepseek-1.5b|deepseek-7b|qwen3-0.6b|qwen3-1.7b|qwen3-4b|qwen3-8b|qwen3-14b|qwen3-32b|fanar-9b|audar-asr|qwen3-asr] [--format gguf|hf] [--dir /path/to/models] [--output /path/to/file] [--site huggingface|modelscope] [--print-sources]"
            exit 1
            ;;
    esac
done

# -----------------------------------------------------------------------------
# Map model names to identifiers and URLs.
# -----------------------------------------------------------------------------
case "$MODEL_NAME" in
    deepseek-1.5b|1.5b)
        HF_REPO="deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B"
        HF_GGUF_URL="https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf"
        MS_GGUF_URL="https://www.modelscope.cn/models/unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/resolve/master/DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf"
        GGUF_SHA256="f3bdf9cf31dee4b57ae4e455a1cb0d01b5c2c1b50d72d3112141c195506c2840"
        DEFAULT_FILE_GGUF="DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf"
        HF_MODELSCOPE_URL="https://www.modelscope.cn/models/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B.git"
        ;;
    deepseek-7b|7b)
        HF_REPO="deepseek-ai/DeepSeek-R1-Distill-Qwen-7B"
        HF_GGUF_URL="https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"
        MS_GGUF_URL="https://www.modelscope.cn/models/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/master/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"
        GGUF_SHA256="78272d8d32084548bd450394a560eb2d70de8232ab96a725769b1f9171235c1c"
        DEFAULT_FILE_GGUF="deepseek-r1-distill-qwen-7b-q4_k_m.gguf"
        HF_MODELSCOPE_URL="https://www.modelscope.cn/models/deepseek-ai/DeepSeek-R1-Distill-Qwen-7B.git"
        ;;
    qwen3-0.6b|qwen3-1.7b|qwen3-4b|qwen3-8b|qwen3-14b|qwen3-32b)
        # Qwen3 (Apache-2.0), the Launcher's recommended family (#302):
        # qwen3-8b -> Qwen3-8B. The same files as launcher/model-catalog.js.
        # tr rather than ${var^^}, which macOS's bash 3.2 does not have.
        QWEN3_SIZE=$(printf '%s' "${MODEL_NAME#qwen3-}" | tr '[:lower:]' '[:upper:]')
        HF_REPO="Qwen/Qwen3-${QWEN3_SIZE}"
        HF_GGUF_URL="https://huggingface.co/unsloth/Qwen3-${QWEN3_SIZE}-GGUF/resolve/main/Qwen3-${QWEN3_SIZE}-Q4_K_M.gguf"
        MS_GGUF_URL="https://www.modelscope.cn/models/unsloth/Qwen3-${QWEN3_SIZE}-GGUF/resolve/master/Qwen3-${QWEN3_SIZE}-Q4_K_M.gguf"
        # The SHA-256 of each file, from Hugging Face's Git LFS metadata; the
        # same values as model-catalog.js (ModelScope publishes the same).
        case "$QWEN3_SIZE" in
            0.6B) GGUF_SHA256="ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a" ;;
            1.7B) GGUF_SHA256="b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897" ;;
            4B)   GGUF_SHA256="f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a" ;;
            8B)   GGUF_SHA256="120307ba529eb2439d6c430d94104dabd578497bc7bfe7e322b5d9933b449bd4" ;;
            14B)  GGUF_SHA256="5eaa0870bd81ed3b58a630a271234cfa604e43ffb3a19cd68e54a80dd9d52a66" ;;
            32B)  GGUF_SHA256="8df67573b2c23484e02ec7af295e39bed7ee774f3771d5fda2978265b59370e7" ;;
        esac
        DEFAULT_FILE_GGUF="Qwen3-${QWEN3_SIZE}-Q4_K_M.gguf"
        HF_MODELSCOPE_URL="https://www.modelscope.cn/models/Qwen/Qwen3-${QWEN3_SIZE}.git"
        ;;
    fanar-9b|fanar)
        HF_REPO="QCRI/Fanar-1-9B-Instruct"
        GGUF_URL="https://huggingface.co/mradermacher/Fanar-1-9B-Instruct-GGUF/resolve/main/Fanar-1-9B-Instruct.Q4_K_M.gguf"
        DEFAULT_FILE_GGUF="Fanar-1-9B-Instruct.Q4_K_M.gguf"
        HF_MODELSCOPE_URL=""
        ;;
    audar-asr|audar)
        # Audar-ASR-V1-Flash: Arabic + English + 30 languages, 0.78B params.
        # TWO files required for llama.cpp:
        #   - Audar-ASR-V1-Flash-Q8_0.gguf          (decoder, ~610 MB)
        #   - mmproj-Audar-ASR-V1-Flash.gguf        (projector, ~379 MB)
        # The projector filename is EXACTLY this. There is no -BF16 suffix.
        HF_REPO="audarai/Audar-ASR-V1-Flash"
        GGUF_URL="https://huggingface.co/audarai/Audar-ASR-V1-Flash/resolve/main/Audar-ASR-V1-Flash-Q8_0.gguf"
        DEFAULT_FILE_GGUF="Audar-ASR-V1-Flash-Q8_0.gguf"
        MMPROJ_URL="https://huggingface.co/audarai/Audar-ASR-V1-Flash/resolve/main/mmproj-Audar-ASR-V1-Flash.gguf"
        MMPROJ_FILE="mmproj-Audar-ASR-V1-Flash.gguf"
        HF_MODELSCOPE_URL=""
        ;;
    qwen3-asr|qwen-asr)
        # Fallback ASR model. NOTE: these URLs are unverified. Check the
        # Qwen3-ASR-0.6B model card for current GGUF filenames if download fails.
        HF_REPO="Qwen/Qwen3-ASR-0.6B"
        GGUF_URL="https://huggingface.co/Qwen/Qwen3-ASR-0.6B-GGUF/resolve/main/Qwen3-ASR-0.6B-Q8_0.gguf"
        DEFAULT_FILE_GGUF="Qwen3-ASR-0.6B-Q8_0.gguf"
        MMPROJ_URL="https://huggingface.co/Qwen/Qwen3-ASR-0.6B-GGUF/resolve/main/mmproj-Qwen3-ASR-0.6B-F16.gguf"
        MMPROJ_FILE="mmproj-Qwen3-ASR-0.6B-F16.gguf"
        HF_MODELSCOPE_URL=""
        ;;
    *)
        echo "ERROR: Unknown model '$MODEL_NAME'."
        echo "Available: deepseek-1.5b, deepseek-7b, fanar-9b, audar-asr, qwen3-asr"
        exit 1
        ;;
esac

# -----------------------------------------------------------------------------
# The sites for the GGUF file, in the order they are tried (#314).
# -----------------------------------------------------------------------------
# A pinned model has HF_GGUF_URL and MS_GGUF_URL; the others have one
# GGUF_URL and no checksum. GGUF_URLS is the list the single-file download
# tries, the site chosen by --site / MODEL_SITE first.
case "$MODEL_SITE" in
    huggingface|modelscope) ;;
    *)
        echo "ERROR: Unknown site '$MODEL_SITE'. Use 'huggingface' or 'modelscope'."
        exit 1
        ;;
esac
GGUF_SHA256="${GGUF_SHA256:-}"
if [[ -n "${HF_GGUF_URL:-}" ]]; then
    if [[ "$MODEL_SITE" == "modelscope" ]]; then
        GGUF_URLS=("$MS_GGUF_URL" "$HF_GGUF_URL")
    else
        GGUF_URLS=("$HF_GGUF_URL" "$MS_GGUF_URL")
    fi
    GGUF_URL="${GGUF_URLS[0]}"
else
    GGUF_URLS=("$GGUF_URL")
fi

if [[ "$PRINT_SOURCES" -eq 1 ]]; then
    for url in "${GGUF_URLS[@]}"; do echo "$url ${GGUF_SHA256:--}"; done
    exit 0
fi

# site_label <url>: the site and the country of the company that runs it,
# as the Launcher names them (launcher/download-sites.js).
site_label() {
    case "$1" in
        https://huggingface.co/*) echo "Hugging Face (United States)" ;;
        https://www.modelscope.cn/*) echo "ModelScope (China)" ;;
        *) local h="${1#*://}"; echo "${h%%/*}" ;;
    esac
}

# file_sha256 <file>: its SHA-256 in lower-case hex, by sha256sum (Linux)
# or shasum -a 256 (macOS). Returns 1 if neither tool exists.
file_sha256() {
    if command -v sha256sum &>/dev/null; then
        sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum &>/dev/null; then
        shasum -a 256 "$1" | cut -d' ' -f1
    else
        return 1
    fi
}

# -----------------------------------------------------------------------------
# Helper: a private Python environment for the HF download tools
# -----------------------------------------------------------------------------
# Ubuntu 24.04 / Debian 12 refuse "pip install" into the system Python
# (PEP 668, "externally-managed-environment"), and this script also runs from
# the Launcher, where there is no terminal to answer a sudo password prompt.
# So the tools (modelscope, huggingface_hub) go into a venv of their own, as
# the user, with no sudo and no --break-system-packages.
TOOLS_VENV="${NETTRADES_TOOLS_VENV:-${XDG_CACHE_HOME:-$HOME/.cache}/nettrades/model-tools-venv}"
tools_venv() { # <pip requirement>...: make sure the private venv has these
    if [[ ! -x "$TOOLS_VENV/bin/python" ]]; then
        echo "Creating a private Python environment for the download tools: $TOOLS_VENV"
        if ! python3 -m venv "$TOOLS_VENV"; then
            echo "ERROR: could not create it. On Ubuntu/Debian: sudo apt install python3-venv"
            rm -rf "$TOOLS_VENV"
            return 1
        fi
    fi
    "$TOOLS_VENV/bin/python" -m pip install -q --disable-pip-version-check "$@"
}

# -----------------------------------------------------------------------------
# Helper: Download with retries and timeout (used for GGUF format)
# -----------------------------------------------------------------------------
# download_with_retries <url> <output> [<sha256>]
#   0  downloaded (and, with <sha256>, matching it) to <output>
#   1  failed after the retries
#   3  with <sha256>: the site answered an HTTP error (wget 8, curl 22);
#      not retried, the caller tries the next site
#   4  with <sha256>: the file does not match it; deleted, not retried
#      (the same site would serve the same file again)
download_with_retries() {
    local url="$1"
    local output="$2"
    local sha="${3:-}"
    local part="${output}.part"
    local max_retries=5
    local retry_delay=10
    local attempt=1

    while [ $attempt -le $max_retries ]; do
        echo "Download attempt $attempt/$max_retries..."
        rm -f "$part"
        # Both tools verify TLS certificates (never --no-check-certificate) and
        # give up only on a stalled transfer, never on total time. The file is
        # written to $part and renamed only on success.
        local rc=0 http_error=0
        if command -v wget &>/dev/null; then
            # --timeout is per network operation (connect, read), not total.
            wget --tries=1 --timeout=120 -O "$part" "$url" --progress=dot:giga || rc=$?
            [[ $rc -eq 8 ]] && http_error=1
        elif command -v curl &>/dev/null; then
            curl -L --fail --retry 1 --connect-timeout 30 --speed-limit 1024 --speed-time 120 \
                    -o "$part" "$url" --progress-bar || rc=$?
            [[ $rc -eq 22 ]] && http_error=1
        else
            echo "ERROR: Neither wget nor curl found. Please install one."
            return 1
        fi
        if [[ $rc -eq 0 ]]; then
            if [[ -z "$sha" ]]; then
                mv -f "$part" "$output"
                return 0
            fi
            local got
            got=$(file_sha256 "$part") || got=""
            if [[ "$got" == "$sha" ]]; then
                echo "SHA-256 matches the pinned value: $sha"
                mv -f "$part" "$output"
                return 0
            fi
            echo "ERROR: the SHA-256 does not match the pinned value; the file is deleted."
            echo "       pinned:     $sha"
            echo "       downloaded: ${got:-(could not be computed)}"
            rm -f "$part"
            return 4
        fi
        if [[ -n "$sha" && $http_error -eq 1 ]]; then
            echo "The site answered an HTTP error (exit $rc)."
            rm -f "$part"
            return 3
        fi
        echo "Download failed. Removing partial file..."
        rm -f "$part"
        if [ $attempt -lt $max_retries ]; then
            echo "Retrying in $retry_delay seconds..."
            sleep $retry_delay
            retry_delay=$((retry_delay * 2))
        fi
        attempt=$((attempt + 1))
    done
    echo "ERROR: Download failed after $max_retries attempts."
    return 1
}

# =============================================================================
# GGUF format
# =============================================================================
if [[ "$FORMAT" == "gguf" ]]; then

    # -------------------------------------------------------------------------
    # Multi-file models (decoder GGUF + audio projector) — audar-asr, qwen3-asr
    # Runs BEFORE the single-file existence check so both files are always
    # validated on every run. --output is ignored for multi-file models.
    # -------------------------------------------------------------------------
    if [[ -n "${MMPROJ_URL:-}" ]]; then
        if [[ -n "${OUTPUT_FILE:-}" ]]; then
            echo "NOTE: --output is ignored for multi-file models (${MODEL_NAME})."
            echo "      Files will be placed in a model-specific subdirectory."
            OUTPUT_DIR="$(dirname "$OUTPUT_FILE")"
            OUTPUT_FILE=""
        fi

        if [[ -z "${OUTPUT_DIR:-}" ]]; then
            OUTPUT_DIR="./${MODEL_NAME}"
        fi

        if [[ "$(basename "$OUTPUT_DIR")" != "${MODEL_NAME}" ]]; then
            OUTPUT_DIR="$OUTPUT_DIR/${MODEL_NAME}"
        fi

        mkdir -p "$OUTPUT_DIR"
        DECODER_PATH="$OUTPUT_DIR/$DEFAULT_FILE_GGUF"
        PROJECTOR_PATH="$OUTPUT_DIR/$MMPROJ_FILE"

        download_one() {
            local url="$1"; local dest="$2"; local min_bytes="$3"
            if [[ -f "$dest" ]]; then
                local sz
                sz=$(stat -c%s "$dest" 2>/dev/null || stat -f%z "$dest" 2>/dev/null || echo 0)
                if [[ "$sz" -gt "$min_bytes" ]]; then
                    echo "  Already present: $dest ($sz bytes)"
                    return 0
                fi
                echo "  Existing file too small ($sz bytes), re-downloading: $dest"
                rm -f "$dest"
            fi
            download_with_retries "$url" "$dest" || return 1
            local sz
            sz=$(stat -c%s "$dest" 2>/dev/null || stat -f%z "$dest" 2>/dev/null || echo 0)
            if [[ "$sz" -lt "$min_bytes" ]]; then
                echo "ERROR: $dest is only $sz bytes (expected >$min_bytes)."
                return 1
            fi
            echo "  Downloaded: $dest ($sz bytes)"
        }

        echo "Downloading ${MODEL_NAME} (decoder + audio projector)..."
        echo "Target directory: $OUTPUT_DIR"

        download_one "$GGUF_URL" "$DECODER_PATH" 400000000 || {
            echo "ERROR: decoder download failed."
            echo "       Try manual download: $GGUF_URL"
            exit 1
        }

        download_one "$MMPROJ_URL" "$PROJECTOR_PATH" 100000000 || {
            echo "ERROR: audio projector download failed."
            echo "       The projector is MANDATORY — llama-server cannot"
            echo "       process audio without it."
            echo "       Try manual download: $MMPROJ_URL"
            exit 1
        }

        echo ""
        echo "=== ${MODEL_NAME} ready ==="
        echo "  Decoder:   $DECODER_PATH"
        echo "  Projector: $PROJECTOR_PATH"
        echo ""
        echo "To use in docker-compose.yaml (llama-asr service):"
        echo "  -m \"/models/${MODEL_NAME}/$(basename "$DECODER_PATH")\""
        echo "  --mmproj \"/models/${MODEL_NAME}/$(basename "$PROJECTOR_PATH")\""
        exit 0
    fi

    # -------------------------------------------------------------------------
    # Single-file models — deepseek-*, qwen3-*, fanar-*
    # -------------------------------------------------------------------------
    if [[ -z "$OUTPUT_FILE" ]]; then
        if [[ -n "$OUTPUT_DIR" ]]; then
            mkdir -p "$OUTPUT_DIR"
            OUTPUT_FILE="$OUTPUT_DIR/$DEFAULT_FILE_GGUF"
        else
            OUTPUT_FILE="./$DEFAULT_FILE_GGUF"
        fi
    else
        mkdir -p "$(dirname "$OUTPUT_FILE")"
    fi

    # A pinned model (deepseek-*, qwen3-*): checked by its SHA-256, tried
    # on each site in turn (#314).
    if [[ -n "$GGUF_SHA256" ]]; then
        if ! file_sha256 /dev/null >/dev/null; then
            echo "ERROR: sha256sum (or shasum on macOS) is needed to check the download; nothing was downloaded."
            echo "       Ubuntu/Debian: sudo apt install coreutils"
            exit 1
        fi
        if [[ -f "$OUTPUT_FILE" ]]; then
            if [[ "$(file_sha256 "$OUTPUT_FILE")" == "$GGUF_SHA256" ]]; then
                echo "GGUF model already at $OUTPUT_FILE and its SHA-256 matches – skipping download."
                exit 0
            fi
            ASIDE="${OUTPUT_FILE}.mismatch-$(date +%Y%m%d-%H%M%S)"
            echo "WARNING: $OUTPUT_FILE does not match the pinned SHA-256."
            echo "         Moving it to $ASIDE; delete it once the new download works."
            mv "$OUTPUT_FILE" "$ASIDE"
        fi
        echo "Target: $OUTPUT_FILE"
        for url in "${GGUF_URLS[@]}"; do
            echo "Downloading from $(site_label "$url"): $url"
            rc=0
            download_with_retries "$url" "$OUTPUT_FILE" "$GGUF_SHA256" || rc=$?
            if [[ $rc -eq 0 ]]; then
                echo "Download complete: $OUTPUT_FILE"
                exit 0
            fi
            echo "The download from $(site_label "$url") failed."
        done
        echo "ERROR: the model could not be downloaded from any site."
        if [[ -n "${ASIDE:-}" ]]; then echo "The earlier file is in $ASIDE"; fi
        exit 1
    fi

    # Other single-file models (fanar-*): one site, no pinned checksum.
    if [[ -f "$OUTPUT_FILE" ]]; then
        size=$(stat -c%s "$OUTPUT_FILE" 2>/dev/null || stat -f%z "$OUTPUT_FILE" 2>/dev/null || echo 0)
        if [[ "$size" -gt 500000000 ]]; then
            echo "GGUF model already exists at $OUTPUT_FILE ($size bytes) – skipping download."
            exit 0
        else
            echo "WARNING: Existing file is too small ($size bytes). Re-downloading..."
            rm -f "$OUTPUT_FILE"
        fi
    fi

    echo "Downloading GGUF model from $GGUF_URL..."
    echo "Target: $OUTPUT_FILE"

    if download_with_retries "$GGUF_URL" "$OUTPUT_FILE"; then
        echo "Download complete: $OUTPUT_FILE"
        size=$(stat -c%s "$OUTPUT_FILE" 2>/dev/null || stat -f%z "$OUTPUT_FILE" 2>/dev/null || echo 0)
        if [[ "$size" -lt 500000000 ]]; then
            echo "ERROR: Downloaded file seems too small ($size bytes). Download may have failed."
            exit 1
        fi
        echo "File size: $size bytes – looks valid."
        exit 0
    else
        exit 1
    fi

# =============================================================================
# HF format (directory)
# =============================================================================
elif [[ "$FORMAT" == "hf" ]]; then
    # One directory per model. --dir is either that directory
    # (phase-deploy.sh passes <models>/deepseek-7b) or the models folder itself
    # (the Launcher passes its models folder): then the model goes into
    # <dir>/<model>. The models folder itself is never written to as a model,
    # and never removed: every attempt downloads into <target>.part, which is
    # the only thing deleted when an attempt fails.
    if [[ -z "$OUTPUT_DIR" ]]; then
        OUTPUT_DIR="./${HF_REPO##*/}"
    elif [[ "$(basename "$OUTPUT_DIR")" != "$MODEL_NAME" && "$(basename "$OUTPUT_DIR")" != "${HF_REPO##*/}" ]]; then
        OUTPUT_DIR="$OUTPUT_DIR/$MODEL_NAME"
    fi
    PART="${OUTPUT_DIR}.part"
    mkdir -p "$(dirname "$OUTPUT_DIR")"

    if [[ -f "$OUTPUT_DIR/config.json" ]]; then
        echo "HF model already exists at $OUTPUT_DIR – skipping download."
        exit 0
    fi
    # An earlier attempt left an incomplete directory (no config.json): keep
    # it, but out of the way (a clone needs an empty target).
    if [[ -d "$OUTPUT_DIR" && -n "$(ls -A "$OUTPUT_DIR" 2>/dev/null)" ]]; then
        ASIDE="${OUTPUT_DIR}.incomplete-$(date +%Y%m%d-%H%M%S)"
        echo "WARNING: $OUTPUT_DIR has no config.json (an incomplete earlier download)."
        echo "         Moving it to $ASIDE; delete it once the new download works."
        mv "$OUTPUT_DIR" "$ASIDE"
    fi
    echo "Target: $OUTPUT_DIR"

    # finish_hf <method>: $PART holds a complete model -> move it into place.
    finish_hf() {
        if [[ ! -f "$PART/config.json" ]]; then
            echo "WARNING: $1 finished but config.json is missing."
            return 1
        fi
        # Git LFS pointer files instead of weights (cloned without git-lfs).
        if grep -rlI --include='*.safetensors' --include='*.bin' 'git-lfs.github.com/spec' "$PART" >/dev/null 2>&1; then
            echo "WARNING: $1 left Git LFS pointer files instead of the weights."
            return 1
        fi
        rmdir "$OUTPUT_DIR" 2>/dev/null || true   # only if it is an empty directory
        mv "$PART" "$OUTPUT_DIR"
        echo "HF model downloaded successfully via $1: $OUTPUT_DIR"
    }

    # METHOD 1: Git clone from ModelScope (needs git-lfs for the weights)
    if [[ -n "${HF_MODELSCOPE_URL:-}" ]]; then
        if command -v git &>/dev/null && git lfs version &>/dev/null; then
            echo "Downloading Hugging Face format model from ModelScope (git clone)..."
            echo "Source: $HF_MODELSCOPE_URL"
            rm -rf "$PART"
            if GIT_TERMINAL_PROMPT=0 git clone --depth 1 "$HF_MODELSCOPE_URL" "$PART" && finish_hf "ModelScope (git clone)"; then
                exit 0
            fi
            rm -rf "$PART"
        else
            echo "NOTE: skipping git clone: it needs git and git-lfs (Ubuntu/Debian: sudo apt install git git-lfs)."
        fi
    fi

    # METHOD 2: modelscope SDK (private venv)
    if [[ -n "${HF_MODELSCOPE_URL:-}" ]]; then
        echo "Trying the modelscope SDK..."
        echo "Source: https://www.modelscope.cn/models/$HF_REPO"
        if tools_venv modelscope; then
            rm -rf "$PART"
            if "$TOOLS_VENV/bin/python" -c 'import sys
from modelscope import snapshot_download
snapshot_download(sys.argv[1], cache_dir=sys.argv[2], local_dir=sys.argv[2])' "$HF_REPO" "$PART" \
                && finish_hf "modelscope SDK"; then
                exit 0
            fi
            rm -rf "$PART"
        fi
    fi

    # METHOD 3: Hugging Face CLI (no auth required for public models): the
    # installed "hf" if there is one, else huggingface_hub in the private venv.
    echo "Trying Hugging Face CLI..."
    HF_BIN="$(command -v hf || true)"
    if [[ -z "$HF_BIN" ]] && tools_venv 'huggingface_hub>=0.34'; then
        HF_BIN="$TOOLS_VENV/bin/hf"
    fi
    if [[ -n "$HF_BIN" && -x "$HF_BIN" ]]; then
        echo "Source: https://huggingface.co/$HF_REPO"
        rm -rf "$PART"
        if "$HF_BIN" download "$HF_REPO" --local-dir "$PART" && finish_hf "Hugging Face CLI"; then
            exit 0
        fi
        rm -rf "$PART"
    fi

    # METHOD 4: Custom mirror (a .tar.gz of the model directory)
    if [[ -n "${HF_MODEL_MIRROR:-}" ]]; then
        echo "Trying custom mirror: $HF_MODEL_MIRROR"
        TARBALL="$(mktemp)"
        rm -rf "$PART" && mkdir -p "$PART"
        if curl -L --fail "$HF_MODEL_MIRROR" -o "$TARBALL" \
            && tar -xzf "$TARBALL" -C "$PART" --strip-components=1 \
            && finish_hf "custom mirror"; then
            rm -f "$TARBALL"
            exit 0
        fi
        rm -f "$TARBALL"
        rm -rf "$PART"
    fi

    echo "ERROR: All download methods failed. Please manually place the HF model in $OUTPUT_DIR"
    echo "You can download it from: https://huggingface.co/$HF_REPO"
    if [[ -n "${ASIDE:-}" ]]; then echo "The earlier incomplete download is in $ASIDE"; fi
    exit 1
else
    echo "ERROR: Unknown format '$FORMAT'. Use 'gguf' or 'hf'."
    exit 1
fi