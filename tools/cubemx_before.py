#!/usr/bin/env python
import sys

sys.dont_write_bytecode = True

from cubemx import prepare, run


if __name__ == "__main__":
    run(prepare)
