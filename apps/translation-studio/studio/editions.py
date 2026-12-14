"""与原文和译文共同绑定的精读卡片。私有数据只随已选版本下发。"""
from .errors import StudioError, ValidationError
from .storage import digest_json, read_json, require_id, write_immutable


def save_guide(library, document_id, revision_id, translations, notes, model):
    source = library.get_revision(document_id, revision_id)
    segments = source["segments"]
    if len(translations) != len(segments) or not notes or not isinstance(model, str):
        raise ValidationError("精读版的正文或选区不完整。")
    seen = set()
    rows = []
    for item in notes:
        index, start = item["index"], item["start"]
        if type(index) is not int or type(start) is not int or not (0 <= index < len(segments)) or index in seen:
            raise ValidationError("精读段号无效或重复。")
        seen.add(index)
        row = {"index":index,"start":start}
        for field, cap in (("term",48),("reading",120),("meaning",250),("analysis",620)):
            value=item.get(field)
            if not isinstance(value,str) or not value.strip() or len(value)>cap:
                raise ValidationError("精读词条缺失或过长。")
            row[field]=value.strip()
        if start<0 or not segments[index]["source"].startswith(row["term"],start):
            raise ValidationError("精读表达与原文位置不符。")
        rows.append(row)
    data={"schema_version":1,"document_id":document_id,"revision_id":revision_id,
          "translations":digest_json(translations),"model":model,"rows":sorted(rows,key=lambda r:r["index"])}
    identity=digest_json(data)
    write_immutable(library.data_dir/"study-guides"/(identity+".json"),data)
    return identity


def attach_guide(library, doc):
    version = next((v for v in doc["versions"] if v["id"]==doc["version_id"]), None)
    producer = (version or {}).get("producer")
    if not isinstance(producer,dict) or not producer.get("study_ref"):
        return
    try:
        identity = require_id(producer["study_ref"])
        data = read_json(library.data_dir/"study-guides"/(identity+".json"))
        if (digest_json(data)!=identity or data["schema_version"]!=1 or data["document_id"]!=doc["id"]
                or data["revision_id"]!=doc["revision_id"]
                or data["translations"]!=digest_json([s["text"] for s in doc["segments"]])):
            return
        indices=[row["index"] for row in data["rows"]]
        for row in data["rows"]:
            doc["segments"][row["index"]]["study"]=row
        doc["guide"]={"indices":indices,"model":data["model"],"id":identity}
    except (FileNotFoundError,StudioError,TypeError,ValueError,KeyError,IndexError):
        return


def study_snapshot(catalog, store, doc, snapshot):
    if "guide" not in doc:
        return
    from .readings import ReadingService
    from .lexicon import add_tap_words
    snapshot["guide"]=doc["guide"]
    for src, saved in zip(doc["segments"],snapshot["segments"]):
        if "study" in src:
            saved["study"]=src["study"]
    source = store.library.get_revision(doc["id"],doc["revision_id"])
    reader = ReadingService()
    pages = {}
    for offset in range(0,len(doc["segments"]),60):
        page=reader.page(source,offset,min(60,len(doc["segments"])-offset))
        pages[str(offset)] = add_tap_words(store.root,source,page,catalog.common_kanji)
    snapshot["annotations"]=pages
