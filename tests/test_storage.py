from app.config import settings
from app.storage import DEMO_ID, _quote, _uid


def test_demo_user_maps_to_supabase_uuid(monkeypatch):
    monkeypatch.setattr(settings, "supabase_demo_user_id", "94ebb499-6e50-45d7-83cc-71bf8e04213c")
    assert _uid(DEMO_ID) == "94ebb499-6e50-45d7-83cc-71bf8e04213c"
    assert _uid("other-user") == "other-user"


def test_in_list_quoting_handles_commas_and_quotes():
    assert _quote('단일판매ㆍ공급계약, "특수"') == '"단일판매ㆍ공급계약, \\"특수\\""'
