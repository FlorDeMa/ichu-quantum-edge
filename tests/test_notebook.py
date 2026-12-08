"""Execute the math walkthrough notebook so its code stays in sync with the quantum package."""

import unittest
from pathlib import Path

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "quantum_math_walkthrough.ipynb"

try:
    import nbformat
    from nbclient import NotebookClient
except ImportError:  # notebook tooling lives in requirements-notebook.txt
    nbformat = None


@unittest.skipIf(nbformat is None, "install requirements-notebook.txt to run the notebook")
class MathNotebookTestCase(unittest.TestCase):
    def test_notebook_runs_without_errors(self):
        notebook = nbformat.read(NOTEBOOK, as_version=4)
        client = NotebookClient(
            notebook,
            timeout=600,
            kernel_name="python3",
            resources={"metadata": {"path": str(NOTEBOOK.parent)}},
        )
        client.execute()
        errors = [
            output
            for cell in notebook.cells
            for output in cell.get("outputs", [])
            if output.output_type == "error"
        ]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
