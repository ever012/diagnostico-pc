#!/usr/bin/env python3
"""Punto de entrada: python3 iniciar.py  (o usa INICIAR.bat / iniciar.sh / iniciar.command)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.version_info < (3, 8):
    print("Se necesita Python 3.8 o más nuevo (tienes %s)." % sys.version.split()[0])
    sys.exit(1)

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    from diagnostico.servidor import main
    sys.exit(main())
