"""One bounded live invocation; prints only runtime status and tool names."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.local_config import load_local_config
load_local_config()
from app.image_pipeline import process_image

if __name__ == '__main__':
    result = process_image(Path(sys.argv[1]).read_bytes(), 'auto', 'strict')
    for step in result['agentTrace']:
        if step['action'] == 'agent_runtime':
            print(step['observation'])
    print('tools:', [step['action'] for step in result['agentTrace']])
    print('strategy:', result['strategy'])
