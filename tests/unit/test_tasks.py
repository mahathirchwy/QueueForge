"""Handler tests with no database or broker."""
from queueforge.tasks import execute


def test_registry_rejects_import_paths():
    assert execute("os.system", {"command": "ignored"}) == (None, "Unknown task")


def test_add_rejects_non_integer_arguments():
    assert execute("add", {"a": True, "b": 1}) == (None, "ValueError")
