---
name: soft-wrap
description: Stop hard line breaks in the middle of prose, so text reads well in an editor and in a diff. A paragraph goes on one line, in Markdown and in code comments. Use whenever you write, rewrite, format, review or fix prose in any project, including Markdown, plain text, documentation, code comments, changelogs, commit or pull request text, and replies to the user, or when asked for soft wrapping or for removal of line breaks inside sentences.
---

# Soft Wrap

Never break a line to fit a width. The editor or the page wraps the text by itself.

## Apply the rule

1. Read the project's own instructions first. Where they say something different about line breaks, they win.
2. Put each whole paragraph on one line, however long that line is. This goes for Markdown, code comments, pull request text, comments on GitHub and replies to the user. A list item or a quoted paragraph is one line too.
3. Put a blank line between two paragraphs, or an empty comment line (`#`) in a comment. With only a line break between them, a page shows them as one paragraph, and a diff no longer lines up the old text with the new.
4. Keep a paragraph under 1,000 characters, and most of them far shorter. A change to one word marks the whole line as changed, so a long paragraph is hard to review. Split it, or turn it into a list.
5. In a plain text file (`.txt`), never break a line inside a sentence. A new sentence may start a new line, because these files are often lists of values.
6. Keep the line breaks in code, tables, diagrams, generated files and anywhere else they mean something.

## Fix only what you touched

A file may hold a lot of old text that was wrapped by hand. Leave the paragraphs you did not change as they are. Reformatting them would bury the real change in the diff. Reformat a whole file only when asked to.

## Check your changes

Run this in the project's Git repository before you finish. It joins the broken lines in the paragraphs your branch changed, committed or not, and leaves the rest of each file alone:

```sh
python3 <skill-dir>/scripts/soft_wrap.py --changed --fix
```

Then look at the diff, and deal with what it still reports:

- **`SW001`** is a break inside a paragraph. `--fix` joins these.
- **`SW002`** is a possible break inside a paragraph, in a comment or plain text. It only shows with `--strict`.
- **`SW003`** is a break inside a Markdown paragraph that may have been meant, such as a list of labels or a command under a colon. Join the lines, put a blank line between them, or make them a list.
- **`SW004`** is a paragraph over 1,000 characters. Split it.

`--changed` compares with the repository's main branch. Use `--base REF` when your branch started from another one. Exit status `1` means something is left to fix, and `2` means something could not be checked.

The checker does not catch everything, so read your text over as well.

## Other ways to run it

Name files or folders to check all of their text, without `--changed`:

```sh
python3 <skill-dir>/scripts/soft_wrap.py path/to/file another/path
python3 <skill-dir>/scripts/soft_wrap.py --fix path/to/file another/path
```

- **`--strict`** also reports a line in a comment or a plain text file that may carry on the line above it, but could be meant to stand alone. `--fix --strict` joins those too, so check them first.
- **`--mode markdown`, `--mode prose` or `--mode comments`** is for a file type it does not know. A script with no extension is recognized by its first line.
- **`--exclude GLOB`** skips matching files.
- **`--no-default-excludes`** also checks generated files, and any vendored file or license text you name. All of these are skipped otherwise.

## Clean up a whole project

When asked to bring a whole project in line, do it in a pull request of its own, with nothing else in it. Run `--fix .` from the project's folder, run the project's tests, and then deal with every `SW003` and `SW004` by hand. A scan of a folder leaves out `.txt` files and test fixtures, because those are usually data. Name a `.txt` file to check it, and add `--no-default-excludes` to check fixtures.

## Leave something alone

Put a `soft-wrap: ignore-next-line` comment above a line that has to stay as it is.

A project can list files to skip in a `.soft-wrap-ignore` file beside its `.git`, one pattern to a line. `CHANGELOG.md` or `generated/` skips that name at any depth, and `#` starts a comment. Use it for files that a tool writes without saying so at the top, such as a changelog from git-cliff.
