"""A fresh, empty Postgres database (with pgvector) for each test run.

In CI, set TEST_DATABASE_URL (GitHub Actions starts a pgvector container).
On your own computer without Docker: pip install pgserver, and it is used automatically.
"""
import os
import tempfile


def fresh_database():
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        import psycopg
        with psycopg.connect(url, autocommit=True) as con:
            con.execute("DROP SCHEMA public CASCADE")
            con.execute("CREATE SCHEMA public")
        return url, lambda: None
    import pgserver  # pip install pgserver
    srv = pgserver.get_server(os.path.join(tempfile.gettempdir(), "echolens-test-pg"),
                              cleanup_mode="stop")
    srv.psql("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    return srv.get_uri(), srv.cleanup
