import io
import threading
from typing import IO, TYPE_CHECKING, Any, List

from .ansi import AnsiDecoder
from .text import Text

if TYPE_CHECKING:
    from .console import Console


class FileProxy(io.TextIOBase):
    """Wraps a file (e.g. sys.stdout) and redirects writes to a console."""

    def __init__(self, console: "Console", file: IO[str]) -> None:
        self.__console = console
        self.__file = file
        self.__buffer: List[str] = []
        self.__ansi_decoder = AnsiDecoder()
        self.__seal_lock = threading.RLock()
        # The leading part of the current line already consumed by a seal.
        # It still reaches the terminal when the line closes, but is never
        # recorded again. Empty unless a seal consumed the whole line.
        self.__sealed_prefix = ""

    @property
    def rich_proxied_file(self) -> IO[str]:
        """Get proxied file."""
        return self.__file

    @property
    def _seal_console(self) -> "Console":
        """The console this proxy is bound to."""
        return self.__console

    def __getattr__(self, name: str) -> Any:
        return getattr(self.__file, name)

    def write(self, text: str) -> int:
        if not isinstance(text, str):
            raise TypeError(f"write() argument must be str, not {type(text).__name__}")
        with self.__seal_lock:
            buffer = self.__buffer
            lines: List[str] = []
            while text:
                line, new_line, text = text.partition("\n")
                if new_line:
                    remainder = "".join(buffer) + line
                    if remainder:
                        # An ordinary line: any sealed prefix reaches the
                        # terminal only and is not part of the record.
                        if self.__sealed_prefix:
                            self.__console._print_terminal_only(
                                self.__sealed_prefix, end=""
                            )
                        lines.append(remainder)
                    elif self.__sealed_prefix:
                        # The whole line was sealed; close it on the terminal
                        # without creating a (duplicate) record entry.
                        self.__console._print_terminal_only(
                            self.__sealed_prefix, end="\n"
                        )
                    else:
                        # An ordinary empty line still creates a record entry.
                        lines.append("")
                    buffer.clear()
                    self.__sealed_prefix = ""
                else:
                    buffer.append(line)
                    break
        if lines:
            console = self.__console
            with console:
                output = Text("\n").join(
                    self.__ansi_decoder.decode_line(line) for line in lines
                )
                console.print(output)
        return len(text)

    def flush(self) -> None:
        with self.__seal_lock:
            output = "".join(self.__buffer)
            if self.__sealed_prefix:
                self.__console._print_terminal_only(
                    self.__sealed_prefix, end="" if output else "\n"
                )
            if output:
                self.__console.print(output)
            del self.__buffer[:]
            self.__sealed_prefix = ""

    def fileno(self) -> int:
        return self.__file.fileno()

    def _seal_capture(self) -> str:
        """Snapshot the not-yet-transferred tail for a record seal.

        Returns:
            str: The contents currently held in the line buffer.
        """
        with self.__seal_lock:
            return "".join(self.__buffer)

    def _seal_commit(self, tail: str) -> None:
        """Consume a previously captured seal tail.

        Raises:
            RuntimeError: If the tail has since left the buffer via a newline
                or flush.
        """
        with self.__seal_lock:
            current = "".join(self.__buffer)
            if not current.startswith(tail):
                raise RuntimeError(
                    "the sealed proxy tail was transferred before the "
                    "record was published"
                )
            remaining = current[len(tail) :]
            self.__buffer = [remaining] if remaining else []
            self.__sealed_prefix += tail
