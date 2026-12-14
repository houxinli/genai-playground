import pytest
from fastapi.testclient import TestClient
from studio.api import create_app
from studio.config import Settings
from studio.errors import ValidationError
from studio.library import Library
from test_api import API, AUTH, TOKEN, ingest


def test_edition_version_binding_and_offline_readings(tmp_path):
    lib=Library(tmp_path)
    with TestClient(create_app(Settings(data_dir=tmp_path,access_token=TOKEN)),headers=AUTH) as client:
        doc=ingest(client,text="🌿彼は瞠目結舌した。\n雨が降る。")
        url=API+"/documents/"+doc["id"]
        assert "guide" not in client.get(url).json()
        from studio.editions import save_guide
        note=dict(index=0,start=3,term="瞠目結舌",reading="どうもくけつぜつ",meaning="目瞪口呆",analysis="书面语，指惊讶得无法说话。")
        zh=["他目瞪口呆。","下雨了。"]
        def save(notes):
            return save_guide(lib,doc["id"],doc["revision_id"],zh,notes,"test-model")
        for bad in ([note,note],[note|{"index":2}],[note|{"start":2}],[note|{"term":"不匹配"}]):
            with pytest.raises(ValidationError):
                save(bad)
        ref=save([note])
        version=lib.publish(doc["id"],doc["revision_id"],zh,expected_version_id=None,producer={"study_ref":ref})
        detail=client.get(url).json()
        assert detail["guide"]["indices"]==[0]
        assert detail["segments"][0]["study"]["term"]=="瞠目結舌"
        params=dict(revision_id=doc["revision_id"],version_id=version["id"])
        offline=client.get(url+"/offline",params=params).json()
        assert offline["segments"][0]["study"]["reading"]=="どうもくけつぜつ"
        assert "".join(s["text"] for s in offline["annotations"]["0"]["segments"][0]["spans"])=="🌿彼は瞠目結舌した。"
        lib.publish(doc["id"],doc["revision_id"],["另一个版本。","下雨了。"],expected_version_id=version["id"],producer={"study_ref":ref})
        assert "guide" not in client.get(url).json()
        assert client.get(url+"/versions/"+version["id"]).json()["guide"]["model"]=="test-model"


def test_naruto_names_and_terms_scoped_to_story(tmp_path):
    from studio.lexicon import add_tap_words
    from studio.readings import ReadingService
    source=dict(id="r",title="本",metadata={"tags":["綱手"]},segments=[dict(index=0,source="日向ヒナタと綱手の白眼。")])
    page=add_tap_words(tmp_path,source,ReadingService().page(source,0,1),frozenset())
    words={w["text"]:w["spoken"] for w in page["segments"][0]["words"]}
    assert words["日向ヒナタ"]=="ひゅうがひなた"
    assert words["白眼"]=="びゃくがん" and words["綱手"]=="つなで"
    assert "".join(s["text"] for s in page["segments"][0]["spans"])==source["segments"][0]["source"]
