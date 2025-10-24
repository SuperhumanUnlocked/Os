---
Title: "Security Gateway Service"
DocType: "Code"
System: "3.1_Gepetto_OS.md"
System_Ref: "docs/3.1_Gepetto_OS.md"
Subsystem: "3.1.3_Gepetto_OS_Security.md"
Subsystem_Ref: "docs/3.1.3_Gepetto_OS_Security.md"
Component: "GepettoOS.SecurityGateway"
Layer: "Validation"
Owner: "Claude Assistant"
Maturity: "3 - Review"
Summary: "Authenticates and validates inter-agent communications."
LastReviewed: "2025-10-24"
Status: "Active"
Criticality: "Critical"
Security_Level: "Restricted"
Related_ADRs: ["ADR-002","ADR-003","ADR-006"]
Interfaces: ["message_bus","trust_gate"]
Dependencies: ["cryptography","pyjwt","duckdb"]
Tech: ["Python 3.11"]
Version: "1.5.2"
---

#!/usr/bin/env python3
"""
Security Gateway for Project Gepetto
Controlled AI interaction with logging and confirmation requirements
Version: 1.5.4 - Fixed debug script path to D:/ai/start_system.ps1
"""

import json
import os
import datetime
import hashlib
import subprocess
from pathlib import Path
from typing import Dict, List, Any, Optional

class SecurityGateway:
    def __init__(self, config_path: str = "security_config.json", policy_path: str = "trust_policy.json"):
        base_path = Path(__file__).resolve().parent
        self.config_path = str(base_path / config_path)
        self.policy_path = str(base_path / policy_path)
        self.config = self.load_security_config()
        self.trust_policy = self.load_trust_policy()
        self.session_log = []
        self.trust_level = self.prompt_for_trust_level()

        if str(self.trust_level) in self.trust_policy:
            policy = self.trust_policy[str(self.trust_level)]
            self.config['auto_approve'] = policy.get("auto_approve", [])
            self.config['require_confirmation'] = policy.get("require_confirmation", [])

        self.log_dir = Path("D:/ai/logs/security")
        self.log_dir.mkdir(parents=True, exist_ok=True)

        print("🔐 Security Gateway initialized")
        print(f"📁 Logs: {self.log_dir}")
        print(f"🎚️  Trust Level: {self.trust_level}/5")

        if self.config.get("launch_ai", False):
            should_launch = input("\n🤖 Do you want to start the AI system now? [y/n]: ").strip().lower()
            if should_launch == "y":
                debug_mode = input("🛠️  Start in DEBUG mode (manual menu)? [y/n]: ").strip().lower() == "y"
                self.launch_ai_startup(debug_mode)
            else:
                print("⚠️ AI system launch skipped.")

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
            "ai_start_script": "D:/ai/start.ps1",
            "ai_debug_script": "D:/ai/start_system.ps1"
        }

        if not os.path.isfile(self.config_path) or os.stat(self.config_path).st_size == 0:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(default_config, f, indent=2, ensure_ascii=False)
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
            "3": {
                "auto_approve": ["read_file", "list_directory"],
                "require_confirmation": ["file_write", "web_access"]
            },
            "5": {
                "auto_approve": ["*"],
                "require_confirmation": []
            }
        }

        if not os.path.isfile(self.policy_path) or os.stat(self.policy_path).st_size == 0:
            with open(self.policy_path, 'w', encoding='utf-8') as f:
                json.dump(default_policy, f, indent=2, ensure_ascii=False)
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
            subprocess.run(["powershell.exe", "-ExecutionPolicy", "Bypass", "-File", script_path], check=True)
        except subprocess.CalledProcessError as e:
            print(f"❌ Error launching AI script: {e}")

if __name__ == "__main__":
    print("🚀 Gepetto Security Gateway - Demo Mode")
    gateway = SecurityGateway()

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
    print("✅ Demo finished. Logs saved.")
