"""
---
Header_Standard: "V1.2.2"
Title: "Security Gateway Service"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Subsystem: "System"
Component: "Gepetto.System.SecurityGateway"
FilePath: "Gepetto/system/gateway/security_gateway.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Authenticates and validates inter-agent operations; enforces trust levels and confirmation rules; logs activity.
LastReviewed: "2025-10-31"

Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Security_Level: "Restricted"
Criticality: "High"
License: "Proprietary"
Version: "1.6.0"

Tech_Stack:
  Language: "Python"
  Runtime: "Python 3.13"
  Platform: ["Windows"]
  Framework: null
  Protocols: ["HTTP"]

Dependencies:
  - type: "File"
    ref: "Gepetto/system/gateway/security_config.json"
  - type: "File"
    ref: "Gepetto/system/gateway/trust_policy.json"
  - type: "Service"
    ref: "PowerShell.7.4+"

Relationships:
  - target: "Gepetto/start.ps1"
    type: "calls"
    description: "Launches via pwsh.exe -ExecutionPolicy Bypass (full start)"
  - target: "Gepetto/start_system.ps1"
    type: "calls"
    description: "Launches debug menu when requested"
  - target: "logs/"
    type: "uses"
    description: "Writes JSON session logs under logs/security"

Usage_Context: >
  Runs as gateway process; noninteractive in production; interactive prompts only in dev.

Test_Coverage: 0
Observed_By: []
DocID: "e3a9fd3f6f4c4b2d9f0c6b1a2f8d7c3b"
Correlation_ID: null
Visibility: "Visible"
---
"""

#!/usr/bin/env python3
"""
Security Gateway for Project Gepetto
Controlled AI interaction with logging and confirmation requirements
Version: 1.6.0 - Non-blocking, path-relative, pwsh.exe, persistent logs
"""

import json
import os
import datetime
import hashlib
import subprocess
import argparse
from pathlib import Path
from typing import Dict, List, Any, Optional

class SecurityGateway:
    def __init__(self, args):
        self.args = args
        
        # Path-relative setup
        base_path = Path(__file__).resolve().parents[2]  # Gepetto/
        config_dir = Path(__file__).resolve().parent
        
        self.config_path = config_dir / "security_config.json"
        self.policy_path = config_dir / "trust_policy.json"
        self.log_dir = base_path / "logs" / "security"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        self.config = self.load_security_config()
        self.trust_policy = self.load_trust_policy()
        self.session_log = []
        
        # Resolve trust level (env > args > prompt > default)
        env_trust = os.getenv("GEPETTO_TRUST_LEVEL")
        if self.args.trust_level:
            self.trust_level = self.args.trust_level
        elif env_trust and env_trust.isdigit() and 1 <= int(env_trust) <= 5:
            self.trust_level = int(env_trust)
        elif self.args.noninteractive:
            self.trust_level = 3  # sane default for headless
        else:
            self.trust_level = self.prompt_for_trust_level()
        
        # Apply trust policy
        if str(self.trust_level) in self.trust_policy:
            policy = self.trust_policy[str(self.trust_level)]
            self.config['auto_approve'] = policy.get("auto_approve", [])
            self.config['require_confirmation'] = policy.get("require_confirmation", [])
        
        if not self.args.noninteractive:
            print("🔐 Security Gateway initialized")
            print(f"📁 Logs: {self.log_dir}")
            print(f"🎚️  Trust Level: {self.trust_level}/5")
        
        # AI launch only if interactive
        if not (self.args.no_launch or self.args.noninteractive):
            if self.config.get("launch_ai", False):
                should_launch = input("\n🤖 Do you want to start the AI system now? [y/n]: ").strip().lower()
                if should_launch == "y":
                    debug_mode = input("🛠️  Start in DEBUG mode (manual menu)? [y/n]: ").strip().lower() == "y"
                    self.launch_ai_startup(debug_mode)

    def prompt_for_trust_level(self) -> int:
        print("\n🎛️ Select Trust Level")
        print("1 = Maximum Control")
        print("2 = Cautious Access")
        print("3 = Moderate Trust")
        print("4 = Supervised Autonomy")
        print("5 = Full Autonomy (⚠️ double confirmation)")

        while True:
            try:
                level = int(input("Choose level [1–5]: ").strip())
                if 1 <= level <= 5:
                    if level == 5:
                        confirm = input("⚠️ Are you REALLY sure you want level 5? [yes/no]: ").strip().lower()
                        if confirm != "yes":
                            print("❌ Trust level 5 not confirmed. Defaulting to level 1.")
                            return 1
                    return level
            except ValueError:
                pass
            print("Invalid input. Please enter a number between 1 and 5.")

    def load_security_config(self) -> Dict:
        # Path-relative script paths
        base_path = Path(__file__).resolve().parents[2]
        
        default_config = {
            "allowed_operations": [
                "read_file",
                "write_draft",
                "chat_ollama",
                "list_directory"
            ],
            "forbidden_paths": [
                "C:\\Windows",
                "C:\\Program Files",
                "C:\\Program Files (x86)",
                "*.exe",
                "*.dll",
                "*.sys"
            ],
            "require_confirmation": [
                "file_write",
                "web_access",
                "system_command",
                "install_package",
                "delete_file",
                "network_request"
            ],
            "auto_approve": [],
            "log_all_actions": True,
            "max_file_size_mb": 10,
            "allowed_domains": [],
            "launch_ai": True,
            "ai_start_script": str(base_path / "start.ps1"),
            "ai_debug_script": str(base_path / "start_system.ps1")
        }

        if not self.config_path.exists() or self.config_path.stat().st_size == 0:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(default_config, f, indent=2, ensure_ascii=False)
            if not self.args.noninteractive:
                print(f"✅ Security config created: {self.config_path}")

        with open(self.config_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def load_trust_policy(self) -> Dict:
        default_policy = {
            "1": {
                "auto_approve": [],
                "require_confirmation": [
                    "file_write", "network_request", "install_package", "delete_file"
                ]
            },
            "2": {
                "auto_approve": ["read_file"],
                "require_confirmation": [
                    "file_write", "web_access", "system_command"
                ]
            },
            "3": {
                "auto_approve": ["read_file", "list_directory"],
                "require_confirmation": ["file_write", "web_access"]
            },
            "4": {
                "auto_approve": ["read_file", "list_directory", "chat_ollama"],
                "require_confirmation": ["file_write"]
            },
            "5": {
                "auto_approve": ["*"],
                "require_confirmation": []
            }
        }

        if not self.policy_path.exists() or self.policy_path.stat().st_size == 0:
            with open(self.policy_path, 'w', encoding='utf-8') as f:
                json.dump(default_policy, f, indent=2, ensure_ascii=False)
            if not self.args.noninteractive:
                print(f"✅ Trust policy created: {self.policy_path}")

        with open(self.policy_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def generate_session_id(self) -> str:
        now = datetime.datetime.now().isoformat()
        raw = f"{now}-{self.trust_level}"
        return hashlib.sha256(raw.encode()).hexdigest()[:8]

    def launch_ai_startup(self, debug: bool = False):
        script_path = self.config.get("ai_debug_script") if debug else self.config.get("ai_start_script")
        if not script_path or not os.path.exists(script_path):
            print(f"⚠️ AI start script not found: {script_path}")
            return
        try:
            print(f"🚀 Launching {'debug' if debug else 'full'} AI startup script: {script_path}")
            subprocess.run(["pwsh.exe", "-ExecutionPolicy", "Bypass", "-File", script_path], check=True)
        except subprocess.CalledProcessError as e:
            print(f"❌ Error launching AI script: {e}")

    def persist_session_log(self):
        """Write session log to disk"""
        sid = self.generate_session_id()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out = self.log_dir / f"session_{ts}_{sid}.json"
        
        with open(out, "w", encoding="utf-8") as f:
            json.dump({
                "session_id": sid,
                "trust_level": self.trust_level,
                "timestamp": ts,
                "actions": self.session_log
            }, f, indent=2, ensure_ascii=False)
        
        if not self.args.noninteractive:
            print(f"📝 Session log: {out}")

def parse_args():
    p = argparse.ArgumentParser(description="Gepetto Security Gateway")
    p.add_argument("--noninteractive", action="store_true", 
                   help="Run without user prompts (for background mode)")
    p.add_argument("--trust-level", type=int, choices=range(1,6),
                   help="Set trust level directly (1-5)")
    p.add_argument("--no-launch", action="store_true",
                   help="Skip AI system launch prompt")
    return p.parse_args()

if __name__ == "__main__":
    args = parse_args()
    
    if not args.noninteractive:
        print("🚀 Gepetto Security Gateway - Demo Mode")
    
    gateway = SecurityGateway(args)

    # DEMO ACTIONS
    gateway.session_log.append({
        'action': 'file_write',
        'details': {"path": "D:/ai/drafts/test.md", "content": "Hello world"},
        'status': 'denied'
    })
    gateway.session_log.append({
        'action': 'file_write',
        'details': {"path": "C:/Windows/System32/secret.txt", "content": "bad idea"},
        'status': 'denied'
    })
    gateway.session_log.append({
        'action': 'network_request',
        'details': {"url": "http://example.com/api/test"},
        'status': 'denied'
    })

    if not args.noninteractive:
        print("\n📊 SESSION STATUS")
        print("========================================")
        print(f"Session ID: {gateway.generate_session_id()}")
        print(f"Total actions: {len(gateway.session_log)}")
        approved = sum(1 for a in gateway.session_log if a['status'] == 'approved')
        denied = len(gateway.session_log) - approved
        print(f"Approved: {approved}")
        print(f"Denied: {denied}")
        print(f"Trust Level: {gateway.trust_level}/5")
        print("========================================\n")
    
    # Persist log to disk
    gateway.persist_session_log()
    
    if not args.noninteractive:
        print("✅ Demo finished. Logs saved.")
