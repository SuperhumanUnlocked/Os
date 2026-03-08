"""
---
Header_Standard: "V1.4"
Title: "SSH Runner for Spark Script Execution"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core.SSHRunner"
FilePath: "Gepetto/services/router/core/ssh_runner.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Executes commands and scripts on Spark via OpenSSH subprocess.
  Uses system SSH client to leverage existing SSH config, agent, and keys.
DocID: "ssh-runner-2925-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "system:ssh"
---

Note: Uses OpenSSH subprocess instead of asyncssh to leverage existing
      SSH config, agent, and key infrastructure on Windows.
"""

import asyncio
import shlex
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


# ============================================================================
# Result & Error Types
# ============================================================================

@dataclass
class SSHResult:
    """Result of an SSH command execution."""
    exit_code: int
    stdout: str
    stderr: str
    
    @property
    def success(self) -> bool:
        """True if command exited with code 0."""
        return self.exit_code == 0


class SSHError(Exception):
    """Base class for SSH errors."""
    pass


class SSHConnectionError(SSHError):
    """Failed to connect to host."""
    pass


class SSHTimeoutError(SSHError):
    """Command timed out."""
    pass


class SSHHostKeyError(SSHError):
    """Host key verification failed."""
    pass


class SSHKeyNotFoundError(SSHError):
    """SSH private key file not found."""
    pass


# ============================================================================
# SSHRunner (OpenSSH subprocess implementation)
# ============================================================================

class SSHRunner:
    """
    Executes commands on Spark via OpenSSH subprocess.
    
    Uses the system SSH client (ssh.exe) to leverage:
    - Existing SSH config (~/.ssh/config and includes)
    - SSH agent
    - Known hosts
    - All key configurations
    
    This approach is more reliable on Windows than asyncssh because it
    uses the exact same SSH infrastructure that works interactively.
    
    Usage:
        runner = SSHRunner(
            host="192.168.50.197",
            user="gepetto",
            timeout_sec=30,
            scripts_dir="/opt/gepetto/profiles"
        )
        
        result = await runner.execute("echo hello")
        result = await runner.execute_script("vllm_stop.sh", ["container_name"])
    """
    
    def __init__(
        self,
        host: str,
        user: str,
        key_path: Optional[str] = None,
        port: int = 22,
        timeout_sec: int = 30,
        scripts_dir: str = "/opt/gepetto/profiles",
        ssh_executable: str = "ssh"
    ):
        """
        Initialize SSHRunner.
        
        Args:
            host: Remote hostname or IP
            user: SSH username
            key_path: Path to SSH private key (supports ~ and %USERPROFILE%).
                      If None or empty, SSH uses default key discovery
                      (~/.ssh/config, agent, default key names).
            port: SSH port (default: 22)
            timeout_sec: Command timeout in seconds
            scripts_dir: Directory for scripts on remote host
            ssh_executable: Path to SSH executable (default: "ssh" from PATH)
        
        Raises:
            SSHKeyNotFoundError: If key_path is set but does not exist
        """
        import os
        from pathlib import Path
        
        self.host = host
        self.user = user
        self.port = port
        self.timeout_sec = timeout_sec
        self.scripts_dir = scripts_dir
        self.ssh_executable = ssh_executable
        
        # Expand and validate key path (only if explicitly provided)
        if key_path and key_path.strip():
            expanded_key = os.path.expandvars(os.path.expanduser(key_path))
            self.key_path = Path(expanded_key).resolve()
            
            if not self.key_path.exists():
                raise SSHKeyNotFoundError(f"SSH key not found: {self.key_path}")
            if not self.key_path.is_file():
                raise SSHKeyNotFoundError(f"SSH key is not a file: {self.key_path}")
        else:
            self.key_path = None
        
        key_info = f"key={self.key_path}" if self.key_path else "key=<ssh-default>"
        logger.info(
            f"SSHRunner initialized: {self.user}@{self.host}:{self.port}, "
            f"{key_info}, scripts_dir={self.scripts_dir}"
        )
    
    def _build_ssh_command(self, remote_command: str) -> list[str]:
        """
        Build SSH command line.
        
        Args:
            remote_command: Command to execute on remote host
        
        Returns:
            List of command arguments for subprocess
        """
        cmd = [self.ssh_executable]
        
        # Explicit key only if configured; otherwise SSH default discovery
        if self.key_path:
            cmd += ["-i", str(self.key_path)]
            cmd += ["-o", "IdentitiesOnly=yes"]  # Only use specified key
        
        cmd += [
            "-o", "BatchMode=yes",           # No interactive prompts
            "-o", "ConnectTimeout=10",       # Connection timeout
            "-o", "StrictHostKeyChecking=accept-new",  # Accept new hosts, reject changed
            "-p", str(self.port),
            f"{self.user}@{self.host}",
            remote_command
        ]
        return cmd
    
    async def execute(self, command: str) -> SSHResult:
        """
        Execute command on remote host.
        
        Args:
            command: Shell command to execute
        
        Returns:
            SSHResult with exit_code, stdout, stderr
        
        Raises:
            SSHConnectionError: Could not connect to host
            SSHTimeoutError: Command exceeded timeout
        """
        ssh_cmd = self._build_ssh_command(command)
        
        logger.debug(f"SSH execute: {command[:80]}{'...' if len(command) > 80 else ''}")
        
        try:
            process = await asyncio.create_subprocess_exec(
                *ssh_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout_sec
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                raise SSHTimeoutError(
                    f"Command timed out after {self.timeout_sec}s: {command[:50]}..."
                )
            
            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")
            exit_code = process.returncode or 0
            
            # Check for common SSH errors in stderr
            if exit_code == 255:
                # SSH connection failure
                if "Permission denied" in stderr:
                    raise SSHConnectionError(f"Permission denied: {stderr.strip()}")
                elif "Host key verification failed" in stderr:
                    raise SSHHostKeyError(f"Host key verification failed: {stderr.strip()}")
                elif "Connection refused" in stderr or "Connection timed out" in stderr:
                    raise SSHConnectionError(f"Connection failed: {stderr.strip()}")
                else:
                    raise SSHConnectionError(f"SSH error: {stderr.strip()}")
            
            result = SSHResult(
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr
            )
            
            logger.debug(f"SSH result: exit={result.exit_code}")
            return result
            
        except FileNotFoundError:
            raise SSHError(
                f"SSH executable not found: {self.ssh_executable}. "
                f"Ensure OpenSSH is installed and in PATH."
            )
        except Exception as e:
            if isinstance(e, SSHError):
                raise
            raise SSHConnectionError(f"SSH error: {type(e).__name__}: {e}")
    
    async def execute_script(
        self,
        script_name: str,
        args: Optional[list[str]] = None
    ) -> SSHResult:
        """
        Execute a script from scripts_dir on remote host.
        
        Args:
            script_name: Script filename (e.g., "vllm_qwen32b_start.sh")
            args: Optional arguments (will be safely quoted)
        
        Returns:
            SSHResult
        
        Note:
            Does NOT check if script exists. Use script_exists() for preflight.
        """
        full_path = f"{self.scripts_dir}/{script_name}"
        cmd = f"bash {shlex.quote(full_path)}"
        
        if args:
            quoted_args = [shlex.quote(arg) for arg in args]
            cmd += " " + " ".join(quoted_args)
        
        logger.info(f"Executing script: {script_name} {' '.join(args or [])}")
        return await self.execute(cmd)
    
    async def script_exists(self, script_name: str) -> bool:
        """
        Check if script exists and is executable on remote host.
        
        Args:
            script_name: Script filename
        
        Returns:
            True if script exists and is executable, False otherwise
        """
        full_path = f"{self.scripts_dir}/{script_name}"
        try:
            result = await self.execute(
                f"test -f {shlex.quote(full_path)} && "
                f"test -x {shlex.quote(full_path)}"
            )
            exists = result.exit_code == 0
            logger.debug(f"Script exists check: {script_name} = {exists}")
            return exists
        except SSHError as e:
            logger.warning(f"Script exists check failed: {e}")
            return False


# ============================================================================
# Factory function for convenience
# ============================================================================

def create_ssh_runner_from_config(config: "RuntimesConfig") -> SSHRunner:
    """
    Create SSHRunner from RuntimesConfig.
    
    Args:
        config: Loaded RuntimesConfig instance
    
    Returns:
        Configured SSHRunner
    
    Raises:
        SSHKeyNotFoundError: If configured key_path does not exist
    """
    return SSHRunner(
        host=config.spark.host,
        user=config.spark.ssh.user,
        key_path=config.spark.ssh.key_path,
        port=config.spark.ssh.port,
        timeout_sec=config.spark.ssh.timeout_sec,
        scripts_dir=config.spark.scripts_dir
    )


# ============================================================================
# CLI Entry Point (for testing)
# ============================================================================

if __name__ == "__main__":
    import sys
    
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(levelname)s: %(message)s"
    )
    
    async def test_ssh():
        # Import here to avoid circular imports
        from Gepetto.services.router.config import load_runtimes
        
        print("Loading config...")
        config = load_runtimes()
        
        print(f"Creating SSHRunner for {config.spark.host}...")
        ssh = create_ssh_runner_from_config(config)
        
        print("\nTest 1: Execute 'echo OK'")
        try:
            result = await ssh.execute("echo OK")
            if result.success and result.stdout.strip() == "OK":
                print(f"✓ Echo test passed: {result.stdout.strip()}")
            else:
                print(f"✗ Echo test failed: exit={result.exit_code}, stdout={result.stdout}")
                return False
        except SSHError as e:
            print(f"✗ SSH error: {e}")
            return False
        
        print("\nTest 2: Check script exists (vllm_stop.sh)")
        try:
            exists = await ssh.script_exists("vllm_stop.sh")
            if exists:
                print("✓ Script vllm_stop.sh exists and is executable")
            else:
                print("✗ Script vllm_stop.sh not found or not executable")
                print("  (This may be expected if scripts not yet deployed)")
        except SSHError as e:
            print(f"✗ Script check failed: {e}")
        
        print("\nTest 3: List scripts directory")
        try:
            result = await ssh.execute(f"ls -la {config.spark.scripts_dir}/")
            if result.success:
                print(f"Scripts directory contents:\n{result.stdout}")
            else:
                print(f"✗ List failed: {result.stderr}")
        except SSHError as e:
            print(f"✗ List failed: {e}")
        
        return True
    
    success = asyncio.run(test_ssh())
    sys.exit(0 if success else 1)
