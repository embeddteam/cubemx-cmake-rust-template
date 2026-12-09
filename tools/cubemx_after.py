#!/usr/bin/env python
import sys

sys.dont_write_bytecode = True

from cubemx import export, run


if __name__ == "__main__":
    run(export)
