"""
Sprint-1 Header Validator - Static checks for Gateway module headers.

Purpose: Validate V1.4 YAML headers in Gateway modules
Run: python tools/check_sprint1_headers.py
Exit: 0 if all valid, 1 if any errors
"""

import sys
import json
import re
from pathlib import Path
try:
    import yaml
except ImportError:
    print("ERROR: PyYAML not installed. Run: pip install pyyaml", file=sys.stderr)
    sys.exit(1)

# Required V1.4 header fields
REQUIRED_FIELDS = {
    "Header_Standard", "Title", "DocType", "System", "Component", 
    "FilePath", "Layer", "C4_Level", "Owner", "Maturity", 
    "Status", "Summary", "DocID", "Visibility"
}

# Gateway modules to check (relative paths from repo root)
GATEWAY_MODULES = [
    "Gepetto/System/gateway/api/server.py",
    "Gepetto/System/gateway/auth/hmac.py",
    "Gepetto/System/gateway/auth/replay.py",
    "Gepetto/System/gateway/auth/allowlist.py",
    "Gepetto/System/gateway/adapters/workerbee_client.py",
    "Gepetto/System/gateway/observability/health.py",
    "Gepetto/System/gateway/config/__init__.py",
]

# Pattern to extract YAML from docstring
HEADER_PATTERN = re.compile(r'^\s*"""\s*\n---\s*\n(.*?)\n---\s*\n"""', re.DOTALL | re.MULTILINE)


def extract_yaml_header(file_path: Path) -> tuple[dict | None, str | None]:
    """
    Extract YAML header from Python docstring.
    
    Returns:
        (header_dict, error_message) - header_dict is None if extraction failed
    """
    try:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        return None, f"Failed to read file: {e}"
    
    match = HEADER_PATTERN.match(content)
    if not match:
        return None, "Missing YAML docstring header at file start (expected '''\\n---\\n...\\n---\\n''')"
    
    yaml_content = match.group(1)
    try:
        header = yaml.safe_load(yaml_content)
        if not isinstance(header, dict):
            return None, "YAML header is not a dictionary"
        return header, None
    except yaml.YAMLError as e:
        return None, f"YAML parse error: {e}"


def validate_header(relative_path: str, header: dict) -> list[str]:
    """
    Validate header fields against V1.4 requirements.
    
    Returns:
        List of error messages (empty if valid)
    """
    errors = []
    
    # Check required fields
    missing = REQUIRED_FIELDS - set(header.keys())
    if missing:
        errors.append(f"Missing required fields: {sorted(missing)}")
    
    # Check Component naming
    component = header.get("Component", "")
    if not component.startswith("Gepetto.Gateway."):
        errors.append(f'Component must start with "Gepetto.Gateway.", got: {component}')
    
    # Check FilePath matches (use relative path, not absolute)
    expected_path = relative_path.replace("\\", "/")
    actual_path = header.get("FilePath", "")
    if actual_path != expected_path:
        errors.append(f'FilePath mismatch: header="{actual_path}" expected="{expected_path}"')
    
    # Check Visibility
    visibility = header.get("Visibility", "")
    if visibility != "Visible":
        errors.append(f'Visibility must be "Visible", got: {visibility}')
    
    # Check DocID non-empty
    doc_id = header.get("DocID", "")
    if not doc_id:
        errors.append("DocID is empty")
    
    return errors


def main():
    """Run validation on all Gateway modules."""
    all_errors = []
    checked_files = []
    
    repo_root = Path(".").resolve()
    
    for relative_path in GATEWAY_MODULES:
        file_path = repo_root / relative_path
        
        # Check file exists
        if not file_path.exists():
            all_errors.append({
                "file": relative_path,
                "error": "File does not exist"
            })
            continue
        
        # Extract header
        header, extract_error = extract_yaml_header(file_path)
        if extract_error:
            all_errors.append({
                "file": relative_path,
                "error": extract_error
            })
            continue
        
        # Validate header
        validation_errors = validate_header(relative_path, header)
        if validation_errors:
            for error in validation_errors:
                all_errors.append({
                    "file": relative_path,
                    "error": error
                })
        else:
            checked_files.append(relative_path)
    
    # Output result as JSON
    result = {
        "ok": len(all_errors) == 0,
        "checked": checked_files,
        "errors": all_errors
    }
    
    print(json.dumps(result, indent=2))
    
    # Exit with appropriate code
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
