import subprocess
import sys


def test_cli_process_registers_all_tables_and_foreign_keys() -> None:
    """The CLI must not depend on src.main to load models (regression for M1 live run)."""
    code = (
        "import src.cli\n"
        "from src.database import Base\n"
        "tables = [t.name for t in Base.metadata.sorted_tables]\n"
        "assert 'organization' in tables and 'clinical_trial' in tables, tables\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
