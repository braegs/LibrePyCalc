# Contributing to LibrePyCalc

Thanks for helping. Small, tested changes are the easiest to review.

## How to contribute

1. **Fork** the repo and clone your fork.
2. **Branch** from `main`: `git checkout -b fix-short-name`.
3. Make one focused change. Read [AGENTS.md](AGENTS.md) for the layout and rules (they apply to people too).
4. **Run the tests**: `python3 scripts/run_tests.py`. All must pass. Add a test for new behavior.
5. Open a **pull request** and fill in the template.

Bigger ideas: open an issue or a [Discussion](https://github.com/braegs/LibrePyCalc/discussions) first. To connect your own agent or local AI, use the **Agent integration proposal** issue form.

## Contributions made with AI agents (Grok, Grok Build, or local models)

Agent-made pull requests are welcome. The rules:

- **A human is accountable.** You open the PR, you have read every line, and you answer review questions.
- **Disclose the agent and model** in the PR template (for example "Grok Build", "grok-4.7", "Qwen 0.5B via llama.cpp").
- **Run the tests yourself** and paste the result.
- **Keep changes small.** One purpose per PR. No mass reformatting.
- **Never send secrets.** No API keys, tokens, `.env` files, or personal data in code, tests, logs, or the PR text.
- **Execution paths get extra review.** Anything touching `=PY()`, the worker, `src/librepycalc/agent/`, or how code or cells are run or written must follow the sandbox rules in [SECURITY.md](SECURITY.md) and will be reviewed more slowly.

## Licensing

By contributing you agree your work is released under the [MIT License](LICENSE). Don't copy code from GPL projects (py4lo, WriterAgent) into this tree.

## Conduct

Everyone follows the [Code of Conduct](CODE_OF_CONDUCT.md).
