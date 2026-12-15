# MCP Ansible Agent (Experimental PoC)

A minimal Python prototype that connects **Model Context Protocol (MCP v2)** and **Ollama** (local or remote) to manage and run **Ansible** playbooks on Linux.

> **Important Note:** This project is a technical Proof of Concept (PoC) intended strictly for quick tests and understanding how MCP works under the hood. It is not a production-ready solution and does not replace well-understood technical documentation or standard deterministic automation.

## What Is Included

* `server_ansible.py` - An MCP server (Python SDK v2) exposing 6 sandboxed tools inside the `ansible_workspace/` directory:
  * `list_playbooks` - lists available playbook files.
  * `read_playbook` - reads the YAML content of an existing playbook.
  * `create_and_validate_playbook` - saves a new playbook only if it passes `ansible-playbook --syntax-check`.
  * `run_playbook` - runs a playbook (`dry_run=True` by default).
  * `delete_playbook` - deletes an existing playbook.
  * `analyze_log_errors` - extracts critical failure lines from `ansible.log`.
* `client_ollama.py` - A Python MCP client featuring Human-in-the-loop confirmation for deletions and real executions (`dry_run=False`), a tolerant JSON parser, loop protection, and automatic switching between local and remote Ollama instances.

## Requirements

* Linux with **Ansible** installed
* **uv** (Python package manager)
* **Ollama** (local or hosted on a remote server)

## Setup and Usage

1. **Initialize the project and install dependencies:**
   ```bash
   mkdir -p ansible_workspace/{playbooks,logs}
   uv init
   uv add "mcp[cli]" ollama
   ```

2. **Create basic Ansible config files in `ansible_workspace/`:**

   `ansible_workspace/ansible.cfg`:
   ```ini
   [defaults]
   inventory = ./inventory.ini
   log_path = ./logs/ansible.log
   host_key_checking = False
   retry_files_enabled = False
   ```

   `ansible_workspace/inventory.ini`:
   ```ini
   [local]
   localhost ansible_connection=local
   ```

3. **Configure Ollama (Local vs. Remote):**
   * **Local Mode** (default, uses `qwen2.5-coder:3b`):
     ```bash
     ollama pull qwen2.5-coder:3b
     uv run client_ollama.py
     ```
   * **Remote Mode** (uses `qwen2.5-coder:7b` on an external server):
     ```bash
     OLLAMA_REMOTE_URL="http://REMOTE_SERVER_IP:11434" uv run client_ollama.py
     ```

## Known Limitations

* **Small Local Models (3B):** Smaller models can produce malformed JSON or get stuck in tool-calling loops on multi-step requests. 
* **Client:** The client includes guardrails (turn limits, schema parameter filtering, and context resets), but a `7B`+ model on a remote server is recommended for reliable results.
* **Security:** While path traversal checks and manual confirmations for `dry_run=False` are implemented, do not expose this setup to critical environments or production servers.
