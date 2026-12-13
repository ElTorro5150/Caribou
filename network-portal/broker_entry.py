"""Fixed installed entrypoint; -I excludes owner-controlled import locations."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from broker_main import main
if __name__=='__main__':main()
