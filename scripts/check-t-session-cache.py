"""Exercise the brewed t with an isolated cache at its standard socket path."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def check(source):
    cache = source / 'libexec/t_session_cache.py'
    with tempfile.TemporaryDirectory(prefix='t-brew-', dir='/tmp') as directory:
        home = Path(directory).resolve()
        env = dict(PATH=os.environ['PATH'], HOME=str(home), ZDOTDIR=str(home),
                   XDG_CONFIG_HOME=str(home / 'config'), XDG_STATE_HOME=str(home / 'state'),
                   XDG_CACHE_HOME=str(home / 'cache'), XDG_DATA_HOME=str(home / 'data'),
                   CODEX_HOME=str(home / 'codex'), CLAUDE_CONFIG_DIR=str(home / 'claude'),
                   XDG_RUNTIME_DIR=str(home), TMUX_TMPDIR=str(home), T_NO_UPDATE_CHECK='1')
        runtime = Path(subprocess.check_output(
            [sys.executable, '-c', 'import runpy, sys; print(runpy.run_path(sys.argv[1])["_runtime"]())',
             cache], env=env, cwd=home, text=True, timeout=10).strip())
        with subprocess.Popen([sys.executable, cache, 'serve-managed'], env=env, cwd=home) as worker:
            try:
                endpoint = runtime / 'service.sock'
                deadline = time.monotonic() + 10
                while not endpoint.is_socket():
                    if worker.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('The disposable session cache did not start')
                    time.sleep(.05)
                subprocess.run([source / 'bin/t', 'session', 'list', '--local'],
                               env=env, cwd=home, check=True, timeout=30)
            finally:
                if worker.poll() is None:
                    worker.terminate()
                    try:
                        worker.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait()
                if runtime.exists():
                    shutil.rmtree(runtime)


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
