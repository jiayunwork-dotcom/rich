import io
import os
import sys
import tempfile

import pytest

from rich.console import Console, load_sealed_record
from rich.file_proxy import FileProxy

_SEAL_KEY = b"0123456789abcdef0123456789abcdef"


def _sealing_console() -> Console:
    return Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=("TOKEN7",),
    )


def test_empty_bytes():
    console = Console()
    file_proxy = FileProxy(console, sys.stdout)
    # File should raise TypeError when writing bytes
    with pytest.raises(TypeError):
        file_proxy.write(b"")  # type: ignore
    with pytest.raises(TypeError):
        file_proxy.write(b"foo")  # type: ignore


def test_flush():
    file = io.StringIO()
    console = Console(file=file)
    file_proxy = FileProxy(console, file)
    file_proxy.write("foo")
    assert file.getvalue() == ""
    file_proxy.flush()
    assert file.getvalue() == "foo\n"


def test_new_lines():
    file = io.StringIO()
    console = Console(file=file)
    file_proxy = FileProxy(console, file)
    file_proxy.write("-\n-")
    assert file.getvalue() == "-\n"
    file_proxy.flush()
    assert file.getvalue() == "-\n-\n"


def test_seal_consumes_proxy_tail():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    file_proxy.write("sealed-tail")
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "sealed.json")
        console.seal_record(path, key=_SEAL_KEY, proxy=file_proxy)
        loaded = load_sealed_record(path, key=_SEAL_KEY)
        assert loaded["text"] == "sealed-tail"
    # The tail was consumed from the proxy, not printed.
    assert console.file.getvalue() == ""


def test_seal_tail_then_newline_adds_no_empty_record():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    file_proxy.write("sealed-tail")
    with tempfile.TemporaryDirectory() as directory:
        console.seal_record(
            os.path.join(directory, "sealed.json"),
            key=_SEAL_KEY,
            proxy=file_proxy,
        )
    # A newline closing the fully-sealed line only moves it to the terminal.
    file_proxy.write("\n")
    assert console.file.getvalue() == "sealed-tail\n"
    assert console.export_text() == ""


def test_seal_partial_tail_newline_transfers_remainder():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    file_proxy.write("sealed")
    with tempfile.TemporaryDirectory() as directory:
        console.seal_record(
            os.path.join(directory, "sealed.json"),
            key=_SEAL_KEY,
            proxy=file_proxy,
        )
    # Text appended after the seal is processed by the ordinary rules.
    file_proxy.write("more\nnext")
    assert console.export_text() == "more\n"
    file_proxy.flush()
    assert console.export_text() == "next\n"
    assert console.file.getvalue() == "sealedmore\nnext\n"


def test_ordinary_empty_line_still_recorded_after_seal():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    file_proxy.write("sealed-tail")
    with tempfile.TemporaryDirectory() as directory:
        console.seal_record(
            os.path.join(directory, "sealed.json"),
            key=_SEAL_KEY,
            proxy=file_proxy,
        )
    file_proxy.write("\n")
    # A second, genuinely empty newline still creates a record entry.
    file_proxy.write("\n")
    assert console.export_text() == "\n"


def test_seal_failure_leaves_proxy_tail_intact():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    file_proxy.write("café")
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "sealed.json")
        with pytest.raises(ValueError):
            console.seal_record(path, key=_SEAL_KEY, proxy=file_proxy)
        assert not os.path.exists(path)
    # The tail was not consumed and can still be flushed.
    file_proxy.flush()
    assert console.file.getvalue() == "café\n"
    assert console.export_text() == "café\n"


def test_seal_tail_redaction_uses_proxy_context():
    console = _sealing_console()
    file_proxy = FileProxy(console, console.file)
    console.print("prefix TOKE", end="")
    file_proxy.write("N7 suffix")
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "sealed.json")
        console.seal_record(path, key=_SEAL_KEY, proxy=file_proxy)
        loaded = load_sealed_record(path, key=_SEAL_KEY)
    assert loaded["text"] == "prefix ****** suffix"
    assert "TOKEN7" not in loaded["html"]
