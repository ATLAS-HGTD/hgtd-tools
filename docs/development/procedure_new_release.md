# Procedure for new release

1. commit with planned version already embedded in `pyproject.toml`, with updated date in gui sidebar (see `self.version_full_text` in [`gui.py`](https://gitlab.cern.ch/anstein/hgtd-tools/-/blob/master/src/hgtd_tools/app/gui.py?ref_type=heads){target="_blank"}), and with an entry in the `CHANGELOG.md` adding one line for the release that is about to be created today, and update said version + date in `CITATION.cff`
2. test local install, with upgrade: `pip install -e ".[ai,dev,dev-extra,docs,gui]" --upgrade`
3. push to master
4. prepare the package for pypi, for reference, this is an example for a pre-release on testpypi:
```bash
rm -drf dist
python -m build
tar -tzf dist/hgtd_tools-3.3.0.tar.gz
unzip -l dist/hgtd_tools-3.3.0-py3-none-any.whl
twine upload --repository testpypi dist/*
```
or upload to the main pypi
```bash
twine upload dist/*
```

5. test the new package via (again, using testpypi as a reference inside active env):
```bash
pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple "hgtd-tools[ai,dev,gui]==3.3.0"
```
or from the main pypi
```bash
pip install "hgtd-tools[ai,dev,gui]==3.3.0"
```

6. tag the new version (at vX.Y.Z)
7. push tag
8. if this is not a release candidate: inspect the job run on tag, and head to the zenodo link at the bottom to preview + publish the record
9. ON GITLAB: create new release X.Y.Z from tag vX.Y.Z
10. update version endpoint `hgtd-tools-version` on cernbox with content X.Y.Z [https://cernbox.cern.ch/text-editor/eos/user/a/anstein/hgtd-tools-version](https://cernbox.cern.ch/text-editor/eos/user/a/anstein/hgtd-tools-version){target="_blank"}
11. automatic MM integration (webhook) communicates the new release in the support channel, (optional:) email to hgtd-tools-users-announce e-group with the changelog / release notes (also announce what the automatic version checker via CLI will recommend as latest version)

## Ongoing and closed release cycles
v3.0.0: Package refactor

v2.0.0: Pre-Production

v1.Y.Z: First release cycle for actual users, part of the ProdDB tutorial

v0.Y.Z: early R&D of the tools

## Plan
roughly one new planned release X.Y each month, patches in between

v4.0.0: Production

*Last updated: {{ last_updated }}*
