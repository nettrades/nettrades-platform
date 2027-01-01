# Files

People upload documents, pictures, recordings and datasets to a workspace (#274). The Coordinator keeps them itself, encrypted. The code is `src/core/files.py` (who may do what), `file_store.py` (encryption and place) and `file_checks.py` (types and scanner), on migration 0026.

## The API

```
POST   /files?kind=document&name=report.pdf     the file is the body, as it is
GET    /files?kind=document&limit=50            the newest first; before= for the next page
GET    /files/{id}                              what is known about it
GET    /files/{id}/content                      the file, as a download
DELETE /files/{id}
```

```bash
curl -X POST "$COORDINATOR/api/files?kind=document&name=report.pdf" \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/octet-stream" \
     --upload-file report.pdf
```

`keep_days=30` deletes the file by itself after that time.

## Who can do what

With `?project=prj_…`, a file belongs to a [project](projects.md): only its members see it, and only who added it or a manager deletes it. This is about all other files.

- Every member of a workspace can upload, list and read its files. Nobody else can, and that includes administrators of the organisation: they have to become a member first, which is recorded.
- Who uploaded a file can delete it, and so can an administrator of the workspace.
- A person with more than one workspace names it in the header `X-NETTRADES-Workspace`. A service with the service key always does. Application keys don't work here.
- The database keeps workspaces apart too: every query runs with Row-Level Security for one workspace. Another workspace's file is "not found".

## What is accepted

| Kind | Types | Largest file |
|---|---|---|
| `document` | PDF, Word, Excel, PowerPoint, OpenDocument, text, Markdown, CSV, JSON | 50 MB |
| `image` | PNG, JPEG, WebP, GIF | 20 MB |
| `audio` | WAV, MP3, Ogg, FLAC, M4A, WebM | 200 MB |
| `dataset` | Text, CSV, JSON, JSON Lines, Parquet | 2048 MB |

An administrator changes the sizes under [Settings](settings-and-retention.md). The type is found from the content: neither the name nor the browser is believed. A text file has to be UTF-8 up to its last byte. HTML is stored as plain text, and every download is an attachment, so a browser never runs what is in a file. The file store unpacks and opens nothing, so a document can still contain macros. The text of documents is read by [a service of its own](documents.md).

A file that isn't accepted is refused with 413, 415 or 422, leaves a record and no content.

## Encryption

1. The tenant has a data key of 256 bits. OpenBao's Transit engine wraps it with the key `nettrades-files`, which never leaves OpenBao. The database holds the wrapped key only.
2. Every file has a key of its own, derived from the data key, a random salt and the file's ID (HKDF-SHA256).
3. The content is encrypted in pieces of 1 MiB with AES-256-GCM. A piece that was changed, moved, cut off or taken from another file is noticed before any of it is handed out.

So the disk, the database and a backup of both show nobody a file without OpenBao. A [backup](backup-and-restore.md) contains all three, with OpenBao sealed. On a new computer only the [recovery kit](backup-and-restore.md#recovery-kit) opens it, so **keep a recovery kit: without one the files of a restored backup can't be read.**

An upload is encrypted while it arrives. Nothing unencrypted reaches the disk.

`init-openbao.sh ensure` makes the key, also on an installation that is upgraded. The Coordinator's token can use it, but can't read, change or delete it.

## Malware scanner

Off by default. The [module](modules.md) `scanner` is ClamAV. It needs about 2 GB of memory and downloads its signatures first:

```bash
./scripts/nettrades modules add scanner
```

Your own clamd works too: give its host and port in `NETTRADES_FILE_SCANNER`. The connection isn't encrypted, so keep it on a network of your own.

With a scanner, a file is available only after the scanner found nothing. When the scanner can't be reached, uploads are refused. It checks files up to 512 MB (`NETTRADES_SCAN_MAX_MB`), and refuses larger ones. Without internet, set `NETTRADES_CLAMAV_MIRROR` to your own copy of the signatures.

## Deleting

A deleted file can't be opened from that moment. An hourly job removes its content after `retention.deleted_files_days` (7): a backup of the database made in between still finds what it lists. The job also hides files that have expired and removes uploads that were cut off.

The records of uploads and deletions stay for `retention.file_changes_days`. They have the size and the SHA-256, but no name.

## Size

Measured on a computer with 24 threads, with a file store on an SSD:

| | |
|---|---|
| One file of 1000 MB | 350 MB a second in, 15 MB of memory |
| 40 files of 20 MB at the same time | 1.4 seconds, 250 MB of memory |
| A page of a workspace's list, 1 million files in the table | 2.4 ms |

An upload is refused when less than 5 % of the disk, or 2 GB, would stay free: the database needs room too.

Equal files are stored twice. Merging them would tell one workspace that another has the same file.

## Another place

`LocalStore` in `file_store.py` keeps the objects in the volume `files_data`. Several replicas on one computer share it. Replicas on several computers need a shared place, such as an S3 bucket: a class with the same four methods, `room()`, `create()`, `read()` and `delete()`. It gets only encrypted bytes.
