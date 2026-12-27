class UserError(Exception):
    """A problem worth telling the person about, in plain words. The Discord layer shows str(error) privately."""
