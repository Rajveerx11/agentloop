"""Trusted child entrypoint, mounted only as /worker.py inside bubblewrap."""
import ast
import builtins
import json
import os
import resource
import sys


SAFE = ('abs all any bool chr dict divmod enumerate filter float int isinstance len list map '
        'max min next ord range reversed round set sorted str sum tuple zip').split()


def main():
    if (__file__ != '/worker.py' or not sys.flags.isolated or os.listdir('/work')
            or set(os.listdir('/')) - {'work', 'usr', 'lib64', 'worker.py'}
            or set(os.environ) - {'LC_CTYPE', 'PWD'}):
        sys.exit(70)
    for key, limit in [(resource.RLIMIT_AS, 128 << 20), (resource.RLIMIT_CPU, 1),
                       (resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0),
                       (resource.RLIMIT_NPROC, 0), (resource.RLIMIT_NOFILE, 12)]:
        resource.setrlimit(key, (limit, limit))
    source, inputs = json.load(sys.stdin)
    print('ready', flush=True)
    # Defense in depth, not the isolation boundary. No imports, introspection,
    # arbitrary top-level statements, I/O builtins or access to checker globals.
    try:
        tree = ast.parse(source)
        fn, = tree.body
        if not isinstance(fn, ast.FunctionDef) or fn.name != 'solve' or fn.decorator_list:
            raise ValueError
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom, ast.ClassDef, ast.Global,
                                 ast.Nonlocal, ast.With, ast.AsyncWith)):
                raise ValueError
            if isinstance(node, ast.Attribute) and (node.attr.startswith('_') or
                                                    node.attr in ('format', 'format_map')):
                raise ValueError
            if isinstance(node, ast.Name) and node.id.startswith('__'):
                raise ValueError
        ns = {'__builtins__': {name: getattr(builtins, name) for name in SAFE}}
        exec(compile(tree, 'solution.py', 'exec'), ns)
        values = [ns['solve'](x) for x in inputs]
        output = json.dumps(values, allow_nan=False)
        if len(output) <= 65536:
            print(output)
    except Exception:
        pass  # No exception strings, traceback, or source in the protocol.


if __name__ == '__main__':
    main()
