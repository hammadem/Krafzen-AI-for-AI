"""Opt-in live structured-room interpretation acceptance.

Never invoked by default CI. The author must explicitly authorize paid calls.
The expected specifications are handwritten regression cases, not training data.
"""
import argparse
import asyncio
import json
import sys

from app.core.config import settings
from app.services.room_interpretation import interpret_with_gemini, parse_explicit_room

CASES=[
    ("room Meeting width 5 m length 4 m wall 200 mm; door south at 1 m width 900 mm",True),
    ("Create a room called Nursery, width 4 m, length 3 m, wall thickness 150 mm; add a door on the south wall at 1 m with clear width 900 mm",True),
    ("Design a room named Store with width 3 m, length 3 m and wall thickness 20 cm; include a window on the north wall at 1 m with width 80 cm",True),
    ("Make a room called Workroom with width of 16 ft, length of 12 ft, wall thickness of 8 in",True),
    ("room Office width 5 m length 4 m",False),
    ("room Office width 5 m length 4 m wall 200 mm; door south at 4.8 m width 900 mm",False),
]

async def run():
    results=[]
    for index,(command,valid) in enumerate(CASES):
        expected=parse_explicit_room(command)[0] if valid else None
        try:
            actual,_=await interpret_with_gemini(command,settings)
            passed=valid and actual==expected
            outcome="accepted"
        except ValueError:
            passed=not valid
            outcome="abstained"
        except RuntimeError:
            passed=False
            outcome="provider_unavailable"
        results.append({"case":index+1,"expected":"accepted" if valid else "abstained","actual":outcome,"passed":passed})
    report={"method":"live_grounded_room_regression_v1","case_count":len(results),"passed":sum(x["passed"] for x in results),"cases":results,
            "limitations":"Small authored regression suite; not general architectural interpretation accuracy or engineering validation."}
    print(json.dumps(report,indent=2))
    return 0 if all(x["passed"] for x in results) else 1

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--allow-provider-spend",action="store_true")
    args=parser.parse_args()
    if not args.allow_provider_spend or not settings.GEMINI_ALLOW_PAID_ROOM_INTERPRETATION or not settings.GEMINI_API_KEY or settings.QA_SYNTHETIC_GENERATION:
        parser.error("Live tests require explicit spend authorization, an enabled provider, a configured key and non-synthetic environment")
    return asyncio.run(run())

if __name__=="__main__":
    sys.exit(main())
