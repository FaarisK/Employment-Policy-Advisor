"""Optional approved external AI provider; never send data without explicit configuration."""
import os, json
from urllib.request import Request, urlopen

class AIUnavailable(Exception):
    pass

def complete(instruction, data):
    key = os.getenv('POLICY_AI_API_KEY')
    model = os.getenv('POLICY_AI_MODEL')
    if not key or not model:
        raise AIUnavailable('AI provider is not configured.')
    payload = {'model': model, 'messages': [{'role':'system','content':instruction},
        {'role':'user','content':json.dumps(data)}], 'response_format':{'type':'json_object'}}
    try:
        req = Request('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', json.dumps(payload).encode(),
                      {'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        with urlopen(req, timeout=30) as response:
            return json.loads(json.load(response)['choices'][0]['message']['content'])
    except Exception as exc:
        raise AIUnavailable('AI provider unavailable.') from exc
