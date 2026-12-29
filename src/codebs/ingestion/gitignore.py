"""Read a repository's .gitignore files and answer "is this path ignored?"."""

import logging
import os
import re
from dataclasses import dataclass

from pathspec import GitIgnoreSpec

logger = logging.getLogger(__name__)

GITIGNORE_FILENAME = ".gitignore"
MAX_GITIGNORE_BYTES = 256 * 1024


@dataclass(frozen=True)
class IgnoreScope:
    """The rules from one .gitignore file and the folder they apply below."""

    base: str
    spec: GitIgnoreSpec


def build_scope(base: str, lines: list[str]) -> IgnoreScope:
    """Compile ``lines`` into a scope rooted at ``base`` (relative, forward slashes)."""
    return IgnoreScope(base=base, spec=_compile(lines))


def load_scope(directory: str, base: str) -> IgnoreScope | None:
    """Load ``directory``/.gitignore, or return None if it is absent or unusable."""
    path = os.path.join(directory, GITIGNORE_FILENAME)
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_GITIGNORE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_GITIGNORE_BYTES:
        return None
    text = raw.decode("utf-8-sig", errors="replace")
    return build_scope(base, text.splitlines())


def is_ignored(
    scopes: tuple[IgnoreScope, ...], relative: str, is_directory: bool
) -> bool:
    """Return True if the deepest matching .gitignore rule ignores ``relative``."""
    ignored = False
    for scope in scopes:
        local = _relative_to(scope.base, relative)
        if local is None:
            continue
        candidate = f"{local}/" if is_directory else local
        result = scope.spec.check_file(candidate)
        if result.include is not None:
            ignored = result.include
    return ignored


def _relative_to(base: str, relative: str) -> str | None:
    if not base:
        return relative
    prefix = f"{base}/"
    if relative.startswith(prefix):
        return relative[len(prefix) :]
    return None


def _compile(lines: list[str]) -> GitIgnoreSpec:
    try:
        return GitIgnoreSpec.from_lines(lines)
    except (ValueError, re.error):
        # The pattern parser is third-party code reading untrusted text. One bad
        # line must not disable every other rule, so keep only lines that compile.
        usable: list[str] = []
        for line in lines:
            try:
                GitIgnoreSpec.from_lines([line])
            except (ValueError, re.error) as exc:
                logger.debug("Skipping invalid .gitignore pattern %r: %s", line, exc)
                continue
            usable.append(line)
        return GitIgnoreSpec.from_lines(usable)
