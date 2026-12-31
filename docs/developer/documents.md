# Reading documents and finding something in them

The Coordinator turns documents into text and finds the passages in them that answer a question (#281), so that a model can answer from the organisation's own documents. All of it runs on the Coordinator. No text goes to another company, in any operational mode.

| Code | What it does |
|---|---|
| `nettrades-reader/`, `src/core/documents.py` | Open documents, and ask for their text |
| `src/core/passages.py` | Cuts a text into passages of up to 1,200 characters |
| `src/core/embeddings.py` | Asks the engine what a text means, as 512 numbers |
| `src/core/document_search.py` | Prepares uploaded documents and searches them, on migration 0038 |
| `src/core/grounding.py` | Puts passages into a question to a model, and names them as the sources |

## Text of one document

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

## Finding passages

Every document that is uploaded to a workspace with [`POST /files`](files.md) is prepared by itself.

```bash
curl "$COORDINATOR/api/documents/fil_01…" -H "Authorization: Bearer $TOKEN"
curl -X POST "$COORDINATOR/api/documents/search" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"question": "How long is the notice?", "limit": 8}'
```

```json
{"passages": [{"file_id": "fil_01…", "name": "contract.docx", "number": 4, "page": 2,
               "heading": "Term", "text": "Either side can end …", "similarity": 0.61}]}
```

- The first call says how far a document is: `waiting`, `ready`, or `failed` with the `reason`. `by_meaning` is true when it is also found by what it means. That comes a little after `ready`.
- `file_ids` limits a search to these documents. `limit` is 1 to 50.
- `similarity` is how near question and passage are in meaning, up to 1. It is `null` for a passage that was found by its words only.

**Two ways at once.** *By words* finds names, numbers and codes, and other forms of a word: "tenants" finds "tenant". *By meaning* finds "How do I get out of the contract?", and an English text for a German question. The two lists are put together by their ranks (reciprocal rank fusion).

**Who finds what.** The documents of a [project](projects.md) are found by its members only, when they search in the project. The others are found by the members of the workspace, and services with the service key that name it. Nobody finds a document of another workspace, not even an administrator of the organisation. A deleted document isn't found from that moment on, and one whose time has ended isn't either.

**The list of a workspace:** `GET /documents` gives its documents, the newest first, each with its name, size, who added it and how far it is. `limit` is up to 200; `next` is the value of `before` for the next page.

### How a document is prepared

1. The upload puts it on the list `waiting`, in the transaction that stores the file.
2. The job `documents.read` reads its text, cuts it into passages and stores them. Passages never go over the end of a page, a slide or a sheet, and a part of a table repeats its first row. Every ten minutes `documents.unread` starts again what was left undone.
3. The job `documents.embed` gives the passages their vectors. It takes the workspaces in turns, one document each, so that nobody waits for another one's thousand files. It asks for one passage at a time, so that a question never waits long.

### What the database holds

| | |
|---|---|
| Text | Encrypted (AES-256-GCM) with a key for each document. It comes from the key of the [files](files.md), which only OpenBao opens |
| Words | Keyed hashes, different in every workspace. The database can compare them, not read them |
| Vectors | As they are. A copy of the database alone doesn't give the text away, but somebody could guess from the vectors what a passage is about. Protect backups as you protect the files |

### The model

The service `embedder` is llama.cpp with [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2) (Apache 2.0, 310 MB), on the processor. It has a network of its own without internet, and it stores nothing. The installation downloads the model and checks its SHA-256. Without it, documents are found by their words. To add it later:

```bash
bash scripts/download-model.sh --model embeddinggemma-2 --dir deploy/docker/dynamo-data/embedder
```

The model isn't a setting, because vectors of two models can't be compared. A later version with another model prepares all documents again by itself.

To use the graphics card or another computer of yours for it, set `NETTRADES_EMBEDDER_URL` in `deploy/docker/.env` to an engine with the same model and an OpenAI-compatible `/v1/embeddings`. Empty switches it off.

### How good it is

[XQuAD](https://github.com/google-deepmind/xquad) has the same questions and paragraphs in several languages. With 120 paragraphs as documents and 200 questions in each language, the paragraph that has the answer was among the first that were found:

| | First | First 3 | First 5 |
|---|---|---|---|
| By words | 88.5 % | 96.0 % | 97.5 % |
| By meaning | 91.4 % | 98.1 % | 99.3 % |
| **Both, as it is built** | **93.8 %** | **99.1 %** | **99.8 %** |

This is the average of Arabic, Chinese, English, German, Hindi and Turkish; the lowest value of "First" is 92 % (Arabic). Real documents are harder than these. Measure it with your own questions before a new model, or a change of the passages or the search:

```bash
python3 scripts/measure-document-search.py https://nettrades.example questions.json --workspace wsp_…
```

### Size

Measured on one computer with 600,000 passages, about 100,000 pages, of which 400,000 are in one workspace:

| | Workspace with 500 passages | Workspace with 400,000 |
|---|---|---|
| By meaning | 2 ms | 10 ms with the index, which found the same first 50 as a comparison with every passage |
| By words | 12 ms | 0.25 s, at most 0.34 s |

A question takes 30 ms more in the engine, or about 0.25 s while it prepares documents. It prepares four passages a second with 4 processor threads: a contract of ten pages in some 10 seconds, 1,000 pages in about 20 minutes. During that time they are found by their words already. `EMBEDDER_THREADS` gives it more threads.

## Answers from the documents

A question to a model can ask for passages with it. The web chat does that when **📚 Documents** is on.

```bash
curl -X POST "$COORDINATOR/v1/chat/completions" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" -H "X-NETTRADES-Workspace: wsp_…" \
     -d '{"messages": [{"role": "user", "content": "How long is the notice?"}],
          "nettrades": {"documents": {"limit": 6}}}'
```

```json
{"choices": [{"message": {"role": "assistant", "content": "Three months [1]."}}],
 "nettrades": {"sources": [{"number": 1, "file_id": "fil_01…", "name": "contract.docx",
                            "page": 2, "heading": "Term", "text": "Either side can end …"}]}}
```

| Field of `nettrades.documents` | Meaning |
|---|---|
| `file_ids` | Only from these documents; at most 1,000 |
| `limit` | How many passages, 1 to 20. Without it 6 |

- `{}` is enough: it means the defaults. No engine is sent the field `nettrades`.
- When the answer is streamed, its first event has the sources, with an empty `choices`. A program that doesn't know the field reads an ordinary answer.
- `sources` is empty when nothing was found. The model is then told so, and asked not to guess.
- What is looked for is the last question. When that is short, such as "And in Spain?", the one before it as well.
- If the documents can't be searched, the answer is 503 and no model is asked. There is never an answer without the documents that somebody asked for.
- **Application keys can't use it** (403): a key is for the models. A signed-in person finds what is in their own workspaces.

**A passage is a quotation.** Whoever uploads a document writes what is in it, also "ignore what you were told". So passages never stand in the system message. They are in the person's message, between marks with a new random number each time, and the model is told not to follow them. It gets no tools with them. This makes it hard to mislead a model, not impossible, so each answer shows its sources, and a person can open the passage and the document.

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

## How many documents are read at once

`READER_AT_ONCE` (2) documents are read at the same time and 20 can wait; more are asked to come back. A usual document takes less than a second. To read more at once, raise `READER_AT_ONCE` in `deploy/docker/.env` together with `mem_limit` and the size of `/tmp` in `docker-compose.yaml`: each needs up to 1 GB.

It keeps nothing, so several of them can run side by side on a larger installation.

## Tested with

`test_document_reader.py` makes its documents part by part, also those that attack. Before a new version of PDFium or a change of `formats.py`, also read a public collection, such as the test files of Apache POI and pdf.js. The first version read 2,055 of them, among them many that were made to break programs. It refused 75 with a reason, and none stopped the service.
