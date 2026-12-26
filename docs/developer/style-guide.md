
# Style Guide

This document defines the coding standards for the NETTRADES.AI platform.

---

## Overview

We follow:

- **Python**: PEP 8, formatted with `black` and `isort`, checked with `ruff`
- **JavaScript**: standard modules without a framework; the Launcher and the web pages share their screens
- **Documentation**: Markdown with MkDocs

---

## Python Style Guide

### PEP 8

Follow [PEP 8](https://peps.python.org/pep-0008/) with these additions:

```python
# Good
def calculate_match_score(candidate, job):
    pass

# Bad
def calculate_match_score( candidate, job ):
    pass

```
