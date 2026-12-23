import sys
import os

# Import the powerup_chess package.
sys.path.insert(0, os.path.abspath(".."))
import powerup_chess as chess

# Do not resolve these.
autodoc_type_aliases = {
    "Square": "powerup_chess.Square",
    "Color": "powerup_chess.Color",
    "PieceType": "powerup_chess.PieceType",
    "Bitboard": "powerup_chess.Bitboard",
    "IntoSquareSet": "powerup_chess.IntoSquareSet",
}

# Autodoc.
extensions = ["sphinx.ext.autodoc", "sphinx.ext.viewcode", "sphinx.ext.intersphinx", "sphinxcontrib.jquery"]
autodoc_member_order = "bysource"
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

# The suffix of source filenames.
source_suffix = ".rst"

# The master toctree document.
master_doc = "index"

# General information about the project.
project = "python-chess"
copyright = "2014–2024, Niklas Fiekas"

# The version.
version = chess.__version__
release = chess.__version__

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
exclude_patterns = ["_build"]

# The name of the Pygments (syntax highlighting) style to use.
pygments_style = "sphinx"

# The theme to use for HTML and HTML Help pages. See the documentation for
# a list of built-in themes.
html_theme = "sphinx_rtd_theme"
