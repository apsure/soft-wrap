#!/usr/bin/env python3
"""Find and fix physical newlines that split a paragraph, or in a plain text file a sentence."""

from __future__ import annotations

import argparse
import fnmatch
import functools
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Sequence


MESSAGE = "Keep each prose sentence on one physical line; let the editor soft-wrap it."
MARKDOWN_MESSAGE = "Keep each paragraph on one physical line; let the editor soft-wrap it."
UNCLEAR_MESSAGE = "This continues the line above. Join the two lines, or put a blank line between them if they are two paragraphs."

# A change anywhere in a line marks the whole line in a diff, so past this size a reader can't see what changed.
PARAGRAPH_LIMIT = 1000

# Here, and in code comments, a paragraph is one line. Other prose files keep sentence breaks, because a .txt file is often a list of values.
MARKDOWN_SUFFIXES = {".markdown", ".md", ".mdx"}

PROSE_SUFFIXES = {
    ".adoc",
    ".asciidoc",
    ".rst",
    ".text",
    ".txt",
}

SOURCE_SUFFIXES = {
    ".bash",
    ".c",
    ".cc",
    ".cfg",
    ".cjs",
    ".clj",
    ".cljc",
    ".cljs",
    ".conf",
    ".cpp",
    ".cs",
    ".css",
    ".dart",
    ".edn",
    ".env",
    ".erl",
    ".ex",
    ".exs",
    ".fish",
    ".fs",
    ".fsx",
    ".go",
    ".h",
    ".hcl",
    ".hpp",
    ".hrl",
    ".hs",
    ".ini",
    ".java",
    ".js",
    ".jsx",
    ".kt",
    ".kts",
    ".less",
    ".lhs",
    ".lua",
    ".m",
    ".mjs",
    ".mm",
    ".php",
    ".pl",
    ".pm",
    ".ps1",
    ".py",
    ".pyi",
    ".r",
    ".rake",
    ".rb",
    ".rs",
    ".sass",
    ".scala",
    ".scss",
    ".sh",
    ".sql",
    ".swift",
    ".tf",
    ".toml",
    ".ts",
    ".tsx",
    ".vb",
    ".yml",
    ".yaml",
    ".zsh",
}

HASH_COMMENT_SUFFIXES = {
    ".bash", ".cfg", ".conf", ".env", ".ex", ".exs", ".fish", ".hcl",
    ".ini", ".nim", ".php", ".pl", ".pm", ".ps1", ".py", ".pyi",
    ".r", ".rake", ".rb", ".sh", ".tf", ".toml", ".yaml", ".yml",
    ".zsh",
}
SLASH_LINE_COMMENT_SUFFIXES = {
    ".c", ".cc", ".cjs", ".cpp", ".cs", ".dart", ".fs", ".fsx", ".go",
    ".groovy", ".h", ".hpp", ".java", ".js", ".jsx", ".kt", ".kts",
    ".less", ".m", ".mjs", ".mm", ".php", ".rs", ".sass", ".scala",
    ".scss", ".sol", ".swift", ".ts", ".tsx", ".zig",
}
SLASH_BLOCK_COMMENT_SUFFIXES = SLASH_LINE_COMMENT_SUFFIXES | {".css"}
DASH_COMMENT_SUFFIXES = {".hs", ".lhs", ".lua", ".sql"}
SEMICOLON_COMMENT_SUFFIXES = {".cfg", ".clj", ".cljc", ".cljs", ".edn", ".el", ".ini", ".lisp", ".scm"}
PERCENT_COMMENT_SUFFIXES = {".erl", ".hrl", ".m"}
BANG_COMMENT_SUFFIXES = {".f", ".f03", ".f08", ".f90", ".f95"}
APOSTROPHE_COMMENT_SUFFIXES = {".vb"}
SOURCE_SUFFIXES |= (
    HASH_COMMENT_SUFFIXES
    | SLASH_BLOCK_COMMENT_SUFFIXES
    | DASH_COMMENT_SUFFIXES
    | SEMICOLON_COMMENT_SUFFIXES
    | PERCENT_COMMENT_SUFFIXES
    | BANG_COMMENT_SUFFIXES
    | APOSTROPHE_COMMENT_SUFFIXES
)

PROSE_NAMES = {
    "authors",
    "changelog",
    "changes",
    "contributors",
    "copying",
    "license",
    "news",
    "notice",
    "readme",
}

SOURCE_NAMES = {
    "dockerfile",
    "gemfile",
    "justfile",
    "makefile",
    "procfile",
    "rakefile",
    "vagrantfile",
}

YAML_SUFFIXES = {".yaml", ".yml"}

HASH_INTERPRETERS = {
    "bash",
    "dash",
    "fish",
    "ksh",
    "perl",
    "python",
    "rake",
    "ruby",
    "sh",
    "zsh",
}
SLASH_INTERPRETERS = {"bun", "deno", "node", "tsx"}

DEFAULT_EXCLUDED_NAMES = (
    "copying",
    "copying.*",
    "licence",
    "licence.*",
    "license",
    "license.*",
    "ofl.txt",
    "*-ofl.txt",
)

IGNORE_FILE = ".soft-wrap-ignore"

# A .txt file is mostly data, so a scan leaves it out and it is only checked when named.
NAMED_ONLY_SUFFIXES = {".text", ".txt"}

IGNORED_DIRECTORIES = {
    "__snapshots__",
    "cassettes",
    "fixtures",
    "testdata",
    ".git",
    ".hg",
    ".mypy_cache",
    ".next",
    ".pytest_cache",
    ".ruff_cache",
    ".svn",
    ".tox",
    ".venv",
    "build",
    "coverage",
    "dist",
    "log",
    "node_modules",
    "pods",
    "target",
    "tmp",
    "vendor",
    "venv",
}

SENTENCE_END = re.compile(r"[.!?:](?:[)\]}'\"`*_~])*$")
CODE_SPAN = re.compile(r"`[^`\n]*`")
COLON_END = re.compile(r":(?:[)\]}'\"`*_~])*$")
FULL_STOP_END = re.compile(r"[.!?](?:[)\]}'\"`*_~])*$")
ABBREVIATION_END = re.compile(
    r"\b(?:approx|cf|Dr|e\.g|etc|i\.e|Mr|Mrs|Ms|No|resp|vs)\.$"
)
SAFE_CONTINUATION = re.compile(r"^[([{'\"`*_~]*[a-z]")
STRICT_CONTINUATION = re.compile(r"^[([{'\"`*_~]*[A-Za-z0-9]")
HYPHEN_SPLIT = re.compile(r"-$")
TABULAR = re.compile(r"\S[ \t]{2,}\S")
DEFINITION_ITEM = re.compile(r"^(?!\([^)\s]*,)\S+\s+->\s")
GENERATED_BLOCK = re.compile(
    r"^(?:== Schema Information|Foreign Keys|Indexes|Table name:)"
)
SKIP_LINE = re.compile(
    r"^(?:#!|!/|-\*-|=begin|=end|encoding:|frozen_string_literal|HACK|NOTE|OPTIMIZE|REVIEW|rubocop:|standard:|TODO|FIXME)"
)
COMMENT_MARKUP = re.compile(r"^(?:[-*+]\s|\d+[.)]\s|[|>]|```|~~~)")
CODE_LIKE = re.compile(r"[{}]|=>")
TEMPLATE_TAG = re.compile(r"<%|\{\{")
COMMAND_START = r"(?:\$\s+|\.{1,2}/|~/|(?:bin|exe|sbin|script)/)"
COMMAND_LIKE = re.compile(
    rf"^(?:{COMMAND_START}|cd \S+$|(?:curl|mkdir|sudo) |export \w+=|bundle (?:exec|install)\b|(?:npm|pnpm|yarn) (?:ci|install|run)\b|"
    r"docker (?:build|compose|exec|run)\b|git (?:add|checkout|clone|commit|fetch|pull|push|rebase)\b|"
    r"[\w.-]+(?:\s+[\w.:-]+)?\s+--?[A-Za-z])"
)
# Lines that a tool reads, or that head a section, stay apart from the text around them.
COMMENT_DIRECTIVE = re.compile(
    r"^(?:=+\s|@example\b|MARK\b|pragma\b|region\b|endregion\b|#(?:region|endregion)\b|:[\w-]+:(?:\s|$)|%%|\+[a-z][\w-]*(?:[:\s]|$)|#{1,6}\s|<reference\b|SPDX-|name: \w+ :\w+|/// ?\w+$|noqa\b|[a-z]+[:-]ignore\b|kics-scan\b|nosemgrep\b|NOLINT|i18n-tasks-use\b|(?:deno|oxlint)-\w|"
    r"(?:renovate|cspell|steep|phpcs|dprint|sqlfluff)\b:|clang-format (?:on|off)\b|syntax=|typed:|vim:|ex:|coding[:=]|"
    r"(?:warn_indent|shareable_constant_value|erb|locals|herb|brakeman|reek|shellcheck|swiftlint|swiftformat|swift-format|eslint|"
    r"prettier|biome|stylelint|istanbul|c8|v8|jshint|jslint|global|globals|noqa|nosec|type|pylint|ruff|mypy|fmt|isort|flake8|"
    r"yamllint|checkov|tfsec|hadolint|nolint|go|gitleaks|sourceMappingURL|soft-wrap)(?:-[\w-]+|:\S|\s+[\w-]+=\S|:\s*\w+[-=]|\s+(?:disable|enable|ignore|off|on)\b|:ignore|=)|"
    r"[a-z][\w-]*(?::[a-z][\w-]*| [\w-]+=\S+)$)"
)
COMMENT_TAG = re.compile(r"^(?:FIXME|HACK|NOTE|OPTIMIZE|REVIEW|TODO)\b")
LETTERED_ITEM = re.compile(r"^(?:\(?(?:\d+|[a-zA-Z]|[ivx]+)[.)]|[•◦▪–—*+-])\s")
CODE_KEYWORD = re.compile(
    r"^(?:break|case|elsif|if|next|puts|raise|return|unless|until|when|while|yield|const|let|var|func|function|assert\w*|expect)\b"
)
PLAIN_WORDS = re.compile(r"(?:^|[\s(\"'])[A-Za-z][A-Za-z'’-]*,? [a-z][a-z'’-]*,? [a-z][a-z'’-]*")
DECORATION = re.compile(r"^[^\w\s\"'`(\[<@:.$/]{3,}|[^\w\s\"'`)\]>.!?/]{4,}$|^[─━═]")
# "timeout: how long to wait" under a finished sentence describes the next argument.
ARGUMENT = re.compile(r"^[a-z_][\w.-]*(?:, [a-z_][\w.-]*)*:\s")
# Two of these in one paragraph make a list, such as "timeout: how long to wait" above "retries: how often".
LABEL = re.compile(r"^[\"'`(\[]?(?::|\*{1,2})?[A-Za-z_][\w./-]*[\"'`)\]]?(?::(?=\s|$)|\s+(?:[=—–-]|->|=>)\s)")
SETTING = re.compile(r"^[\w.-]+:(?:\s|$)")
# With a space after "<<" the name must be quoted or in capitals, because "list << item" is not a heredoc.
HEREDOC = re.compile(
    r"<<[~-]?(?:[ \t]+(?=[\\\"'A-Z]))?\\?(?P<quote>[\"'`])?(?P<name>[A-Za-z_](?(quote)[\w.-]*|\w*))(?(quote)(?P=quote))"
)
YAML_BLOCK = re.compile(r"^(?P<indent>[ ]*(?:- +)*)(?:(?P<key>[\w.\"'-]+):)?[^#]*(?:^|[\s:])[|>][+-]?\d?[+-]?(?:\s+#.*)?\s*$")
YAML_SCRIPT_KEYS = {"after_script", "before_script", "command", "entrypoint", "run", "script"}
COMPLETE_STRING = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'")
RAW_STRING = re.compile(r"\b[bc]?r(?P<hashes>#+)\"")
# A quote inside a regular expression, such as ["'], or at the end of one, does not open a string.
OPENING_QUOTE = re.compile(r"(?:^|[\s=(,\[{:])[A-Za-z@$]{0,2}\"(?!\\?['`\])]|/\w*$|#+[;,)]*$)")
TRAILING_COMMENT = re.compile(r"(?:^|\s)(?:#|//)\s")
UNESCAPED_QUOTE = re.compile(r"(?<!\\)\"")
QUOTED = re.compile(r"\"[^\"]*\"|(?<!\w)'[^']*'(?!\w)")
LITERAL_ARGUMENT = r"(?:\"[^\"]*\"|'[^']*'|:\w+|\w+:\s*\S+)"
CALL_WITH_LITERAL = re.compile(
    rf"^[a-z_]\w*[!?]?\s+{LITERAL_ARGUMENT}(?:\s*,\s*{LITERAL_ARGUMENT})*$"
)
PREPROCESSOR = re.compile(r"^(?:define|undef|if|ifdef|ifndef|elif|endif|include)\b")
CONFIG_KEY = re.compile(r"^[a-z_][\w.-]*:(?:\s|$)")
COMMENT_LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])[ \t]+")
LICENSE_BLOCK = re.compile(r"@(?:license|preserve)\b")
COMMAND_OR_URL_END = re.compile(rf"(?:\w+://\S*[\w/]|:\s+{COMMAND_START}.*)$")
IGNORE_NEXT_LINE = re.compile(r"\bsoft-wrap:\s*ignore-next-line\b")
# DO NOT EDIT is matched in capitals only, the way generators write it, so a hand-written "Do not edit the examples" stays checked.
GENERATED_HEADER = re.compile(
    r"(?i:@generated)\b|\bDO NOT EDIT\b|\b(?i:this file (?:is|was|has been) (?:auto-?)?generated)\b"
)
GENERATED_HEADER_LINES = 10
CODE_STATEMENT = re.compile(
    r"^(?:(?:begin|else|end|ensure|private|protected|public|rescue)\b|"
    r"(?:attr_accessor|attr_reader|attr_writer|class|def|extend|include|module|require|require_relative)\s|"
    r".*\bdo(?:\s*\|[^|]*\|)?$|"
    r"[@$]?[A-Za-z_]\w*(?:::[A-Z]\w*)*(?:\.[a-z_]\w*[!?]?)+[\s(]|"
    r"[@$]?[a-z_]\w*(?:\[[^]]*])?\s*(?:\|\||&&|[+*/-])?=[^=~>]|"
    r"%[wi](?:\(|\[))"
)
# A call by itself, such as "config.generators.apply!", which is often a setting that is commented out.
CALL_ALONE = re.compile(r"^[@$]?[A-Za-z_]\w*(?:::[A-Z]\w*)*(?:(?:\.[a-z_]\w*)+[!?]|(?:\.[a-z_]\w*){2,})$")
BRACKETED = re.compile(r"^\[[^\]]+\]$")  # a term that RDoc describes on the lines below it
# These words start code, and ordinary sentences too.
CODE_WORD = re.compile(r"^(?:begin|else|end|ensure|private|protected|public|rescue|extend|include|require)\b")
# No sentence, label or line of a list ends with one of these.
UNFINISHED_END = re.compile(r"\s(?:a|an|and|as|at|because|by|for|from|if|into|of|or|than|that|the|their|to|when|which|whose|with|(?:if|with|has|have|is|are) no)$|(?:^|\s)[Ss]ee$")
# A new sentence often starts like this, and the one above it may have no full stop.
SENTENCE_START = re.compile(r"^[A-Z][a-z]*,? [a-z]")
SENTENCE_INSIDE = re.compile(r"[.!?][)\"'`]*\s+[(\"'`]*[A-Z]")
# Text that somebody wrapped is hardly ever wider than this.
WIDEST_WRAP = 120
COMMENT_LINE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<marker>//+(?:!(?=\s|$))?|/\*+|\*+|#+(?:[':](?=\s|$))?|--+|;+|%+|!+|')(?P<gap>[ \t]*)(?P<text>.*)$"
)
FENCE = re.compile(
    r"^[ \t]*(?:>[ \t]*|(?:[-+*]|\d+[.)])[ \t]+)*(?P<fence>`{3,}|~{3,})(?P<rest>.*)$"
)
RAW_HTML_BLOCK = re.compile(r"<(?P<tag>pre|script|style|textarea)\b", re.IGNORECASE)
# Markdown takes everything from one of these to the next blank line as raw HTML.
HTML_BLOCK = re.compile(
    r"^[ ]{0,3}(?:>[ ]?)*</?(?:address|article|aside|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|"
    r"fieldset|figcaption|figure|footer|form|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|ol|optgroup|"
    r"option|p|param|section|source|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul)(?:[\s/>]|$)",
    re.IGNORECASE,
)
TABLE_DELIMITER = re.compile(r"^[ \t>]*(?=.*\|)\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
# Heading underlines, empty list items, callouts, abbreviations, template tags, definitions, directives, imports and rows of images each mean something on a line of their own.
MARKDOWN_STRUCTURE = re.compile(
    r"^(?:(?:=+|-+|[+*]|\d+[.)])$|(?:!!!|\?\?\?\+?|===)\s|\*\[[^]]+\]:|<!--|\{[%{]|\[![A-Za-z]+\]|:[ \t]|:::|(?:import|export)\s.*['\"{*]|"
    r"(?:\[?!\[[^]]*\](?:\([^)]*\)|\[[^]]*\])(?:\](?:\([^)]*\)|\[[^]]*\]))?[ \t]*)+$)"
)
MARKDOWN_ITEM = re.compile(r"^(?:[-+*]|\d+[.)])(?P<gap>[ \t]+|$)")
MARKDOWN_LABEL = re.compile(r"^(?:(?:\*\*|__)[^*_]+(?:\*\*|__)|[A-Z][\w-]*(?: [\w-]+){0,2}:(?:\s|$))")
ALIGNED_COLUMNS = re.compile(r"[^\s.!?:][ \t]{2,}\S")
HTML_BREAK_END = re.compile(r"<br\s*/?>$", re.IGNORECASE)
HUNK_HEADER = re.compile(rb"^@@ -\d+(?:,(?P<removed>\d+))? \+(?P<start>\d+)(?:,(?P<added>\d+))? @@")
MARKDOWN_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}(?:[ \t]|$)")
MARKDOWN_LIST = re.compile(
    r"(?P<marker>(?:[-+*]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?)(?P<text>.*)$"
)
MARKDOWN_RULE = re.compile(r"^[ \t]{0,3}(?:[-*_][ \t]*){3,}$")
RST_ADORNMENT = re.compile(r"^[=~^`:#*+_-]{3,}[ \t]*$")
LINK_DEFINITION = re.compile(r"^[ \t]*\[[^]]+]:")
HTML_LINE = re.compile(r"^[ \t]*</?[A-Za-z][^>]*>")
URL_LINE = re.compile(r"^(?:https?://|mailto:|www\.)\S+$")
QUOTE_PREFIX = re.compile(r"^(?P<indent>[ \t]*)(?P<quotes>(?:>[ \t]?)*)(?P<text>.*)$")


class GitError(Exception):
    """Git could not say what changed."""


@dataclass(frozen=True)
class PhysicalLine:
    body: str
    ending: str


@dataclass(frozen=True)
class Violation:
    previous_index: int
    line_index: int
    content_start: int
    certain: bool
    code: str = "SW001"
    message: str = MESSAGE


@dataclass(frozen=True)
class CommentLine:
    index: int
    indent: str
    marker: str
    gap: str
    text: str
    content_start: int


@dataclass(frozen=True)
class ProseLine:
    index: int
    indent_width: int
    quote_depth: int
    kind: str
    marker_width: int
    text: str
    content_start: int
    skip: bool
    explicit_break: bool
    marker: str
    text_column: int  # where the text of a list item starts; anything four further in is code


def split_physical_lines(text: str) -> list[PhysicalLine]:
    lines: list[PhysicalLine] = []
    # Not splitlines(), which also splits at a form feed and others that Git and editors keep inside a line.
    for raw in re.findall(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+", text):
        if raw.endswith("\r\n"):
            lines.append(PhysicalLine(raw[:-2], "\r\n"))
        elif raw.endswith(("\n", "\r")):
            lines.append(PhysicalLine(raw[:-1], raw[-1]))
        else:
            lines.append(PhysicalLine(raw, ""))
    if not lines and text == "":
        return []
    return lines


def marker_family(marker: str) -> str:
    if marker.startswith("//"):
        return "//"
    if marker.startswith("/*") or marker.startswith("*"):
        return "/*"
    return marker[0]


def parse_comment(
    index: int, body: str, families: frozenset[str] | None = None
) -> CommentLine | None:
    match = COMMENT_LINE.match(body)
    if not match:
        return None
    if families is not None and marker_family(match.group("marker")) not in families:
        return None
    return CommentLine(
        index=index,
        indent=match.group("indent"),
        marker=match.group("marker"),
        gap=match.group("gap"),
        text=match.group("text").rstrip(),
        content_start=match.start("text"),
    )


def adjacent_comments(previous: CommentLine, current: CommentLine) -> bool:
    if current.index != previous.index + 1:
        return False
    if marker_family(previous.marker) != marker_family(current.marker):
        return False
    if marker_family(previous.marker) == "/*":
        return abs(len(previous.indent) - len(current.indent)) <= 1
    return previous.indent == current.indent and previous.marker == current.marker


def comment_blocks(
    lines: Sequence[PhysicalLine], families: frozenset[str] | None = None
) -> list[list[CommentLine]]:
    blocks: list[list[CommentLine]] = []
    current: list[CommentLine] = []
    in_slash_block = closed = False
    for index, line in enumerate(lines):
        parsed = parse_comment(index, line.body, families)
        if parsed and parsed.marker.startswith("*") and not in_slash_block:
            parsed = None
        opens = bool(parsed) and parsed.marker.startswith("/*")
        in_slash_block = in_slash_block or opens
        # A new "/*" is a comment of its own, and nothing after a "*/" belongs to the comment it closes.
        if parsed and (not current or (not opens and not closed and adjacent_comments(current[-1], parsed))):
            current.append(parsed)
        else:
            if len(current) > 1:
                blocks.append(current)
            current = [parsed] if parsed else []
        closed = in_slash_block and "*/" in line.body
        if closed:
            in_slash_block = False
    if len(current) > 1:
        blocks.append(current)
    return blocks


def ends_sentence(text: str) -> bool:
    return bool(SENTENCE_END.search(text)) and not bool(ABBREVIATION_END.search(text))


def without_code_spans(text: str) -> str:
    """Replace each code span with a placeholder, so `over?` doesn't end a sentence but `reset!`. still does."""
    return CODE_SPAN.sub("`code`", text)


def continuation_certainty(text: str, strict: bool) -> bool | None:
    if SAFE_CONTINUATION.search(text):
        return True
    if strict and STRICT_CONTINUATION.search(text):
        return False
    return None


def break_certainty(previous: str, current: str, strict: bool) -> bool | None:
    """Return whether the break between two lines splits a sentence, or None if it does not."""
    if HYPHEN_SPLIT.search(previous):
        return None
    certainty = continuation_certainty(current, strict)
    ending = without_code_spans(previous)
    if COLON_END.search(ending):
        # After a colon, join only a line that finishes the sentence, so an example such as "echo hello" stays on its own line; --fix repeats, so a longer continuation joins up from its last line.
        if not (certainty and FULL_STOP_END.search(without_code_spans(current))):
            return None
    elif ends_sentence(ending):
        return None
    if certainty is False and COMMAND_OR_URL_END.search(previous):
        return None
    return certainty


def skip_comment_text(text: str, config_keys: bool = False, before: bool = False) -> bool:
    """Whether a comment line is not running text. With before, whether nothing may be joined onto its end."""
    if before and COMMENT_TAG.search(text):
        text = COMMENT_TAG.sub("", text).lstrip(" :")
    text = without_code_spans(text)
    return bool(
        SKIP_LINE.search(text)
        or COMMENT_DIRECTIVE.search(text)
        or COMMENT_MARKUP.search(text)
        or TABULAR.search(text)
        or CODE_LIKE.search(text)
        or TEMPLATE_TAG.search(text)
        or COMMAND_LIKE.search(text)
        or CALL_WITH_LITERAL.search(text)
        or (config_keys and CONFIG_KEY.search(text))
    )


def list_item_continues(previous: CommentLine, current: CommentLine) -> bool:
    """Whether current is indented to the text of the list item on the previous line."""
    item = COMMENT_LIST_ITEM.match(previous.text)
    if not item:
        return False
    item_text = previous.text[item.end() :]
    if skip_comment_text(item_text):
        return False
    text_column = len(previous.gap.expandtabs(4)) + len(item.group().expandtabs(4))
    return len(current.gap.expandtabs(4)) == text_column


def reads_as_prose(text: str) -> bool:
    """Whether a line has a run of plain words outside code spans and quotes, which commented-out code does not."""
    return bool(PLAIN_WORDS.search(QUOTED.sub('""', without_code_spans(text))))


def comment_break(previous: str, current: str, wrapped: bool) -> bool | None:
    """Whether the break between two lines of a comment paragraph is certain, only possible, or None if it should stay."""
    before = without_code_spans(previous)
    if ends_sentence(before) and ARGUMENT.search(current):
        return None
    if not reads_as_prose(f"{previous} {current}"):
        return False
    certainty = break_certainty(previous, current, strict=True)
    if certainty or HYPHEN_SPLIT.search(before) or COLON_END.search(before):
        return certainty
    if not STRICT_CONTINUATION.search(current):
        return None
    if not ends_sentence(before):
        # A capital or a number may start a new thought, so join it only when the line above was full.
        return certainty if certainty is None else wrapped
    if before.endswith(("?", "!")) and CODE_KEYWORD.search(before):
        return None  # code, such as "return unless valid?"
    return True


def is_code(text: str) -> bool:
    return bool(CODE_STATEMENT.search(text)) and not (CODE_WORD.search(text) and reads_as_prose(text))


def unfinished(text: str) -> bool:
    """Whether a line of prose stops inside a phrase or a bracket, so that the next line has to carry it on."""
    text = QUOTED.sub('""', without_code_spans(text))
    return reads_as_prose(text) and (bool(UNFINISHED_END.search(text)) or text.rfind("(") > text.rfind(")"))


def label_continues(previous: CommentLine, current: CommentLine) -> bool:
    """Whether current is the second line of a label's description, indented under it."""
    label = LABEL.match(previous.text)
    if not label or not reads_as_prose(previous.text) or ends_sentence(without_code_spans(previous.text)):
        return False
    column = len(previous.gap.expandtabs(4)) + len(previous.text) - len(previous.text[label.end() :].lstrip())
    indent = len(current.gap.expandtabs(4))
    return indent == column or (indent > len(previous.gap.expandtabs(4)) + 1 and bool(SAFE_CONTINUATION.search(current.text)))


def license_block(block: Sequence[CommentLine]) -> bool:
    if marker_family(block[0].marker) == "/*" and block[0].text.startswith("!"):
        return True
    return any(LICENSE_BLOCK.search(line.text) for line in block)


def opens_string(code: str) -> bool:
    """Whether a double-quoted string starts in this code and does not end in it."""
    code = COMPLETE_STRING.sub("''", code)
    quote = OPENING_QUOTE.search(code)
    comment = TRAILING_COMMENT.search(code)
    return bool(quote) and not (comment and comment.start() < quote.start())


def string_mask(
    lines: Sequence[PhysicalLine], families: frozenset[str] | None, yaml: bool
) -> list[bool]:
    """Mark the lines inside a string that spans lines, where a "#" or "//" is part of the text and not a comment."""
    masked = [False] * len(lines)
    index = 0
    while index < len(lines):
        body = lines[index].body
        index += 1
        if parse_comment(index - 1, body, families):
            continue
        if body == "__END__":
            masked[index:] = [True] * (len(lines) - index)
            break
        end = None
        block = YAML_BLOCK.match(body) if yaml else None
        if block:
            if (block["key"] or "").strip("\"'") in YAML_SCRIPT_KEYS:
                continue  # a shell script, whose comments are comments
            end = index
            while end < len(lines):
                line = lines[end].body
                if line.strip() and len(line) - len(line.lstrip()) <= len(block["indent"]) - (2 if "-" in block["indent"] and not block["key"] else 0):
                    break
                end += 1
        else:
            for heredoc in HEREDOC.finditer(body):
                start = end or index
                end = next((at + 1 for at in range(start, len(lines)) if re.match(rf"\s*{re.escape(heredoc['name'])}\s*(?:$|[;,)\]])", lines[at].body)), end)
            quotes = ['"""', "'''"] + (["`"] if families and "//" in families else [])
            for quote in quotes:
                if end is None and body.count(quote) % 2:
                    end = next((at + 1 for at in range(index, len(lines)) if lines[at].body.count(quote) % 2), None)
            raw = RAW_STRING.search(body)
            if raw and end is None and '"' + raw["hashes"] not in body[raw.end() :]:
                end = next((at + 1 for at in range(index, len(lines)) if '"' + raw["hashes"] in lines[at].body), None)
            rest = body
            start = index
            while end is None or start == end:
                if '"""' in rest or not opens_string(rest):
                    break
                closing = next((at for at in range(start, len(lines)) if UNESCAPED_QUOTE.search(lines[at].body)), None)
                if closing is None:
                    break
                rest = lines[closing].body[UNESCAPED_QUOTE.search(lines[closing].body).end() :]
                start = end = closing + 1
        if end:
            masked[index:end] = [True] * (end - index)
            index = end
    return masked


def never_continues(text: str) -> bool:
    """Whether a comment line starts something of its own, such as a list item or an instruction to a tool."""
    return bool(
        COMMENT_MARKUP.search(text)
        or LETTERED_ITEM.search(text)
        or COMMENT_DIRECTIVE.search(text)
        or SKIP_LINE.search(text)
        or DECORATION.search(text)
        or text.startswith("@")
    )


def heads_a_line(text: str) -> bool:
    """Whether nothing may be joined onto the end of a comment line. A tag such as TODO starts ordinary text."""
    return never_continues(text) and not COMMENT_TAG.search(text) and not re.match(r"@(?!example)\w", text)


def comment_paragraphs(block: Sequence[CommentLine]) -> list[list[CommentLine]]:
    """Split a comment at its blank lines and leave out fenced code."""
    paragraphs: list[list[CommentLine]] = [[]]
    in_fence = False
    widths = [len(line.gap.expandtabs(4)) for line in block]
    normal = min((width for line, width in zip(block, widths) if line.text), default=0)
    parents: list[tuple[int, str]] = []  # the less indented lines above, which say what an indented line is
    # "*/" reads as the marker "*" and the text "/". Joining that line onto another would leave the comment open and swallow the code below it.
    closers = {line.index for line in block if not line.gap and line.text.startswith("/") and marker_family(line.marker) == "/*"}
    flat_example = False  # JavaScript puts the code at the same indent as its @example, and it runs to the next tag
    for index, (line, width) in enumerate(zip(block, widths)):
        if line.text.startswith("@example"):
            following = next((at for at in range(index + 1, len(block)) if block[at].text), None)
            flat_example = following is not None and widths[following] <= width
        elif re.match(r"@\w", line.text):
            flat_example = False
        if line.text:
            parents = [parent for parent in parents if parent[0] < width]
        example = line.text and width > normal and (
            any(text.startswith("@example") for _, text in parents)
            or (width >= normal + 3 and not any(never_continues(text) or LABEL.search(text) for _, text in parents))
        )
        if line.text:
            parents.append((width, line.text))
        fence = line.text.startswith(("```", "~~~"))
        if fence:
            in_fence = not in_fence
        if fence or in_fence or example or flat_example or not line.text or line.index in closers:
            paragraphs.append([])
        else:
            paragraphs[-1].append(line)
    return [paragraph for paragraph in paragraphs if len(paragraph) > 1]


def find_comment_violations(
    lines: Sequence[PhysicalLine],
    strict: bool = False,
    families: frozenset[str] | None = None,
    config_keys: bool = False,
    joined: frozenset[int] = frozenset(),
) -> list[Violation]:
    """joined holds the lines that --fix has just made, whose length says nothing about how the text was written."""
    violations: list[Violation] = []
    in_string = string_mask(lines, families, config_keys)
    if any(in_string):
        lines = [PhysicalLine("", line.ending) if masked else line for line, masked in zip(lines, in_string)]
    for index, line in enumerate(lines):
        if len(line.body) > PARAGRAPH_LIMIT:
            comment = parse_comment(index, line.body, families)
            if comment and reads_as_prose(comment.text) and not never_continues(comment.text):
                violations.append(too_long(lines, index, comment.content_start))
    for block in comment_blocks(lines, families):
        if license_block(block) or any(GENERATED_BLOCK.search(line.text) for line in block):
            continue
        for paragraph in comment_paragraphs(block):
            texts = [without_code_spans(line.text) for line in paragraph]
            if any(ALIGNED_COLUMNS.search(text) or DEFINITION_ITEM.search(text) for text in texts):
                continue
            has_code = any(is_code(text) for text in texts)
            is_list = sum(bool(LABEL.search(line.text)) for line in paragraph) > 1
            width = min(WIDEST_WRAP, max(len(lines[line.index].body) for line in paragraph))
            pairs = list(zip(paragraph, paragraph[1:]))
            # Nobody wraps this wide, so a line with several sentences is a paragraph, and the lines around it are too. With one sentence to a line, they are all one paragraph.
            one_line_each = any(
                line.index not in joined
                and len(lines[line.index].body) > WIDEST_WRAP
                and ends_sentence(text)
                and SENTENCE_INSIDE.search(text)
                for line, text in zip(paragraph, texts)
            )
            has_wrap = any(
                len(lines[previous.index].body) >= 60
                and reads_as_prose(previous.text)
                and not ends_sentence(without_code_spans(previous.text))
                and SAFE_CONTINUATION.search(current.text)
                for previous, current in pairs
            )
            for previous, current in pairs:
                if not current.gap and marker_family(current.marker) == "#" and PREPROCESSOR.search(current.text):
                    continue  # C, inside a string of another language
                if previous.text.endswith(";") and current.text.endswith(";"):
                    continue
                if never_continues(current.text) or (is_list and LABEL.search(current.text)):
                    continue
                if config_keys and SETTING.search(current.text) and not reads_as_prose(current.text):
                    continue
                finished = ends_sentence(without_code_spans(previous.text))
                if URL_LINE.search(current.text) and not unfinished(previous.text):
                    continue
                if BRACKETED.search(current.text) or (finished and CALL_ALONE.search(current.text)):
                    continue
                if " · " in previous.text and " · " in current.text and not unfinished(previous.text):
                    continue  # a list, where the line break separates two items
                in_item = list_item_continues(previous, current) or label_continues(previous, current)
                if not in_item and (previous.gap != current.gap or heads_a_line(previous.text)):
                    continue
                length = len(lines[previous.index].body)
                first_word = current.text.split()[0]
                wrapped = length >= 60 and length + len(first_word) >= width
                new_entry = (
                    bool(SENTENCE_START.search(current.text))
                    or (not current.text.startswith("(") and bool(LABEL.search(current.text)))
                )
                if length > WIDEST_WRAP + 20 and not finished and new_entry:
                    wrapped = False  # --fix made this line long by joining it, so its length says nothing about the next one
                if finished and ARGUMENT.search(current.text):
                    continue
                if (
                    finished
                    and one_line_each
                    and length > WIDEST_WRAP
                    and not COLON_END.search(without_code_spans(previous.text))
                    and not SAFE_CONTINUATION.search(current.text)
                ):
                    continue
                near = has_wrap and not new_entry and first_word != previous.text.split()[0] and length >= 60 and length + len(first_word) + 10 >= width
                plain = (
                    reads_as_prose(current.text)
                    or bool(URL_LINE.search(current.text))
                    or (unfinished(previous.text) and current.text.count(")") > current.text.count("("))  # it closes the bracket
                    or (bool(FULL_STOP_END.search(current.text)) and not skip_comment_text(current.text, config_keys))
                )
                if not finished and plain and not is_code(current.text) and (
                    unfinished(previous.text) or ((in_item or near) and reads_as_prose(previous.text))
                ) and not HYPHEN_SPLIT.search(previous.text) and not COLON_END.search(without_code_spans(previous.text)):
                    certainty: bool | None = True
                elif wrapped and reads_as_prose(previous.text) and not HYPHEN_SPLIT.search(previous.text):
                    # The next word did not fit, so this is a wrap, unless the next line is code that the text introduces.
                    certainty = None
                    if reads_as_prose(current.text) or (
                        not COLON_END.search(without_code_spans(previous.text))
                        and (
                            FULL_STOP_END.search(without_code_spans(current.text))
                            or not (skip_comment_text(current.text, config_keys) or is_code(current.text))
                        )
                    ):
                        certainty = True
                elif has_code or skip_comment_text(current.text, config_keys):
                    continue
                elif not in_item and skip_comment_text(previous.text, config_keys, before=True):
                    continue
                else:
                    certainty = comment_break(previous.text, current.text, wrapped)
                if certainty is None or not (certainty or strict):
                    continue
                violations.append(
                    Violation(
                        previous_index=previous.index,
                        line_index=current.index,
                        content_start=current.content_start,
                        certain=certainty,
                        code="SW001" if certainty else "SW002",
                        message=MARKDOWN_MESSAGE if certainty else f"Possible hard wrap: {MARKDOWN_MESSAGE}",
                    )
                )
    return violations


def prose_skip_mask(lines: Sequence[PhysicalLine], markdown: bool = False) -> list[bool]:
    skipped = [False] * len(lines)
    in_frontmatter = bool(lines and lines[0].body.strip() in ({"---", "+++"} if markdown else {"---"}))
    fence = ""
    for index, line in enumerate(lines):
        stripped = line.body.strip()
        if in_frontmatter:
            skipped[index] = True
            if index > 0 and stripped in {"---", "...", "+++"}:
                in_frontmatter = False
            continue
        match = FENCE.match(line.body)
        title = lines[index - 1].body.strip() if index else ""
        if not markdown and not fence and set(stripped) == {"~"} and 0 < len(title) <= len(stripped):
            match = None  # reStructuredText underlines a heading this way
        if fence:
            skipped[index] = True
            if match and match["fence"].startswith(fence) and not match["rest"].strip():
                fence = ""
        elif match and not (match["fence"][0] == "`" and "`" in match["rest"]):
            skipped[index] = True
            fence = match["fence"]
    return skipped


def markdown_skip_mask(lines: Sequence[PhysicalLine]) -> list[bool]:
    """Also skip multi-line HTML comments, raw HTML, display math and tables."""
    skipped = prose_skip_mask(lines, markdown=True)
    closing: str | None = None
    in_table = False
    in_html = False
    for index, line in enumerate(lines):
        if skipped[index]:
            continue
        text = without_code_spans(line.body)
        if closing is not None:
            skipped[index] = True
            if closing in text.lower():
                closing = None
            continue
        if not text.strip() or MARKDOWN_HEADING.match(text) or MARKDOWN_LIST.match(text.lstrip()):
            in_table = False
        elif TABLE_DELIMITER.match(text) and index > 0 and "|" in lines[index - 1].body:
            in_table = True
            skipped[index - 1] = True
        in_html = bool(text.strip(" \t>")) and (in_html or bool(HTML_BLOCK.match(text)))
        if in_table or in_html:
            skipped[index] = True
            continue
        raw_block = RAW_HTML_BLOCK.search(text)
        if "<!--" in text and "-->" not in text.rsplit("<!--", 1)[1]:
            closing = "-->"
        elif raw_block and f"</{raw_block['tag'].lower()}>" not in text.lower():
            closing = f"</{raw_block['tag'].lower()}>"
        elif re.match(r"[ \t>]*</?[A-Za-z][^>]*$", text):
            closing = ">"  # a tag with its attributes on the lines below
        elif text.strip().startswith("$$") and text.count("$$") % 2:
            closing = "$$"
        elif re.match(r"\s*\{%-?\s*highlight\b", text):
            closing = "endhighlight"
        elif text.strip() == "\\[":
            closing = "\\]"
        # Something that is never closed must not hide the rest of the file. A page does treat these two that way, when they start a line.
        runs_to_end = re.match(r"[ \t>]*<(?:!--|(?:pre|script|style|textarea)\b)", text, re.IGNORECASE)
        if closing and not runs_to_end and not any(closing in later.body.lower() for later in lines[index + 1 :]):
            closing = None
        skipped[index] = closing is not None
    return skipped


def parse_prose_line(
    index: int, line: PhysicalLine, masked: bool, markdown: bool = False
) -> ProseLine:
    quote_match = QUOTE_PREFIX.match(line.body)
    assert quote_match is not None
    indent = quote_match.group("indent")
    quotes = quote_match.group("quotes")
    remainder = quote_match.group("text")
    base_start = quote_match.start("text")
    leading = remainder[: len(remainder) - len(remainder.lstrip())]
    logical = remainder[len(leading) :]
    list_match = MARKDOWN_LIST.match(logical)
    kind = "plain"
    marker_width = 0
    text = logical.strip()
    content_start = base_start + len(leading)
    if list_match:
        kind = "list"
        marker_width = len(list_match.group("marker"))
        text = list_match.group("text").strip()
        content_start = base_start + len(leading) + list_match.start("text")
    stripped = line.body.strip()
    structural = bool(
        masked
        or not text  # a blank line, or an empty ">" between two quoted paragraphs
        or MARKDOWN_HEADING.search(logical)
        or MARKDOWN_RULE.search(logical)
        or RST_ADORNMENT.search(stripped)
        or LINK_DEFINITION.search(logical)
        or HTML_LINE.search(logical)
        or stripped.startswith((".. ", "::", "|"))
        or URL_LINE.search(text)
    )
    if markdown:
        structural = structural or bool(MARKDOWN_STRUCTURE.search(logical))
    else:
        structural = structural or bool(
            TABULAR.search(text) or DEFINITION_ITEM.search(text) or SKIP_LINE.search(text)
        )
    indent_width = len((indent + leading).expandtabs(4))
    marker = ""
    text_column = 0
    item = MARKDOWN_ITEM.match(logical)
    if item and not MARKDOWN_RULE.search(logical):
        marker = item.group()[: item.start("gap")]
        text_column = len((indent + leading + item.group()).expandtabs(4))
        if not logical[item.end() :] or text_column > indent_width + len(marker) + 4:
            text_column = indent_width + len(marker) + 1
    return ProseLine(
        index=index,
        indent_width=indent_width,
        quote_depth=quotes.count(">"),
        kind=kind,
        marker_width=marker_width,
        text=text.rstrip(),
        content_start=content_start,
        skip=structural,
        explicit_break=line.body.endswith(("  ", "\\"))
        or (markdown and bool(HTML_BREAK_END.search(stripped))),
        marker=marker,
        text_column=text_column,
    )


def prose_lines_compatible(previous: ProseLine, current: ProseLine) -> bool:
    if previous.quote_depth != current.quote_depth:
        return False
    if previous.kind == "plain" and current.kind == "plain":
        return previous.indent_width == current.indent_width
    if previous.kind == "list" and current.kind == "plain":
        minimum = previous.indent_width + 2
        maximum = previous.indent_width + max(previous.marker_width, 2)
        return minimum <= current.indent_width <= maximum
    return False


def find_prose_violations(
    lines: Sequence[PhysicalLine], strict: bool = False
) -> list[Violation]:
    masked = prose_skip_mask(lines)
    parsed = [
        parse_prose_line(index, line, masked[index])
        for index, line in enumerate(lines)
    ]
    violations: list[Violation] = []
    for previous, current in zip(parsed, parsed[1:]):
        if previous.skip or current.skip or previous.explicit_break:
            continue
        if not previous.text or not current.text:
            continue
        if not prose_lines_compatible(previous, current):
            continue
        if (
            previous.kind == "plain"
            and current.kind == "plain"
            and previous.indent_width >= 4
        ):
            continue
        if CODE_LIKE.search(previous.text) or CODE_LIKE.search(current.text):
            continue
        certainty = break_certainty(previous.text, current.text, strict)
        if certainty is None:
            continue
        violations.append(
            Violation(
                previous_index=previous.index,
                line_index=current.index,
                content_start=current.content_start,
                certain=certainty,
                code="SW001" if certainty else "SW002",
                message=MESSAGE if certainty else f"Possible hard wrap: {MESSAGE}",
            )
        )
    return violations


def too_long(lines: Sequence[PhysicalLine], index: int, content_start: int) -> Violation:
    return Violation(
        previous_index=index,
        line_index=index,
        content_start=content_start,
        certain=False,
        code="SW004",
        message=f"This paragraph is {len(lines[index].body)} characters, and the limit is {PARAGRAPH_LIMIT}. Split it, or turn it into a list.",
    )


def joins_cleanly(previous: ProseLine, current: ProseLine) -> bool:
    """Whether a break inside a Markdown paragraph is plainly a wrap, rather than two things the writer may have meant to keep apart."""
    before = without_code_spans(previous.text)
    after = without_code_spans(current.text)
    if HYPHEN_SPLIT.search(before) or MARKDOWN_LABEL.search(after):
        return False
    if any(
        ALIGNED_COLUMNS.search(text) or DEFINITION_ITEM.search(text) or CODE_LIKE.search(text)
        for text in (before, after)
    ):
        return False
    if COLON_END.search(before) or not prose_lines_compatible(previous, current):
        return bool(break_certainty(previous.text, current.text, strict=False))
    return True


def find_markdown_violations(lines: Sequence[PhysicalLine]) -> list[Violation]:
    """Report every line break inside a paragraph, and every paragraph too long to review in a diff."""
    masked = markdown_skip_mask(lines)
    parsed = [
        parse_prose_line(index, line, masked[index], markdown=True)
        for index, line in enumerate(lines)
    ]
    violations: list[Violation] = []
    previous: ProseLine | None = None
    columns: list[int] = []  # where the text starts in each list that is still open
    quote_depth = 0
    for current in parsed:
        if not lines[current.index].body.strip():
            previous = None
            continue
        if masked[current.index] or (current.skip and not current.text_column) or current.quote_depth > quote_depth:
            previous = None  # this ends a paragraph, so it can also end a list
        if previous is None:
            if current.quote_depth != quote_depth:
                columns.clear()
            while columns and current.indent_width < columns[-1]:
                columns.pop()
            quote_depth = current.quote_depth
        # A line indented this far is code, unless it carries on a paragraph.
        if previous is None and current.indent_width >= (columns[-1] if columns else 0) + 4:
            continue
        if masked[current.index]:
            continue
        opens_list = previous is None or columns or not re.match(r"(?!1[.)])\d", current.marker)
        following = lines[current.index + 1].body.strip() if current.index + 1 < len(lines) else ""
        if current.text_column and opens_list and ((current.kind == "list" and current.text) or following):
            while columns and current.indent_width < columns[-1]:
                columns.pop()
            columns.append(current.text_column)
        if current.skip:
            previous = None
            continue
        if (
            previous is not None
            and current.kind == "plain"
            and previous.quote_depth == current.quote_depth
            and not previous.explicit_break
        ):
            clean = joins_cleanly(previous, current)
            violations.append(
                Violation(
                    previous_index=previous.index,
                    line_index=current.index,
                    content_start=current.content_start,
                    certain=clean,
                    code="SW001" if clean else "SW003",
                    message=MARKDOWN_MESSAGE if clean else UNCLEAR_MESSAGE,
                )
            )
        if len(lines[current.index].body) > PARAGRAPH_LIMIT:
            violations.append(too_long(lines, current.index, current.content_start))
        previous = current
    return violations


def find_violations(
    lines: Sequence[PhysicalLine],
    mode: str,
    strict: bool = False,
    comment_families: frozenset[str] | None = None,
    config_keys: bool = False,
    joined: frozenset[int] = frozenset(),
) -> list[Violation]:
    if mode == "prose":
        violations = find_prose_violations(lines, strict)
    elif mode == "markdown":
        violations = find_markdown_violations(lines)
    elif mode == "comments":
        violations = find_comment_violations(lines, strict, comment_families, config_keys, joined)
    else:
        raise ValueError(f"unknown mode: {mode}")
    protected: set[int] = set()
    for index, line in enumerate(lines):
        if IGNORE_NEXT_LINE.search(line.body):
            protected.update((index, index + 1))
    return [
        violation
        for violation in violations
        if violation.previous_index not in protected and violation.line_index not in protected
    ]


def touching_changes(
    violations: Sequence[Violation], changed: Sequence[bool] | None
) -> list[Violation]:
    """Keep the findings in a paragraph, or in plain text a sentence, that has a changed line. None keeps all of them."""
    if changed is None:
        return list(violations)
    kept: list[Violation] = []
    chain: list[Violation] = []
    ordered = sorted(violations, key=lambda item: (item.previous_index, item.line_index))
    for position, violation in enumerate(ordered):
        chain.append(violation)
        following = ordered[position + 1] if position + 1 < len(ordered) else None
        if following and following.previous_index == violation.line_index:
            continue
        if any(changed[item.previous_index] or changed[item.line_index] for item in chain):
            kept.extend(chain)
        chain = []
    return kept


def analyze_text(
    text: str,
    mode: str,
    strict: bool = False,
    comment_families: frozenset[str] | None = None,
    config_keys: bool = False,
    changed: Sequence[bool] | None = None,
) -> list[Violation]:
    lines = split_physical_lines(text)
    violations = find_violations(lines, mode, strict, comment_families, config_keys)
    return touching_changes(violations, changed)


def apply_safe_fixes(
    text: str,
    mode: str,
    comment_families: frozenset[str] | None = None,
    config_keys: bool = False,
    strict: bool = False,
    changed: list[bool] | None = None,
) -> tuple[str, int]:
    """Join SW001 breaks, and SW002 breaks too when strict; a soft-wrap: ignore-next-line comment protects a false positive.

    changed has one entry per line and is updated in place, so it still lines up with the returned text.
    """
    fixed = 0
    made: list[bool] = [False] * len(split_physical_lines(text))  # the lines that this has joined, kept in step like changed
    while True:
        lines = split_physical_lines(text)
        joined = frozenset(index for index, by_us in enumerate(made) if by_us)
        violations = touching_changes(
            find_violations(lines, mode, strict, comment_families, config_keys, joined), changed
        )
        safe = [
            violation
            for violation in violations
            if violation.certain or (strict and violation.code == "SW002")
        ]
        if not safe:
            return text, fixed
        for violation in reversed(safe):
            previous = lines[violation.previous_index]
            current = lines[violation.line_index]
            continuation = current.body[violation.content_start :].strip()
            if mode == "markdown" and current.body.endswith("  "):
                continuation += "  "  # a deliberate break after this line
            line = f"{previous.body.rstrip()} {continuation}"
            lines[violation.previous_index] = PhysicalLine(line, current.ending)
            del lines[violation.line_index]
            del made[violation.line_index]
            made[violation.previous_index] = True
            if changed is not None:
                changed[violation.previous_index] |= changed.pop(violation.line_index)
        text = "".join(line.body + line.ending for line in lines)
        fixed += len(safe)


def shebang_interpreter(path: Path) -> str | None:
    try:
        with path.open("rb") as handle:
            first_line = handle.readline(256)
    except OSError:
        return None
    if not first_line.startswith(b"#!"):
        return None
    words = first_line[2:].decode("utf-8", "replace").split()
    if words and Path(words[0]).name == "env":
        words = [word for word in words[1:] if not word.startswith("-")]
    if not words:
        return None
    return re.sub(r"[\d.]+$", "", Path(words[0]).name)


def script_families(path: Path) -> set[str]:
    if path.suffix:
        return set()
    interpreter = shebang_interpreter(path)
    if interpreter in HASH_INTERPRETERS:
        return {"#"}
    if interpreter in SLASH_INTERPRETERS:
        return {"//", "/*"}
    return set()


def comment_families_for(path: Path) -> frozenset[str] | None:
    suffix = path.suffix.lower()
    families: set[str] = set()
    if suffix in HASH_COMMENT_SUFFIXES or path.name.lower() in SOURCE_NAMES:
        families.add("#")
    if suffix in SLASH_LINE_COMMENT_SUFFIXES:
        families.add("//")
    if suffix in SLASH_BLOCK_COMMENT_SUFFIXES:
        families.add("/*")
    if path.name.lower() not in SOURCE_NAMES:
        families |= script_families(path)
    if suffix in DASH_COMMENT_SUFFIXES:
        families.add("-")
    if suffix in SEMICOLON_COMMENT_SUFFIXES:
        families.add(";")
    if suffix in PERCENT_COMMENT_SUFFIXES:
        families.add("%")
    if suffix in BANG_COMMENT_SUFFIXES:
        families.add("!")
    if suffix in APOSTROPHE_COMMENT_SUFFIXES:
        families.add("'")
    return frozenset(families) if families else None


def infer_mode(path: Path) -> str | None:
    suffix = path.suffix.lower()
    name = path.name.lower()
    if suffix in MARKDOWN_SUFFIXES:
        return "markdown"
    if suffix in PROSE_SUFFIXES or name in PROSE_NAMES:
        return "prose"
    if suffix in SOURCE_SUFFIXES or name in SOURCE_NAMES:
        return "comments"
    if script_families(path):
        return "comments"
    return None


def relative_path(path: Path) -> Path:
    try:
        return path.resolve().relative_to(Path.cwd().resolve())
    except ValueError:
        return path


def excluded(path: Path, patterns: Sequence[str]) -> bool:
    candidates = {path.as_posix(), relative_path(path).as_posix()}
    return any(
        fnmatch.fnmatch(path.name, pattern)
        or any(fnmatch.fnmatch(candidate, pattern) for candidate in candidates)
        for pattern in patterns
    )


def in_excluded_folder(path: Path, patterns: Sequence[str]) -> bool:
    root = project_root(path)
    folders = [parent for parent in path.resolve().parents if root and root in parent.parents]
    return any(excluded(folder, patterns) for folder in folders)


def license_name(path: Path) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatch(name, pattern) for pattern in DEFAULT_EXCLUDED_NAMES)


def project_root(path: Path) -> Path | None:
    absolute = path.resolve()
    for directory in (absolute, *absolute.parents):
        if (directory / ".git").exists():
            return directory
    return None


def project_directories(path: Path) -> tuple[str, ...]:
    """The directories between the project root and path, so a checkout under /tmp or build/ isn't mistaken for one."""
    relative = relative_path(path)
    if not relative.is_absolute():
        return relative.parts[:-1]
    root = project_root(path)
    if root is None:
        return ()
    return path.resolve().relative_to(root).parts[:-1]


def ignore_file_patterns(root: Path) -> tuple[str, ...]:
    """Globs from the project's .soft-wrap-ignore, one per line; # starts a comment and a trailing / names a directory."""
    ignore_file = root / IGNORE_FILE
    try:
        modified = ignore_file.stat().st_mtime_ns
    except OSError:
        return ()
    return read_ignore_file(ignore_file, modified)


@functools.lru_cache(maxsize=None)
def read_ignore_file(ignore_file: Path, modified: int) -> tuple[str, ...]:
    """Keyed on the modification time too, so an edited ignore file applies to the next scan in the same process."""
    try:
        lines = ignore_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ()
    patterns = (line.strip() for line in lines)
    return tuple(pattern for pattern in patterns if pattern and not pattern.startswith("#"))


def ignored_by_project(path: Path) -> bool:
    """Whether the .soft-wrap-ignore at the project root (the nearest .git, else the working directory) lists path or a directory it is in."""
    root = project_root(path)
    if root is None:
        root = Path.cwd().resolve()
    try:
        parts = path.resolve().relative_to(root).parts
    except ValueError:
        return False
    patterns = ignore_file_patterns(root)
    for depth in range(1, len(parts) + 1):
        relative = "/".join(parts[:depth])
        name = parts[depth - 1]
        directory = depth < len(parts) or path.is_dir()
        for pattern in patterns:
            if pattern.endswith("/"):
                if not directory:
                    continue
                pattern = pattern.rstrip("/")
            if fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(name, pattern):
                return True
    return False


def excluded_by_default(path: Path) -> bool:
    """Vendored code and license texts belong to someone else; their line breaks stay."""
    if license_name(path):
        return True
    return any(part.lower() in IGNORED_DIRECTORIES for part in project_directories(path))


def generated(text: str) -> bool:
    header = text.splitlines()[:GENERATED_HEADER_LINES]
    return any(GENERATED_HEADER.search(line) for line in header)


def walk_directory(
    directory: Path, patterns: Sequence[str], default_excludes: bool = True
) -> Iterator[Path]:
    for root, directories, filenames in os.walk(directory, followlinks=False):
        directories[:] = sorted(
            name
            for name in directories
            if name.lower() not in IGNORED_DIRECTORIES
            and not excluded(Path(root) / name, patterns)
            and not ignored_by_project(Path(root) / name)
        )
        for filename in sorted(filenames):
            path = Path(root) / filename
            if excluded(path, patterns) or (default_excludes and license_name(path)):
                continue
            if ignored_by_project(path):
                continue
            if infer_mode(path) is not None and path.suffix.lower() not in NAMED_ONLY_SUFFIXES:
                yield path


def collect_files(
    paths: Sequence[str],
    forced_mode: str,
    patterns: Sequence[str],
    default_excludes: bool = True,
) -> tuple[list[tuple[Path, str]], list[str]]:
    files: list[tuple[Path, str]] = []
    errors: list[str] = []
    seen: set[Path] = set()
    for raw_path in paths:
        path = Path(raw_path)
        if not path.exists():
            errors.append(f"{path}: path does not exist")
            continue
        candidates: Iterable[Path]
        if path.is_dir():
            candidates = walk_directory(path, patterns, default_excludes)
        elif excluded(path, patterns) or ignored_by_project(path):
            continue
        elif default_excludes and excluded_by_default(path):
            continue
        else:
            candidates = [path]
        for candidate in candidates:
            key = candidate.resolve()
            if key in seen:
                continue
            mode = forced_mode if forced_mode != "auto" else infer_mode(candidate)
            if mode is None:
                errors.append(
                    f"{candidate}: unsupported file type; pass --mode markdown, --mode prose or --mode comments"
                )
                continue
            seen.add(key)
            files.append((candidate, mode))
    return files, errors


def run_git(root: Path, *arguments: str) -> bytes:
    result = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True)
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise GitError(detail or f"git {arguments[0]} failed")
    return result.stdout


def comparison_commit(root: Path, base: str | None) -> tuple[str, str]:
    """The commit where this branch left the base, and the base's name."""
    candidates = [base] if base else ["origin/HEAD", "origin/main", "origin/master", "main", "master"]
    for candidate in candidates:
        try:
            run_git(root, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}")
        except GitError:
            continue
        return run_git(root, "merge-base", candidate, "HEAD").decode().strip(), candidate
    raise GitError(f"no commit called {base}" if base else "no main branch to compare with; pass --base")


def changed_line_numbers(diff: bytes) -> dict[bytes, set[int]]:
    """Read which lines, counted from 0, a "git diff -U0" adds to each file."""
    changes: dict[bytes, set[int]] = {}
    current: set[int] = set()
    remaining = 0
    for line in diff.split(b"\n"):
        if remaining:
            # Inside a hunk, so a line that only looks like a file header is not taken for one.
            if not line.startswith(b"\\"):
                remaining -= 1
            continue
        hunk = HUNK_HEADER.match(line)
        if hunk:
            start = int(hunk["start"]) - 1
            added = int(hunk["added"] or 1)
            current.update(range(start, start + added))
            remaining = added + int(hunk["removed"] or 1)
        elif line.startswith(b"+++ "):
            name = line[4:].rstrip(b"\t")
            if name.startswith(b'"'):
                raise GitError(f"cannot read the file name {name.decode('utf-8', 'replace')}")
            current = changes.setdefault(name, set())
    return changes


def changed_files(root: Path, base: str | None) -> tuple[dict[Path, set[int] | None], str]:
    """Each file this branch changed, committed or not, with the changed lines. None means every line, for a file Git doesn't track yet."""
    commit, name = comparison_commit(root, base)
    diff = run_git(
        root, "-c", "core.quotePath=false", "diff", "-U0", "--find-renames", "--no-color", "--no-ext-diff",
        "--no-textconv", "--submodule=short", "--no-relative", "--text", "--inter-hunk-context=0", "--diff-filter=d", "--src-prefix=", "--dst-prefix=", commit, "--",
    )
    untracked = run_git(root, "ls-files", "--others", "--exclude-standard", "-z")
    files: dict[Path, set[int] | None] = {
        root / os.fsdecode(path): lines for path, lines in changed_line_numbers(diff).items()
    }
    files.update({root / os.fsdecode(path): None for path in untracked.split(b"\0") if path})
    return {path: lines for path, lines in files.items() if path.is_file() and not path.is_symlink()}, name


def display_path(path: Path) -> str:
    return str(relative_path(path))


def read_utf8(path: Path) -> tuple[str | None, str | None]:
    try:
        data = path.read_bytes()
    except OSError as error:
        return None, str(error)
    if b"\0" in data:
        return None, "binary file"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "not UTF-8"


def check_file(
    path: Path,
    mode: str,
    fix: bool,
    strict: bool,
    default_excludes: bool = True,
    changed_lines: set[int] | None = None,
) -> tuple[int, int, str | None]:
    text, error = read_utf8(path)
    if error or text is None:
        return 0, 0, error
    if default_excludes and generated(text):
        return 0, 0, None
    families = comment_families_for(path) if mode == "comments" else None
    config_keys = path.suffix.lower() in YAML_SUFFIXES
    changed = None
    if changed_lines is not None:
        changed = [index in changed_lines for index in range(len(split_physical_lines(text)))]
    fixed = 0
    if fix:
        updated, fixed = apply_safe_fixes(text, mode, families, config_keys, strict, changed)
        if updated != text:
            try:
                path.write_bytes(updated.encode("utf-8"))
            except OSError as write_error:
                return 0, 0, str(write_error)
            text = updated
    violations = analyze_text(text, mode, strict, families, config_keys, changed)
    shown_path = display_path(path)
    for violation in violations:
        print(
            f"{shown_path}:{violation.line_index + 1}:{violation.content_start + 1}: {violation.code} {violation.message}"
        )
    return len(violations), fixed, None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find hard line breaks inside paragraphs in Markdown and code comments, and inside sentences in plain text."
    )
    parser.add_argument("paths", nargs="*", help="files or directories; the default is the working directory, or with --changed the whole repository")
    parser.add_argument(
        "--changed",
        action="store_true",
        help="check only the paragraphs this Git branch changed, committed or not",
    )
    parser.add_argument(
        "--base",
        metavar="REF",
        help="with --changed, the branch to compare with; the default is the repository's main branch",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="join high-confidence continuations in place; with --strict, join lower-confidence ones too",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="also report lower-confidence capitalized or numeric continuations",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "markdown", "prose", "comments"),
        default="auto",
        help="override file-type detection",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="exclude a path or basename glob; repeat as needed (a project can also list globs in .soft-wrap-ignore)",
    )
    parser.add_argument(
        "--no-default-excludes",
        dest="default_excludes",
        action="store_false",
        help=(
            "also check files marked as generated, and vendored files and license texts "
            "named on the command line; directory scans still skip dependency and build directories"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.base and not args.changed:
        parser.error("--base only works with --changed")
    paths = args.paths or ["."]
    changes: dict[Path, set[int] | None] = {}
    base_name = ""
    if args.changed:
        try:
            for root in {project_root(Path(path)) for path in paths}:
                if root is None:
                    raise GitError("--changed needs files in a Git repository")
                root_changes, base_name = changed_files(root, args.base)
                changes.update(root_changes)
        except (GitError, OSError) as error:
            print(f"--changed: {error}", file=sys.stderr)
            return 2
        if not args.paths:
            paths = [
                str(path)
                for path in sorted(changes)
                if (args.mode != "auto" or infer_mode(path))
                and path.suffix.lower() not in NAMED_ONLY_SUFFIXES
                and not in_excluded_folder(path, args.exclude)
            ]
    files, collection_errors = collect_files(
        paths, args.mode, args.exclude, args.default_excludes
    )
    if args.changed:
        files = [(path, mode) for path, mode in files if path.resolve() in changes]
    for error in collection_errors:
        print(error, file=sys.stderr)
    findings = 0
    fixed = 0
    file_errors = 0
    for path, mode in files:
        path_findings, path_fixed, error = check_file(
            path, mode, args.fix, args.strict, args.default_excludes, changes.get(path.resolve())
        )
        if error:
            print(f"{display_path(path)}: {error}", file=sys.stderr)
            file_errors += 1
            continue
        findings += path_findings
        fixed += path_fixed
    if fixed:
        noun = "break" if fixed == 1 else "breaks"
        print(f"Fixed {fixed} hard line {noun}.")
    if args.changed:
        noun = "file" if len(files) == 1 else "files"
        print(f"Checked the changes in {len(files)} {noun} since {base_name}.")
    if collection_errors or file_errors:
        return 2
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
