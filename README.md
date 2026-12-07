# HJ private Monte Carlo production

- `Run2/`: 2018 UL, M125, 13 TeV, private HJ MiNNLO gridpack, NanoAODv9.
- `Run3/2022/`: existing 2022 M120/M125/M130 production, 13.6 TeV, NanoAODv12.
- `Run3/2022-CentGrid/`: retained 2022 central-gridpack workflow.
- `tools/` and `plots/`: analysis helpers and plot output.

The 2022 production directory has moved from `2022/` to `Run3/2022/`.
Its scripts still use the same 2022 EOS destinations and filenames. Submit
from inside the appropriate production directory; input paths are relative
to that directory. See each directory's README for setup and submission.

Configuration checks from the repository root:

```bash
python3 Run2/tests/check_private_gridpack.py
python3 Run3/2022/tests/check_private_gridpack.py --check-gridpacks
```

The Run2 gridpack is supplied separately. Copy it into `Run2/` with the exact
name documented there, then use `--check-gridpacks` for its payload check.
