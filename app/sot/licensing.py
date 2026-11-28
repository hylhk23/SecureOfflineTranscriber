"""Licence files for Secure Offline Transcriber (2.4.1).

The program is free for personal use; use at work needs a commercial licence, which is a
signed licence file (.key) in the program folder (the folder with run.bat). licence.py and
ed25519.py are byte-identical copies of Voice Recorder Pro's and the Licence Generator's
modules, so all three read a licence file the same way; this module only points them at
this program's name and folder. Nothing here uses the network, and nothing stops working
without a licence.
"""
import sys

from . import APP_NAME, licence, paths

PRODUCT = APP_NAME          # the "product" field a licence for this program must carry
UNREGISTERED = licence.UNREGISTERED


def folder():
    """Where licence files are looked for: the portable program folder."""
    return paths.ROOT


def launcher():
    """The file that marks the program folder for the user."""
    return "run.command" if sys.platform == "darwin" else "run.bat"


def status(where=None):
    """The licence state of this copy (licence.LicenceStatus); never raises."""
    try:
        return licence.check_folder(where or folder(), product=PRODUCT)
    except Exception as exc:  # a broken folder must never stop the program
        st = licence.LicenceStatus(folder=str(where or folder()))
        st.problems.append(f"the program folder could not be checked ({exc.__class__.__name__})")
        return st


def log_status(log, st=None):
    """Licence state in the log: the number only, never the name, e-mail address or file name."""
    st = st or status()
    if st.registered:
        log.info("licence: registered, %s %s", st.licence.type, st.licence.id)
    else:
        log.info("licence: unregistered (free for personal use)")
    for problem in st.problems:
        log.warning("licence file not accepted: %s", problem.split(":", 1)[-1].strip())
    return st
