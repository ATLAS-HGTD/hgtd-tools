# HGTD-AI-tools for image recognition (flex tail serial numbers) -- EXPERIMENTAL

## Local setup

1. Get [ollama](https://ollama.com/download). Install it for your system. I did (from inside macOS Terminal: `curl -fsSL https://ollama.com/install.sh | sh`).
2. Pull a model for local usage. I picked: `ollama pull qwen2.5vl:7b` which should work also on lower-VRAM systems.
3. Install `hgtd-tools` with optional ai dependencies: `pip install -e ".[ai]" --upgrade` (or, if you are full-scale developing the framework, all optional dependencies: `pip install -e ".[ai,dev,dev-extra,docs,gui]" --upgrade`).

## Run over your pictures

!!! info "Inputs"

    The script needs some input directory holding the pictures. Place the pictures belonging to a certain category into subdirectories, where each subdirectory is named after the 11-digit SN prefix identifying the cables by manufacturer, production, batch, readout, category. This is to make the prompt to the AI tool more meaningful, so the computer vision model already knows what to look for.

`cd` into the directory holding the `pictures` directory (just one level above `pictures`). Execute the scanning script via its endpoint.

```bash
scan-ft-sn -i pictures
```

Optionally, use the reviewing script for any flagged serial numbers (the AI basically suggests a human double-check).

```
review-ft-sn
```

As always, calling the endpoint with `-h` gives you the possible command line options.
