import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "skills"
    / "soft-wrap"
    / "scripts"
    / "soft_wrap.py"
)
SPEC = importlib.util.spec_from_file_location("soft_wrap", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
SOFT_WRAP = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SOFT_WRAP
SPEC.loader.exec_module(SOFT_WRAP)


class ProseTest(unittest.TestCase):
    def test_finds_and_fixes_a_wrapped_sentence(self):
        source = "A report without events needs an explicit\nzero rather than an empty object.\n"

        violations = SOFT_WRAP.analyze_text(source, "prose")
        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual([2], [item.line_index + 1 for item in violations])
        self.assertEqual(1, count)
        self.assertEqual(
            "A report without events needs an explicit zero rather than an empty object.\n",
            corrected,
        )

    def test_allows_complete_sentences_on_separate_lines(self):
        source = "The first sentence is complete.\nThe second sentence is complete.\n"

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "prose"))

    def test_finds_a_wrapped_list_item(self):
        source = "- Keep this entire sentence on\n  one physical line.\n"

        violations = SOFT_WRAP.analyze_text(source, "prose")
        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual([2], [item.line_index + 1 for item in violations])
        self.assertEqual(1, count)
        self.assertEqual("- Keep this entire sentence on one physical line.\n", corrected)

    def test_fixes_every_line_of_a_multiply_wrapped_list_item(self):
        source = "- Keep this entire\n  sentence on one\n  physical line.\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual(2, count)
        self.assertEqual("- Keep this entire sentence on one physical line.\n", corrected)

    def test_skips_frontmatter_fences_tables_and_explicit_breaks(self):
        source = """---
description: a folded
  value
---
```
code that
wraps
```
| name | long value |
| --- | --- |
This is an intentional Markdown break.\x20\x20
continued after the break.
"""

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "prose"))

    def test_strict_mode_reports_a_capitalized_continuation_without_fixing_it(self):
        source = "Send this request to the\nOpenAI API before continuing.\n"

        normal = SOFT_WRAP.analyze_text(source, "prose")
        strict = SOFT_WRAP.analyze_text(source, "prose", strict=True)
        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual([], normal)
        self.assertEqual(1, len(strict))
        self.assertFalse(strict[0].certain)
        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_strict_fix_applies_capitalized_continuations(self):
        source = "Send this request to the\nOpenAI API before continuing.\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose", strict=True)

        self.assertEqual(1, count)
        self.assertEqual("Send this request to the OpenAI API before continuing.\n", corrected)

    def test_punctuation_inside_a_code_span_does_not_end_the_sentence(self):
        source = "- Spans and clocks with `over?`\n  and `done?`, status, and the rest.\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual(1, count)
        self.assertEqual("- Spans and clocks with `over?` and `done?`, status, and the rest.\n", corrected)

    def test_punctuation_after_a_code_span_still_ends_the_sentence(self):
        source = "Call `reset!`.\nthen the next step starts.\n"

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "prose", strict=True))

    def test_skips_indented_literal_blocks(self):
        source = "    code that looks like\n    wrapped prose to a heuristic\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_ignore_directive_keeps_the_next_line_apart(self):
        source = "<!-- soft-wrap: ignore-next-line -->\nthis line stays\nby itself\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "prose")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_strict_mode_allows_a_new_sentence_after_a_url(self):
        source = "Read more at https://example.com/guide\nThe guide covers setup.\n"

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "prose", strict=True))


class MarkdownTest(unittest.TestCase):
    def codes(self, source):
        return [item.code for item in SOFT_WRAP.analyze_text(source, "markdown")]

    def assert_fixed(self, expected, source):
        self.assertEqual(expected, SOFT_WRAP.apply_safe_fixes(source, "markdown")[0])

    def assert_left_alone(self, source):
        self.assertEqual([], self.codes(source))
        self.assert_fixed(source, source)

    def test_joins_every_line_of_a_paragraph(self):
        self.assert_fixed(
            "Send this to the OpenAI API first. Then wait. 3 retries are enough.\n\nA new paragraph.\n",
            "Send this to the\nOpenAI API first.\nThen wait.\n3 retries are enough.\n\nA new paragraph.\n",
        )

    def test_joins_a_list_item_and_a_quote(self):
        self.assert_fixed(
            "1. First. Second.\n    - Nested one. Two. Three.\n\n> Quoted. More.\n",
            "1. First.\n   Second.\n    - Nested one.\n      Two.\n      Three.\n\n> Quoted.\n> More.\n",
        )

    def test_keeps_quoted_paragraphs_apart(self):
        self.assert_left_alone("> One paragraph.\n>\n> Another paragraph.\n")

    def test_keeps_deliberate_breaks_even_after_joining_the_line_before(self):
        self.assert_left_alone("One.<br>\nTwo.\\\nThree.\n")
        self.assert_fixed("One. Two.  \nThree.\n", "One.\nTwo.  \nThree.\n")

    def test_leaves_structure_alone(self):
        self.assert_left_alone("a | b\n--- | ---\nOne. | two\nThree. | four\n")
        self.assert_left_alone("> [!NOTE]\n> Read this.\n")
        self.assert_left_alone("[![CI](a.svg)](b)\n[![Gem](c.svg)](d)\n")
        self.assert_left_alone("<!-- A note\nover two lines.\nAnd three. -->\n")
        self.assert_left_alone("<pre>\nOne.\nTwo.\n</pre>\n")
        self.assert_left_alone('<img align="right"\n  alt="A logo">\n')
        self.assert_left_alone("$$\na = b\nc = d\n$$\n")
        self.assert_left_alone("Text.\n\n    code.\n    more.\n")
        self.assert_left_alone("[one]: https://example.com\n[two]: https://example.com\n")

    def test_checks_what_follows_a_table_or_an_unclosed_tag(self):
        self.assert_fixed("a | b\n--- | ---\n1 | 2\n- One. Two.\n", "a | b\n--- | ---\n1 | 2\n- One.\n  Two.\n")
        self.assert_fixed("Prices in $$ or <!-- are odd.\n\nOne. Two.\n", "Prices in $$ or <!-- are odd.\n\nOne.\nTwo.\n")

    def test_leaves_code_that_looks_like_a_list_alone(self):
        self.assert_left_alone("Example:\n\n    - name: Install nginx.\n      become: true\n      2nd: x\n")
        self.assert_left_alone("- Item.\n\n      - name: x.\n        become: true\n")

    def test_a_list_that_has_ended_does_not_turn_code_into_text(self):
        code = "\n    bin/setup\n    bin/dev start\n"
        for before in (
            "- Item.\n## Usage\n",
            "- Item.\n---\n",
            "- Item.\n\n```\nx\n```\n",
            "- Item.\n\na | b\n--- | ---\n1 | 2\n",
            "- Item.\n\n<!-- a\nb -->\n",
            "Text.\n\n* * *\n",
            "It has\n14. Next.\n",
            "1.\n",
        ):
            with self.subTest(before):
                self.assertIn(code, SOFT_WRAP.apply_safe_fixes(before + code, "markdown")[0])

    def test_keeps_a_fence_in_other_prose(self):
        source = "Run:\n~~~\nmake one\nmake two\n~~~\n"

        self.assertEqual((source, 0), SOFT_WRAP.apply_safe_fixes(source, "prose"))

    def test_joins_a_later_paragraph_of_a_list_item(self):
        self.assert_fixed("1.  First.\n\n    More. Text.\n", "1.  First.\n\n    More.\n    Text.\n")
        self.assert_fixed("- [ ] A.\n  - B.\n\n    C. D.\n", "- [ ] A.\n  - B.\n\n    C.\n    D.\n")

    def test_leaves_empty_items_underlines_and_other_front_matter_alone(self):
        self.assert_left_alone("### Steps\n1.\n2.\n3.\n")
        self.assert_left_alone("Release notes\n--\n\nTitle\n=\n")
        self.assert_left_alone('+++\ntitle = "x"\nDraft = 1\n+++\n')
        self.assert_left_alone("*[HTML]: Hyper\n*[W3C]: World\n")
        self.assert_left_alone("!!! note\n    This is one.\n    And two.\n")
        self.assert_left_alone("{% highlight ruby %}\none\ntwo\n{% endhighlight %}\n")

    def test_a_heading_underline_in_other_prose_is_not_a_fence(self):
        source = "One\n~~~~~~\n\nText that\nwraps.\n\nTwo\n~~~\n\nText that\nwraps.\n"

        self.assertEqual([4, 10], [item.line_index for item in SOFT_WRAP.analyze_text(source, "prose")])

    def test_leaves_raw_html_alone_until_a_blank_line(self):
        self.assert_fixed("<div>\nOne.\nTwo.\n\nThree. Four.\n</div>\n", "<div>\nOne.\nTwo.\n\nThree.\nFour.\n</div>\n")
        self.assert_left_alone("<pre>\nOne.\n\nTwo.\nThree.\n")

    def test_a_fence_ends_only_at_its_own_closing_fence(self):
        self.assert_left_alone("````md\n```sh\none\n```\ntwo\nthree\n````\n")
        self.assert_left_alone("- ```sh\n  one\n  two\n  ```\n")

    def test_reports_but_does_not_join_lines_that_may_be_meant_to_stay_apart(self):
        for source in (
            "**Owner:** Sam\n**Status:** open\n",
            "Run this:\nbin/setup\n",
            "It ranks stock-\nsessions by size.\n",
            "- An item.\nA new thought.\n",
            "Returns {ok: true}\nand then stops.\n",
        ):
            with self.subTest(source):
                self.assertEqual(["SW003"], self.codes(source))
                self.assertEqual((source, 0), SOFT_WRAP.apply_safe_fixes(source, "markdown", strict=True))

    def test_reports_a_paragraph_over_the_limit(self):
        self.assertEqual(["SW004"], self.codes("a" * 1001 + "\n"))
        self.assert_left_alone("a" * 1000 + "\n")
        self.assert_left_alone("```\n" + "a" * 1001 + "\n```\n")

    def test_other_prose_keeps_a_line_for_each_sentence_or_value(self):
        self.assertEqual("markdown", SOFT_WRAP.infer_mode(Path("README.md")))
        self.assertEqual("prose", SOFT_WRAP.infer_mode(Path("requirements.txt")))
        self.assertEqual([], SOFT_WRAP.analyze_text("One.\nTwo.\n", "prose"))


class ChangedTest(unittest.TestCase):
    OLD = "Old text that is\nwrapped by hand.\n\nMore old\ntext here\nto edit.\n"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.git("init", "-q", "-b", "main")
        self.write("guide.md", self.OLD)
        self.write("old name.md", self.OLD)
        self.write("app.rb", "# Old comment\n# that wraps.\n\nx = 1\n")
        self.commit()
        self.git("checkout", "-q", "-b", "work")

    def git(self, *arguments):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *identity, *arguments], check=True, capture_output=True)

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def run_checker(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = SOFT_WRAP.main(["--changed", *arguments])
        return status, output.getvalue() + errors.getvalue()

    def test_fixes_only_the_paragraph_that_changed(self):
        self.write("guide.md", self.OLD.replace("text here", "words here"))

        status, output = self.run_checker("--fix")

        self.assertEqual(0, status, output)
        self.assertEqual("Old text that is\nwrapped by hand.\n\nMore old words here to edit.\n", self.read("guide.md"))
        self.assertEqual("# Old comment\n# that wraps.\n\nx = 1\n", self.read("app.rb"))

    def test_sees_committed_and_untracked_changes(self):
        self.write("app.rb", "# Old comment\n# that wraps.\n\n# New comment\n# that wraps.\nx = 1\n")
        self.commit()
        self.write("new.md", "One.\nTwo.\n")

        status, output = self.run_checker()

        self.assertEqual(1, status)
        self.assertEqual(
            ["app.rb:5:3: SW001", "new.md:2:1: SW001"],
            [" ".join(line.split(" ")[:2]) for line in output.splitlines()[:-1]],
        )
        self.assertEqual("Checked the changes in 2 files since main.", output.splitlines()[-1])

    def test_a_renamed_file_is_not_all_new(self):
        self.git("mv", "old name.md", "new name.md")
        self.write("new name.md", self.OLD + "\nAdded.\nText.\n")

        status, output = self.run_checker("new name.md")

        self.assertEqual(1, status)
        self.assertEqual(1, output.count("SW001"), output)

    def test_a_changed_line_that_looks_like_a_file_header(self):
        self.write("guide.md", self.OLD + "\n++ b/app.rb\n\nAdded.\nText.\n")

        self.assertIn("guide.md:11:1: SW001", self.run_checker()[1])

    def test_exclude_covers_a_folder(self):
        (self.root / "generated").mkdir()
        self.write("generated/api.md", "Two\nthree.\n")

        status, _output = self.run_checker("--fix", "--exclude", "generated")

        self.assertEqual(0, status)
        self.assertEqual("Two\nthree.\n", self.read("generated/api.md"))

    def test_checks_a_file_that_git_calls_binary(self):
        self.write(".gitattributes", "*.md -diff\n")
        self.write("guide.md", self.OLD + "\nAdded.\nText.\n")

        self.assertIn("guide.md:9:1: SW001", self.run_checker()[1])

    def test_a_form_feed_does_not_shift_the_changed_lines(self):
        self.write("guide.md", "Page.\f\n\n" + self.OLD)
        self.git("commit", "-q", "-am", "x")
        self.write("guide.md", "Page.\f\n\n" + self.OLD.replace("text here", "words here"))

        self.assertEqual(2, self.run_checker("--base", "HEAD")[1].count("SW001"))

    def test_an_unknown_base_is_an_error_and_not_a_pass(self):
        status, output = self.run_checker("--base", "nowhere")

        self.assertEqual(2, status)
        self.assertIn("no commit called nowhere", output)

    def test_outside_a_repository_is_an_error(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            os.chdir(elsewhere)
            self.assertEqual(2, self.run_checker()[0])
            os.chdir(self.root)


class CommentTest(unittest.TestCase):
    def test_finds_and_fixes_a_wrapped_source_comment(self):
        source = "# Cache an explicit zero when a report has\n# no qualifying events.\nvalue = 0\n"

        violations = SOFT_WRAP.analyze_text(source, "comments")
        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual([2], [item.line_index + 1 for item in violations])
        self.assertEqual(1, count)
        self.assertEqual(
            "# Cache an explicit zero when a report has no qualifying events.\nvalue = 0\n",
            corrected,
        )

    def fix(self, source, name="app.rb"):
        path = Path(name)
        return SOFT_WRAP.apply_safe_fixes(
            source, "comments", SOFT_WRAP.comment_families_for(path), path.suffix in SOFT_WRAP.YAML_SUFFIXES
        )[0]

    def test_joins_the_sentences_of_a_paragraph_and_keeps_paragraphs_apart(self):
        self.assertEqual(
            "# The first sentence is here. The second one follows.\n#\n# A new paragraph starts.\n",
            self.fix("# The first sentence is here.\n# The second one follows.\n#\n# A new paragraph starts.\n"),
        )

    def test_joins_a_full_line_whatever_the_next_one_starts_with(self):
        full = "# Yields each travel time whose end is on another clock than the trip has, so"
        for rest in ("Google can place it.", "{ low:, high: } is the shape.", "=after works.", ":invalid."):
            with self.subTest(rest):
                self.assertEqual(f"{full} {rest}\n", self.fix(f"{full}\n# {rest}\n"))

    def test_leaves_comments_that_are_not_running_text_alone(self):
        full = "# The rest of this line is long enough to have been wrapped by the editor here"
        for source in (
            f"{full}\n# - an item\n# - another item\n",
            f"{full}\n# (1) an item\n# (2) another item\n",
            f"{full}\n# rubocop:disable Style/Foo\n",
            f"{full}\n# @param name [String] the name\n",
            full + "\n# config.cache = { a: 1 }\n",
            "# ── ruby build deps ─────────\n# Native extensions need these packages.\n",
            "# It returns the stops in order.\n# scope: the trip it reads them from\n",
            '# Sample payload\n#     "title": "Add a cache",\n#     "description": "It is slow",\n',
            "# See the documentation for more\n# Lines above are kept short\n",
            "# Example:\n# ```\n# some words that\n# look like text\n# ```\n",
            "# return unless valid?\n# Trip.find_by(id: 1)\n",
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source))

    def test_joins_a_line_that_starts_with_an_rdoc_name(self):
        full = "# The +host+ is the name of the server that the request is sent to, and the"
        self.assertEqual(f"{full} +port+ is its number.\n", self.fix(f"{full}\n# +port+ is its number.\n"))

    def test_a_todo_can_run_on(self):
        self.assertEqual("# TODO: Remove this once the old rows are gone.\n", self.fix("# TODO: Remove this once the\n# old rows are gone.\n"))

    def test_leaves_text_inside_strings_alone(self):
        wrapped = "# This text is part of\n# the string and must stay.\n"
        self.assertEqual(f"x = <<~SH\n{wrapped}SH\n", self.fix(f"x = <<~SH\n{wrapped}SH\n"))
        self.assertEqual(f"run(<<~A, <<~'B')\nA\n{wrapped}B\n", self.fix(f"run(<<~A, <<~'B')\nA\n{wrapped}B\n"))
        self.assertEqual(f"x = 1\n__END__\n{wrapped}", self.fix(f"x = 1\n__END__\n{wrapped}"))
        self.assertEqual(f'x = """\n{wrapped}"""\n', self.fix(f'x = """\n{wrapped}"""\n', "a.py"))
        script = "const x = `\n// This text is part of\n// the string.\n`;\n"
        self.assertEqual(script, self.fix(script, "a.js"))
        block = "body: |\n  # This text is part of\n  # the value.\nother: 1\n"
        self.assertEqual(block, self.fix(block, "a.yml"))

    def test_checks_what_follows_a_string(self):
        after = "# This text is not part of\n# the string.\n"
        for before, name in (("x = <<~A\nhi\nA\n", "a.rb"), ("body: |\n  hi\n", "a.yml"), ("run: |\n", "a.yml"), ("class << self\n", "a.rb")):
            with self.subTest(before):
                self.assertEqual(f"{before}# This text is not part of the string.\n", self.fix(before + after, name))

    def test_leaves_two_block_comments_apart(self):
        for source, name in (
            ("/* Buttons that sit in the header of each page keep their own size. */\n/* Links in the footer do not. */\n", "a.css"),
            ("/* primary colors for the header */\n/* secondary colors for the header */\n", "a.css"),
            ("/** The name of the person as shown */ name: string\n/** the age of the person */ age: number\n", "a.ts"),
            ("/* The first comment.\n * - ends here with these words */\n/* and another one starts here */\n", "a.js"),
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source, name))

    def test_joins_inside_one_block_comment(self):
        self.assertEqual("/* Cache the total so that the page loads. */\n", self.fix("/* Cache the total so\n * that the page loads. */\n", "a.js"))

    def test_leaves_comments_with_different_markers_apart(self):
        for source, name in (
            ("/// It finds the total and\n// returns it to the caller of this.\n", "a.rs"),
            ("## Heading for the class\n# the text that belongs to the class\n", "a.rb"),
            ("#' It finds the total of these.\n#' @param x the number\n", "a.r"),
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source, name))

    def test_keeps_the_mark_of_a_doc_comment_out_of_the_text(self):
        self.assertEqual("//! It finds the total and returns it.\n", self.fix("//! It finds the total and\n//! returns it.\n", "a.rs"))
        self.assertEqual("#' It finds the total and returns it.\n", self.fix("#' It finds the total and\n#' returns it.\n", "a.r"))

    def test_leaves_instructions_to_tools_alone(self):
        for directive in (
            "shellcheck source=lib/common.sh", "shellcheck shell=bash", "noqa", "renovate: datasource=docker", "i18n-tasks-use t('a.b')",
            "+goose Up", "%% [markdown]",
            "steep:ignore", "nosemgrep", ":nodoc:", "clang-format off", "NOLINTNEXTLINE(foo)", "deno-fmt-ignore",
            "oxlint-disable-next-line", "cspell:disable", '<reference types="node" />', "newtool:ignore", "newtool level=strict",
        ):
            with self.subTest(directive):
                source = f"# Load the shared helpers.\n# {directive}\n# Then use each of them.\n"
                self.assertEqual(source, self.fix(source))

    def test_leaves_a_list_of_labels_alone(self):
        for source, name in (
            ("# timeout: how long the call may wait before it gives up and reports an error to us\n"
             "# retries: how often the call is tried again before the error is shown to the user\n# verbose: prints more\n", "a.rb"),
            ("# :accept — takes the connection and sends the messages that a real server would send\n"
             "# :refuse — closes the connection\n", "a.rb"),
            ("# Point it at another server on the network by changing the next line to its address.\n# DB_HOST: 192.168.0.2\n", "a.yml"),
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source, name))

    def test_leaves_text_inside_quoted_strings_alone(self):
        wrapped = "# This text is part of\n# the string and must stay.\n"
        for source, name in (
            (f'usage="\n{wrapped}"\n', "a.sh"),
            (f'let x = "one\n{wrapped}";\n', "a.rs"),
            (f'let x = r#"a "b"\n{wrapped}"#;\n', "a.rs"),
            (f'x = "one\n{wrapped}" + "two\n{wrapped}"\n', "a.rb"),
            ("a: | # note\n  # This text is part of\n  # the value.\n", "a.yml"),
            ("run: |\n  cat <<EOF\n  # This text is part of\n  # the file.\n  EOF\n", "a.yml"),
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source, name))

    def test_leaves_every_kind_of_heredoc_alone(self):
        wrapped = "# This text is part of\n# the file and must stay.\n"
        for start, end, name in (("<< EOF", "EOF", "a.sh"), ("<< 'EOF'", "EOF", "a.sh"), ("<<\\EOF", "EOF", "a.sh"), ("<<'END-OF-FILE'", "END-OF-FILE", "a.sh"), ("<<<EOT", "EOT;", "a.php"), ("<<<EOT", "EOT, $id);", "a.php")):
            with self.subTest(start):
                self.assertEqual(f"cat {start}\n{wrapped}{end}\n", self.fix(f"cat {start}\n{wrapped}{end}\n", name))
        self.assertEqual("list << item\n# The text goes on here.\nitem\n", self.fix("list << item\n# The text goes\n# on here.\nitem\n"))

    def test_leaves_code_examples_in_comments_alone(self):
        for source, name in (
            ("# @example\n#   # Skip the record when it is draft\n#   next if record.draft?\n", "a.rb"),
            ("# @example\n#   user.reload\n#   return if foo && foo.empty?\n", "a.rb"),
            ("/**\n * @example\n * // Convert 8 quarters to years\n * const result = quartersToYears(8)\n *\n * // wait for the thing\n * await foo.done\n */\n", "a.js"),
            ("# Skips the drafts.\n#\n#     take the first one\n#     and the next one\n", "a.rb"),
            ("/// # Panics\n/// panics if the file is empty\n", "a.rs"),
            ("-- drop table users;\n-- drop table posts;\n", "a.sql"),
            ("# cd foo\n# bundle exec rake db:migrate\n", "a.sh"),
        ):
            with self.subTest(source):
                self.assertEqual(source, self.fix(source, name))

    def test_joins_a_wrapped_item_of_an_indented_list(self):
        self.assertEqual(
            "# It takes these steps:\n#   1. the row is locked so that no other job can take it\n#   2. it runs\n",
            self.fix("# It takes these steps:\n#   1. the row is locked so that\n#      no other job\n#      can take it\n#   2. it runs\n"),
        )

    def test_joins_what_follows_a_code_example(self):
        self.assertEqual(
            "/**\n * @example\n * foo()\n * @returns the total and nothing\n *\n * It finds the total and returns it.\n */\n",
            self.fix("/**\n * @example\n * foo()\n * @returns the total and nothing\n *\n * It finds the total\n * and returns it.\n */\n", "a.js"),
        )
        self.assertEqual(
            "# @example\n#   foo\n#\n# This text comes after the example.\n",
            self.fix("# @example\n#   foo\n#\n# This text comes after\n# the example.\n"),
        )

    def test_leaves_a_license_identifier_alone(self):
        source = "# Copyright 2024 Foo Inc. All rights reserved.\n# SPDX-License-Identifier: Apache-2.0\n# Use of this file is governed by the license.\n"
        self.assertEqual(source, self.fix(source))

    def test_checks_a_comment_after_an_unusual_quote(self):
        after = "# This text is not part of\n# a string.\n"
        for before in ("x = '\"'\n", 'x = 1 # a 5" pipe\n', 'x = "a\\"b"\n', 'x = "a\nb"\n', "x = /[\"']a/\n", 'x = /b: "/\n'):
            with self.subTest(before):
                self.assertEqual(f"{before}# This text is not part of a string.\n", self.fix(before + after))

    def test_reports_a_comment_over_the_limit(self):
        found = SOFT_WRAP.analyze_text("# " + "some more words " * 70 + "\n", "comments")
        self.assertEqual(["SW004"], [item.code for item in found])

    def test_treats_an_abbreviation_as_mid_sentence(self):
        source = "// Retry transient failures, e.g.\n// network timeouts.\n"

        self.assertEqual(1, len(SOFT_WRAP.analyze_text(source, "comments")))

    def test_skips_commented_code_and_aligned_layout(self):
        source = """# GET /resource/new
# def new
#   super
# end
# key   description that keeps
#       its layout
"""

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "comments"))

    def test_checks_block_comments(self):
        source = "/**\n * Keep the prose sentence on\n * one physical line.\n */\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(1, count)
        self.assertEqual(
            "/**\n * Keep the prose sentence on one physical line.\n */\n",
            corrected,
        )

    def test_language_comment_families_do_not_rewrite_c_preprocessor_directives(self):
        source = "#include <alpha.h>\n#include <beta.h>\n"
        families = SOFT_WRAP.comment_families_for(Path("main.c"))

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments", families)

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_language_comment_families_do_not_rewrite_css_custom_properties(self):
        source = "  --foreground: black;\n  --background: white;\n"
        families = SOFT_WRAP.comment_families_for(Path("theme.css"))

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments", families)

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_block_comment_markers_are_ignored_outside_a_block(self):
        source = "*destination\n*source\n"
        families = SOFT_WRAP.comment_families_for(Path("pointers.c"))

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments", families)

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_does_not_join_commented_out_commands(self):
        source = """# docker run --rm app bin/rails db:prepare
# docker run -d app
#   bin/rails admin:grant EMAIL
#   bin/rails admin:revoke EMAIL
"""

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_does_not_join_commented_out_yaml_config(self):
        source = """# Use bin/rails credentials:edit to set the AWS secrets (as aws:access_key_id)
# amazon:
#   service: S3
#   access_key_id: <%= Rails.application.credentials.dig(:aws, :access_key_id) %>
#   region: us-east-1
"""
        families = SOFT_WRAP.comment_families_for(Path("storage.yml"))

        corrected, count = SOFT_WRAP.apply_safe_fixes(
            source, "comments", families, config_keys=True
        )

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_does_not_join_a_comment_containing_erb(self):
        source = "# Cap age of oldest cache entry to fulfill retention policies\n# max_age: <%= 60.days.to_i %>\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_does_not_join_a_commented_out_method_call_with_a_literal(self):
        source = '# Configure Using Gemfile\n# gem "pg"\n'

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_strict_mode_allows_a_new_sentence_after_a_command_or_url(self):
        source = """# Run explicitly: bin/rails runner script/backfill.rb
#
# Check spelling with https://github.com/crate-ci/typos
# If the spelling is incorrect, fix it.
"""

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "comments", strict=True))

    def test_joins_list_item_continuations_onto_the_item(self):
        source = (
            "# 3. An existing account is matched by the verified email, so the\n"
            "#    authority for that address decides\n"
            "#    who signs in.\n"
            "# 4. Nothing else changes.\n"
        )

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(2, count)
        self.assertEqual(
            "# 3. An existing account is matched by the verified email, so the authority for that address decides who signs in.\n"
            "# 4. Nothing else changes.\n",
            corrected,
        )

    def test_joins_a_lowercase_continuation_after_a_colon(self):
        source = "# The limit protects the one person who reached it:\n# who keeps running into limits.\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(1, count)
        self.assertEqual(
            "# The limit protects the one person who reached it: who keeps running into limits.\n",
            corrected,
        )

    def test_joins_a_longer_continuation_after_a_colon(self):
        source = "# The limit protects the one person:\n# who keeps running\n# into limits.\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(2, count)
        self.assertEqual("# The limit protects the one person: who keeps running into limits.\n", corrected)

    def test_does_not_join_a_command_example_after_a_colon(self):
        source = "# Run this:\n# echo hello\n# 1. Or this:\n#    echo goodbye\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_strict_mode_allows_a_capitalized_line_after_a_colon(self):
        source = "# Two steps follow:\n# Install the gems first.\n"

        self.assertEqual([], SOFT_WRAP.analyze_text(source, "comments", strict=True))

    def test_ignore_directive_keeps_the_next_line_apart(self):
        source = "# The hosts are\n# soft-wrap: ignore-next-line\n# alpha beta gamma\n# delta epsilon\n"

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments")

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)

    def test_skips_preserved_license_blocks(self):
        source = "/*! @preserve\n * Library v1.0 is distributed under\n * the MIT license\n */\n"
        families = SOFT_WRAP.comment_families_for(Path("library.js"))

        corrected, count = SOFT_WRAP.apply_safe_fixes(source, "comments", families)

        self.assertEqual(0, count)
        self.assertEqual(source, corrected)


class FileCollectionTest(unittest.TestCase):
    def test_directory_scan_ignores_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "README.md").write_text("A wrapped\nsentence.\n", encoding="utf-8")
            dependency = root / "node_modules"
            dependency.mkdir()
            (dependency / "README.md").write_text(
                "Another wrapped\nsentence.\n", encoding="utf-8"
            )

            files, errors = SOFT_WRAP.collect_files([str(root)], "auto", [])

            self.assertEqual([], errors)
            self.assertEqual([root / "README.md"], [path for path, _mode in files])

    def test_a_scan_leaves_text_data_and_fixtures_out(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "test" / "fixtures").mkdir(parents=True)
            for name in ("data.txt", "test/fixtures/page.md", "guide.md"):
                (root / name).write_text("One.\nTwo.\n", encoding="utf-8")

            scanned, _errors = SOFT_WRAP.collect_files([str(root)], "auto", [])
            named, _errors = SOFT_WRAP.collect_files([str(root / "data.txt")], "auto", [])

            self.assertEqual([root / "guide.md"], [path for path, _mode in scanned])
            self.assertEqual([(root / "data.txt", "prose")], named)

    def test_scans_extensionless_scripts_by_their_shebang(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "setup").write_text(
                "#!/usr/bin/env ruby\n# Prepare the app by installing gems and\n# loading the schema.\n",
                encoding="utf-8",
            )
            (root / "serve").write_text(
                "#!/usr/bin/env -S node --no-warnings\n// Start the server on\n// the configured port.\n",
                encoding="utf-8",
            )
            (root / "data").write_text("plain data\nwithout a shebang\n", encoding="utf-8")

            files, errors = SOFT_WRAP.collect_files([str(root)], "auto", [])

            self.assertEqual([], errors)
            self.assertEqual(
                [(root / "serve", "comments"), (root / "setup", "comments")], files
            )
            self.assertEqual(
                frozenset({"//", "/*"}), SOFT_WRAP.comment_families_for(root / "serve")
            )
            self.assertEqual(
                frozenset({"#"}), SOFT_WRAP.comment_families_for(root / "setup")
            )

    def test_exclude_applies_to_explicit_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            changelog = root / "CHANGELOG.md"
            changelog.write_text("A wrapped\nsentence.\n", encoding="utf-8")
            schema = root / "db" / "schema.rb"
            schema.parent.mkdir()
            schema.write_text("# A wrapped\n# sentence.\n", encoding="utf-8")

            files, errors = SOFT_WRAP.collect_files(
                [str(changelog), str(schema)], "auto", ["CHANGELOG.md", "*db/*schema.rb"]
            )

            self.assertEqual([], errors)
            self.assertEqual([], files)

    def test_explicit_files_skip_vendored_and_license_texts_by_default(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / ".git").mkdir()
            vendored = root / "vendor" / "lib" / "notes.md"
            vendored.parent.mkdir(parents=True)
            license_text = root / "fonts" / "Inter-OFL.txt"
            license_text.parent.mkdir()
            names = [vendored, license_text, root / "LICENSE", root / "LICENSE.md"]
            for path in names:
                path.write_text("A wrapped\nsentence.\n", encoding="utf-8")

            files, errors = SOFT_WRAP.collect_files([str(path) for path in names], "auto", [])
            included, _errors = SOFT_WRAP.collect_files(
                [str(path) for path in names], "auto", [], default_excludes=False
            )

            self.assertEqual([], errors)
            self.assertEqual([], files)
            self.assertEqual(len(names), len(included))

    def test_ignored_directory_names_above_the_project_do_not_exclude_it(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory) / "tmp" / "build" / "project"
            project.mkdir(parents=True)
            (project / ".git").mkdir()
            readme = project / "README.md"
            readme.write_text("A wrapped\nsentence.\n", encoding="utf-8")

            explicit, explicit_errors = SOFT_WRAP.collect_files([str(readme)], "auto", [])
            scanned, scan_errors = SOFT_WRAP.collect_files([str(project)], "auto", [])

            self.assertEqual([], explicit_errors + scan_errors)
            self.assertEqual([(readme, "markdown")], explicit)
            self.assertEqual([(readme, "markdown")], scanned)

    def test_check_file_fixes_strict_findings_when_asked(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "notes.md"
            path.write_text("Send this request to the\nOpenAI API before continuing.\n", encoding="utf-8")

            findings, fixed, error = SOFT_WRAP.check_file(path, "prose", True, True)

            self.assertEqual((0, 1, None), (findings, fixed, error))
            self.assertEqual(
                "Send this request to the OpenAI API before continuing.\n",
                path.read_text(encoding="utf-8"),
            )

    def test_ignore_file_at_the_project_root_excludes_paths(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / ".git").mkdir()
            (root / ".soft-wrap-ignore").write_text(
                "# Written by git-cliff\nCHANGELOG.md\n\ndocs/generated/\n", encoding="utf-8"
            )
            generated_docs = root / "docs" / "generated"
            generated_docs.mkdir(parents=True)
            names = [
                root / "CHANGELOG.md",
                generated_docs / "api.md",
                root / "docs" / "guide.md",
                root / "README.md",
            ]
            for path in names:
                path.write_text("A wrapped\nsentence.\n", encoding="utf-8")

            scanned, scan_errors = SOFT_WRAP.collect_files([str(root)], "auto", [])
            explicit, explicit_errors = SOFT_WRAP.collect_files(
                [str(path) for path in names], "auto", []
            )

            self.assertEqual([], scan_errors + explicit_errors)
            expected = [root / "README.md", root / "docs" / "guide.md"]
            self.assertEqual(expected, [path for path, _mode in scanned])
            self.assertEqual(sorted(expected), sorted(path for path, _mode in explicit))

    def test_directory_pattern_in_ignore_file_matches_at_any_depth(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / ".git").mkdir()
            (root / ".soft-wrap-ignore").write_text("generated/\n", encoding="utf-8")
            nested = root / "docs" / "generated" / "v1"
            nested.mkdir(parents=True)
            names = [
                root / "docs" / "generated" / "api.md",
                nested / "api.md",
                root / "docs" / "generated.md",
            ]
            for path in names:
                path.write_text("A wrapped\nsentence.\n", encoding="utf-8")

            scanned, _ = SOFT_WRAP.collect_files([str(root)], "auto", [])
            explicit, _ = SOFT_WRAP.collect_files([str(path) for path in names], "auto", [])

            expected = [root / "docs" / "generated.md"]
            self.assertEqual(expected, [path for path, _mode in scanned])
            self.assertEqual(expected, [path for path, _mode in explicit])

    def test_ignore_file_edits_apply_to_the_next_scan(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / ".git").mkdir()
            ignore_file = root / ".soft-wrap-ignore"
            ignore_file.write_text("README.md\n", encoding="utf-8")
            for name in ["README.md", "CHANGELOG.md"]:
                (root / name).write_text("A wrapped\nsentence.\n", encoding="utf-8")

            first, _ = SOFT_WRAP.collect_files([str(root)], "auto", [])
            ignore_file.write_text("CHANGELOG.md\n", encoding="utf-8")
            second, _ = SOFT_WRAP.collect_files([str(root)], "auto", [])

            self.assertEqual([root / "CHANGELOG.md"], [path for path, _mode in first])
            self.assertEqual([root / "README.md"], [path for path, _mode in second])

    def test_check_file_leaves_generated_files_alone(self):
        headers = [
            "# This file is auto-generated from the current state of the database. Instead\n"
            "# of editing this file, please use the migrations feature of Active Record to\n"
            "# incrementally modify your database.\n",
            "#!/usr/bin/env ruby\n# frozen_string_literal: true\n\n#\n"
            "# This file was generated by Bundler.\n#\n# The application 'rake' is installed as part of\n"
            "# a gem, and this file is here to facilitate running it.\n#\n",
            "# @Generated by the schema compiler from\n# the shared definitions.\n",
        ]
        with tempfile.TemporaryDirectory() as temporary_directory:
            for number, header in enumerate(headers):
                path = Path(temporary_directory) / f"generated{number}.rb"
                path.write_text(header, encoding="utf-8")

                findings, fixed, error = SOFT_WRAP.check_file(path, "comments", True, False)

                self.assertEqual((0, 0, None), (findings, fixed, error))
                self.assertEqual(header, path.read_text(encoding="utf-8"))


    def test_check_file_still_checks_a_file_that_only_warns_against_editing(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "README.md"
            path.write_text(
                "Do not edit the examples below by hand.\n\nA sentence split across\ntwo lines.\n",
                encoding="utf-8",
            )

            findings, fixed, error = SOFT_WRAP.check_file(path, "prose", False, False)

            self.assertEqual((1, 0, None), (findings, fixed, error))


class CommentEvidenceTest(unittest.TestCase):
    """What shows that a line in a comment carries on the one above it, or stands alone."""

    LONG = "The weekly updates come as one request for each of the lists below. They wait three days after a release, so that a bad one is found and pulled first."

    def fix(self, *lines, suffix=".rb", marker="#"):
        source = "".join(f"{marker} {line}".rstrip() + "\n" for line in lines)
        families = SOFT_WRAP.comment_families_for(Path("a" + suffix))
        fixed = SOFT_WRAP.apply_safe_fixes(source, "comments", families)[0]
        self.assertEqual(fixed, SOFT_WRAP.apply_safe_fixes(fixed, "comments", families)[0])
        return [line[len(marker) + 1 :] for line in fixed.splitlines()]

    def assert_joined(self, *lines, **options):
        self.assertEqual([" ".join(line.strip() for line in lines)], self.fix(*lines, **options))

    def assert_kept(self, *lines, **options):
        self.assertEqual(list(lines), self.fix(*lines, **options))

    def test_keeps_a_setting_that_is_commented_out_apart_from_the_sentence_above_it(self):
        self.assert_kept("Apply autocorrection to files made by `bin/rails generate`.", "config.generators.apply_rubocop_autocorrect_after_generate!")

    def test_keeps_paragraphs_that_are_each_on_one_long_line_apart(self):
        self.assert_kept(self.LONG, "Major versions are skipped on purpose.")

    def test_joins_long_lines_that_hold_one_sentence_each(self):
        sentence = "The weekly updates come as one request for each of the lists below, after a release has been out for three whole days or more."
        self.assert_joined(sentence, "Major versions are skipped on purpose.")

    def test_joins_a_long_line_that_stops_inside_a_sentence(self):
        self.assert_joined(self.LONG + " One that is missing (Release#missing?)", "is asked for again on the next night.")

    def test_keeps_a_web_address_apart_from_a_label(self):
        self.assert_kept("Template for the body of the changelog", "https://example.com/docs/introduction")

    def test_joins_a_web_address_that_finishes_the_sentence(self):
        self.assert_joined("The list of all the permissions can be found at", "https://example.com/docs/permissions")

    def test_keeps_the_rows_of_a_list_separated_by_dots_apart(self):
        self.assert_kept("create(canvas, options) · clear() · marker({ lat, lng, html, popup, behind })", "line(points, style, popup) · fit(points, zoom) · view(point, zoom)")

    def test_joins_a_line_that_stops_inside_a_bracket(self):
        self.assert_joined("An account registered with an address of another kind (no", "Workspace domain): it was verified once.")

    def test_joins_a_name_that_closes_the_bracket(self):
        self.assert_joined("The next step should now exist and be pending (created on demand", "by Pipeline::Advancer)")

    def test_joins_a_line_that_stops_inside_a_phrase(self):
        self.assert_joined("Each exposed model lists its columns, and", "HIDDEN says why any column is left out.")

    def test_joins_a_name_to_a_line_that_was_nearly_full(self):
        self.assert_joined(
            "The number of threads sets how much traffic one process can handle at a time,",
            "and that improves with each one that is added, but due to CRuby's",
            "Global VM Lock it has diminishing returns.",
        )

    def test_keeps_a_new_sentence_apart_from_a_nearly_full_line_with_no_full_stop(self):
        self.assertEqual(2, len(self.fix(
            "Sanitize a string so that it can safely appear in a comment of a database query,",
            "whatever it holds, and return the string that is safe to put there",
            "For compatibility, this also removes the outer marks.",
        )))

    def test_joins_a_name_to_a_full_line_that_is_a_little_wider_than_usual(self):
        self.assert_joined(
            "The second parser has two inputs, one that is read from the start and one that is read for all of its lines. In version 10,",
            "Ruby reads the first of them at the start of the run, and then both of them stay open for as long as the run takes.",
        )

    def test_keeps_a_label_or_a_repeated_first_word_apart_from_a_nearly_full_line(self):
        first = "Tier 1 holds every request that is still open, and joins each one of them with"
        second = "the branches they all came from, which it finds by their numbers"
        self.assertEqual(1, len(self.fix(first, second, "ActiveRecord gives to each one of them")))
        self.assertEqual(2, len(self.fix(first, second, "Note: allow_nil keeps this safe for now")))
        row = "Tier 0 (:rest) holds the others, with icons in it and a line of text"
        self.assertEqual(row, self.fix(row, first, second)[0])

    def test_never_joins_the_mark_that_closes_a_comment(self):
        for source in (
            "/**Builds each row for a page (see the other one\n*/\nfunction f() {}\n",
            "/*This is used for the\n*/\n.a { color: red; }\n",
            "/*This long text is used for all of the pages that have some color in\n*/\n",
            "/*\n *Builds each row for a page, see the (old\n **/\nint a;\n",
            "/* Builds each row for a page (see the\n*/ int a;\n",
        ):
            with self.subTest(source):
                self.assertEqual(source, SOFT_WRAP.apply_safe_fixes(source, "comments", frozenset({"/*"}))[0])

    def test_keeps_code_apart_from_an_unfinished_sentence_above_it(self):
        above = "Uncomment this line when you want to use the"
        for code in ('gem "redis"', "rm -rf /tmp/x", "FOO=bar", "DELETE FROM orders;", "SELECT * FROM users", "$ npm install", "/// script", "name: GetUser :one"):
            with self.subTest(code):
                self.assert_kept(above, code)

    def test_judges_a_long_line_by_how_it_was_written(self):
        self.assert_joined(
            "Ordered reports whether one is less. It returns false either when it is",
            "certain that the first is not less, or if there is not enough information",
            "to tell.",
            "Complexity is linear.",
        )
        self.assert_joined(
            "Location returns the address in the header of the response with that name,",
            "if present. Relative redirects are resolved relative to",
            "[Response.Request]. [ErrNoLocation] is returned if no",
            "Location header is present.",
        )

    def test_an_arrow_inside_a_sentence_is_not_a_list_of_definitions(self):
        self.assert_joined("Closing is the job of the sheet itself: a menu or a filters sheet", "(shared/_sheet_handle, -> sheet#dismiss) just closes when it is let go.")

    def test_a_sentence_that_goes_on_with_else_is_not_code(self):
        self.assert_joined("The feature is the one that the job names for itself when it has one,", "else the one that the request named.")

    def test_joins_a_description_that_is_indented_under_its_label(self):
        self.assertEqual(
            [
                "Finds these problems on a page:",
                "  offscreen: text or controls that stick out past the viewport, or past an ancestor that clips them.",
                "  overlaps:  controls that are drawn on top of one another.",
            ],
            self.fix(
                "Finds these problems on a page:",
                "  offscreen: text or controls that stick out past the viewport, or past",
                "             an ancestor that clips them.",
                "  overlaps:  controls that are drawn on top of one another.",
            ),
        )

    def test_joins_a_bracket_under_a_list_item(self):
        self.assert_joined("- A pending request: whoever may add people to the team", "  (TeamPolicy#add?); accepting it is up to them.")


if __name__ == "__main__":
    unittest.main()
