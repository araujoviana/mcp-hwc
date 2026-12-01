from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory
from mcp_hwc.utils.local_artifacts import parse_psql_rows

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def postgres_execute_sql(
    host: str,
    username: str,
    password: str,
    sql: str,
    port: int = 5432,
    database: str = "postgres",
    sslmode: str = "require",
    connect_timeout: int = 15,
    execution_backend: str = "auto",
    container_image: str | None = None,
) -> dict[str, object]:
    """Execute a SQL statement against a PostgreSQL server using psql."""

    def execute_sql() -> dict[str, object]:
        if not host.strip():
            raise ValueError("host cannot be empty")
        if not username.strip():
            raise ValueError("username cannot be empty")
        if not sql.strip():
            raise ValueError("sql cannot be empty")
        if port <= 0:
            raise ValueError("port must be greater than zero")
        if connect_timeout <= 0:
            raise ValueError("connect_timeout must be greater than zero")

        env = {
            "PGPASSWORD": password,
            "PGSSLMODE": sslmode,
            "PGCONNECT_TIMEOUT": str(connect_timeout),
        }
        args = [
            "--host",
            host,
            "--port",
            str(port),
            "--username",
            username,
            "--dbname",
            database,
            "--no-password",
            "--no-psqlrc",
            "--set",
            "ON_ERROR_STOP=1",
            "--tuples-only",
            "--no-align",
            "--field-separator",
            "\t",
            "--command",
            sql,
        ]

        result = service_factory.execute_cli_tool(
            "psql",
            args,
            execution_backend=execution_backend,
            container_image=container_image,
            env=env,
            network="host" if host in {"localhost", "127.0.0.1"} else None,
        )
        rows = parse_psql_rows(result.get("stdout", ""))
        return {
            "backend": result.get("backend"),
            "exit_status": result.get("exit_status"),
            "host": host,
            "port": port,
            "database": database,
            "username": username,
            "sslmode": sslmode,
            "rows": rows,
            "row_count": len(rows),
        }

    return service_factory._run_tool_call(execute_sql)


def register_database_tools(mcp: FastMCP) -> None:
    mcp.tool()(postgres_execute_sql)
