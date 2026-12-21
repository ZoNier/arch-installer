# Arch Installer

Python/Textual installer for official Arch Linux ISO (x86_64, UEFI).

## Development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest
```

On Arch ISO, run the launcher as root. It installs the official `python` and `python-textual` packages when absent.

> **Safety:** disk operations are intentionally isolated behind an explicit final confirmation and preflight checks. Never run destructive installation against a disk containing data you need.

## Current implementation

The first implementation slice provides hardware inventory, declarative package catalog, profile defaults, plan validation, a Textual plan editor, and safe command execution primitives. Storage execution and complete target-system configuration are implemented in subsequent slices; unsupported steps fail closed rather than pretending installation succeeded.
