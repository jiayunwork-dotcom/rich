import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
from typing import Any, Callable, Optional, Tuple, Type, Union
from unittest import mock

import pytest

from rich import errors
from rich._null_file import NullFile
from rich.color import ColorSystem
from rich.console import (
    CaptureError,
    Console,
    ConsoleDimensions,
    ConsoleOptions,
    ScreenUpdate,
    group,
    load_sealed_record,
)
from rich.control import Control
from rich.measure import measure_renderables
from rich.padding import Padding
from rich.pager import SystemPager
from rich.panel import Panel
from rich.region import Region
from rich.segment import Segment
from rich.status import Status
from rich.style import Style
from rich.text import Text

os.get_terminal_size


def test_dumb_terminal() -> None:
    console = Console(force_terminal=True, _environ={})
    assert console.color_system is not None

    console = Console(force_terminal=True, _environ={"TERM": "dumb"})
    assert console.color_system is None
    width, height = console.size
    assert width == 80
    assert height == 25


def test_soft_wrap() -> None:
    console = Console(file=io.StringIO(), width=20, soft_wrap=True)
    console.print("foo " * 10)
    assert console.file.getvalue() == "foo " * 20


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_16color_terminal() -> None:
    console = Console(
        force_terminal=True, _environ={"TERM": "xterm-16color"}, legacy_windows=False
    )
    assert console.color_system == "standard"


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_truecolor_terminal() -> None:
    console = Console(
        force_terminal=True,
        legacy_windows=False,
        _environ={"COLORTERM": "truecolor", "TERM": "xterm-16color"},
    )
    assert console.color_system == "truecolor"


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_kitty_terminal() -> None:
    console = Console(
        force_terminal=True,
        legacy_windows=False,
        _environ={"TERM": "xterm-kitty"},
    )
    assert console.color_system == "256"


def test_console_options_update() -> None:
    options = ConsoleOptions(
        ConsoleDimensions(80, 25),
        max_height=25,
        legacy_windows=False,
        min_width=10,
        max_width=20,
        is_terminal=False,
        encoding="utf-8",
    )
    options1 = options.update(width=15)
    assert options1.min_width == 15 and options1.max_width == 15

    options2 = options.update(min_width=5, max_width=15, justify="right")
    assert (
        options2.min_width == 5
        and options2.max_width == 15
        and options2.justify == "right"
    )

    options_copy = options.update()
    assert options_copy == options and options_copy is not options


def test_console_options_update_height() -> None:
    options = ConsoleOptions(
        ConsoleDimensions(80, 25),
        max_height=25,
        legacy_windows=False,
        min_width=10,
        max_width=20,
        is_terminal=False,
        encoding="utf-8",
    )
    assert options.height is None
    render_options = options.update_height(12)
    assert options.height is None
    assert render_options.height == 12
    assert render_options.max_height == 12


def test_init() -> None:
    console = Console(color_system=None)
    assert console._color_system == None
    console = Console(color_system="standard")
    assert console._color_system == ColorSystem.STANDARD
    console = Console(color_system="auto")


def test_size() -> None:
    console = Console()
    w, h = console.size
    assert console.width == w

    console = Console(width=99, height=101, legacy_windows=False)
    w, h = console.size
    assert w == 99 and h == 101


@pytest.mark.parametrize(
    "is_windows,no_descriptor_size,stdin_size,stdout_size,stderr_size,expected_size",
    [
        # on Windows we'll use `os.get_terminal_size()` without arguments...
        (True, (133, 24), ValueError, ValueError, ValueError, (80, 25)),
        (False, (133, 24), ValueError, ValueError, ValueError, (80, 25)),
        # ...while on other OS we'll try to pass stdin, then stdout, then stderr to it:
        (False, ValueError, (133, 24), ValueError, ValueError, (133, 24)),
        (False, ValueError, ValueError, (133, 24), ValueError, (133, 24)),
        (False, ValueError, ValueError, ValueError, (133, 24), (133, 24)),
        (False, ValueError, ValueError, ValueError, ValueError, (80, 25)),
    ],
)
@mock.patch("rich.console.os.get_terminal_size")
def test_size_can_fall_back_to_std_descriptors(
    get_terminal_size_mock: mock.MagicMock,
    is_windows: bool,
    no_descriptor_size: Union[Tuple[int, int], Type[ValueError]],
    stdin_size: Union[Tuple[int, int], Type[ValueError]],
    stdout_size: Union[Tuple[int, int], Type[ValueError]],
    stderr_size: Union[Tuple[int, int], Type[ValueError]],
    expected_size: Tuple[int, int],
) -> None:
    def get_terminal_size_mock_impl(fileno: int = None) -> Tuple[int, int]:
        value = {
            None: no_descriptor_size,
            sys.__stdin__.fileno(): stdin_size,
            sys.__stdout__.fileno(): stdout_size,
            sys.__stderr__.fileno(): stderr_size,
        }[fileno]
        if value is ValueError:
            raise value
        return value

    get_terminal_size_mock.side_effect = get_terminal_size_mock_impl

    console = Console(legacy_windows=False)
    with mock.patch("rich.console.WINDOWS", new=is_windows):
        w, h = console.size
    assert (w, h) == expected_size


def test_repr() -> None:
    console = Console()
    assert isinstance(repr(console), str)
    assert isinstance(str(console), str)


def test_print() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print("foo")
    assert console.file.getvalue() == "foo\n"


def test_print_multiple() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print("foo", "bar")
    assert console.file.getvalue() == "foo bar\n"


def test_print_text() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print(Text("foo", style="bold"))
    assert console.file.getvalue() == "\x1b[1mfoo\x1b[0m\n"


def test_print_text_multiple() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print(Text("foo", style="bold"), Text("bar"), "baz")
    assert console.file.getvalue() == "\x1b[1mfoo\x1b[0m bar baz\n"


def test_print_json() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print_json('[false, true, null, "foo"]', indent=4)
    result = console.file.getvalue()
    print(repr(result))
    expected = '\x1b[1m[\x1b[0m\n    \x1b[3;91mfalse\x1b[0m,\n    \x1b[3;92mtrue\x1b[0m,\n    \x1b[3;35mnull\x1b[0m,\n    \x1b[32m"foo"\x1b[0m\n\x1b[1m]\x1b[0m\n'
    assert result == expected


def test_print_json_error() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    with pytest.raises(TypeError):
        console.print_json(["foo"], indent=4)


def test_print_json_data() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print_json(data=[False, True, None, "foo"], indent=4)
    result = console.file.getvalue()
    print(repr(result))
    expected = '\x1b[1m[\x1b[0m\n    \x1b[3;91mfalse\x1b[0m,\n    \x1b[3;92mtrue\x1b[0m,\n    \x1b[3;35mnull\x1b[0m,\n    \x1b[32m"foo"\x1b[0m\n\x1b[1m]\x1b[0m\n'
    assert result == expected


def test_print_json_ensure_ascii() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print_json(data={"foo": "💩"}, ensure_ascii=False)
    result = console.file.getvalue()
    print(repr(result))
    expected = '\x1b[1m{\x1b[0m\n  \x1b[1;34m"foo"\x1b[0m: \x1b[32m"💩"\x1b[0m\n\x1b[1m}\x1b[0m\n'
    assert result == expected


def test_print_json_with_default_ensure_ascii() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print_json(data={"foo": "💩"})
    result = console.file.getvalue()
    print(repr(result))
    expected = '\x1b[1m{\x1b[0m\n  \x1b[1;34m"foo"\x1b[0m: \x1b[32m"💩"\x1b[0m\n\x1b[1m}\x1b[0m\n'
    assert result == expected


def test_print_json_indent_none() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    data = {"name": "apple", "count": 1}
    console.print_json(data=data, indent=None)
    result = console.file.getvalue()
    expected = '\x1b[1m{\x1b[0m\x1b[1;34m"name"\x1b[0m: \x1b[32m"apple"\x1b[0m, \x1b[1;34m"count"\x1b[0m: \x1b[1;36m1\x1b[0m\x1b[1m}\x1b[0m\n'
    assert result == expected


def test_console_null_file(monkeypatch) -> None:
    # When stdout and stderr are null, Console.file should be replaced with NullFile
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)

    console = Console()
    assert isinstance(console.file, NullFile)


def test_log() -> None:
    console = Console(
        file=io.StringIO(),
        width=80,
        color_system="truecolor",
        log_time_format="TIME",
        log_path=False,
        _environ={},
    )
    console.log("foo", style="red")
    expected = "\x1b[2;36mTIME\x1b[0m\x1b[2;36m \x1b[0m\x1b[31mfoo                                                                        \x1b[0m\n"
    result = console.file.getvalue()
    print(repr(result))
    assert result == expected


def test_log_milliseconds() -> None:
    def time_formatter(timestamp: datetime) -> Text:
        return Text("TIME")

    console = Console(
        file=io.StringIO(), width=40, log_time_format=time_formatter, log_path=False
    )
    console.log("foo")
    result = console.file.getvalue()
    assert result == "TIME foo                                \n"


def test_print_empty() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print()
    assert console.file.getvalue() == "\n"


def test_markup_highlight() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print("'[bold]foo[/bold]'")
    assert (
        console.file.getvalue()
        == "\x1b[32m'\x1b[0m\x1b[1;32mfoo\x1b[0m\x1b[32m'\x1b[0m\n"
    )


def test_print_style() -> None:
    console = Console(file=io.StringIO(), color_system="truecolor")
    console.print("foo", style="bold")
    assert console.file.getvalue() == "\x1b[1mfoo\x1b[0m\n"


def test_show_cursor() -> None:
    console = Console(
        file=io.StringIO(), force_terminal=True, legacy_windows=False, _environ={}
    )
    console.show_cursor(False)
    console.print("foo")
    console.show_cursor(True)
    assert console.file.getvalue() == "\x1b[?25lfoo\n\x1b[?25h"


def test_clear() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, _environ={})
    console.clear()
    console.clear(home=False)
    assert console.file.getvalue() == "\033[2J\033[H" + "\033[2J"


def test_clear_no_terminal() -> None:
    console = Console(file=io.StringIO())
    console.clear()
    console.clear(home=False)
    assert console.file.getvalue() == ""


def test_get_style() -> None:
    console = Console()
    console.get_style("repr.brace") == Style(bold=True)


def test_get_style_default() -> None:
    console = Console()
    console.get_style("foobar", default="red") == Style(color="red")


def test_get_style_error() -> None:
    console = Console()
    with pytest.raises(errors.MissingStyle):
        console.get_style("nosuchstyle")
    with pytest.raises(errors.MissingStyle):
        console.get_style("foo bar")


def test_render_error() -> None:
    console = Console()
    with pytest.raises(errors.NotRenderableError):
        list(console.render([], console.options))


def test_control() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, _environ={})
    console.control(Control.clear())
    console.print("BAR")
    assert console.file.getvalue() == "\x1b[2JBAR\n"


def test_capture() -> None:
    console = Console()
    with console.capture() as capture:
        with pytest.raises(CaptureError):
            capture.get()
        console.print("Hello")
    assert capture.get() == "Hello\n"


def test_input(monkeypatch, capsys) -> None:
    def fake_input(prompt=""):
        console.file.write(prompt)
        return "bar"

    monkeypatch.setattr("builtins.input", fake_input)
    console = Console()
    user_input = console.input(prompt="foo:")
    assert capsys.readouterr().out == "foo:"
    assert user_input == "bar"


def test_input_password(monkeypatch, capsys) -> None:
    def fake_input(prompt, stream=None):
        console.file.write(prompt)
        return "bar"

    import rich.console

    monkeypatch.setattr(rich.console, "getpass", fake_input)
    console = Console()
    user_input = console.input(prompt="foo:", password=True)
    assert capsys.readouterr().out == "foo:"
    assert user_input == "bar"


def test_status() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, width=20)
    status = console.status("foo")
    assert isinstance(status, Status)


def test_justify_none() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, width=20)
    console.print("FOO", justify=None)
    assert console.file.getvalue() == "FOO\n"


def test_justify_left() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, width=20, _environ={})
    console.print("FOO", justify="left")
    assert console.file.getvalue() == "FOO                 \n"


def test_justify_center() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, width=20, _environ={})
    console.print("FOO", justify="center")
    assert console.file.getvalue() == "        FOO         \n"


def test_justify_right() -> None:
    console = Console(file=io.StringIO(), force_terminal=True, width=20, _environ={})
    console.print("FOO", justify="right")
    assert console.file.getvalue() == "                 FOO\n"


def test_justify_renderable_none() -> None:
    console = Console(
        file=io.StringIO(),
        force_terminal=True,
        width=20,
        legacy_windows=False,
        _environ={},
    )
    console.print(Panel("FOO", expand=False, padding=0), justify=None)
    assert console.file.getvalue() == "╭───╮\n│FOO│\n╰───╯\n"


def test_justify_renderable_left() -> None:
    console = Console(
        file=io.StringIO(),
        force_terminal=True,
        width=10,
        legacy_windows=False,
        _environ={},
    )
    console.print(Panel("FOO", expand=False, padding=0), justify="left")
    assert console.file.getvalue() == "╭───╮     \n│FOO│     \n╰───╯     \n"


def test_justify_renderable_center() -> None:
    console = Console(
        file=io.StringIO(),
        force_terminal=True,
        width=10,
        legacy_windows=False,
        _environ={},
    )
    console.print(Panel("FOO", expand=False, padding=0), justify="center")
    assert console.file.getvalue() == "  ╭───╮   \n  │FOO│   \n  ╰───╯   \n"


def test_justify_renderable_right() -> None:
    console = Console(
        file=io.StringIO(),
        force_terminal=True,
        width=20,
        legacy_windows=False,
        _environ={},
    )
    console.print(Panel("FOO", expand=False, padding=0), justify="right")
    assert (
        console.file.getvalue()
        == "               ╭───╮\n               │FOO│\n               ╰───╯\n"
    )


class BrokenRenderable:
    def __rich_console__(self, console, options):
        pass


def test_render_broken_renderable() -> None:
    console = Console()
    broken = BrokenRenderable()
    with pytest.raises(errors.NotRenderableError):
        list(console.render(broken, console.options))


def test_export_text() -> None:
    console = Console(record=True, width=100)
    console.print("[b]foo")
    text = console.export_text()
    expected = "foo\n"
    assert text == expected


def test_export_html() -> None:
    console = Console(record=True, width=100)
    console.print("[b]foo <script> 'test' [link=https://example.org]Click[/link]")
    html = console.export_html()
    print(repr(html))
    expected = '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="UTF-8">\n<style>\n.r1 {font-weight: bold}\n.r2 {color: #ff00ff; text-decoration-color: #ff00ff; font-weight: bold}\n.r3 {color: #008000; text-decoration-color: #008000; font-weight: bold}\nbody {\n    color: #000000;\n    background-color: #ffffff;\n}\n</style>\n</head>\n<body>\n    <pre style="font-family:Menlo,\'DejaVu Sans Mono\',consolas,\'Courier New\',monospace"><code style="font-family:inherit"><span class="r1">foo &lt;</span><span class="r2">script</span><span class="r1">&gt; </span><span class="r3">&#x27;test&#x27;</span><span class="r1"> </span><a class="r1" href="https://example.org">Click</a>\n</code></pre>\n</body>\n</html>\n'
    assert html == expected


def test_export_html_inline() -> None:
    console = Console(record=True, width=100)
    console.print("[b]foo [link=https://example.org]Click[/link]")
    html = console.export_html(inline_styles=True)
    print(repr(html))
    expected = '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="UTF-8">\n<style>\n\nbody {\n    color: #000000;\n    background-color: #ffffff;\n}\n</style>\n</head>\n<body>\n    <pre style="font-family:Menlo,\'DejaVu Sans Mono\',consolas,\'Courier New\',monospace"><code style="font-family:inherit"><span style="font-weight: bold">foo </span><span style="font-weight: bold"><a href="https://example.org">Click</a></span>\n</code></pre>\n</body>\n</html>\n'
    assert html == expected


EXPECTED_SVG = '<svg class="rich-terminal" viewBox="0 0 1238 74.4" xmlns="http://www.w3.org/2000/svg">\n    <!-- Generated with Rich https://www.textualize.io -->\n    <style>\n\n    @font-face {\n        font-family: "Fira Code";\n        src: local("FiraCode-Regular"),\n                url("https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff2/FiraCode-Regular.woff2") format("woff2"),\n                url("https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff/FiraCode-Regular.woff") format("woff");\n        font-style: normal;\n        font-weight: 400;\n    }\n    @font-face {\n        font-family: "Fira Code";\n        src: local("FiraCode-Bold"),\n                url("https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff2/FiraCode-Bold.woff2") format("woff2"),\n                url("https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff/FiraCode-Bold.woff") format("woff");\n        font-style: bold;\n        font-weight: 700;\n    }\n\n    .terminal-3526644552-matrix {\n        font-family: Fira Code, monospace;\n        font-size: 20px;\n        line-height: 24.4px;\n        font-variant-east-asian: full-width;\n    }\n\n    .terminal-3526644552-title {\n        font-size: 18px;\n        font-weight: bold;\n        font-family: arial;\n    }\n\n    .terminal-3526644552-r1 { fill: #608ab1;font-weight: bold }\n.terminal-3526644552-r2 { fill: #c5c8c6 }\n    </style>\n\n    <defs>\n    <clipPath id="terminal-3526644552-clip-terminal">\n      <rect x="0" y="0" width="1219.0" height="23.4" />\n    </clipPath>\n    \n    </defs>\n\n    <rect fill="#292929" stroke="rgba(255,255,255,0.35)" stroke-width="1" x="1" y="1" width="1236" height="72.4" rx="8"/><text class="terminal-3526644552-title" fill="#c5c8c6" text-anchor="middle" x="618" y="27">Rich</text>\n            <g transform="translate(26,22)">\n            <circle cx="0" cy="0" r="7" fill="#ff5f57"/>\n            <circle cx="22" cy="0" r="7" fill="#febc2e"/>\n            <circle cx="44" cy="0" r="7" fill="#28c840"/>\n            </g>\n        \n    <g transform="translate(9, 41)" clip-path="url(#terminal-3526644552-clip-terminal)">\n    <rect fill="#cc555a" x="0" y="1.5" width="36.6" height="24.65" shape-rendering="crispEdges"/>\n    <g class="terminal-3526644552-matrix">\n    <text class="terminal-3526644552-r1" x="0" y="20" textLength="36.6" clip-path="url(#terminal-3526644552-line-0)">foo</text><text class="terminal-3526644552-r2" x="48.8" y="20" textLength="61" clip-path="url(#terminal-3526644552-line-0)">Click</text><text class="terminal-3526644552-r2" x="1220" y="20" textLength="12.2" clip-path="url(#terminal-3526644552-line-0)">\n</text>\n    </g>\n    </g>\n</svg>\n'


def test_export_svg() -> None:
    console = Console(record=True, width=100)
    console.print(
        "[b red on blue reverse]foo[/] [blink][link=https://example.org]Click[/link]"
    )
    svg = console.export_svg()
    print(repr(svg))

    assert svg == EXPECTED_SVG


def test_export_svg_specified_unique_id() -> None:
    expected_svg = EXPECTED_SVG.replace("terminal-3526644552", "given-id")
    console = Console(record=True, width=100)
    console.print(
        "[b red on blue reverse]foo[/] [blink][link=https://example.org]Click[/link]"
    )
    svg = console.export_svg(unique_id="given-id")
    print(repr(svg))

    assert svg == expected_svg


def test_save_svg() -> None:
    console = Console(record=True, width=100)
    console.print(
        "[b red on blue reverse]foo[/] [blink][link=https://example.org]Click[/link]"
    )
    with tempfile.TemporaryDirectory() as path:
        export_path = os.path.join(path, "example.svg")
        console.save_svg(export_path)
        with open(export_path, "rt", encoding="utf-8") as svg_file:
            assert svg_file.read() == EXPECTED_SVG


def test_save_text() -> None:
    console = Console(record=True, width=100)
    console.print("foo")
    with tempfile.TemporaryDirectory() as path:
        export_path = os.path.join(path, "rich.txt")
        console.save_text(export_path)
        with open(export_path, "rt") as text_file:
            assert text_file.read() == "foo\n"


def test_save_html() -> None:
    expected = '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="UTF-8">\n<style>\n\nbody {\n    color: #000000;\n    background-color: #ffffff;\n}\n</style>\n</head>\n<body>\n    <pre style="font-family:Menlo,\'DejaVu Sans Mono\',consolas,\'Courier New\',monospace"><code style="font-family:inherit">foo\n</code></pre>\n</body>\n</html>\n'
    console = Console(record=True, width=100)
    console.print("foo")
    with tempfile.TemporaryDirectory() as path:
        export_path = os.path.join(path, "example.html")
        console.save_html(export_path)
        with open(export_path, "rt") as html_file:
            html = html_file.read()
            print(repr(html))
            assert html == expected


def test_no_wrap() -> None:
    console = Console(width=10, file=io.StringIO())
    console.print("foo bar baz egg", no_wrap=True)
    assert console.file.getvalue() == "foo bar ba\n"


def test_soft_wrap() -> None:
    console = Console(width=10, file=io.StringIO())
    console.print("foo bar baz egg", soft_wrap=True)
    assert console.file.getvalue() == "foo bar baz egg\n"


def test_unicode_error() -> None:
    try:
        with tempfile.TemporaryFile("wt", encoding="ascii") as tmpfile:
            console = Console(file=tmpfile)
            console.print(":vampire:")
    except UnicodeEncodeError as error:
        assert "PYTHONIOENCODING" in str(error)
    else:
        assert False, "didn't raise UnicodeEncodeError"


def test_bell() -> None:
    console = Console(force_terminal=True, _environ={})
    console.begin_capture()
    console.bell()
    assert console.end_capture() == "\x07"


def test_pager() -> None:
    console = Console(_environ={})

    pager_content: Optional[str] = None

    def mock_pager(content: str) -> None:
        nonlocal pager_content
        pager_content = content

    pager = SystemPager()
    pager._pager = mock_pager

    with console.pager(pager):
        console.print("[bold]Hello World")
    assert pager_content == "Hello World\n"

    with console.pager(pager, styles=True, links=False):
        console.print("[bold link https:/example.org]Hello World")

    assert pager_content == "Hello World\n"


def test_out() -> None:
    console = Console(width=10)
    console.begin_capture()
    console.out(*(["foo bar"] * 5), sep=".", end="X")
    assert console.end_capture() == "foo bar.foo bar.foo bar.foo bar.foo barX"


def test_render_group() -> None:
    @group(fit=False)
    def renderable():
        yield "one"
        yield "two"
        yield "three"  # <- largest width of 5
        yield "four"

    renderables = [renderable() for _ in range(4)]
    console = Console(width=42)
    min_width, _ = measure_renderables(console, console.options, renderables)
    assert min_width == 42


def test_render_group_fit() -> None:
    @group()
    def renderable():
        yield "one"
        yield "two"
        yield "three"  # <- largest width of 5
        yield "four"

    renderables = [renderable() for _ in range(4)]

    console = Console(width=42)

    min_width, _ = measure_renderables(console, console.options, renderables)
    assert min_width == 5


def test_get_time() -> None:
    console = Console(
        get_time=lambda: 99, get_datetime=lambda: datetime.datetime(1974, 7, 5)
    )
    assert console.get_time() == 99
    assert console.get_datetime() == datetime.datetime(1974, 7, 5)


def test_console_style() -> None:
    console = Console(
        file=io.StringIO(), color_system="truecolor", force_terminal=True, style="red"
    )
    console.print("foo")
    expected = "\x1b[31mfoo\x1b[0m\n"
    result = console.file.getvalue()
    assert result == expected


def test_no_color() -> None:
    console = Console(
        file=io.StringIO(), color_system="truecolor", force_terminal=True, no_color=True
    )
    console.print("[bold magenta on red]FOO")
    expected = "\x1b[1mFOO\x1b[0m\n"
    result = console.file.getvalue()
    print(repr(result))
    assert result == expected


def test_quiet() -> None:
    console = Console(file=io.StringIO(), quiet=True)
    console.print("Hello, World!")
    assert console.file.getvalue() == ""


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_screen() -> None:
    console = Console(
        color_system=None, force_terminal=True, force_interactive=True, _environ={}
    )
    with console.capture() as capture:
        with console.screen():
            console.print("Don't panic")
    expected = "\x1b[?1049h\x1b[H\x1b[?25lDon't panic\n\x1b[?1049l\x1b[?25h"
    result = capture.get()
    print(repr(result))
    assert result == expected


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_screen_update() -> None:
    console = Console(
        width=20, height=4, color_system="truecolor", force_terminal=True, _environ={}
    )
    with console.capture() as capture:
        with console.screen() as screen:
            screen.update("foo", style="blue")
            screen.update("bar")
            screen.update()
    result = capture.get()
    print(repr(result))
    expected = "\x1b[?1049h\x1b[H\x1b[?25l\x1b[34mfoo\x1b[0m\x1b[34m                 \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\x1b[34mbar\x1b[0m\x1b[34m                 \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\x1b[34mbar\x1b[0m\x1b[34m                 \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\n\x1b[34m                    \x1b[0m\x1b[?1049l\x1b[?25h"
    assert result == expected


def test_height() -> None:
    console = Console(width=80, height=46)
    assert console.height == 46


def test_columns_env() -> None:
    console = Console(_environ={"COLUMNS": "314"}, legacy_windows=False)
    assert console.width == 314
    # width take precedence
    console = Console(width=40, _environ={"COLUMNS": "314"}, legacy_windows=False)
    assert console.width == 40
    # Should not fail
    console = Console(width=40, _environ={"COLUMNS": "broken"}, legacy_windows=False)


def test_lines_env() -> None:
    console = Console(_environ={"LINES": "220"})
    assert console.height == 220
    # height take precedence
    console = Console(height=40, _environ={"LINES": "220"})
    assert console.height == 40
    # Should not fail
    console = Console(width=40, _environ={"LINES": "broken"})


def test_screen_update_class() -> None:
    screen_update = ScreenUpdate([[Segment("foo")], [Segment("bar")]], 5, 10)
    assert screen_update.x == 5
    assert screen_update.y == 10

    console = Console(force_terminal=True)
    console.begin_capture()
    console.print(screen_update)
    result = console.end_capture()
    print(repr(result))
    expected = "\x1b[11;6Hfoo\x1b[12;6Hbar"
    assert result == expected


def test_is_alt_screen() -> None:
    console = Console(force_terminal=True)
    if console.legacy_windows:
        return
    assert not console.is_alt_screen
    with console.screen():
        assert console.is_alt_screen
    assert not console.is_alt_screen


def test_set_console_title() -> None:
    console = Console(force_terminal=True, _environ={})
    if console.legacy_windows:
        return

    with console.capture() as captured:
        console.set_window_title("hello")

    result = captured.get()
    assert result == "\x1b]0;hello\x07"


def test_update_screen() -> None:
    console = Console(force_terminal=True, width=20, height=5, _environ={})
    if console.legacy_windows:
        return
    with pytest.raises(errors.NoAltScreen):
        console.update_screen("foo")
    console.begin_capture()
    with console.screen():
        console.update_screen("foo")
        console.update_screen("bar", region=Region(2, 3, 8, 4))
    result = console.end_capture()
    print(repr(result))
    expected = "\x1b[?1049h\x1b[H\x1b[?25l\x1b[1;1Hfoo                 \x1b[2;1H                    \x1b[3;1H                    \x1b[4;1H                    \x1b[5;1H                    \x1b[4;3Hbar     \x1b[5;3H        \x1b[6;3H        \x1b[7;3H        \x1b[?1049l\x1b[?25h"
    assert result == expected


def test_update_screen_lines() -> None:
    console = Console(force_terminal=True, width=20, height=5)
    if console.legacy_windows:
        return
    with pytest.raises(errors.NoAltScreen):
        console.update_screen_lines([])


def test_update_options_markup() -> None:
    console = Console()
    options = console.options
    assert options.update(markup=False).markup == False
    assert options.update(markup=True).markup == True


def test_print_width_zero() -> None:
    console = Console()
    with console.capture() as capture:
        console.print("Hello", width=0)
    assert capture.get() == ""


def test_size_properties() -> None:
    console = Console(width=80, height=25, legacy_windows=False)
    assert console.size == ConsoleDimensions(80, 25)
    console.size = (10, 20)
    assert console.size == ConsoleDimensions(10, 20)
    console.width = 5
    assert console.size == ConsoleDimensions(5, 20)
    console.height = 10
    assert console.size == ConsoleDimensions(5, 10)


def test_print_newline_start() -> None:
    console = Console(width=80, height=25)
    console.begin_capture()
    console.print("Foo", new_line_start=True)
    console.print("Foo\nbar\n", new_line_start=True)
    result = console.end_capture()

    assert result == "Foo\n\nFoo\nbar\n\n"


def test_is_terminal_broken_file() -> None:
    console = Console()

    def _mock_isatty():
        raise ValueError()

    console.file.isatty = _mock_isatty

    assert console.is_terminal == False


@pytest.mark.skipif(sys.platform == "win32", reason="not relevant on Windows")
def test_detect_color_system() -> None:
    console = Console(_environ={"TERM": "rxvt-unicode-256color"}, force_terminal=True)
    assert console._detect_color_system() == ColorSystem.EIGHT_BIT


def test_reset_height() -> None:
    """Test height is reset when rendering complex renderables."""

    # https://github.com/Textualize/rich/issues/2042
    class Panels:
        def __rich_console__(self, console, options):
            yield Panel("foo")
            yield Panel("bar")

    console = Console(
        force_terminal=True,
        color_system="truecolor",
        width=20,
        height=40,
        legacy_windows=False,
    )

    with console.capture() as capture:
        console.print(Panel(Panels()), height=12)
    result = capture.get()
    print(repr(result))
    expected = "╭──────────────────╮\n│ ╭──────────────╮ │\n│ │ foo          │ │\n│ ╰──────────────╯ │\n│ ╭──────────────╮ │\n│ │ bar          │ │\n│ ╰──────────────╯ │\n│                  │\n│                  │\n│                  │\n│                  │\n╰──────────────────╯\n"

    assert result == expected


def test_render_lines_height_minus_vertical_pad_is_negative() -> None:
    # https://github.com/Textualize/textual/issues/389
    console = Console(
        force_terminal=True,
        color_system="truecolor",
        width=20,
        height=40,
        legacy_windows=False,
    )
    options = console.options.update_height(1)

    # Ensuring that no exception is raised...
    console.render_lines(Padding("hello", pad=(1, 0)), options=options)


def test_recording_no_stdout_and_no_stderr_files(monkeypatch) -> None:
    # Rich should work even if there's no file available to write to.
    # For example, pythonw nullifies output streams.
    # Built-in print silently no-ops in pythonw.
    # Related: https://github.com/Textualize/rich/issues/2400
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    console = Console(record=True)
    console.print("hello world")
    text = console.export_text()
    assert text == "hello world\n"


def test_capturing_no_stdout_and_no_stderr_files(monkeypatch) -> None:
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    console = Console()
    with console.capture() as capture:
        console.print("hello world")
    assert capture.get() == "hello world\n"


@pytest.mark.parametrize("env_value", ["", "something", "0"])
def test_force_color(env_value) -> None:
    # Even though we use a non-tty file, the presence of FORCE_COLOR env var
    # means is_terminal returns True.
    console = Console(file=io.StringIO(), _environ={"FORCE_COLOR": env_value})
    assert console.is_terminal


def test_force_color_jupyter() -> None:
    # FORCE_COLOR above doesn't happen in a Jupyter kernel
    console = Console(
        file=io.StringIO(), _environ={"FORCE_COLOR": "1"}, force_jupyter=True
    )
    assert not console.is_terminal


def test_force_color() -> None:
    console = Console(
        file=io.StringIO(),
        _environ={
            "FORCE_COLOR": "1",
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
        },
    )
    assert console.color_system in ("truecolor", "windows")


def test_reenable_highlighting() -> None:
    """Check that when highlighting is disabled, it can be reenabled in print()"""
    console = Console(
        file=io.StringIO(),
        _environ={
            "FORCE_COLOR": "1",
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
        },
        highlight=False,
    )
    console.print("[1, 2, 3]")
    console.print("[1, 2, 3]", highlight=True)
    output = console.file.getvalue()
    lines = output.splitlines()
    print(repr(lines))
    # First line not highlighted
    assert lines[0] == "[1, 2, 3]"
    # Second line highlighted

    assert (
        lines[1]
        == "\x1b[1m[\x1b[0m\x1b[1;36m1\x1b[0m, \x1b[1;36m2\x1b[0m, \x1b[1;36m3\x1b[0m\x1b[1m]\x1b[0m"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="does not run on windows")
def test_brokenpipeerror() -> None:
    """Test BrokenPipe works as expected."""
    which_py, which_head = (["which", cmd] for cmd in ("python", "head"))
    rich_cmd = "python -m rich".split()
    for cmd in [which_py, which_head, rich_cmd]:
        check = subprocess.run(cmd).returncode
        if check != 0:
            return  # Only test on suitable Unix platforms
    head_cmd = "head -1".split()
    proc1 = subprocess.Popen(rich_cmd, stdout=subprocess.PIPE)
    proc2 = subprocess.Popen(head_cmd, stdin=proc1.stdout, stdout=subprocess.PIPE)
    proc1.stdout.close()
    output, _ = proc2.communicate()
    proc1.wait()
    proc2.wait()
    assert proc1.returncode == 1
    assert proc2.returncode == 0


def test_capture_and_record() -> None:
    """Regression test for https://github.com/Textualize/rich/issues/2563"""

    console = Console(record=True)
    print("Before Capture started:")
    console.print("[blue underline]Print 0")
    with console.capture() as capture:
        console.print("[blue underline]Print 1")
        console.print("[blue underline]Print 2")
        console.print("[blue underline]Print 3")
        console.print("[blue underline]Print 4")

    capture_content = capture.get()
    print(repr(capture_content))
    assert capture_content == "Print 1\nPrint 2\nPrint 3\nPrint 4\n"

    recorded_content = console.export_text()
    print(repr(recorded_content))
    assert recorded_content == "Print 0\n"


def test_tty_interactive() -> None:
    """Check TTY_INTERACTIVE environment var."""

    # Bytes file, not interactive
    console = Console(file=io.BytesIO())
    assert not console.is_interactive

    # Bytes file, force interactive
    console = Console(file=io.BytesIO(), _environ={"TTY_INTERACTIVE": "1"})
    assert console.is_interactive

    # Force tty compatible, should be interactive
    console = Console(file=io.BytesIO(), _environ={"TTY_COMPATIBLE": "1"})
    assert console.is_interactive

    # Force tty compatible, force not interactive
    console = Console(
        file=io.BytesIO(), _environ={"TTY_COMPATIBLE": "1", "TTY_INTERACTIVE": "0"}
    )

    # Bytes file, Unknown value of TTY_INTERACTIVE should still auto-detect
    console = Console(file=io.BytesIO(), _environ={"TTY_INTERACTIVE": "foo"})
    assert not console.is_interactive


def test_tty_compatible() -> None:
    """Check TTY_COMPATIBLE environment var."""

    class FakeTTY:
        """An file file-like which reports it is a TTY."""

        def __init__(self) -> None:
            self.called_isatty = False

        def isatty(self) -> bool:
            self.called_isatty = True
            return True

    class FakeFile:
        """A file object that reports False for isatty"""

        def __init__(self) -> None:
            self.called_isatty = False

        def isatty(self) -> bool:
            self.called_isatty = True
            return False

    # Console file is not a TTY
    console = Console(file=FakeFile())
    # Not a TTY, so is_terminal should be False
    assert not console.is_terminal
    # Should have called isatty to auto-detect tty support
    assert console.file.called_isatty

    # Not a terminal
    console = Console(file=FakeFile(), _environ={"TTY_COMPATIBLE": "1"})
    # env TTY_COMPATIBLE=1 should report that it is a terminal
    assert console.is_terminal
    # Should not have called file.isattry
    assert not console.file.called_isatty

    # File is a fake TTY
    console = Console(file=FakeTTY())
    # Should report True
    assert console.is_terminal
    # Should have auto-detected
    assert console.file.called_isatty

    # File is a fake TTY
    console = Console(file=FakeTTY(), _environ={"TTY_COMPATIBLE": ""})
    # Blank TTY_COMPATIBLE should auto-detect, so is_terminal is True
    assert console.is_terminal
    # Should have auto-detected
    assert console.file.called_isatty

    # File is a fake TTY
    console = Console(file=FakeTTY(), _environ={"TTY_COMPATIBLE": "whatever"})
    # Any pother value should auto-detect
    assert console.is_terminal
    # Should have auto-detected
    assert console.file.called_isatty

    # TTY_COMPATIBLE should override file.isattry
    console = Console(file=FakeTTY(), _environ={"TTY_COMPATIBLE": "0"})
    # Should report that it is *not* a terminal
    assert not console.is_terminal
    # Should not have auto-detected
    assert not console.file.called_isatty


_REDACT_WORDS = ("TOKEN7",)


@pytest.fixture
def redacting_console() -> Console:
    """A recording console that redacts ``TOKEN7`` in its public forms."""
    return Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=_REDACT_WORDS,
    )


@pytest.fixture
def public_export(redacting_console: Console) -> Callable[..., str]:
    """Export the record from a redacting console, leaving it intact by default."""

    def export(*, clear: bool = True, styles: bool = False) -> str:
        return redacting_console.export_text(clear=clear, styles=styles)

    return export


@pytest.fixture
def public_capture(redacting_console: Console) -> Callable[[str], str]:
    """Print a string inside a public (redacted) capture and return the result."""

    def capture(text: str) -> str:
        with redacting_console.capture(public=True) as result:
            redacting_console.print(text)
        return result.get()

    return capture


@pytest.fixture
def plain_capture() -> Callable[[str], str]:
    """Print a string inside a plain capture and return the result."""

    def capture(text: str) -> str:
        console = Console(file=io.StringIO(), _environ={})
        with console.capture() as result:
            console.print(text)
        return result.get()

    return capture


def test_redact_words_validation() -> None:
    """The word list must be a non-empty tuple of ASCII word characters."""
    invalid_word_lists: Tuple[Any, ...] = (
        (),
        [],
        "TOKEN7",
        ("TOKEN7", 7),
        ("",),
        ("TO-KEN",),
        ("TO KEN",),
        ("TÖKEN",),
    )
    for invalid in invalid_word_lists:
        with pytest.raises(ValueError):
            Console(file=io.StringIO(), redact_words=invalid)
    # None disables redaction
    Console(file=io.StringIO(), redact_words=None)


def test_redact_words_default_behaviour_unchanged() -> None:
    console = Console(record=True, width=100, file=io.StringIO(), _environ={})
    console.print("[link=https://example.org]foo[/link]")
    assert console.export_text(clear=False) == "foo\n"
    assert "https://example.org" in console.export_html(clear=False)


def test_redact_words_terminal_not_redacted() -> None:
    file = io.StringIO()
    console = Console(file=file, width=60, _environ={}, redact_words=_REDACT_WORDS)
    console.print("hello TOKEN7 world")
    assert file.getvalue() == "hello TOKEN7 world\n"


def test_redact_words_export_text(
    redacting_console: Console, public_export: Callable[..., str]
) -> None:
    redacting_console.print("before TOKEN7 after")
    assert public_export(clear=False) == "before ****** after\n"


def test_redact_words_case_sensitive(redacting_console: Console) -> None:
    redacting_console.print("TOKEN7 token7 Token7 TOKEn7")
    assert redacting_console.export_text() == "****** token7 Token7 TOKEn7\n"


def test_redact_words_overlapping_matches(redacting_console: Console) -> None:
    console = Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=("AB", "ABC", "B"),
    )
    console.print("ABC")
    assert console.export_text() == "***\n"


def test_redact_words_across_styles_and_writes(redacting_console: Console) -> None:
    console = redacting_console
    console.print("[bold]TOK[/]", end="")
    console.print("EN7 x", end="")
    console.print("\n", end="")
    assert console.export_text() == "****** x\n"


def test_redact_words_newline_breaks_match(redacting_console: Console) -> None:
    console = redacting_console
    console.print("TOK")
    console.print("EN7")
    assert console.export_text() == "TOK\nEN7\n"


def test_redact_words_skips_control_segments(redacting_console: Console) -> None:
    console = redacting_console
    console.print("a", end="")
    console.control(Control.bell())
    console.print("TOKEN7 b")
    text = console.export_text()
    assert text == "a****** b\n"
    assert "\x07" not in text


def test_redact_words_keeps_style_drops_link(redacting_console: Console) -> None:
    console = redacting_console
    console.print("[bold link=https://example.org/secret]TOKEN7[/]")
    styles_text = console.export_text(clear=False, styles=True)
    assert "******" in styles_text
    assert "secret" not in styles_text
    assert "\x1b[1m" in styles_text
    html = console.export_html(clear=False)
    assert "******" in html
    assert "https://example.org/secret" not in html
    assert "font-weight: bold" in html


def test_redact_words_column_widths_preserved(redacting_console: Console) -> None:
    console = redacting_console
    console.print(Panel("hi TOKEN7 x", expand=False))
    text = console.export_text(clear=False)
    lines = text.splitlines()
    assert len(set(len(line) for line in lines)) == 1
    assert "******" in text


def test_redact_words_export_parity(redacting_console: Console) -> None:
    console = redacting_console
    console.print("TOKEN7 and [i]TOKEN7[/]")
    assert console.export_text(clear=False).count("******") == 2
    assert "TOKEN7" not in console.export_html(clear=False)
    assert "TOKEN7" not in console.export_svg(clear=False)
    assert console.export_svg(clear=False).count("******") == 2

    with tempfile.TemporaryDirectory() as path:
        console.print("TOKEN7")
        for save in (console.save_text, console.save_html, console.save_svg):
            export_path = os.path.join(path, save.__name__)
            save(export_path)
            with open(export_path, "rt", encoding="utf-8") as export_file:
                assert "TOKEN7" not in export_file.read()


def test_redact_words_trailing_prefix_masked() -> None:
    console = Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=("TOKEN7", "ABC", "XY"),
    )
    console.print("end TOKEN", end="")
    assert console.export_text() == "end *****"
    console.print("7 more\n", end="")
    # The retained tail completes the word, so only the new characters of the
    # match are masked.
    assert console.export_text() == "* more\n"
    # Multiple possible suffixes are all masked.
    console2 = Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=("ABC", "XY"),
    )
    console2.print("zz A", end="")
    assert console2.export_text() == "zz *"


def test_redact_words_clear_false_does_not_consume(redacting_console: Console) -> None:
    console = redacting_console
    console.print("x TOKE", end="")
    assert console.export_text(clear=False) == "x ****"
    assert console.export_text(clear=False) == "x ****"
    # Nothing was consumed, so once the word is complete it is a match.
    console.print("N7\n", end="")
    assert console.export_text(clear=False) == "x ******\n"


def test_redact_words_clear_boundary(redacting_console: Console) -> None:
    console = redacting_console
    console.print("a TOKE", end="")
    assert console.export_text() == "a ****"
    # Consumed; the retained tail still completes the word on the next export.
    console.print("N7 b")
    assert console.export_text() == "** b\n"


def test_redact_words_retained_tail_limited(redacting_console: Console) -> None:
    console = redacting_console
    console.print("hello TOKEN7")
    assert console.export_text() == "hello ******\n"
    # At most len(longest word) - 1 characters are retained, so a new write of a
    # different word is not spuriously affected.
    console.print("X")
    assert console.export_text() == "X\n"


def test_redact_public_capture(public_capture: Callable[[str], str]) -> None:
    assert public_capture("x TOKEN7 y") == "x ****** y\n"


def test_redact_public_capture_trailing_prefix_visible(
    public_capture: Callable[[str], str],
) -> None:
    assert public_capture("TOK") == "TOK\n"


def test_redact_public_capture_not_terminal() -> None:
    file = io.StringIO()
    console = Console(file=file, width=60, _environ={}, redact_words=_REDACT_WORDS)
    with console.capture(public=True) as capture:
        console.print("TOKEN7")
    assert capture.get() == "******\n"
    assert file.getvalue() == ""


def test_redact_public_capture_is_not_recorded(
    redacting_console: Console, public_capture: Callable[[str], str]
) -> None:
    public_capture("x TOKEN7 y")
    assert redacting_console.export_text() == ""


def test_redact_public_capture_does_not_affect_record_matching(
    redacting_console: Console,
) -> None:
    console = redacting_console
    console.print("a TOKE", end="")
    with console.capture(public=True):
        pass
    assert console.export_text(clear=False) == "a ****"
    console.print("N7")
    assert console.export_text(clear=False) == "a ******\n"


def test_redact_public_capture_requires_words() -> None:
    console = Console(file=io.StringIO(), _environ={})
    with pytest.raises(ValueError):
        with console.capture(public=True):
            pass


def test_redact_public_capture_nesting(redacting_console: Console) -> None:
    console = redacting_console
    with pytest.raises(ValueError):
        with console.capture(public=True):
            with console.capture(public=True):
                pass
    with pytest.raises(ValueError):
        with console.capture(public=True):
            with console.capture():
                pass


def test_redact_plain_capture_unchanged(plain_capture: Callable[[str], str]) -> None:
    # Plain capture is unredacted and may be nested.
    console = Console(file=io.StringIO(), _environ={})
    with console.capture() as outer:
        with console.capture() as inner:
            console.print("nested")
    assert outer.get() == ""
    assert inner.get() == "nested\n"
    assert plain_capture("TOKEN7") == "TOKEN7\n"


def test_redact_concurrent_export_whole_writes(redacting_console: Console) -> None:
    """Exports may not observe a partially recorded write."""
    import threading

    console = redacting_console

    def writer() -> None:
        for index in range(50):
            console.print(f"batch{index} TOKEN7")

    thread = threading.Thread(target=writer)
    thread.start()
    exports = []
    for _ in range(100):
        exports.append(console.export_text(clear=True))
    thread.join()
    exports.append(console.export_text(clear=True))

    assert all("TOKEN7" not in export for export in exports)
    assert "".join(exports).count("batch") == 50


# ---------------------------------------------------------------------------
# Sealed records
# ---------------------------------------------------------------------------

_SEAL_KEY = b"0123456789abcdef0123456789abcdef"


@pytest.fixture
def sealed_path() -> str:
    with tempfile.TemporaryDirectory() as directory:
        yield os.path.join(directory, "sealed.json")


def test_seal_record_round_trip(
    redacting_console: Console, sealed_path: str
) -> None:
    console = redacting_console
    console.print("hello TOKEN7 world")
    assert console.seal_record(sealed_path, key=_SEAL_KEY) is None

    with open(sealed_path, "rb") as sealed_file:
        document = sealed_file.read()
    assert set(json.loads(document.decode("utf-8"))) == {"text", "html", "mac"}

    loaded = load_sealed_record(sealed_path, key=_SEAL_KEY)
    assert set(loaded) == {"text", "html"}
    assert loaded["text"] == "hello ****** world\n"
    assert "******" in loaded["html"]
    assert "TOKEN7" not in loaded["html"]
    # The sealed contents are consumed from the record.
    assert console.export_text() == ""


def test_seal_record_matches_default_exports(
    redacting_console: Console, sealed_path: str
) -> None:
    console = redacting_console
    console.print("[bold]TOKEN7[/] and plain")
    console.seal_record(sealed_path, key=_SEAL_KEY)
    loaded = load_sealed_record(sealed_path, key=_SEAL_KEY)
    assert loaded["text"] == "****** and plain\n"
    assert "font-weight: bold" in loaded["html"]
    assert "TOKEN7" not in loaded["html"]


def test_seal_record_with_proxy_tail(
    redacting_console: Console, sealed_path: str
) -> None:
    from rich.file_proxy import FileProxy

    console = redacting_console
    proxy = FileProxy(console, console.file)
    console.print("body")
    proxy.write("pending-tail")

    console.seal_record(sealed_path, key=_SEAL_KEY, proxy=proxy)
    loaded = load_sealed_record(sealed_path, key=_SEAL_KEY)
    # The tail is appended literally, without an added newline.
    assert loaded["text"] == "body\npending-tail"
    assert "TOKEN7" not in loaded["html"]


def test_seal_record_redacts_word_across_record_and_tail(
    redacting_console: Console, sealed_path: str
) -> None:
    from rich.file_proxy import FileProxy

    console = redacting_console
    proxy = FileProxy(console, console.file)
    console.print("x TOKE", end="")
    proxy.write("N7 y")

    console.seal_record(sealed_path, key=_SEAL_KEY, proxy=proxy)
    loaded = load_sealed_record(sealed_path, key=_SEAL_KEY)
    assert loaded["text"] == "x ****** y"
    assert "TOKEN7" not in loaded["text"]
    assert "TOKEN7" not in loaded["html"]


def test_seal_record_requires_record(sealed_path: str) -> None:
    console = Console(
        file=io.StringIO(), _environ={}, redact_words=_REDACT_WORDS
    )
    with pytest.raises(ValueError):
        console.seal_record(sealed_path, key=_SEAL_KEY)
    assert not os.path.exists(sealed_path)


def test_seal_record_requires_redact_words(sealed_path: str) -> None:
    console = Console(record=True, file=io.StringIO(), _environ={})
    with pytest.raises(ValueError):
        console.seal_record(sealed_path, key=_SEAL_KEY)
    assert not os.path.exists(sealed_path)


@pytest.mark.parametrize(
    "bad_key",
    [b"", b"short", b"x" * 31, b"x" * 33, "x" * 32, bytearray(b"x" * 32)],
)
def test_seal_record_validates_key(
    redacting_console: Console, sealed_path: str, bad_key: Any
) -> None:
    with pytest.raises(ValueError):
        redacting_console.seal_record(sealed_path, key=bad_key)
    assert not os.path.exists(sealed_path)


def test_seal_record_rejects_foreign_proxy(
    redacting_console: Console, sealed_path: str
) -> None:
    from rich.file_proxy import FileProxy

    other = Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=_REDACT_WORDS,
    )
    with pytest.raises(ValueError):
        redacting_console.seal_record(
            sealed_path, key=_SEAL_KEY, proxy=FileProxy(other, other.file)
        )
    with pytest.raises(ValueError):
        redacting_console.seal_record(
            sealed_path, key=_SEAL_KEY, proxy=io.StringIO()
        )
    assert not os.path.exists(sealed_path)


def test_seal_record_rejects_non_ascii_tail(
    redacting_console: Console, sealed_path: str
) -> None:
    from rich.file_proxy import FileProxy

    console = redacting_console
    proxy = FileProxy(console, console.file)
    proxy.write("café")
    with pytest.raises(ValueError):
        console.seal_record(sealed_path, key=_SEAL_KEY, proxy=proxy)
    assert not os.path.exists(sealed_path)
    # Nothing was consumed: the tail can still be flushed normally.
    proxy.flush()
    assert console.export_text() == "café\n"


def test_seal_record_refuses_occupied_path(
    redacting_console: Console, sealed_path: str
) -> None:
    console = redacting_console
    console.print("TOKEN7")
    with open(sealed_path, "w", encoding="utf-8") as occupied:
        occupied.write("preexisting")
    with pytest.raises(ValueError):
        console.seal_record(sealed_path, key=_SEAL_KEY)
    with open(sealed_path, encoding="utf-8") as sealed_file:
        assert sealed_file.read() == "preexisting"
    assert "******" in console.export_text(clear=False)


def test_seal_record_continues_after_seal(
    redacting_console: Console, sealed_path: str
) -> None:
    console = redacting_console
    console.print("one TOKEN7")
    console.seal_record(sealed_path, key=_SEAL_KEY)

    with tempfile.TemporaryDirectory() as directory:
        second_path = os.path.join(directory, "second.json")
        console.print("two TOKEN7")
        console.seal_record(second_path, key=_SEAL_KEY)
        second = load_sealed_record(second_path, key=_SEAL_KEY)
        assert second["text"] == "two ******\n"


def test_seal_record_clears_redaction_context_once(
    sealed_path: str,
) -> None:
    console = Console(
        record=True,
        width=60,
        file=io.StringIO(),
        _environ={},
        redact_words=("TOKEN7", "ABC", "XY"),
    )
    console.print("end TOKEN", end="")
    console.seal_record(sealed_path, key=_SEAL_KEY)
    # The retained tail completes the word across the seal boundary.
    console.print("7 done")
    assert console.export_text() == "* done\n"


def test_load_sealed_record_wrong_key(
    redacting_console: Console, sealed_path: str
) -> None:
    redacting_console.print("TOKEN7")
    redacting_console.seal_record(sealed_path, key=_SEAL_KEY)
    with pytest.raises(ValueError):
        load_sealed_record(sealed_path, key=b"y" * 32)


def test_load_sealed_record_detects_tampering(
    redacting_console: Console, sealed_path: str
) -> None:
    console = redacting_console
    console.print("TOKEN7")
    console.seal_record(sealed_path, key=_SEAL_KEY)

    with open(sealed_path, encoding="utf-8") as sealed_file:
        document = json.load(sealed_file)
    document["text"] = document["text"] + "tampered"
    with open(sealed_path, "w", encoding="utf-8") as sealed_file:
        json.dump(document, sealed_file)
    with pytest.raises(ValueError):
        load_sealed_record(sealed_path, key=_SEAL_KEY)


@pytest.mark.parametrize(
    "contents",
    ["{not json", json.dumps({"text": "a", "html": "b"})],
)
def test_load_sealed_record_rejects_bad_format(
    sealed_path: str, contents: str
) -> None:
    with open(sealed_path, "w", encoding="utf-8") as sealed_file:
        sealed_file.write(contents)
    with pytest.raises(ValueError):
        load_sealed_record(sealed_path, key=_SEAL_KEY)


def test_load_sealed_record_validates_key(sealed_path: str) -> None:
    with pytest.raises(ValueError):
        load_sealed_record(sealed_path, key=b"too-short")


def test_load_sealed_record_missing_path_raises_oserror() -> None:
    with tempfile.TemporaryDirectory() as directory:
        with pytest.raises(OSError):
            load_sealed_record(
                os.path.join(directory, "missing.json"), key=_SEAL_KEY
            )


def test_seal_record_runtime_error_leaves_no_trace(
    redacting_console: Console, sealed_path: str
) -> None:
    import threading

    from rich.file_proxy import FileProxy

    console = redacting_console
    proxy = FileProxy(console, console.file)
    proxy.write("pending-tail")

    race = threading.Event()
    proceed = threading.Event()
    original_commit = FileProxy._seal_commit

    def racing_commit(self: FileProxy, tail: str) -> None:
        if self is proxy:
            race.set()
            proceed.wait(5)
        original_commit(self, tail)

    def racer() -> None:
        race.wait(5)
        proxy.write("\n")
        proceed.set()

    FileProxy._seal_commit = racing_commit
    thread = threading.Thread(target=racer)
    thread.start()
    try:
        with pytest.raises(RuntimeError):
            console.seal_record(sealed_path, key=_SEAL_KEY, proxy=proxy)
    finally:
        FileProxy._seal_commit = original_commit
        thread.join()
    assert not os.path.exists(sealed_path)
    # The racing newline transferred the tail through the ordinary path.
    assert console.file.getvalue() == "pending-tail\n"
