import asyncio
import json
import os
import re
import traceback
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError
from ollama import AsyncClient

# Set via environment variable (export OLLAMA_REMOTE_URL="http://IP:11434") or leave empty for local
OLLAMA_REMOTE_URL = os.getenv("OLLAMA_REMOTE_URL", "").strip()

if OLLAMA_REMOTE_URL:
    OLLAMA_HOST = OLLAMA_REMOTE_URL
    MODEL_OLLAMA = "qwen2.5-coder:7b"
    NUM_CTX = 8192
else:
    OLLAMA_HOST = "http://localhost:11434"
    MODEL_OLLAMA = "qwen2.5-coder:3b"
    NUM_CTX = 4096

ollama_client = AsyncClient(host=OLLAMA_HOST)

SYSTEM_PROMPT = """
You are a Linux DevOps assistant specialized in Ansible automation.
Follow these rules strictly:
1. Invoke ONLY the exact tool requested by the user.
2. Never chain extra tools unless explicitly requested.
3. Once a tool returns its output, immediately summarize the result in plain text and DO NOT call any more tools.
4. Only pass arguments that are explicitly defined in the tool's input schema.
5. Never print tool calls as markdown or code blocks in your text response.
6. Only set 'dry_run=False' when the user explicitly asks to apply real changes.
"""

def print_exceptions(exc: BaseException) -> None:
    if isinstance(exc, BaseExceptionGroup):
        for sub_exc in exc.exceptions:
            print_exceptions(sub_exc)
    else:
        traceback.print_exception(type(exc), exc, exc.__traceback__)

def extract_text_tool_call(text: str, valid_tool_names: set[str]) -> dict | None:
    """Fallback parser for models that output JSON tool calls with unescaped newlines."""
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    raw_json = match.group(1) if match else text.strip()

    start = raw_json.find("{")
    end = raw_json.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = raw_json[start : end + 1]
        try:
            data = json.loads(candidate, strict=False)
            if isinstance(data, dict) and data.get("name") in valid_tool_names:
                return {
                    "name": data["name"],
                    "arguments": data.get("arguments", {}),
                }
        except json.JSONDecodeError:
            pass
    return None

async def main() -> None:
    server_params = StdioServerParameters(
        command="uv",
        args=["run", "server_ansible.py"],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            mcp_tools = await session.list_tools()
            valid_schemas: dict[str, set[str]] = {}
            ollama_tools = []

            for tool in mcp_tools.tools:
                props = tool.input_schema.get("properties", {})
                valid_schemas[tool.name] = set(props.keys())
                ollama_tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.input_schema,
                        },
                    }
                )

            is_remote = bool(OLLAMA_REMOTE_URL)
            mode = "REMOTE" if is_remote else "LOCAL"
            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            print(
                f"Ansible MCP Agent connected [{mode}: {OLLAMA_HOST} | Model: {MODEL_OLLAMA}] "
                f"({len(ollama_tools)} tools). Type 'exit' to quit.\n"
            )

            while True:
                user_input = input("You: ").strip()
                if user_input.lower() in ("exit", "quit"):
                    break
                if not user_input:
                    continue

                messages.append({"role": "user", "content": user_input})

                last_call_signature = None
                last_result_text = ""
                stopped_by_guard = False

                for _turn in range(4):
                    response = await ollama_client.chat(
                        model=MODEL_OLLAMA,
                        messages=messages,
                        tools=ollama_tools,
                        options={"num_ctx": NUM_CTX, "temperature": 0.1},
                    )

                    assistant_msg = response.message
                    messages.append(assistant_msg)

                    calls_to_run = []
                    if assistant_msg.tool_calls:
                        for tc in assistant_msg.tool_calls:
                            calls_to_run.append({
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            })
                    elif assistant_msg.content:
                        parsed_call = extract_text_tool_call(
                            assistant_msg.content, set(valid_schemas.keys())
                        )
                        if parsed_call:
                            calls_to_run.append(parsed_call)

                    if not calls_to_run:
                        if not assistant_msg.content or not assistant_msg.content.strip():
                            print("\n[!] Model returned an empty response. Try rephrasing your request.\n")
                        else:
                            print(f"\nAgent: {assistant_msg.content}\n")
                        break

                    for tool_call in calls_to_run:
                        tool_name = tool_call["name"]
                        raw_args = tool_call["arguments"]

                        if isinstance(raw_args, str):
                            try:
                                raw_args = json.loads(raw_args, strict=False)
                            except json.JSONDecodeError:
                                raw_args = {}

                        allowed_keys = valid_schemas.get(tool_name, set())
                        clean_args = {k: v for k, v in raw_args.items() if k in allowed_keys}

                        # Loop breaker
                        current_signature = (tool_name, json.dumps(clean_args, sort_keys=True))
                        if current_signature == last_call_signature:
                            print(f"\nAgent (auto-stopped duplicate call):\n{last_result_text}\n")
                            stopped_by_guard = True
                            break
                        last_call_signature = current_signature

                        # Human-in-the-loop confirmation for destructive or real actions
                        if tool_name == "run_playbook" and clean_args.get("dry_run") is False:
                            target = clean_args.get("target_host", "all hosts")
                            pb = clean_args.get("playbook_name", "unknown")
                            confirm = input(f"\n[!] Approve REAL execution of '{pb}' on '{target}'? (yes/no): ")
                            if confirm.lower() not in ("yes", "y"):
                                print("  -> Action cancelled by user.\n")
                                stopped_by_guard = True
                                break

                        if tool_name == "delete_playbook":
                            pb = clean_args.get("filename", "unknown")
                            confirm = input(f"\n[!] Approve DELETION of '{pb}'? (yes/no): ")
                            if confirm.lower() not in ("yes", "y"):
                                print("  -> Deletion cancelled by user.\n")
                                stopped_by_guard = True
                                break

                        print(f"  -> [MCP] Running: {tool_name}({clean_args})")
                        try:
                            mcp_result = await session.call_tool(tool_name, arguments=clean_args)
                            last_result_text = mcp_result.content[0].text if mcp_result.content else "No output."
                        except MCPError as err:
                            last_result_text = (
                                f"Tool error: {err.message}. "
                                f"Call '{tool_name}' again and include all required parameters from: {list(allowed_keys)}."
                            )

                        print(f"  <- [MCP Output]:\n{last_result_text}\n")

                        messages.append(
                            {
                                "role": "tool",
                                "content": last_result_text,
                                "tool_name": tool_name,
                            }
                        )

                        # On small local models (3B), stop immediately after tool output and reset context
                        if not is_remote:
                            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
                            stopped_by_guard = True
                            break

                    if stopped_by_guard:
                        break
                else:
                    print(f"\nAgent (max steps reached):\n{last_result_text}\n")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except BaseException as e:
        print("\n=== ERROR DETAILS ===")
        print_exceptions(e)
