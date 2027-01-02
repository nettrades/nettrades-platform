# =============================================================================
# FILE: deploy/training/licences.py
# PURPOSE:
#   Stops the build of the training image when something in it has a licence that
#   nobody has looked at (#945). Customers train their own models with this
#   image, and NETTRADES is sold to them. So it may hold only what may be used for
#   that without paying, without showing one's own source code, and whoever one is.
#
#   It reads two things, because the first doesn't always say what the second does:
#     1. what each package says about itself (its metadata)
#     2. the line "SPDX-License-Identifier" in each Python file of it
#
#   WHEN IT STOPS A BUILD: read the licence of what it names. Put it into ALLOWED
#   (or LOOKED_AT, for a package that doesn't say it properly) only when it fits
#   the sentence above. Otherwise stay with the version before, or do without it.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""Every licence in this Python is one that was looked at, or exit code 1."""

import re
import sys
from importlib.metadata import distributions

ALLOWED = {
    "0BSD", "Apache-2.0", "Apache-2.0 WITH LLVM-exception", "BSD-2-Clause",
    "BSD-3-Clause", "BSL-1.0", "CC0-1.0", "CNRI-Python", "ISC", "MIT", "MPL-2.0",
    "PSF-2.0", "Python-2.0", "Unlicense", "Zlib",
}  # fmt: skip
# Words of older packages, for the same licences.
WORDS = {
    "apache": "Apache-2.0", "apache 2.0": "Apache-2.0",
    "apache 2.0 license": "Apache-2.0", "apache software license": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause", "mit license": "MIT", "isc license": "ISC",
    "isc license (iscl)": "ISC",
}  # fmt: skip
# NVIDIA's libraries for its graphics cards. Free to use, closed source, and under
# NVIDIA's own terms, which the person who builds this image gets with them.
NVIDIA = re.compile(r"nvidia-[a-z0-9-]+|cuda-toolkit")
# Packages that say nothing, or not in these words, and what their licence is.
LOOKED_AT = {}
# The same for a single file, so that the odd name is accepted there and nowhere else.
LOOKED_AT_FILES = {
    # NVIDIA's own short name. The text below it is the whole Apache License 2.0 notice.
    "peft/tuners/lora/te.py": "Apache-2.0",
}


def parts(text):
    """The licences in "A AND (B OR C)". Each one has to be allowed."""
    text = text.replace("(", " ").replace(")", " ")
    return [p.strip() for p in re.split(r"\s+(?:AND|OR)\s+", text) if p.strip()]


def unknown(text):
    """Those in the text that nobody has looked at."""
    whole = WORDS.get(text.strip().lower())
    found = [whole] if whole else parts(text)
    return [p for p in found if WORDS.get(p.lower(), p) not in ALLOWED]


def of_package(package):
    """What a package says about its licence, the clearest first."""
    about = package.metadata
    if about.get("License-Expression"):
        return about["License-Expression"]
    kinds = [c.split("::")[-1].strip() for c in about.get_all("Classifier") or []
             if c.startswith("License ::")]  # fmt: skip
    short = (about.get("License") or "").strip()
    if short and len(short) < 60:
        return short
    return " AND ".join(kinds)


def problems(packages):
    for package in packages:
        name = re.sub(r"[-_.]+", "-", package.metadata["Name"]).lower()
        if not NVIDIA.fullmatch(name):
            said = LOOKED_AT.get(name) or of_package(package)
            if not said:
                yield f"{name}: it doesn't say what its licence is"
            for licence in unknown(said):
                yield f"{name}: {licence}"
        for file in package.files or ():
            if file.suffix != ".py":
                continue
            try:
                with open(file.locate(), encoding="utf-8", errors="replace") as f:
                    top = f.read(4096)
            except FileNotFoundError:
                continue
            for line in re.findall(r"^\W*SPDX-License-Identifier:(.*)$", top, re.M):
                said = LOOKED_AT_FILES.get(str(file)) or line.strip(" \t\r*/#")
                for licence in unknown(said):
                    yield f"{name}: {licence}, in {file}"


if __name__ == "__main__":
    found = sorted(set(problems(distributions())))
    for line in found:
        print("licence not looked at:", line)
    sys.exit(1 if found else 0)
