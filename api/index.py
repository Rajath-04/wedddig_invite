import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(ROOT, 'wedding_server')
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from app import app
