"""Save your IBM Quantum Platform API key on this computer, outside the repository.

The key is read with a hidden prompt, so it never appears on screen, in the shell history or in
a file of this project. qiskit-ibm-runtime stores it in ~/.qiskit/qiskit-ibm.json, which only
your user account can read. Run once:

    python scripts/save_ibm_account.py
"""

import getpass
import sys

try:
    from qiskit_ibm_runtime import QiskitRuntimeService
except ImportError:
    sys.exit("Install the hardware extras first: pip install -r requirements-hardware.txt")


def main() -> int:
    print("Create an API key at https://quantum.cloud.ibm.com (top right: API key).")
    token = getpass.getpass("API key (hidden): ").strip()
    if not token:
        print("No key entered; nothing saved.")
        return 1
    instance = input("Instance CRN (optional, press Enter to use your default instance): ").strip()
    QiskitRuntimeService.save_account(
        token=token,
        instance=instance or None,
        channel="ibm_quantum_platform",
        set_as_default=True,
        overwrite=True,
    )
    print("Saved. Checking the account...")
    service = QiskitRuntimeService()
    names = sorted(backend.name for backend in service.backends(simulator=False, operational=True))
    print("Available QPUs:", ", ".join(names) if names else "none right now")
    return 0


if __name__ == "__main__":
    sys.exit(main())
