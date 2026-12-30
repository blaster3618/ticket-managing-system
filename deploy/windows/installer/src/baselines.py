from base import *
import fixture


def make(exe):
    root = begin(exe)
    app, state = paths(root)
    key = {
        OLD: 'ccd69450c0226c069710d7b517107f7dfa4968e2af793d98bfb9010b3d9cffef',
        PRIOR: '537ce40c73103f36eb3ada1d378d7c19c8a5ee8b200828a1704052410296cd73',
    }[exe]
    assert digest(app / 'Manifest.json') == key
    password = fixture.seed(root)
    with (state / 'Docker/trial-only').open('x') as f:
        f.write(password)
    print('Seeded', exe.name, root.name, flush=True)
    return root
