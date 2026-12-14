def fail_database(*_args, **_kwargs):
    raise AssertionError("Database operations are forbidden in this suite.")
