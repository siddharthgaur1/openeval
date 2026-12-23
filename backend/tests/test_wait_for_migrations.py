from wait_for_migrations import schema_ready

KNOWN = {"0001", "0002"}


def test_waits_for_missing_or_older_schema():
    assert not schema_ready(None, "0002", KNOWN)
    assert not schema_ready("0001", "0002", KNOWN)


def test_ready_at_head_and_when_database_is_ahead_of_a_rolled_back_image():
    assert schema_ready("0002", "0002", KNOWN)
    assert schema_ready("0003", "0002", KNOWN)
