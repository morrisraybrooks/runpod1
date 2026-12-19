#!/usr/bin/env python3
"""
Qwen Coder CLI - A command-line interface for interacting with LLM pods.

This tool allows you to:
- Chat with models via a terminal interface
- Manage files in the workspace
- Run shell commands on the pod
- Change settings (model, backend, workspace, token)
- Works with both local Qwen Coder server and RunPod endpoints

Usage:
    python cli.py chat --prompt "Hello, how are you?"
    python cli.py file list
    python cli.py shell --command "ls -la"
    python cli.py settings --backend http://localhost:8080/v1
    python cli.py --help

Configuration:
    Set environment variables:
    - QWEN_SERVER: URL of Qwen Coder server (default: http://localhost:8000)
    - QWEN_TOKEN: Authentication token
    - RUNPOD_API_KEY: For direct RunPod API access
"""

import argparse
import json
import os
import sys
import requests
import subprocess
import shlex
from pathlib import Path

# ------------------------------------------------------------------ config
QWEN_SERVER = os.environ.get("QWEN_SERVER", "http://localhost:8000").rstrip("/")
QWEN_TOKEN = os.environ.get("QWEN_TOKEN", "")
RUNPOD_API_KEY = os.environ.get("RUNPOD_API_KEY", "")

# Default headers for Qwen Coder API
HEADERS = {
    "x-token": QWEN_TOKEN,
    "Content-Type": "application/json"
}


def api_get(endpoint, **kwargs):
    """GET request to Qwen Coder API."""
    url = f"{QWEN_SERVER}{endpoint}"
    try:
        r = requests.get(url, headers=HEADERS, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else {}
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 401:
            print("Error: Authentication failed. Check your QWEN_TOKEN.", file=sys.stderr)
        else:
            print(f"Error: {e.response.status_code} - {e.response.text}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def api_post(endpoint, data=None, **kwargs):
    """POST request to Qwen Coder API."""
    url = f"{QWEN_SERVER}{endpoint}"
    try:
        r = requests.post(url, headers=HEADERS, json=data, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else {}
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 401:
            print("Error: Authentication failed. Check your QWEN_TOKEN.", file=sys.stderr)
        else:
            print(f"Error: {e.response.status_code} - {e.response.text}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def api_stream(endpoint, data=None):
    """Streaming POST request for chat."""
    url = f"{QWEN_SERVER}{endpoint}"
    try:
        r = requests.post(url, headers=HEADERS, json=data, stream=True)
        r.raise_for_status()
        return r
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 401:
            print("Error: Authentication failed. Check your QWEN_TOKEN.", file=sys.stderr)
        else:
            print(f"Error: {e.response.status_code} - {e.response.text}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


# ============================================================ CHAT

def cmd_chat(args):
    """Chat with the model."""
    prompt = args.prompt
    thinking = getattr(args, 'thinking', False)
    
    if args.interactive:
        # Interactive chat mode
        print("\n=== Interactive Chat Mode (type 'quit' or 'exit' to end) ===\n")
        history = []
        
        while True:
            try:
                user_input = input("\n> ").strip()
                if not user_input:
                    continue
                if user_input.lower() in ('quit', 'exit', 'q'):
                    break
                
                # Send message
                messages = [{"role": "user", "content": user_input}]
                data = {
                    "messages": messages,
                    "thinking": thinking
                }
                
                r = api_stream("/api/chat", data=data)
                print("\nAssistant:", end="", flush=True)
                
                for chunk in r.iter_lines():
                    if not chunk:
                        continue
                    try:
                        line = chunk.decode('utf-8')
                        if line.startswith("data:"):
                            line = line[5:].strip()
                        if line and line != "[DONE]":
                            data = json.loads(line)
                            if data.get("type") == "text":
                                print(data.get("delta", ""), end="", flush=True)
                            elif data.get("type") == "thinking":
                                pass  # Thinking content
                            elif data.get("type") == "tool":
                                print(f"\n[Tool: {data.get('tool')}]")
                                print(f"  Result: {data.get('result', '')[:200]}")
                            elif data.get("type") == "done":
                                print()
                                break
                            elif data.get("type") == "error":
                                print(f"\nError: {data.get('error')}")
                                break
                    except json.JSONDecodeError:
                        continue
                
            except KeyboardInterrupt:
                print("\nUse 'quit' or 'exit' to end the chat.")
            except Exception as e:
                print(f"\nError: {e}", file=sys.stderr)
                break
        
        print("\nChat session ended.")
        
    else:
        # Single message mode
        messages = [{"role": "user", "content": prompt}]
        data = {
            "messages": messages,
            "thinking": thinking
        }
        
        r = api_stream("/api/chat", data=data)
        print("\nAssistant:", end="", flush=True)
        
        for chunk in r.iter_lines():
            if not chunk:
                continue
            try:
                line = chunk.decode('utf-8')
                if line.startswith("data:"):
                    line = line[5:].strip()
                if line and line != "[DONE]":
                    data = json.loads(line)
                    if data.get("type") == "text":
                        print(data.get("delta", ""), end="", flush=True)
                    elif data.get("type") == "thinking":
                        pass
                    elif data.get("type") == "tool":
                        print(f"\n[Tool: {data.get('tool')}]")
                        print(f"  Result: {data.get('result', '')[:200]}")
                    elif data.get("type") == "done":
                        print()
                        break
                    elif data.get("type") == "error":
                        print(f"\nError: {data.get('error')}")
                        break
            except json.JSONDecodeError:
                continue
        print()


# ============================================================ FILES

def cmd_file_list(args):
    """List files in workspace."""
    path = args.path or "."
    try:
        result = api_get(f"/api/tree2?path={path}&depth=3")
        rows = result.get("rows", [])
        
        def print_tree(items, indent=0):
            for item in items:
                prefix = "  " * indent
                name = item.get("name", "")
                type_ = item.get("type", "")
                if type_ == "dir":
                    print(f"{prefix}📁 {name}/")
                    if "children" in item:
                        print_tree(item["children"], indent + 1)
                else:
                    size = item.get("size", 0)
                    size_str = f" ({size:,} bytes)" if size else ""
                    print(f"{prefix}📄 {name}{size_str}")
        
        print(f"\nContents of {path}:")
        print_tree(rows)
        print()
        
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


def cmd_file_read(args):
    """Read a file."""
    path = args.path
    try:
        result = api_get(f"/api/file?path={path}")
        content = result.text if hasattr(result, 'text') else str(result)
        print(f"\n=== {path} ===")
        print(content)
        print()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


def cmd_file_write(args):
    """Write a file."""
    path = args.path
    content = args.content
    
    if args.file:
        # Read from file
        with open(args.file, 'r') as f:
            content = f.read()
    
    try:
        data = {"path": path, "content": content}
        result = api_post("/api/file", data=data)
        print(f"✓ Written to {path}")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


def cmd_file_delete(args):
    """Delete a file."""
    path = args.path
    recursive = getattr(args, 'recursive', False)
    
    try:
        data = {"path": path, "recursive": recursive}
        result = api_post("/api/delete", data=data)
        print(f"✓ Deleted {path}")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


# ============================================================ SHELL

def cmd_shell(args):
    """Run a shell command on the pod."""
    command = args.command
    
    if not command:
        print("Error: No command specified. Use --command or -c")
        return
    
    try:
        # Use the /api/shell endpoint
        data = {"command": command}
        result = api_post("/api/shell", data=data)
        
        output = result.get("output", "")
        error = result.get("error", "")
        returncode = result.get("returncode", 0)
        
        if output:
            print(output)
        if error:
            print(error, file=sys.stderr)
        
        if returncode != 0:
            print(f"\n[Exit code: {returncode}]", file=sys.stderr)
        
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


# ============================================================ SETTINGS

def cmd_settings(args):
    """View or change settings."""
    if args.action == "show":
        # Show current settings
        try:
            config = api_get("/api/config")
            print("\nCurrent Settings:")
            print(f"  Model:      {config.get('model', 'N/A')}")
            print(f"  Backend:    {config.get('backend', 'N/A')}")
            print(f"  Workspace:  {config.get('workspace', 'N/A')}")
            print(f"  Port:       {config.get('port', 'N/A')}")
            print(f"  Max Steps:  {config.get('max_steps', 'N/A')}")
            print(f"  Context:    {config.get('ctx_chars', 'N/A')} chars")
            print(f"  Thinking:   {config.get('thinking', False)}")
            print()
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
    
    elif args.action == "set":
        # Change settings
        settings = {}
        if args.backend:
            settings["backend"] = args.backend
        if args.model:
            settings["model"] = args.model
        if args.workspace:
            settings["workspace"] = args.workspace
        if args.token:
            settings["token"] = args.token
        if args.port:
            settings["port"] = args.port
        if args.max_steps:
            settings["max_steps"] = args.max_steps
        if args.ctx_chars:
            settings["ctx_chars"] = args.ctx_chars
        if args.thinking:
            settings["thinking"] = args.thinking
        
        if not settings:
            print("Error: No settings specified to change")
            return
        
        try:
            result = api_post("/api/config", data=settings)
            print(f"✓ Settings saved: {result.get('message', 'OK')}")
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)


# ============================================================ ACTIONS

def cmd_action(args):
    """Run predefined actions."""
    try:
        result = api_get("/api/actions")
        actions = result.get("actions", [])
        
        if not actions:
            print("No actions available on this pod")
            return
        
        print("\nAvailable Actions:")
        for i, action in enumerate(actions):
            print(f"  {i+1}. {action.get('label')} - {action.get('hint')}")
        print()
        
        if args.list:
            return
        
        if args.action_name:
            # Run specific action
            action_id = args.action_name
        else:
            # Prompt user
            choice = input("Enter action number or name: ").strip()
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(actions):
                    action_id = actions[idx]["id"]
                else:
                    print("Invalid choice")
                    return
            else:
                action_id = choice
        
        data = {"action": action_id}
        result = api_post("/api/run", data=data)
        
        print(f"\nOutput:")
        print(result.get("output", "No output"))
        
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)


# ============================================================ RUNPOD

def cmd_runpod(args):
    """RunPod-specific commands (pod management)."""
    if not RUNPOD_API_KEY:
        print("Error: RUNPOD_API_KEY environment variable not set")
        return
    
    if args.action == "list":
        # List pods
        url = "https://api.runpod.io/graphql"
        query = """{ myPods { id name status runtime { uptimeInSeconds } } }"""
        headers = {"Authorization": f"Bearer {RUNPOD_API_KEY}"}
        
        try:
            r = requests.post(url, json={"query": query}, headers=headers)
            data = r.json()
            pods = data.get("data", {}).get("myPods", [])
            
            if not pods:
                print("No pods found")
                return
            
            print("\nYour Pods:")
            for pod in pods:
                uptime = pod.get("runtime", {}).get("uptimeInSeconds", 0)
                hours = int(uptime // 3600)
                mins = int((uptime % 3600) // 60)
                status = pod.get("status", "UNKNOWN")
                print(f"  {pod.get('name')} [{status}] - Uptime: {hours}h {mins}m")
            print()
            
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
    
    elif args.action == "status":
        # Get pod status
        pod_id = args.pod_id
        if not pod_id:
            print("Error: --pod-id required")
            return
        
        url = "https://api.runpod.io/graphql"
        query = f"""{{ pod(id: "{pod_id}") {{ id name status runtime {{ uptimeInSeconds }} }} }} """
        headers = {"Authorization": f"Bearer {RUNPOD_API_KEY}"}
        
        try:
            r = requests.post(url, json={"query": query}, headers=headers)
            data = r.json()
            pod = data.get("data", {}).get("pod", {})
            
            if not pod:
                print(f"Pod {pod_id} not found")
                return
            
            print(f"\nPod: {pod.get('name')}")
            print(f"  ID:      {pod.get('id')}")
            print(f"  Status:  {pod.get('status')}")
            uptime = pod.get("runtime", {}).get("uptimeInSeconds", 0)
            hours = int(uptime // 3600)
            mins = int((uptime % 3600) // 60)
            print(f"  Uptime:  {hours}h {mins}m")
            print()
            
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)


# ============================================================ MAIN

def main():
    parser = argparse.ArgumentParser(
        description="Qwen Coder CLI - Command-line interface for LLM pods",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Chat mode
  python cli.py chat -p "Hello, how are you?"
  python cli.py chat -i                    # Interactive mode
  python cli.py chat -p "Write a poem" --thinking

  # File operations
  python cli.py file list
  python cli.py file list --path src
  python cli.py file read --path README.md
  python cli.py file write --path test.txt --content "Hello"
  python cli.py file write --path upload.txt --file local.txt
  python cli.py file delete --path test.txt

  # Shell commands
  python cli.py shell -c "ls -la"
  python cli.py shell -c "git status"

  # Settings
  python cli.py settings show
  python cli.py settings set --backend http://localhost:8080/v1
  python cli.py settings set --model qwen2-7b

  # Actions
  python cli.py action list
  python cli.py action run --action get-repo

  # RunPod management (requires RUNPOD_API_KEY)
  python cli.py runpod list
  python cli.py runpod status --pod-id YOUR_POD_ID

  # Environment variables
  export QWEN_SERVER=http://localhost:8000
  export QWEN_TOKEN=your_token_here
  export RUNPOD_API_KEY=your_runpod_key
"""
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    
    # Chat subcommand
    chat_parser = subparsers.add_parser('chat', help='Chat with the model')
    chat_parser.add_argument('-p', '--prompt', type=str, help='Your prompt')
    chat_parser.add_argument('-i', '--interactive', action='store_true', help='Interactive chat mode')
    chat_parser.add_argument('--thinking', action='store_true', help='Enable thinking mode')
    
    # File subcommand
    file_parser = subparsers.add_parser('file', help='File operations')
    file_sub = file_parser.add_subparsers(dest='file_action', help='File actions')
    
    list_parser = file_sub.add_parser('list', help='List files')
    list_parser.add_argument('--path', type=str, default=".", help='Path to list')
    
    read_parser = file_sub.add_parser('read', help='Read a file')
    read_parser.add_argument('--path', type=str, required=True, help='File path to read')
    
    write_parser = file_sub.add_parser('write', help='Write a file')
    write_parser.add_argument('--path', type=str, required=True, help='File path')
    write_parser.add_argument('--content', type=str, default="", help='Content to write')
    write_parser.add_argument('--file', type=str, help='Local file to upload')
    
    delete_parser = file_sub.add_parser('delete', help='Delete a file')
    delete_parser.add_argument('--path', type=str, required=True, help='File path to delete')
    delete_parser.add_argument('--recursive', action='store_true', help='Delete recursively')
    
    # Shell subcommand
    shell_parser = subparsers.add_parser('shell', help='Run shell commands')
    shell_parser.add_argument('-c', '--command', type=str, help='Shell command to run')
    
    # Settings subcommand
    settings_parser = subparsers.add_parser('settings', help='Manage settings')
    settings_parser.add_argument('action', choices=['show', 'set'], help='Action: show or set')
    settings_parser.add_argument('--backend', type=str, help='Backend URL')
    settings_parser.add_argument('--model', type=str, help='Model name')
    settings_parser.add_argument('--workspace', type=str, help='Workspace path')
    settings_parser.add_argument('--token', type=str, help='Authentication token')
    settings_parser.add_argument('--port', type=int, help='Server port')
    settings_parser.add_argument('--max-steps', type=int, help='Max steps')
    settings_parser.add_argument('--ctx-chars', type=int, help='Context characters')
    settings_parser.add_argument('--thinking', type=str, choices=['on', 'off'], help='Thinking mode')
    
    # Action subcommand
    action_parser = subparsers.add_parser('action', help='Run predefined actions')
    action_parser.add_argument('action_name', type=str, nargs='?', help='Action name or ID')
    action_parser.add_argument('-l', '--list', action='store_true', help='List available actions')
    
    # RunPod subcommand
    runpod_parser = subparsers.add_parser('runpod', help='RunPod pod management')
    runpod_parser.add_argument('action', choices=['list', 'status'], help='Action')
    runpod_parser.add_argument('--pod-id', type=str, help='Pod ID')
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return
    
    # Dispatch to appropriate handler
    if args.command == 'chat':
        cmd_chat(args)
    elif args.command == 'file':
        if args.file_action == 'list':
            cmd_file_list(args)
        elif args.file_action == 'read':
            cmd_file_read(args)
        elif args.file_action == 'write':
            cmd_file_write(args)
        elif args.file_action == 'delete':
            cmd_file_delete(args)
        else:
            file_parser.print_help()
    elif args.command == 'shell':
        cmd_shell(args)
    elif args.command == 'settings':
        cmd_settings(args)
    elif args.command == 'action':
        cmd_action(args)
    elif args.command == 'runpod':
        cmd_runpod(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
