# Offline mode

`hgtd-tools` can run without the real ProdDB. In **offline mode**, every
request that would go to the ProdDB REST API is answered by a fake ProdDB on
your own computer instead: a JSON file filled with demo data. Use it
to try the tools, train new people, prepare a workflow, or develop without
touching production data and without a CERN login.

Everything works as usual: the GUI, every script, reading and writing. Only the
data is different, and **nothing is ever sent to the real ProdDB**.

## Switching it on

| how | for |
|---|---|
| `HGTD_TOOLS_OFFLINE=1` (environment variable) | every script and the GUI |
| `hgtd-tools --offline` | the GUI |
| `hgtd-tools offline run <script> [args...]` | any script, without setting a variable (handy on Windows) |

```
# Linux / macOS
HGTD_TOOLS_OFFLINE=1 hybridmatch --location mainz
export HGTD_TOOLS_OFFLINE=1      # for the whole terminal session

# Windows (Standard Anaconda Prompt (cmd.exe))
set HGTD_TOOLS_OFFLINE=1

# Windows (Anaconda PowerShell Prompt)
$env:HGTD_TOOLS_OFFLINE = "1"

# any platform
hgtd-tools --offline
hgtd-tools offline run clever-ship --sn 20WMOMP1000001 --kind Module -u me \
    --from mainz --to cern --company dhl
```

Every offline run says so on its first request:

```
[OFFLINE] hgtd-tools is using the fake ProdDB in ~/.hgtd_tools/local_info/offline_proddb.json; nothing is read from or written to the real ProdDB.
```

The GUI shows `[OFFLINE: fake ProdDB, any password works]` in its window titles.

## No login needed

Offline, the login accepts any password and the 2FA code can stay empty. The
scripts skip the password prompt. The user name you give (`-u` or in the GUI)
is still recorded as `record_insertion_user` on everything you write, just as
online.

## The fake ProdDB

The fake ProdDB is the file `offline_proddb.json` in your local folder
(`~/.hgtd_tools/local_info`, the same folder that holds your access token).
Point `HGTD_TOOLS_OFFLINE_DB` at another file to keep several of them, e.g.
one per training session.

It is created from the **demo dataset** on first use. **Every write is saved**,
so the next run, the next script, or the GUI sees what the previous one did.
For example, a shipment created with `clever-ship` can then be received with
`receive-shipment`, which moves its parts.

| command | what it does |
|---|---|
| `hgtd-tools offline status` | where the file is and how many parts, relations and shipments it holds |
| `hgtd-tools offline reset` | throw all changes away and start again from the demo dataset |

All three `offline` subcommands accept `--db PATH` to work on another file.

### What the demo dataset contains

The demo data is invented but realistic: serial numbers follow the SN
specification, and the slots are the real ones from the bundled slot table.

* **every module assembly site** (IFAE, IHEP, IJCLab, Mainz, MAScIR):
  ten Hybrids waiting for pairing, each with its Sensor, Wafer and VBD, free
  Module Flexes, three assembled Modules (Module Flex, HV and LV Hybrid,
  ASICs, IV curves) and one incomplete Module
* **Mainz** additionally has the Hybrids that `hybridmatch` has to report
  instead of pairing: no Sensor, no Wafer, no VBD at all, a VBD below 150 V,
  a Sensor of unknown design, and VBDs that are only available as raw IV
  curves
* **CERN**: the Detector, a BO05 Detector Unit placed at `V2L2Q1` and loaded
  with twelve Modules wired to their Slots, the PEB of that quadrant, free
  Flex Tails of the matching lengths, and free DUs and PEBs to place
* **Flex Tails** fresh from production at Mainz and MAScIR, ready for
  `upload-FlexTail-measurement`
* **shipments**: one in transit from IHEP to Mainz (`DEMO-DHL-0001`, try
  `receive-shipment --tracking-number DEMO-DHL-0001`), one created from Mainz
  to CERN, one already received

## Tutorial notebook

The notebook [`notebooks/02_offline_tutorial.ipynb`](https://gitlab.cern.ch/anstein/hgtd-tools/-/blob/master/notebooks/02_offline_tutorial.ipynb){target="_blank"}
walks through the main tools on the demo data, step by step: exploring the parts,
the parts tree of a Detector Unit, counting and relation checks, pairing Hybrids with
`hybridmatch`, IV curves, assembling a Module, shipping and receiving it, and
connecting a Flex Tail to its slot. It uses its own fake ProdDB file, so it does not
touch the one you use otherwise.

## Good to know

!!! note "Dry runs stay dry"

    `--dry-run` / `--dryrun` behave exactly as online: the payload is printed
    and nothing is written, not even to the fake ProdDB.

!!! note "The fake ProdDB checks like the server does"

    Writes that the real ProdDB would refuse are refused offline too, with the
    same kind of error: a relation to a part that does not exist, a part whose
    serial number already exists, a shipment without locations or company. An
    endpoint the offline mode does not know answers `404` rather than
    inventing data.

!!! warning "Offline results are not production results"

    Reports, plots and pairings made offline describe the demo data. Never take
    them for the state of the detector.

*Last updated: {{ last_updated }}*
