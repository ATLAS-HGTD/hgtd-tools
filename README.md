<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/ATLAS-HGTD/hgtd-tools/v2.0.0/windowIcon.png">
    <img src="https://raw.githubusercontent.com/ATLAS-HGTD/hgtd-tools/v2.0.0/windowIcon.png" width=240>
  </picture>
</div>

<div align="center">

[![Pipeline](https://gitlab.cern.ch/anstein/hgtd-tools/badges/master/pipeline.svg)](https://gitlab.cern.ch/anstein/hgtd-tools/-/commits/master) [![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit) [![Static Badge](https://img.shields.io/badge/view-nightly--reports-blue)](https://hgtd-tools-internal.web.cern.ch/) [![Static Badge](https://img.shields.io/badge/read-hgtd--tools_documentation-blue)](https://hgtd-tools.docs.cern.ch/) [![Static Badge](https://img.shields.io/badge/read-ProdDB_documentation-blue)](https://hgtd-database.docs.cern.ch/) [![Zenodo DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.20774012.svg "Zenodo DOI")](https://doi.org/10.5281/zenodo.20774012) <br>

[![Release](https://gitlab.cern.ch/anstein/hgtd-tools/-/badges/release.svg)](https://gitlab.cern.ch/anstein/hgtd-tools/-/releases)
[![PyPI version](https://img.shields.io/pypi/v/hgtd-tools)](https://pypi.org/project/hgtd-tools/)
[![Python versions](https://img.shields.io/pypi/pyversions/hgtd-tools)](https://pypi.org/project/hgtd-tools/)


![Static Badge](https://img.shields.io/badge/Tested_on-Linux_|_MacOS_|_Windows-green)
</div>

⭐️ You can help with testing and improving the tools for more platforms! ⭐️

---

HGTD Tools helps the ATLAS High-Granularity Timing Detector (HGTD) collaboration build its
detector: from the command line or a GUI, the production sites and the assembly team at CERN
register parts and their connections in the HGTD Production Database (ProdDB), match hybrids
for module assembly, ship parts between sites, plot test results such as IV curves, and check
that every recorded connection follows the assembly rules. Doing this part by part in the
ProdDB web interface does not scale to the thousands of parts of the detector; HGTD Tools
automates it through the ProdDB REST API and keeps the numbers reported to the
collaboration consistent.

## Installation

```bash
pip install hgtd-tools           # scripts and library (Python >= 3.12)
pip install "hgtd-tools[gui]"    # also the graphical interface
```

No ProdDB account? Every script and the GUI also run on a fake database that comes with the
package:

```bash
hgtd-tools --offline             # the GUI on the fake database
hgtd-tools offline status        # what the fake database holds
```

Please consult the documentation on [https://hgtd-tools.docs.cern.ch/](https://hgtd-tools.docs.cern.ch/) to learn more about hgtd-tools, including the [API reference](https://hgtd-tools.docs.cern.ch/reference/).

---

Issues and merge requests are welcome on [CERN GitLab](https://gitlab.cern.ch/anstein/hgtd-tools). **No CERN account?** Use the GitHub mirror [ATLAS-HGTD/hgtd-tools](https://github.com/ATLAS-HGTD/hgtd-tools) to open [issues](https://github.com/ATLAS-HGTD/hgtd-tools/issues) and [pull requests](https://github.com/ATLAS-HGTD/hgtd-tools/pulls); the maintainer takes pull requests over to GitLab. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up, test and submit changes.

---

HGTD Tools is now on Zenodo, with a persistent [Zenodo DOI identifier](https://doi.org/10.5281/zenodo.20774012) which updates with each new version.

```
@software{hgtd_tools,
  author       = {Stein, Annika},
  title        = {HGTD Tools},
  publisher    = {Zenodo},
  doi          = {10.5281/zenodo.20774012},
  url          = {https://doi.org/10.5281/zenodo.20774012},
}
```
