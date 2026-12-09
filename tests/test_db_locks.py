from unittest.mock import Mock

import pytest

from tradedangerous.db import locks


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("acquired", [False, True])
def test_station_lock_diagnostic_queries(monkeypatch, enabled, acquired):
    bind = Mock()
    bind.dialect.name = "mariadb"
    session = Mock()
    session.get_bind.return_value = bind
    session.in_transaction.side_effect = [False, True]
    statements = []
    
    def execute(statement, *args, **kwargs):
        sql = str(statement)
        statements.append(sql)
        rows = {
            "SELECT GET_LOCK(:k, :t)": (int(acquired),),
            "SELECT RELEASE_LOCK(:k)": (1,),
            "SELECT CONNECTION_ID()": (42,),
            "SELECT IS_USED_LOCK(:k)": (None,),
        }
        result = Mock()
        result.first.return_value = rows.get(sql)
        return result
    
    session.execute.side_effect = execute
    monkeypatch.setattr(locks, "Session", Mock(return_value=session))
    monkeypatch.setattr(locks, "_DIAG_ENABLED", enabled)
    diag_write = Mock()
    monkeypatch.setattr(locks, "_diag_write", diag_write)
    
    with locks.station_advisory_lock(
        bind, 123, max_retries=1, backoff_start_seconds=0
    ) as locked:
        assert locked is (session if acquired else None)
    
    diagnostic_sql = ("SELECT CONNECTION_ID()", "SELECT IS_USED_LOCK(:k)")
    diagnostic_count = sum(sql in diagnostic_sql for sql in statements)
    assert diagnostic_count == ((7 if acquired else 4) if enabled else 0)
    core_sql = [sql for sql in statements if sql not in diagnostic_sql]
    expected = [
        "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
        "SELECT GET_LOCK(:k, :t)",
    ]
    if acquired:
        expected.append("SELECT RELEASE_LOCK(:k)")
        session.commit.assert_called_once()
    else:
        session.commit.assert_not_called()
    assert core_sql == expected
    assert diag_write.called is enabled
    session.close.assert_called_once()
    bind.connect.return_value.close.assert_called_once()
