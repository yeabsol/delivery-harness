import json
from harness.discovery import did_reset
for a in [{"status": "success", "code": 0}, {"status": "ok", "code": 0}, {"result": "success", "code": 0}, {"ok": True, "statusCode": 0},
          {"reset": True, "records_cleared": 12}, "302 Found", {"code": 0}, {"status": 0}, [0]]:
    print(json.dumps(a), did_reset(a))
