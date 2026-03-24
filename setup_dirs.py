import os

dirs = [
    'src/agents',
    'src/tools',
    'src/config',
    'src/models',
    'src/utils',
    'data/raw',
    'data/processed',
    'data/output',
    'frontend/src/components',
    'frontend/src/pages',
    'frontend/src/hooks',
    'frontend/src/store',
    'frontend/public',
    'skills',
    'logs',
    'scripts',
]

base = os.path.dirname(os.path.abspath(__file__))
for d in dirs:
    path = os.path.join(base, d)
    os.makedirs(path, exist_ok=True)
    print(f'Created: {path}')

print('\nAll directories created!')
