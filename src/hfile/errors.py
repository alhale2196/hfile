"""
Custom error classes.
"""


class HFileError(Exception):
    """
    Base class for errors that should be shown to the user without a traceback.
    """
    exit_code = 1


class UsageError(HFileError):
    """
    The user asked for something invalid.
    """
    exit_code = 2


class RenameConflict(HFileError):
    """
    A planned rename would clobber a file or collide with another rename.
    """
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("rename plan has conflicts:\n  " + "\n  ".join(problems))
