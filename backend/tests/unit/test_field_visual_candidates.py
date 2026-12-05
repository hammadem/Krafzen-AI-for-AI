import io
from hashlib import sha256
from unittest.mock import AsyncMock,patch
from PIL import Image
import pytest
from app.services.field_visual_candidates import resized_photo,propose_field_observations

def test_photo_bytes_are_source_bound():
    out=io.BytesIO();Image.new("RGB",(100,100),"white").save(out,format="JPEG");raw=out.getvalue()
    assert resized_photo(raw,sha256(raw).hexdigest())["inlineData"]["mimeType"]=="image/jpeg"
    with pytest.raises(ValueError):resized_photo(raw,"0"*64)

@pytest.mark.asyncio
async def test_provider_candidate_schema_and_absent_drawing_guard():
    import json
    data={"observations":[{"category":"structural","visible_description":"Visible line","potential_issue":"Uncertain surface condition","suggested_verification":"Qualified visual inspection","bounding_box_xyxy":[0.1,0.2,0.3,0.4]}],"drawing_relationship":"not_supplied","drawing_evidence":"","missing_information":"No site measurement"}
    def payload():return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data)}]}}]}
    with patch("app.services.field_visual_candidates.settings") as settings,patch("app.services.field_visual_candidates._generate_content",new_callable=AsyncMock) as provider:
        settings.GEMINI_ALLOW_PAID_FIELD_INTERPRETATION=True;settings.GEMINI_API_KEY="test";settings.GEMINI_MODEL="test-model"
        provider.return_value=payload()
        result=await propose_field_observations({"inlineData":{"mimeType":"image/jpeg","data":"test"}})
        assert result==data
        data["drawing_relationship"]="possible_visual_match";provider.return_value=payload()
        with pytest.raises(ValueError):await propose_field_observations({})
        data["drawing_relationship"]="not_supplied";data["observations"][0]["bounding_box_xyxy"]=[.5,.2,.1,.4];provider.return_value=payload()
        with pytest.raises(ValueError):await propose_field_observations({})
