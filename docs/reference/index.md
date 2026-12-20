# API reference

Most users run hgtd-tools through its [scripts](../use_cases/count.md) and the
[GUI](../use_cases/gui_relations.md). The modules below are the library behind them; you can
import them to script your own ProdDB queries:

```python
from hgtd_tools import offline, util

offline.enable()  # try it without ProdDB access, on the fake database
hybrids, _ = util.get_relevant_parts("Hybrid")
print(len(hybrids), "hybrids")
```

| Module | What it does |
| --- | --- |
| [`hgtd_tools.api`](api.md) | Requests to the ProdDB API, login |
| [`hgtd_tools.util`](util.md) | Parts, relations, IV curves and other test results |
| [`hgtd_tools.offline`](offline.md) | The fake database for offline mode |
| [`hgtd_tools.parts_query`](parts_query.md) | Counting and validating parts |
| [`hgtd_tools.relation_validation`](relation_validation.md) | Assembly rules for relations |
| [`hgtd_tools.plotter`](plotter.md) | Plots |
| [`hgtd_tools.app.gui_logic`](gui_logic.md) | Logic behind the GUI |

The pages are generated from the docstrings in the code.
