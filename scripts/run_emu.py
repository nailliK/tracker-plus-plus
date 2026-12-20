"""Run one of MT+'s tools/emu scripts on macOS: cpu_limit.apply() pins CPUs on Linux and Windows
only, so here it is a no-op (a single test process stays well under the 75 % rule)."""
import runpy, sys, pathlib
script = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
import cpu_limit
cpu_limit.apply = lambda: None
sys.argv = [str(script)] + sys.argv[2:]
runpy.run_path(str(script), run_name="__main__")
