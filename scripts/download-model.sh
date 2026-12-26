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
#   The models in PINNED_MODELS below, and deepseek-*, come from Hugging
#   Face or ModelScope under one pinned SHA-256. PINNED_MODELS has the same
#   files as launcher/model-catalog.js (launcher/test/download-script.test.js
#   checks that the two agree).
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
#   2026-12-24: The pinned models are one table (PINNED_MODELS), each at a
#               fixed commit on both sites, with the Launcher's new
#               catalogue in it.
# =============================================================================

set -euo pipefail

# Defaults
MODEL_NAME="${MODEL_NAME:-deepseek-1.5b}"
FORMAT="${FORMAT:-gguf}"   # gguf or hf
OUTPUT_DIR="${OUTPUT_DIR:-}"
OUTPUT_FILE=""
MODEL_SITE="${MODEL_SITE:-huggingface}"   # the site tried first
PRINT_SOURCES=0

# -----------------------------------------------------------------------------
# Pinned GGUF models: the models of launcher/model-catalog.js, and the small
# qwen3-0.6b the staging test installs, and embeddinggemma-2, which finds
# passages of documents (the service embedder) and is no model to chat with.
# The Launcher's tests check that the two agree. One line for each:
#   name | GGUF repository (the same name on both sites) | file
#        | commit on Hugging Face | commit on ModelScope | SHA-256
#        | repository of the original weights, for --format hf
# A commit, not "main": a file the publisher uploads again later must not
# break the download of the one that is pinned here.
# For a new line: node launcher/build-scripts/model-pins.js <repository> <file>
# -----------------------------------------------------------------------------
PINNED_MODELS='
qwen3-0.6b|unsloth/Qwen3-0.6B-GGUF|Qwen3-0.6B-Q4_K_M.gguf|50968a4468ef4233ed78cd7c3de230dd1d61a56b|6091bc857fe0dffa19c581a7ccc7def1b126ff54|ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a|Qwen/Qwen3-0.6B
qwen3.5-0.8b|unsloth/Qwen3.5-0.8B-GGUF|Qwen3.5-0.8B-Q4_K_M.gguf|6ab461498e2023f6e3c1baea90a8f0fe38ab64d0|88467eb7c8e3b6e7894c794f373050d4dbc6ae8a|bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517|Qwen/Qwen3.5-0.8B
qwen3.5-2b|unsloth/Qwen3.5-2B-GGUF|Qwen3.5-2B-Q4_K_M.gguf|f6d5376be1edb4d416d56da11e5397a961aca8ae|90057e31161eb95cc0bc1413c4f53b44de9b49c8|aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223|Qwen/Qwen3.5-2B
qwen3.5-4b|unsloth/Qwen3.5-4B-GGUF|Qwen3.5-4B-Q4_K_M.gguf|e87f176479d0855a907a41277aca2f8ee7a09523|167b4afc359863325cb4164418c715421b4e9118|00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4|Qwen/Qwen3.5-4B
gemma-4-e4b|google/gemma-4-E4B-it-qat-q4_0-gguf|gemma-4-E4B_q4_0-it.gguf|4b4a2c1d584be7264f87aac328a1bc739ce81b6c|951f984cd19bb29dd003b7a823b6e9ea0f402680|676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee|google/gemma-4-E4B-it
qwen3.5-9b|unsloth/Qwen3.5-9B-GGUF|Qwen3.5-9B-Q4_K_M.gguf|3885219b6810b007914f3a7950a8d1b469d598a5|ae90f0d1c1be2b9250b0ef68265615f6fe3c777b|03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8|Qwen/Qwen3.5-9B
gemma-4-12b|google/gemma-4-12B-it-qat-q4_0-gguf|gemma-4-12b-it-qat-q4_0.gguf|29d097773436b69ff9feafd636ab4cf873786537|caefce2fdf0f1ec67d46e4513db200c035cf07e3|93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b|google/gemma-4-12B-it
gemma-4-26b|google/gemma-4-26B-A4B-it-qat-q4_0-gguf|gemma-4-26B_q4_0-it.gguf|d1c082be9cf3c8a514acf63b8761f4b41935842e|904db1ffcd7df46c475c578badfe14a2740bfc16|3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d|google/gemma-4-26B-A4B-it
qwen4-35b|lmstudio-community/Qwen4-35B-A3B-GGUF|Qwen4-35B-A3B-Q4_K_M.gguf|bfb8d610311d828f233e15a756c7e99210ec1bf2|e4276c2537d0c9cc3c706f09a389414845268b19|f471cd0986419792f35f7f8459f710490375c91eec7960a3a72bbde8fd50b88b|Qwen/Qwen4-35B-A3B
muse-glimmer-30b|meta-models/Muse-Glimmer-1.5-30B-GGUF|Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf|916bf4e6737f6e99751310a7d4c569f21da516aa|0bbb15e57d04ab2901f50abc9e98e920c99ce9e7|ded20b3bb3e98b9872a53e6e4c59b4b2e4c77d793c9559ac5c534d415addeb91|meta-models/Muse-Glimmer-1.5-30B
nanbeige-3b|Nanbeige/Nanbeige4.3-3B-GGUF|Nanbeige4.3-3B-Q4_K_M.gguf|fe50591c889c2beeb957f0bc39a9bec23783846f|58c4ceb2193578bd85c3952634db135a7c9dad71|13e6af49c47760a4f05cb438ca6d0828ff351f937e9f3fd78ae87a54b23c67d8|Nanbeige/Nanbeige4.3-3B
embeddinggemma-2|ggml-org/embeddinggemma-2-GGUF|embeddinggemma-2-Q8_0.gguf|6ea3e3a309d12a4779cfda98b8c19800d2d5da71|5ad9578640eeb5229d2b761af891a977c92e88ae|2188ac1deca4b77dffefd603c2776a9d76d9d74ec01841392982ebb840b09135|google/embeddinggemma-2
'
MODEL_NAMES="$(awk -F'|' 'NF == 7 {printf "%s ", $1}' <<<"$PINNED_MODELS")deepseek-1.5b deepseek-7b fanar-9b audar-asr qwen3-asr"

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
            echo "Usage: $0 [--model <name>] [--format gguf|hf] [--dir /path/to/models] [--output /path/to/file] [--site huggingface|modelscope] [--print-sources]"
            echo "Models: $MODEL_NAMES"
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
        # A pinned model: seven fields, the first of them this name.
        PINNED="$(awk -F'|' -v name="$MODEL_NAME" 'NF == 7 && $1 == name' <<<"$PINNED_MODELS")"
        if [[ -z "$PINNED" ]]; then
            echo "ERROR: Unknown model '$MODEL_NAME'."
            echo "Available: $MODEL_NAMES"
            exit 1
        fi
        IFS='|' read -r _ GGUF_REPO DEFAULT_FILE_GGUF HF_COMMIT MS_COMMIT GGUF_SHA256 HF_REPO <<<"$PINNED"
        HF_GGUF_URL="https://huggingface.co/${GGUF_REPO}/resolve/${HF_COMMIT}/${DEFAULT_FILE_GGUF}"
        MS_GGUF_URL="https://www.modelscope.cn/models/${GGUF_REPO}/resolve/${MS_COMMIT}/${DEFAULT_FILE_GGUF}"
        HF_MODELSCOPE_URL="https://www.modelscope.cn/models/${HF_REPO}.git"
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