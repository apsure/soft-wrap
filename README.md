# Soft Wrap

Soft Wrap is a skill that stops coding agents from breaking lines in the middle of a sentence. The editor wraps long lines by itself, so text never needs a line break to fit a width.

- **In Markdown and code comments,** each paragraph is one line, with a blank line between paragraphs and at most 1,000 characters in each. That keeps a diff easy to read, and it is how GitHub shows comments best, because a comment there keeps every line break.
- **In plain text files,** a line never breaks inside a sentence. A new sentence may start a new line, because these files are often lists of values.

The repository uses the standard skill layout:

```text
skills/
└── soft-wrap/
    ├── SKILL.md
    ├── agents/openai.yaml
    └── scripts/soft_wrap.py
```

## Install it

Copy or link `skills/soft-wrap` into your agent's skills folder, such as `~/.claude/skills/soft-wrap` or `~/.agents/skills/soft-wrap`.

## Run the checker

It needs Python 3 and nothing else:

```sh
python3 skills/soft-wrap/scripts/soft_wrap.py --changed --fix
python3 skills/soft-wrap/scripts/soft_wrap.py README.md src/
```

The first line fixes only the paragraphs your Git branch changed. The second checks everything in the files and folders you name, and `--fix` works there too. `--fix .` cleans up a whole project. It exits with 1 when something is left to fix, and with 2 when something could not be checked.

It leaves code, tables, front matter and generated files alone, and it only joins lines when that is clearly right. [SKILL.md](skills/soft-wrap/SKILL.md) explains what each finding means, the other options, and how to leave a line or a file out.

## Test it

```sh
python3 -m unittest discover -s tests
```
