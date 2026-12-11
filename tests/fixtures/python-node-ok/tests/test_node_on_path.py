"""python-ci's node-version input puts Node on PATH for the tests.

self-test calls python-ci on this fixture with node-version set. If the Install
Node step stops running, or installs somewhere the tests cannot see, this fails
rather than letting a project's Node-backed tests skip themselves green.
"""

import shutil
import subprocess


def test_node_and_npm_are_on_path() -> None:
    node = shutil.which("node")
    npm = shutil.which("npm")
    assert node is not None, "node-version was set but node is not on PATH"
    assert npm is not None, "node-version was set but npm is not on PATH"
    out = subprocess.run([node, "--version"], capture_output=True, text=True, check=True)
    assert out.stdout.startswith("v22."), out.stdout
