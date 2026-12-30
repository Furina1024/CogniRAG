"""Check local service ports before launching a new CogniRAG instance."""
import socket
import sys

for port in (8000, 5173):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
    except OSError:
        print(f"Port {port} is in use. Close the previous CogniRAG API/Web windows and retry.")
        sys.exit(1)
