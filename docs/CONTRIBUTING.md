# Contributing to hgtd-tools

Thank you for your interest in hgtd-tools! Contributions of all kinds are welcome:
bug reports, feature requests, documentation fixes, tests, and code. You can also help
by trying the tools on more platforms and telling us what works and what breaks.

The full documentation lives at <https://hgtd-tools.docs.cern.ch/>.

## Where to contribute

hgtd-tools is developed on CERN GitLab: <https://gitlab.cern.ch/anstein/hgtd-tools>.
A read-only copy is mirrored to GitHub: <https://github.com/ATLAS-HGTD/hgtd-tools>.

| you have | issues | code changes |
|---|---|---|
| an account on gitlab.cern.ch | [GitLab issues](https://gitlab.cern.ch/anstein/hgtd-tools/-/issues) | merge requests on GitLab |
| no CERN account | [GitHub issues](https://github.com/ATLAS-HGTD/hgtd-tools/issues) | [pull requests on GitHub](https://github.com/ATLAS-HGTD/hgtd-tools/pulls) |

**About the GitHub mirror:** GitLab is the only place where anything gets merged.
GitLab overwrites the GitHub copy on every push, so a pull request is never merged on
GitHub itself. Instead, the maintainer copies your pull request to a merge request on
GitLab, where CI runs, and merges it there without squashing. Your commits reach `master`
unchanged and with your name, and once the mirror has updated GitHub, your pull request
shows as merged. The review discussion stays on the GitHub pull request, and issues
opened on GitHub are answered there. The exact steps are described in
[Pull requests from the GitHub mirror](./development/github_pull_requests.md).

Questions are also welcome on
[Mattermost](https://mattermost.web.cern.ch/atlas-hgtd/channels/hgtd-tools-support)
(CERN account needed), or directly to the maintainer, Annika Stein (annika.stein@cern.ch).

## Reporting problems

When reporting a bug, please include:

- the hgtd-tools version (`pip show hgtd-tools`), Python version and operating system,
- whether you used the GUI (`hgtd-tools`), the CLI or one of the scripts
  (e.g. `hybridmatch`, `clever-ship`),
- the steps to reproduce the problem and the full error message or traceback.

If you can, try to reproduce it in [offline mode](./getting_started/offline_mode.md)
(`HGTD_TOOLS_OFFLINE=1`, or `hgtd-tools offline run <script> ...`): a problem that
shows up on the demo data is one that everybody can reproduce.

**Never paste ProdDB credentials, access tokens, 2FA codes or the contents of your
`config_api` file** into an issue, a merge or pull request, or a log.

## Setting up a development environment

hgtd-tools requires Python 3.12 or newer. If you want to contribute back to the project,
replace the following URLs with your fork instead (or, if you have developer access, keep
them as is).

```bash
# from GitLab, or from the GitHub mirror without a CERN account:
git clone https://gitlab.cern.ch/anstein/hgtd-tools.git
# git clone https://github.com/ATLAS-HGTD/hgtd-tools.git
cd hgtd-tools
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -e ".[dev,gui]"      # add ,docs to build the documentation
pre-commit install
```

Conda users can instead create the environment from `env-312.yml`
(or `env-312-withTk-linux.yml` on Linux if you need Tk for the GUI).

Optional extras: `gui` (CustomTkinter GUI), `docs` (Zensical documentation build),
`ai` (serial-number scanning helpers), `dev-extra` (packaging with `build`/`twine`).

You do not need ProdDB access to develop: the tests run against stand-ins for the
ProdDB, and the offline mode lets you run the GUI and every script on demo data.

## Running the tests

```bash
pytest
```

The tests need **no ProdDB access, no credentials and no network**; any test that tries
to reach the network fails. The GUI tests need a display; on a headless Linux machine
run the suite inside a virtual display:

```bash
xvfb-run -a pytest
```

Set `HGTD_REQUIRE_GUI_TESTS=1` to make a missing GUI stack fail the tests instead of
skipping them (this is what CI does). See
[Automated tests](./development/testing.md) for what is
tested, how the fake ProdDB works, and how to write new tests.

On GitLab, CI runs the tests for every merge request. Pull requests on GitHub are not
tested automatically, so please run `pre-commit run --all-files` and `pytest` locally
before opening one.

## Code style

Formatting and linting are enforced with [pre-commit](https://pre-commit.com/):
[Ruff](https://docs.astral.sh/ruff/) (lint rules `E,F,I`, line length 100, plus
`ruff format`), `pyproject-fmt`, and general hygiene hooks (YAML check, trailing
whitespace, private-key detection, …). Run them locally before pushing:

```bash
pre-commit run --all-files
```

If the `pre-commit` CI job fails on your merge request, it attaches a
`pre-commit.patch` artifact with the suggested fixes, which you can apply with
`git apply pre-commit.patch`.

## Submitting changes

1. Fork the repository (on GitLab, or on GitHub without a CERN account), or create a
   branch if you have developer access.
2. Make your change in a focused branch. Keep merge requests small and about one thing.
3. Add or update tests for new behaviour, and update the documentation in `docs/`
   when user-facing behaviour changes.
4. Make sure `pre-commit run --all-files` and `pytest` pass locally.
5. Open a merge request against `master` on GitLab (or a pull request on GitHub),
   describing what changed and why, and link the related issue if there is one.

### Commit messages

We use [Conventional Commits](https://www.conventionalcommits.org/)-style prefixes,
for example:

- `feat: add bulk module assembly upload`
- `fix: correct slot table for …`
- `docs: update installation instructions`
- `test: …`, `chore: …`, `refactor: …`

Add `[skip report]` to a commit message to skip the expensive API test and report jobs,
for example for documentation-only changes.

## Documentation

The documentation is built with [Zensical](https://zensical.org/) from the `docs/`
folder:

```bash
pip install -e ".[docs]"
zensical serve      # live preview
zensical build --clean
```

It is deployed to <https://hgtd-tools.docs.cern.ch/> automatically from `master`.

## Releases

Releases are made by the maintainer by tagging `vX.Y.Z` on `master`. Each tagged release
is archived on Zenodo automatically
([10.5281/zenodo.20774012](https://doi.org/10.5281/zenodo.20774012)).

## Code of conduct

Please be respectful and constructive in all interactions around this project. Everyone
taking part is expected to follow the
[Code of Conduct](https://gitlab.cern.ch/anstein/hgtd-tools/-/blob/master/CODE_OF_CONDUCT.md),
which also says how to report a problem.

## License

By contributing, you agree that your contributions will be licensed under the
[Apache License 2.0](https://gitlab.cern.ch/anstein/hgtd-tools/-/blob/master/LICENSE),
the same license as the project.
