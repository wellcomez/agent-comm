"""Expose Agent Comm to a project without requiring IAM."""
import os
import sys
from install import main

if __name__ == "__main__":
    sys.exit(main(["--target", os.getcwd(), *sys.argv[1:]]))
