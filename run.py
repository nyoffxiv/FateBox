"""Ponto de entrada usado para gerar o .exe (PyInstaller)."""
from fga_multibox.launcher import main

if __name__ == "__main__":
    raise SystemExit(main())
