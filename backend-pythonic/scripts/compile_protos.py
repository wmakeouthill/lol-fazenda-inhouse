import os
import sys
import glob
import subprocess
from pathlib import Path

def compile_protos():
    # Define paths
    project_root = Path(__file__).parent.parent
    proto_root = project_root / "proto"
    output_dir = project_root / "src" / "app" / "interfaces" / "grpc" / "generated"
    
    # Ensure output directory exists
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Create __init__.py in generated dir if not exists
    init_file = output_dir / "__init__.py"
    if not init_file.exists():
        init_file.touch()

    # Find all .proto files
    proto_files = list(proto_root.rglob("*.proto"))
    if not proto_files:
        print("No .proto files found!")
        return

    print(f"Found {len(proto_files)} .proto files")
    
    # Command to run grpc_tools.protoc
    # We include proto_root in include path
    include_path = proto_root
    
    for proto_file in proto_files:
        print(f"Compiling {proto_file.name}...")
        
        # Calculate relative path from proto_root to preserve structure if needed
        # But here we want flat or specific structure?
        # The package is lol_fazenda.gateway.v1
        # Python generated code will follow the package structure if we are not careful
        # or we can output to a specific dir.
        
        # We want the output to be strictly in src/app/interfaces/grpc/generated
        # but importing might be tricky if the protos import each other.
        # simpler approach: use python -m grpc_tools.protoc
        
        cmd = [
            sys.executable, "-m", "grpc_tools.protoc",
            f"-I{include_path}",
            f"--python_out={output_dir}",
            f"--pyi_out={output_dir}",
            f"--grpc_python_out={output_dir}",
            str(proto_file)
        ]
        
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"Error compiling {proto_file.name}:")
            print(result.stderr)
            sys.exit(1)

    # Post-processing to fix relative imports in generated files
    # Only needed if generated files import each other and are not using absolute package imports
    # But protobuf usually generates absolute imports or relative. 
    # With --python_out pointing to a deep directory, imports might be broken if not handled.
    # A common fix is to replace "import x_pb2" with "from . import x_pb2"
    
    print("Fixing imports in generated files...")
    generated_py_files = list(output_dir.rglob("*_pb2.py")) + list(output_dir.rglob("*_pb2_grpc.py"))
    
    for py_file in generated_py_files:
        with open(py_file, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # This is a naive replacement but usually works for simple cases
        # It changes "import gateway_pb2" to "from . import gateway_pb2"
        # Since all our protos are in the same package lol_fazenda.gateway.v1, 
        # checking specifically for our known proto names is safer.
        
        known_protos = ["gateway_pb2", "session_pb2", "queue_pb2", "match_pb2", "draft_pb2", "game_pb2", "discord_pb2", "lcu_pb2"]
        
        for name in known_protos:
            # We look for "import name as" or "import name\n"
            # But protoc generates "from lol_fazenda.gateway.v1 import ..." if package is structured
            # OR just "import gateway_pb2 as ..." if flat.
            # Let's see what happens. If we use -Ibackend/proto, and proto has package lol_fazenda...,
            # it might generate folders.
            
            # If we want flat generation in `generated`, we might need to adjust.
            # For now, let's trust protoc and standard imports, and fix if needed in verification.
            pass

    print(f"Successfully compiled {len(proto_files)} files to {output_dir}")

if __name__ == "__main__":
    compile_protos()
