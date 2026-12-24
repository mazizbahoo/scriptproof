"""Find PDFs and charts whose text was drawn wrongly."""

from .check import Options, check_pdf
from .guard import BrokenText, guard, run_script
from .model import Finding, Report, Verdict

__version__ = "0.1.0"
__all__ = ["BrokenText", "Finding", "Options", "Report", "Verdict", "check_pdf", "guard", "run_script"]
