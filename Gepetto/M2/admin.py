#!/usr/bin/env python3
# ---
# Header_Standard: "V1.4"
# Title: "Access Service Admin CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.M2.AdminCLI"
# FilePath: "Gepetto/M2/admin.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Admin CLI for Access Service confirmation management.
#   Supports list, show, approve, reject, cleanup, and sessions commands.
# DocID: "f7a8b9c0123456789012abcdef234567"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ConfirmationHub"
#   - "Gepetto.M2.Identity.SessionManager"
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Access Service Admin CLI

Commands:
  list              List pending requests
  show <id>         Show request details (preview)
  show-payload <id> Show full payload content
  show-context <id> Show append context (target tail + payload head)
  approve <id>      Approve and execute request
  reject <id>       Reject request
  cleanup           Cleanup expired requests
  sessions          Show active sessions
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime, timezone

from Gepetto.EC.file_service.access_service import AccessService


def cmd_list(service: AccessService, args):
    """List pending requests."""
    requests = service.confirmation_hub.get_pending_requests(client_id=args.client)
    
    if not requests:
        print("No pending requests.")
        return
    
    print("Pending Requests:")
    print(f"{'ID':<14} | {'Client':<16} | {'Action':<6} | {'Path':<30} | {'Age':<8} | {'Expires'}")
    print("-" * 100)
    
    now = datetime.now(timezone.utc)
    
    for req in requests:
        created_at = datetime.fromisoformat(req["created_at"])
        expires_at = datetime.fromisoformat(req["expires_at"])
        
        age_seconds = (now - created_at).total_seconds()
        age_str = f"{int(age_seconds // 60)}m ago" if age_seconds < 3600 else f"{int(age_seconds // 3600)}h ago"
        
        expires_seconds = (expires_at - now).total_seconds()
        expires_str = f"in {int(expires_seconds // 60)}m" if expires_seconds > 0 else "EXPIRED"
        
        path_short = req["path"][:30] if len(req["path"]) <= 30 else req["path"][:27] + "..."
        
        print(f"{req['request_id']:<14} | {req['client_id']:<16} | {req['action']:<6} | {path_short:<30} | {age_str:<8} | {expires_str}")
    
    print(f"\nUse 'access_admin.py show <id>' for details")


def cmd_show(service: AccessService, args):
    """Show request details with preview."""
    request_id = args.request_id
    hub = service.confirmation_hub
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    print(f"Request Details:")
    print(f"  ID:         {request_id}")
    print(f"  Client:     {created['client_id']}")
    print(f"  Action:     {created['action']}")
    print(f"  Path:       {created['path']}")
    print(f"  Created:    {created['timestamp']}")
    print(f"  Expires:    {created['expires_at']}")
    print(f"  Status:     {request['status']}")
    print()
    if created['preview'] is not None:
        print(f"Content Preview (first 200 chars):")
        print("---")
        print(created['preview'])
        print("---")
    else:
        print(f"Action: {created['action']} (no content payload)")
        print(f"Target Hash: {created.get('target_pre_hash', 'N/A')}")
    print()
    if created['payload_hash'] is not None:
        print(f"Payload Hash:   {created['payload_hash']}")
    print(f"Target Hash:    {created.get('target_pre_hash', 'None')}")
    print(f"Payload Size:   {created['payload_bytes']} bytes")
    print()
    print("Commands:")
    print(f"  Full Content: python access_admin.py show-payload {request_id}")
    if created['action'] == 'append':
        print(f"  Context:      python access_admin.py show-context {request_id}")
    print(f"  Approve:      python access_admin.py approve {request_id}")
    print(f"  Reject:       python access_admin.py reject {request_id} --reason \"...\"")


def cmd_show_payload(service: AccessService, args):
    """Show full payload content."""
    request_id = args.request_id
    hub = service.confirmation_hub
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    if created["payload_file"] is None:
        print(f"No payload file (action: {created['action']})")
        return
    
    payload_file = Path(created["payload_file"])
    if not payload_file.is_absolute():
        payload_file = hub.workspace_root.parent / payload_file
    
    if not payload_file.exists():
        print(f"Error: Payload file not found: {payload_file}")
        sys.exit(1)
    
    content = payload_file.read_text(encoding='utf-8')
    
    print(f"Request {request_id} - Full Payload:")
    print("─" * 80)
    print(content)
    print("─" * 80)
    print()
    print(f"Payload Size: {created['payload_bytes']} bytes")
    print(f"Payload Hash: {created['payload_hash']}")


def cmd_show_context(service: AccessService, args):
    """Show append context (target tail + payload head)."""
    request_id = args.request_id
    hub = service.confirmation_hub
    
    if request_id not in hub.state:
        print(f"Error: Request {request_id} not found")
        sys.exit(1)
    
    request = hub.state[request_id]
    created = request["created_event"]
    
    if created['action'] != 'append':
        print(f"Error: show-context only valid for append requests (got: {created['action']})")
        sys.exit(1)
    
    if created["payload_file"] is None:
        print(f"Error: No payload file for this request")
        sys.exit(1)
    
    # Read target tail
    file_ops = service.file_ops
    target_path = file_ops.validate_and_resolve_path(created["path"])
    
    if not target_path.exists():
        print(f"Error: Target file not found: {created['path']}")
        sys.exit(1)
    
    target_lines = target_path.read_text(encoding='utf-8').splitlines()
    target_tail = '\n'.join(target_lines[-20:]) if len(target_lines) > 20 else '\n'.join(target_lines)
    
    # Read payload head
    payload_file = Path(created["payload_file"])
    if not payload_file.is_absolute():
        payload_file = hub.workspace_root.parent / payload_file
    
    payload_lines = payload_file.read_text(encoding='utf-8').splitlines()
    payload_head = '\n'.join(payload_lines[:20]) if len(payload_lines) > 20 else '\n'.join(payload_lines)
    
    print(f"Request {request_id} - Append Context:")
    print()
    print("Current Target (last 20 lines):")
    print("─" * 80)
    print(target_tail)
    print("─" * 80)
    print()
    print("Payload to Append (first 20 lines):")
    print("─" * 80)
    print(payload_head)
    print("─" * 80)
    print()
    print("Combined Result Preview:")
    print("The payload will be appended AFTER the current target content.")


def cmd_approve(service: AccessService, args):
    """Approve and execute request."""
    request_id = args.request_id
    hub = service.confirmation_hub
    
    result = hub.approve_request(request_id, approved_by="admin")
    
    if result["status"] == "success":
        print(f"✅ Request {request_id} approved and executed successfully.")
        print(f"   Bytes written: {result['result']['bytes_written']}")
    else:
        print(f"❌ Error: {result.get('reason', 'Unknown error')}")
        if "result" in result and "error" in result["result"]:
            print(f"   Details: {result['result']['error']}")


def cmd_reject(service: AccessService, args):
    """Reject request."""
    request_id = args.request_id
    reason = args.reason
    hub = service.confirmation_hub
    
    result = hub.reject_request(request_id, reason=reason)
    
    if result["status"] == "success":
        print(f"✅ Request {request_id} rejected.")
        if reason:
            print(f"   Reason: {reason}")
    else:
        print(f"❌ Error: {result.get('reason', 'Unknown error')}")


def cmd_cleanup(service: AccessService, args):
    """Cleanup expired requests."""
    hub = service.confirmation_hub
    count = hub.cleanup_expired_requests()
    print(f"✅ Cleaned up {count} expired request(s).")


def cmd_sessions(service: AccessService, args):
    """Show active sessions."""
    sessions = service.session_manager.list_active_sessions()
    
    if not sessions:
        print("No active sessions.")
        return
    
    print("Active Sessions:")
    print(f"{'Session ID':<18} | {'Client':<16} | {'Started':<20} | {'Expires'}")
    print("-" * 80)
    
    for session in sessions:
        print(f"{session['session_id']:<18} | {session['client_id']:<16} | {session['started_at']:<20} | {session['expires_at']}")


def main():
    parser = argparse.ArgumentParser(description="Access Service Admin CLI")
    subparsers = parser.add_subparsers(dest="command", help="Command to execute")
    
    # list
    list_parser = subparsers.add_parser("list", help="List pending requests")
    list_parser.add_argument("--client", help="Filter by client ID")
    
    # show
    show_parser = subparsers.add_parser("show", help="Show request details")
    show_parser.add_argument("request_id", help="Request ID")
    
    # show-payload
    payload_parser = subparsers.add_parser("show-payload", help="Show full payload")
    payload_parser.add_argument("request_id", help="Request ID")
    
    # show-context
    context_parser = subparsers.add_parser("show-context", help="Show append context")
    context_parser.add_argument("request_id", help="Request ID")
    
    # approve
    approve_parser = subparsers.add_parser("approve", help="Approve request")
    approve_parser.add_argument("request_id", help="Request ID")
    
    # reject
    reject_parser = subparsers.add_parser("reject", help="Reject request")
    reject_parser.add_argument("request_id", help="Request ID")
    reject_parser.add_argument("--reason", help="Rejection reason")
    
    # cleanup
    cleanup_parser = subparsers.add_parser("cleanup", help="Cleanup expired requests")
    
    # sessions
    sessions_parser = subparsers.add_parser("sessions", help="Show active sessions")
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        sys.exit(1)
    
    # Load service
    try:
        # Config is in EC/file_service/config/ (Phase 2.20)
        config_path = Path(__file__).parent.parent / "EC" / "file_service" / "config"
        service = AccessService(config_path)
    except Exception as e:
        print(f"❌ Failed to initialize Access Service: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    # Execute command
    if args.command == "list":
        cmd_list(service, args)
    elif args.command == "show":
        cmd_show(service, args)
    elif args.command == "show-payload":
        cmd_show_payload(service, args)
    elif args.command == "show-context":
        cmd_show_context(service, args)
    elif args.command == "approve":
        cmd_approve(service, args)
    elif args.command == "reject":
        cmd_reject(service, args)
    elif args.command == "cleanup":
        cmd_cleanup(service, args)
    elif args.command == "sessions":
        cmd_sessions(service, args)


if __name__ == "__main__":
    main()
