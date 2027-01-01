"""Trusted task registry. No user-controlled imports or expressions."""


def add(payload):
    a, b = payload.get("a"), payload.get("b")
    if type(a) is not int or type(b) is not int:
        raise ValueError("Expected two integers")
    return a + b


HANDLERS = {"echo": lambda payload: payload, "add": add}


def execute(name, payload):
    handler = HANDLERS.get(name)
    if handler is None:
        return None, "Unknown task"
    try:
        return handler(payload), None
    except Exception as exc:
        # Avoid persisting arbitrary exception messages containing secrets.
        return None, type(exc).__name__
