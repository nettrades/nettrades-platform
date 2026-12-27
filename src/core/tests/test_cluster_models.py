"""The model files an RPC cluster can run (#480): what cluster_models.py
reads from a GGUF file, and which files it refuses."""

import struct

import pytest

import cluster_models as cm
import gguf_files as gguf


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(cm, "FOLDER", tmp_path / "models")
    (tmp_path / "models").mkdir()
    return tmp_path / "models"


def refused(file) -> str:
    with pytest.raises(cm.BadFile) as e:
        cm.read(file)
    assert e.value.message == str(e.value)
    return e.value.message


def test_size_layers_and_conversation_come_from_the_file(folder):
    gguf.write(
        folder / "acme" / "Assistant-Q4_K_M.gguf",
        size_mb=1000,
        layers=32,
        context=40960,
    )
    m = cm.read("acme/Assistant-Q4_K_M.gguf")
    assert m == cm.ModelFile(
        file="acme/Assistant-Q4_K_M.gguf",
        name="Assistant-Q4_K_M",
        size_mb=1000,
        layers=32,
        context_tokens=40960,
    )
    # The workers need room for the conversations too.
    assert m.needs_mb == 1150
    assert m.public() == {
        "file": "acme/Assistant-Q4_K_M.gguf",
        "name": "Assistant-Q4_K_M",
        "size_mb": 1000,
        "needs_mb": 1150,
        "layers": 32,
        "context_tokens": 40960,
    }


def test_other_entries_before_the_needed_ones_are_passed_over(folder):
    words = b"".join(gguf.text(w) for w in ("a", "bc", "def"))
    first = [
        gguf.entry(
            "tokenizer.ggml.tokens",
            gguf.ARRAY,
            struct.pack("<IQ", gguf.STRING, 3) + words,
        ),
        gguf.entry(
            "tokenizer.ggml.scores",
            gguf.ARRAY,
            struct.pack("<IQ", 6, 2) + struct.pack("<ff", 1.0, 2.0),
        ),
        gguf.entry("general.block_count", gguf.UINT32, struct.pack("<I", 99)),
        gguf.entry("general.is_big", 7, b"\x01"),
        gguf.entry("qwen3.rope.freq_base", 6, struct.pack("<f", 1e6)),
    ]
    gguf.write(folder / "a.gguf", first=first, layers=28)
    assert cm.read("a.gguf").layers == 28


def test_a_model_in_several_files_is_one_model(folder):
    for n in (1, 2, 3):
        gguf.write(folder / f"big-0000{n}-of-00003.gguf", size_mb=100 * n)
    m = cm.read("big-00001-of-00003.gguf")
    assert (m.name, m.size_mb) == ("big", 600)
    assert [x.file for x in cm.files()[0]] == ["big-00001-of-00003.gguf"]
    assert "first file" in refused("big-00002-of-00003.gguf")
    (folder / "big-00003-of-00003.gguf").unlink()
    assert "big-00003-of-00003.gguf" in refused("big-00001-of-00003.gguf")


@pytest.mark.parametrize(
    "file",
    [
        "",
        "../secret.gguf",
        "a/../../secret.gguf",
        "/etc/x.gguf",
        "a//b.gguf",
        ".hidden.gguf",
        "-m.gguf",
        "a.gguf\nRPC_BACKENDS=1.2.3.4:5",
        "a b.gguf",
        "model.bin",
        "x" * 300 + ".gguf",
        None,
        7,
    ],
)
def test_only_plain_names_below_the_folder_are_read(folder, file):
    gguf.write(folder.parent / "secret.gguf")
    assert refused(file) == "the file's name is not valid"


def test_what_is_not_a_model_is_refused_with_the_reason(folder):
    assert "there is no file gone.gguf" in refused("gone.gguf")
    (folder / "text.gguf").write_text("hello, this is no model at all")
    assert "not a GGUF model file" in refused("text.gguf")
    gguf.write(folder / "eyes.gguf", architecture="clip")
    assert "not a language model" in refused("eyes.gguf")
    gguf.write(folder / "none.gguf", layers=0)
    assert "not a language model" in refused("none.gguf")
    gguf.write(folder / "old.gguf", version=1)
    assert "not a GGUF model file" in refused("old.gguf")
    (folder / "folder.gguf").mkdir()
    assert "can't be read" in refused("folder.gguf")


def test_a_model_that_only_searches_is_not_for_a_cluster(folder):
    why = "this model is for searching in documents, not for chat"
    gguf.write(folder / "bert.gguf", architecture="bert")
    assert why in refused("bert.gguf")
    # A chat model's architecture, made into one for searching: it says how the
    # numbers of a text become one, before or after the other entries.
    for place in ("first", "last"):
        pooling = gguf.entry("qwen3.pooling_type", 4, b"\x03\0\0\0")
        gguf.write(folder / "search.gguf", **{place: [pooling]})
        assert why in refused("search.gguf")
    none = gguf.entry("qwen3.pooling_type", 4, b"\0\0\0\0")
    gguf.write(folder / "chat.gguf", last=[none])
    assert cm.read("chat.gguf").layers == 24


def test_a_damaged_file_gives_an_error_and_nothing_else(folder):
    """Cut off anywhere, or with a length that can't be true."""
    whole = gguf.model(first=[gguf.entry("x.y", gguf.STRING, gguf.text("z" * 50))])
    needed = whole.index(b"tokenizer.ggml.model") - 8
    for end in range(needed):
        (folder / "cut.gguf").write_bytes(whole[:end])
        refused("cut.gguf")
    huge = struct.pack("<Q", 1 << 62)
    for bad in (
        b"GGUF" + struct.pack("<IQ", 3, 0) + huge,  # entries
        b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + huge,  # a key's length
        gguf.model(first=[gguf.entry("x.y", gguf.STRING, huge)]),
        gguf.model(first=[gguf.entry("x.y", gguf.ARRAY, b"\4\0\0\0" + huge)]),
        gguf.model(first=[gguf.entry("x.y", 77, b"")]),
        gguf.model(
            first=[gguf.entry("a.block_count", gguf.STRING, gguf.text("x"))]
        ).replace(b"a.block_count" + b"\x08", b"a.block_count" + b"\x06"),
        # Lists in lists in lists.
        gguf.model(
            first=[
                gguf.entry(
                    "x.y",
                    gguf.ARRAY,
                    struct.pack("<IQ", gguf.ARRAY, 1) * 6,
                )
            ]
        ),
    ):
        (folder / "bad.gguf").write_bytes(bad)
        refused("bad.gguf")


def test_a_name_that_applications_can_ask_for(folder):
    gguf.write(folder / "a+b=c@v3.gguf")
    assert cm.read("a+b=c@v3.gguf").name == "a+b-c@v3"


def test_the_list_has_what_can_run_and_says_why_the_rest_can_not(folder):
    gguf.write(folder / "zeta.gguf")
    gguf.write(folder / "one" / "two" / "Alpha.gguf")
    gguf.write(folder / "one" / "two" / "three" / "deep.gguf")
    gguf.write(folder / "one" / "two" / "three" / "four" / "deeper.gguf")
    gguf.write(folder / ".cache" / "hidden.gguf")
    gguf.write(folder / "zeta-mmproj-F16.gguf", architecture="clip")
    (folder / "bad.gguf").write_text("no")
    (folder / "with space.gguf").write_bytes(gguf.model())
    (folder / "notes.txt").write_text("x")
    good, bad = cm.files()
    assert [m.file for m in good] == [
        "one/two/Alpha.gguf",
        "one/two/three/deep.gguf",
        "zeta.gguf",
    ]
    assert bad == [
        {"file": "bad.gguf", "why_not": "this is not a GGUF model file"},
        {"file": "with space.gguf", "why_not": "the file's name is not valid"},
    ]


def test_a_folder_that_is_not_there_has_no_models(folder, monkeypatch):
    monkeypatch.setattr(cm, "FOLDER", folder / "missing")
    assert cm.files() == ([], [])
