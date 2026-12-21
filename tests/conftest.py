import os
import tempfile

# Keep tests away from the running demo's key and database.
os.environ["MUDRIKA_VAR"] = tempfile.mkdtemp()
