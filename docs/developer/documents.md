# Reading documents

The Coordinator turns the documents that people upload into text (#281), so that a model can answer questions about them. The code is `nettrades-reader/` (the service that opens documents) and `src/core/documents.py` (who asks it).

## The API

```bash
curl -X POST "$COORDINATOR/api/documents/read?name=contract.docx" \
     -H "Authorization: Bearer $TOKEN" --data-binary @contract.docx
```

```json
{
  "media_type": "application/pdf",
  "parts": [{"page": 1, "heading": "", "text": "Either side can end this contract …"}],
  "cut": false,
  "without_text": [2]
}
```

| Field | Meaning |
|---|---|
| `parts` | The text in order. `page` is the number a reader sees: of the page, the slide or the sheet. `heading` is the title above the text, or the name of the sheet |
| `cut` | There was more text than is read: 5 million characters, about 2,000 pages |
| `without_text` | Pages that have no text, such as scans. Text recognition isn't built in |

Nothing is stored. Signed-in people and services with the service key can use it; application keys can't. The largest document is the one of [Files](files.md#what-is-accepted), 50 MB unless an administrator changes it.

The web chat uses it for attached files, up to 10 MB each.

## What is read

| Type | Parts |
|---|---|
| PDF | Pages |
| Word, OpenDocument text | Sections under their headings, tables as rows, footnotes |
| Excel, OpenDocument spreadsheets | Sheets. The values as last computed, dates as `2026-05-08` |
| PowerPoint, OpenDocument presentations | Slides, with the speaker's notes |
| Text, Markdown, CSV, JSON | As it is; Markdown in sections |

**What a person doesn't see in an office document isn't read either:** hidden text, sheets, rows and slides, and what was deleted with changes tracked. Nobody could check an answer that comes from there. A PDF is the exception: the words that text recognition adds to a scan are invisible too.

A document with a password can't be read. The older formats `.doc`, `.xls` and `.ppt` aren't accepted.

## Why a service of its own

A document can be made to attack the program that opens it. So neither the Coordinator nor the web app opens one. The service `document-reader` does, and it has

- **no way out:** a network of its own, with the Coordinator as the only neighbour and no internet;
- **nothing to take:** no password, no key, no database and no volume. Its files can't be changed;
- **one process for each document,** with at most 60 seconds of the processor, 768 MB of memory, no new files and no further processes. It ends with its document, and can't look into the process that receives the others.

When it is away, attaching a document says so. Everything else goes on.

## Size

`READER_AT_ONCE` (2) documents are read at the same time and 20 can wait; more are asked to come back. A usual document takes less than a second. To read more at once, raise `READER_AT_ONCE` in `deploy/docker/.env` together with `mem_limit` and the size of `/tmp` in `docker-compose.yaml`: each needs up to 1 GB.

It keeps nothing, so several of them can run side by side on a larger installation.

## Tested with

`test_document_reader.py` makes its documents part by part, also those that attack. Before a new version of PDFium or a change of `formats.py`, also read a public collection, such as the test files of Apache POI and pdf.js. The first version read 2,055 of them, among them many that were made to break programs. It refused 75 with a reason, and none stopped the service.
