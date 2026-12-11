"""
hfile: Custom file and directory utilities written by Andrew Hale.
"""
from importlib.metadata import PackageNotFoundError, version


try:
    __version__ = version("hfile")

except PackageNotFoundError: # Running from a source checkout
    __version__ = "0.0.0"
