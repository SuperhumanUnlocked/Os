#!/usr/bin/env python3
"""
Architecture Manifest Parser
Generates Structurizr DSL and Mermaid diagrams from architecture_manifest.yaml
"""

import yaml
from pathlib import Path
from typing import Dict, List, Any

def load_manifest(manifest_path: Path) -> Dict:
    """Load the YAML manifest."""
    with open(manifest_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

def generate_structurizr_dsl(manifest: Dict, output_path: Path):
    """Generate Structurizr DSL from manifest."""
    
    system = manifest['system']
    persons = manifest.get('persons', [])
    containers = manifest.get('containers', [])
    components = manifest.get('components', [])
    relations = manifest.get('relations', [])
    
    dsl = []
    dsl.append('workspace "Gepetto Architecture" "Third Intelligence Hybrid System" {')
    dsl.append('')
    dsl.append('    model {')
    dsl.append('')
    
    # Define persons
    for person in persons:
        dsl.append(f'        {person["id"]} = person "{person["name"]}" "{person["description"]}"')
    dsl.append('')
    
    # Define system
    dsl.append(f'        {system["id"]} = softwareSystem "{system["name"]}" "{system["description"]}" {{')
    dsl.append('')
    
    # Define containers
    for container in containers:
        desc = f'{container["role"]} - {container["description"]}'
        dsl.append(f'            {container["id"]} = container "{container["name"]}" "{desc}" "{container["tech"]}" {{')
        
        # Define components within container
        container_components = [c for c in components if c.get('parent') == container['id']]
        for comp in container_components:
            dsl.append(f'                {comp["id"]} = component "{comp["name"]}" "{comp["description"]}" "{comp.get("tech", "")}"')
        
        dsl.append('            }')
        dsl.append('')
    
    dsl.append('        }')
    dsl.append('')
    
    # Define relationships
    for rel in relations:
        from_id = rel['from']
        to_id = rel['to']
        desc = rel['description']
        
        # Handle bidirectional
        if rel.get('bidirectional'):
            dsl.append(f'        {from_id} -> {to_id} "{desc}"')
            dsl.append(f'        {to_id} -> {from_id} "{desc}"')
        else:
            dsl.append(f'        {from_id} -> {to_id} "{desc}"')
    
    dsl.append('    }')
    dsl.append('')
    dsl.append('    views {')
    dsl.append('')
    
    # System Context view
    dsl.append(f'        systemContext {system["id"]} "SystemContext" {{')
    dsl.append('            include *')
    dsl.append('            autoLayout')
    dsl.append('        }')
    dsl.append('')
    
    # Container view
    dsl.append(f'        container {system["id"]} "Containers" {{')
    dsl.append('            include *')
    dsl.append('            autoLayout')
    dsl.append('        }')
    dsl.append('')
    
    # Component views for major subsystems
    for container in ['cordis', 'e3']:
        if any(c['id'] == container for c in containers):
            dsl.append(f'        component {container} "{container.upper()}_Components" {{')
            dsl.append('            include *')
            dsl.append('            autoLayout')
            dsl.append('        }')
            dsl.append('')
    
    dsl.append('        styles {')
    dsl.append('            element "Person" {')
    dsl.append('                shape Person')
    dsl.append('            }')
    dsl.append('        }')
    dsl.append('    }')
    dsl.append('}')
    
    output_path.write_text('\n'.join(dsl), encoding='utf-8')
    print(f"✓ Generated Structurizr DSL: {output_path}")

def generate_mermaid_flows(manifest: Dict, output_dir: Path):
    """Generate Mermaid sequence diagrams from flows."""
    
    flows = manifest.get('flows', [])
    output_dir.mkdir(parents=True, exist_ok=True)
    
    for flow in flows:
        flow_id = flow['id']
        title = flow['title']
        description = flow['description']
        steps = flow['steps']
        
        mmd = []
        mmd.append('```mermaid')
        mmd.append('sequenceDiagram')
        mmd.append(f'    title {title}')
        mmd.append('')
        
        # Collect unique participants
        participants = set()
        for step in steps:
            participants.add(step['actor'])
            if 'target' in step:
                participants.add(step['target'])
        
        # Declare participants
        for p in sorted(participants):
            mmd.append(f'    participant {p}')
        mmd.append('')
        
        # Add steps
        for step in steps:
            actor = step['actor']
            action = step['action']
            target = step.get('target', '')
            note = step.get('note', '')
            
            if target:
                mmd.append(f'    {actor}->>+{target}: {action}')
                if note:
                    mmd.append(f'    Note over {target}: {note}')
            else:
                mmd.append(f'    Note over {actor}: {action}')
        
        mmd.append('```')
        
        # Write to markdown file
        md_path = output_dir / f'{flow_id}.md'
        md_content = [
            f'# {title}',
            '',
            f'> {description}',
            '',
            *mmd
        ]
        md_path.write_text('\n'.join(md_content), encoding='utf-8')
        print(f"✓ Generated Mermaid flow: {md_path}")

def main():
    """Main entry point."""
    
    # Paths
    base_dir = Path(__file__).parent
    manifest_path = base_dir / 'architecture_manifest.yaml'
    structurizr_output = base_dir / 'workspace.dsl'
    mermaid_output_dir = base_dir / 'flows'
    
    print("🔨 Parsing architecture manifest...")
    
    # Load manifest
    manifest = load_manifest(manifest_path)
    
    # Generate outputs
    generate_structurizr_dsl(manifest, structurizr_output)
    generate_mermaid_flows(manifest, mermaid_output_dir)
    
    print("\n✅ Architecture generation complete!")
    print(f"   - Structurizr DSL: {structurizr_output}")
    print(f"   - Mermaid flows: {mermaid_output_dir}/")

if __name__ == '__main__':
    main()
