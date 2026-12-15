import re
import subprocess
from pathlib import Path
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("AnsibleAutomation")

BASE_DIR = Path("./ansible_workspace").resolve()
PLAYBOOKS_DIR = BASE_DIR / "playbooks"
INVENTORY_FILE = BASE_DIR / "inventory.ini"
LOGS_DIR = BASE_DIR / "logs"

PLAYBOOKS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

@mcp.tool()
def list_playbooks() -> str:
    """List all available Ansible playbook files (.yml / .yaml)."""
    files = [f.name for f in PLAYBOOKS_DIR.glob("*.y*ml")]
    return "\n".join(files) if files else "No playbooks found."

@mcp.tool()
def read_playbook(filename: str) -> str:
    """Read and return the YAML content of an existing Ansible playbook."""
    target_path = (PLAYBOOKS_DIR / str(filename).strip()).resolve()
    if not str(target_path).startswith(str(PLAYBOOKS_DIR)) or not target_path.is_file():
        return f"Error: Playbook '{filename}' does not exist."

    return target_path.read_text(encoding="utf-8")

@mcp.tool()
def create_and_validate_playbook(filename: str, yaml_content: str) -> str:
    """
    Create a new Ansible playbook and validate its syntax using --syntax-check.
    - filename: must end in .yml or .yaml (e.g., check_nginx.yml)
    - yaml_content: complete YAML content of the playbook
    """
    filename = str(filename).strip()
    if not re.match(r"^[a-zA-Z0-9_-]+\.ya?ml$", filename):
        return "Error: Invalid filename. Use only letters, numbers, '_' or '-' ending with .yml or .yaml."

    target_path = (PLAYBOOKS_DIR / filename).resolve()
    if not str(target_path).startswith(str(PLAYBOOKS_DIR)):
        return "Security error: Invalid file path."

    target_path.write_text(str(yaml_content), encoding="utf-8")

    check_cmd = [
        "ansible-playbook",
        "-i", str(INVENTORY_FILE),
        "--syntax-check",
        str(target_path),
    ]
    result = subprocess.run(check_cmd, capture_output=True, text=True, timeout=30, cwd=str(BASE_DIR))

    if result.returncode != 0:
        target_path.unlink(missing_ok=True)
        return f"Syntax validation failed:\n{result.stderr.strip()}"

    return f"Playbook '{filename}' validated and saved successfully."

@mcp.tool()
def run_playbook(playbook_name: str, target_host: str = "", dry_run: bool = True) -> str:
    """
    Execute an existing Ansible playbook.
    - playbook_name: filename inside the playbooks directory
    - target_host: optional host or group limit (e.g., local)
    - dry_run: defaults to True (--check) to simulate changes without applying them
    """
    target_path = (PLAYBOOKS_DIR / str(playbook_name).strip()).resolve()
    if not str(target_path).startswith(str(PLAYBOOKS_DIR)) or not target_path.is_file():
        return f"Error: Playbook '{playbook_name}' does not exist."

    cmd = ["ansible-playbook", "-i", str(INVENTORY_FILE), str(target_path)]

    if target_host:
        if str(target_host).startswith("-"):
            return "Error: Invalid target host."
        cmd.extend(["--limit", str(target_host)])

    if dry_run:
        cmd.append("--check")

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=str(BASE_DIR))
        output = result.stdout.strip()
        if result.returncode != 0:
            return f"Execution failed (exit code {result.returncode}):\n{result.stderr}\n{output}"
        return output
    except subprocess.TimeoutExpired:
        return "Error: Playbook execution timed out after 120 seconds."

@mcp.tool()
def delete_playbook(filename: str) -> str:
    """Delete an existing Ansible playbook file from the playbooks directory."""
    target_path = (PLAYBOOKS_DIR / str(filename).strip()).resolve()
    if not str(target_path).startswith(str(PLAYBOOKS_DIR)) or not target_path.is_file():
        return f"Error: Playbook '{filename}' does not exist."

    target_path.unlink()
    return f"Playbook '{filename}' has been deleted."

@mcp.tool()
def analyze_log_errors(tail_lines: int = 100) -> str:
    """Extract real failure lines (fatal, FAILED, UNREACHABLE) from ansible.log."""
    log_path = LOGS_DIR / "ansible.log"
    if not log_path.is_file():
        return "No ansible.log file found yet."

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-tail_lines:]
    error_keywords = ("fatal:", "FAILED!", "UNREACHABLE!")
    errors = [f"L{idx}: {line}" for idx, line in enumerate(lines, 1) if any(k in line for k in error_keywords)]

    return "Errors found:\n" + "\n".join(errors) if errors else "No critical errors found in ansible.log."

if __name__ == "__main__":
    mcp.run()
