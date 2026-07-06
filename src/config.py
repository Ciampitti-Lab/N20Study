from pathlib import Path
from typing import Any, Dict, Optional
import yaml
 
 
def load_config(path: Optional[str] = None) ->Dict[str,Any]:
    """ Load YAML config. Defaults to configs/config.yaml"""
    if path is None:
        path = Path("/home/ramir713/repos/N20Study/config.yaml")
    else:
        path = Path(path)
 
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
 
    with open(path, "r") as f:
        config = yaml.safe_load(f)
 
    return config